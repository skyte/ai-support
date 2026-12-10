# Page Crawler

Read public pages through a Python library or a local MCP server. Install from the repository root with Python 3.12 or newer.

## Connect an MCP client

Install the local MCP server in the Python environment the client will use.

```sh
python -m pip install -e ".[crawler-mcp]"
```

Set the client's stdio command to that Python executable and pass `-m skyte_tools.crawler_mcp`. This Codex example uses a Windows virtual environment.

```toml
[mcp_servers.page-crawler]
command = 'C:\path\to\skyte-tools\.venv\Scripts\python.exe'
args = ["-m", "skyte_tools.crawler_mcp"]
tool_timeout_sec = 45
```

Call `read_page` with a public HTTP(S) `url`. It returns the final page URL without query or fragment, the title, the page text, a `truncated` flag, and the response `source`. `max_chars` defaults to 24,000 and accepts values from 1 to 80,000. Destination policy, HTTP errors, and timeouts surface as tool errors.

Install Chromium support for pages that need JavaScript. Use the same Python environment.

```sh
python -m pip install -e ".[crawler-mcp,crawler-browser]"
python -m playwright install chromium
```

Pass `mode="browser"` for a public HTTPS page. The crawler uses a fresh headless Chromium context with its native browser identity, verified TLS, and the public-only HTTPS proxy. Browser mode reads the rendered body after initial page load and a short wait for text. A site's access rules still apply. The MCP client receives page content as untrusted text.

When a Reddit post permalink returns no readable text or refuses access, the crawler can read Reddit's public post embed. The result uses `source="reddit_embed"` and links to the embed. This contains the post content exposed by the embed, while the discussion remains on Reddit. [Reddit Embeds](https://support.reddithelp.com/hc/en-us/articles/360043033532-How-do-I-embed-a-Reddit-post-or-comment-in-an-article-or-other-publication)

## Use the crawler library

Install the base package with `python -m pip install -e .`. The library uses the Python standard library.

```python
from skyte_tools.crawler import read_page

page = read_page("https://example.com/")
print(page.title, page.text)
print(f"Media candidates: {len(page.media)}")
```

`read_page` returns the final URL, title, normalized text, and media candidates. It inspects static HTML and recognizes direct video and HLS responses. HTML discovery reads video elements, Open Graph metadata, JSON-LD `VideoObject.contentUrl`, and `VideoObject.embedUrl` when it points to a known media extension. Candidates are untrusted and may require separate requests or capabilities. Callers can catch `CrawlError` and its subclass `DestinationBlocked`.

The transport accepts public HTTP(S) URLs on default ports, checks DNS answers and redirects, and connects to a validated address. It bounds HTML to 2 MiB and follows at most five redirects. Time limits are checked around network I/O. Callers needing a hard wall-clock deadline, including during OS DNS resolution, should isolate the call in a worker process.

## Network and content boundaries

- Accept public HTTP(S) destinations. Apply the same outbound policy to redirects, browser subresources, extraction requests, and media manifests and segments. Deny loopback, private, link-local, and other non-public destinations across IPv4 and IPv6. Enforce the policy at the connection or network boundary so DNS changes cannot bypass it. Disable paths whose network access cannot be constrained. [OWASP SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- Use isolated, non-persistent browser contexts. Enable Chromium sandboxing explicitly because Playwright defaults `chromium_sandbox` to false. Playwright routing misses requests intercepted by service workers. Enforce outbound restrictions independently of browser routing. [Playwright BrowserContext](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-route) · [Playwright browser launch options](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch)
- Treat page text, metadata, scripts, and media as untrusted input. Keep credentials, cookies, and URL query strings out of logs.

The standalone crawler library verifies HTTPS certificates by default. The crawler owns the shared public HTTP transport and HTTPS proxy. The MCP server supervises each page read in a separate worker process.

[Development and tests](../engineering.md)
