# AI Support

As of 2026-12-10. Baseline is the initial workspace before the first commit. This guidance defines the intended structure. There is no application code, dependency lock, or build configuration yet.

## Scope

AI Support is a repository for independent tools. The first is a local desktop tool that reads a submitted public web page and offers downloads for video it can extract. The approved stack is Python, PySide6 (Qt Widgets), Playwright with Chromium, yt-dlp, FFmpeg, and PyInstaller. A standalone downloader build should reuse the same feature logic.

## Agent references

- Read [Engineering practices](docs/engineering.md) for implementation, verification, and README guidance.
- Read [Crawler and downloader](docs/crawler-and-downloader.md) for page reading, media extraction, Qt job handling, and desktop packaging.

## Feature layout

- Put each feature under `src/ai_support/<feature>/`. Start with `crawler/` for page reading and media discovery and `video_downloader/` for video extraction, format selection, and download. Keep a feature's UI, use cases, and external integrations alongside it. Mirror feature names under `tests/`.
- Keep the desktop entry point small. It wires features together and owns application-level navigation and shutdown. Features expose small typed entry points. Keep Qt widgets and vendor-specific objects out of those contracts so a standalone UI or CLI can reuse the logic.
- Start with flat modules within each feature. Extract shared code when a second caller demonstrates the need or when a cross-feature security rule needs one owner. Avoid global UI, service, and utility buckets, empty layers, and framework abstractions without a current use.

## Implementation invariants

- Prefer explicit types and straightforward control flow. Validate external input at the boundary, surface failures through the owning interface, and keep diagnostic output free of secrets, signed media URLs, and private paths.
- Assign one owner to each worker, browser, child process, file, and temporary directory. Bound network and filesystem work. Handle failure, cancellation, and application exit as part of the feature contract.
- Create planned directories when they have real code or tests.
- Accepting a public page URL does not guarantee discovery or download. Preserve distinct outcomes for no video, unsupported media, policy rejection, and operational errors.
