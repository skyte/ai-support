# Crawler and downloader

As of 2026-12-10. Design baseline is the pre-implementation repository. References cover Qt for Python 6 and the upstream Playwright Python, yt-dlp, FFmpeg, and PyInstaller documentation. The observed PyInstaller documentation is for 6.22.3. These references establish behavior to verify against the eventual dependency pins.

## Ownership and workflow

| Owner | Responsibility |
| --- | --- |
| `crawler` | Read the submitted page, extract readable content, and identify media candidates. Use Playwright when browser rendering or media observation is needed. |
| `video_downloader` | Resolve a page or media candidate with yt-dlp, offer available choices, and save the user's selection. Use FFmpeg for local post-processing where needed. |
| Desktop entry point | Wire the features together. The UI accepts a URL, shows results, lets the user choose a save destination, and displays progress and cancellation. |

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

## Packaging traps

- Build PyInstaller artifacts on their target operating systems. Define the supported OS versions, architectures, and Linux distributions, then test each combination on clean installations. Bundle the exact browser revision required by Playwright when using Chromium. A packaged Python runtime does not provide Chromium or its platform dependencies automatically. [PyInstaller manual](https://pyinstaller.org/en/stable/) · [Playwright browser dependencies](https://playwright.dev/python/docs/browsers) · [Playwright packaging](https://playwright.dev/python/docs/library#pyinstaller)
- yt-dlp has a Python API and can also run as a subprocess. For subprocess integration, use its documented structured output and progress options. FFmpeg and ffprobe are external executables. Check extractor-specific runtime requirements before claiming site support. Verify license and notice obligations for the exact Qt modules, FFmpeg build, and other binaries shipped. [yt-dlp documentation](https://github.com/yt-dlp/yt-dlp#dependencies) · [Embedding yt-dlp](https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp) · [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [FFmpeg licensing](https://ffmpeg.org/legal.html)
- Plan for Developer ID signing and notarization for a directly distributed macOS release. Verify the actual packaged app, including embedded helpers, on clean target systems. [Apple distribution documentation](https://developer.apple.com/macos/distribution)

## Unverified and known gaps

Exact dependency pins, the connection-level enforcement mechanism, target OS versions and architectures, packaging and signing, and site coverage have yet to be selected or tested. Before implementation or dependency upgrades, use the linked upstream release notes and API docs to confirm support and behavior. Validate security and cleanup through the packaged entry point before claiming a supported release.
