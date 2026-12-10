# AI Support

As of 2026-12-10. The initial Python scaffold is defined by `pyproject.toml` and documented in the linked feature guide.

## Scope

AI Support is a repository for independent tools. The first is a local desktop tool that reads a submitted public web page and offers downloads for video it can extract. The approved stack is Python, PySide6 (Qt Widgets), Playwright with Chromium, yt-dlp, FFmpeg, and PyInstaller. A standalone downloader build should reuse the same feature logic.

## Agent references

- Read [Engineering practices](docs/engineering.md) for implementation, verification, and README guidance.
- Read [Crawler and downloader](docs/crawler-and-downloader.md) for page reading, media extraction, Qt job handling, and desktop packaging.

## Feature layout

- Put each feature under `src/ai_support/<feature>/`. Start with `crawler/` for page reading and media discovery and `video_downloader/` for video extraction, format selection, and download. Keep a feature's UI, use cases, and external integrations alongside it. Mirror feature names under `tests/`.
- Give each runnable tool its own module entry point and optional dependencies. Keep `ai_support` a shared namespace. A tool entry point wires its features together and owns its lifecycle. Expose small typed feature contracts that a separate UI or CLI can reuse.
- Start with flat modules within each feature. Extract shared code when a second caller demonstrates the need or when a cross-feature security rule needs one owner. Avoid global UI, service, and utility buckets, empty layers, and framework abstractions without a current use.

## Implementation invariants

- Prefer explicit types and straightforward control flow. Validate external input at the boundary, surface failures through the owning interface, and keep diagnostic output free of secrets, signed media URLs, and private paths.
- Assign one owner to each worker, browser, child process, file, and temporary directory. Bound network and filesystem work. Handle failure, cancellation, and application exit as part of the feature contract.
- Create planned directories when they have real code or tests.
- Accepting a public page URL does not guarantee discovery or download. Preserve distinct outcomes for no video, unsupported media, policy rejection, and operational errors.
