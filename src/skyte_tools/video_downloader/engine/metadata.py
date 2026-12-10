"""Best-effort size and filename hints for discovered media."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePosixPath
import re
from time import monotonic
import unicodedata
from urllib.parse import unquote, urlsplit

from skyte_tools.crawler import CrawlError, DestinationBlocked, MediaCandidate
from skyte_tools.crawler.public_http import ByteRange, HttpStatusError, content_length

from .. import DownloadError
from ..network.http import media_opener
from ..media.formats import is_player_media, suggested_extension

_MEDIA_SUFFIXES = {".mp4", ".webm", ".m3u8", ".vid", ".mov", ".m4v"}
_GENERIC_NAMES = {"video", "index", "master", "playlist", "stream", "media", "download", "file", "play", "ts", "hls"}
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.IGNORECASE)


def describe_media(
    candidates: list[MediaCandidate], page_title: str, *, deadline: float | None = None,
    referers: dict[str, str] | None = None,
) -> list[dict]:
    sources = [(candidate, extension) for candidate in candidates if (extension := suggested_extension(candidate))]
    deadline = min(deadline, monotonic() + 8) if deadline is not None else monotonic() + 8
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(
            lambda source: _describe(*source, page_title, deadline, (referers or {}).get(source[0].url)), sources,
        ))


def _describe(candidate: MediaCandidate, extension: str, page_title: str, deadline: float, referer: str | None) -> dict:
    size = None
    estimated = False
    header_name = None
    error = None
    open_url = media_opener(candidate.url, referer)
    try:
        if candidate.is_hls:
            from ..media.hls import estimate_size

            size = estimate_size(candidate.url, deadline, open_url)
            estimated = size is not None
        else:
            size, header_name = _probe_file(candidate.url, deadline, extension, open_url)
    except (CrawlError, DownloadError, OSError, ArithmeticError, ValueError) as failure:
        error = failure

    url_name = safe_filename_stem(unquote(PurePosixPath(urlsplit(candidate.url).path).name))
    if url_name.lower() in _GENERIC_NAMES or re.fullmatch(r"[a-fA-F0-9_-]+", url_name):
        url_name = ""
    filename = PurePosixPath(header_name.replace("\\", "/")).name if header_name else ""
    name = safe_filename_stem(filename) or safe_filename_stem(candidate.title) or url_name or safe_filename_stem(page_title) or "Video"
    return {
        "url": candidate.url,
        "extension": extension,
        "hls": candidate.is_hls,
        "name": name,
        "filename": name + extension,
        "size": size,
        "estimated_size": estimated,
        "probe_error": error,
    }


def _probe_file(url: str, deadline: float, extension: str, open_url) -> tuple[int | None, str | None]:
    def headers(response):
        if response.headers.get_content_type() != f"video/{extension[1:]}" and not is_player_media(url):
            raise DownloadError("The source did not return supported video.")
        return content_length(response), response.headers.get_filename()

    try:
        with open_url(url, deadline=deadline, head=True) as (_, response):
            size, name = headers(response)
    except DestinationBlocked:
        raise
    except (CrawlError, DownloadError) as error:
        if isinstance(error, HttpStatusError) and error.status in (401, 403, 407):
            raise
        # Some media hosts only expose metadata on GET. Close after reading the headers.
        with open_url(url, deadline=deadline) as (_, response):
            size, name = headers(response)
    if size:
        return size, name
    try:
        with open_url(url, deadline=deadline, byte_range=ByteRange(0, 0)) as (_, response):
            result = re.fullmatch(r"bytes 0-0/([1-9][0-9]{0,17})", response.headers.get("Content-Range", ""))
            return (int(result[1]) if result else None), response.headers.get_filename() or name
    except CrawlError:
        return None, name


def safe_filename_stem(value: str | None) -> str:
    if not value:
        return ""
    normalized = unicodedata.normalize("NFC", value)
    safe = "".join(
        " " if char in '<>:"/\\|?*' else char
        for char in normalized
        if not unicodedata.category(char).startswith("C")
    )
    stem = " ".join(safe.split()).strip(" .")
    suffix = PurePosixPath(stem).suffix
    if suffix.lower() in _MEDIA_SUFFIXES:
        stem = stem[:-len(suffix)].rstrip(" .")
    stem = stem.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip(" .")
    if _RESERVED.fullmatch(stem.split(".", 1)[0].rstrip()):
        stem = "_" + stem
    return stem
