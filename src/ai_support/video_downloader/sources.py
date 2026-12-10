"""Discover video sources and keep the selected rendition across a stale URL."""

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from time import monotonic

from ai_support.crawler import CrawlError, DestinationBlocked, MediaCandidate, Page, read_page
from ai_support.crawler.public_http import HttpStatusError, MAX_URL_LENGTH, remaining

from . import DownloadError
from .download import _MAX_VIDEO_BYTES, download_to_stage, suggested_extension
from .egress import EngineUnavailable, HttpsProxy
from .metadata import describe_media
from .player_frame import find_player_source, player_media_identity
from .transfer import Transfer

INSPECT_SECONDS = 65
_STATIC_SECONDS = 35
_EXTRACTOR_SECONDS = 30
_MAX_SOURCES = 25
_MAX_URL_BYTES = 20 * 1024
_RENDITIONS = {"mp4": ".mp4", "webm": ".webm", "hls": ".mp4"}


@dataclass(frozen=True)
class Source:
    page_url: str
    url: str
    strategy: str
    rendition: str
    identity: tuple[str, ...] = ()

    @classmethod
    def from_command(cls, value: object) -> "Source":
        if not isinstance(value, dict) or set(value) != {"page_url", "url", "strategy", "rendition", "identity"}:
            raise ValueError("Invalid source recipe")
        for field in ("page_url", "url"):
            validate_url(value[field])
        strategy, rendition = value["strategy"], value["rendition"]
        if not isinstance(rendition, str) or rendition not in _RENDITIONS or strategy not in ("static", "player", "yt-dlp"):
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
        return cls(value["page_url"], value["url"], strategy, rendition, tuple(identity))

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


def inspect_sources(url: str, deadline: float) -> dict:
    work_deadline = min(deadline, monotonic() + _STATIC_SECONDS)
    fallback_url = url
    discovered = False
    failure = None
    try:
        page, candidates, player_error = _read_candidates(url, work_deadline)
        fallback_url = page.url
        discovered = bool(candidates)
        supported = _supported_candidates(url, candidates)
        media = describe_media([candidate for _, candidate in supported], page.title, deadline=work_deadline)
        errors = []
        for (source, _), row in zip(supported, media, strict=True):
            errors.append(row.pop("probe_error"))
            row["recipe"] = _recipe(source)
        if any(error is None for error in errors):
            return _result(
                [row for row, error in zip(media, errors) if not _terminal(error)], discovered, player_error,
            )
        for error in [player_error, *errors]:
            if _terminal(error):
                raise error
        failure = next((error for error in errors if isinstance(error, CrawlError)), player_error)
    except CrawlError as error:
        if _terminal(error):
            raise
        failure = error

    if fallback_url.startswith("https://"):
        try:
            media = _extract(url, fallback_url, min(deadline, monotonic() + _EXTRACTOR_SECONDS))
        except EngineUnavailable as error:
            failure = error
        else:
            if media:
                return _result(media, True)
    return _result([], discovered, failure)


def _recipe(source: Source) -> dict:
    recipe = asdict(source)
    recipe["identity"] = list(source.identity)
    return recipe


def _result(media: list[dict], discovered: bool, failure: Exception | None = None) -> dict:
    return {"media": media, "discovered": discovered, "fallback_error": str(failure) if failure else None}


def _terminal(error: Exception | None) -> bool:
    return isinstance(error, DestinationBlocked) or isinstance(error, HttpStatusError) and error.status in (401, 403, 407)


def _extract(page_url: str, verified_url: str, deadline: float) -> list[dict]:
    ytdlp = _extractor()
    with HttpsProxy(deadline=deadline, max_bytes=ytdlp.INSPECT_NETWORK_BYTES) as proxy:
        choices = ytdlp.inspect(verified_url, proxy=proxy, deadline=deadline)
    media = []
    for choice in choices[:_MAX_SOURCES]:
        source = Source(page_url, verified_url, "yt-dlp", choice.extension[1:], choice.identity)
        name = f"{choice.title} ({choice.quality})" if choice.quality else choice.title
        media.append({
            "url": verified_url, "extension": choice.extension, "hls": choice.hls,
            "name": name, "filename": choice.title + choice.extension,
            "size": choice.size, "estimated_size": choice.estimated, "recipe": _recipe(source),
        })
    return media


def _extractor():
    try:
        from . import ytdlp_source
    except ModuleNotFoundError as error:
        if error.name != "yt_dlp":
            raise
        raise EngineUnavailable("The yt-dlp fallback is unavailable.") from None
    return ytdlp_source


def save_source(source: Source, stage: Path, extension: str, *, deadline: float, transfer: Transfer) -> None:
    if extension != source.extension:
        raise DownloadError(f"Choose a filename ending in {source.extension} for this video.")
    if stage.exists() or stage.is_symlink():
        raise FileExistsError
    try:
        _transfer(source, stage, deadline, transfer)
        return
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise

    stage.unlink(missing_ok=True)
    transfer.resolving()
    inspection_deadline = min(deadline, monotonic() + INSPECT_SECONDS)
    match = source if source.strategy == "yt-dlp" else _refresh(source, inspection_deadline)
    if match is None:
        raise DownloadError("The selected video could not be matched. Find videos again before saving.")
    remaining(deadline)
    try:
        _transfer(match, stage, deadline, transfer)
    except HttpStatusError as error:
        if error.status not in (404, 410):
            raise
        raise DownloadError("The selected video is still unavailable. Find videos again before saving.") from None


def _transfer(source: Source, stage: Path, deadline: float, transfer: Transfer) -> None:
    if source.strategy == "yt-dlp":
        ytdlp = _extractor()
        transfer.resolving()
        verified_url = source.url
        if source.page_url.startswith("http://"):
            verified_url = read_page(
                source.page_url, verify_tls=False, deadline=min(deadline, monotonic() + _STATIC_SECONDS),
            ).url
        with HttpsProxy(
            deadline=deadline, max_bytes=2 * _MAX_VIDEO_BYTES + ytdlp.INSPECT_NETWORK_BYTES, transfer=transfer,
        ) as proxy:
            ytdlp.save(verified_url, source.identity, stage, source.extension, proxy=proxy, deadline=deadline, transfer=transfer)
    else:
        download_to_stage(source.url, stage, source.extension, transfer=transfer, deadline=deadline)


def _refresh(source: Source, deadline: float) -> Source | None:
    _, candidates, player_error = _read_candidates(source.page_url, deadline)
    if source.strategy == "player" and _terminal(player_error):
        raise player_error
    refreshed = [candidate for candidate, _ in _supported_candidates(source.page_url, candidates)]
    refreshed.sort(key=lambda candidate: candidate.strategy != source.strategy)
    return next((candidate for candidate in refreshed if source.matches(candidate)), None)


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
