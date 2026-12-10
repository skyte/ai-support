"""Format and identity rules shared by discovery and media transfer."""

from pathlib import Path
import re
from urllib.parse import urlsplit

from skyte_tools.crawler import MediaCandidate

VIDEO_EXTENSIONS = {"video/mp4": ".mp4", "video/webm": ".webm"}
_MEDIA_PATH = re.compile(r"/vid/[a-fA-F0-9]+\.vid")


def suggested_extension(candidate: MediaCandidate) -> str | None:
    if candidate.is_hls:
        return ".mp4"
    content_type = (candidate.content_type or "").split(";", 1)[0].strip().lower()
    suffix = Path(urlsplit(candidate.url).path).suffix.lower()
    if content_type and content_type != "application/octet-stream":
        return VIDEO_EXTENSIONS.get(content_type)
    if suffix == ".mpd":
        return None
    return suffix if suffix in VIDEO_EXTENSIONS.values() else ".mp4"


def is_player_media(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and (parts.hostname or "").startswith("cdn1.")
            and parts.username is None
            and parts.port in (None, 443)
            and _MEDIA_PATH.fullmatch(parts.path) is not None
        )
    except ValueError:
        return False


def player_media_identity(url: str) -> tuple[str, str] | None:
    if not is_player_media(url):
        return None
    parts = urlsplit(url)
    return parts.hostname or "", parts.path
