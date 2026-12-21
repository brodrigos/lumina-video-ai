"""Timeline with the preview window highlight and a playhead (click or drag to seek)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..media import format_clock


class TimelineWidget(QWidget):
    seekRequested = Signal(int)

    MARGIN = 18
    HEIGHT = 72

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(self.HEIGHT)
        self.setMaximumHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self._duration = 0
        self._window_start = 0
        self._window_end = 0
        self._playhead = 0
        self._dragging = False

    # ------------------------------------------------------------------ API
    def set_duration(self, ms: int) -> None:
        self._duration = max(0, int(ms))
        self._window_start = min(self._window_start, self._duration)
        self._window_end = min(self._window_end, self._duration)
        self._playhead = min(self._playhead, self._duration)
        self.update()

    def set_window(self, start_ms: int, end_ms: int) -> None:
        if self._duration <= 0:
            self._window_start, self._window_end = 0, 0
        else:
            start = max(0, min(int(start_ms), self._duration))
            end = max(start, min(int(end_ms), self._duration))
            self._window_start, self._window_end = start, end
        self.update()

    def set_playhead(self, ms: int) -> None:
        self._playhead = max(0, min(int(ms), self._duration)) if self._duration else 0
        self.update()

    # ------------------------------------------------------------- geometry
    def _track_rect(self) -> QRectF:
        width = max(1.0, self.width() - 2 * self.MARGIN)
        return QRectF(self.MARGIN, 50, width, 10)

    def _x_from_ms(self, ms: float) -> float:
        width = max(1.0, self.width() - 2 * self.MARGIN)
        if self._duration <= 0:
            return float(self.MARGIN)
        return self.MARGIN + (ms / self._duration) * width

    def _ms_from_x(self, x: float) -> int:
        width = max(1.0, self.width() - 2 * self.MARGIN)
        frac = (x - self.MARGIN) / width
        frac = max(0.0, min(1.0, frac))
        return int(round(frac * self._duration))

    # ---------------------------------------------------------------- paint
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        track = self._track_rect()
        radius = track.height() / 2.0

        font = QFont(self.font())
        font.setPointSizeF(8.0)
        painter.setFont(font)
        metrics = QFontMetrics(font)

        if self._duration > 0:
            for i in range(5):
                ms = int(self._duration * i / 4)
                if self._duration < 5000:
                    label = f"{ms / 1000:.1f}".replace(".", ",") + "s"
                else:
                    label = format_clock(ms)
                tw = metrics.horizontalAdvance(label)
                x = self._x_from_ms(ms)
                if i == 0:
                    tx = x - 2
                elif i == 4:
                    tx = x - tw + 2
                else:
                    tx = x - tw / 2.0
                painter.setPen(QColor("#6f81a3"))
                painter.drawText(int(tx), 15, label)
                painter.setPen(QPen(QColor("#22314f"), 1))
                painter.drawLine(QPointF(x, 24), QPointF(x, 32))

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#1b2740"))
        painter.drawRoundedRect(track, radius, radius)
        if self._duration <= 0:
            painter.end()
            return

        x_start = self._x_from_ms(self._window_start)
        x_end = self._x_from_ms(self._window_end)
        x_play = self._x_from_ms(self._playhead)

        painter.setBrush(QColor(5, 9, 18, 140))
        painter.drawRoundedRect(track, radius, radius)

        if self._window_end > self._window_start:
            gradient = QLinearGradient(x_start, 0, x_end, 0)
            gradient.setColorAt(0.0, QColor("#8b5cf6"))
            gradient.setColorAt(1.0, QColor("#22d3ee"))
            painter.setBrush(QBrush(gradient))
            selection = QRectF(x_start, track.top(), max(4.0, x_end - x_start), track.height())
            painter.drawRoundedRect(selection, radius, radius)

        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(QPointF(x_play, track.top() - 12), QPointF(x_play, track.bottom() + 8))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(x_play, track.top() - 13), 5.5, 5.5)
        painter.end()

    # ---------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._duration > 0:
            self._dragging = True
            self._apply_position(self._ms_from_x(event.position().x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._dragging and self._duration > 0:
            self._apply_position(self._ms_from_x(event.position().x()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
        super().mouseReleaseEvent(event)

    def _apply_position(self, ms: int) -> None:
        ms = max(0, min(int(ms), self._duration))
        self._playhead = ms
        self.update()
        self.seekRequested.emit(ms)
