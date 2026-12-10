import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skyte_tools.crawler.public_http import HttpStatusError
from skyte_tools.video_downloader import DownloadError
from skyte_tools.video_downloader.media.download import download_to_stage

from http_fixture import FixtureSocket, resolved_ipv4, response_bytes


class DownloadTests(unittest.TestCase):
    def test_streams_video_to_staging_file(self):
        body = b"\x00\x00\x00\x18ftypisom" + b"x" * (128 * 1024)
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            self._download(stage, body)
            self.assertEqual(stage.read_bytes(), body)

    def test_rejects_html_disguised_as_video(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(DownloadError, "video header"):
                self._download(Path(directory) / "media", b"<html>not a video</html>")

    def test_download_cannot_overwrite_existing_file(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            stage.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                self._download(stage, b"\x00\x00\x00\x18ftypisom")
            self.assertEqual(stage.read_bytes(), b"existing")

    def test_resumes_an_interrupted_direct_video_with_a_strong_etag(self):
        body = b"\x00\x00\x00\x18ftypisom" + b"fixture"
        headers = {"Content-Type": "video/mp4", "Content-Length": str(len(body)), "ETag": '"video"'}
        first = FixtureSocket(response_bytes(headers, body[:12]))
        tail_headers = dict(headers, **{
            "Content-Length": str(len(body) - 12),
            "Content-Range": f"bytes 12-{len(body) - 1}/{len(body)}",
        })
        resumed = FixtureSocket(response_bytes(tail_headers, body[12:], status="206 Partial Content"))
        with (
            TemporaryDirectory() as directory,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=[first, resumed]),
        ):
            stage = Path(directory) / "media"
            download_to_stage("http://fixture.example/video.mp4", stage, ".mp4")
            self.assertEqual(stage.read_bytes(), body)
        self.assertIn(f"Range: bytes=12-{len(body) - 1}".encode(), resumed.request)
        self.assertIn(b'If-Match: "video"', resumed.request)

    def test_restarts_a_direct_video_when_the_server_ignores_range_requests(self):
        body = b"\x00\x00\x00\x18ftypisom" + b"fixture"
        headers = {"Content-Type": "video/mp4", "Content-Length": str(len(body)), "ETag": '"video"'}
        first = FixtureSocket(response_bytes(headers, body[:12]))
        ignored = FixtureSocket(response_bytes(headers, body))
        complete = FixtureSocket(response_bytes(headers, body))
        with (
            TemporaryDirectory() as directory,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=[first, ignored, complete]),
        ):
            stage = Path(directory) / "media"
            download_to_stage("http://fixture.example/video.mp4", stage, ".mp4")
            self.assertEqual(stage.read_bytes(), body)
        self.assertIn(b"Range: bytes=12-", ignored.request)
        self.assertNotIn(b"Range:", complete.request)

    def test_large_declared_video_reaches_bounded_range_recovery(self):
        prefix = bytes.fromhex("000000186674797069736f6d")
        first = FixtureSocket(response_bytes({
            "Content-Type": "video/mp4", "Content-Length": str(12 * 1024**3), "ETag": '"large"',
        }, prefix))
        denied = []

        def connect(_address, *, timeout):
            if not first.request:
                return first
            response = FixtureSocket(response_bytes({}, status="403 Forbidden"))
            denied.append(response)
            return response

        with (
            TemporaryDirectory() as directory,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=connect),
        ):
            stage = Path(directory) / "media"
            with self.assertRaises(HttpStatusError) as raised:
                download_to_stage("http://fixture.example/large.mp4", stage, ".mp4")
            self.assertEqual(raised.exception.status, 403)
            self.assertEqual(stage.read_bytes(), prefix)
        self.assertIn(b"Range: bytes=12-", b"".join(response.request for response in denied))
        self.assertLessEqual(len(denied), 3)

    def test_desktop_worker_reports_blocked_destination_without_qt(self):
        result = subprocess.run(
            [sys.executable, "-m", "skyte_tools.video_downloader", "--worker"],
            input=json.dumps({"action": "inspect", "url": "http://127.0.0.1/"}),
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        self.assertIn("non-public", json.loads(result.stdout)["error"])

    def test_browser_referrer_stays_on_the_media_origin(self):
        body = b"\x00\x00\x00\x18ftypisom"
        initial = FixtureSocket(response_bytes(
            {"Location": "https://other.example/clip"}, status="302 Found",
        ))
        redirected = FixtureSocket(response_bytes({"Content-Type": "video/mp4", "Content-Length": "12"}, body))
        with (
            TemporaryDirectory() as work,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=[initial, redirected]),
            patch("ssl.SSLContext") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda socket, **options: socket
            download_to_stage(
                "https://media.example/clip", Path(work) / "media", ".mp4", referer="https://player.example/",
            )
        self.assertIn(b"Referer: https://player.example/\r\n", initial.request)
        self.assertNotIn(b"Referer", redirected.request)

    def _download(self, stage: Path, body: bytes) -> None:
        transport = FixtureSocket(response_bytes(
            {"Content-Type": "video/mp4", "Content-Length": str(len(body))}, body,
        ))
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", return_value=transport),
        ):
            download_to_stage("http://fixture.example/video.mp4", stage, ".mp4")
