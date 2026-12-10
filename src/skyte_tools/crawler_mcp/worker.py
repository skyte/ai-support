"""Run one page read in a process owned by the MCP server."""

import json
import re
import sys
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

from skyte_tools.crawler import CrawlError, Page, read_page
from skyte_tools.crawler.public_http import HttpStatusError, _parse_target

_REDDIT_POST_PATH = re.compile(r"/r/[a-zA-Z0-9_]+/comments/[a-zA-Z0-9]+(?:/[^/]+)?/?")
_REDDIT_PAGE_HOSTS = {"reddit.com", "www.reddit.com"}
_REDDIT_EMBED_HOST = "embed.reddit.com"
_REDDIT_BLOCK_NOTICE = "you've been blocked by network security"


class UnreadablePage(CrawlError):
    """The server responded without readable page content."""


def read(url: str, mode: str, max_chars: int) -> dict:
    deadline = monotonic() + 30
    source = "page"
    try:
        page = _read_primary_page(url, mode, max_chars, deadline)
        _require_readable_text(page)
    except (UnreadablePage, HttpStatusError) as error:
        if isinstance(error, HttpStatusError) and error.status != 403:
            raise
        embed_url = _reddit_embed_url(url)
        if embed_url is None:
            raise
        try:
            page = read_page(embed_url, deadline=deadline)
            if urlsplit(page.url).hostname != _REDDIT_EMBED_HOST:
                raise UnreadablePage("Reddit redirected the embed to another host.")
            _require_readable_text(page)
        except CrawlError as embed_error:
            raise UnreadablePage(f"{error} Reddit's public embed could not be read. {embed_error}") from None
        source = "reddit_embed"

    parts = urlsplit(page.url)
    return {
        "url": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
        "title": page.title[:500],
        "text": page.text[:max_chars],
        "truncated": len(page.text) > max_chars,
        "source": source,
    }


def _read_primary_page(url: str, mode: str, max_chars: int, deadline: float) -> Page:
    if mode == "static":
        return read_page(url, deadline=deadline)
    try:
        from skyte_tools.crawler.rendered_page import read_rendered_page
    except ModuleNotFoundError as error:
        if error.name != "playwright":
            raise
        raise CrawlError("Install the crawler-browser extra and Chromium to use browser mode.") from None
    return read_rendered_page(url, deadline=deadline, max_chars=max(max_chars, len(_REDDIT_BLOCK_NOTICE)))


def _require_readable_text(page: Page) -> None:
    if not page.text.strip():
        if page.media and not page.title:
            raise CrawlError("The URL returned media without readable page text.")
        raise UnreadablePage("The page contained no readable text.")
    notice = page.text[:len(_REDDIT_BLOCK_NOTICE)].casefold()
    if notice == _REDDIT_BLOCK_NOTICE and urlsplit(page.url).hostname in _REDDIT_PAGE_HOSTS | {_REDDIT_EMBED_HOST}:
        raise UnreadablePage("Reddit blocked the page request through network security.")


def _reddit_embed_url(url: str) -> str | None:
    target = _parse_target(url)
    if not target.tls or target.host not in _REDDIT_PAGE_HOSTS:
        return None
    path = urlsplit(target.url).path
    if not _REDDIT_POST_PATH.fullmatch(path):
        return None
    return urlunsplit(("https", _REDDIT_EMBED_HOST, path, "", ""))


def main() -> None:
    request = json.load(sys.stdin)
    try:
        result = read(**request)
    except CrawlError as error:
        result = {"error": str(error)}
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
