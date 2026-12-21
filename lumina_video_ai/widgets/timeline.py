"""Interactive timeline with in/out range selection and a playhead."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..media import format_clock


class TimelineWidget(QWidget):
    seekRequested = Signal(int)
    rangeChanged = Signal(int, int)
    rangeEditFinished = Signal(int, int)

    GAP_MS = 100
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
        self._in = 0
        self._out = 0
        self._playhead = 0
        self._drag: str | None = None

    # ------------------------------------------------------------------ API
    def set_duration(self, ms: int) -> None:
        self._duration = max(0, int(ms))
        self._in = min(self._in, self._duration)
        self._out = min(self._out, self._duration)
        self._playhead = min(self._playhead, self._duration)
        self.update()

    def set_range(self, start_ms: int, end_ms: int) -> None:
        if self._duration <= 0:
            self._in, self._out = 0, 0
            self.update()
            return
        start = max(0, min(int(start_ms), self._duration - self.GAP_MS))
        end = max(start + self.GAP_MS, min(int(end_ms), self._duration))
        self._in, self._out = start, end
        self.update()

    def set_playhead(self, ms: int) -> None:
        self._playhead = max(0, min(int(ms), self._duration)) if self._duration else 0
        self.update()

    def range(self) -> tuple[int, int]:
        return self._in, self._out

    def playhead(self) -> int:
        return self._playhead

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

        x_in = self._x_from_ms(self._in)
        x_out = self._x_from_ms(self._out)
        x_play = self._x_from_ms(self._playhead)

        painter.setBrush(QColor(5, 9, 18, 140))
        painter.drawRoundedRect(track, radius, radius)

        gradient = QLinearGradient(x_in, 0, x_out, 0)
        gradient.setColorAt(0.0, QColor("#8b5cf6"))
        gradient.setColorAt(1.0, QColor("#22d3ee"))
        painter.setBrush(QBrush(gradient))
        selection = QRectF(x_in, track.top(), max(4.0, x_out - x_in), track.height())
        painter.drawRoundedRect(selection, radius, radius)

        for x, which in ((x_in, "in"), (x_out, "out")):
            active = self._drag == which
            handle = QRectF(x - 5.5, track.top() - 8, 11, track.height() + 16)
            painter.setBrush(QColor("#ffffff") if active else QColor("#f1f5f9"))
            painter.setPen(QPen(QColor("#a78bfa" if active else "#8b5cf6"), 2))
            painter.drawRoundedRect(handle, 5, 5)
            painter.setPen(QPen(QColor("#64748b"), 1.4))
            cx = handle.center().x()
            painter.drawLine(QPointF(cx, handle.top() + 7), QPointF(cx, handle.top() + 15))

        painter.setPen(QPen(QColor("#ffffff"), 2))
        painter.drawLine(QPointF(x_play, track.top() - 12), QPointF(x_play, track.bottom() + 8))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QPointF(x_play, track.top() - 13), 5.5, 5.5)
        painter.end()

    # ---------------------------------------------------------------- mouse
    def _hit_test(self, pos) -> str | None:
        if self._duration <= 0:
            return None
        x = pos.x()
        x_in = self._x_from_ms(self._in)
        x_out = self._x_from_ms(self._out)
        if abs(x - x_in) <= 9:
            return "in"
        if abs(x - x_out) <= 9:
            return "out"
        if self._track_rect().adjusted(-6, -14, 6, 14).contains(pos) or abs(x - self._x_from_ms(self._playhead)) <= 7:
            return "playhead"
        return None

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            mode = self._hit_test(event.position())
            if mode:
                self._drag = mode
                if mode == "playhead":
                    self._apply_playhead(self._ms_from_x(event.position().x()))
                else:
                    self._apply_handle(mode, self._ms_from_x(event.position().x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag and self._duration > 0:
            ms = self._ms_from_x(event.position().x())
            if self._drag == "playhead":
                self._apply_playhead(ms)
            else:
                self._apply_handle(self._drag, ms)
        else:
            mode = self._hit_test(event.position())
            if mode in ("in", "out"):
                self.setCursor(Qt.SizeHorCursor)
            elif mode == "playhead":
                self.setCursor(Qt.PointingHandCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._drag:
            self._drag = None
            self.rangeEditFinished.emit(self._in, self._out)
            self.update()
        super().mouseReleaseEvent(event)

    def _apply_playhead(self, ms: int) -> None:
        self._playhead = max(0, min(ms, self._duration))
        self.update()
        self.seekRequested.emit(self._playhead)

    def _apply_handle(self, which: str, ms: int) -> None:
        if which == "in":
            new_in = max(0, min(ms, self._out - self.GAP_MS))
            if new_in != self._in:
                self._in = new_in
                self.update()
                self.rangeChanged.emit(self._in, self._out)
        else:
            new_out = max(self._in + self.GAP_MS, min(ms, self._duration))
            if new_out != self._out:
                self._out = new_out
                self.update()
                self.rangeChanged.emit(self._in, self._out)
