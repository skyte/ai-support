"""Save a selected rendition and retry an expired media URL once."""

from pathlib import Path
from time import monotonic

from ai_support.crawler.public_http import HttpStatusError, remaining

from .. import DownloadError
from ..job_policy import INSPECT_SECONDS, MAX_VIDEO_BYTES
from ..media.download import download_to_stage
from ..media.transfer import Transfer
from ..network.egress import HttpsProxy
from .discovery import refresh_source
from .extractors import load_yt_dlp
from .source import Source, revalidate_original_page


def save_source(
    source: Source, stage: Path, extension: str, *, deadline: float, transfer: Transfer, browser: bool = False,
) -> None:
    if extension != source.extension:
        raise DownloadError(f"Choose a filename ending in {source.extension} for this video.")
    if stage.exists() or stage.is_symlink():
        raise FileExistsError
    try:
        _transfer(source, stage, deadline, transfer)
        return
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise

    stage.unlink(missing_ok=True)
    transfer.resolving()
    inspection_deadline = min(deadline, monotonic() + INSPECT_SECONDS)
    match = source if source.strategy == "yt-dlp" else refresh_source(source, inspection_deadline, browser=browser)
    if match is None:
        raise DownloadError("The selected video could not be matched. Find videos again before saving.")
    remaining(deadline)
    try:
        _transfer(match, stage, deadline, transfer)
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise
        raise DownloadError("The selected video is still unavailable. Find videos again before saving.") from None


def _transfer(source: Source, stage: Path, deadline: float, transfer: Transfer) -> None:
    if source.strategy == "yt-dlp":
        ytdlp = load_yt_dlp()
        transfer.resolving()
        verified_url = revalidate_original_page(source.page_url, source.url, deadline)
        with HttpsProxy(
            deadline=deadline, max_bytes=2 * MAX_VIDEO_BYTES + ytdlp.INSPECT_NETWORK_BYTES, pace=transfer.pace,
        ) as proxy:
            ytdlp.save(verified_url, source.identity, stage, source.extension, proxy=proxy, deadline=deadline, transfer=transfer)
    elif source.strategy == "browser":
        download_to_stage(
            source.url, stage, source.extension, transfer=transfer, deadline=deadline, referer=source.referer,
        )
    else:
        download_to_stage(source.url, stage, source.extension, transfer=transfer, deadline=deadline)
