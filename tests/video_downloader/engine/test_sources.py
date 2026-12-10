import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from skyte_tools.crawler import DestinationBlocked, MediaCandidate, Page
from skyte_tools.crawler.public_http import HttpStatusError
from skyte_tools.video_downloader import DownloadError
from skyte_tools.video_downloader.engine.discovery import inspect_sources
from skyte_tools.video_downloader.engine.save import save_source
from skyte_tools.video_downloader.engine.source import Source
from skyte_tools.video_downloader.media.transfer import Transfer


PAGE = "https://player.example/videos/abc/clip/"
CDN = "https://cdn1.player.example"
OLD = f"{CDN}/vid/abcdef.vid?signature=old"
NEW = f"{CDN}/vid/abcdef.vid?signature=new"


class SourceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.stage = Path(directory.name) / "media"
        self.deadline = monotonic() + 60
        self.progress = []
        self.transfer = Transfer(report=self.progress.append)
        self.source = Source(PAGE, OLD, "player", "mp4")
        for name in ("download_to_stage", "read_page", "find_player_source"):
            module = "save" if name == "download_to_stage" else "discovery"
            patcher = patch(f"skyte_tools.video_downloader.engine.{module}.{name}")
            self.addCleanup(patcher.stop)
            setattr(self, name, patcher.start())
        self.read_page.return_value = Page(PAGE, "Clip", "", ())
        self.find_player_source.return_value = MediaCandidate(NEW, "video/mp4")

    def test_expired_player_asset_is_refreshed_inside_the_same_job(self):
        def download(url, stage, extension, *, deadline, transfer):
            self.assertEqual(deadline, self.deadline)
            self.assertEqual(extension, ".mp4")
            self.assertIs(transfer, self.transfer)
            self.assertEqual(stage, self.stage)
            self.assertFalse(stage.exists())
            if url == OLD:
                stage.write_bytes(b"partial")
                raise HttpStatusError(410, "Expired")
            self.assertEqual(url, NEW)
            stage.write_bytes(b"completed")

        self.download_to_stage.side_effect = download
        self._save()
        self.read_page.assert_called_once()
        self.assertEqual(self.read_page.call_args.args, (PAGE,))
        self.assertLessEqual(self.read_page.call_args.kwargs["deadline"], self.deadline)
        self.assertEqual(self.stage.read_bytes(), b"completed")
        self.assertEqual(self.progress, [{"resolving": True}])

    def test_unrelated_replacements_are_never_transferred(self):
        self.download_to_stage.side_effect = HttpStatusError(404, "Gone")
        self.read_page.return_value = Page(PAGE, "Clip", "", (
            MediaCandidate(NEW, "video/mp4", "Clip"),
            MediaCandidate(f"{CDN}/vid/deadbeef.vid", "video/mp4", "Clip"),
        ))
        self.find_player_source.return_value = MediaCandidate(f"{CDN}/vid/1234.vid", "video/mp4")
        with self.assertRaisesRegex(DownloadError, "could not be matched"):
            self._save()
        self.download_to_stage.assert_called_once()
        self.assertFalse(self.stage.exists())

    def test_expiration_is_re_resolved_once(self):
        self.download_to_stage.side_effect = HttpStatusError(404, "Gone")
        with self.assertRaisesRegex(DownloadError, "still unavailable"):
            self._save()
        self.assertEqual(self.download_to_stage.call_count, 2)
        self.read_page.assert_called_once()

    def test_terminal_failures_are_not_re_resolved(self):
        for error in (DestinationBlocked("Blocked"), HttpStatusError(403, "Denied"), OSError("Disk full")):
            with self.subTest(error=error):
                self.download_to_stage.side_effect = error
                with self.assertRaises(type(error)):
                    self._save()
                self.read_page.assert_not_called()

    def test_worker_recipe_is_bounded_and_round_trips(self):
        long_url = "https://player.example/" + "😀" * 5200
        self.read_page.return_value = Page(PAGE, "x" * 10000, "", (MediaCandidate(long_url, "video/mp4"),))
        with patch("skyte_tools.video_downloader.engine.metadata._probe_file", return_value=(None, None)):
            rows = inspect_sources(PAGE, self.deadline)["media"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(Source.from_command(rows[0]["recipe"]).url, NEW)
        self.assertLess(len(json.dumps(rows, ensure_ascii=False).encode("utf-8")), 64 * 1024)
        with self.assertRaises(DestinationBlocked):
            Source.from_command(dict(rows[0]["recipe"], url=long_url))

    def test_browser_recipe_keeps_the_exact_wire_shape(self):
        payload = {
            "page_url": "https://page.example/",
            "url": "https://media.example/video.mp4?token=fixture",
            "strategy": "browser",
            "rendition": "mp4",
            "identity": [],
            "referer": "https://page.example/",
        }
        source = Source.from_command(payload)
        self.assertEqual(source.to_command(), payload)
        self.assertEqual(json.loads(json.dumps(source.to_command())), payload)

    def _save(self):
        save_source(self.source, self.stage, ".mp4", deadline=self.deadline, transfer=self.transfer)
