from fractions import Fraction
from importlib.util import find_spec
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest

if not find_spec("av"):
    raise unittest.SkipTest("The video-downloader extra is required")

import av

from ai_support.video_downloader import DownloadError
from ai_support.video_downloader.media.mux import stage_tracks


def make_track(kind, *, fragmented=False, offset=0):
    data = io.BytesIO()
    options = {"movflags": "empty_moov+frag_keyframe+default_base_moof"} if fragmented else None
    with av.open(data, mode="w", format="mp4", options=options) as output:
        if kind == "video":
            stream = output.add_stream("h264", rate=25, options={"preset": "ultrafast", "tune": "zerolatency"})
            stream.width = stream.height = 32
            stream.pix_fmt = "yuv420p"
        else:
            stream = output.add_stream("aac", rate=48000)
            stream.layout = "mono"
        for i in range(10):
            if kind == "video":
                frame = av.VideoFrame(32, 32, "yuv420p")
                for plane in frame.planes:
                    plane.update(bytes([128]) * plane.buffer_size)
                frame.pts = i + offset
                frame.time_base = Fraction(1, 25)
            else:
                frame = av.AudioFrame(format="fltp", layout="mono", samples=1024)
                frame.sample_rate = 48000
                frame.planes[0].update(bytes(frame.planes[0].buffer_size))
                frame.pts = i * 1024 + offset
                frame.time_base = Fraction(1, 48000)
            output.mux(stream.encode(frame))
        output.mux(stream.encode())
    return data.getvalue()


class MuxTests(unittest.TestCase):
    def test_preserves_decodable_streams_and_their_relative_start_times(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            video, audio, output = (directory / name for name in ("video", "audio", "media"))
            video.write_bytes(make_track("video"))
            audio.write_bytes(make_track("audio", offset=4800))
            stage_tracks([(video, ("video",)), (audio, ("audio",))], output, ".mp4",
                         deadline=monotonic() + 5, max_bytes=1024 * 1024)
            with av.open(output) as media:
                self.assertEqual(len(media.streams.video), 1)
                self.assertEqual(len(media.streams.audio), 1)
                v, a = media.streams.video[0], media.streams.audio[0]
                self.assertAlmostEqual(float(a.start_time * a.time_base - v.start_time * v.time_base), 0.079, places=2)
                self.assertEqual(len(list(media.decode(video=0))), 10)
            with av.open(output) as media:
                self.assertGreater(len(list(media.decode(audio=0))), 0)
                self.assertGreaterEqual(media.duration, 390_000)

    def test_fails_when_a_selected_track_or_combined_disk_budget_is_missing(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            video, output = (directory / name for name in ("video", "media"))
            video.write_bytes(make_track("video"))
            with self.assertRaisesRegex(DownloadError, "missing a selected track"):
                stage_tracks([(video, ("video", "audio"))], output, ".mp4",
                             deadline=monotonic() + 5, max_bytes=1024 * 1024)
            with self.assertRaisesRegex(DownloadError, "no space"):
                stage_tracks([(video, ("video",))], output, ".mp4",
                             deadline=monotonic() + 5, max_bytes=video.stat().st_size)
