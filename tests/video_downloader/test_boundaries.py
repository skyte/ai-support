"""Check downloader imports and commands in fresh Python processes."""

from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class ImportBoundaryTests(unittest.TestCase):
    def assert_imports_stay_lazy(self, statement, forbidden):
        code = f"""
import sys
{statement}
forbidden = {forbidden!r}
loaded = [name for name in sys.modules if name.split(".")[0] in forbidden or
          any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden)]
assert not loaded, loaded
"""
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_crawler_does_not_import_downloader(self):
        self.assert_imports_stay_lazy(
            "from skyte_tools.crawler import read_page",
            ("skyte_tools.video_downloader", "PySide6", "playwright", "yt_dlp"),
        )

    @unittest.skipUnless(find_spec("PySide6"), "video-downloader extra is required")
    def test_desktop_window_loads_qt_without_worker_workflows(self):
        self.assert_imports_stay_lazy(
            "from skyte_tools.video_downloader.desktop.window import DownloaderWindow\n"
            "assert 'PySide6.QtWidgets' in sys.modules",
            ("skyte_tools.video_downloader.engine", "playwright", "yt_dlp", "av", "m3u8"),
        )

    def test_worker_starts_without_qt_or_eager_optional_engines(self):
        self.assert_imports_stay_lazy(
            "from skyte_tools.video_downloader.engine.worker import run_worker",
            ("PySide6", "playwright", "yt_dlp", "av", "m3u8"),
        )

    def test_worker_rejects_malformed_recipe_through_the_module_entry_point(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            result = subprocess.run(
                [sys.executable, "-m", "skyte_tools.video_downloader", "--worker"],
                input=json.dumps({
                    "action": "download", "source": {"url": "https://media.example/video.mp4"},
                    "stage": str(stage), "extension": ".mp4",
                }),
                capture_output=True, text=True, timeout=10, check=True,
            )
            self.assertEqual(json.loads(result.stdout), {"error": "The desktop job could not be started."})
            self.assertFalse(stage.exists())


    def test_worker_rejects_loopback_through_the_packaging_launcher(self):
        launcher = Path(__file__).resolve().parents[2] / "packaging" / "video_downloader_launcher.py"
        result = subprocess.run(
            [sys.executable, str(launcher), "--worker"],
            input=b'{"action": "inspect", "url": "http://127.0.0.1/"}\n',
            capture_output=True, timeout=10, check=True,
        )
        self.assertEqual(json.loads(result.stdout), {"error": "The destination resolves to a non-public address."})
        self.assertEqual(result.stderr, b"")
