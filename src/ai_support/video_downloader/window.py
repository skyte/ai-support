"""Qt Widgets frontend for one desktop download job at a time."""

from math import ceil
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QSettings, QStandardPaths, QTimer, Qt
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
from .desktop_job import DesktopJob, JobResult
from .sources import INSPECT_SECONDS
from .transfer import MAX_RATE, MB_BYTES


class DownloaderWindow(QWidget):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Video Downloader")
        self.resize(640, 350)
        self._job: DesktopJob | None = None
        self._closing = False
        self._settings = settings if settings is not None else QSettings("AI Support", "Video Downloader")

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
        self._start_job({"action": "inspect", "url": url}, INSPECT_SECONDS + 5, "Looking for videos…")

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
        except OSError:
            self._status.setText("Could not create a staging directory at that destination.")
            return
        rate_limit = round(self._speed_limit.value() * MB_BYTES)
        command = {
            "action": "download",
            "source": candidate["recipe"],
            "extension": destination.suffix.lower(),
            "rate_limit": rate_limit,
        }
        self._start_job(command, download_timeout(rate_limit), "Downloading…", destination=destination)

    def _start_job(self, command: dict, seconds: int, message: str, *, destination: Path | None = None) -> None:
        job = DesktopJob(command, seconds, self, destination=destination)
        self._job = job
        job.progress.connect(self._receive_progress)
        job.completed.connect(self._job_finished)
        self._progress.setRange(0, 0)
        self._set_busy(True)
        self._status.setText(message)
        job.start()

    def _stop_job(self, message: str) -> None:
        if self._job is not None:
            self._cancel.setEnabled(False)
            self._job.stop(message)

    def _receive_progress(self, progress: dict) -> None:
        try:
            self._show_progress(progress)
        except (KeyError, TypeError, ValueError, OverflowError):
            return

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

    def _job_finished(self, result: JobResult) -> None:
        job, self._job = self._job, None
        message = result.message
        if result.inspection is not None:
            try:
                status = self._show_inspection(result.inspection, job)
            except (KeyError, TypeError, ValueError):
                self._media.clear()
                status = "The desktop worker returned an invalid result."
            message = f"{status} {message}".strip()
        self._set_busy(False)
        self._status.setText(message)
        if self._closing:
            QTimer.singleShot(0, self.close)

    def _show_inspection(self, result: dict, job: DesktopJob) -> str:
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
            return result["fallback_error"]
        if self._media.count():
            return "Choose a video source to save."
        if result["discovered"]:
            return "The page only exposed unsupported video sources."
        if job._can_contain_browser() and job.process_tree is None:
            return "Chromium discovery is unavailable because its process could not be contained."
        return "No supported video sources were found."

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
