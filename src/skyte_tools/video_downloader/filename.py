"""Portable filename rules for discovered titles and user-entered names."""

from pathlib import PurePosixPath
import re
import unicodedata

_MEDIA_SUFFIXES = {".mp4", ".webm", ".m3u8", ".vid", ".mov", ".m4v"}
_FORBIDDEN = '<>:"/\\|?*'
_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])", re.IGNORECASE)


def _reserved(stem: str) -> bool:
    return _RESERVED.fullmatch(stem.split(".", 1)[0].rstrip()) is not None


def filename_error(stem: str, extension: str) -> str:
    if not stem:
        return "Enter a file name."
    if stem != stem.strip() or stem.endswith("."):
        return "Enter a file name without leading or trailing spaces or a trailing period."
    if any(char in _FORBIDDEN or unicodedata.category(char).startswith("C") for char in stem):
        return 'Remove invalid characters from the file name (<>:"/\\|?*).'
    if _reserved(stem):
        return "This file name is reserved. Choose another name."
    if len((stem + extension).encode("utf-8")) > 255:
        return "The file name is too long. Shorten it and try again."
    return ""


def safe_filename_stem(value: str | None) -> str:
    if not value:
        return ""
    normalized = unicodedata.normalize("NFC", value)
    safe = "".join(
        " " if char in _FORBIDDEN else char
        for char in normalized
        if not unicodedata.category(char).startswith("C")
    )
    stem = " ".join(safe.split()).strip(" .")
    suffix = PurePosixPath(stem).suffix
    if suffix.lower() in _MEDIA_SUFFIXES:
        stem = stem[:-len(suffix)].rstrip(" .")
    stem = stem.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip(" .")
    return "_" + stem if _reserved(stem) else stem
