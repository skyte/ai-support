import base64
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import call, patch
from urllib.parse import urlsplit

from skyte_tools.crawler import CrawlError, MediaCandidate, Page
from skyte_tools.crawler.public_http import ByteRange, open_public_url, read_chunks
from skyte_tools.video_downloader import DownloadError
from skyte_tools.video_downloader.media.download import download_to_stage
from skyte_tools.video_downloader.engine.extractors.player import find_player_source

from http_fixture import FixtureSocket, resolved_ipv4, response_bytes

_PAGE = "https://bdsmship.com/videos/example/a-video/"
_MEDIA = "https://cdn1.bdsmship.com/vid/abcdef.vid"
_MP4 = b"\x00\x00\x00\x18ftypisom" + b"fixture"
_ETAG = '"video-version"'


def _range_socket(body, *, start=0, expected_length=None, etag=_ETAG):
    length = len(body) if expected_length is None else expected_length
    headers = {
        "Content-Type": "application/octet-stream",
        "Content-Length": str(length),
        "Content-Range": f"bytes {start}-{start + length - 1}/{len(_MP4)}",
        "ETag": etag,
    }
    return FixtureSocket(response_bytes(headers, body, status="206 Partial Content"))


class PlayerFallbackTests(unittest.TestCase):
    def test_reads_public_player_frame(self):
        source, transport = self._find_source(_MEDIA)
        self.assertEqual(source, MediaCandidate(_MEDIA, "video/mp4"))
        self.assertIn(b"GET /videos/example/a-video/fp.html HTTP/1.1", transport.request)

    def test_recognizes_the_same_player_on_another_site(self):
        source, transport = self._find_source(
            "https://cdn1.other.example/vid/abcdef.vid",
            page="https://other.example/videos/example/a-video/",
        )
        self.assertEqual(source, MediaCandidate("https://cdn1.other.example/vid/abcdef.vid", "video/mp4"))
        self.assertIn(b"Host: other.example", transport.request)

    def test_rejects_an_unexpected_media_host(self):
        with self.assertRaisesRegex(CrawlError, "unexpected video destination"):
            self._find_source("https://cdn1.bdsmship.com.example.org/vid/abcdef.vid")

    def test_rejects_the_other_sites_cdn(self):
        with self.assertRaisesRegex(CrawlError, "unexpected video destination"):
            self._find_source("https://cdn1.lewdteen.com/vid/abcdef.vid")

    def test_leaves_other_sites_to_the_generic_crawler(self):
        with patch("socket.getaddrinfo") as resolve:
            page = Page("https://example.org/videos/example/a-video/", "", "", (
                MediaCandidate("https://external.example/playlist.m3u8"),
            ))
            self.assertIsNone(find_player_source(page))
        resolve.assert_not_called()

    def test_downloads_octet_stream_mp4_without_certificate_verification(self):
        transport = _range_socket(_MP4)
        with (
            TemporaryDirectory() as directory,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34", 443)]),
            patch("socket.create_connection", return_value=transport),
            patch("ssl.SSLContext") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda sock, **_: sock
            stage = Path(directory) / "media"
            download_to_stage(_MEDIA, stage, ".mp4")
            self.assertEqual(stage.read_bytes(), _MP4)
        context.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
        self.assertFalse(context.return_value.check_hostname)
        self.assertEqual(context.return_value.verify_mode, ssl.CERT_NONE)
        context.return_value.wrap_socket.assert_called_once_with(transport, server_hostname="cdn1.bdsmship.com")

    def test_retries_only_the_interrupted_range(self):
        body = _MP4[12:]
        first = _range_socket(_MP4[:12])
        broken = _range_socket(body[:2], start=12, expected_length=len(body))
        resumed = _range_socket(body, start=12)
        with (
            TemporaryDirectory() as directory,
            patch("skyte_tools.video_downloader.media.ranged._INITIAL_BYTES", 12),
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34", 443)]),
            patch("socket.create_connection", side_effect=[first, broken, resumed]),
            patch("ssl.SSLContext") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda sock, **_: sock
            stage = Path(directory) / "media"
            download_to_stage(_MEDIA, stage, ".mp4")
            self.assertEqual(stage.read_bytes(), _MP4)
        for transport in (broken, resumed):
            self.assertIn(f"Range: bytes=12-{len(_MP4) - 1}".encode(), transport.request)
            self.assertIn(f"If-Match: {_ETAG}".encode(), transport.request)

    def test_rejects_a_changed_video_version(self):
        first = _range_socket(_MP4[:12])
        changed = _range_socket(_MP4[12:], start=12, etag='"other-version"')
        with (
            TemporaryDirectory() as directory,
            patch("skyte_tools.video_downloader.media.ranged._INITIAL_BYTES", 12),
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34", 443)]),
            patch("socket.create_connection", side_effect=[first, changed]),
            patch("ssl.SSLContext") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda sock, **_: sock
            stage = Path(directory) / "media"
            with self.assertRaisesRegex(DownloadError, "changed"):
                download_to_stage(_MEDIA, stage, ".mp4")
            self.assertEqual(stage.read_bytes(), _MP4[:12])

    def test_restores_system_ca_for_a_redirect_to_another_host(self):
        redirect = FixtureSocket(response_bytes({"Location": "https://media.example/video.mp4"}, status="302 Found"))
        media = _range_socket(_MP4)
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34", 443)]),
            patch("socket.create_connection", side_effect=[redirect, media]),
            patch("ssl.create_default_context") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda sock, **_: sock
            deadline = monotonic() + 10
            with open_public_url(
                _MEDIA, deadline=deadline, ca_file="fixture.pem", byte_range=ByteRange(0, len(_MP4) - 1, _ETAG),
            ) as (_, response):
                self.assertEqual(b"".join(read_chunks(response, max_bytes=len(_MP4), deadline=deadline)), _MP4)
        self.assertEqual(context.call_args_list, [call(cafile="fixture.pem"), call(cafile=None)])
        self.assertIn(b"If-Match:", redirect.request)
        self.assertNotIn(b"If-Match:", media.request)

    def _find_source(self, url, *, page=_PAGE):
        encoded = base64.b64encode(url.encode()).decode()[::-1]
        frame = f"<video><source type='video/mp4'></video><script>var OLID = '{encoded}';</script>".encode()
        transport = FixtureSocket(response_bytes({"Content-Type": "text/html"}, frame))
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34", 443)]),
            patch("socket.create_connection", return_value=transport),
            patch("ssl.SSLContext") as context,
        ):
            context.return_value.wrap_socket.side_effect = lambda sock, **_: sock
            playlist = MediaCandidate(f"https://cdn1.{urlsplit(page).hostname}/ts/abcdef/ts.m3u8")
            return find_player_source(Page(page, "", "", (playlist,))), transport
