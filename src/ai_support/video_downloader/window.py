"""Qt Widgets frontend for one desktop download job at a time."""

from dataclasses import dataclass
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ai_support.crawler.public_http import MAX_URL_LENGTH

from .download import DOWNLOAD_SECONDS


@dataclass
class _Job:
    command: dict[str, str]
    directory: TemporaryDirectory[str] | None = None
    destination: Path | None = None
    stopped_message: str | None = None


class DownloaderWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Video Downloader")
        self.resize(520, 270)
        self._job: _Job | None = None
        self._closing = False

        self._url = QLineEdit()
        self._url.setMaxLength(MAX_URL_LENGTH + 1)
        url_label = QLabel("&Page or video URL")
        url_label.setBuddy(self._url)
        self._inspect = QPushButton("Find videos")
        self._media = QComboBox()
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

        layout = QVBoxLayout(self)
        for widget in (
            url_label, self._url, self._inspect, media_label, self._media,
            self._download, self._cancel, self._progress, self._status,
        ):
            layout.addWidget(widget)

        self._process = QProcess(self)
        self._process.setStandardErrorFile(QProcess.nullDevice())
        self._process.started.connect(self._send_command)
        self._process.finished.connect(self._job_finished)
        self._process.errorOccurred.connect(self._process_error)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._stop_job("The job exceeded its time limit."))
        self._url.textChanged.connect(self._url_changed)
        self._url.returnPressed.connect(self._find_videos)
        self._inspect.clicked.connect(self._find_videos)
        self._download.clicked.connect(self._save_video)
        self._cancel.clicked.connect(lambda: self._stop_job("Cancelled."))
        self._set_busy(False)

    def _url_changed(self) -> None:
        self._media.clear()
        self._status.clear()
        self._set_busy(self._job is not None)

    def _set_busy(self, busy: bool) -> None:
        self._url.setEnabled(not busy)
        self._inspect.setEnabled(not busy and bool(self._url.text().strip()))
        self._media.setEnabled(not busy and self._media.count() > 0)
        self._download.setEnabled(self._media.isEnabled())
        self._cancel.setEnabled(busy)
        self._progress.setVisible(busy)

    def _find_videos(self) -> None:
        url = self._url.text().strip()
        if self._job is not None or not url:
            return
        self._media.clear()
        self._start_job(_Job({"action": "inspect", "url": url}), 35, "Looking for videos…")

    def _save_video(self) -> None:
        candidate = self._media.currentData()
        if self._job is not None or candidate is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save video", f"video{candidate['extension']}", "Video (*.mp4 *.webm)",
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
            directory = TemporaryDirectory(prefix=".ai-support-", dir=destination.parent)
        except OSError:
            self._status.setText("Could not create a staging directory at that destination.")
            return
        command = {
            "action": "download",
            "url": candidate["url"],
            "stage": str(Path(directory.name) / "media"),
            "extension": destination.suffix.lower(),
        }
        self._start_job(_Job(command, directory, destination), DOWNLOAD_SECONDS, "Downloading…")

    def _start_job(self, job: _Job, seconds: int, message: str) -> None:
        self._job = job
        self._set_busy(True)
        self._status.setText(message)
        self._timer.start(seconds * 1000)
        self._process.start(sys.executable, ["-m", "ai_support.video_downloader", "--worker"])

    def _send_command(self) -> None:
        if self._job is None:
            return
        if self._job.stopped_message is not None:
            self._process.kill()
            return
        self._process.write(json.dumps(self._job.command).encode("ascii"))
        self._process.closeWriteChannel()

    def _stop_job(self, message: str) -> None:
        if self._job is not None and self._job.stopped_message is None:
            self._job.stopped_message = message
            self._cancel.setEnabled(False)
            self._process.kill()

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._complete("Could not start the desktop worker.")

    def _job_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        output = bytes(self._process.readAllStandardOutput())
        job = self._job
        if job is None:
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
                job.destination.hardlink_to(job.command["stage"])
                message = "Video saved."
            else:
                for index, candidate in enumerate(result["media"], start=1):
                    host = urlsplit(candidate["url"]).hostname
                    format_label = "HLS → MP4" if candidate["hls"] else candidate["extension"]
                    label = f"Video {index} ({format_label}) · {host}"
                    self._media.addItem(label, candidate)
                if result.get("fallback_error"):
                    message = result["fallback_error"]
                elif self._media.count():
                    message = "Choose a video source to save."
                elif result["discovered"]:
                    message = "The page only exposed unsupported video sources."
                else:
                    message = "No video sources found in the page HTML."
        except FileExistsError:
            message = "A file already exists at that destination."
        except OSError:
            message = "Could not finalize the download on the selected filesystem."
        except (KeyError, TypeError, ValueError):
            message = "The desktop worker returned an invalid result."
        self._complete(message)

    def _complete(self, message: str) -> None:
        job, self._job = self._job, None
        self._timer.stop()
        if job is not None and job.directory is not None:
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
