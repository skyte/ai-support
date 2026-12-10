"""Selected-source identity and the desktop worker recipe."""

from dataclasses import asdict, dataclass
from time import monotonic
from urllib.parse import urlsplit

from skyte_tools.crawler import DestinationBlocked, read_page
from skyte_tools.crawler.public_http import MAX_URL_LENGTH

from ..media.formats import player_media_identity

STATIC_INSPECT_SECONDS = 35
_MAX_URL_BYTES = 20 * 1024
_RENDITIONS = {"mp4": ".mp4", "webm": ".webm", "hls": ".mp4"}


@dataclass(frozen=True)
class Source:
    page_url: str
    url: str
    strategy: str
    rendition: str
    identity: tuple[str, ...] = ()
    referer: str | None = None

    @classmethod
    def from_command(cls, value: object) -> "Source":
        fields = {"page_url", "url", "strategy", "rendition", "identity", "referer"}
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError("Invalid source recipe")
        for field in ("page_url", "url"):
            validate_url(value[field])
        strategy, rendition = value["strategy"], value["rendition"]
        if (
            not isinstance(rendition, str) or rendition not in _RENDITIONS
            or strategy not in ("static", "player", "yt-dlp", "browser")
        ):
            raise ValueError("Invalid source rendition")
        identity = value["identity"]
        if not isinstance(identity, list) or not all(
            isinstance(item, str) and 1 <= len(item) <= 160 and item.isprintable() for item in identity
        ):
            raise ValueError("Invalid media identity")
        if (strategy == "yt-dlp" and len(identity) not in (3, 4)) or (strategy != "yt-dlp" and identity):
            raise ValueError("Invalid media identity")
        if strategy == "player" and (rendition != "mp4" or player_media_identity(value["url"]) is None):
            raise ValueError("Invalid player source")
        referer = value["referer"]
        if referer is not None:
            validate_url(referer)
            parts = urlsplit(referer)
            if (
                strategy != "browser" or len(referer) > 1024 or parts.scheme != "https"
                or not parts.hostname or parts.path != "/" or parts.query or parts.fragment
                or parts.username is not None or parts.port not in (None, 443)
            ):
                raise ValueError("Invalid media referrer")
        return cls(value["page_url"], value["url"], strategy, rendition, tuple(identity), referer)

    def to_command(self) -> dict:
        recipe = asdict(self)
        recipe["identity"] = list(self.identity)
        return recipe

    @property
    def extension(self) -> str:
        return _RENDITIONS[self.rendition]

    def matches(self, other: "Source") -> bool:
        if self.rendition != other.rendition:
            return False
        if self.strategy == "yt-dlp" or other.strategy == "yt-dlp":
            return self.strategy == other.strategy and self.identity == other.identity
        if self.url == other.url:
            return True
        if self.strategy == other.strategy == "player":
            # The recognized CDN path contains the asset ID in this player's URL scheme.
            asset = player_media_identity(self.url)
            return asset is not None and asset == player_media_identity(other.url)
        return False


def validate_url(value: object) -> None:
    if not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH:
        raise DestinationBlocked("Enter a valid public HTTP or HTTPS URL.")
    if len(value.encode("utf-8")) > _MAX_URL_BYTES or not value.isprintable():
        raise DestinationBlocked("Enter a valid public HTTP or HTTPS URL.")


def revalidate_original_page(page_url: str, verified_url: str, deadline: float) -> str:
    if page_url.startswith("http://"):
        return read_page(
            page_url, verify_tls=False, deadline=min(deadline, monotonic() + STATIC_INSPECT_SECONDS),
        ).url
    return verified_url
