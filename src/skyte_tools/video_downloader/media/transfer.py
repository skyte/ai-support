"""Job-wide download pacing and progress shared by all media transfer paths."""

from collections.abc import Callable, Iterator
from http.client import HTTPResponse
from threading import Event, Lock
from time import monotonic, sleep

from skyte_tools.crawler.public_http import read_chunks, remaining

from ..job_policy import MAX_RATE, MIN_RATE, TRANSFER_CHUNK_BYTES

_PROGRESS_INTERVAL = 0.25


class Transfer:
    def __init__(
        self, limit: int = 0, report: Callable[[dict], None] | None = None, *,
        reserve: Callable[[int], tuple[int, float, float]] | None = None,
    ):
        if type(limit) is not int or (limit != 0 and not MIN_RATE <= limit <= MAX_RATE):
            raise ValueError("Invalid download speed limit")
        self.limit = limit
        self._report = report
        self._lock = Lock()
        self._reserve = reserve
        self._reservation_lock = Lock()
        self._next_read = 0.0
        self._started = monotonic()
        self._last_report = 0.0
        self._received = 0
        self._total: int | None = None
        self._segments = 0
        self._segments_done = 0

    @property
    def shared_pacing(self) -> bool:
        return self._reserve is not None

    def chunks(self, response: HTTPResponse, *, deadline: float, max_bytes: int | None = None) -> Iterator[bytes]:
        chunk_size = min(TRANSFER_CHUNK_BYTES, self.limit // 4) if self.limit else TRANSFER_CHUNK_BYTES
        for chunk in read_chunks(response, max_bytes=max_bytes, deadline=deadline, chunk_size=chunk_size):
            yield from self.paced_chunks(chunk, deadline)

    def paced_chunks(self, data: bytes, deadline: float, stopped: Event | None = None) -> Iterator[bytes]:
        if self._reserve is None:
            if self.limit:
                with self._lock:
                    self._next_read = max(self._next_read, monotonic()) + len(data) / self.limit
                    scheduled = self._next_read
                self._wait_until(scheduled, deadline, stopped)
            yield data
            return

        offset = 0
        while offset < len(data):
            with self._reservation_lock:
                remaining(deadline)
                if stopped is not None and stopped.is_set():
                    raise OSError("The relay was closed.")
                granted, scheduled, paused_for = self._reserve(len(data) - offset)
                if paused_for:
                    with self._lock:
                        self._started += paused_for
                self._wait_until(scheduled, deadline, stopped)
            end = offset + granted
            yield data[offset:end]
            offset = end

    @staticmethod
    def _wait_until(scheduled: float, deadline: float, stopped: Event | None) -> None:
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
