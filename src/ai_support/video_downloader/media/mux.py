"""Validate local media and assemble compatible tracks without secondary inputs."""

from contextlib import ExitStack, contextmanager
from heapq import merge
from io import FileIO
from pathlib import Path
from typing import BinaryIO

import av

from ai_support.crawler.public_http import remaining

from .. import DownloadError


def deny_additional_input(_url: str, _flags: int, _options: dict) -> FileIO:
    raise OSError("Additional FFmpeg inputs are disabled.")


@contextmanager
def open_local_media(file: BinaryIO, container: str):
    with av.open(
        file, format=container, options={"protocol_whitelist": "file", "enable_drefs": "0"},
        io_open=deny_additional_input,
    ) as media:
        yield media


class LimitedFile(FileIO):
    def __init__(self, path: Path, max_bytes: int, deadline: float):
        super().__init__(path, "x")
        self._max_bytes = max_bytes
        self._deadline = deadline

    def write(self, data: bytes) -> int:
        remaining(self._deadline)
        if self.tell() + len(data) > self._max_bytes:
            raise DownloadError("The video output exceeds the size limit.")
        return super().write(data)


def _container(file: BinaryIO) -> str:
    prefix = file.read(377)
    file.seek(0)
    if prefix[4:8] == b"ftyp":
        return "mov"
    if prefix.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    if len(prefix) == 377 and all(prefix[offset] == 0x47 for offset in (0, 188, 376)):
        return "mpegts"
    raise DownloadError("The transfer did not contain a supported video or audio container.")


def _packets(media, streams, deadline):
    for packet in media.demux(*streams):
        remaining(deadline)
        if packet.is_corrupt:
            raise DownloadError("The transfer contains corrupt media packets.")
        if packet.dts is not None:
            yield packet


def _validate(file: Path, required: tuple[str, ...], deadline: float, container: str) -> None:
    with file.open("rb") as source, open_local_media(source, container) as media:
        streams = [stream for stream in media.streams if stream.type in ("video", "audio")]
        kinds = [stream.type for stream in streams]
        if any(kinds.count(kind) < required.count(kind) for kind in set(required)):
            raise DownloadError("The finished video is missing a selected track.")
        pending = {stream.index for stream in streams}
        for packet in _packets(media, streams, deadline):
            if packet.stream_index in pending and packet.decode():
                pending.remove(packet.stream_index)
        for stream in streams:
            if stream.index in pending and stream.codec_context.decode(None):
                pending.remove(stream.index)
        if pending:
            raise DownloadError("The finished video contains an undecodable track.")


def validate_stage(stage: Path, extension: str, deadline: float) -> None:
    try:
        _validate(stage, ("video",), deadline, "mov" if extension == ".mp4" else "matroska")
    except (av.FFmpegError, EOFError):
        raise DownloadError("The staged file is not a playable video.") from None


def stage_tracks(
    inputs: list[tuple[Path, tuple[str, ...]]], stage: Path, extension: str, *,
    deadline: float, max_bytes: int, direct: bool = False,
) -> None:
    container = "mov" if extension == ".mp4" else "matroska"
    try:
        if direct:
            file, required = inputs[0]
            _validate(file, required, deadline, container)
            file.rename(stage)
            return
        max_output = max_bytes - sum(path.stat().st_size for path, _ in inputs)
        if max_output <= 0:
            raise DownloadError("The inputs leave no space within the video size limit for muxing.")
        with ExitStack() as stack:
            file = stack.enter_context(LimitedFile(stage, max_output, deadline))
            output = stack.enter_context(av.open(
                file, mode="w", format="mp4" if extension == ".mp4" else "webm", io_open=deny_additional_input,
            ))
            packet_inputs = []
            selected = []
            for path, required in inputs:
                source = stack.enter_context(path.open("rb"))
                media = stack.enter_context(open_local_media(source, _container(source)))
                streams = tuple(stream for stream in media.streams if stream.type in required)
                if not set(required).issubset(stream.type for stream in streams):
                    raise DownloadError("The transfer is missing a selected track.")
                stream_map = {stream.index: output.add_stream_from_template(stream) for stream in streams}
                selected.extend(stream.type for stream in streams)
                packet_inputs.append(_mapped_packets(media, streams, stream_map, deadline))
            for _, packet, destination in merge(*packet_inputs, key=lambda item: item[0]):
                packet.stream = destination
                output.mux(packet)
        _validate(stage, tuple(selected), deadline, container)
    except (av.FFmpegError, EOFError):
        raise DownloadError("The selected tracks could not be saved as a playable video.") from None


def _mapped_packets(media, streams, stream_map, deadline):
    for packet in _packets(media, streams, deadline):
        yield packet.dts * packet.time_base, packet, stream_map[packet.stream_index]
