"""Own a single Qt worker process and its job files."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from ..job_policy import TRANSFER_CHUNK_BYTES, WINDOWS_BROWSER
from .job_process import JobProcess

_ERROR_SHARING_VIOLATION = 32
_PROFILE_CLEANUP_SECONDS = 2


@dataclass(frozen=True)
class JobResult:
    message: str = ""
    inspection: dict | None = None
    published: bool = False


class PauseState(Enum):
    RUNNING = "Downloading…"
    PAUSING = "Pausing…"
    PAUSED = "Paused"


class DesktopJob(QObject):
    progress = Signal(dict)
    pause_changed = Signal(object)
    completed = Signal(object)

    def __init__(
        self, command: dict, seconds: int, parent: QObject, *, destination: Path | None = None,
        reserve: Callable[[int], tuple[int, float]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.command = command
        self.destination = destination
        self._reserve = reserve
        self.directory: TemporaryDirectory[str] | None = None
        self.process_tree: JobProcess | None = None
        self.stopped_message: str | None = None
        self.process = QProcess(self)
        self.process.started.connect(self._send_command)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)
        self.process.readyReadStandardError.connect(self._read_progress)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)
        self._seconds = seconds
        self._progress_output = b""
        self._settled = False
        self._processing = False
        self._pause_requested = False
        self._held_bandwidth: tuple[int, float] | None = None

    def start(self) -> None:
        if self.destination is not None:
            try:
                self.directory = TemporaryDirectory(prefix=".skyte-tools-", dir=self.destination.parent, delete=False)
            except OSError:
                self._complete(JobResult("Could not create a staging directory at that destination."))
                return
            self.command["stage"] = str(Path(self.directory.name) / "media")
        elif WINDOWS_BROWSER:
            try:
                self.directory = TemporaryDirectory(prefix="skyte-tools-inspect-", delete=False)
            except OSError:
                pass
        self.timer.start(self._seconds * 1000)
        self._start_process()

    def _start_process(self) -> None:
        environment = self.process.processEnvironment()
        if environment.isEmpty():
            environment = QProcessEnvironment.systemEnvironment()
        for name in ("DEBUG", "DEBUG_FILE", "PWDEBUG", "CHROME_LOG_FILE", "SSLKEYLOGFILE"):
            environment.remove(name)
        if self._can_contain_browser():
            for name in ("TMP", "TEMP"):
                environment.insert(name, self.directory.name)
        self.process.setProcessEnvironment(environment)
        module = [] if getattr(sys, "frozen", False) else ["-m", "skyte_tools.video_downloader"]
        self.process.start(sys.executable, [*module, "--worker"])

    def _can_contain_browser(self) -> bool:
        return WINDOWS_BROWSER and self.directory is not None and (
            self.command["action"] == "inspect" or self.command.get("source", {}).get("strategy") == "browser"
        )

    def _send_command(self) -> None:
        if self.stopped_message is not None:
            self.process.kill()
            return
        if self._can_contain_browser():
            try:
                self.process_tree = JobProcess(self.process.processId())
            except OSError:
                pass
        self.command["browser"] = self.process_tree is not None
        if self._reserve is not None:
            self.command["shared_pacing"] = True
        self.process.write(json.dumps(self.command, ensure_ascii=False).encode("utf-8") + b"\n")
        if self._reserve is None:
            self.process.closeWriteChannel()
        else:
            self.pause_changed.emit(self.pause_state)

    @property
    def can_pause(self) -> bool:
        return (
            self._reserve is not None and not self._settled and not self._processing and self.stopped_message is None
            and self.process.state() == QProcess.ProcessState.Running
        )

    @property
    def pause_state(self) -> PauseState:
        if self._held_bandwidth is not None:
            return PauseState.PAUSED
        return PauseState.PAUSING if self._pause_requested else PauseState.RUNNING

    def toggle_pause(self) -> None:
        if not self.can_pause:
            return
        if self._pause_requested:
            self._resume_transfer()
        else:
            self._pause_requested = True
        self.pause_changed.emit(self.pause_state)

    def _resume_transfer(self) -> None:
        self._pause_requested = False
        if self._held_bandwidth is not None:
            size, paused_at = self._held_bandwidth
            self._held_bandwidth = None
            self.timer.start(self._seconds * 1000)
            self._send_bandwidth(size, monotonic() - paused_at)

    def stop(self, message: str) -> None:
        if self._settled or self.stopped_message is not None:
            return
        self.stopped_message = message
        if self.process_tree is not None:
            try:
                self.process_tree.terminate()
                return
            except OSError:
                pass
        if self.process.state() == QProcess.ProcessState.Running:
            self.process.kill()

    def _timeout(self) -> None:
        if self.destination is not None:
            self.stop("The download exceeded its time limit without progress.")
        else:
            self.stop("The job exceeded its time limit.")

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._complete(JobResult(self.stopped_message or "Could not start the desktop worker."))
        elif error == QProcess.ProcessError.WriteError:
            self.stop("Could not send data to the desktop worker.")

    def _read_progress(self) -> None:
        data = bytes(self.process.readAllStandardError())
        lines = (self._progress_output + data).split(b"\n")
        self._progress_output = lines.pop()[-1024:]
        if self.stopped_message is not None:
            return
        for line in lines:
            if self._reserve is not None and line.startswith(b"pace "):
                self._request_bandwidth(line.removeprefix(b"pace ").removesuffix(b"\r"))
            elif line.startswith(b"progress ") and len(line) <= 1024:
                try:
                    record = json.loads(line.removeprefix(b"progress "))
                except (ValueError, UnicodeError):
                    continue
                if isinstance(record, dict):
                    if record.get("processing") is True:
                        self._processing = True
                        if self._pause_requested:
                            self._resume_transfer()
                    if self.destination is not None and self.timer.isActive():
                        self.timer.start(self._seconds * 1000)
                    self.progress.emit(record)

    def _request_bandwidth(self, field: bytes) -> None:
        if len(field) > len(str(TRANSFER_CHUNK_BYTES)) or not field.isdigit():
            self.stop("The desktop worker requested invalid download bandwidth.")
            return
        size = int(field)
        if not 0 < size <= TRANSFER_CHUNK_BYTES or self._held_bandwidth is not None:
            self.stop("The desktop worker requested invalid download bandwidth.")
            return
        if self._pause_requested:
            self._held_bandwidth = (size, monotonic())
            self.timer.stop()
            self.pause_changed.emit(self.pause_state)
        else:
            self._send_bandwidth(size)

    def _send_bandwidth(self, size: int, paused_for: float = 0.0) -> None:
        assert self._reserve is not None
        granted, ready_at = self._reserve(size)
        response = f"{granted} {ready_at} {paused_for:.6f}\n".encode("ascii")
        if self.process.write(response) != len(response):
            self.stop("Could not send the download bandwidth allowance.")

    def _process_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        self.timer.stop()
        output = bytes(self.process.readAllStandardOutput())
        if self.process_tree is not None:
            try:
                if self.process_tree.active():
                    self.process_tree.terminate()
            except OSError:
                self._containment_failed()
                return
        self._reap_and_finish(monotonic() + 5, output, exit_code, exit_status)

    def _reap_and_finish(self, deadline: float, output: bytes, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self.process_tree is not None:
            try:
                if self.process_tree.active():
                    if monotonic() >= deadline:
                        raise OSError("Browser descendants did not exit")
                    QTimer.singleShot(25, self, lambda: self._reap_and_finish(deadline, output, exit_code, exit_status))
                    return
            except OSError:
                self._containment_failed()
                return
        if self.stopped_message is not None:
            result = JobResult(self.stopped_message)
        elif exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            result = JobResult("The desktop worker stopped unexpectedly.")
        else:
            result = self._result(output)
        self._complete(result)

    def _result(self, output: bytes) -> JobResult:
        try:
            result = json.loads(output)
            if "error" in result and isinstance(result["error"], str):
                return JobResult(result["error"])
            if self.destination is not None:
                if result["downloaded"] is not True:
                    raise ValueError("Missing download confirmation")
                # An existing target makes publication fail atomically.
                self.destination.hardlink_to(self.command["stage"])
                return JobResult("Video saved.", published=True)
            if not isinstance(result["media"], list):
                raise ValueError("Invalid media list")
            return JobResult(inspection=result)
        except FileExistsError:
            return JobResult("A file already exists at that destination.")
        except OSError:
            return JobResult("Could not finalize the download on the selected filesystem.")
        except (KeyError, TypeError, ValueError):
            return JobResult("The desktop worker returned an invalid result.")

    def _containment_failed(self) -> None:
        self._complete(JobResult("Could not confirm Chromium stopped. The staging directory was kept."), clean=False)

    def _complete(self, result: JobResult, *, clean: bool = True) -> None:
        if self._settled:
            return
        self._settled = True
        self.timer.stop()
        if self.process_tree is not None:
            self.process_tree.close()
        if clean and self.directory is not None:
            self._remove_directory(self.directory, result, monotonic() + _PROFILE_CLEANUP_SECONDS)
        else:
            self._emit_completed(result)

    def _remove_directory(self, directory: TemporaryDirectory[str], result: JobResult, deadline: float) -> None:
        try:
            directory.cleanup()
        except OSError as error:
            # Chromium profile files can remain locked briefly after the job becomes empty.
            if (
                self.process_tree is not None and getattr(error, "winerror", None) == _ERROR_SHARING_VIOLATION
                and monotonic() < deadline
            ):
                QTimer.singleShot(50, self, lambda: self._remove_directory(directory, result, deadline))
                return
            message = f"{result.message} Could not remove the staging directory.".strip()
            result = JobResult(message, result.inspection, result.published)
        self._emit_completed(result)

    def _emit_completed(self, result: JobResult) -> None:
        self.completed.emit(result)
        self.deleteLater()
