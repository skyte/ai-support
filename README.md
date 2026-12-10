# AI Support

A collection of independent tools and shared libraries.

## Video downloader

Saves public on-demand video as MP4 or WebM, using static page discovery and a yt-dlp fallback.

Requires Python 3.12 or newer and a desktop environment supported by PySide6.

```sh
python -m pip install -e ".[video-downloader]"
python -m ai_support.video_downloader
```

[Crawler API, download limits, and development checks](docs/crawler-and-downloader.md)
