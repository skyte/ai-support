"""HTTP policy for the downloader's public media requests."""

from functools import partial

from ai_support.crawler.public_http import open_public_url

open_download_url = partial(open_public_url, verify_tls=False)
