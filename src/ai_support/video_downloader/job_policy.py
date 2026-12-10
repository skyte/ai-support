"""Limits shared by the downloader desktop and worker."""

from platform import machine
import sys

WINDOWS_BROWSER = sys.platform == "win32" and machine().lower() in {"amd64", "x86_64"}
INSPECT_SECONDS = 85
DOWNLOAD_IDLE_SECONDS = 30 * 60
MB_BYTES = 1_000_000
MIN_RATE = MB_BYTES // 100
MAX_RATE = 10_000 * MB_BYTES
TRANSFER_CHUNK_BYTES = 64 * 1024
