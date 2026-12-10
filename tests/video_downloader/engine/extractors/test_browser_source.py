from contextlib import contextmanager
from importlib.util import find_spec
import socket
from time import monotonic
import unittest
from unittest.mock import patch

from skyte_tools.crawler import DestinationBlocked
from skyte_tools.video_downloader.network.egress import EngineUnavailable, HttpsProxy
from skyte_tools.video_downloader.job_policy import WINDOWS_BROWSER

from tls_fixture import mapped_network, tls_fixture

if not WINDOWS_BROWSER or not find_spec("playwright"):
    raise unittest.SkipTest("The browser integration requires Windows x64 and Playwright")

from playwright.sync_api import Error as BrowserError

from skyte_tools.video_downloader.engine.extractors.browser import browser_context, inspect
from ...media_fixture import make_video

URL = "https://video.fixture/"


class BrowserTests(unittest.TestCase):
    def test_discovers_a_video_request_created_by_javascript(self):
        body = make_video("mp4")
        routes = {
            "/": (200, {"Content-Type": "text/html"}, b"<script>setTimeout(() => fetch('/clip'), 100)</script>"),
            "/clip": (200, {"Content-Type": "video/mp4"}, body),
        }
        with self._fixture(routes) as proxy:
            result = inspect(URL, proxy=proxy, deadline=monotonic() + 8)
        self.assertEqual([candidate.url for candidate in result.candidates], [URL + "clip"])
        self.assertTrue(result.discovered)

    def test_unsupported_media_and_missing_browser_are_distinct(self):
        routes = {
            "/": (200, {"Content-Type": "text/html"}, b"<script>fetch('/manifest')</script>"),
            "/manifest": (200, {"Content-Type": "application/dash+xml"}, b"<MPD/>"),
        }
        with self._fixture(routes) as proxy:
            result = inspect(URL, proxy=proxy, deadline=monotonic() + 3)
            self.assertTrue(result.discovered)
            self.assertEqual(result.candidates, ())
            with patch.dict("os.environ", {"PLAYWRIGHT_BROWSERS_PATH": "missing-chromium-fixture-location"}):
                with self.assertRaises(EngineUnavailable):
                    inspect(URL, proxy=proxy, deadline=monotonic() + 3)

    def test_browser_never_uses_direct_connections_for_redirects_or_subresources(self):
        with _listeners() as (tcp, udp):
            host = f"127.0.0.1:{tcp.getsockname()[1]}"
            html = f"""<script>
                window.attempts = 0;
                fetch('https://{host}/fetch').catch(() => {{}});
                window.attempts++;
                new Image().src = 'https://{host}/image';
                window.attempts++;
                new WebSocket('wss://{host}/socket').onerror = () => {{}};
                window.attempts++;
                const rtc = new RTCPeerConnection({{iceServers: [{{urls: 'stun:127.0.0.1:{udp.getsockname()[1]}'}}]}});
                rtc.createDataChannel('test');
                rtc.createOffer().then(offer => rtc.setLocalDescription(offer));
                window.attempts++;
                navigator.serviceWorker.register('/sw.js').catch(() => {{}});
                window.attempts++;
                </script>"""
            hits = []
            routes = {
                "/": (200, {"Content-Type": "text/html"}, html.encode()),
                "/redirect": (302, {"Location": f"https://{host}/redirected"}, b""),
                "/sw.js": (200, {"Content-Type": "text/javascript"}, b"fetch('https://127.0.0.1/worker')"),
            }
            with self._fixture(routes, hits) as proxy:
                with browser_context(proxy, monotonic() + 8) as context:
                    page = context.new_page()
                    page.goto(URL, timeout=5000)
                    self.assertEqual(page.evaluate("window.attempts"), 5)
                    page.wait_for_timeout(800)
                    self.assertNotIn("/sw.js", hits)
                    self.assertEqual(context.service_workers, [])
                with self.assertRaises(DestinationBlocked):
                    inspect(URL + "redirect", proxy=proxy, deadline=monotonic() + 5)
                self.assertGreater(proxy.denials, 0)
            with self.assertRaises(TimeoutError):
                tcp.accept()
            with self.assertRaises(TimeoutError):
                udp.recv(4096)

    def test_proxy_loss_fails_closed(self):
        with _listeners() as (tcp, _), self._fixture({"/": (200, {"Content-Type": "text/html"}, b"ok")}) as proxy:
            with browser_context(proxy, monotonic() + 5) as context:
                page = context.new_page()
                page.goto(URL, timeout=5000)
                proxy.close()
                with self.assertRaises(BrowserError):
                    page.goto(f"https://127.0.0.1:{tcp.getsockname()[1]}/", timeout=2500)
                with self.assertRaises(TimeoutError):
                    tcp.accept()

    @contextmanager
    def _fixture(self, routes, hits=None):
        def handler(path, _headers):
            if hits is not None:
                hits.append(path)
            return routes.get(path)

        with tls_fixture(handler) as address, mapped_network(address):
            with HttpsProxy(deadline=monotonic() + 20, max_bytes=8 * 1024 * 1024) as proxy:
                yield proxy


@contextmanager
def _listeners():
    with socket.socket() as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
        tcp.bind(("127.0.0.1", 0))
        tcp.listen()
        tcp.settimeout(0.25)
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(0.25)
        yield tcp, udp
