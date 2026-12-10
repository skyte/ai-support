"""Run one cancellable desktop job without importing Qt."""

import json
from pathlib import Path
import sys
from time import monotonic

from ai_support.crawler import CrawlError

from .. import DownloadError
from ..job_policy import INSPECT_SECONDS
from .discovery import inspect_sources
from .save import save_source
from .source import Source, validate_url
from ..media.transfer import Transfer

_MAX_COMMAND_BYTES = 64 * 1024


def run_worker() -> int:
    started = monotonic()
    try:
        payload = sys.stdin.buffer.read(_MAX_COMMAND_BYTES + 1)
        if len(payload) > _MAX_COMMAND_BYTES:
            raise ValueError("Worker command too large")
        command = json.loads(payload)
        if not isinstance(command, dict):
            raise ValueError("Invalid worker command")
        browser = command.get("browser", False)
        if type(browser) is not bool:
            raise ValueError("Invalid browser capability")
        if command["action"] == "inspect":
            url = command["url"]
            validate_url(url)
            result = inspect_sources(url, started + INSPECT_SECONDS, browser=browser)
        elif command["action"] == "download":
            transfer = Transfer(command.get("rate_limit", 0), _report_progress)
            source = Source.from_command(command["source"])
            stage = Path(command["stage"])
            if not stage.is_absolute() or stage.name != "media":
                raise ValueError("Invalid job staging path")
            # The desktop supervises inactivity while transport calls retain their I/O timeouts.
            deadline = float("inf")
            save_source(
                source, stage, command["extension"], transfer=transfer,
                deadline=deadline, browser=browser,
            )
            if source.strategy != "yt-dlp":
                from ..media.mux import validate_stage

                transfer.processing()
                validate_stage(stage, source.extension, deadline)
            result = {"downloaded": True}
        else:
            raise ValueError("Invalid worker command")
    except (CrawlError, DownloadError) as error:
        result = {"error": str(error)}
    except OSError:
        result = {"error": "The staged download could not be written."}
    except (KeyError, TypeError, ValueError):
        result = {"error": "The desktop job could not be started."}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n")
    return 0


def _report_progress(progress: dict) -> None:
    sys.stderr.write("progress " + json.dumps(progress) + "\n")
    sys.stderr.flush()
