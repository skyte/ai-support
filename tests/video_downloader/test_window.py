import base64
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("PySide6"), "video-downloader extra is required")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            cls.app = QApplication([])

    def setUp(self):
        from PySide6.QtCore import QSettings
        from ai_support.video_downloader.window import DownloaderWindow

        config = TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.settings_path = str(Path(config.name) / "settings.ini")
        self.settings = QSettings(self.settings_path, QSettings.Format.IniFormat)
        self.window = DownloaderWindow(settings=self.settings)
        self.window.show()
        self.addCleanup(self.window.close)

    def test_module_entry_point_opens_the_downloader(self):
        smoke = """
import runpy
from PySide6 import QtWidgets
from PySide6.QtCore import QTimer

class SmokeApplication(QtWidgets.QApplication):
    def exec(self):
        windows = [window for window in self.topLevelWidgets() if window.isVisible()]
        assert [window.windowTitle() for window in windows] == ["Video Downloader"]
        QTimer.singleShot(0, self.quit)
        return super().exec()

QtWidgets.QApplication = SmokeApplication
runpy.run_module("ai_support.video_downloader", run_name="__main__", alter_sys=True)
"""
        result = subprocess.run(
            [sys.executable, "-c", smoke],
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_find_and_save_video_through_desktop_worker(self):
        from .test_hls import _video

        video = _video("mp4")
        with TemporaryDirectory() as directory:
            fixture = Path(directory)
            self._configure_worker(fixture, {
                "/": ("text/html", b'<video src="http://media.example/video.mp4"></video>'),
                "/video.mp4": ("video/mp4", video),
            })
            self.window._url.setText("http://page.example/")
            self.window._inspect.click()
            self._wait_until_idle()
            self.assertEqual(self.window._media.count(), 1, self.window._status.text())

            destination = fixture / "result.mp4"
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(destination), ""),
            ):
                self.window._download.click()
            self._wait_until_idle()
            self.assertEqual(self.window._status.text(), "Video saved.")
            self.assertEqual(destination.read_bytes(), video)
            self.assertEqual(list(fixture.glob(".ai-support-*")), [])

    def test_persists_download_folder_and_speed_limit(self):
        from PySide6.QtCore import QSettings
        from ai_support.video_downloader.window import DownloaderWindow

        with TemporaryDirectory() as directory:
            with patch("ai_support.video_downloader.window.QFileDialog.getExistingDirectory", return_value=directory):
                self.window._browse.click()
            self.window._speed_limit.setValue(2.4)
            self.settings.sync()
            reopened = DownloaderWindow(QSettings(self.settings_path, QSettings.Format.IniFormat))
            self.assertEqual(Path(reopened._folder.text()), Path(directory))
            self.assertEqual(reopened._speed_limit.value(), 2.4)
            reopened.close()

    def test_expired_selection_with_no_matching_source_never_publishes(self):
        body = b"\x00\x00\x00\x18ftypisom" + b"fixture"
        with TemporaryDirectory() as directory:
            fixture = Path(directory)
            self._configure_worker(fixture, {
                "/": ("text/html", b'<video src="/old.mp4"></video>'),
                "/old.mp4": ("video/mp4", body),
            })
            self.window._url.setText("http://page.example/")
            self.window._inspect.click()
            self._wait_until_idle()
            self.assertEqual(self.window._media.count(), 1)

            refreshed = fixture / "refreshed"
            refreshed.mkdir()
            self._configure_worker(refreshed, {
                "/": ("text/html", b'<video src="/replacement.mp4"></video>'),
                "/replacement.mp4": ("video/mp4", body),
            })
            destination = fixture / "result.mp4"
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(destination), ""),
            ):
                self.window._download.click()
            self._wait_until_idle()
            self.assertIn("could not be matched", self.window._status.text())
            self.assertFalse(destination.exists())
            self.assertEqual(list(fixture.glob(".ai-support-*")), [])

    def test_suggests_filename_and_reports_progress_with_a_speed_limit(self):
        from .test_hls import _video

        video = _video("mp4") + (160_000).to_bytes(4, "big") + b"free" + b"x" * 159_992
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            self._configure_worker(folder, {
                "/": ("text/html", b'<title>Weekend clip</title><video src="http://media.example/video.mp4"></video>'),
                "/video.mp4": ("video/mp4", video),
            })
            self.window._folder.setText(directory)
            self.window._speed_limit.setValue(0.10)
            self.window._url.setText("http://page.example/")
            self.window._inspect.click()
            self._wait_until_idle()
            self.assertIn("Weekend clip", self.window._media.itemText(0))
            self.assertIn(f"{len(video) / 1000:,.1f} KB", self.window._media.itemText(0))
            destination = folder / "Weekend clip.mp4"
            started = monotonic()
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(destination), ""),
            ) as dialog:
                self.window._download.click()
                self.assertEqual(Path(dialog.call_args.args[2]), destination)
            saw_eta = False
            deadline = started + 10
            while self.window._job is not None and monotonic() < deadline:
                self.app.processEvents()
                if self.window._progress.value() > 0 and "left" in self.window._status.text():
                    saw_eta = True
                sleep(0.01)
            self.assertTrue(saw_eta, self.window._status.text())
            self.assertIsNone(self.window._job, self.window._status.text())
            self.assertGreaterEqual(monotonic() - started, len(video) / 100_000)
            self.assertEqual(destination.read_bytes(), video)

    def test_prefers_fallback_mp4_for_the_site(self):
        from .test_hls import _video

        body = _video("mp4")
        token = base64.b64encode(b"https://cdn1.lewdteen.com/vid/deadbeef.vid").decode()[::-1]
        with TemporaryDirectory() as directory:
            fixture = Path(directory)
            self._configure_worker(fixture, {
                "/videos/abc/example/": ("text/html", b'<script type="application/ld+json">'
                                        b'{"@type":"VideoObject", "embedUrl":"https://cdn1.lewdteen.com/ts/abcdef/ts.m3u8"}'
                                        b"</script>"),
                "/videos/abc/example/fp.html": ("text/html", f"<script>var OLID = '{token}';</script>".encode()),
                "/vid/deadbeef.vid": ("application/octet-stream", body),
            })
            self.window._url.setText("https://lewdteen.com/videos/abc/example/")
            self.window._inspect.click()
            self._wait_until_idle()
            self.assertEqual(self.window._media.count(), 2, self.window._status.text())
            self.assertFalse(self.window._media.currentData()["hls"])

            destination = fixture / "result.mp4"
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(destination), ""),
            ):
                self.window._download.click()
            self._wait_until_idle()
            self.assertEqual(self.window._status.text(), "Video saved.")
            self.assertEqual(destination.read_bytes(), body)

    @unittest.skipUnless(find_spec("av") and find_spec("m3u8"), "HLS dependencies are required")
    def test_find_and_save_hls_through_desktop_worker(self):
        import av
        from .test_hls import _video

        with TemporaryDirectory() as directory:
            fixture = Path(directory)
            self._configure_worker(fixture, {
                "/": ("text/html", b'<script type="application/ld+json">'
                      b'{"@type":"VideoObject", "embedUrl":"http://media.example/video.m3u8"}</script>'),
                "/video.m3u8": ("application/vnd.apple.mpegurl",
                                b"#EXTM3U\n#EXTINF:0.1,\npart.ts\n#EXT-X-ENDLIST\n"),
                "/part.ts": ("video/mp2t", _video("mpegts")),
            })
            self.window._url.setText("http://page.example/")
            self.window._inspect.click()
            self._wait_until_idle()
            self.assertIn("HLS → MP4", self.window._media.itemText(0), self.window._status.text())

            destination = fixture / "result.mp4"
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(destination), ""),
            ):
                self.window._download.click()
            self._wait_until_idle()
            self.assertEqual(self.window._status.text(), "Video saved.")
            with av.open(destination) as output:
                self.assertEqual(len(output.streams.video), 1)
                self.assertEqual(len(output.streams.audio), 1)
            self.assertEqual(list(fixture.glob(".ai-support-*")), [])

            raced_destination = fixture / "raced.mp4"
            self.window._process.started.connect(lambda: raced_destination.write_bytes(b"existing"))
            with patch(
                "ai_support.video_downloader.window.QFileDialog.getSaveFileName",
                return_value=(str(raced_destination), ""),
            ):
                self.window._download.click()
            self._wait_until_idle()
            self.assertIn("already exists", self.window._status.text())
            self.assertEqual(raced_destination.read_bytes(), b"existing")
            self.assertEqual(list(fixture.glob(".ai-support-*")), [])

    def test_closing_cancels_the_worker_and_removes_partial_output(self):
        from PySide6.QtCore import QProcess
        from ai_support.video_downloader.window import _Job

        with TemporaryDirectory() as parent:
            stage = TemporaryDirectory(dir=parent)
            partial = Path(stage.name) / "media"
            partial.write_bytes(b"partial")
            job = _Job(
                {"action": "inspect", "url": "http://127.0.0.1/"},
                stage,
                Path(parent) / "video.mp4",
            )
            self.window._process.started.connect(self.window.close)
            self.window._start_job(job, 10, "Testing shutdown")
            self._wait_until_idle()
            self.app.processEvents()
            self.assertFalse(self.window.isVisible())
            self.assertEqual(self.window._process.state(), QProcess.ProcessState.NotRunning)
            self.assertFalse(partial.exists())
            self.assertFalse(job.destination.exists())

    def _wait_until_idle(self):
        deadline = monotonic() + 10
        while self.window._job is not None and monotonic() < deadline:
            self.app.processEvents()
            sleep(0.01)
        self.assertIsNone(self.window._job, self.window._status.text())

    def _configure_worker(self, fixture, routes):
        from PySide6.QtCore import QProcessEnvironment

        (fixture / "sitecustomize.py").write_text(
            f"""
import re
import socket
import ssl
from http_fixture import FixtureSocket, resolved_ipv4, response_bytes

routes = {routes!r}

class RoutedSocket(FixtureSocket):
    def makefile(self, mode):
        path = self.request.split(b" ", 2)[1].decode("ascii")
        if path not in routes:
            self.response.write(response_bytes({{}}, status="404 Not Found"))
            self.response.seek(0)
            return super().makefile(mode)
        kind, body = routes[path]
        headers = {{"Content-Type": kind}}
        status = "200 OK"
        requested = re.search(br"(?im)^range: bytes=([0-9]+)-([0-9]+)", self.request)
        if requested:
            start, end = map(int, requested.groups())
            total = len(body)
            end = min(end, total - 1)
            headers.update({{"Content-Range": f"bytes {{start}}-{{end}}/{{total}}", "ETag": '"fixture-version"'}})
            body = body[start:end+1]
            status = "206 Partial Content"
        headers["Content-Length"] = str(len(body))
        self.response.write(response_bytes(headers, body, status))
        self.response.seek(0)
        return super().makefile(mode)

def resolve(host, port, *, type):
    return [resolved_ipv4("93.184.216.34", port)]

def connect(address, *, timeout):
    return RoutedSocket(b"")

class FixtureTls:
    def wrap_socket(self, transport, *, server_hostname):
        return transport

socket.getaddrinfo = resolve
socket.create_connection = connect
ssl.create_default_context = lambda *, cafile=None: FixtureTls()
ssl.SSLContext = lambda protocol: FixtureTls()
""",
            encoding="utf-8",
        )
        environment = QProcessEnvironment.systemEnvironment()
        test_path = Path(__file__).resolve().parents[1]
        paths = [str(fixture), str(test_path), environment.value("PYTHONPATH")]
        environment.insert("PYTHONPATH", os.pathsep.join(path for path in paths if path))
        self.window._process.setProcessEnvironment(environment)
