"""Job-wide download pacing and progress shared by all media transfer paths."""

from collections.abc import Callable, Iterator
from http.client import HTTPResponse
from threading import Event, Lock
from time import monotonic, sleep

from ai_support.crawler.public_http import read_chunks, remaining

MB_BYTES = 1_000_000
MIN_RATE = MB_BYTES // 100
MAX_RATE = 10_000 * MB_BYTES
_PROGRESS_INTERVAL = 0.25
_MAX_CHUNK = 64 * 1024


class Transfer:
    def __init__(self, limit: int = 0, report: Callable[[dict], None] | None = None):
        if type(limit) is not int or (limit != 0 and not MIN_RATE <= limit <= MAX_RATE):
            raise ValueError("Invalid download speed limit")
        self.limit = limit
        self._report = report
        self._lock = Lock()
        self._next_read = 0.0
        self._started = monotonic()
        self._last_report = 0.0
        self._received = 0
        self._total: int | None = None
        self._segments = 0
        self._segments_done = 0

    def chunks(self, response: HTTPResponse, *, max_bytes: int, deadline: float) -> Iterator[bytes]:
        chunk_size = min(_MAX_CHUNK, self.limit // 4) if self.limit else _MAX_CHUNK
        for chunk in read_chunks(response, max_bytes=max_bytes, deadline=deadline, chunk_size=chunk_size):
            self.pace(len(chunk), deadline)
            yield chunk

    def pace(self, size: int, deadline: float, stopped: Event | None = None) -> None:
        if not self.limit:
            return
        with self._lock:
            self._next_read = max(self._next_read, monotonic()) + size / self.limit
            scheduled = self._next_read
        while (delay := scheduled - monotonic()) > 0:
            timeout = min(delay, remaining(deadline))
            if stopped is None:
                sleep(timeout)
            elif stopped.wait(timeout):
                raise OSError("The relay was closed.")
        remaining(deadline)

    def start_file(self, total: int | None) -> None:
        with self._lock:
            self._total = total
            self._received = 0
            self._segments = 0
            self._segments_done = 0
            self._started = monotonic()
            self._emit(force=True)

    def start_segments(self, segments: int) -> None:
        with self._lock:
            self._segments = segments
            self._emit(force=True)

    def advance(self, byte_count: int) -> None:
        if self._report is not None:
            with self._lock:
                self._received += byte_count
                self._emit()

    def segment_finished(self) -> None:
        with self._lock:
            self._segments_done += 1
            self._emit()

    def processing(self) -> None:
        with self._lock:
            self._emit(force=True, processing=True)

    def resolving(self) -> None:
        if self._report is not None:
            self._report({"resolving": True})

    def _emit(self, *, force: bool = False, processing: bool = False) -> None:
        now = monotonic()
        if self._report is None or (not force and now - self._last_report < _PROGRESS_INTERVAL):
            return
        elapsed = now - self._started
        completed, total = self._received, self._total
        if self._segments:
            completed, total = self._segments_done, self._segments
        self._report({
            "received": self._received,
            "total_bytes": self._total,
            "rate": self._received / elapsed if elapsed > 0 else 0,
            "fraction": min(1.0, completed / total) if total else None,
            "eta_seconds": elapsed * (total - completed) / completed if total and 0 < completed < total else None,
            "processing": processing,
        })
        self._last_report = now
