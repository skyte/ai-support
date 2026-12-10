"""Qt Widgets frontend for video discovery and queued downloads."""

from collections import Counter
from dataclasses import dataclass
from html import escape
from math import ceil
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QSettings, QStandardPaths, QTimer, Qt, QUrl, QVariantAnimation
from PySide6.QtGui import QCloseEvent, QColor, QDesktopServices, QHideEvent, QPaintEvent, QPainter, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from skyte_tools.crawler.public_http import MAX_URL_LENGTH

from .desktop_job import DesktopJob, JobResult
from ..job_policy import INSPECT_SECONDS, MAX_RATE, MB_BYTES, MIN_RATE
from .queue import DownloadQueue, DownloadRequest


_DEFAULT_SPEED_LIMIT_MB = 5.0


class _SearchActivityBar(QProgressBar):
    def __init__(self) -> None:
        super().__init__()
        self.setRange(0, 0)
        self.setTextVisible(False)
        self.setAccessibleName("Video search in progress")
        self.setFixedHeight(4)
        size_policy = self.sizePolicy()
        size_policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(size_policy)

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(2_000)
        self._animation.setLoopCount(-1)
        self._animation.setKeyValues([(0.0, 0.0), (0.5, 1.0), (1.0, 0.0)])
        self._animation.valueChanged.connect(lambda _: self.update())

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._animation.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._animation.stop()
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        segment_width = max(1, self.width() // 5)
        offset = round(self._animation.currentValue() * (self.width() - segment_width))
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), self.palette().midlight())
            painter.fillRect(offset, 0, segment_width, self.height(), QColor("#2583da"))


@dataclass
class DownloadRow:
    item: QTableWidgetItem
    finished: bool = False
    saved_parent: Path | None = None


