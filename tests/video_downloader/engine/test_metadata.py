from importlib.util import find_spec
import unittest
from unittest.mock import patch

from skyte_tools.crawler import MediaCandidate
from skyte_tools.video_downloader.engine.metadata import describe_media

from http_fixture import FixtureSocket, resolved_ipv4, response_bytes


class MediaMetadataTests(unittest.TestCase):
    def test_reads_size_and_encoded_filename_from_media_headers(self):
        response = FixtureSocket(response_bytes({
            "Content-Type": "video/mp4",
            "Content-Length": "1048576",
            "Content-Disposition": "attachment; filename*=UTF-8''City%20Tour.mp4",
        }))
        result = self._describe(MediaCandidate("http://fixture.example/video.mp4"), [response])
        self.assertIn(b"HEAD /video.mp4 HTTP/1.1", response.request)
        self.assertEqual(result["name"], "City Tour")
        self.assertEqual(result["filename"], "City Tour.mp4")
        self.assertEqual(result["size"], 1048576)
        self.assertFalse(result["estimated_size"])

    def test_uses_get_headers_when_the_host_rejects_head(self):
        rejected = FixtureSocket(response_bytes({}, status="405 Method Not Allowed"))
        served = FixtureSocket(response_bytes({
            "Content-Type": "video/mp4",
            "Content-Length": "4000",
            "Content-Disposition": 'attachment; filename="../../NUL.mp4"',
        }))
        result = self._describe(MediaCandidate("http://fixture.example/video.mp4"), [rejected, served])
        self.assertIn(b"GET /video.mp4 HTTP/1.1", served.request)
        self.assertEqual(result["filename"], "_NUL.mp4")
        self.assertEqual(result["size"], 4000)

    def test_uses_page_metadata_and_leaves_size_unknown_when_the_probe_fails(self):
        responses = [FixtureSocket(response_bytes({}, status="404 Not Found")) for _ in range(2)]
        candidate = MediaCandidate("http://fixture.example/video.mp4", title="A recording: summer / 2026")
        result = self._describe(candidate, responses)
        self.assertEqual(result["filename"], "A recording summer 2026.mp4")
        self.assertIsNone(result["size"])

    @unittest.skipUnless(find_spec("av") and find_spec("m3u8"), "HLS dependencies are required")
    def test_estimates_hls_size_from_the_selected_variants_bitrate(self):
        master = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1600000,AVERAGE-BANDWIDTH=800000\nselected.m3u8\n"
        media = b"#EXTM3U\n#EXTINF:5,\npart.ts\n#EXT-X-ENDLIST\n"
        headers = {"Content-Type": "application/vnd.apple.mpegurl"}
        responses = [FixtureSocket(response_bytes(headers, body)) for body in (master, media)]
        result = self._describe(MediaCandidate("http://fixture.example/master.m3u8"), responses)
        self.assertEqual(result["size"], 500_000)
        self.assertTrue(result["estimated_size"])

    def _describe(self, candidate, responses):
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=responses),
        ):
            return describe_media([candidate], "Page title")[0]
