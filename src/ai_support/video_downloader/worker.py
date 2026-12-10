"""Run one cancellable desktop job without importing Qt."""

import json
from pathlib import Path
import sys

from ai_support.crawler import CrawlError, read_page
from ai_support.crawler.public_http import MAX_URL_LENGTH

from . import DownloadError
from .bdsmship import find_player_source
from .download import download_to_stage, suggested_extension

_MAX_COMMAND_BYTES = 64 * 1024


def run_worker() -> int:
    try:
        payload = sys.stdin.buffer.read(_MAX_COMMAND_BYTES + 1)
        if len(payload) > _MAX_COMMAND_BYTES:
            raise ValueError("Worker command too large")
        command = json.loads(payload)
        url = command["url"]
        if not isinstance(url, str) or len(url) > MAX_URL_LENGTH:
            raise CrawlError("Enter a valid public HTTP or HTTPS URL.")
        if command["action"] == "inspect":
            page = read_page(url)
            candidates = list(page.media)
            fallback_error = None
            try:
                preferred = find_player_source(page.url)
                if preferred is not None:
                    candidates = [candidate for candidate in candidates if candidate.url != preferred.url]
                    candidates.insert(0, preferred)
            except CrawlError as error:
                fallback_error = str(error)
            media = []
            for candidate in candidates:
                extension = suggested_extension(candidate)
                if extension is not None:
                    media.append({"url": candidate.url, "extension": extension, "hls": candidate.is_hls})
            result = {"media": media, "discovered": bool(candidates), "fallback_error": fallback_error}
        elif command["action"] == "download":
            download_to_stage(url, Path(command["stage"]), command["extension"])
            result = {"downloaded": True}
        else:
            raise ValueError("Invalid worker command")
    except (CrawlError, DownloadError) as error:
        result = {"error": str(error)}
    except OSError:
        result = {"error": "The staged download could not be written."}
    except (KeyError, TypeError, ValueError):
        result = {"error": "The desktop job could not be started."}
    sys.stdout.buffer.write(json.dumps(result).encode("ascii") + b"\n")
    return 0
