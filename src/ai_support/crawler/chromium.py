"""Isolated Chromium contexts with public-only HTTPS connections."""

from collections.abc import Iterator
from contextlib import contextmanager
import os

from playwright.sync_api import BrowserContext, sync_playwright

from .egress import HttpsProxy, proxy_environment
from .public_http import remaining

_BROWSER_ARGS = (
    "--disable-background-networking",
    "--disable-quic",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
)


@contextmanager
def open_browser_context(
    proxy: HttpsProxy, deadline: float, *, ignore_https_errors: bool = False, channel: str | None = None,
) -> Iterator[BrowserContext]:
    with sync_playwright() as playwright:
        settings = proxy.browser_settings()
        browser = playwright.chromium.launch(
            headless=True, channel=channel, chromium_sandbox=True, proxy=settings,
            args=list(_BROWSER_ARGS), env=proxy_environment(os.environ),
            timeout=max(1, int(remaining(deadline) * 1000)),
        )
        try:
            context = browser.new_context(
                service_workers="block", accept_downloads=False, ignore_https_errors=ignore_https_errors,
                proxy=settings,
            )
            try:
                context.route_web_socket("**/*", lambda route: route.close())
                yield context
            finally:
                context.close()
        finally:
            browser.close()
