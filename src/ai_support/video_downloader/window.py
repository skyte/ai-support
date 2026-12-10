"""Qt Widgets frontend for one desktop download job at a time."""

from dataclasses import dataclass
import json
from math import ceil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ai_support.crawler.public_http import MAX_URL_LENGTH

from .download import download_timeout
from .job_process import JobProcess, WINDOWS_BROWSER
from .sources import INSPECT_SECONDS
from .transfer import MAX_RATE, MB_BYTES


@dataclass
class _Job:
    command: dict
    directory: TemporaryDirectory[str] | None = None
    destination: Path | None = None
    stopped_message: str | None = None
    process_tree: JobProcess | None = None
    environment: QProcessEnvironment | None = None


class DownloaderWindow(QWidget):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Video Downloader")
        self.resize(640, 350)
        self._job: _Job | None = None
        self._closing = False
        self._settings = settings if settings is not None else QSettings("AI Support", "Video Downloader")
        self._progress_output = b""

        self._url = QLineEdit()
        self._url.setMaxLength(MAX_URL_LENGTH + 1)
        url_label = QLabel("&Page or video URL")
        url_label.setBuddy(self._url)
        self._inspect = QPushButton("Find videos")
        self._media = QComboBox()
        self._media.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        media_label = QLabel("&Video source")
        media_label.setBuddy(self._media)
        self._download = QPushButton("Save video")
        self._cancel = QPushButton("Cancel")
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)
        self._progress.setAccessibleName("Job in progress")
        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)

        self._folder = QLineEdit(str(self._default_folder()))
        self._folder.setReadOnly(True)
        folder_label = QLabel("&Download folder")
        folder_label.setBuddy(self._folder)
        self._browse = QPushButton("Browse…")
        folder_row = QHBoxLayout()
        folder_row.addWidget(self._folder)
        folder_row.addWidget(self._browse)
        self._speed_limit = QDoubleSpinBox()
        self._speed_limit.setRange(0, MAX_RATE / MB_BYTES)
        self._speed_limit.setDecimals(2)
        self._speed_limit.setSingleStep(0.1)
        self._speed_limit.setSuffix(" MB/s")
        self._speed_limit.setSpecialValueText("Unlimited")
        self._speed_limit.setValue(self._settings.value("speed_limit_mb", 0.0, type=float))
        preferences = QFormLayout()
        preferences.addRow(folder_label, folder_row)
        preferences.addRow("&Speed limit", self._speed_limit)

        layout = QVBoxLayout(self)
        for widget in (url_label, self._url, self._inspect, media_label, self._media):
            layout.addWidget(widget)
        layout.addLayout(preferences)
        for widget in (self._download, self._cancel, self._progress, self._status):
            layout.addWidget(widget)

        self._process = QProcess(self)
        self._process.readyReadStandardError.connect(self._read_progress)
        self._process.started.connect(self._send_command)
        self._process.finished.connect(self._job_finished)
        self._process.errorOccurred.connect(self._process_error)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._stop_job("The job exceeded its time limit."))
        self._url.textChanged.connect(self._url_changed)
        self._url.returnPressed.connect(self._find_videos)
        self._inspect.clicked.connect(self._find_videos)
        self._media.currentIndexChanged.connect(self._show_source_tooltip)
        self._download.clicked.connect(self._save_video)
        self._browse.clicked.connect(self._choose_folder)
        self._speed_limit.valueChanged.connect(lambda value: self._settings.setValue("speed_limit_mb", value))
        self._cancel.clicked.connect(lambda: self._stop_job("Cancelled."))
        self._set_busy(False)

    def _default_folder(self) -> Path:
        saved = self._settings.value("download_folder", "", type=str)
        if saved and Path(saved).is_dir():
            return Path(saved)
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        return Path(default) if default and Path(default).is_dir() else Path.home()

    def _choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Default download folder", self._folder.text())
        if path:
            self._folder.setText(path)
            self._settings.setValue("download_folder", path)

    def _url_changed(self) -> None:
        self._media.clear()
        self._status.clear()
        self._set_busy(self._job is not None)

    def _show_source_tooltip(self, index: int) -> None:
        tooltip = self._media.itemData(index, Qt.ItemDataRole.ToolTipRole) if index >= 0 else None
        self._media.setToolTip(tooltip or "")

    def _set_busy(self, busy: bool) -> None:
        self._url.setEnabled(not busy)
        self._inspect.setEnabled(not busy and bool(self._url.text().strip()))
        self._media.setEnabled(not busy and self._media.count() > 0)
        self._download.setEnabled(self._media.isEnabled())
        self._browse.setEnabled(not busy)
        self._speed_limit.setEnabled(not busy)
        self._cancel.setEnabled(busy)
        self._progress.setVisible(busy)

    def _find_videos(self) -> None:
        url = self._url.text().strip()
        if self._job is not None or not url:
            return
        self._media.clear()
        directory = None
        if WINDOWS_BROWSER:
            try:
                directory = TemporaryDirectory(prefix="ai-support-inspect-", delete=False)
            except OSError:
                pass
        self._start_job(_Job({"action": "inspect", "url": url}, directory), INSPECT_SECONDS + 5, "Looking for videos…")

    def _save_video(self) -> None:
        candidate = self._media.currentData()
        if self._job is not None or candidate is None:
            return
        suggested_path = Path(self._folder.text()) / candidate["filename"]
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save video", str(suggested_path), "Video (*.mp4 *.webm)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() not in {".mp4", ".webm"}:
            self._status.setText("Choose a filename ending in .mp4 or .webm.")
            return
        try:
            destination = destination.parent.resolve(strict=True) / destination.name
            if destination.exists() or destination.is_symlink():
                self._status.setText("A file already exists at that destination.")
                return
            directory = TemporaryDirectory(prefix=".ai-support-", dir=destination.parent, delete=False)
        except OSError:
            self._status.setText("Could not create a staging directory at that destination.")
            return
        rate_limit = round(self._speed_limit.value() * MB_BYTES)
        command = {
            "action": "download",
            "source": candidate["recipe"],
            "stage": str(Path(directory.name) / "media"),
            "extension": destination.suffix.lower(),
            "rate_limit": rate_limit,
        }
        self._start_job(_Job(command, directory, destination), download_timeout(rate_limit), "Downloading…")

    def _start_job(self, job: _Job, seconds: int, message: str) -> None:
        self._job = job
        self._progress_output = b""
        self._progress.setRange(0, 0)
        self._set_busy(True)
        self._status.setText(message)
        self._timer.start(seconds * 1000)
        job.environment = self._process.processEnvironment()
        environment = QProcessEnvironment(job.environment)
        if environment.isEmpty():
            environment = QProcessEnvironment.systemEnvironment()
        for name in ("DEBUG", "DEBUG_FILE", "PWDEBUG", "CHROME_LOG_FILE", "SSLKEYLOGFILE"):
            environment.remove(name)
        if self._can_contain_browser(job):
            for name in ("TMP", "TEMP"):
                environment.insert(name, job.directory.name)
        self._process.setProcessEnvironment(environment)
        self._process.start(sys.executable, ["-m", "ai_support.video_downloader", "--worker"])

    @staticmethod
    def _can_contain_browser(job: _Job) -> bool:
        return WINDOWS_BROWSER and job.directory is not None and (
            job.command["action"] == "inspect" or job.command.get("source", {}).get("strategy") == "browser"
        )

    def _send_command(self) -> None:
        job = self._job
        if job is None:
            return
        if job.stopped_message is not None:
            self._process.kill()
            return
        if self._can_contain_browser(job):
            try:
                job.process_tree = JobProcess(self._process.processId())
            except OSError:
                pass
        job.command["browser"] = job.process_tree is not None
        self._process.write(json.dumps(job.command, ensure_ascii=False).encode("utf-8"))
        self._process.closeWriteChannel()

    def _stop_job(self, message: str) -> None:
        if self._job is not None and self._job.stopped_message is None:
            self._job.stopped_message = message
            self._cancel.setEnabled(False)
            if self._job.process_tree is not None:
                try:
                    self._job.process_tree.terminate()
                    return
                except OSError:
                    pass
            self._process.kill()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._complete("Could not start the desktop worker.")

    def _read_progress(self) -> None:
        data = self._progress_output + bytes(self._process.readAllStandardError())
        *lines, pending = data.split(b"\n")
        self._progress_output = pending if len(pending) <= 1024 else b""
        if self._job is None or self._job.stopped_message is not None:
            return
        for line in lines:
            if line.startswith(b"progress ") and len(line) <= 1024:
                try:
                    self._show_progress(json.loads(line.removeprefix(b"progress ")))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue

    def _show_progress(self, progress: dict) -> None:
        if progress.get("resolving"):
            self._progress.setRange(0, 0)
            self._status.setText("Finding the selected video again…")
            return
        if progress["processing"]:
            self._progress.setRange(0, 0)
            self._status.setText("Preparing the video…")
            return
        fraction = progress["fraction"]
        if fraction is None:
            self._progress.setRange(0, 0)
        else:
            self._progress.setRange(0, 1000)
            self._progress.setValue(min(999, int(fraction * 1000)))
        amount = _format_size(progress["received"])
        if progress["total_bytes"]:
            amount += f" / {_format_size(progress['total_bytes'])}"
        details = [amount]
        if progress["rate"] > 0:
            details.append(f"{progress['rate'] / MB_BYTES:.2f} MB/s")
        if progress["eta_seconds"] is not None:
            minutes, seconds = divmod(ceil(progress["eta_seconds"]), 60)
            hours, minutes = divmod(minutes, 60)
            eta = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
            details.append(f"About {eta} left")
        elif fraction is None and progress["received"]:
            details.append("Time remaining unknown")
        self._status.setText(" · ".join(details))

    def _job_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        output = bytes(self._process.readAllStandardOutput())
        job = self._job
        if job is None:
            return
        self._timer.stop()
        if job.process_tree is not None:
            try:
                if job.process_tree.active():
                    job.process_tree.terminate()
            except OSError:
                self._complete("Could not confirm Chromium stopped. The staging directory was kept.", clean=False)
                return
        self._reap_and_finish(job, monotonic() + 5, output, exit_code, exit_status)

    def _reap_and_finish(self, job: _Job, deadline: float, output: bytes, exit_code, exit_status) -> None:
        if job.process_tree is not None:
            try:
                if job.process_tree.active() != 0:
                    if monotonic() >= deadline:
                        raise OSError("Browser descendants did not exit")
                    QTimer.singleShot(25, lambda: self._reap_and_finish(job, deadline, output, exit_code, exit_status))
                    return
            except OSError:
                self._complete("Could not confirm Chromium stopped. The staging directory was kept.", clean=False)
                return
        if job.stopped_message:
            self._complete(job.stopped_message)
            return
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self._complete("The desktop worker stopped unexpectedly.")
            return
        try:
            result = json.loads(output)
            if "error" in result:
                message = result["error"]
            elif job.destination is not None and result["downloaded"] is True:
                # Atomic publication fails if a file appeared after the dialog.
                job.destination.hardlink_to(str(job.command["stage"]))
                message = "Video saved."
            else:
                for index, candidate in enumerate(result["media"], start=1):
                    host = urlsplit(candidate["url"]).hostname
                    format_label = "HLS → MP4" if candidate["hls"] else candidate["extension"]
                    size = _format_size(candidate["size"]) if candidate["size"] is not None else "Size unknown"
                    if candidate["estimated_size"]:
                        size = f"~{size}"
                    name = candidate["name"]
                    if name == "Video":
                        name = f"Video {index}"
                    label = f"{size} · {format_label} · {name} · {host}"
                    self._media.addItem(label, candidate)
                    self._media.setItemData(self._media.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
                self._show_source_tooltip(self._media.currentIndex())
                if result.get("fallback_error"):
                    message = result["fallback_error"]
                elif self._media.count():
                    message = "Choose a video source to save."
                elif result["discovered"]:
                    message = "The page only exposed unsupported video sources."
                elif self._can_contain_browser(job) and job.process_tree is None:
                    message = "Chromium discovery is unavailable because its process could not be contained."
                else:
                    message = "No supported video sources were found."
        except FileExistsError:
            message = "A file already exists at that destination."
        except OSError:
            message = "Could not finalize the download on the selected filesystem."
        except (KeyError, TypeError, ValueError):
            message = "The desktop worker returned an invalid result."
        self._complete(message)

    def _complete(self, message: str, *, clean: bool = True) -> None:
        job, self._job = self._job, None
        self._timer.stop()
        if job is not None:
            if job.process_tree is not None:
                job.process_tree.close()
            if job.environment is not None:
                self._process.setProcessEnvironment(job.environment)
            if clean and job.directory is not None:
                try:
                    job.directory.cleanup()
                except OSError:
                    message = f"{message} Could not remove the staging directory."
        self._set_busy(False)
        self._status.setText(message)
        if self._closing:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._job is None:
            event.accept()
            return
        event.ignore()
        self._closing = True
        self._stop_job("Cancelled.")


def _format_size(byte_count: int) -> str:
    if byte_count >= MB_BYTES:
        return f"{byte_count / MB_BYTES:,.1f} MB"
    if byte_count >= 1000:
        return f"{byte_count / 1000:,.1f} KB"
    return f"{byte_count:,} B"
