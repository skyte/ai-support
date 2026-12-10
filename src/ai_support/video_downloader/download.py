"""Download direct video into a job-owned staging file."""

from http.client import HTTPResponse
from pathlib import Path
from time import monotonic
from typing import BinaryIO
from urllib.parse import urlsplit

from ai_support.crawler import MediaCandidate
from ai_support.crawler.public_http import TransferInterrupted, content_length

from . import DownloadError
from .http import media_opener
from .player_frame import is_player_media
from .transfer import Transfer

DOWNLOAD_SECONDS = 30 * 60
_MAX_VIDEO_BYTES = 1024 * 1024 * 1024
_EXTENSIONS = {"video/mp4": ".mp4", "video/webm": ".webm"}


def suggested_extension(candidate: MediaCandidate) -> str | None:
    if candidate.is_hls:
        return ".mp4"
    content_type = (candidate.content_type or "").split(";", 1)[0].strip().lower()
    suffix = Path(urlsplit(candidate.url).path).suffix.lower()
    if content_type and content_type != "application/octet-stream":
        return _EXTENSIONS.get(content_type)
    if suffix == ".mpd":
        return None
    return suffix if suffix in _EXTENSIONS.values() else ".mp4"


def download_timeout(limit: int) -> int:
    return DOWNLOAD_SECONDS + (2 * _MAX_VIDEO_BYTES + limit - 1) // limit if limit else DOWNLOAD_SECONDS


def download_to_stage(
    url: str, stage: Path, extension: str, *, transfer: Transfer | None = None, deadline: float | None = None,
    referer: str | None = None,
) -> None:
    transfer = transfer if transfer is not None else Transfer()
    if deadline is None:
        deadline = monotonic() + download_timeout(transfer.limit)
    open_url = media_opener(url, referer)
    if referer is None and is_player_media(url):
        if extension != ".mp4":
            raise DownloadError("Choose a filename ending in .mp4 for this video.")
        from .ranged import download_player_mp4

        download_player_mp4(url, stage, deadline=deadline, max_bytes=_MAX_VIDEO_BYTES, transfer=transfer)
        return
    with open_url(url, deadline=deadline) as (final_url, response):
        content_type = response.headers.get_content_type()
        if MediaCandidate(final_url, content_type).is_hls or MediaCandidate(url).is_hls:
            if extension != ".mp4":
                raise DownloadError("Choose a filename ending in .mp4 for this stream.")
            from .hls import download_hls

            download_hls(
                final_url, response, stage, deadline=deadline, max_bytes=_MAX_VIDEO_BYTES, transfer=transfer,
                open_url=open_url,
            )
            return
        _check_format(content_type, extension)
        with stage.open("xb") as file:
            try:
                _copy_direct(response, file, extension, deadline, transfer)
                return
            except TransferInterrupted:
                length = response.headers.get("Content-Length", "")
                etag = response.headers.get("ETag", "")

    from .ranged import resume_direct_video

    if resume_direct_video(
        final_url, stage, length=length, etag=etag, deadline=deadline, max_bytes=_MAX_VIDEO_BYTES, transfer=transfer,
        open_url=open_url,
    ):
        return
    with open_url(final_url, deadline=deadline) as (_, response):
        _check_format(response.headers.get_content_type(), extension)
        with stage.open("wb") as file:
            _copy_direct(response, file, extension, deadline, transfer)


def _check_format(content_type: str, extension: str) -> None:
    actual_extension = _EXTENSIONS.get(content_type)
    if actual_extension is None:
        raise DownloadError("The selected source did not return a direct MP4 or WebM video.")
    if extension != actual_extension:
        raise DownloadError(f"Choose a filename ending in {actual_extension} for this video.")


def _copy_direct(response: HTTPResponse, file: BinaryIO, extension: str, deadline: float, transfer: Transfer) -> None:
    transfer.start_file(content_length(response))
    prefix = bytearray()
    for chunk in transfer.chunks(response, max_bytes=_MAX_VIDEO_BYTES, deadline=deadline):
        if len(prefix) < 12:
            prefix.extend(chunk[:12 - len(prefix)])
            if len(prefix) == 12 and not _has_video_header(prefix, extension):
                raise DownloadError("The response did not contain the expected video header.")
        transfer.advance(file.write(chunk))
    if not _has_video_header(prefix, extension):
        raise DownloadError("The response did not contain the expected video header.")


def _has_video_header(prefix: bytearray, extension: str) -> bool:
    if extension == ".mp4":
        return len(prefix) >= 12 and prefix[4:8] == b"ftyp"
    return prefix.startswith(b"\x1a\x45\xdf\xa3")
