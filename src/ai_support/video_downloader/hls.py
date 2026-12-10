"""Transfer a finite HLS stream through the guarded HTTP transport and remux it locally."""

from http.client import HTTPResponse
from io import FileIO
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO
from urllib.parse import urljoin, urlsplit

import av
import m3u8
from m3u8.model import M3U8

from ai_support.crawler.public_http import (
    CrawlError, DestinationBlocked, HttpStatusError, TransferInterrupted, read_chunks, remaining,
)

from . import DownloadError
from .http import open_download_url
from .transfer import Transfer

_MAX_PLAYLIST_BYTES = 512 * 1024
_MAX_SEGMENTS = 8192
_MAX_VARIANTS = 10
_MAX_SEGMENT_ATTEMPTS = 3


def download_hls(
    url: str, response: HTTPResponse, stage: Path, *, deadline: float, max_bytes: int, transfer: Transfer,
) -> None:
    playlist = _read_playlist(url, response, deadline)
    if playlist.is_variant:
        url, playlist, init_uri, _ = _load_variant(url, playlist, deadline)
    else:
        init_uri = _validate_media(playlist)

    with TemporaryFile(dir=stage.parent) as source:
        resources = [segment.uri for segment in playlist.segments]
        if init_uri:
            resources.insert(0, init_uri)
        transfer.start_segments(len(resources))
        for uri in resources:
            _append_segment(_media_url(url, uri), source, deadline, max_bytes, transfer)
            transfer.segment_finished()
        source.seek(0)
        prefix = source.read(377)
        source.seek(0)
        if init_uri and prefix[4:8] == b"ftyp":
            input_format = "mov"
        elif not init_uri and len(prefix) == 377 and all(prefix[offset] == 0x47 for offset in (0, 188, 376)):
            input_format = "mpegts"
        else:
            raise DownloadError("The HLS stream does not contain supported MP4 or MPEG-TS segments.")
        transfer.processing()
        _remux_to_mp4(source, input_format, stage, deadline, max_bytes)


def _read_playlist(url: str, response: HTTPResponse, deadline: float) -> M3U8:
    data = b"".join(read_chunks(response, max_bytes=_MAX_PLAYLIST_BYTES, deadline=deadline))
    try:
        text = data.decode("utf-8-sig")
        if text.partition("\n")[0].strip() != "#EXTM3U":
            raise ValueError("Invalid HLS header")
        return m3u8.loads(text, uri=url)
    except (ValueError, TypeError, IndexError, KeyError):
        raise DownloadError("The server did not return a valid HLS playlist.") from None


def _load_variant(url: str, playlist: M3U8, deadline: float) -> tuple[str, M3U8, str | None, int | None]:
    if any(key.method != "NONE" for key in playlist.session_keys):
        raise DownloadError("Encrypted HLS streams are unsupported.")
    external_groups = {(track.type, track.group_id) for track in playlist.media if track.uri}
    variants = [
        variant for variant in playlist.playlists
        if variant.uri and ("AUDIO", variant.stream_info.audio) not in external_groups
        and ("VIDEO", variant.stream_info.video) not in external_groups
    ]
    variants.sort(key=lambda variant: variant.stream_info.bandwidth or 0, reverse=True)
    failure: CrawlError | DownloadError = DownloadError("No self-contained HLS variant was found.")
    for variant in variants[:_MAX_VARIANTS]:
        variant_url = _media_url(url, variant.uri)
        try:
            with open_download_url(variant_url, deadline=deadline) as (final_url, response):
                media = _read_playlist(final_url, response, deadline)
            bitrate = variant.stream_info.average_bandwidth or variant.stream_info.bandwidth
            return final_url, media, _validate_media(media), bitrate
        except DestinationBlocked:
            raise
        except HttpStatusError as error:
            if error.status in (401, 403, 407):
                raise
            failure = error
        except (CrawlError, DownloadError) as error:
            failure = error
    raise failure


def estimate_size(url: str, deadline: float) -> int | None:
    with open_download_url(url, deadline=deadline) as (final_url, response):
        playlist = _read_playlist(final_url, response, deadline)
    if not playlist.is_variant:
        return None
    _, media, _, bitrate = _load_variant(final_url, playlist, deadline)
    return int(sum(segment.duration for segment in media.segments) * bitrate / 8) if bitrate else None


