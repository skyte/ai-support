from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPResponse
from time import monotonic
import unittest

from ai_support.video_downloader.job_policy import MIN_RATE, download_timeout
from ai_support.video_downloader.media.transfer import Transfer

from http_fixture import FixtureSocket, response_bytes


class TransferTests(unittest.TestCase):
    def test_speed_limit_applies_to_the_sum_of_concurrent_reads(self):
        body = b"x" * 24_000
        rate = 120_000
        shared = Transfer(limit=rate)
        started = monotonic()

        def consume() -> int:
            response = HTTPResponse(FixtureSocket(response_bytes({"Content-Length": str(len(body))}, body)))
            with response:
                response.begin()
                return sum(len(chunk) for chunk in shared.chunks(
                    response, max_bytes=len(body), deadline=started + 5,
                ))

        with ThreadPoolExecutor(max_workers=3) as pool:
            size = sum(future.result() for future in [pool.submit(consume) for _ in range(3)])
        self.assertEqual(size, 3 * len(body))
        self.assertGreaterEqual(monotonic() - started, size / rate)

    def test_minimum_speed_limit_still_fits_the_desktop_job_timer(self):
        self.assertGreater(download_timeout(MIN_RATE), 1024**3 / MIN_RATE)
        self.assertLess(download_timeout(MIN_RATE) * 1000, 2**31 - 1)
