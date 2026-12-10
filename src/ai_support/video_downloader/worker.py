"""Run one cancellable desktop job without importing Qt."""

import json
from dataclasses import replace
from pathlib import Path
import sys

from ai_support.crawler import CrawlError, read_page
from ai_support.crawler.public_http import MAX_URL_LENGTH

from . import DownloadError
from .download import download_to_stage
from .metadata import describe_media
from .player_frame import find_player_source
from .transfer import Transfer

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
            page = read_page(url, verify_tls=False)
            candidates = list(page.media)
            fallback_error = None
            try:
                preferred = find_player_source(page)
                if preferred is not None:
                    title = next((candidate.title for candidate in candidates if candidate.title), None)
                    preferred = replace(preferred, title=title)
                    candidates = [candidate for candidate in candidates if candidate.url != preferred.url]
                    candidates.insert(0, preferred)
            except CrawlError as error:
                fallback_error = str(error)
            media = describe_media(candidates, page.title)
            result = {"media": media, "discovered": bool(candidates), "fallback_error": fallback_error}
        elif command["action"] == "download":
            transfer = Transfer(command.get("rate_limit", 0), _report_progress)
            download_to_stage(url, Path(command["stage"]), command["extension"], transfer=transfer)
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


def _report_progress(progress: dict) -> None:
    sys.stderr.write("progress " + json.dumps(progress) + "\n")
    sys.stderr.flush()
