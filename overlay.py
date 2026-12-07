"""Floating glassmorphic status pill for Buzz (PySide6)."""
from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QWidget

STATUS_READY = ("Buzz • Ready", "#22C55E")
STATUS_LISTENING = ("Buzz • Listening", "#3B82F6")
STATUS_THINKING = ("Buzz • Thinking", "#F59E0B")
STATUS_SPEAKING = ("Buzz • Speaking", "#A855F7")
STATUS_ERROR = ("Buzz • Error", "#EF4444")


class BuzzOverlay(QWidget):
    """Frameless, always-on-top, draggable 240x40 pill with a status dot and label."""

    _status_changed = Signal(str, str)

    WIDTH = 240
    HEIGHT = 40

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self._drag_offset: QPoint | None = None

        self._dot = QLabel(self)
        self._dot.setFixedSize(10, 10)

        self._label = QLabel(self)
        self._label.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
        self._label.setStyleSheet("color: rgba(255, 255, 255, 235); background: transparent;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 0, 18, 0)
        layout.setSpacing(10)
        layout.addWidget(self._dot)
        layout.addWidget(self._label, 1)

        self._status_changed.connect(self._apply_status)
        self._apply_status(*STATUS_READY)
        self._move_top_center()

    # -- public, thread-safe -------------------------------------------------
    def set_status(self, text: str, hex_color: str) -> None:
        """Update label and dot colour. Safe to call from any thread."""
        self._status_changed.emit(text, hex_color)

    # -- internals -------------------------------------------------------------
    def _apply_status(self, text: str, hex_color: str) -> None:
        self._label.setText(text)
        self._dot.setStyleSheet(f"background-color: {hex_color}; border-radius: 5px;")

    def _move_top_center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.x() + (geo.width() - self.WIDTH) // 2, geo.y() + 12)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, QColor(44, 48, 64, 215))
        gradient.setColorAt(1.0, QColor(16, 18, 26, 228))
        painter.fillPath(path, gradient)

        painter.setPen(QPen(QColor(255, 255, 255, 48), 1))
        painter.drawPath(path)

    # -- dragging ----------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        event.accept()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction("Quit Buzz", QApplication.quit)
        menu.exec(event.globalPos())
