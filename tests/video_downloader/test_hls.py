import io
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ai_support.crawler import DestinationBlocked, read_page
from ai_support.video_downloader import DownloadError
from ai_support.video_downloader.media.download import download_to_stage

from http_fixture import FixtureSocket, resolved_ipv4, response_bytes

_PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
_HOST = "http://fixture.example"


def _video(format_name, options=None):
    import av

    data = io.BytesIO()
    with av.open(data, mode="w", format=format_name, options=options) as output:
        stream = output.add_stream("h264", rate=25, options={"preset": "ultrafast", "tune": "zerolatency"})
        stream.width = stream.height = 32
        stream.pix_fmt = "yuv420p"
        audio = output.add_stream("aac", rate=48000)
        audio.layout = "mono"
        for _ in range(3):
            frame = av.VideoFrame(32, 32, "yuv420p")
            for plane in frame.planes:
                plane.update(bytes([128]) * plane.buffer_size)
            samples = av.AudioFrame(format="fltp", layout="mono", samples=1024)
            samples.sample_rate = 48000
            samples.planes[0].update(bytes(samples.planes[0].buffer_size))
            output.mux(stream.encode(frame))
            output.mux(audio.encode(samples))
        output.mux(stream.encode())
        output.mux(audio.encode())
    return data.getvalue()


@unittest.skipUnless(find_spec("av") and find_spec("m3u8"), "video-downloader extra is required")
class HlsTests(unittest.TestCase):
    def test_discovers_structured_playlist_and_remuxes_master_variant(self):
        stream = _video("mpegts")
        split_at = (len(stream) // 2 // 188) * 188
        routes = [
            ("text/html", b'<script type="application/ld+json">'
                          b'{"@type":"VideoObject", "embedUrl":"/master.m3u8"}</script>'),
            (_PLAYLIST_TYPE, b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=200\nlow.m3u8"
                             b"\n#EXT-X-STREAM-INF:BANDWIDTH=400\nhigh/main.m3u8\n"),
            (_PLAYLIST_TYPE, b"#EXTM3U\n#EXTINF:0.1,\npart1.ts\n#EXTINF:0.1,\npart2.ts\n#EXT-X-ENDLIST\n"),
            ("video/mp2t", stream[:split_at]),
            ("video/mp2t", stream[split_at:]),
        ]
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            sockets = self._sockets(routes)
            with (
                patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
                patch("socket.create_connection", side_effect=sockets),
            ):
                page = read_page(f"{_HOST}/page")
                self.assertEqual(len(page.media), 1)
                self.assertTrue(page.media[0].is_hls)
                download_to_stage(page.media[0].url, stage, ".mp4")
            self._assert_mp4(stage)
        self.assertIn(b"GET /high/main.m3u8 HTTP/1.1", sockets[2].request)
        self.assertIn(b"GET /high/part1.ts HTTP/1.1", sockets[3].request)
        self.assertTrue(all(transport.closed for transport in sockets))

    def test_remuxes_fragmented_mp4_with_initialization_section(self):
        fragmented = _video("mp4", {"movflags": "empty_moov+frag_keyframe+default_base_moof"})
        fragment_start = fragmented.index(b"moof") - 4
        routes = [
            (_PLAYLIST_TYPE, b'#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-MAP:URI="init.mp4"'
                             b"\n#EXTINF:0.1,\npart.m4s\n#EXT-X-ENDLIST\n"),
            ("video/mp4", fragmented[:fragment_start]),
            ("video/mp4", fragmented[fragment_start:]),
        ]
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            self._download(routes, stage, f"{_HOST}/manifest")
            self._assert_mp4(stage)

    def test_tries_the_next_variant_and_retries_an_interrupted_segment(self):
        stream = _video("mpegts")
        sockets = self._sockets([
            (_PLAYLIST_TYPE, b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=400\nhigh.m3u8"
                             b"\n#EXT-X-STREAM-INF:BANDWIDTH=200\nlow.m3u8\n"),
            (_PLAYLIST_TYPE, b"#EXTM3U\n#EXTINF:0.1,\npart.ts\n#EXT-X-ENDLIST\n"),
            ("video/mp2t", stream),
        ])
        sockets.insert(1, FixtureSocket(response_bytes({}, status="404 Not Found")))
        sockets.insert(3, FixtureSocket(response_bytes(
            {"Content-Length": str(len(stream))}, stream[:188],
        )))
        with (
            TemporaryDirectory() as directory,
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", side_effect=sockets),
        ):
            stage = Path(directory) / "media"
            download_to_stage(f"{_HOST}/master.m3u8", stage, ".mp4")
            self._assert_mp4(stage)
        self.assertIn(b"GET /low.m3u8 HTTP/1.1", sockets[2].request)
        for transport in sockets[3:]:
            self.assertIn(b"GET /part.ts HTTP/1.1", transport.request)

    def test_blocks_private_segment_before_opening_a_connection(self):
        routes = [(_PLAYLIST_TYPE, b"#EXTM3U\n#EXTINF:5,\nhttp://127.0.0.1/part.ts\n#EXT-X-ENDLIST\n")]
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            with self.assertRaises(DestinationBlocked):
                self._download(routes, stage, f"{_HOST}/manifest.m3u8", private_resource=True)
            self.assertEqual(list(stage.parent.iterdir()), [])

    def test_rejects_encrypted_playlist_before_opening_key_or_segment(self):
        routes = [(_PLAYLIST_TYPE, b'#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key"'
                                  b"\n#EXTINF:5,\npart.ts\n#EXT-X-ENDLIST\n")]
        with TemporaryDirectory() as directory:
            stage = Path(directory) / "media"
            with self.assertRaisesRegex(DownloadError, "Encrypted"):
                self._download(routes, stage, f"{_HOST}/manifest.m3u8")
            self.assertFalse(stage.exists())

    def _download(self, routes, stage, url, *, private_resource=False):
        records = [[resolved_ipv4("93.184.216.34")] for _ in routes]
        if private_resource:
            records.append([resolved_ipv4("127.0.0.1")])
        sockets = self._sockets(routes)
        with (
            patch("socket.getaddrinfo", side_effect=records),
            patch("socket.create_connection", side_effect=sockets),
        ):
            download_to_stage(url, stage, ".mp4")

    def _sockets(self, routes):
        return [
            FixtureSocket(response_bytes({"Content-Type": kind, "Content-Length": str(len(body))}, body))
            for kind, body in routes
        ]

    def _assert_mp4(self, stage):
        import av

        with av.open(stage) as output:
            self.assertIn("mp4", output.format.name)
            self.assertEqual(len(output.streams.audio), 1)
            self.assertEqual(len(list(output.decode(video=0))), 3)
