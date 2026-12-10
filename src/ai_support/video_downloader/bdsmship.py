"""Discover the MP4 from the site's public fallback player frame."""

import base64
import re
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

from ai_support.crawler import CrawlError, MediaCandidate
from ai_support.crawler.public_http import open_public_url, read_chunks

_PAGE_HOST = "bdsmship.com"
_MEDIA_HOST = "cdn1.bdsmship.com"
_PAGE_PATH = re.compile(r"/videos/[^/]+/[^/]+/?")
_MEDIA_PATH = re.compile(r"/vid/[a-fA-F0-9]+\.vid")
_PLAYER_SOURCE = re.compile(r"""\b(?:var|const|let)\s+OLID\s*=\s*(['"])([A-Za-z0-9+/=]+)\1""")


def is_player_media(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and parts.hostname == _MEDIA_HOST
            and parts.username is None
            and parts.port in (None, 443)
            and _MEDIA_PATH.fullmatch(parts.path) is not None
        )
    except ValueError:
        return False


def find_player_source(page_url: str) -> MediaCandidate | None:
    parts = urlsplit(page_url)
    if parts.scheme != "https" or parts.hostname != _PAGE_HOST or not _PAGE_PATH.fullmatch(parts.path):
        return None

    frame_path = parts.path.rstrip("/") + "/fp.html"
    frame = urlunsplit(("https", _PAGE_HOST, frame_path, "", ""))
    deadline = monotonic() + 10
    with open_public_url(frame, deadline=deadline) as (final_url, response):
        if urlsplit(final_url).hostname != _PAGE_HOST:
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
    if not is_player_media(source):
        raise CrawlError("The fallback player returned an unexpected video destination.")
    return MediaCandidate(source, "video/mp4")
