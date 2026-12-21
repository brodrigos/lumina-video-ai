"""Lumina Video AI — main application window."""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QMessageBox, QProgressBar, QProgressDialog, QPushButton,
    QScrollArea, QSizePolicy, QSlider, QStyle, QVBoxLayout, QWidget,
)

from . import APP_ID, APP_NAME, GITHUB_URL, __version__
from .engine import (
    RenderJob, RenderSettings, discover_engine, estimate_seconds,
    preview_cache_path,
)
from .media import (
    MediaError, MediaInfo, detect_codecs, ffprobe_media, format_clock,
    format_seconds, format_size, launch_detached, open_external,
)
from .models import (
    PROCESSORS, REALCUGAN_NOISE_LEVELS, TARGET_FPS, fps60_active, get_codec, get_model,
    target_dimensions,
)
from .theme import apply_theme
from .updater import (
    UpdateCheckWorker, UpdateDownloadWorker, apply_update, cleanup_old_backup,
    pick_asset, verify_asset,
)
from .widgets.preview import PlaybackController, VideoPane
from .widgets.timeline import TimelineWidget

VIDEO_EXTENSIONS = (
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv",
)

SAMPLE_SECONDS: tuple[int, ...] = (5, 10, 15, 30)
SAMPLE_DEFAULT_SECONDS = 5
PREVIEW_HELP = (
    "Posicione a barra deslizante no tempo desejado, escolha a duração da amostra "
    "(5, 10, 15 ou 30 s) e clique em “Pré-visualizar trecho”."
)


