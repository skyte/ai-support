"""Static page reading and media discovery."""

from dataclasses import dataclass
from html.parser import HTMLParser
import json
from time import monotonic
from urllib.parse import urljoin, urlsplit

from .public_http import MAX_URL_LENGTH, CrawlError, open_public_url, read_chunks

_MAX_HTML_BYTES = 2 * 1024 * 1024
_MAX_CANDIDATES = 25
_IGNORED = {"script", "style", "template", "noscript"}
_VIDEO_PROPERTIES = {"og:video", "og:video:url", "og:video:secure_url"}
_HLS_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl", "audio/x-mpegurl"}
_EMBED_SUFFIXES = (".m3u8", ".mp4", ".webm")


@dataclass(frozen=True)
class MediaCandidate:
    url: str
    content_type: str | None = None
    title: str | None = None

    @property
    def is_hls(self) -> bool:
        content_type = (self.content_type or "").split(";", 1)[0].strip().lower()
        return content_type in _HLS_TYPES or urlsplit(self.url).path.lower().endswith(".m3u8")


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    text: str
    media: tuple[MediaCandidate, ...]


def read_page(url: str, *, verify_tls: bool = True, deadline: float | None = None) -> Page:
    """Read static HTML or identify a directly served video at a public URL."""
    deadline = min(deadline, monotonic() + 30) if deadline is not None else monotonic() + 30
    with open_public_url(url, deadline=deadline, verify_tls=verify_tls) as (final_url, response):
        content_type = response.headers.get_content_type()
        candidate = MediaCandidate(final_url, content_type)
        if content_type.startswith("video/") or candidate.is_hls:
            return Page(final_url, "", "", (candidate,))
        if content_type not in {"text/html", "application/xhtml+xml"}:
            raise CrawlError("The URL did not return an HTML page or a video.")
        body = b"".join(read_chunks(response, max_bytes=_MAX_HTML_BYTES, deadline=deadline))
        charset = response.headers.get_content_charset() or "utf-8"
        try:
            html = body.decode(charset, errors="replace")
        except (LookupError, UnicodeError):
            html = body.decode("utf-8", errors="replace")
    parser = _PageParser(final_url)
    parser.feed(html)
    parser.close()
    return Page(final_url, " ".join(parser.title), " ".join(parser.text), tuple(parser.media.values()))


class _PageParser(HTMLParser):
    def __init__(self, url: str):
        super().__init__()
        self.url = url
        self.title: list[str] = []
        self.text: list[str] = []
        self.media: dict[str, MediaCandidate] = {}
        self._ignored: list[str] = []
        self._inside_title = False
        self._inside_video = False
        self._video_title: str | None = None
        self._inside_structured_data = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script" and not self._ignored:
            self._inside_structured_data = values.get("type") == "application/ld+json"
        if tag in _IGNORED:
            self._ignored.append(tag)
        if self._ignored:
            return
        if tag == "title":
            self._inside_title = True
        elif tag == "video":
            self._inside_video = True
            self._video_title = values.get("title")
            self._add_media(values.get("src"), values.get("type"), self._video_title)
        elif tag == "source" and self._inside_video:
            self._add_media(values.get("src"), values.get("type"), self._video_title)
        elif tag == "meta" and values.get("property") in _VIDEO_PROPERTIES:
            self._add_media(values.get("content"))

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside_structured_data = False
        if self._ignored:
            if tag == self._ignored[-1]:
                self._ignored.pop()
        elif tag == "title":
            self._inside_title = False
        elif tag == "video":
            self._inside_video = False
            self._video_title = None

    def handle_data(self, data: str) -> None:
        if self._inside_structured_data:
            self._read_structured_media(data)
        if self._ignored:
            return
        text = " ".join(data.split())
        if text:
            (self.title if self._inside_title else self.text).append(text)

    def _read_structured_media(self, data: str) -> None:
        try:
            pending = [json.loads(data)]
        except (ValueError, RecursionError):
            return
        while pending and len(self.media) < _MAX_CANDIDATES:
            entry = pending.pop()
            if isinstance(entry, list):
                pending.extend(reversed(entry))
            elif isinstance(entry, dict):
                object_type = entry.get("@type")
                if object_type == "VideoObject" or (isinstance(object_type, list) and "VideoObject" in object_type):
                    name = entry.get("name")
                    title = name if isinstance(name, str) else None
                    source = entry.get("contentUrl")
                    if isinstance(source, str):
                        self._add_media(source, title=title)
                    embed = entry.get("embedUrl")
                    if isinstance(embed, str):
                        try:
                            if urlsplit(embed).path.lower().endswith(_EMBED_SUFFIXES):
                                self._add_media(embed, title=title)
                        except ValueError:
                            pass
                pending.extend(reversed(entry.values()))

    def _add_media(self, source: str | None, content_type: str | None = None, title: str | None = None) -> None:
        if not source or len(source) > MAX_URL_LENGTH or len(self.media) >= _MAX_CANDIDATES:
            return
        try:
            url = urljoin(self.url, source.strip())
            scheme = urlsplit(url).scheme
        except ValueError:
            return
        if scheme in {"http", "https"} and len(url) <= MAX_URL_LENGTH:
            content_type = content_type[:100] if content_type else None
            title = (title.strip()[:500] if title else "") or None
            current = self.media.get(url)
            if current is not None:
                content_type = current.content_type or content_type
                title = current.title or title
            self.media[url] = MediaCandidate(url, content_type, title)
