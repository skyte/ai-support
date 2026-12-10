"""HTTP policy for the downloader's public media requests."""

from functools import partial
from urllib.parse import urlsplit

from skyte_tools.crawler.public_http import open_public_url

open_download_url = partial(open_public_url, verify_tls=False)


def media_opener(url: str, referer: str | None):
    if referer is None:
        return open_download_url
    media_origin = urlsplit(url).netloc.lower()

    def open_media(resource: str, **options):
        target = urlsplit(resource)
        scoped = referer if target.scheme == "https" and target.netloc.lower() == media_origin else None
        return open_download_url(resource, referer=scoped, **options)

    return open_media
