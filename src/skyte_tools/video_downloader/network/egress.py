"""Downloader error mapping for the shared HTTPS proxy."""

from skyte_tools.crawler.egress import HttpsProxy as PublicHttpsProxy, proxy_environment as proxy_environment

from .. import DownloadError


class EngineUnavailable(DownloadError):
    """The protected fallback could not be started."""


class HttpsProxy(PublicHttpsProxy):
    _unavailable_error = EngineUnavailable
    _limit_error = DownloadError
