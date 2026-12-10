# AI Support

Independent tools for working with public web content. Video Downloader finds and saves videos from public pages.

[Features](#features) · [Downloads](#downloads) · [Screenshot](#screenshot) · [Build from source](#build-from-source)

## Features

- Save MP4, WebM, and supported on-demand HLS streams.
- Run up to four queued downloads in parallel with a shared speed limit.
- Find sources through static discovery and yt-dlp. Windows x64 also offers Chromium-based discovery.

## Downloads

| Target | Development artifact |
| --- | --- |
| Windows x64 | `ai-support-video-downloader-windows-x64.exe` |
| macOS 15 arm64 | `ai-support-video-downloader-macos-arm64.zip` |
| Ubuntu 24.04 x64 | `ai-support-video-downloader-linux-x64.tar.gz` |

[Native packaging runs](https://github.com/skyte/ai-support/actions/workflows/package.yml) list artifacts when internal QA uploads are enabled. Downloads require access to the private repository. The macOS ZIP contains an ad hoc signed development app.

The desktop accepts HTTPS sources with invalid server certificates. See the [downloader guide](docs/crawler-and-downloader.md) for platform requirements and download behavior.

## Screenshot

![Video Downloader showing an MP4 source and a completed download](docs/images/video-downloader.png)

## Build from source

Use Python 3.12 or newer in a desktop environment.

```sh
python -m pip install ".[video-downloader]"
python -m ai_support.video_downloader
```

On Windows x64, run `python -m playwright install chromium` to enable browser discovery from source.

[Crawler library and native build instructions](docs/crawler-and-downloader.md) · [Development and tests](docs/engineering.md)

The project code uses the [MIT License](LICENSE).
