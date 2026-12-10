from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest

if not find_spec("av"):
    raise unittest.SkipTest("The video-downloader extra is required")

import av

from skyte_tools.video_downloader import DownloadError
from skyte_tools.video_downloader.media.mux import stage_tracks

from ..media_fixture import make_track


class MuxTests(unittest.TestCase):
    def test_preserves_decodable_streams_and_their_relative_start_times(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            video, audio, output = (directory / name for name in ("video", "audio", "media"))
            video.write_bytes(make_track("video"))
            audio.write_bytes(make_track("audio", offset=4800))
            stage_tracks([(video, ("video",)), (audio, ("audio",))], output, ".mp4",
                         deadline=monotonic() + 5)
            with av.open(output) as media:
                self.assertEqual(len(media.streams.video), 1)
                self.assertEqual(len(media.streams.audio), 1)
                v, a = media.streams.video[0], media.streams.audio[0]
                self.assertAlmostEqual(float(a.start_time * a.time_base - v.start_time * v.time_base), 0.079, places=2)
                self.assertEqual(len(list(media.decode(video=0))), 10)
            with av.open(output) as media:
                self.assertGreater(len(list(media.decode(audio=0))), 0)
                self.assertGreaterEqual(media.duration, 390_000)

    def test_fails_when_a_selected_track_is_missing(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            video, output = (directory / name for name in ("video", "media"))
            video.write_bytes(make_track("video"))
            with self.assertRaisesRegex(DownloadError, "missing a selected track"):
                stage_tracks([(video, ("video", "audio"))], output, ".mp4",
                             deadline=monotonic() + 5)