def resource_path(relative: str) -> Path:
    candidates: list[Path] = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / relative)
    app_dir = os.environ.get("LUMINA_APPIMAGE_DIR")
    if app_dir:
        candidates.append(Path(app_dir) / "usr" / "share" / "lumina" / relative)
    candidates.append(Path(__file__).resolve().parent.parent / relative)
    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[-1]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{__version__}")
        self.resize(1460, 900)
        self.setMinimumSize(1180, 740)
        icon_file = resource_path("assets/icon-256.png")
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))
        self.setAcceptDrops(True)

        self.media: MediaInfo | None = None
        self.engine = discover_engine()
        self.codecs = detect_codecs()
        self.job: RenderJob | None = None
        self.job_mode: str | None = None
        self._job_range = (0, 0)
        self._job_t0 = 0.0
        self._preview_start = 0
        self._preview_shown = False
        self._preview_range: tuple[int, int] | None = None
        self.update_worker: UpdateCheckWorker | None = None
        self.dl_worker: UpdateDownloadWorker | None = None
        self._manual_update = False
        self._dl_asset: dict | None = None
        self._dl_release: dict | None = None
        self._dl_dialog: QProgressDialog | None = None
        self._pending_update: tuple[str, dict] | None = None
        self._buttons: list[QPushButton] = []

        self._build_ui()
        self._populate_initial()

    # ================================================================== UI
    def _track_button(self, button: QPushButton) -> QPushButton:
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._buttons.append(button)
        return button

    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # ---------------------------------------------------------- header
        header = QFrame()
        header.setObjectName("header")
        header.setFixedHeight(60)
        head = QHBoxLayout(header)
        head.setContentsMargins(18, 8, 18, 8)
        head.setSpacing(10)

        logo_file = resource_path("assets/icon-64.png")
        logo = QLabel()
        if logo_file.exists():
            logo.setPixmap(QPixmap(str(logo_file)).scaled(
                36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        version_chip = QLabel(f"v{__version__}")
        version_chip.setObjectName("versionChip")
        version_chip.setToolTip(f"{APP_NAME} — versão {__version__}")
        head.addWidget(logo)
        head.addWidget(title)
        head.addWidget(version_chip)
        head.addStretch(1)

        self.update_btn = self._track_button(QPushButton("Atualizações"))
        self.update_btn.setObjectName("flat")
        self.update_btn.setToolTip("Verificar atualizações no GitHub")
        self.update_btn.clicked.connect(lambda: self.check_updates(manual=True))
        self.github_btn = self._track_button(QPushButton("GitHub"))
        self.github_btn.setObjectName("flat")
        self.github_btn.setToolTip(GITHUB_URL)
        self.github_btn.clicked.connect(lambda: open_external(GITHUB_URL))
        self.export_btn = self._track_button(QPushButton("Exportar vídeo"))
        self.export_btn.setObjectName("primary")
        self.export_btn.setEnabled(False)
        self.export_btn.setToolTip("Processar o vídeo inteiro e salvar o arquivo final")
        self.export_btn.clicked.connect(self.export_video)
        head.addWidget(self.update_btn)
        head.addWidget(self.github_btn)
        head.addSpacing(6)
        head.addWidget(self.export_btn)
        root_layout.addWidget(header)

        # ------------------------------------------------------------ body
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        root_layout.addWidget(body, 1)

        # --------------------------------------------------------- sidebar
        scroll = QScrollArea()
        scroll.setObjectName("sidebar")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFixedWidth(360)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet("background: transparent;")
        self.sidebar_content = QWidget()
        self.sidebar_content.setObjectName("sidebarContent")
        self.sidebar_content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        side = QVBoxLayout(self.sidebar_content)
        side.setContentsMargins(14, 14, 14, 16)
        side.setSpacing(12)
        scroll.setWidget(self.sidebar_content)
        body_layout.addWidget(scroll)

        # ---- card: video
        card, lay = self._make_card("VÍDEO")
        self.file_name = QLabel("Nenhum vídeo aberto")
        self.file_name.setObjectName("fileName")
        self.file_name.setWordWrap(True)
        self.meta_label = QLabel("Arraste um vídeo para a janela ou clique em Abrir vídeo.")
        self.meta_label.setObjectName("muted")
        self.meta_label.setWordWrap(True)
        self.open_btn = self._track_button(QPushButton("Abrir vídeo…"))
        self.open_btn.clicked.connect(self.choose_video)
        lay.addWidget(self.file_name)
        lay.addWidget(self.meta_label)
        lay.addWidget(self.open_btn)
        side.addWidget(card)

        # ---- card: AI model
        card, lay = self._make_card("MODELO DE IA")
        lay.addWidget(self._field("Motor"))
        self.proc_combo = QComboBox()
        self.proc_combo.currentIndexChanged.connect(self._on_processor_changed)
        lay.addWidget(self.proc_combo)

        lay.addWidget(self._field("Modelo"))
        self.model_combo = QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        lay.addWidget(self.model_combo)

        lay.addWidget(self._field("Escala"))
        self.scale_combo = QComboBox()
        self.scale_combo.currentIndexChanged.connect(self._on_ai_setting_changed)
        lay.addWidget(self.scale_combo)

        self.noise_label = self._field("Redução de ruído")
        lay.addWidget(self.noise_label)
        self.noise_combo = QComboBox()
        for level, label in REALCUGAN_NOISE_LEVELS:
            self.noise_combo.addItem(label, level)
        self.noise_combo.currentIndexChanged.connect(self._on_ai_setting_changed)
        lay.addWidget(self.noise_combo)

        self.reduce_check = QCheckBox("Reduzir para 1080p (altura 1080)")
        self.reduce_check.setToolTip("O modelo gera em 4x e o app reduz para 1080p com qualidade (lanczos).")
        self.reduce_check.toggled.connect(self._on_ai_setting_changed)
        lay.addWidget(self.reduce_check)

        self.fps60_check = QCheckBox("Aumentar para 60 fps (RIFE)")
        self.fps60_check.setToolTip(
            "Interpola quadros com IA (RIFE, na GPU) para a saída ter 60 fps. "
            "Vale para vídeos com menos de 60 fps; o encode final fica mais demorado.")
        self.fps60_check.toggled.connect(self._on_ai_setting_changed)
        lay.addWidget(self.fps60_check)

        self.output_label = QLabel("Abra um vídeo para ver a saída.")
        self.output_label.setObjectName("accent")
        self.output_label.setWordWrap(True)
        self.note_label = QLabel("")
        self.note_label.setObjectName("hint")
        self.note_label.setWordWrap(True)
        lay.addWidget(self.output_label)
        lay.addWidget(self.note_label)
        side.addWidget(card)

        # ---- card: encoding
        card, lay = self._make_card("CODIFICAÇÃO")
        lay.addWidget(self._field("Codec"))
        self.codec_combo = QComboBox()
        for codec in self.codecs:
            self.codec_combo.addItem(codec.label, codec.key)
        self.codec_combo.currentIndexChanged.connect(self._on_codec_changed)
        lay.addWidget(self.codec_combo)

        lay.addWidget(self._field("Preset"))
        self.preset_combo = QComboBox()
        lay.addWidget(self.preset_combo)

        quality_row = QHBoxLayout()
        quality_row.setContentsMargins(0, 4, 0, 0)
        quality_label = QLabel("Qualidade (CRF/CQ)")
        quality_label.setObjectName("fieldLabel")
        self.quality_value = QLabel("18")
        self.quality_value.setObjectName("accent")
        quality_row.addWidget(quality_label)
        quality_row.addStretch(1)
        quality_row.addWidget(self.quality_value)
        lay.addLayout(quality_row)
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(0, 51)
        self.quality_slider.setValue(18)
        self.quality_slider.valueChanged.connect(lambda v: self.quality_value.setText(str(v)))
        lay.addWidget(self.quality_slider)
        self.codec_note = QLabel("")
        self.codec_note.setObjectName("hint")
        self.codec_note.setWordWrap(True)
        lay.addWidget(self.codec_note)
        side.addWidget(card)

        # ---- card: performance
        card, lay = self._make_card("DESEMPENHO")
        self.gpu_label = QLabel("")
        self.gpu_label.setObjectName("muted")
        self.gpu_label.setWordWrap(True)
        self.engine_label = QLabel("")
        self.engine_label.setObjectName("hint")
        self.engine_label.setWordWrap(True)
        self.preview_est_label = QLabel("")
        self.preview_est_label.setObjectName("hint")
        self.preview_est_label.setWordWrap(True)
        lay.addWidget(self.gpu_label)
        lay.addWidget(self.engine_label)
        lay.addWidget(self.preview_est_label)
        side.addWidget(card)
        side.addStretch(1)

        if self.engine:
            self.gpu_label.setText(f"GPU: {self.engine.gpu}")
            origin = "embutido no AppImage" if self.engine.bundled else "do sistema"
            self.engine_label.setText(f"Motor: Video2X {self.engine.version} ({origin}).")
        else:
            self.gpu_label.setText("Motor Video2X não encontrado.")
            self.engine_label.setText("Instale o pacote video2x ou use o AppImage oficial.")

        # ---------------------------------------------------- main content
        main_area = QWidget()
        main_layout = QVBoxLayout(main_area)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        body_layout.addWidget(main_area, 1)

        panes_row = QHBoxLayout()
        panes_row.setContentsMargins(14, 14, 14, 12)
        panes_row.setSpacing(12)
        self.orig_pane = VideoPane("ORIGINAL", accent=False)
        self.prev_pane = VideoPane("PRÉ-VISUALIZAÇÃO", accent=True)
        self.orig_pane.set_overlay(
            "Abra um vídeo", "Arraste e solte um arquivo de vídeo aqui ou use “Abrir vídeo…”.", "▶", True)
        self.prev_pane.set_overlay("Pré-visualização", PREVIEW_HELP, "✦", True)
        panes_row.addWidget(self.orig_pane, 1)
        panes_row.addWidget(self.prev_pane, 1)
        main_layout.addLayout(panes_row, 1)

        # ---- timeline panel
        panel = QFrame()
        panel.setObjectName("timelinePanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(18, 4, 18, 12)
        panel_layout.setSpacing(6)

        self.timeline = TimelineWidget()
        self.timeline.seekRequested.connect(self._on_seek)
        panel_layout.addWidget(self.timeline)

        # ---- preview position slider
        position_row = QHBoxLayout()
        position_row.setSpacing(10)
        self.position_label = QLabel("Posição no vídeo")
        self.position_label.setObjectName("fieldLabel")
        self.preview_slider = QSlider(Qt.Orientation.Horizontal)
        self.preview_slider.setObjectName("previewSlider")
        self.preview_slider.setRange(0, 0)
        self.preview_slider.setSingleStep(100)
        self.preview_slider.setPageStep(1000)
        self.preview_slider.setEnabled(False)
        self.preview_slider.setToolTip("Arraste para escolher o tempo de início do preview")
        self.preview_slider.valueChanged.connect(self._on_preview_slider_changed)
        self.preview_start_label = QLabel("00:00")
        self.preview_start_label.setObjectName("timeLabel")
        self.preview_start_label.setMinimumWidth(52)
        position_row.addWidget(self.position_label)
        position_row.addWidget(self.preview_slider, 1)
        position_row.addWidget(self.preview_start_label)
        panel_layout.addLayout(position_row)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.play_btn = self._track_button(QPushButton())
        self.play_btn.setObjectName("playButton")
        self.play_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play_btn.setIconSize(QSize(20, 20))
        self.play_btn.setEnabled(False)
        self.play_btn.setToolTip("Reproduzir/Pausar (Espaço)")
        self.play_btn.clicked.connect(self._toggle_play)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")
        controls.addWidget(self.play_btn)
        controls.addWidget(self.time_label)
        controls.addSpacing(8)

        controls.addStretch(1)
        sample_label = QLabel("Amostra:")
        sample_label.setObjectName("fieldLabel")
        self.sample_combo = QComboBox()
        self.sample_combo.setFixedWidth(84)
        for secs in SAMPLE_SECONDS:
            self.sample_combo.addItem(f"{secs} s", secs)
        self.sample_combo.setCurrentIndex(SAMPLE_SECONDS.index(SAMPLE_DEFAULT_SECONDS))
        self.sample_combo.setToolTip("Duração do trecho a processar no preview")
        self.sample_combo.currentIndexChanged.connect(self._on_sample_changed)
        self.preview_range_label = QLabel("")
        self.preview_range_label.setObjectName("hint")
        controls.addWidget(sample_label)
        controls.addWidget(self.sample_combo)
        controls.addWidget(self.preview_range_label)
        controls.addSpacing(8)
        self.preview_btn = self._track_button(QPushButton("Pré-visualizar trecho"))
        self.preview_btn.setObjectName("accentBtn")
        self.preview_btn.setEnabled(False)
        self.preview_btn.setToolTip(
            "Processa somente o trecho selecionado. O resultado aparece à direita, sincronizado com o original.")
        self.preview_btn.clicked.connect(self.render_preview)
        controls.addWidget(self.preview_btn)
        panel_layout.addLayout(controls)

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.status_label = QLabel(f"{APP_NAME} v{__version__} — abra um vídeo para começar.")
        self.status_label.setObjectName("muted")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFixedWidth(220)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        self.cancel_btn = self._track_button(QPushButton("Cancelar"))
        self.cancel_btn.setObjectName("flat")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self._cancel_job)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.progress_bar)
        status_row.addWidget(self.cancel_btn)
        panel_layout.addLayout(status_row)
        main_layout.addWidget(panel)

        # player controller
        self.controller = PlaybackController(self.orig_pane.video, self.prev_pane.video, self)
        self.controller.positionChanged.connect(self._on_position_changed)
        self.controller.playingChanged.connect(self._on_playing_changed)

    def _make_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(7)
        label = QLabel(title)
        label.setObjectName("cardTitle")
        layout.addWidget(label)
        return card, layout

    def _field(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    # ============================================================ settings
    def _populate_initial(self) -> None:
        for proc in PROCESSORS:
            self.proc_combo.addItem(proc.label, proc.key)
        # triggers _on_processor_changed -> model/scale
        self._on_codec_changed()
        self._on_model_changed()

    def _on_processor_changed(self, *_args) -> None:
        key = self.proc_combo.currentData() or PROCESSORS[0].key
        proc = next((p for p in PROCESSORS if p.key == key), PROCESSORS[0])
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model in proc.models:
            self.model_combo.addItem(model.label, model.key)
            idx = self.model_combo.count() - 1
            tip = model.note + (f"\n{model.speed_hint}" if model.speed_hint else "")
            self.model_combo.setItemData(idx, tip, Qt.ItemDataRole.ToolTipRole)
        self.model_combo.blockSignals(False)
        self.model_combo.setCurrentIndex(0)
        self._on_model_changed()

    def _on_model_changed(self, *_args) -> None:
        proc_key = self.proc_combo.currentData() or PROCESSORS[0].key
        model_key = self.model_combo.currentData() or ""
        model = get_model(proc_key, model_key)
        self.scale_combo.blockSignals(True)
        self.scale_combo.clear()
        for scale in model.scales:
            self.scale_combo.addItem(f"{scale}×", scale)
        self.scale_combo.blockSignals(False)
        self.scale_combo.setCurrentIndex(0)
        is_cugan = proc_key == "realcugan"
        self.noise_label.setVisible(is_cugan)
        self.noise_combo.setVisible(is_cugan)
        self.reduce_check.setVisible(proc_key != "libplacebo")
        self.reduce_check.setEnabled(proc_key != "libplacebo")
        if proc_key == "libplacebo":
            self.reduce_check.setChecked(False)
        self._on_ai_setting_changed()

    def _on_codec_changed(self, *_args) -> None:
        key = self.codec_combo.currentData() or self.codecs[0].key
        codec = get_codec(key)
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for preset in codec.presets:
            self.preset_combo.addItem(preset)
        index = codec.presets.index(codec.default_preset) if codec.default_preset in codec.presets else 0
        self.preset_combo.setCurrentIndex(index)
        self.preset_combo.blockSignals(False)
        self.quality_slider.blockSignals(True)
        self.quality_slider.setValue(codec.default_crf)
        self.quality_slider.blockSignals(False)
        self.quality_value.setText(str(codec.default_crf))
        self.codec_note.setText(codec.note)

    def current_settings(self) -> RenderSettings:
        proc = self.proc_combo.currentData() or PROCESSORS[0].key
        model = self.model_combo.currentData() or get_model(proc, "").key
        scale = int(self.scale_combo.currentData() or 4)
        codec = self.codec_combo.currentData() or self.codecs[0].key
        preset = self.preset_combo.currentText() or get_codec(codec).default_preset
        noise = int(self.noise_combo.currentData() if self.noise_combo.currentData() is not None else 1)
        return RenderSettings(
            processor=proc, model=model, scale=scale,
            reduce_1080=bool(self.reduce_check.isChecked() and proc != "libplacebo"),
            codec=codec, preset=preset, quality=int(self.quality_slider.value()),
            realcugan_noise=noise, fps60=bool(self.fps60_check.isChecked()),
        )

    def _on_ai_setting_changed(self, *_args) -> None:
        self._update_output_info()
        if self._preview_shown:
            self._invalidate_preview("Ajustes alterados", "Gere uma nova pré-visualização para ver o resultado.")

    # =============================================================== video
    def choose_video(self) -> None:
        if self.job is not None:
            return
        start_dir = os.path.dirname(self.media.path) if self.media else str(Path.home() / "Videos")
        filters = (
            "Vídeos (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.m2ts *.MP4 *.MKV *.MOV *.AVI);;"
            "Todos os arquivos (*)"
        )
        path, _ = QFileDialog.getOpenFileName(self, "Abrir vídeo", start_dir, filters)
        if path:
            self.open_video(path)

    def open_video(self, path: str) -> None:
        if self.job is not None:
            return
        try:
            info = ffprobe_media(path)
        except MediaError as exc:
            QMessageBox.warning(self, "Não foi possível abrir o vídeo", str(exc))
            return
        self.controller.pause()
        self.media = info
        self._preview_shown = False
        self._preview_range = None
        self.controller.set_media(info.path, info.duration_ms)

        duration = info.duration_ms
        self._preview_start = 0
        self.timeline.set_duration(duration)
        self.timeline.set_playhead(0)
        self.preview_slider.blockSignals(True)
        self.preview_slider.setRange(0, 0)
        self.preview_slider.setValue(0)
        self.preview_slider.blockSignals(False)
        self._update_preview_controls()

        self.setWindowTitle(f"{os.path.basename(info.path)} — {APP_NAME} v{__version__}")
        self.file_name.setText(os.path.basename(info.path))
        self.file_name.setToolTip(info.path)
        audio = f"áudio {info.audio_codec.upper()}" if info.has_audio else "sem áudio"
        self.meta_label.setText(
            f"{info.width}×{info.height} · {info.fps:.3g} fps · {format_clock(info.duration_ms)}\n"
            f"{info.video_codec.upper()} · {format_size(info.size_bytes)} · {audio}"
        )
        self.orig_pane.set_info(f"{info.width}×{info.height} · {info.fps:.3g} fps")
        self.orig_pane.set_overlay("", visible=False)
        self.prev_pane.set_info("")
        self.prev_pane.set_overlay("Pré-visualização", PREVIEW_HELP, "✦", True)
        self.play_btn.setEnabled(True)
        self.preview_btn.setEnabled(bool(self.engine))
        self.export_btn.setEnabled(bool(self.engine))
        self.preview_slider.setEnabled(True)
        self._update_time_label(0)
        start, end = self._preview_window()
        self._set_status(
            f"Vídeo carregado. Preview: {format_clock(start)} – {format_clock(end)}. "
            "Posicione a barra deslizante e clique em “Pré-visualizar trecho”."
        )

    def _update_output_info(self) -> None:
        if not self.media:
            self.output_label.setText("Abra um vídeo para ver a saída.")
            self.note_label.setText("")
            self.preview_est_label.setText("")
            return
        settings = self.current_settings()
        model = get_model(settings.processor, settings.model)
        w, h = target_dimensions(self.media.width, self.media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        if settings.reduce_1080:
            text = f"Saída: {w}×{h}  (IA {settings.scale}× → redução para 1080p)"
        else:
            text = f"Saída: {w}×{h}  ({self.media.width}×{self.media.height} · {settings.scale}×)"
        if settings.fps60:
            if fps60_active(self.media.fps, settings.fps60):
                text += f" · {TARGET_FPS} fps (interpolado)"
            else:
                text += f" · fonte já tem {self.media.fps:.0f} fps"
        self.output_label.setText(text)
        bits = [b for b in (model.note, model.speed_hint) if b]
        self.note_label.setText("  ·  ".join(bits))
        w_start, w_end = self._preview_window()
        rng = max(0, w_end - w_start)
        est = estimate_seconds(self.media, settings, rng) if rng > 0 else None
        if est is not None:
            secs_txt = f"{rng / 1000:.1f}".replace(".", ",")
            self.preview_est_label.setText(
                f"Estimativa para o trecho de {secs_txt} s: ~{format_seconds(est)}."
            )
        else:
            self.preview_est_label.setText(
                "Sem estimativa de tempo para este modelo (teste um trecho curto)."
            )

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _update_time_label(self, ms: int) -> None:
        self.time_label.setText(f"{format_clock(ms)} / {format_clock(self.media.duration_ms if self.media else 0)}")

    # ============================================================ playback
    def _toggle_play(self) -> None:
        if not self.media or self.job is not None:
            return
        self.controller.toggle()

    def _on_playing_changed(self, playing: bool) -> None:
        icon = (QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay)
        self.play_btn.setIcon(self.style().standardIcon(icon))

    def _on_position_changed(self, ms: int) -> None:
        self.timeline.set_playhead(ms)
        self._update_time_label(ms)

    def _sample_ms(self) -> int:
        secs = self.sample_combo.currentData()
        return (int(secs) if secs is not None else SAMPLE_DEFAULT_SECONDS) * 1000

    def _max_start(self) -> int:
        if not self.media:
            return 0
        return max(0, self.media.duration_ms - self._sample_ms())

    @staticmethod
    def _range_summary(start: int, end: int) -> str:
        secs = f"{(end - start) / 1000.0:.1f}".replace(".", ",")
        return f"{format_clock(start)} – {format_clock(end)} ({secs} s)"

    def _preview_window(self) -> tuple[int, int]:
        if not self.media:
            return 0, 0
        duration = self.media.duration_ms
        sample = self._sample_ms()
        start = max(0, min(self._preview_start, self._max_start()))
        end = min(duration, start + sample)
        if end - start < 100:
            end = min(duration, start + 100)
        return start, end

    def _update_preview_controls(self) -> None:
        if not self.media:
            return
        max_start = self._max_start()
        if self.preview_slider.maximum() != max_start:
            self.preview_slider.blockSignals(True)
            self.preview_slider.setRange(0, max_start)
            self.preview_slider.setValue(min(self._preview_start, max_start))
            self.preview_slider.blockSignals(False)
        start, end = self._preview_window()
        self._preview_start = start
        self.timeline.set_window(start, end)
        self.preview_start_label.setText(format_clock(start))
        self.preview_range_label.setText(f"Trecho: {self._range_summary(start, end)}")
        self.controller.set_range(start, end)
        self._update_output_info()
        if self._preview_shown and self._preview_range != (start, end):
            self._invalidate_preview("Trecho alterado", "Gere uma nova pré-visualização para este trecho.")

    def _on_preview_slider_changed(self, value: int) -> None:
        if not self.media:
            return
        self.controller.pause()
        self._preview_start = max(0, int(value))
        self._update_preview_controls()
        self.controller.seek(self._preview_start)
        start, end = self._preview_window()
        self._set_status(
            f"Preview: {self._range_summary(start, end)}. "
            "Pressione ▶ para assistir ou clique em “Pré-visualizar trecho”."
        )

    def _on_sample_changed(self, *_args) -> None:
        if not self.media:
            return
        old_start = self._preview_start
        self._update_preview_controls()
        start, end = self._preview_window()
        if start != old_start:
            # The window moved back to fit the new sample: follow its start.
            self.controller.pause()
            self.controller.seek(start)
        self._set_status(f"Preview: {self._range_summary(start, end)}.")

    def _on_seek(self, ms: int) -> None:
        if not self.media:
            return
        ms = max(0, min(int(ms), self.media.duration_ms))
        value = min(ms, self.preview_slider.maximum())
        if value != self.preview_slider.value():
            self.preview_slider.setValue(value)  # updates the window and seeks to the new start
            if ms > value:
                # Clicked in the last sample-length of the video: keep the clicked frame.
                self.controller.seek(ms)
                self._update_time_label(ms)
        else:
            self.controller.seek(ms)
            self._update_time_label(ms)

    def _invalidate_preview(self, title: str = "Ajustes alterados",
                            sub: str = "Gere uma nova pré-visualização para ver o resultado.") -> None:
        if not self._preview_shown:
            return
        self.controller.pause()
        self.controller.clear_preview()
        self._preview_shown = False
        self._preview_range = None
        self.prev_pane.set_info("")
        self.prev_pane.set_overlay(title, sub, "✦", True)

    # ============================================================= preview
    def render_preview(self) -> None:
        if not self.media or self.job is not None:
            return
        if not self.engine:
            QMessageBox.warning(self, APP_NAME, "O motor Video2X não foi encontrado.")
            return
        self.controller.pause()
        r_in, r_out = self._preview_window()
        if r_out - r_in < 100:
            QMessageBox.information(self, APP_NAME, "O trecho de preview precisa ter pelo menos 0,1 s.")
            return
        settings = self.current_settings()
        cache = preview_cache_path(self.media, r_in, r_out, settings, self.engine)
        if cache.is_file() and cache.stat().st_size > 1024:
            self._apply_preview(cache, r_in, r_out, settings, from_cache=True)
            return
        self._job_range = (r_in, r_out)
        self.prev_pane.set_info("")
        self.prev_pane.set_overlay(
            "Gerando pré-visualização…", "O trecho processado será exibido aqui assim que ficar pronto.", "✦", True)
        self._start_job("preview", str(cache), settings, r_in, r_out)

    def _apply_preview(self, path: Path, r_in: int, r_out: int, settings: RenderSettings,
                       from_cache: bool) -> None:
        self._preview_shown = True
        self._preview_range = (r_in, r_out)
        self.controller.set_preview(str(path), r_in)
        self.prev_pane.set_overlay("", visible=False)
        w, h = target_dimensions(self.media.width, self.media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        fps_txt = f" · {TARGET_FPS} fps" if fps60_active(self.media.fps, settings.fps60) else ""
        self.prev_pane.set_info(f"{w}×{h}{fps_txt} · {format_clock(r_out - r_in)}")
        if from_cache:
            self._set_status("Pré-visualização carregada do cache. Pressione ▶ para comparar lado a lado.")
        else:
            self._set_status("Pré-visualização pronta. Pressione ▶ para comparar lado a lado.")

    # ================================================================ jobs
    def _start_job(self, mode: str, output_path: str, settings: RenderSettings,
                   start_ms: int = 0, end_ms: int = 0) -> None:
        if not self.media or not self.engine:
            return
        self.job_mode = mode
        self._job_range = (start_ms, end_ms)
        job = RenderJob(self.engine, mode, self.media, settings, output_path, start_ms, end_ms, parent=self)
        job.progress.connect(self._on_job_progress)
        job.completed.connect(self._on_job_finished)
        job.failed.connect(self._on_job_failed)
        # QThread's own finished() fires once run() has really returned; only then is it safe to delete.
        job.finished.connect(job.deleteLater)
        self.job = job
        self._job_t0 = time.monotonic()
        self._set_busy_ui(True)
        self.progress_bar.setValue(0)
        if mode == "preview":
            self._set_status("Preparando a pré-visualização…")
        else:
            self._set_status("Preparando a exportação…")
        job.start()

    def _set_busy_ui(self, busy: bool) -> None:
        self.sidebar_content.setEnabled(not busy)
        self.timeline.setEnabled(not busy)
        self.preview_slider.setEnabled(not busy and self.media is not None)
        self.sample_combo.setEnabled(not busy)
        self.preview_btn.setEnabled(not busy and self.media is not None and self.engine is not None)
        self.export_btn.setEnabled(not busy and self.media is not None and self.engine is not None)
        self.open_btn.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        self.cancel_btn.setVisible(busy)
        self.cancel_btn.setEnabled(busy)

    def _on_job_progress(self, pct: int, text: str) -> None:
        self.progress_bar.setValue(pct)
        elapsed = time.monotonic() - self._job_t0
        status = f"{text} · {pct}%"
        if pct >= 4 and elapsed > 2:
            remaining = elapsed * (100 - pct) / pct
            status += f" · restam ~{format_seconds(remaining)}"
        self._set_status(status)

    def _finish_job(self) -> None:
        self.job = None
        self._set_busy_ui(False)
        self.progress_bar.setVisible(False)
        self.cancel_btn.setVisible(False)

    def _on_job_finished(self, path: str) -> None:
        mode = self.job_mode
        settings_range = self._job_range
        job = self.job
        if job is not None:
            settings = job.settings
        else:
            settings = self.current_settings()
        self._finish_job()
        if mode == "preview":
            if self.media is not None:
                r_in, r_out = settings_range
                if self._preview_window() == (r_in, r_out):
                    self._apply_preview(Path(path), r_in, r_out, settings, from_cache=False)
                else:
                    self._set_status("Pré-visualização pronta, mas o trecho foi alterado. Gere novamente.")
                    self.prev_pane.set_overlay("Trecho alterado", "Gere uma nova pré-visualização.", "✦", True)
        else:
            self._set_status(f"Exportação concluída: {path}")
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Icon.Information)
            box.setText("Exportação concluída")
            box.setInformativeText(path)
            open_btn = box.addButton("Abrir pasta", QMessageBox.ButtonRole.ActionRole)
            box.addButton("OK", QMessageBox.ButtonRole.AcceptRole)
            box.exec()
            if box.clickedButton() is open_btn:
                open_external(os.path.dirname(path))
        self._offer_pending_update()

    def _on_job_failed(self, message: str) -> None:
        mode = self.job_mode
        self._finish_job()
        if message == "cancelado":
            self._set_status("Tarefa cancelada.")
            if mode == "preview":
                if self._preview_shown:
                    self.prev_pane.set_overlay("", visible=False)
                else:
                    self.prev_pane.set_info("")
                    self.prev_pane.set_overlay("Pré-visualização", PREVIEW_HELP, "✦", True)
            self._offer_pending_update()
            return
        self._set_status("A tarefa falhou.")
        if mode == "preview":
            self._preview_shown = False
            self._preview_range = None
            self.controller.clear_preview()
            self.prev_pane.set_info("")
            last = (message.strip().splitlines() or ["Erro desconhecido"])[-1]
            self.prev_pane.set_overlay("Falha na pré-visualização", last[:180], "⚠", True)
        QMessageBox.warning(self, "Falha na tarefa", message.strip() or "Erro desconhecido.")
        self._offer_pending_update()

    def _cancel_job(self) -> None:
        if self.job is not None:
            self.cancel_btn.setEnabled(False)
            self._set_status("Cancelando…")
            self.job.cancel()

    # ============================================================== export
    def export_video(self) -> None:
        if not self.media or self.job is not None:
            return
        if not self.engine:
            QMessageBox.warning(self, APP_NAME, "O motor Video2X não foi encontrado.")
            return
        settings = self.current_settings()
        w, h = target_dimensions(self.media.width, self.media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        ext = os.path.splitext(self.media.path)[1].lower()
        if ext not in (".mp4", ".mkv", ".mov"):
            ext = ".mp4"
        default_dir = os.path.dirname(self.media.path)
        default_name = f"{Path(self.media.path).stem}_lumina_v{__version__}_{h}p{ext}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar vídeo", os.path.join(default_dir, default_name),
            "MP4 (*.mp4);;Matroska (*.mkv)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".mp4"
        if os.path.abspath(path) == os.path.abspath(self.media.path):
            QMessageBox.warning(self, APP_NAME, "Escolha um nome diferente do arquivo original.")
            return
        self.controller.pause()
        self._start_job("export", path, settings)

    # ============================================================ updater
    def _running_as_appimage(self) -> bool:
        appimage = os.environ.get("APPIMAGE")
        return bool(appimage) and os.path.isfile(appimage)

    def check_updates(self, manual: bool = False) -> None:
        if self.update_worker is not None:
            return
        self._manual_update = manual
        if manual:
            self._set_status("Verificando atualizações…")
        worker = UpdateCheckWorker(self)
        worker.checked.connect(self._on_update_checked)
        worker.finished.connect(self._on_update_worker_done)
        self.update_worker = worker
        worker.start()

    def _on_update_worker_done(self) -> None:
        worker = self.update_worker
        self.update_worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_update_checked(self, available: bool, release: dict, error: str) -> None:
        manual = self._manual_update
        if error:
            if manual:
                QMessageBox.information(self, "Atualizações", f"Não foi possível verificar atualizações agora.\n\n{error}")
            else:
                self._set_status(f"Não foi possível verificar atualizações: {error}")
            return
        latest = str(release.get("tag_name") or release.get("name") or "?")
        if not available:
            if manual:
                QMessageBox.information(self, "Atualizações", f"Você está na versão mais recente (v{__version__}).")
            return
        asset = pick_asset(release)
        notes = str(release.get("body") or "").strip()
        box = QMessageBox(self)
        box.setWindowTitle("Atualização disponível")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"Nova versão {latest} disponível (você tem v{__version__}).")
        info = (notes[:700] + ("…" if len(notes) > 700 else "")) if notes else ""
        if asset:
            extra = f"Arquivo: {asset.get('name')} ({format_size(int(asset.get('size') or 0))})"
            info = (info + "\n\n" + extra) if info else extra
        if not self._running_as_appimage():
            info += "\n\nEsta cópia não está rodando como AppImage; abra a página do release para baixar."
        box.setInformativeText(info)
        install_btn = None
        if asset and self._running_as_appimage() and asset.get("browser_download_url"):
            install_btn = box.addButton("Baixar e instalar", QMessageBox.ButtonRole.AcceptRole)
        page_btn = None
        if install_btn is None:
            page_btn = box.addButton("Abrir página do release", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Depois", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if install_btn is not None and clicked is install_btn:
            self._start_download(asset, release)
        elif page_btn is not None and clicked is page_btn:
            open_external(str(release.get("html_url") or f"{GITHUB_URL}/releases/latest"))

    def _start_download(self, asset: dict, release: dict) -> None:
        url = str(asset.get("browser_download_url") or "")
        if not url:
            return
        tag = str(release.get("tag_name") or "new")
        dest = Path(tempfile.gettempdir()) / f"lumina-update-{tag}.AppImage"
        dialog = QProgressDialog("Baixando atualização…", "Cancelar", 0, 100, self)
        dialog.setWindowTitle("Atualizando")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)
        worker = UpdateDownloadWorker(url, str(dest), self)
        self.dl_worker = worker
        self._dl_dialog = dialog
        self._dl_asset = asset
        self._dl_release = release

        def on_progress(done: int, total: int) -> None:
            if total > 0:
                dialog.setMaximum(total)
                dialog.setValue(done)
                dialog.setLabelText(
                    f"Baixando atualização… {format_size(done)} / {format_size(total)}")
            else:
                dialog.setLabelText(f"Baixando atualização… {format_size(done)}")

        def on_done(path: str) -> None:
            dialog.close()
            self._on_download_done(path)

        def on_error(message: str) -> None:
            dialog.close()
            self._clear_download()
            if message and "cancelado" in message.lower():
                self._set_status("Atualização cancelada.")
            else:
                QMessageBox.warning(self, "Atualização", f"Falha ao baixar a atualização:\n{message}")

        worker.progress.connect(on_progress)
        worker.done.connect(on_done)
        worker.error.connect(on_error)
        dialog.canceled.connect(worker.cancel)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        dialog.show()

    def _clear_download(self) -> None:
        self.dl_worker = None
        self._dl_dialog = None
        self._dl_asset = None
        self._dl_release = None

    def _on_download_done(self, path: str) -> None:
        asset = self._dl_asset or {}
        release = self._dl_release or {}
        self._clear_download()
        try:
            if not verify_asset(path, asset, release):
                raise RuntimeError("O arquivo baixado não passou na verificação de integridade (SHA-256).")
        except Exception as exc:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            QMessageBox.warning(self, "Atualização", f"Não foi possível aplicar a atualização:\n{exc}")
            return
        target = os.environ.get("APPIMAGE")
        if not target or not os.path.isfile(target):
            open_external(path)
            return
        if self.job is not None:
            self._pending_update = (path, release)
            self._set_status("Atualização baixada. Ela será oferecida quando a tarefa em andamento terminar.")
            QMessageBox.information(
                self, "Atualização",
                "A atualização foi baixada. Quando a tarefa em andamento terminar, o app vai perguntar se deseja instalar e reiniciar.")
            return
        self._install_downloaded(path, release)

    def _install_downloaded(self, path: str, release: dict) -> None:
        target = os.environ.get("APPIMAGE")
        try:
            if not target or not os.path.isfile(target):
                raise RuntimeError("Arquivo do AppImage atual não encontrado.")
            apply_update(path, target)
        except Exception as exc:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            QMessageBox.warning(self, "Atualização", f"Não foi possível aplicar a atualização:\n{exc}")
            return
        QMessageBox.information(
            self, "Atualização instalada",
            f"A versão {str(release.get('tag_name') or 'nova')} foi instalada. O aplicativo será reiniciado agora.")
        self.controller.shutdown()
        launch_detached(target)
        QApplication.quit()

    def _offer_pending_update(self) -> None:
        if self._pending_update is None or self.job is not None:
            return
        path, release = self._pending_update
        self._pending_update = None
        if not os.path.isfile(path):
            return
        tag = str(release.get("tag_name") or "nova")
        answer = QMessageBox.question(
            self, "Atualização",
            f"A atualização para a versão {tag} já foi baixada. Instalar e reiniciar o aplicativo agora?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._install_downloaded(path, release)
        else:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
            self._set_status("Atualização baixada descartada. Verifique novamente quando quiser instalar.")

    # ============================================================== events
    def keyPressEvent(self, event) -> None:  # noqa: N802
        # Handled here (not as QShortcut) so focused widgets such as a combo box or button keep
        # receiving their own keys (Space opens the combo, activates the button, and so on).
        if event.key() == Qt.Key.Key_Space:
            self._toggle_play()
            event.accept()
            return
        super().keyPressEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(VIDEO_EXTENSIONS):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(VIDEO_EXTENSIONS):
                self.open_video(url.toLocalFile())
                event.acceptProposedAction()
                return
        event.ignore()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.job is not None:
            answer = QMessageBox.question(
                self, APP_NAME,
                "Há uma tarefa em andamento. Deseja realmente sair?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.job.cancel()
            self.job.wait(4000)
        if self._pending_update is not None:
            try:
                Path(self._pending_update[0]).unlink(missing_ok=True)
            except OSError:
                pass
        self.controller.shutdown()
        event.accept()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--version" in argv:
        print(f"{APP_NAME} v{__version__}")
        return 0
    if "--list-codecs" in argv:
        for codec in detect_codecs():
            print(f"{codec.key}\t{codec.label}")
        return 0
    if "--check-updates" in argv:
        from .updater import check_now
        ok, message = check_now()
        print(message)
        return 0 if ok else 2
    cleanup_old_backup()
    app = QApplication(argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setOrganizationName("Lumina")
    icon_file = resource_path("assets/icon-256.png")
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))
    apply_theme(app)
    window = MainWindow()
    window.show()
    for arg in argv[1:]:
        if not arg.startswith("-") and os.path.isfile(arg):
            QTimer.singleShot(150, lambda p=arg: window.open_video(p))
            break
    QTimer.singleShot(1800, lambda: window.check_updates(manual=False))
    return app.exec()
