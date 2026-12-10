"""Discover public media requested during playback in an isolated Chromium context."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, sync_playwright

from ai_support.crawler import DestinationBlocked, MediaCandidate
from ai_support.crawler.public_http import MAX_URL_LENGTH, remaining

from ...network.egress import EngineUnavailable, HttpsProxy, proxy_environment

_MAX_CANDIDATES = 25
_BROWSER_ARGS = (
    "--disable-background-networking",
    "--disable-quic",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
)
_START_PLAYBACK = """
(() => {
    const seen = new WeakSet();
    const start = () => {
        for (const media of document.querySelectorAll("video")) {
            if (seen.has(media)) continue;
            seen.add(media);
            media.muted = true;
            media.play().catch(() => {});
        }
    };
    document.addEventListener("DOMContentLoaded", start);
    new MutationObserver(start).observe(document, {subtree: true, childList: true});
})();
"""


@dataclass(frozen=True)
class Discovery:
    candidates: tuple[MediaCandidate, ...]
    referers: dict[str, str]
    discovered: bool


@contextmanager
def browser_context(proxy: HttpsProxy, deadline: float):
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, chromium_sandbox=True, proxy=proxy.browser_settings(),
                args=list(_BROWSER_ARGS), env=proxy_environment(os.environ),
                timeout=max(1, int(remaining(deadline) * 1000)),
            )
            try:
                context = browser.new_context(
                    service_workers="block", accept_downloads=False, ignore_https_errors=True,
                    proxy=proxy.browser_settings(),
                )
                try:
                    context.route("**/*", _route)
                    context.route_web_socket("**/*", lambda route: route.close())
                    context.add_init_script(_START_PLAYBACK)
                    yield context
                finally:
                    context.close()
            finally:
                browser.close()
    except BrowserError:
        raise EngineUnavailable("Chromium could not run. Check the matching Playwright browser installation.") from None


def _origin(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        if (
            parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.port not in (None, 443) or len(url) > MAX_URL_LENGTH
            or any(char.isspace() or not char.isprintable() or char == "\\" for char in url)
        ):
            return None
        return urlunsplit(("https", parts.netloc, "/", "", ""))
    except ValueError:
        return None


def _route(route) -> None:
    parts = urlsplit(route.request.url)
    if parts.scheme != "https" or parts.username is not None or len(route.request.url) > MAX_URL_LENGTH:
        route.abort()
    else:
        route.continue_()


def inspect(url: str, *, proxy: HttpsProxy, deadline: float) -> Discovery:
    if _origin(url) is None:
        raise DestinationBlocked("Chromium requires a public HTTPS page on port 443.")
    candidates = {}
    referers = {}
    discovered = False
    last_candidate = 0.0
    with browser_context(proxy, deadline) as context:
        page = context.new_page()
        context.on("page", lambda popup: popup.close())

        def observe(response):
            nonlocal discovered, last_candidate
            media_url = response.url
            content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            candidate = MediaCandidate(media_url, content_type)
            if not (
                content_type.startswith("video/") or candidate.is_hls
                or content_type == "application/dash+xml" or response.request.resource_type == "media"
            ):
                return
            discovered = True
            if not 200 <= response.status < 300 or _origin(media_url) is None or media_url in candidates:
                return
            if len(candidates) >= _MAX_CANDIDATES:
                return
            if content_type not in ("video/mp4", "video/webm") and not candidate.is_hls:
                return
            candidates[media_url] = candidate
            last_candidate = monotonic()
            referer = _origin(response.request.headers.get("referer", ""))
            if referer is not None:
                referers[media_url] = referer

        page.on("response", observe)
        denied_before = proxy.denials
        try:
            navigation = page.goto(url, wait_until="commit", timeout=max(1, int((deadline - monotonic()) * 1000)))
            if navigation is not None and navigation.status in (401, 403, 407):
                raise DestinationBlocked("The browser page requires authorization.")
        except BrowserTimeout:
            pass
        except BrowserError:
            if proxy.denials != denied_before:
                raise DestinationBlocked("The browser page redirected to a blocked destination.") from None
            raise EngineUnavailable("Chromium could not open the video page.") from None
        while monotonic() < deadline - 0.2 and len(candidates) < _MAX_CANDIDATES:
            if last_candidate and monotonic() - last_candidate >= 0.6:
                break
            page.wait_for_timeout(100)
    if not candidates and monotonic() < deadline:
        proxy.check_budget()
    return Discovery(tuple(candidates.values()), referers, discovered)
