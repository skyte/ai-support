from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from skyte_tools.video_downloader.desktop.job_process import JobProcess
from skyte_tools.video_downloader.job_policy import WINDOWS_BROWSER


@unittest.skipUnless(WINDOWS_BROWSER, "Windows x64 is required")
class JobProcessTests(unittest.TestCase):
    def test_job_terminates_running_worker_and_descendant(self):
        worker_code = """
import pathlib, subprocess, sys
sys.stdin.read(1)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
pathlib.Path(sys.argv[1]).write_text(str(child.pid))
child.wait()
"""
        with TemporaryDirectory() as work, subprocess.Popen(
            [sys.executable, "-c", worker_code, str(Path(work) / "child")], stdin=subprocess.PIPE,
        ) as process:
            job = JobProcess(process.pid)
            try:
                self.assertEqual(job.active(), 1)
                process.stdin.write(b"1")
                process.stdin.flush()
                deadline = monotonic() + 5
                while job.active() < 2 and monotonic() < deadline:
                    sleep(0.01)
                self.assertEqual(job.active(), 2)
                job.terminate()
                process.wait(timeout=5)
                deadline = monotonic() + 5
                while job.active() and monotonic() < deadline:
                    sleep(0.01)
                self.assertEqual(job.active(), 0)
            finally:
                job.close()
                if process.poll() is None:
                    process.kill()

    def test_closing_job_kills_attached_worker(self):
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) as process:
            job = JobProcess(process.pid)
            self.assertIsNone(process.poll())
            job.close()
            process.wait(timeout=5)
