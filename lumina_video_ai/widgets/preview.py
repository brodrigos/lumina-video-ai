"""Video panes and synchronized original/preview playback."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)


class VideoPane(QFrame):
    """A framed video surface with a header chip and a stacked overlay message."""

    def __init__(self, title: str, accent: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("videoPane")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.chip = QLabel(title)
        self.chip.setObjectName("paneChipAccent" if accent else "paneChip")
        self.info = QLabel("")
        self.info.setObjectName("paneInfo")
        header.addWidget(self.chip)
        header.addStretch(1)
        header.addWidget(self.info)
        layout.addLayout(header)

        self.holder = QWidget(self)
        self.holder.setStyleSheet("background-color: #03060d; border-radius: 8px;")
        self.holder.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        grid = QGridLayout(self.holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)

        self.video = QVideoWidget(self.holder)
        self.video.setStyleSheet("background-color: #03060d;")
        try:
            self.video.setAspectRatioMode(Qt.KeepAspectRatio)
        except Exception:
            pass
        grid.addWidget(self.video, 0, 0)

        self.overlay = QWidget(self.holder)
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.overlay.setStyleSheet("background-color: rgba(4, 7, 15, 0.80); border-radius: 8px;")
        overlay_layout = QVBoxLayout(self.overlay)
        overlay_layout.setContentsMargins(28, 24, 28, 24)
        overlay_layout.setSpacing(8)
        overlay_layout.setAlignment(Qt.AlignCenter)
        self.overlay_icon = QLabel("")
        self.overlay_icon.setAlignment(Qt.AlignCenter)
        self.overlay_icon.setStyleSheet("font-size: 24pt; color: #a78bfa; background: transparent;")
        self.overlay_title = QLabel("")
        self.overlay_title.setObjectName("overlayTitle")
        self.overlay_title.setAlignment(Qt.AlignCenter)
        self.overlay_title.setWordWrap(True)
        self.overlay_title.setStyleSheet("background: transparent;")
        self.overlay_sub = QLabel("")
        self.overlay_sub.setObjectName("overlaySub")
        self.overlay_sub.setAlignment(Qt.AlignCenter)
        self.overlay_sub.setWordWrap(True)
        self.overlay_sub.setStyleSheet("background: transparent;")
        overlay_layout.addWidget(self.overlay_icon)
        overlay_layout.addWidget(self.overlay_title)
        overlay_layout.addWidget(self.overlay_sub)
        grid.addWidget(self.overlay, 0, 0)

        layout.addWidget(self.holder, 1)

    def set_info(self, text: str) -> None:
        self.info.setText(text)

    def set_overlay(self, title: str, sub: str = "", icon: str = "", visible: bool = True) -> None:
        self.overlay_icon.setText(icon)
        self.overlay_icon.setVisible(bool(icon))
        self.overlay_title.setText(title)
        self.overlay_title.setVisible(bool(title))
        self.overlay_sub.setText(sub)
        self.overlay_sub.setVisible(bool(sub))
        self.overlay.setVisible(visible)


class PlaybackController(QObject):
    """Keeps the original video player and the preview player in sync."""

    positionChanged = Signal(int)
    playingChanged = Signal(bool)
    previewChanged = Signal(bool)

    def __init__(self, orig_widget: QVideoWidget, prev_widget: QVideoWidget, parent=None):
        super().__init__(parent)
        self.orig = QMediaPlayer(self)
        self.prev = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.8)
        self.orig.setAudioOutput(self.audio)
        self.orig.setVideoOutput(orig_widget)
        self.prev.setVideoOutput(prev_widget)
        try:
            self.prev.setLoops(QMediaPlayer.Loops.Infinite)
        except Exception:
            try:
                self.prev.setLoops(QMediaPlayer.Infinite)
            except Exception:
                pass
        self._duration = 0
        self._range_in = 0
        self._range_out = 0
        self._playhead = 0
        self._has_media = False
        self._preview_ready = False
        self._preview_in = 0
        self._playing = False
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._sync_tick)
        self.orig.mediaStatusChanged.connect(self._on_orig_status)
        self.prev.mediaStatusChanged.connect(self._on_prev_status)

    # ------------------------------------------------------------------ API
    @property
    def preview_ready(self) -> bool:
        return self._preview_ready

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def playhead(self) -> int:
        return self._playhead

    def set_media(self, path: str, duration_ms: int) -> None:
        self.pause()
        self.clear_preview()
        self._duration = max(0, int(duration_ms))
        self._has_media = True
        self._playhead = 0
        self.orig.setSource(QUrl.fromLocalFile(path))
        self.orig.setPosition(0)
        self.positionChanged.emit(0)

    def set_range(self, in_ms: int, out_ms: int) -> None:
        self._range_in = max(0, int(in_ms))
        self._range_out = max(self._range_in, int(out_ms))
        if self._has_media and not (self._range_in <= self._playhead < self._range_out):
            self.seek(self._range_in)

    def set_preview(self, path: str | None, preview_in_ms: int) -> None:
        if path and os.path.isfile(path):
            self._preview_ready = True
            self._preview_in = int(preview_in_ms)
            self.prev.setSource(QUrl.fromLocalFile(path))
            self.prev.setPosition(max(0, self._playhead - self._preview_in))
        else:
            self._preview_ready = False
            try:
                self.prev.stop()
                self.prev.setSource(QUrl())
            except Exception:
                pass
        self.previewChanged.emit(self._preview_ready)

    def clear_preview(self) -> None:
        had = self._preview_ready
        self._preview_ready = False
        try:
            self.prev.stop()
            self.prev.setSource(QUrl())
        except Exception:
            pass
        if had:
            self.previewChanged.emit(False)

    def seek(self, ms: int) -> None:
        if not self._has_media:
            return
        ms = max(0, min(int(ms), self._duration))
        self._playhead = ms
        self.orig.setPosition(ms)
        if self._preview_ready:
            self.prev.setPosition(max(0, ms - self._preview_in))
        self.positionChanged.emit(ms)

    def play(self) -> None:
        if not self._has_media or self._playing:
            return
        if self._range_out <= self._range_in:
            self._range_in, self._range_out = 0, self._duration
        if not (self._range_in <= self._playhead < self._range_out):
            self.seek(self._range_in)
        self._playing = True
        self.orig.play()
        if self._preview_ready:
            self.prev.setPosition(max(0, self._playhead - self._preview_in))
            self.prev.play()
        self._timer.start()
        self.playingChanged.emit(True)

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._timer.stop()
        self.orig.pause()
        if self._preview_ready:
            self.prev.pause()
        self.playingChanged.emit(False)

    def toggle(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def shutdown(self) -> None:
        self._timer.stop()
        self._playing = False
        try:
            self.orig.stop()
            self.prev.stop()
        except Exception:
            pass

    # -------------------------------------------------------------- internal
    def _loop_to_start(self) -> None:
        target = self._range_in
        self._playhead = target
        self.orig.setPosition(target)
        if self._preview_ready:
            self.prev.setPosition(max(0, target - self._preview_in))
            self.prev.play()
        if self.orig.playbackState() != QMediaPlayer.PlayingState:
            self.orig.play()
        self.positionChanged.emit(target)

    def _on_orig_status(self, status) -> None:
        if status == QMediaPlayer.EndOfMedia and self._playing:
            QTimer.singleShot(0, self._loop_to_start)

    def _on_prev_status(self, status) -> None:
        if status == QMediaPlayer.EndOfMedia and self._playing and self._preview_ready:
            self.prev.setPosition(max(0, self._playhead - self._preview_in))
            self.prev.play()

    def _sync_tick(self) -> None:
        if not self._playing or not self._has_media:
            return
        pos = int(self.orig.position())
        if self._range_out > self._range_in and pos >= self._range_out:
            self._loop_to_start()
            return
        if pos != self._playhead:
            self._playhead = pos
            self.positionChanged.emit(pos)
        if self._preview_ready:
            want = max(0, pos - self._preview_in)
            current = int(self.prev.position())
            if abs(current - want) > 260:
                self.prev.setPosition(want)
            if self.prev.playbackState() != QMediaPlayer.PlayingState:
                self.prev.play()
