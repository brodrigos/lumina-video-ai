"""Queue row widget for the export queue panel."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout,
)

from ..jobqueue import TERMINAL_STATUSES, QueueJob
from ..models import (
    REALCUGAN_NOISE_LABELS, fps60_active, get_codec, get_model, get_processor, target_dimensions,
)

STATUS_COLORS = {
    "pending": "#93c5fd",
    "running": "#7dd3fc",
    "paused": "#fbbf24",
    "done": "#34d399",
    "failed": "#f87171",
    "cancelled": "#8b9bb8",
}
STATUS_WIDTH = 232

# Status -> (button text, action, tooltip) for the pause/resume button.
PAUSE_STATES = {
    "running": ("Pausar", "pause", "Congela o processo agora; retome do mesmo ponto."),
    "paused": ("Retomar", "resume", "Retoma este job do ponto em que parou (ou do checkpoint)."),
    "pending": ("Pausar", "pause", "Segura este job: ele fica pausado e não inicia com a fila."),
}


class ElidedLabel(QLabel):
    """Single-line label that elides long text and keeps the full text as tooltip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str, tooltip: str | None = None) -> None:
        self._full = text
        self.setToolTip(tooltip or text)
        self._apply()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        width = max(40, self.width())
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))


def describe_job(job: QueueJob) -> str:
    """Short summary of the settings snapshotted into a queue job."""
    settings = job.settings
    model = get_model(settings.processor, settings.model)
    codec = get_codec(settings.codec)
    parts = [model.label.split(" — ")[0], f"{settings.scale}×"]
    if settings.reduce_1080:
        parts.append("→ 1080p")
    if fps60_active(job.media.fps, settings.fps60):
        parts.append("60 fps (RIFE)")
    parts.append(codec.label.split(" — ")[0])
    return " · ".join(parts)


def describe_job_full(job: QueueJob) -> str:
    """Complete settings summary for the row tooltip."""
    settings = job.settings
    model = get_model(settings.processor, settings.model)
    proc = get_processor(settings.processor)
    codec = get_codec(settings.codec)
    w, h = target_dimensions(job.media.width, job.media.height, settings.processor,
                             settings.scale, settings.reduce_1080)
    lines = [
        f"Arquivo: {job.media.path}",
        f"Saída: {job.output_path}",
        f"Saída final: {w}×{h}",
        f"Motor: {proc.label} · Modelo: {model.label} · Escala: {settings.scale}×",
        f"Codec: {codec.label} · preset {settings.preset} · CRF/CQ {settings.quality}",
    ]
    if settings.processor == "realcugan":
        lines.append(
            f"Real-CUGAN: ruído {REALCUGAN_NOISE_LABELS.get(settings.realcugan_noise, settings.realcugan_noise)}, "
            f"threads {settings.realcugan_threads}, syncgap {settings.realcugan_syncgap}")
    if settings.fps60:
        lines.append(
            f"RIFE: {settings.rife_model}, detecção de cena {settings.rife_scene_thresh}"
            + (", Ultra HD" if settings.rife_uhd else ""))
    return "\n".join(lines)


def status_text(job: QueueJob) -> str:
    if job.status == "pending":
        return "Na fila"
    if job.status == "running":
        text = job.message or "Processando…"
        return f"{text} · {job.progress}%"
    if job.status == "paused":
        if job.message.startswith("Interrompido"):
            return f"Interrompido · {job.progress}% — Retomar"
        text = "Pausado"
        if job.progress:
            text += f" · {job.progress}%"
        if job.message and job.message != "Pausado":
            text += f" — {job.message}"
        return text
    if job.status == "done":
        return "Concluído"
    if job.status == "failed":
        short = job.message.strip().splitlines()[0] if job.message.strip() else "Erro desconhecido"
        return f"Falhou — {short}"
    return "Cancelado"


class QueueRow(QFrame):
    """One job in the export queue: info, progress and pause/resume/cancel buttons."""

    pauseClicked = Signal(str)
    resumeClicked = Signal(str)
    cancelClicked = Signal(str)
    removeClicked = Signal(str)

    def __init__(self, job: QueueJob, parent=None):
        super().__init__(parent)
        self.setObjectName("queueRow")
        self.job_id = job.id
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 7, 10, 7)
        root.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(2)
        self.name_label = ElidedLabel()
        self.name_label.setObjectName("queueName")
        self.detail_label = ElidedLabel()
        self.detail_label.setObjectName("hint")
        left.addWidget(self.name_label)
        left.addWidget(self.detail_label)
        root.addLayout(left, 1)

        middle = QVBoxLayout()
        middle.setSpacing(3)
        self.status_label = QLabel("")
        self.status_label.setObjectName("queueStatus")
        self.status_label.setMinimumWidth(STATUS_WIDTH)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(STATUS_WIDTH)
        middle.addWidget(self.status_label)
        middle.addWidget(self.progress)
        root.addLayout(middle)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.pause_btn = QPushButton("Pausar")
        self.pause_btn.setObjectName("queueBtn")
        self.pause_btn.clicked.connect(self._on_pause)
        self.cancel_btn = QPushButton("Cancelar")
        self.cancel_btn.setObjectName("queueBtnDanger")
        self.cancel_btn.clicked.connect(self._on_cancel)
        buttons.addWidget(self.pause_btn)
        buttons.addWidget(self.cancel_btn)
        root.addLayout(buttons)

        self._pause_action = "pause"
        self._removable = False
        self.update_from(job)

    def _on_pause(self) -> None:
        if self._pause_action == "resume":
            self.resumeClicked.emit(self.job_id)
        else:
            self.pauseClicked.emit(self.job_id)

    def _on_cancel(self) -> None:
        if self._removable:
            self.removeClicked.emit(self.job_id)
        else:
            self.cancelClicked.emit(self.job_id)

    def update_from(self, job: QueueJob) -> None:
        terminal = job.status in TERMINAL_STATUSES
        self._removable = terminal
        src = os.path.basename(job.media.path)
        self.name_label.set_full_text(src, job.media.path)
        self.detail_label.set_full_text(describe_job(job), describe_job_full(job))
        text = status_text(job)
        self.status_label.setText(self.status_label.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, STATUS_WIDTH - 2))
        self.status_label.setToolTip(text)
        color = STATUS_COLORS.get(job.status, STATUS_COLORS["pending"])
        self.status_label.setStyleSheet(f"color: {color}; font-weight: 600; font-size: 8.5pt;")
        value = 100 if job.status == "done" else max(0, min(100, int(job.progress)))
        self.progress.setValue(value)
        self.progress.setVisible(job.status in ("running", "paused", "done"))

        state = PAUSE_STATES.get(job.status)
        if state is None:
            self.pause_btn.setVisible(False)
        else:
            label, self._pause_action, tip = state
            self.pause_btn.setVisible(True)
            self.pause_btn.setText(label)
            self.pause_btn.setToolTip(tip)
        self.cancel_btn.setText("Remover" if terminal else "Cancelar")
        self.cancel_btn.setToolTip("Remove este item da lista." if terminal
                                   else "Descarta o job e o trabalho parcial.")
