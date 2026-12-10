"""Discover MP4s exposed through public fallback player frames."""

import base64
import re
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

from ai_support.crawler import CrawlError, MediaCandidate, Page
from ai_support.crawler.public_http import read_chunks

from .http import open_download_url

_PAGE_PATH = re.compile(r"/videos/[^/]+/[^/]+/?")
_PLAYLIST_PATH = re.compile(r"/ts/[a-fA-F0-9]+/ts\.m3u8")
_MEDIA_PATH = re.compile(r"/vid/[a-fA-F0-9]+\.vid")
_PLAYER_SOURCE = re.compile(r"""\b(?:var|const|let)\s+OLID\s*=\s*(['"])([A-Za-z0-9+/=]+)\1""")


def is_player_media(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and (parts.hostname or "").startswith("cdn1.")
            and parts.username is None
            and parts.port in (None, 443)
            and _MEDIA_PATH.fullmatch(parts.path) is not None
        )
    except ValueError:
        return False


def player_media_identity(url: str) -> tuple[str, str] | None:
    if not is_player_media(url):
        return None
    parts = urlsplit(url)
    return parts.hostname or "", parts.path


def find_player_source(page: Page, *, deadline: float | None = None) -> MediaCandidate | None:
    parts = urlsplit(page.url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host or not _PAGE_PATH.fullmatch(parts.path):
        return None
    cdn = "cdn1." + host.removeprefix("www.")
    playlists = (urlsplit(candidate.url) for candidate in page.media if candidate.is_hls)
    if not any(item.hostname == cdn and _PLAYLIST_PATH.fullmatch(item.path) for item in playlists):
        return None

    frame_path = parts.path.rstrip("/") + "/fp.html"
    frame = urlunsplit(("https", host, frame_path, "", ""))
    deadline = min(deadline, monotonic() + 10) if deadline is not None else monotonic() + 10
    with open_download_url(frame, deadline=deadline) as (final_url, response):
        if urlsplit(final_url).hostname != host:
            raise CrawlError("The fallback player redirected away from the video site.")
        body = b"".join(read_chunks(response, max_bytes=64 * 1024, deadline=deadline))
    match = _PLAYER_SOURCE.search(body.decode("utf-8", errors="replace"))
    if not match:
        raise CrawlError("The fallback player did not expose a video source.")
    try:
        # The public player reverses this base64 string and assigns it to the video source.
        source = base64.b64decode(match[2][::-1], validate=True).decode("ascii")
    except ValueError:
        raise CrawlError("The fallback player returned an invalid video source.") from None
    if not is_player_media(source) or urlsplit(source).hostname != cdn:
        raise CrawlError("The fallback player returned an unexpected video destination.")
    return MediaCandidate(source, "video/mp4")
