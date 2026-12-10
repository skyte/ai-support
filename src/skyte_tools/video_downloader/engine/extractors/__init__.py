"""Optional video discovery adapters, imported on demand."""

from types import ModuleType

from ...network.egress import EngineUnavailable


def load_browser() -> ModuleType:
    try:
        from . import browser
    except ModuleNotFoundError as error:
        if error.name != "playwright":
            raise
        raise EngineUnavailable("The Chromium fallback is unavailable.") from None
    return browser


def load_yt_dlp() -> ModuleType:
    try:
        from . import yt_dlp
    except ModuleNotFoundError as error:
        if error.name != "yt_dlp":
            raise
        raise EngineUnavailable("The yt-dlp fallback is unavailable.") from None
    return yt_dlp