def _append_segment(url: str, source: BinaryIO, deadline: float, max_bytes: int, transfer: Transfer) -> None:
    offset = source.tell()
    for attempt in range(_MAX_SEGMENT_ATTEMPTS):
        try:
            with open_download_url(url, deadline=deadline) as (_, response):
                for chunk in transfer.chunks(response, max_bytes=max_bytes - offset, deadline=deadline):
                    transfer.advance(source.write(chunk))
                if source.tell() == offset:
                    raise DownloadError("The HLS stream contains an empty media resource.")
            return
        except TransferInterrupted:
            if attempt + 1 == _MAX_SEGMENT_ATTEMPTS:
                raise
            transfer.advance(offset - source.tell())
            source.seek(offset)
            source.truncate()


def _validate_media(playlist: M3U8) -> str | None:
    if playlist.is_variant or not playlist.is_endlist or not playlist.segments:
        raise DownloadError("The HLS stream must be a complete video-on-demand playlist.")
    if playlist.is_i_frames_only or playlist.is_images_only or len(playlist.segments) > _MAX_SEGMENTS:
        raise DownloadError("The HLS media playlist is outside the supported limits.")
    if any(key is not None and key.method != "NONE" for key in (*playlist.keys, *playlist.session_keys)):
        raise DownloadError("Encrypted HLS streams are unsupported.")
    sections = {(item.uri, item.byterange) for item in playlist.segment_map}
    if len(sections) > 1 or any(byte_range for _, byte_range in sections):
        raise DownloadError("The HLS stream uses unsupported initialization sections.")
    init_uri = next(iter(sections))[0] if sections else None
    for segment in playlist.segments:
        segment_init = segment.init_section.uri if segment.init_section is not None else None
        if (
            not segment.uri or segment.byterange or segment.discontinuity or segment.gap_tag
            or segment_init != init_uri
        ):
            raise DownloadError("The HLS stream uses unsupported segment layout features.")
    return init_uri


def _media_url(base: str, resource: str) -> str:
    try:
        url = urljoin(base, resource)
        if urlsplit(base).scheme == "https" and urlsplit(url).scheme != "https":
            raise DestinationBlocked("An HLS resource points from HTTPS to an insecure URL.")
        return url
    except ValueError:
        raise DestinationBlocked("The HLS playlist references an invalid URL.") from None


def _deny_additional_input(_url: str, _flags: int, _options: dict) -> FileIO:
    raise OSError("Additional FFmpeg inputs are disabled.")


class _LimitedFile(FileIO):
    def __init__(self, path: Path, max_bytes: int, deadline: float):
        super().__init__(path, "x")
        self._max_bytes = max_bytes
        self._deadline = deadline

    def write(self, data: bytes) -> int:
        remaining(self._deadline)
        if self.tell() + len(data) > self._max_bytes:
            raise DownloadError("The HLS output exceeds the size limit.")
        return super().write(data)


def _remux_to_mp4(source: BinaryIO, input_format: str, stage: Path, deadline: float, max_bytes: int) -> None:
    try:
        options = {"protocol_whitelist": "file"}
        if input_format == "mov":
            options["enable_drefs"] = "0"
        with av.open(source, format=input_format, options=options, io_open=_deny_additional_input) as media:
            video = media.streams.video[:1]
            if not video:
                raise DownloadError("The HLS stream contains no video track.")
            streams = (*video, *media.streams.audio[:1])
            with _LimitedFile(stage, max_bytes, deadline) as file:
                with av.open(file, mode="w", format="mp4", io_open=_deny_additional_input) as output:
                    outputs = {stream.index: output.add_stream_from_template(stream) for stream in streams}
                    wrote_video = False
                    for packet in media.demux(*streams):
                        remaining(deadline)
                        if packet.dts is None:
                            continue
                        wrote_video |= packet.stream_index == video[0].index
                        packet.stream = outputs[packet.stream_index]
                        output.mux(packet)
                    if not wrote_video:
                        raise DownloadError("The HLS stream contains no video packets.")
    except av.FFmpegError:
        raise DownloadError("FFmpeg could not save the HLS stream as MP4.") from None
