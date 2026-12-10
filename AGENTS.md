# Skyte Tools

As of 2026-12-10. The initial Python scaffold is defined by `pyproject.toml` and documented in the linked guides.

## Scope

Skyte Tools is a repository for independent tools. The first is a local desktop tool that reads a submitted public web page and offers downloads for video it can extract. The approved stack is Python, PySide6 (Qt Widgets), Playwright with Chromium, yt-dlp, FFmpeg, and PyInstaller. A standalone downloader build should reuse the same feature logic.

## Agent references

- Read [Engineering practices](docs/engineering.md) for implementation, verification, and README guidance.
- Read [Page Crawler](docs/crawler/README.md) for page reading and MCP setup.
- Read the [Skyte Video Downloader guide](docs/skyte-video-downloader/guide.md) for media extraction, Qt job handling, and desktop packaging.
- Use the repository copies of [create-agent-base](.agents/skills/create-agent-base/SKILL.md), [create-plan-for-review](.agents/skills/create-plan-for-review/SKILL.md), [execute-my-plan](.agents/skills/execute-my-plan/SKILL.md), [repository-code-review](.agents/skills/repository-code-review/SKILL.md), and [technical-debt](.agents/skills/technical-debt/SKILL.md) when working in this checkout.

## Feature layout

- Put each application under `src/skyte_tools/<application>/` and its features under `src/skyte_tools/<application>/<feature>/`. Keep a feature's UI, use cases, and external integrations alongside it. Mirror the application and feature layout under `tests/<application>/<feature>/`.
- `video_downloader/` is the first application package. `crawler/` is a shared library for page reading and media discovery. Keep shared libraries independent of runnable applications.
- Give each runnable application its own module entry point and optional dependencies. Keep `skyte_tools` a shared namespace. The application entry point wires its features together and owns the application lifecycle. Expose small typed feature contracts that a separate UI or CLI can reuse.
- Start with flat modules within each feature. Extract shared code when a second caller demonstrates the need or when a cross-feature security rule needs one owner. Avoid global UI, service, and utility buckets, empty layers, and framework abstractions without a current use.

## Implementation invariants

- Prefer explicit types and straightforward control flow. Validate external input at the boundary, surface failures through the owning interface, and keep diagnostic output free of secrets, signed media URLs, and private paths.
- Assign one owner to each worker, browser, child process, file, and temporary directory. Bound network and filesystem work. Handle failure, cancellation, and application exit as part of the feature contract.
- Create planned directories when they have real code or tests.
- Accepting a public page URL does not guarantee discovery or download. Preserve distinct outcomes for no video, unsupported media, policy rejection, and operational errors.
