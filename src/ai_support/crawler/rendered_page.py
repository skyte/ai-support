"""Read text from a public HTTPS page after rendering it in Chromium."""

from playwright.sync_api import Error as BrowserError, Route, TimeoutError as BrowserTimeout

from .chromium import open_browser_context
from .egress import HttpsProxy
from .page import Page
from .public_http import CrawlError, DestinationBlocked, HttpStatusError, _parse_target, remaining

_NETWORK_BYTES = 16 * 1024 * 1024


def read_rendered_page(url: str, *, deadline: float, max_chars: int) -> Page:
    target = _parse_target(url)
    if not target.tls:
        raise DestinationBlocked("Browser mode requires a public HTTPS URL.")
    with HttpsProxy(deadline=deadline, max_bytes=_NETWORK_BYTES) as proxy:
        try:
            with open_browser_context(proxy, deadline, channel="chromium") as context:
                context.route("**/*", _route)
                page = context.new_page()
                context.on("page", lambda popup: popup.close())
                response = page.goto(url, wait_until="domcontentloaded", timeout=remaining(deadline) * 1000)
                if response is None:
                    raise CrawlError("The browser did not receive a page response.")
                if not 200 <= response.status < 300:
                    raise HttpStatusError(response.status, f"The server returned HTTP {response.status}.")
                mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if mime not in {"text/html", "application/xhtml+xml"}:
                    raise CrawlError("The URL did not return an HTML page.")
                try:
                    page.wait_for_function(
                        "() => Boolean(document.body?.innerText?.trim())",
                        timeout=min(2000, remaining(deadline) * 1000),
                    )
                except BrowserTimeout:
                    pass
                # Allow for two UTF-16 code units per character, then cap the MCP result in Python.
                snapshot = page.evaluate(
                    """limit => ({
                        url: location.href,
                        title: document.title.slice(0, 1000),
                        text: (document.body?.innerText || "").trim().slice(0, limit)
                    })""",
                    2 * (max_chars + 1),
                )
        except BrowserTimeout:
            raise CrawlError("The browser page exceeded its time limit.") from None
        except BrowserError as error:
            proxy.check_budget()
            if "net::ERR_CERT_" in error.message:
                raise CrawlError("The browser could not verify the page's TLS certificate.") from None
            if "net::ERR_TUNNEL_CONNECTION_FAILED" in error.message and proxy.denials:
                raise DestinationBlocked("The browser encountered a blocked destination.") from None
            raise CrawlError(
                "Chromium could not read the page. Check the URL, TLS certificate, and Chromium installation."
            ) from None
        proxy.check_budget()
    final = _parse_target(snapshot["url"])
    if not final.tls:
        raise DestinationBlocked("The rendered page is outside the public HTTPS policy.")
    return Page(final.url, snapshot["title"], snapshot["text"], ())


def _route(route: Route) -> None:
    try:
        target = _parse_target(route.request.url)
    except DestinationBlocked:
        route.abort()
        return
    if target.tls and route.request.method in {"GET", "HEAD"}:
        route.continue_()
    else:
        route.abort()