class DownloaderWindow(QWidget):
    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Skyte Video Downloader")
        self.resize(740, 520)
        self._job: DesktopJob | None = None
        self._closing = False
        self._rows: dict[int, DownloadRow] = {}
        self._next_row_id = 0
        self._settings = settings if settings is not None else QSettings("Skyte Tools", "Video Downloader")

        self._url = QLineEdit()
        self._url.setMaxLength(MAX_URL_LENGTH + 1)
        url_label = QLabel("&Page or video URL")
        url_label.setBuddy(self._url)
        self._inspect = QPushButton("Find videos")
        self._media = QComboBox()
        self._media.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        media_label = QLabel("&Video source")
        media_label.setBuddy(self._media)
        self._source_details = QLabel()
        self._source_details.setTextFormat(Qt.TextFormat.PlainText)
        self._source_details.setWordWrap(True)
        self._source_details.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._source_details.hide()
        self._download = QPushButton("Add to downloads")
        self._cancel = QPushButton("Cancel search")
        self._cancel_download = QPushButton("Cancel selected download")
        self._open_folder = QPushButton("Open folder")
        self._clear_finished = QPushButton("Clear finished")
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(("File", "Status", "Progress", "Speed", "ETA"))
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.horizontalHeader().setSectionResizeMode(0, self._table.horizontalHeader().ResizeMode.Stretch)
        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._search_activity = _SearchActivityBar()

        self._folder = QLineEdit(str(self._default_folder()))
        self._folder.setReadOnly(True)
        folder_label = QLabel("&Download folder")
        folder_label.setBuddy(self._folder)
        self._browse = QPushButton("Browse…")
        folder_row = QHBoxLayout()
        folder_row.addWidget(self._folder)
        folder_row.addWidget(self._browse)
        saved_speed = self._settings.value("speed_limit_mb", 0.0, type=float)
        self._speed_limit_enabled = QCheckBox("Limit total download &speed")
        self._speed_limit_enabled.setChecked(
            self._settings.value("speed_limit_enabled", saved_speed > 0, type=bool),
        )
        self._speed_limit = QDoubleSpinBox()
        self._speed_limit.setDecimals(2)
        self._speed_limit.setRange(MIN_RATE / MB_BYTES, MAX_RATE / MB_BYTES)
        self._speed_limit.setSingleStep(0.1)
        self._speed_limit.setSuffix(" MB/s")
        self._speed_limit.setAccessibleName("Total download speed limit")
        self._speed_limit.setValue(saved_speed if saved_speed > 0 else _DEFAULT_SPEED_LIMIT_MB)
        preferences = QFormLayout()
        preferences.addRow(folder_label, folder_row)
        preferences.addRow(self._speed_limit_enabled, self._speed_limit)
        self._max_parallel = QSpinBox()
        self._max_parallel.setRange(1, 4)
        self._max_parallel.setKeyboardTracking(False)
        try:
            cap = int(self._settings.value("max_parallel_downloads", "1", type=str))
        except (TypeError, ValueError):
            cap = 1
        self._max_parallel.setValue(cap if 1 <= cap <= 4 else 1)
        self._queue = DownloadQueue(self._max_parallel.value(), self)
        self._queue.set_speed_limit(self._effective_speed_limit())
        self._queue.changed.connect(self._queue_changed)
        self._queue.started.connect(lambda row_id: self._set_row(row_id, "Downloading…"))
        self._queue.cancelling.connect(lambda row_id: self._set_row(row_id, "Cancelling…"))
        self._queue.progress.connect(self._show_download_progress)
        self._queue.completed.connect(self._finish_download)
        parallel_label = QLabel("&Max parallel downloads")
        parallel_label.setBuddy(self._max_parallel)
        self._download_counts = QLabel()
        self._download_counts.setTextFormat(Qt.TextFormat.PlainText)
        download_controls = QHBoxLayout()
        download_controls.addWidget(parallel_label)
        download_controls.addWidget(self._max_parallel)
        download_controls.addWidget(self._download_counts)
        download_controls.addStretch()

        layout = QVBoxLayout(self)
        url_row = QHBoxLayout()
        url_row.addWidget(self._url, 1)
        url_row.addWidget(self._inspect)
        layout.addWidget(url_label)
        layout.addLayout(url_row)
        for widget in (media_label, self._media, self._source_details):
            layout.addWidget(widget)
        layout.addLayout(preferences)
        for widget in (self._download, self._cancel, self._status):
            layout.addWidget(widget)
        layout.addLayout(download_controls)
        layout.addWidget(self._table, 1)
        row_actions = QHBoxLayout()
        for button in (self._cancel_download, self._open_folder, self._clear_finished):
            row_actions.addWidget(button)
        row_actions.addStretch()
        layout.addLayout(row_actions)
        layout.addWidget(self._search_activity)

        self._url.textChanged.connect(self._url_changed)
        self._url.returnPressed.connect(self._find_videos)
        self._inspect.clicked.connect(self._find_videos)
        self._media.currentIndexChanged.connect(self._show_source_details)
        self._download.clicked.connect(self._save_video)
        self._browse.clicked.connect(self._choose_folder)
        self._speed_limit_enabled.toggled.connect(self._set_speed_limit)
        self._speed_limit.valueChanged.connect(self._set_speed_limit)
        self._cancel.clicked.connect(lambda: self._stop_job("Cancelled."))
        self._cancel_download.clicked.connect(self._cancel_selected)
        self._open_folder.clicked.connect(self._open_selected_folder)
        self._clear_finished.clicked.connect(self._clear_finished_rows)
        self._table.itemSelectionChanged.connect(self._update_download_actions)
        self._max_parallel.valueChanged.connect(self._set_parallel_limit)
        self._set_busy(False)
        self._queue_changed()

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

    def _show_source_details(self, index: int) -> None:
        candidate = self._media.itemData(index) if index >= 0 else None
        details = self._format_source_details(candidate) if candidate is not None else ""
        self._source_details.setText(details)
        self._source_details.setVisible(bool(details))
        self._media.setAccessibleDescription(details)
        tooltip = self._media.itemData(index, Qt.ItemDataRole.ToolTipRole) if index >= 0 else None
        self._media.setToolTip(tooltip or "")

    @staticmethod
    def _format_source_details(candidate: dict) -> str:
        host = urlsplit(candidate["url"]).hostname
        format_label = "HLS → MP4" if candidate["hls"] else candidate["extension"].lstrip(".").upper()
        size = candidate["size"]
        size_text = "Size unknown" if size is None else _format_size(size)
        if size is not None and candidate["estimated_size"]:
            size_text = f"~{size_text}"
        return " · ".join(part for part in (format_label, size_text, host) if part)

    def _set_busy(self, busy: bool) -> None:
        composing = not busy and not self._closing
        searching = self._job is not None and self._job.command["action"] == "inspect"
        self._search_activity.setVisible(searching and not self._closing)
        self._url.setEnabled(composing)
        self._inspect.setEnabled(composing and bool(self._url.text().strip()))
        self._media.setEnabled(composing and self._media.count() > 0)
        self._download.setEnabled(self._media.isEnabled())
        self._browse.setEnabled(not self._closing)
        self._speed_limit_enabled.setEnabled(not self._closing)
        self._update_speed_limit_editor()
        self._max_parallel.setEnabled(not self._closing)
        self._cancel.setEnabled(busy and not self._closing)
        self._update_download_actions()

    def _find_videos(self) -> None:
        url = self._url.text().strip()
        if self._closing or self._job is not None or not url:
            return
        self._media.clear()
        self._start_job({"action": "inspect", "url": url}, INSPECT_SECONDS + 5, "Looking for videos…")

    def _save_video(self) -> None:
        candidate = self._media.currentData()
        if self._closing or self._job is not None or candidate is None:
            return
        suggested_path = Path(self._folder.text()) / candidate["filename"]
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save video", str(suggested_path), "Video (*.mp4 *.webm)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if not filename or self._closing:
            return
        selected = Path(filename).absolute()
        if selected.suffix.lower() not in {".mp4", ".webm"}:
            self._status.setText("Choose a filename ending in .mp4 or .webm.")
            return
        try:
            destination = selected.parent.resolve(strict=True) / selected.name
            if destination.exists() or destination.is_symlink():
                self._status.setText("A file already exists at that destination.")
                return
        except (OSError, RuntimeError):
            self._status.setText("Could not access the selected destination.")
            return
        request = DownloadRequest(self._next_row_id, candidate["recipe"], selected, destination)
        if not self._queue.enqueue(request):
            self._status.setText("A download already uses that destination.")
            return
        self._next_row_id += 1
        self._add_download_row(request)

    def _start_job(self, command: dict, seconds: int, message: str, *, destination: Path | None = None) -> None:
        job = DesktopJob(command, seconds, self, destination=destination)
        self._job = job
        job.completed.connect(self._job_finished)
        self._set_busy(True)
        self._status.setText(message)
        job.start()

    def _stop_job(self, message: str) -> None:
        if self._job is not None:
            self._cancel.setEnabled(False)
            self._job.stop(message)

    def _set_parallel_limit(self, cap: int) -> None:
        self._settings.setValue("max_parallel_downloads", cap)
        self._queue.set_limit(cap)

    def _effective_speed_limit(self) -> int:
        return round(self._speed_limit.value() * MB_BYTES) if self._speed_limit_enabled.isChecked() else 0

    def _update_speed_limit_editor(self) -> None:
        self._speed_limit.setEnabled(not self._closing and self._speed_limit_enabled.isChecked())

    def _set_speed_limit(self) -> None:
        self._settings.setValue("speed_limit_enabled", self._speed_limit_enabled.isChecked())
        self._settings.setValue("speed_limit_mb", self._speed_limit.value())
        self._update_speed_limit_editor()
        self._queue.set_speed_limit(self._effective_speed_limit())

    def _queue_changed(self) -> None:
        running, queued = self._queue.counts
        self._download_counts.setText(f"{running} running · {queued} queued")
        self._update_download_actions()

    def _add_download_row(self, request: DownloadRequest) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        values = (request.destination.name, "Queued", "", "", "")
        for column, value in enumerate(values):
            self._table.setItem(row, column, QTableWidgetItem(value))
        item = self._table.item(row, 0)
        item.setData(Qt.ItemDataRole.UserRole, request.row_id)
        self._rows[request.row_id] = DownloadRow(item)
        self._update_download_actions()

    def _set_row(self, row_id: int, status: str, progress: str = "", speed: str = "", eta: str = "") -> None:
        row = self._table.row(self._rows[row_id].item)
        for column, value in enumerate((status, progress, speed, eta), start=1):
            self._table.item(row, column).setText(value)

    def _selected_row_id(self) -> int | None:
        selection = self._table.selectionModel().selectedRows()
        return selection[0].data(Qt.ItemDataRole.UserRole) if selection else None

    def _update_download_actions(self) -> None:
        row_id = self._selected_row_id()
        row = self._rows.get(row_id)
        self._cancel_download.setEnabled(not self._closing and self._queue.can_cancel(row_id))
        self._open_folder.setEnabled(not self._closing and row is not None and row.saved_parent is not None)
        self._clear_finished.setEnabled(not self._closing and any(row.finished for row in self._rows.values()))

    def _open_selected_folder(self) -> None:
        row = self._rows.get(self._selected_row_id())
        if self._closing or row is None or row.saved_parent is None:
            return
        try:
            if row.saved_parent.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(row.saved_parent))):
                return
        except OSError:
            pass
        self._status.setText("Could not open the saved download folder.")

    def _clear_finished_rows(self) -> None:
        if self._closing:
            return
        finished = [(self._table.row(row.item), row_id) for row_id, row in self._rows.items() if row.finished]
        if any(row_id == self._selected_row_id() for _, row_id in finished):
            self._table.clearSelection()
        for index, row_id in sorted(finished, reverse=True):
            del self._rows[row_id]
            self._table.removeRow(index)
        self._update_download_actions()

    def _cancel_selected(self) -> None:
        self._queue.cancel(self._selected_row_id())

    def _show_download_progress(self, row_id: int, progress: dict) -> None:
        if progress.get("resolving"):
            self._set_row(row_id, "Finding the selected video again…")
            return
        try:
            if progress["processing"]:
                self._set_row(row_id, "Preparing the video…")
                return
            amount = _format_size(progress["received"])
            if progress["total_bytes"]:
                amount += f" / {_format_size(progress['total_bytes'])}"
            fraction = progress["fraction"]
            if fraction is not None:
                amount = f"{min(99, int(fraction * 100))}% · {amount}"
            speed = f"{progress['rate'] / MB_BYTES:.2f} MB/s" if progress["rate"] > 0 else ""
            eta = ""
            if progress["eta_seconds"] is not None:
                minutes, seconds = divmod(ceil(progress["eta_seconds"]), 60)
                hours, minutes = divmod(minutes, 60)
                eta = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        self._set_row(row_id, "Downloading…", amount, speed, eta)

    def _finish_download(self, request: DownloadRequest, result: JobResult) -> None:
        row = self._rows[request.row_id]
        row.finished = True
        if result.published:
            row.saved_parent = request.destination.parent
        self._set_row(request.row_id, result.message, "100%" if result.published else "")
        self._update_download_actions()
        self._close_if_idle()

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
        self._close_if_idle()

    def _show_inspection(self, result: dict, job: DesktopJob) -> str:
        candidates = result["media"]
        names = [
            f"Video {index}" if candidate["name"] == "Video" else candidate["name"]
            for index, candidate in enumerate(candidates, start=1)
        ]
        counts = Counter(names)
        for index, (candidate, name) in enumerate(zip(candidates, names), start=1):
            title = f"{name} (source {index})" if counts[name] > 1 else name
            details = self._format_source_details(candidate)
            tooltip = f"<qt>{escape(title)}<br>{escape(details)}</qt>"
            self._media.addItem(title, candidate)
            self._media.setItemData(index - 1, tooltip, Qt.ItemDataRole.ToolTipRole)
        self._show_source_details(self._media.currentIndex())
        if result.get("fallback_error"):
            return result["fallback_error"]
        if self._media.count():
            return "Choose a video source to save."
        if result["discovered"]:
            return "The page only exposed unsupported video sources."
        if job._can_contain_browser() and job.process_tree is None:
            return "Chromium discovery is unavailable because its process could not be contained."
        return "No supported video sources were found."

    def _close_if_idle(self) -> None:
        if self._closing and self._job is None and self._queue.counts == (0, 0):
            QTimer.singleShot(0, self, self.close)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._job is None and self._queue.counts == (0, 0):
            event.accept()
            return
        event.ignore()
        if self._closing:
            return
        self._closing = True
        self._set_busy(self._job is not None)
        self._queue.close()
        self._stop_job("Cancelled.")
        self._close_if_idle()


def _format_size(byte_count: int) -> str:
    if byte_count >= MB_BYTES:
        return f"{byte_count / MB_BYTES:,.1f} MB"
    if byte_count >= 1000:
        return f"{byte_count / 1000:,.1f} KB"
    return f"{byte_count:,} B"
