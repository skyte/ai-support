from functools import partial
from importlib.util import find_spec
from pathlib import Path
import sys
from time import monotonic
import unittest
from unittest.mock import patch

from skyte_tools.crawler import CrawlError, Page
from skyte_tools.crawler.public_http import HttpStatusError
from skyte_tools.crawler_mcp.worker import read

from http_fixture import FixtureSocket, resolved_ipv4, response_bytes
from tls_fixture import mapped_network, tls_fixture


REDDIT_POST = "https://www.reddit.com/r/fixture/comments/abc123/post_title/"
REDDIT_EMBED = "https://embed.reddit.com/r/fixture/comments/abc123/post_title/"


class PageResultTests(unittest.TestCase):
    def test_bounds_result_and_removes_query_from_source_url(self):
        transport = FixtureSocket(response_bytes(
            {"Content-Type": "text/html"},
            b"<title>Fixture</title><p>Visible content</p><script>hidden</script>",
        ))
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", return_value=transport),
        ):
            result = read("http://fixture.example/page?token=sample", "static", 7)
        self.assertIn(b"GET /page?token=sample HTTP/1.1", transport.request)
        self.assertEqual(result, {
            "url": "http://fixture.example/page",
            "title": "Fixture",
            "text": "Visible",
            "truncated": True,
            "source": "page",
        })

    def test_static_read_preserves_server_refusal(self):
        transport = FixtureSocket(response_bytes({}, status="429 Too Many Requests"))
        with (
            patch("socket.getaddrinfo", return_value=[resolved_ipv4("93.184.216.34")]),
            patch("socket.create_connection", return_value=transport),
        ):
            with self.assertRaises(HttpStatusError) as raised:
                read("http://fixture.example/", "static", 100)
        self.assertEqual(raised.exception.status, 429)

    def test_reads_reddit_embed_when_the_post_page_has_no_text(self):
        with patch("skyte_tools.crawler_mcp.worker.read_page", side_effect=[
            Page(REDDIT_POST, "Reddit", "", ()),
            Page(REDDIT_EMBED, "Embed", "The public post text", ()),
        ]) as read_page:
            result = read(REDDIT_POST + "?tracking=sample", "static", 500)

        self.assertEqual(read_page.call_count, 2)
        self.assertEqual(read_page.call_args.args, (REDDIT_EMBED,))
        self.assertEqual(result["url"], REDDIT_EMBED)
        self.assertEqual(result["text"], "The public post text")
        self.assertEqual(result["source"], "reddit_embed")

    def test_reads_public_embed_when_the_post_page_returns_forbidden(self):
        with patch("skyte_tools.crawler_mcp.worker.read_page", side_effect=[
            HttpStatusError(403, "The server returned HTTP 403."),
            Page(REDDIT_EMBED, "Embed", "The public post text", ()),
        ]):
            result = read(REDDIT_POST, "static", 500)
        self.assertEqual(result["source"], "reddit_embed")
        self.assertEqual(result["text"], "The public post text")

    def test_preserves_authentication_and_rate_limit_errors_without_trying_the_embed(self):
        for status in (401, 429):
            with (
                self.subTest(status=status),
                patch(
                    "skyte_tools.crawler_mcp.worker.read_page",
                    side_effect=HttpStatusError(status, f"The server returned HTTP {status}."),
                ) as read_page,
            ):
                with self.assertRaises(HttpStatusError):
                    read(REDDIT_POST, "static", 500)
                read_page.assert_called_once()

    def test_reports_empty_text_when_there_is_no_public_embed(self):
        url = "https://www.reddit.com.fixture.example/r/fixture/comments/abc123/post_title/"
        with patch("skyte_tools.crawler_mcp.worker.read_page", return_value=Page(url, "Fixture", "", ())) as read_page:
            with self.assertRaisesRegex(CrawlError, "no readable text"):
                read(url, "static", 500)
        read_page.assert_called_once()


@unittest.skipUnless(find_spec("mcp"), "The crawler-mcp extra is required")
class McpProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovers_read_only_tool_and_reports_policy_error(self):
        import anyio
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        config = StdioServerParameters(command=sys.executable, args=["-m", "skyte_tools.crawler_mcp"])
        with anyio.fail_after(15):
            async with stdio_client(config) as (source, sink), ClientSession(source, sink) as session:
                await session.initialize()
                (tool,) = (await session.list_tools()).tools
                self.assertEqual(tool.name, "read_page")
                self.assertTrue(tool.annotations.read_only_hint)

                result = await session.call_tool(tool.name, {"url": "http://127.0.0.1/?token=sample"})
                self.assertTrue(result.is_error)
                self.assertIn("non-public", result.content[0].text)
                self.assertNotIn("token=sample", result.content[0].text)

                result = await session.call_tool(tool.name, {"url": "https://example.com/", "max_chars": 80_001})
                self.assertTrue(result.is_error)


@unittest.skipUnless(find_spec("mcp") and find_spec("playwright"), "The crawler extras are required")
class RenderedPageTests(unittest.TestCase):
    def setUp(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            if not Path(playwright.chromium.executable_path).is_file():
                self.skipTest("Install full Chromium for the rendered page tests")

    def test_renders_javascript_with_native_browser_identity_and_checks_tls(self):
        from skyte_tools.crawler.rendered_page import open_browser_context, read_rendered_page

        user_agents = []

        def handler(_path, headers):
            user_agents.append(headers.get("User-Agent", ""))
            return 200, {"Content-Type": "text/html"}, b"""
                <title>Rendered fixture</title><body><script>
                setTimeout(() => document.body.append("JavaScript content"), 100);
                </script></body>
            """

        with tls_fixture(handler) as address, mapped_network(address):
            with self.assertRaisesRegex(CrawlError, "could not verify"):
                read_rendered_page("https://video.fixture/", deadline=monotonic() + 10, max_chars=500)
            self.assertEqual(user_agents, [])

            # The fixture uses a temporary self-signed certificate.
            context = partial(open_browser_context, ignore_https_errors=True)
            with patch("skyte_tools.crawler.rendered_page.open_browser_context", context):
                result = read("https://video.fixture/", "browser", 500)

        self.assertEqual(result["title"], "Rendered fixture")
        self.assertEqual(result["text"], "JavaScript content")
        self.assertFalse(result["truncated"])
        self.assertIn("Chrome", user_agents[0])


    def test_reports_reddit_network_block_when_the_public_embed_is_unavailable(self):
        block_text = "You've been blocked by network security. File a ticket."

        def rendered_page(_url, *, deadline, max_chars):
            return Page(REDDIT_POST, "", block_text[:max_chars], ())

        with (
            patch("skyte_tools.crawler.rendered_page.read_rendered_page", side_effect=rendered_page),
            patch("skyte_tools.crawler_mcp.worker.read_page", side_effect=HttpStatusError(404, "HTTP 404.")) as read_embed,
        ):
            with self.assertRaisesRegex(CrawlError, r"network security.*public embed.*404"):
                read(REDDIT_POST, "browser", 1)
        self.assertEqual(read_embed.call_args.args, (REDDIT_EMBED,))
