"""Window styling and queue progress rendering."""

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem, QWidget


def style_window(window: QWidget, scheme: Qt.ColorScheme) -> None:
    if scheme == Qt.ColorScheme.Dark:
        background, surface, field = "#262626", "#2d2d2d", "#292929"
        border, control_border, focus = "#464646", "#7f8185", "#9aafc4"
        text, muted, error, disabled = "#e8e8e8", "#c1c3c7", "#e6b7b1", "#a0a0a0"
        highlight, highlight_text, selected = "#8096aa", "#18232e", "#384550"
        button_fill, button_border = "#303030", "#545454"
        button_hover, button_active_border = "#3e454d", "#8598ad"
    else:
        background, surface, field = "#f2f1eb", "#faf9f5", "#f4f4ef"
        border, control_border, focus = "#d5d5cf", "#818995", "#4d6277"
        text, muted, error, disabled = "#303744", "#566170", "#853c3c", "#687482"
        highlight, highlight_text, selected = "#c2cedb", "#293b4c", "#dbe2ea"
        button_fill, button_border = "#efefec", "#b5b8bc"
        button_hover, button_active_border = "#dce4ec", "#7b8b9b"

    window.setStyleSheet(f"""
        QWidget#downloaderWindow {{ background: {background}; }}
        QLabel, QPushButton, QLineEdit, QComboBox, QCheckBox, QAbstractSpinBox, QTableWidget {{
            color: {text};
            font-size: 14px;
        }}
        QFrame#card {{ background: {surface}; border: 1px solid {border}; border-radius: 12px; }}
        QLabel#sectionHeading {{ font-size: 19px; font-weight: 650; }}
        QLabel[fieldLabel="true"] {{ font-weight: 600; }}
        QLabel[muted="true"] {{ color: {muted}; font-size: 13px; }}
        QLabel#feedback {{ color: {muted}; font-size: 13px; }}
        QLabel#feedback[error="true"] {{ color: {error}; }}
        QLabel#emptyDownloads {{ color: {text}; font-size: 18px; font-weight: 600; }}
        QLineEdit, QComboBox, QAbstractSpinBox {{
            background: {field};
            border: 1px solid {control_border};
            border-radius: 6px;
            min-height: 34px;
            padding: 0 10px;
        }}
        QLineEdit[readOnly="true"] {{ color: {muted}; }}
        QComboBox QAbstractItemView {{
            color: {text};
            background: {surface};
            selection-background-color: {selected};
            selection-color: {text};
            outline: 0;
        }}
        QPushButton {{
            background: {button_fill};
            border: 1px solid {button_border};
            border-radius: 6px;
            font-weight: 600;
            min-height: 34px;
            padding: 0 13px;
        }}
        QPushButton:hover {{ background: {button_hover}; }}
        QPushButton:checked {{ background: {selected}; }}
        QPushButton:pressed {{ background: {field}; }}
        QPushButton:hover, QPushButton:checked, QPushButton:pressed {{ border-color: {button_active_border}; }}
        QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QPushButton:focus, QTableWidget:focus {{
            border: 2px solid {focus};
        }}
        QPushButton:disabled, QAbstractSpinBox:disabled {{
            background: {field}; color: {disabled}; border-color: {border};
        }}
        QTableWidget {{
            background: {surface};
            alternate-background-color: {field};
            selection-color: {text};
            selection-background-color: {selected};
            border: 1px solid {border};
            border-radius: 6px;
            outline: 0;
        }}
        QTableWidget::item {{ padding-left: 9px; }}
        QHeaderView {{ background: {background}; }}
        QHeaderView::section {{
            background: {background};
            color: {muted};
            border: 0;
            border-bottom: 1px solid {border};
            padding: 8px 9px;
            font-size: 13px;
            font-weight: 600;
        }}
    """)
    palette = window.palette()
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(text))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(highlight))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(highlight_text))
    palette.setColor(QPalette.ColorRole.Link, QColor(focus))
    palette.setColor(QPalette.ColorRole.Midlight, QColor(border))
    window.setPalette(palette)


def update_style(widget: QWidget, name: str, enabled: bool) -> None:
    if widget.property(name) != enabled:
        widget.setProperty(name, enabled)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


class ProgressDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        super().paint(painter, option, index)
        fraction = index.data(Qt.ItemDataRole.UserRole)
        if fraction is not None:
            palette = option.widget.window().palette() if option.widget else option.palette
            track = option.rect.adjusted(9, option.rect.height() - 8, -9, -5)
            fill = track.adjusted(0, 0, round(track.width() * (fraction - 1)), 0)
            painter.fillRect(track, palette.midlight())
            painter.fillRect(fill, palette.link())
