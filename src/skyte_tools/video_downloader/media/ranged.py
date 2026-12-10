"""Transfer the player's large MP4 in independently verified HTTP byte ranges."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
import re
from typing import BinaryIO

from skyte_tools.crawler.public_http import ByteRange, HttpStatusError, RangeUnavailable, TransferInterrupted

from .. import DownloadError
from ..network.http import open_download_url
from .formats import is_player_media
from .transfer import Transfer

_INITIAL_BYTES = 64 * 1024
_BLOCK_BYTES = 16 * 1024 * 1024
_MAX_WORKERS = 3
_MAX_ATTEMPTS = 3
_CONTENT_RANGE = re.compile(r"bytes ([0-9]{1,18})-([0-9]{1,18})/([0-9]{1,18})")
_STRONG_ETAG = re.compile(r'"[!#-\x7e]*"')


@dataclass(frozen=True)
class _Representation:
    url: str
    size: int
    etag: str


def download_player_mp4(url: str, stage: Path, *, deadline: float, transfer: Transfer) -> None:
    first_end = _INITIAL_BYTES - 1
    with stage.open("xb+") as file:
        version = _copy_range(url, ByteRange(0, first_end), file, deadline, transfer)
        if not is_player_media(version.url):
            raise DownloadError("The fallback video redirected to an unexpected destination.")
        next_offset = file.tell()
        file.truncate()
        file.seek(0)
        prefix = file.read(12)
        if len(prefix) < 12 or prefix[4:8] != b"ftyp":
            raise DownloadError("The fallback response did not contain an MP4 header.")
    _fill_ranges(stage, next_offset, version, deadline, transfer)


def resume_direct_video(
    url: str, stage: Path, *, length: str, etag: str, deadline: float, transfer: Transfer,
    open_url=open_download_url,
) -> bool:
    if not re.fullmatch(r"[0-9]{1,18}", length) or not _STRONG_ETAG.fullmatch(etag):
        return False
    size = int(length)
    offset = stage.stat().st_size
    if not 12 <= offset < size:
        return False
    try:
        _fill_ranges(stage, offset, _Representation(url, size, etag), deadline, transfer, open_url)
    except RangeUnavailable:
        return False
    return True


def _fill_ranges(
    stage: Path, next_offset: int, version: _Representation, deadline: float,
    transfer: Transfer, open_url=open_download_url,
) -> None:
    def fetch_block(start: int) -> None:
        end = min(start + _BLOCK_BYTES, version.size) - 1
        # Each worker owns a file descriptor and writes only its assigned range.
        with stage.open("r+b") as output:
            _copy_range(
                version.url, ByteRange(start, end, version.etag), output, deadline, transfer, version,
                open_url,
            )

    offsets = iter(range(next_offset, version.size, _BLOCK_BYTES))
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        pending = {pool.submit(fetch_block, offset) for offset in islice(offsets, _MAX_WORKERS)}
        errors = []
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            errors = [future.exception() for future in done if not future.cancelled()]
            if any(error is not None for error in errors):
                for future in pending:
                    future.cancel()
                finished, _ = wait(pending)
                errors.extend(future.exception() for future in finished if not future.cancelled())
                break
            pending.update(pool.submit(fetch_block, offset) for offset in islice(offsets, len(done)))
    # A range that stopped on a terminal error must prevent recovery of a concurrently expired range.
    retryable = None
    for error in errors:
        if error is None:
            continue
        if not (
            isinstance(error, (RangeUnavailable, TransferInterrupted))
            or isinstance(error, HttpStatusError) and error.status in (404, 410)
        ):
            raise error
        retryable = retryable or error
    if retryable is not None:
        raise retryable


def _copy_range(
    url: str, requested: ByteRange, file: BinaryIO, deadline: float, transfer: Transfer,
    previous: _Representation | None = None, open_url=open_download_url,
) -> _Representation:
    for attempt in range(_MAX_ATTEMPTS):
        written = 0
        try:
            with open_url(url, deadline=deadline, byte_range=requested) as (final_url, response):
                match = _CONTENT_RANGE.fullmatch(response.headers.get("Content-Range", ""))
                etag = response.headers.get("ETag", "")
                if match is None or not _STRONG_ETAG.fullmatch(etag):
                    raise DownloadError("The CDN returned an invalid video range or version.")
                start, end, total = (int(value) for value in match.groups())
                version = _Representation(final_url, total, etag)
                if previous is not None and version != previous:
                    raise DownloadError("The video changed during download.")
                if start != requested.start or end < start or end != min(requested.end, total - 1):
                    raise DownloadError("The CDN returned a different byte range than requested.")
                if previous is None:
                    transfer.start_file(total)
                file.seek(start)
                for chunk in transfer.chunks(response, max_bytes=end - start + 1, deadline=deadline):
                    count = file.write(chunk)
                    written += count
                    transfer.advance(count)
                if file.tell() != end + 1:
                    raise TransferInterrupted("The CDN returned an incomplete video range.")
                return version
        except TransferInterrupted:
            if attempt + 1 == _MAX_ATTEMPTS:
                raise
            transfer.advance(-written)
    raise AssertionError("A video range must finish or raise")
