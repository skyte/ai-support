"""Discover video sources and keep the selected rendition across a stale URL."""

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import monotonic

from ai_support.crawler import CrawlError, DestinationBlocked, MediaCandidate, Page, read_page
from ai_support.crawler.public_http import HttpStatusError, MAX_URL_LENGTH, remaining

from . import DownloadError
from .download import download_to_stage, suggested_extension
from .metadata import describe_media
from .player_frame import find_player_source, player_media_identity
from .transfer import Transfer

INSPECT_SECONDS = 50
_MAX_SOURCES = 25
_MAX_URL_BYTES = 20 * 1024
_RENDITIONS = {"mp4": ".mp4", "webm": ".webm", "hls": ".mp4"}


@dataclass(frozen=True)
class Source:
    page_url: str
    url: str
    strategy: str
    rendition: str

    @classmethod
    def from_command(cls, value: object) -> "Source":
        if not isinstance(value, dict) or set(value) != {"page_url", "url", "strategy", "rendition"}:
            raise ValueError("Invalid source recipe")
        for field in ("page_url", "url"):
            validate_url(value[field])
        strategy, rendition = value["strategy"], value["rendition"]
        if not isinstance(rendition, str) or rendition not in _RENDITIONS or strategy not in ("static", "player"):
            raise ValueError("Invalid source rendition")
        if strategy == "player" and (rendition != "mp4" or player_media_identity(value["url"]) is None):
            raise ValueError("Invalid player source")
        return cls(**value)

    @property
    def extension(self) -> str:
        return _RENDITIONS[self.rendition]

    def matches(self, other: "Source") -> bool:
        if self.rendition != other.rendition:
            return False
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


def inspect_sources(url: str, deadline: float) -> dict:
    page, candidates, player_error = _read_candidates(url, deadline)
    supported = _supported_candidates(url, candidates)
    media = describe_media([candidate for _, candidate in supported], page.title, deadline=deadline)
    for (source, _), row in zip(supported, media, strict=True):
        row["recipe"] = asdict(source)
    if not media and isinstance(player_error, DestinationBlocked):
        raise player_error
    return {
        "media": media,
        "discovered": bool(candidates),
        "fallback_error": str(player_error) if player_error else None,
    }


def save_source(source: Source, stage: Path, extension: str, *, deadline: float, transfer: Transfer) -> None:
    if extension != source.extension:
        raise DownloadError(f"Choose a filename ending in {source.extension} for this video.")
    if stage.exists() or stage.is_symlink():
        raise FileExistsError
    try:
        download_to_stage(source.url, stage, extension, transfer=transfer, deadline=deadline)
        return
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise

    stage.unlink(missing_ok=True)
    transfer.resolving()
    inspection_deadline = min(deadline, monotonic() + INSPECT_SECONDS)
    _, candidates, player_error = _read_candidates(source.page_url, inspection_deadline)
    if source.strategy == "player" and isinstance(player_error, DestinationBlocked):
        raise player_error
    refreshed = [candidate for candidate, _ in _supported_candidates(source.page_url, candidates)]
    refreshed.sort(key=lambda candidate: candidate.strategy != source.strategy)
    match = next((candidate for candidate in refreshed if source.matches(candidate)), None)
    if match is None:
        raise DownloadError("The selected video could not be matched. Find videos again before saving.")
    remaining(deadline)
    try:
        download_to_stage(match.url, stage, extension, transfer=transfer, deadline=deadline)
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise
        raise DownloadError("The selected video is still unavailable. Find videos again before saving.") from None


def _read_candidates(url: str, deadline: float) -> tuple[Page, list[tuple[str, MediaCandidate]], CrawlError | None]:
    page = read_page(url, verify_tls=False, deadline=deadline)
    candidates = [("static", candidate) for candidate in page.media]
    try:
        preferred = find_player_source(page, deadline=deadline)
    except CrawlError as error:
        return page, candidates, error
    if preferred is not None:
        title = next((candidate.title for candidate in page.media if candidate.title), None)
        candidates = [(strategy, candidate) for strategy, candidate in candidates if candidate.url != preferred.url]
        candidates.insert(0, ("player", replace(preferred, title=title)))
    return page, candidates, None


def _supported_candidates(
    url: str, candidates: list[tuple[str, MediaCandidate]],
) -> list[tuple[Source, MediaCandidate]]:
    supported = []
    for strategy, candidate in candidates:
        try:
            validate_url(candidate.url)
        except (DestinationBlocked, UnicodeError):
            continue
        extension = suggested_extension(candidate)
        if extension:
            rendition = "hls" if candidate.is_hls else extension[1:]
            supported.append((Source(url, candidate.url, strategy, rendition), candidate))
    return supported[:_MAX_SOURCES]
