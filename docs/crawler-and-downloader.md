# Crawler and downloader

As of 2026-12-10. Skyte Video Downloader is installed through the `video-downloader` extra and launched with `python -m ai_support.video_downloader`. [pyproject.toml](../pyproject.toml)

## Use the crawler library

Install the base package with `python -m pip install -e .`. The library uses the Python standard library.

```python
from ai_support.crawler import read_page

page = read_page("https://example.com/")
print(page.title, page.text)
print(f"Media candidates: {len(page.media)}")
```

`read_page` returns the final URL, title, normalized text, and media candidates. It inspects static HTML and recognizes direct video and HLS responses. HTML discovery reads video elements, Open Graph metadata, JSON-LD `VideoObject.contentUrl`, and `VideoObject.embedUrl` when it points to a known media extension. Candidates are untrusted and may require separate requests or capabilities. Callers can catch `CrawlError` and its subclass `DestinationBlocked`.

The transport accepts public HTTP(S) URLs on default ports, checks DNS answers and redirects, and connects to a validated address. It bounds HTML to 2 MiB and follows at most five redirects. Time limits are checked around network I/O. Callers needing a hard wall-clock deadline, including during OS DNS resolution, should isolate the call in a worker process.

The desktop downloader streams direct MP4 and WebM responses and remuxes supported HLS to MP4 with FFmpeg through PyAV. Interrupted direct transfers resume using verified byte ranges when the server provides a strong ETag and length. When range resumption is unavailable, the downloader retries the direct transfer once. An expired selected source can be resolved once more when the resolver can identify the same video and rendition. [PyAV installation](https://pyav.basswood.io/docs/stable/overview/installation.html)

The static HLS path tries self-contained variants in bandwidth order and retries interrupted segments separately. It supports finite, unencrypted playlists with MPEG-TS or single-initialization fragmented MP4 segments.

If static inspection finds no usable source, the desktop worker tries yt-dlp 2026.12.06 on HTTPS pages. It supports native MP4 and WebM, selected finite HLS and DASH renditions, and compatible split tracks. The embedded extractor uses an authenticated local proxy that only connects to validated public addresses. Extraction supports sites that work without extra JavaScript runtimes. DRM, sign-in, and live capture are outside this workflow.

On Windows x64, the desktop can use Chromium to observe video requests made during playback when yt-dlp yields no usable source. Install the matched browser after installing the downloader extra.

```sh
python -m playwright install chromium
```

Chromium runs in an isolated context through the same job proxy. The downloader replays public MP4, WebM, or supported HLS requests through its own transport. Media that requires browser session state is unsupported. Static and yt-dlp discovery work when Chromium is absent.

Video downloads use the available disk space and destination filesystem capacity. The desktop stops a download after 30 minutes without progress. The downloader accepts up to 8,192 HLS segments. It fetches pages and media through the public HTTP transport with HTTPS certificate and hostname verification disabled. The standalone crawler library defaults to verified TLS. The [HTTPS verification decision](adr/0001-desktop-https-verification.md) records the compatibility requirement and the risk of substituted page or media content. The downloader publishes only a completed staging file and needs hard-link support on the destination filesystem to prevent overwrites.

The desktop tool remembers the default download folder and the **Limit total download speed** setting. Uncheck it to remove the shared cap during active downloads. The rate is remembered for when you turn the limit back on. The current session lists queued and completed downloads. **Max parallel downloads** accepts 1–4 and defaults to 1. Inspection can run alongside downloading. **Open folder** opens the selected completed download’s destination directory. **Clear finished** removes finished rows and retains saved files. It displays the media name and size when discoverable, suggests a filesystem-safe name, and shows progress and estimated time remaining based on bytes or HLS segments. HLS sizes derived from playlist bitrate are estimates.

The downloader recognizes the fallback player used by BDSMShip and LewdTeen from its video page and CDN playlist URL patterns. It reads the public player frame and places its direct MP4 first. The downloader fetches up to three byte ranges at a time, verifies the same strong ETag and requested offsets on every response, and retries interrupted ranges.

Run `python -m unittest discover -s tests` for the local fixtures. The desktop and media tests use the `video-downloader` extra. The HTTPS fixtures use OpenSSL on `PATH` to generate temporary test credentials.

## Ownership and workflow

| Owner | Responsibility |
| --- | --- |
| `crawler` | Read the submitted page, extract text, identify media candidates, and own the shared public HTTP transport. |
| `video_downloader.__main__` | Start the desktop window or dispatch a worker command. |
| `video_downloader.desktop` | Compose the Qt window, schedule the FIFO, and supervise each worker through publication and cleanup. |
| `video_downloader.engine` | Run worker commands, discover and refresh selected sources, and route downloads. |
| `video_downloader.media` | Transfer, validate, and assemble local media. |
| `video_downloader.network` | Apply downloader HTTP policy and supervise the authenticated fallback proxy using the crawler transport. |

Keep the initial workflow local and scoped to the submitted page and the resources needed to read it. Site-wide traversal, browser-profile import, and bypassing DRM or access controls are outside this baseline. The downloader can resolve a submitted URL directly and use crawler results when needed. The standalone build should share this workflow and include Chromium only if it offers browser-based discovery.

## Security boundaries

- Accept public HTTP(S) destinations. Apply the same outbound policy to redirects, browser subresources, extraction requests, and media manifests and segments. Deny loopback, private, link-local, and other non-public destinations across IPv4 and IPv6. Enforce the policy at the connection or network boundary so DNS changes cannot bypass it. Disable paths whose network access cannot be constrained. [OWASP SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- Use isolated, non-persistent browser contexts. Enable Chromium sandboxing explicitly because Playwright defaults `chromium_sandbox` to false. Playwright routing misses requests intercepted by service workers. Enforce outbound restrictions independently of browser routing. [Playwright BrowserContext](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-route) · [Playwright browser launch options](https://playwright.dev/python/docs/api/class-browsertype#browser-type-launch)
- Treat page text, metadata, scripts, and media as untrusted input. Render extracted text and titles as plain text explicitly because `QLabel` auto-detects rich text by default. Pass page content to any future AI integration as data. [QLabel text format](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QLabel.html#PySide6.QtWidgets.QLabel.textFormat)
- Use a controlled download directory or a user-selected destination. Treat remote filenames as untrusted. Prevent path traversal, symlink escapes, and accidental overwrites. Invoke tools using controlled arguments without a shell. Restrict FFmpeg post-processing to job-owned media files and disable network protocols for those invocations. A local input path alone does not constrain nested protocols. [FFmpeg protocol options](https://ffmpeg.org/ffmpeg-protocols.html#Protocol-Options)
- Apply explicit limits to time, redirects, memory retained, disk usage, and concurrent jobs. Stream large media to disk. Keep credentials, cookies, and URL query strings out of logs. Report unsupported or blocked media directly to the user.

## Job lifetime and validation

- Keep Qt widget access on the GUI thread. Run extraction and downloads in a background worker and report progress, completion, and errors through queued signals. Make progress updates bounded so a fast producer cannot flood the event queue. [Qt threading and QObjects](https://doc.qt.io/qtforpython-6/overviews/qtdoc-threads-qobject.html)
- Give each job a cancellation and cleanup path. Close browser contexts, stop and reap owned child processes, and release worker references on success, failure, cancellation, and shutdown. Preserve those guarantees when a library call stalls. Stage files in a job-owned area on the destination filesystem, finalize only on success, and clean up partial files on cancellation or failure.
- Test repeated jobs, cancellation during a download, shutdown during active work, and failure during finalization. Verify that owned processes and temp files are released and existing files survive. Exercise blocked destinations through redirects and secondary requests with controlled fixtures. Verify the user-visible workflow with an end-to-end smoke test before release.

## Build a development package

Build on the target OS with native CPython 3.12. Use the OS versions in the table for builds intended for those targets. The build host sets the Linux glibc and macOS compatibility floor. The [native packaging workflow](../.github/workflows/package.yml) runs the source suite and artifact smoke on Windows 2025 x64, macOS 15 arm64, and Ubuntu 24.04 x64. These are QA targets. Clean desktop acceptance is required for a supported download.

From the checkout in a fresh virtual environment:

```sh
python -m pip install ".[video-downloader,test,package]"
```

On Windows x64, install the matched Chromium headless shell into the build environment. Set the environment variable in the shell that runs Playwright.

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = '0'
python -m playwright install chromium --only-shell
```

On each target, run `python scripts/package_video_downloader.py`. The artifact and its build inventory and notices archive are written to `dist/`.

| Target | Artifact | Launch |
| --- | --- | --- |
| Windows x64 | `skyte-video-downloader-windows-x64.exe` | Run the executable. Chromium discovery is bundled. |
| macOS 15 arm64 | `skyte-video-downloader-macos-arm64.zip` | Extract and launch `Skyte Video Downloader.app`. The development bundle is ad hoc signed. |
| Ubuntu 24.04 x64 | `skyte-video-downloader-linux-x64.tar.gz` | Extract and run `skyte-video-downloader/skyte-video-downloader`. Keep the adjacent `_internal` directory. |

Static and yt-dlp discovery are available on all build targets. The Windows executable uses its packaged Playwright driver and Chromium. FFmpeg libraries are included via PyAV. The Linux package needs the system libraries used by [Qt's xcb plugin](https://doc.qt.io/qt-6/linux-requirements.html). Use the Ubuntu package list in the workflow for CI setup. Install `libpython3.12` and `binutils` when building with Ubuntu's system Python.

Run `python scripts/smoke_video_downloader.py --artifact dist/<native-artifact>` with its inventory and notices beside it. On Linux, prefix the command with `xvfb-run -a`. The smoke checks inventory hashes, loads the native Qt plugin, and exchanges worker messages through QProcess. Clean-desktop validation also covers inspect, save, HLS, cancellation and staging cleanup. Windows acceptance includes concurrent transfers under the shared limit and Chromium discovery with an empty browser cache.

Internal QA uploads are available only from a manual run on `main` in a private repository after an authorized maintainer sets the `VIDEO_DOWNLOADER_ARTIFACT_UPLOADS` repository variable to `true`. Artifacts expire after seven days. [GitHub artifact access](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)

Before public distribution, review the exact shipped Python runtime, [Qt and Shiboken](https://doc.qt.io/qt-6/licensing.html), [PyAV and linked FFmpeg libraries and codecs](https://ffmpeg.org/legal.html), yt-dlp, and the Windows Chromium and Node binaries. The companion archive preserves notices available from the build environment. Verify the complete notice, source availability, and relinking obligations for the chosen distribution, especially Qt in the Windows onefile executable. Verify [Developer ID signing and notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) and Gatekeeper on a clean Mac before distributing a public macOS build.

## Publish binaries on GitHub

Create a draft in [GitHub Releases](https://github.com/skyte/ai-support/releases) with a version tag that points to the exact source commit recorded by the builds. Attach the native file, its `.build.json` inventory and its `.notices.zip` archive for each platform in that release. Include any additional license and corresponding source materials required for those exact bundles.

Publish the release after verifying the attached checksums and completing the clean-desktop and distribution checks above for the included platforms. Users can choose their platform's file under **Assets** from the [Skyte Video Downloader README](skyte-video-downloader/README.md#downloads). [GitHub release documentation](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)
