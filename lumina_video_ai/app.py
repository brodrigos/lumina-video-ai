"""Lumina Video AI — main application window."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QMessageBox, QProgressBar, QProgressDialog, QPushButton,
    QScrollArea, QSizePolicy, QSlider, QSpinBox, QStyle, QTabWidget, QVBoxLayout, QWidget,
)

from . import APP_ID, APP_NAME, GITHUB_URL, __version__
from .engine import (
    DiagnosticWorker, RenderJob, RenderSettings, classify_bottleneck, discover_engine,
    estimate_seconds, preview_cache_path,
)
from .jobqueue import (
    TERMINAL_STATUSES, QueueJob, QueueStore, job_work_dir, remove_job_workdir,
)
from .media import (
    MediaError, MediaInfo, detect_codecs, ffprobe_media, format_clock,
    format_seconds, format_size, launch_detached, open_external,
)
from .models import (
    PROCESSORS, REALCUGAN_DEFAULT_SYNCGAP, REALCUGAN_DEFAULT_THREADS,
    REALCUGAN_NOISE_LABELS, REALCUGAN_NOISE_TIPS, REALCUGAN_SYNCGAPS,
    RIFE_DEFAULT_SCENE_THRESH, RIFE_MODELS, TARGET_FPS, ModelSpec, fps60_active,
    get_codec, get_model, model_param_summary, realcugan_noise_levels,
    target_dimensions,
)
from .theme import apply_theme
from .updater import (
    UpdateCheckWorker, UpdateDownloadWorker, apply_update, cleanup_old_backup,
    pick_asset, verify_asset,
)
from .widgets.preview import PlaybackController, VideoPane
from .widgets.queue_panel import QueueRow
from .widgets.timeline import TimelineWidget

VIDEO_EXTENSIONS = (
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv",
)

SAMPLE_SECONDS: tuple[int, ...] = (5, 10, 15, 30)
SAMPLE_DEFAULT_SECONDS = 5
EDITOR_TAB_INDEX = 0
QUEUE_TAB_INDEX = 1
PREVIEW_HELP = (
    "Posicione a barra deslizante no tempo desejado, escolha a duração da amostra "
    "(5, 10, 15 ou 30 s) e clique em “Pré-visualizar trecho”."
)

# ------------------------------------------------------------------ tooltips
# Each adjustment field shows one of these explanations when the mouse hovers over it.
TIP_MOTOR = (
    "Motor (Video2X)\n"
    "Escolha o motor do Video2X: Real-ESRGAN (IA para cenas reais), Real-CUGAN (IA para anime), "
    "Anime4K/libplacebo (shader rápido para anime) ou RIFE (interpolação para 60 fps). "
    "Cada motor tem modelos e ajustes próprios."
)
TIP_MODEL = (
    "Modelo / shader\n"
    "Modelo de IA do motor escolhido (ou shader Anime4K no libplacebo). "
    "Passe o mouse em cada opção da lista para ver a explicação e os parâmetros Video2X."
)
TIP_SCALE = (
    "Escala\n"
    "Fator de ampliação da imagem (2×, 3× ou 4×). O modelo limita as escalas disponíveis: "
    "Real-ESRGAN Plus, Plus Anime e General v3 só aceitam 4×; OpenProteus só aceita 2×; Anime Video v3 e Anime4K aceitam 2×, 3× e 4×. "
    "Com “Reduzir para 1080p” marcado, a escala é usada na IA e o app reduz depois."
)
TIP_NOISE = (
    "Redução de ruído (Real-CUGAN, -n)\n"
    "Escolhe o modelo de ruído do Real-CUGAN. 0 (no-denoise) preserva o grão; "
    "Leve (1x) e Média (2x) só existem no SE em 2×; Forte (3x) existe em SE 2×/3×/4× e Pro 2×/3×."
)
TIP_SYNCGAP = (
    "Syncgap (Real-CUGAN, --realcugan-syncgap)\n"
    "Quanto o Real-CUGAN espera os quadros vizinhos antes de gerar a saída. "
    "0 = não sincroniza (mais rápido); 1 = precisa; 2 = aproximada; 3 = mínima (padrão). "
    "Valores menores reduzem cintilação, com mais uso de memória."
)
TIP_THREADS = (
    "Threads (Real-CUGAN, --realcugan-threads)\n"
    "Número de threads de inferência do Real-CUGAN (1 a 8). O padrão do Video2X é 1. "
    "Aumente para 2 ou mais se a GPU não estiver saturada."
)
TIP_REDUCE = (
    "Reduzir para 1080p\n"
    "O modelo gera em 2×/3×/4× e o app reduz para 1080p (altura 1080) com Lanczos de alta qualidade. "
    "O áudio original é mantido. Não se aplica ao Anime4K (libplacebo), que já sai no tamanho escolhido."
)
TIP_FPS60 = (
    "Aumentar para 60 fps (RIFE)\n"
    "Depois da IA, o RIFE interpola quadros na GPU até a saída chegar a 60 fps. "
    "Vale para vídeos com menos de 60 fps; o encode final fica mais demorado. "
    "Ao marcar, aparecem os ajustes do RIFE."
)
TIP_RIFE_MODEL = (
    "Modelo RIFE (--rife-model)\n"
    "Modelo de interpolação de quadros. O AppImage inclui rife-v4.6, rife-v4.25 e rife-v4.26. "
    "O RIFE só roda quando “Aumentar para 60 fps (RIFE)” está marcado."
)
TIP_RIFE_SCENE = (
    "Detecção de cena (--scene-thresh / -t)\n"
    "Limite de diferença entre quadros para tratar como troca de cena (0 a 100). "
    "Ex.: 20 = 20% de diferença. Padrão 100 (desligado). "
    "Valores menores evitam interpolar entre cortes."
)
TIP_RIFE_UHD = (
    "Modo Ultra HD (--rife-uhd)\n"
    "Processa o RIFE no modo de alta resolução. Pode melhorar vídeos grandes, mas consome mais GPU."
)
TIP_CODEC = (
    "Codec\n"
    "Formato do vídeo final. H.264 toca em qualquer aparelho; H.265 e AV1 geram arquivos menores; "
    "NVENC usa a GPU NVIDIA (mais rápido)."
)
TIP_PRESET = (
    "Preset\n"
    "Equilíbrio entre velocidade e compressão. Presets mais lentos geram arquivo menor na mesma qualidade. "
    "No SVT-AV1, 4 = mais lento/qualidade e 12 = mais rápido; no NVENC, p1 = mais rápido e p7 = mais qualidade."
)
TIP_QUALITY = (
    "Qualidade (CRF/CQ)\n"
    "Valor menor = mais qualidade e arquivo maior. Valores típicos: H.264 18–23, H.265 20–26, "
    "AV1 24–32, NVENC 19–25."
)
TIP_QUEUE_ADD = (
    "Adicionar à fila\n"
    "Adiciona o vídeo atual com estes ajustes à fila de exportação, sem iniciar agora. "
    "Você pode adicionar vários jobs e iniciar depois."
)
TIP_EXPORT = (
    "Exportar vídeo\n"
    "Abre o diálogo de saída, adiciona o job à fila e começa a processar. "
    "Se já houver um job rodando, este entra no fim da fila."
)
TIP_DIAG = (
    "Diagnóstico de desempenho\n"
    "Roda o Video2X com -b (benchmark, sem codificar) no trecho selecionado e depois com codificação. "
    "Compara as duas velocidades e mostra se o gargalo é a IA ou a codificação."
)


def _model_tooltip(processor_key: str, model: ModelSpec) -> str:
    return "\n".join(b for b in (model.note, model.speed_hint,
                                 model_param_summary(processor_key, model.key)) if b)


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
        self.diag_worker: DiagnosticWorker | None = None
        self._diag_dialog: QProgressDialog | None = None
        self._manual_update = False
        self._dl_asset: dict | None = None
        self._dl_release: dict | None = None
        self._dl_dialog: QProgressDialog | None = None
        self._pending_update: tuple[str, dict] | None = None
        self._buttons: list[QPushButton] = []
        # Export queue state (persisted in the state folder).
        self.queue_store = QueueStore()
        self.queue_jobs: list[QueueJob] = []
        self.queue_rows: dict[str, QueueRow] = {}
        self.queue_running = False
        self.active_queue_id: str | None = None
        self._queue_saved_at = 0.0
        self._paused_at: float | None = None
        self._paused_total = 0.0
        self._closing = False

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
        self.add_queue_btn = self._track_button(QPushButton("Adicionar à fila"))
        self.add_queue_btn.setObjectName("accentBtn")
        self.add_queue_btn.setEnabled(False)
        self.add_queue_btn.setToolTip(TIP_QUEUE_ADD)
        self.add_queue_btn.clicked.connect(self.add_to_queue)
        self.export_btn = self._track_button(QPushButton("Exportar vídeo"))
        self.export_btn.setObjectName("primary")
        self.export_btn.setEnabled(False)
        self.export_btn.setToolTip(TIP_EXPORT)
        self.export_btn.clicked.connect(self.export_video)
        head.addWidget(self.update_btn)
        head.addWidget(self.github_btn)
        head.addSpacing(6)
        head.addWidget(self.add_queue_btn)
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
        self.meta_label = QLabel("")
        self.meta_label.setObjectName("muted")
        self.meta_label.setWordWrap(True)
        self.meta_label.setToolTip("Arraste um vídeo para a janela ou clique em Abrir vídeo.")
        self.open_btn = self._track_button(QPushButton("Abrir vídeo…"))
        self.open_btn.clicked.connect(self.choose_video)
        lay.addWidget(self.file_name)
        lay.addWidget(self.meta_label)
        lay.addWidget(self.open_btn)
        side.addWidget(card)

        # ---- card: AI model
        card, lay = self._make_card("MODELO DE IA")
        self.motor_label = self._field("Motor", TIP_MOTOR)
        lay.addWidget(self.motor_label)
        self.proc_combo = QComboBox()
        self.proc_combo.setToolTip(TIP_MOTOR)
        self.proc_combo.currentIndexChanged.connect(self._on_processor_changed)
        lay.addWidget(self.proc_combo)

        self.model_label = self._field("Modelo", TIP_MODEL)
        lay.addWidget(self.model_label)
        self.model_combo = QComboBox()
        self.model_combo.setToolTip(TIP_MODEL)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        lay.addWidget(self.model_combo)

        self.scale_label = self._field("Escala", TIP_SCALE)
        lay.addWidget(self.scale_label)
        self.scale_combo = QComboBox()
        self.scale_combo.setToolTip(TIP_SCALE)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        lay.addWidget(self.scale_combo)

        # ---- Real-CUGAN only parameters
        self.noise_label = self._field("Redução de ruído", TIP_NOISE)
        lay.addWidget(self.noise_label)
        self.noise_combo = QComboBox()
        self.noise_combo.setToolTip(TIP_NOISE)
        self.noise_combo.currentIndexChanged.connect(self._on_ai_setting_changed)
        lay.addWidget(self.noise_combo)

        self.syncgap_label = self._field("Syncgap", TIP_SYNCGAP)
        lay.addWidget(self.syncgap_label)
        self.syncgap_combo = QComboBox()
        for level, label, tip in REALCUGAN_SYNCGAPS:
            self.syncgap_combo.addItem(label, level)
            self.syncgap_combo.setItemData(self.syncgap_combo.count() - 1, tip,
                                           Qt.ItemDataRole.ToolTipRole)
        self.syncgap_combo.setCurrentIndex(max(0, next(
            (i for i, (lvl, _, _) in enumerate(REALCUGAN_SYNCGAPS) if lvl == REALCUGAN_DEFAULT_SYNCGAP), 0)))
        self.syncgap_combo.setToolTip(TIP_SYNCGAP)
        self.syncgap_combo.currentIndexChanged.connect(self._on_ai_setting_changed)
        lay.addWidget(self.syncgap_combo)

        self.threads_label = self._field("Threads (Real-CUGAN)", TIP_THREADS)
        lay.addWidget(self.threads_label)
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 8)
        self.threads_spin.setValue(REALCUGAN_DEFAULT_THREADS)
        self.threads_spin.setToolTip(TIP_THREADS)
        self.threads_spin.valueChanged.connect(self._on_ai_setting_changed)
        lay.addWidget(self.threads_spin)

        self.reduce_check = QCheckBox("Reduzir para 1080p (altura 1080)")
        self.reduce_check.setToolTip(TIP_REDUCE)
        self.reduce_check.toggled.connect(self._on_ai_setting_changed)
        lay.addWidget(self.reduce_check)

        self.fps60_check = QCheckBox("Aumentar para 60 fps (RIFE)")
        self.fps60_check.setToolTip(TIP_FPS60)
        self.fps60_check.toggled.connect(self._on_fps60_changed)
        lay.addWidget(self.fps60_check)

        # ---- RIFE parameters (used when the 60 fps option is on)
        self.rife_box = QWidget()
        rife_lay = QVBoxLayout(self.rife_box)
        rife_lay.setContentsMargins(10, 2, 0, 4)
        rife_lay.setSpacing(6)
        self.rife_model_label = self._field("Modelo RIFE", TIP_RIFE_MODEL)
        rife_lay.addWidget(self.rife_model_label)
        self.rife_model_combo = QComboBox()
        for key, label, tip in RIFE_MODELS:
            self.rife_model_combo.addItem(label, key)
            self.rife_model_combo.setItemData(self.rife_model_combo.count() - 1, tip,
                                              Qt.ItemDataRole.ToolTipRole)
        self.rife_model_combo.setToolTip(TIP_RIFE_MODEL)
        self.rife_model_combo.currentIndexChanged.connect(self._on_ai_setting_changed)
        rife_lay.addWidget(self.rife_model_combo)
        scene_row = QHBoxLayout()
        scene_row.setContentsMargins(0, 4, 0, 0)
        self.rife_scene_label = self._field("Detecção de cena", TIP_RIFE_SCENE)
        self.rife_scene_value = QLabel(str(RIFE_DEFAULT_SCENE_THRESH))
        self.rife_scene_value.setObjectName("accent")
        scene_row.addWidget(self.rife_scene_label)
        scene_row.addStretch(1)
        scene_row.addWidget(self.rife_scene_value)
        rife_lay.addLayout(scene_row)
        self.rife_scene_slider = QSlider(Qt.Orientation.Horizontal)
        self.rife_scene_slider.setRange(0, 100)
        self.rife_scene_slider.setValue(RIFE_DEFAULT_SCENE_THRESH)
        self.rife_scene_slider.setToolTip(TIP_RIFE_SCENE)
        self.rife_scene_slider.valueChanged.connect(self._on_rife_scene_changed)
        rife_lay.addWidget(self.rife_scene_slider)
        self.rife_uhd_check = QCheckBox("Modo Ultra HD (--rife-uhd)")
        self.rife_uhd_check.setToolTip(TIP_RIFE_UHD)
        self.rife_uhd_check.toggled.connect(self._on_ai_setting_changed)
        rife_lay.addWidget(self.rife_uhd_check)
        self.rife_box.setVisible(False)
        lay.addWidget(self.rife_box)

        self.output_label = QLabel("Abra um vídeo para ver a saída.")
        self.output_label.setObjectName("accent")
        self.output_label.setWordWrap(True)
        lay.addWidget(self.output_label)
        side.addWidget(card)

        # ---- card: encoding
        card, lay = self._make_card("CODIFICAÇÃO")
        self.codec_label = self._field("Codec", TIP_CODEC)
        lay.addWidget(self.codec_label)
        self.codec_combo = QComboBox()
        self.codec_combo.setToolTip(TIP_CODEC)
        for codec in self.codecs:
            self.codec_combo.addItem(codec.label, codec.key)
            self.codec_combo.setItemData(self.codec_combo.count() - 1, codec.note,
                                         Qt.ItemDataRole.ToolTipRole)
        self.codec_combo.currentIndexChanged.connect(self._on_codec_changed)
        lay.addWidget(self.codec_combo)

        self.preset_label = self._field("Preset", TIP_PRESET)
        lay.addWidget(self.preset_label)
        self.preset_combo = QComboBox()
        self.preset_combo.setToolTip(TIP_PRESET)
        lay.addWidget(self.preset_combo)

        quality_row = QHBoxLayout()
        quality_row.setContentsMargins(0, 4, 0, 0)
        self.quality_label = QLabel("Qualidade (CRF/CQ)")
        self.quality_label.setObjectName("fieldLabel")
        self.quality_label.setToolTip(TIP_QUALITY)
        self.quality_value = QLabel("18")
        self.quality_value.setObjectName("accent")
        self.quality_value.setToolTip(TIP_QUALITY)
        quality_row.addWidget(self.quality_label)
        quality_row.addStretch(1)
        quality_row.addWidget(self.quality_value)
        lay.addLayout(quality_row)
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(0, 51)
        self.quality_slider.setValue(18)
        self.quality_slider.setToolTip(TIP_QUALITY)
        self.quality_slider.valueChanged.connect(lambda v: self.quality_value.setText(str(v)))
        lay.addWidget(self.quality_slider)
        side.addWidget(card)

        # ---- card: performance
        card, lay = self._make_card("DESEMPENHO")
        self.gpu_label = QLabel("")
        self.gpu_label.setObjectName("muted")
        self.gpu_label.setWordWrap(True)
        self.preview_est_label = QLabel("")
        self.preview_est_label.setObjectName("hint")
        self.preview_est_label.setWordWrap(True)
        lay.addWidget(self.gpu_label)
        lay.addWidget(self.preview_est_label)
        self.diag_btn = self._track_button(QPushButton("Diagnóstico de desempenho"))
        self.diag_btn.setEnabled(False)
        self.diag_btn.setToolTip(TIP_DIAG)
        self.diag_btn.clicked.connect(self.run_diagnostics)
        lay.addWidget(self.diag_btn)
        side.addWidget(card)
        side.addStretch(1)

        if self.engine:
            origin = "embutido no AppImage" if self.engine.bundled else "do sistema"
            self.gpu_label.setText(f"GPU: {self.engine.gpu}")
            self.gpu_label.setToolTip(f"Motor: Video2X {self.engine.version} ({origin}).")
        else:
            self.gpu_label.setText("Motor Video2X não encontrado. Instale o pacote video2x ou use o AppImage oficial.")

        # ---------------------------------------------------- main content
        main_area = QWidget()
        main_layout = QVBoxLayout(main_area)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        body_layout.addWidget(main_area, 1)

        # Tabs keep the editor clean: the export queue lives in its own tab.
        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setObjectName("mainTabBar")
        self.tabs.tabBar().setProperty("queueRunning", False)
        main_layout.addWidget(self.tabs)

        editor_tab = QWidget()
        editor_tab.setObjectName("editorTab")
        editor_layout = QVBoxLayout(editor_tab)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(0)
        self.tabs.addTab(editor_tab, "Pré-visualização")

        panes_row = QHBoxLayout()
        panes_row.setContentsMargins(14, 10, 14, 12)
        panes_row.setSpacing(12)
        self.orig_pane = VideoPane("ORIGINAL", accent=False)
        self.prev_pane = VideoPane("PRÉ-VISUALIZAÇÃO", accent=True)
        self.orig_pane.set_overlay("Abra um vídeo", "", "▶", True)
        self.orig_pane.chip.setToolTip('Arraste e solte um arquivo de vídeo aqui ou use “Abrir vídeo…”.')
        self.prev_pane.set_overlay("Pré-visualização", "", "✦", True)
        self.prev_pane.chip.setToolTip(PREVIEW_HELP)
        panes_row.addWidget(self.orig_pane, 1)
        panes_row.addWidget(self.prev_pane, 1)
        editor_layout.addLayout(panes_row, 1)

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
        self.pause_job_btn = self._track_button(QPushButton("Pausar"))
        self.pause_job_btn.setObjectName("flat")
        self.pause_job_btn.setVisible(False)
        self.pause_job_btn.setToolTip("Pausa o processo atual (congela o motor) e permite retomar do mesmo ponto.")
        self.pause_job_btn.clicked.connect(self._toggle_active_pause)
        self.cancel_btn = self._track_button(QPushButton("Cancelar"))
        self.cancel_btn.setObjectName("flat")
        self.cancel_btn.setVisible(False)
        self.cancel_btn.setToolTip("Cancela o job atual e descarta o trabalho parcial.")
        self.cancel_btn.clicked.connect(self._cancel_job)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.progress_bar)
        status_row.addWidget(self.pause_job_btn)
        status_row.addWidget(self.cancel_btn)
        panel_layout.addLayout(status_row)
        editor_layout.addWidget(panel)

        # ---- tab: export queue
        queue_tab = QWidget()
        queue_tab.setObjectName("queueTab")
        self.queue_tab = queue_tab
        qlayout = QVBoxLayout(queue_tab)
        qlayout.setContentsMargins(18, 14, 18, 14)
        qlayout.setSpacing(10)
        qhead = QHBoxLayout()
        qhead.setSpacing(8)
        self.queue_count_label = QLabel("0 jobs")
        self.queue_count_label.setObjectName("hint")
        self.queue_count_label.setToolTip(
            "Jobs de exportação processados em sequência. Cada job guarda os ajustes do momento em que foi adicionado.")
        qhead.addWidget(self.queue_count_label)
        qhead.addStretch(1)

        self.add_batch_btn = self._track_button(QPushButton("Adicionar vídeos…"))
        self.add_batch_btn.setObjectName("flat")
        self.add_batch_btn.setToolTip(
            "Escolha vários vídeos. Cada um entra na fila com os ajustes atuais e nome de saída automático na mesma pasta.")
        self.add_batch_btn.clicked.connect(self.add_videos_to_queue)
        self.queue_start_btn = self._track_button(QPushButton("Iniciar fila"))
        self.queue_start_btn.setObjectName("accentBtn")
        self.queue_start_btn.setToolTip("Processa os jobs na ordem da fila, um por vez.")
        self.queue_start_btn.clicked.connect(self._start_queue)
        self.queue_pause_btn = self._track_button(QPushButton("Pausar fila"))
        self.queue_pause_btn.setObjectName("flat")
        self.queue_pause_btn.setToolTip("Congela o job em andamento e segura a fila. Retome quando quiser.")
        self.queue_pause_btn.clicked.connect(self._pause_queue)
        self.queue_resume_btn = self._track_button(QPushButton("Retomar fila"))
        self.queue_resume_btn.setObjectName("flat")
        self.queue_resume_btn.setToolTip(
            "Continua o job pausado e a fila. Jobs interrompidos ao fechar o app retomam do último checkpoint.")
        self.queue_resume_btn.clicked.connect(self._resume_queue)
        self.queue_clear_btn = self._track_button(QPushButton("Limpar concluídos"))
        self.queue_clear_btn.setObjectName("flat")
        self.queue_clear_btn.setToolTip("Remove da lista jobs concluídos, cancelados ou com falha.")
        self.queue_clear_btn.clicked.connect(self._clear_finished_queue)
        qhead.addWidget(self.add_batch_btn)
        qhead.addWidget(self.queue_start_btn)
        qhead.addWidget(self.queue_pause_btn)
        qhead.addWidget(self.queue_resume_btn)
        qhead.addWidget(self.queue_clear_btn)
        qlayout.addLayout(qhead)

        self.queue_scroll = QScrollArea()
        self.queue_scroll.setWidgetResizable(True)
        self.queue_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.queue_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_scroll.viewport().setStyleSheet("background: transparent;")
        self.queue_list_widget = QWidget()
        self.queue_list_widget.setObjectName("queueList")
        self.queue_list_widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.queue_list_layout = QVBoxLayout(self.queue_list_widget)
        self.queue_list_layout.setContentsMargins(0, 0, 0, 0)
        self.queue_list_layout.setSpacing(6)
        self.queue_scroll.setWidget(self.queue_list_widget)
        qlayout.addWidget(self.queue_scroll, 1)
        self.queue_empty_label = QLabel("A fila está vazia.")
        self.queue_empty_label.setObjectName("hint")
        self.queue_empty_label.setWordWrap(True)
        self.queue_empty_label.setToolTip(
            "Abra um vídeo, ajuste o modelo e clique em “Adicionar à fila” ou “Adicionar vídeos…”. "
            "Cada job pode ser pausado, retomado ou cancelado. Se o app fechar, a fila volta ao abrir.")
        qlayout.addWidget(self.queue_empty_label)
        qlayout.addStretch(1)
        self.tabs.addTab(queue_tab, "Fila de exportação")
        self.tabs.setTabToolTip(
            QUEUE_TAB_INDEX,
            "Jobs de exportação processados em sequência. Cada job guarda os ajustes do momento em que foi adicionado.")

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

    def _field(self, text: str, tip: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        if tip:
            label.setToolTip(tip)
        return label

    # ============================================================ settings
    def _populate_initial(self) -> None:
        self.proc_combo.blockSignals(True)
        for proc in PROCESSORS:
            self.proc_combo.addItem(proc.label, proc.key)
            self.proc_combo.setItemData(self.proc_combo.count() - 1, proc.tagline,
                                        Qt.ItemDataRole.ToolTipRole)
        self.proc_combo.blockSignals(False)
        self._on_codec_changed()
        self._on_processor_changed()
        self._load_queue()

    def _on_processor_changed(self, *_args) -> None:
        key = self.proc_combo.currentData() or PROCESSORS[0].key
        proc = next((p for p in PROCESSORS if p.key == key), PROCESSORS[0])
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        for model in proc.models:
            self.model_combo.addItem(model.label, model.key)
            idx = self.model_combo.count() - 1
            self.model_combo.setItemData(idx, _model_tooltip(proc.key, model),
                                         Qt.ItemDataRole.ToolTipRole)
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
        self.model_label.setText("Shader (Anime4K)" if proc_key == "libplacebo" else "Modelo")
        self.scale_label.setText("Escala / resolução" if proc_key == "libplacebo" else "Escala")
        self.reduce_check.setVisible(proc_key != "libplacebo")
        self.reduce_check.setEnabled(proc_key != "libplacebo")
        if proc_key == "libplacebo":
            self.reduce_check.setChecked(False)
        model_tip = _model_tooltip(proc_key, model)
        self.model_combo.setToolTip(f"{TIP_MODEL}\n\nModelo atual: {model_tip}")
        scales_txt = ", ".join(f"{scale}×" for scale in model.scales)
        self.scale_combo.setToolTip(f"{TIP_SCALE}\nEste modelo aceita: {scales_txt}.")
        self._refresh_cugan_controls()
        self._on_ai_setting_changed()

    def _on_scale_changed(self, *_args) -> None:
        self._refresh_cugan_controls()
        self._on_ai_setting_changed()

    def _refresh_cugan_controls(self) -> None:
        """Show/hide Real-CUGAN fields and offer only noise levels that have bundled models."""
        proc_key = self.proc_combo.currentData() or PROCESSORS[0].key
        is_cugan = proc_key == "realcugan"
        for widget in (self.noise_label, self.noise_combo, self.syncgap_label,
                       self.syncgap_combo, self.threads_label, self.threads_spin):
            widget.setVisible(is_cugan)
        if not is_cugan:
            return
        model_key = self.model_combo.currentData() or "models-se"
        try:
            scale = int(self.scale_combo.currentData() or 2)
        except (TypeError, ValueError):
            scale = 2
        levels = realcugan_noise_levels(model_key, scale)
        current = self.noise_combo.currentData()
        self.noise_combo.blockSignals(True)
        self.noise_combo.clear()
        for level in levels:
            self.noise_combo.addItem(REALCUGAN_NOISE_LABELS[level], level)
            self.noise_combo.setItemData(self.noise_combo.count() - 1,
                                         REALCUGAN_NOISE_TIPS[level], Qt.ItemDataRole.ToolTipRole)
        index = levels.index(int(current)) if current is not None and int(current) in levels else 0
        self.noise_combo.setCurrentIndex(index)
        self.noise_combo.blockSignals(False)
        self.noise_combo.setEnabled(len(levels) > 1)
        labels = ", ".join(REALCUGAN_NOISE_LABELS[level].split(" (")[0].lower() for level in levels)
        self.noise_combo.setToolTip(
            f"{TIP_NOISE}\nDisponível agora ({model_key}, {scale}×): {labels}.")
        self.noise_label.setToolTip(self.noise_combo.toolTip())
        is_nose = model_key == "models-nose"
        if is_nose:
            self.syncgap_combo.blockSignals(True)
            self.syncgap_combo.setCurrentIndex(0)
            self.syncgap_combo.blockSignals(False)
        self.syncgap_combo.setEnabled(not is_nose)
        nose_tip = (f"{TIP_SYNCGAP}\nO modelo No-Denoise usa sempre 0 (sem sincronização)."
                    if is_nose else TIP_SYNCGAP)
        self.syncgap_combo.setToolTip(nose_tip)
        self.syncgap_label.setToolTip(nose_tip)

    def _on_fps60_changed(self, *_args) -> None:
        self.rife_box.setVisible(bool(self.fps60_check.isChecked()))
        self._on_ai_setting_changed()

    def _on_rife_scene_changed(self, value: int) -> None:
        self.rife_scene_value.setText(str(int(value)))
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
        self.preset_combo.setToolTip(f"{TIP_PRESET}\nCodec atual: {codec.label}. {codec.note}")
        self.quality_slider.blockSignals(True)
        self.quality_slider.setValue(codec.default_crf)
        self.quality_slider.blockSignals(False)
        self.quality_value.setText(str(codec.default_crf))

    def current_settings(self) -> RenderSettings:
        proc = self.proc_combo.currentData() or PROCESSORS[0].key
        model = self.model_combo.currentData() or get_model(proc, "").key
        scale = int(self.scale_combo.currentData() or 4)
        codec = self.codec_combo.currentData() or self.codecs[0].key
        preset = self.preset_combo.currentText() or get_codec(codec).default_preset
        noise = self.noise_combo.currentData()
        syncgap = self.syncgap_combo.currentData()
        rife_model = self.rife_model_combo.currentData() or RIFE_MODELS[0][0]
        return RenderSettings(
            processor=proc, model=model, scale=scale,
            reduce_1080=bool(self.reduce_check.isChecked() and proc != "libplacebo"),
            codec=codec, preset=preset, quality=int(self.quality_slider.value()),
            realcugan_noise=int(noise) if noise is not None else 0,
            fps60=bool(self.fps60_check.isChecked()),
            realcugan_threads=int(self.threads_spin.value()),
            realcugan_syncgap=int(syncgap) if syncgap is not None else REALCUGAN_DEFAULT_SYNCGAP,
            rife_model=str(rife_model),
            rife_uhd=bool(self.rife_uhd_check.isChecked()),
            rife_scene_thresh=int(self.rife_scene_slider.value()),
        )

    def _on_ai_setting_changed(self, *_args) -> None:
        self._update_output_info()
        if self._preview_shown:
            self._invalidate_preview("Ajustes alterados", "Gere uma nova pré-visualização para ver o resultado.")

    # =============================================================== video
    def _preview_busy(self) -> bool:
        return self.job is not None and self.job_mode == "preview"

    def choose_video(self) -> None:
        if self._preview_busy():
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
        if self._preview_busy():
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
        self.prev_pane.set_overlay("Pré-visualização", "", "✦", True)
        self.play_btn.setEnabled(True)
        self.preview_btn.setEnabled(bool(self.engine))
        self.export_btn.setEnabled(bool(self.engine))
        self.preview_slider.setEnabled(True)
        self._update_controls()
        self._update_time_label(0)
        start, end = self._preview_window()
        self._set_status(
            f"Vídeo carregado. Preview: {format_clock(start)} – {format_clock(end)}. "
            "Posicione a barra deslizante e clique em “Pré-visualizar trecho”."
        )

    def _update_output_info(self) -> None:
        if not self.media:
            self.output_label.setText("Abra um vídeo para ver a saída.")
            self.preview_est_label.setText("")
            return
        settings = self.current_settings()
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
        if not self.media or self._preview_busy():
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

    # ------------------------------------------------------------ diagnostics
    def run_diagnostics(self) -> None:
        """Measure AI-only (Video2X -b) against the same pass with encoding."""
        if not self.media or not self.engine or self.job is not None or self.diag_worker is not None:
            return
        r_in, r_out = self._preview_window()
        if r_out - r_in < 100:
            QMessageBox.information(self, "Diagnóstico de desempenho",
                                    "O trecho precisa ter pelo menos 0,1 s.")
            return
        self.controller.pause()
        settings = self.current_settings()
        dialog = QProgressDialog("Preparando o diagnóstico…", "Cancelar", 0, 100, self)
        dialog.setWindowTitle("Diagnóstico de desempenho")
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)
        worker = DiagnosticWorker(self.engine, self.media, settings, r_in, r_out, self)
        self.diag_worker = worker
        self._diag_dialog = dialog
        self._update_controls()

        def on_progress(pct: int, text: str) -> None:
            dialog.setValue(pct)
            dialog.setLabelText(f"{text}…")

        def on_results(result: dict) -> None:
            dialog.close()
            self._clear_diagnostics()
            self._show_diagnostic_results(result, settings)

        def on_error(message: str) -> None:
            dialog.close()
            self._clear_diagnostics()
            if message == "cancelado":
                self._set_status("Diagnóstico cancelado.")
                return
            QMessageBox.warning(self, "Diagnóstico de desempenho",
                                f"Não foi possível concluir o diagnóstico:\n\n{message.strip()}")
            self._set_status("O diagnóstico falhou.")

        worker.progress.connect(on_progress)
        worker.results.connect(on_results)
        worker.failed.connect(on_error)
        dialog.canceled.connect(worker.cancel)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        dialog.show()

    def _clear_diagnostics(self) -> None:
        self.diag_worker = None
        self._diag_dialog = None
        self._update_controls()

    def _show_diagnostic_results(self, result: dict, settings: RenderSettings) -> None:
        def num(value: float) -> str:
            return f"{value:.2f}".replace(".", ",")

        ai_fps = float(result.get("ai_fps") or 0.0)
        enc_fps = float(result.get("encode_fps") or 0.0)
        loss = max(0.0, (1.0 - enc_fps / ai_fps) * 100.0) if ai_fps > 0 else 0.0
        bottleneck = str(result.get("bottleneck") or "desconhecido")
        labels = {
            "ia": "IA (GPU)",
            "codificacao": "codificação",
            "misto": "IA e codificação (misto)",
            "desconhecido": "indeterminado",
        }
        label = labels.get(bottleneck, "indeterminado")
        codec = get_codec(settings.codec)
        nvenc_ok = any(item.kind == "nvenc" for item in self.codecs)
        if nvenc_ok and codec.kind != "nvenc":
            encoder_tip = "Escolha um codec NVENC (H.264/H.265 NVIDIA) ou um preset mais rápido."
        else:
            encoder_tip = "Escolha um preset mais rápido."
        start = int(result.get("start_ms") or 0)
        end = int(result.get("end_ms") or 0)
        lines = [
            f"Trecho testado: {self._range_summary(start, end)} · {int(result.get('frames') or 0)} quadros",
            f"IA sozinha (benchmark -b, sem codificar): {num(ai_fps)} fps",
            f"IA + codificação ({result.get('encode_label') or codec.label}): {num(enc_fps)} fps",
            f"O encode deixa o processo {num(loss)}% mais lento",
            "",
        ]
        if bottleneck == "ia":
            lines.append("A IA domina o tempo. Para acelerar, use um modelo mais leve "
                         "(OpenProteus ou General v3 para live-action, Anime Video v3 ou Anime4K), "
                         "reduza a escala ou desligue os 60 fps.")
        elif bottleneck == "codificacao":
            lines.append(f"A codificação está segurando. {encoder_tip}")
        elif bottleneck == "misto":
            lines.append(f"Os dois pesam. {encoder_tip} Se ainda ficar lento, use um modelo mais leve.")
        extras = [str(item) for item in (result.get("extras") or [])]
        if extras:
            lines.append(
                f"As etapas extras da exportação atual ({', '.join(extras)}) e o encode final "
                "no FFmpeg não entram nos números acima.")
        lines.append("O benchmark (-b) descarta os quadros e não grava arquivo.")
        text = "\n".join(lines)
        self._set_status(
            f"Diagnóstico: IA {num(ai_fps)} fps · com codificação {num(enc_fps)} fps · gargalo: {label}.")
        box = QMessageBox(self)
        box.setWindowTitle("Diagnóstico de desempenho")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"Gargalo: {label}")
        box.setInformativeText(text)
        box.exec()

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
    def _launch_job(self, job: RenderJob, status: str) -> None:
        job.progress.connect(self._on_job_progress)
        job.completed.connect(self._on_job_finished)
        job.failed.connect(self._on_job_failed)
        # QThread's own finished() fires once run() has really returned; only then is it safe to delete.
        job.finished.connect(job.deleteLater)
        self.job = job
        self._job_t0 = time.monotonic()
        self._paused_at = None
        self._paused_total = 0.0
        self.progress_bar.setValue(0)
        self._set_status(status)
        self._update_controls()
        job.start()

    def _start_job(self, mode: str, output_path: str, settings: RenderSettings,
                   start_ms: int = 0, end_ms: int = 0) -> None:
        """Start an immediate preview job (exports go through the persistent queue)."""
        if not self.media or not self.engine:
            return
        self.job_mode = mode
        self.active_queue_id = None
        self._job_range = (start_ms, end_ms)
        job = RenderJob(self.engine, mode, self.media, settings, output_path, start_ms, end_ms, parent=self)
        status = "Preparando a pré-visualização…" if mode == "preview" else "Preparando a exportação…"
        self._launch_job(job, status)

    def _update_controls(self) -> None:
        preview_busy = self._preview_busy()
        any_busy = self.job is not None
        has_media = self.media is not None
        engine_ok = self.engine is not None
        self.sidebar_content.setEnabled(not preview_busy)
        self.timeline.setEnabled(not preview_busy)
        self.preview_slider.setEnabled(not any_busy and has_media)
        self.sample_combo.setEnabled(not any_busy)
        self.preview_btn.setEnabled(not any_busy and has_media and engine_ok)
        self.export_btn.setEnabled(not preview_busy and has_media and engine_ok)
        self.add_queue_btn.setEnabled(not preview_busy and has_media and engine_ok)
        self.diag_btn.setEnabled(not any_busy and has_media and engine_ok
                                 and self.diag_worker is None)
        self.open_btn.setEnabled(not preview_busy)
        self.progress_bar.setVisible(any_busy)
        self.pause_job_btn.setVisible(any_busy)
        self.cancel_btn.setVisible(any_busy)
        self.cancel_btn.setEnabled(any_busy)
        self.pause_job_btn.setEnabled(any_busy)
        if any_busy and self.job is not None:
            self.pause_job_btn.setText("Retomar" if self.job.is_paused else "Pausar")
        self._update_queue_buttons()

    def _elapsed_active(self) -> float:
        elapsed = time.monotonic() - self._job_t0 - self._paused_total
        if self._paused_at is not None:
            elapsed -= time.monotonic() - self._paused_at
        return max(0.0, elapsed)

    def _on_job_progress(self, pct: int, text: str) -> None:
        if self.job is not None and self.job.is_paused:
            return
        self.progress_bar.setValue(pct)
        elapsed = self._elapsed_active()
        status = f"{text} · {pct}%"
        if pct >= 4 and elapsed > 2:
            remaining = elapsed * (100 - pct) / pct
            status += f" · restam ~{format_seconds(remaining)}"
        if self.job_mode == "queue" and self.job is not None:
            job = self._queue_job(self.active_queue_id)
            if job is not None:
                job.touch(progress=pct, message=text)
                row = self.queue_rows.get(job.id)
                if row is not None:
                    row.update_from(job)
                self._save_queue_throttled()
            self._update_queue_buttons()
            self._set_status(f"{os.path.basename(job.media.path) if job else 'Job'}: {status}")
            return
        self._set_status(status)

    def _finish_job(self) -> None:
        self.job = None
        self.job_mode = None
        self.active_queue_id = None
        self._paused_at = None
        self._paused_total = 0.0
        self._update_controls()

    def _on_job_finished(self, path: str) -> None:
        if self._closing:
            return
        mode = self.job_mode
        active_id = self.active_queue_id
        settings_range = self._job_range
        job = self.job
        settings = job.settings if job is not None else self.current_settings()
        self._finish_job()
        if mode == "preview":
            if self.media is not None:
                r_in, r_out = settings_range
                if self._preview_window() == (r_in, r_out):
                    self._apply_preview(Path(path), r_in, r_out, settings, from_cache=False)
                else:
                    self._set_status("Pré-visualização pronta, mas o trecho foi alterado. Gere novamente.")
                    self.prev_pane.set_overlay("Trecho alterado", "Gere uma nova pré-visualização.", "✦", True)
            self._offer_pending_update()
            return
        item = self._queue_job(active_id)
        if item is not None:
            item.touch(status="done", progress=100, message="Concluído")
            remove_job_workdir(item.id)
            self._save_queue()
            self._set_status(f"Exportação concluída: {item.output_path}")
        self._rebuild_queue_rows()
        if self.queue_running:
            QTimer.singleShot(0, self._start_next_queue_job)
        else:
            self._offer_pending_update()

    def _on_job_failed(self, message: str) -> None:
        if self._closing:
            return
        mode = self.job_mode
        active_id = self.active_queue_id
        self._finish_job()
        if mode == "queue":
            item = self._queue_job(active_id)
            if message == "interrompido":
                if item is not None:
                    item.touch(status="paused", message="Interrompido — clique em Retomar para continuar.")
                self.queue_running = False
                self._save_queue()
                self._rebuild_queue_rows()
                self._set_status("Job interrompido. Use Retomar para continuar do último checkpoint.")
                self._offer_pending_update()
                return
            if item is not None:
                if message == "cancelado":
                    item.touch(status="cancelled", message="Cancelado", progress=0)
                    remove_job_workdir(item.id)
                    self._set_status(f"Job cancelado: {os.path.basename(item.media.path)}")
                else:
                    short = (message.strip().splitlines() or ["Erro desconhecido"])[-1]
                    item.touch(status="failed", message=short[:400])
                    remove_job_workdir(item.id)
                    self._set_status(
                        f"Job falhou: {os.path.basename(item.media.path)} — {short[:140]}")
                self._save_queue()
            self._rebuild_queue_rows()
            if self.queue_running:
                QTimer.singleShot(0, self._start_next_queue_job)
            else:
                self._offer_pending_update()
            return
        if message == "cancelado":
            self._set_status("Tarefa cancelada.")
            if mode == "preview":
                if self._preview_shown:
                    self.prev_pane.set_overlay("", visible=False)
                else:
                    self.prev_pane.set_info("")
                    self.prev_pane.set_overlay("Pré-visualização", "", "✦", True)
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

    def _toggle_active_pause(self) -> None:
        if self.job is None:
            return
        if self.job.is_paused:
            self._resume_active_job()
        else:
            self._pause_active_job()

    def _pause_active_job(self) -> None:
        if self.job is None or self.job.is_paused:
            return
        self.job.pause()
        self._paused_at = time.monotonic()
        if self.job_mode == "queue":
            self.queue_running = False
            item = self._queue_job(self.active_queue_id)
            if item is not None:
                item.touch(status="paused", message="Pausado")
                self._save_queue()
                self._rebuild_queue_rows()
                self._set_status(
                    f"Fila pausada em: {os.path.basename(item.media.path)}. Clique em Retomar fila para continuar.")
        else:
            self._set_status("Pré-visualização pausada. Clique em Retomar para continuar.")
        self.pause_job_btn.setText("Retomar")

    def _resume_active_job(self) -> None:
        if self.job is None or not self.job.is_paused:
            return
        self.job.resume()
        if self._paused_at is not None:
            self._paused_total += time.monotonic() - self._paused_at
            self._paused_at = None
        if self.job_mode == "queue":
            self.queue_running = True
            item = self._queue_job(self.active_queue_id)
            if item is not None:
                item.touch(status="running", message="Retomando…")
                self._save_queue()
                self._rebuild_queue_rows()
            self._set_status("Fila retomada.")
        else:
            self._set_status("Retomando a pré-visualização…")
        self.pause_job_btn.setText("Pausar")

    def _cancel_job(self) -> None:
        if self.job is not None:
            self.cancel_btn.setEnabled(False)
            self.pause_job_btn.setEnabled(False)
            self._set_status("Cancelando…")
            self.job.cancel()

    # ----------------------------------------------------------- queue store
    def _queue_job(self, job_id: str | None) -> QueueJob | None:
        if job_id is None:
            return None
        return next((job for job in self.queue_jobs if job.id == job_id), None)

    def _save_queue(self) -> None:
        try:
            self.queue_store.save(self.queue_jobs)
        except OSError as exc:
            self._set_status(f"Não foi possível salvar a fila: {exc}")
        self._queue_saved_at = time.monotonic()

    def _save_queue_throttled(self) -> None:
        if time.monotonic() - self._queue_saved_at >= 2.0:
            self._save_queue()

    def _load_queue(self) -> None:
        self.queue_jobs = self.queue_store.load()
        restored = [job for job in self.queue_jobs
                    if job.status == "paused" and job.message.startswith("Interrompido")]
        self._save_queue()
        self._rebuild_queue_rows()
        if restored:
            self.tabs.setCurrentIndex(QUEUE_TAB_INDEX)
            self._set_status(
                f"Fila restaurada: {len(restored)} job(s) interrompido(s). "
                "Clique em Retomar fila para continuar do último checkpoint.")

    def _rebuild_queue_rows(self) -> None:
        while self.queue_list_layout.count():
            entry = self.queue_list_layout.takeAt(0)
            widget = entry.widget()
            if widget is not None:
                # Detach now so an old row can never paint over the new row before DeferredDelete runs.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.queue_rows = {}
        for job in self.queue_jobs:
            row = QueueRow(job, self.queue_list_widget)
            row.pauseClicked.connect(self._on_queue_row_pause)
            row.resumeClicked.connect(self._on_queue_row_resume)
            row.cancelClicked.connect(self._on_queue_row_cancel)
            row.removeClicked.connect(self._remove_queue_job)
            self.queue_list_layout.addWidget(row)
            self.queue_rows[job.id] = row
        self.queue_list_layout.addStretch(1)
        has_jobs = bool(self.queue_jobs)
        self.queue_scroll.setVisible(has_jobs)
        self.queue_empty_label.setVisible(not has_jobs)
        self._update_queue_buttons()

    def _update_queue_buttons(self) -> None:
        total = len(self.queue_jobs)
        done = sum(1 for job in self.queue_jobs if job.status == "done")
        terminal = sum(1 for job in self.queue_jobs if job.status in TERMINAL_STATUSES)
        pending = any(job.status == "pending" for job in self.queue_jobs)
        paused = any(job.status == "paused" for job in self.queue_jobs)
        preview_busy = self._preview_busy()
        active_queue = self.job is not None and self.job_mode == "queue"
        active_paused = active_queue and self.job is not None and self.job.is_paused
        count_txt = f"{total} job" + ("" if total == 1 else "s")
        if done:
            count_txt += f" · {done} concluído" + ("" if done == 1 else "s")
        self.queue_count_label.setText(count_txt)
        running_now = active_queue and not active_paused
        active_progress = None
        if running_now:
            active_item = self._queue_job(self.active_queue_id)
            if active_item is not None and active_item.status == "running":
                active_progress = active_item.progress
        tab_title = f"Fila de exportação ({total})" if total else "Fila de exportação"
        if total and active_progress is not None:
            tab_title += f" · {active_progress}%"
        if self.tabs.tabText(QUEUE_TAB_INDEX) != tab_title:
            self.tabs.setTabText(QUEUE_TAB_INDEX, tab_title)
        bar = self.tabs.tabBar()
        if bool(bar.property("queueRunning")) != running_now:
            bar.setProperty("queueRunning", running_now)
            bar.style().unpolish(bar)
            bar.style().polish(bar)
            bar.update()
        engine_ok = self.engine is not None
        self.add_batch_btn.setEnabled(engine_ok and not preview_busy)
        self.queue_start_btn.setEnabled(engine_ok and self.job is None and pending)
        self.queue_pause_btn.setEnabled(active_queue and not active_paused)
        self.queue_resume_btn.setEnabled((active_queue and active_paused) or (self.job is None and paused))
        self.queue_clear_btn.setEnabled(terminal > 0)

    # -------------------------------------------------------- queue mutations
    def _new_job_id(self) -> str:
        return uuid.uuid4().hex[:10]

    def _unique_output(self, path: str) -> str:
        candidate = Path(path)
        taken = {os.path.abspath(job.output_path) for job in self.queue_jobs}
        if not candidate.exists() and os.path.abspath(candidate) not in taken:
            return str(candidate)
        for index in range(2, 1000):
            other = candidate.with_name(f"{candidate.stem}_{index}{candidate.suffix}")
            if not other.exists() and os.path.abspath(other) not in taken:
                return str(other)
        return str(candidate)

    def _enqueue_job(self, media: MediaInfo, settings: RenderSettings, output_path: str,
                     start: bool = False) -> QueueJob:
        job = QueueJob(
            id=self._new_job_id(), media=media, settings=settings,
            output_path=str(Path(output_path).resolve()),
        )
        self.queue_jobs.append(job)
        self._save_queue()
        self._rebuild_queue_rows()
        self._update_controls()
        source = os.path.basename(media.path)
        if start:
            self.queue_running = True
            self._set_status(f"{source} adicionado à fila. Iniciando…")
            QTimer.singleShot(0, self._start_next_queue_job)
        elif self.queue_running:
            self._set_status(f"{source} adicionado à fila de exportação.")
        else:
            self._set_status(
                f"Adicionado à fila: {os.path.basename(job.output_path)}. Clique em Iniciar fila para processar.")
        return job

    def _start_queue(self) -> None:
        if self.job is not None:
            return
        if not any(job.status == "pending" for job in self.queue_jobs):
            return
        if not self.engine:
            QMessageBox.warning(self, APP_NAME, "O motor Video2X não foi encontrado.")
            return
        self.queue_running = True
        self._start_next_queue_job()

    def _pause_queue(self) -> None:
        if self.job is not None and self.job_mode == "queue" and not self.job.is_paused:
            self._pause_active_job()

    def _resume_queue(self) -> None:
        if self.job is not None:
            if self.job_mode == "queue" and self.job.is_paused:
                self._resume_active_job()
            return
        changed = False
        for job in self.queue_jobs:
            if job.status == "paused":
                if not os.path.isfile(job.media.path):
                    job.touch(status="failed", message="Arquivo de origem não encontrado.")
                    remove_job_workdir(job.id)
                else:
                    job.touch(status="pending", message="Na fila")
                changed = True
        if changed:
            self.queue_running = True
            self._save_queue()
            self._rebuild_queue_rows()
            self._start_next_queue_job()

    def _clear_finished_queue(self) -> None:
        keep: list[QueueJob] = []
        for job in self.queue_jobs:
            if job.status in TERMINAL_STATUSES:
                remove_job_workdir(job.id)
            else:
                keep.append(job)
        self.queue_jobs = keep
        self._save_queue()
        self._rebuild_queue_rows()
        self._update_controls()
        self._set_status("Itens concluídos removidos da fila.")

    def _on_queue_row_pause(self, job_id: str) -> None:
        job = self._queue_job(job_id)
        if job is None:
            return
        if self.active_queue_id == job_id and self.job is not None and self.job_mode == "queue":
            self._pause_active_job()
            return
        if job.status == "pending":
            job.touch(status="paused", message="Em espera — clique em Retomar para voltar à fila")
            self._save_queue()
            self._rebuild_queue_rows()
            self._set_status(f"Job em espera: {os.path.basename(job.media.path)}.")

    def _on_queue_row_resume(self, job_id: str) -> None:
        job = self._queue_job(job_id)
        if job is None:
            return
        if self.active_queue_id == job_id and self.job is not None and self.job_mode == "queue":
            self._resume_active_job()
            return
        if job.status != "paused":
            return
        if not os.path.isfile(job.media.path):
            QMessageBox.warning(self, APP_NAME, "O arquivo de origem deste job não existe mais.")
            return
        job.touch(status="pending", message="Na fila")
        self._save_queue()
        self._rebuild_queue_rows()
        if self.job is None:
            self.queue_running = True
            self._start_next_queue_job()

    def _on_queue_row_cancel(self, job_id: str) -> None:
        job = self._queue_job(job_id)
        if job is None:
            return
        if self.active_queue_id == job_id and self.job is not None and self.job_mode == "queue":
            self._cancel_job()
            return
        if job.status in ("pending", "paused"):
            job.touch(status="cancelled", message="Cancelado", progress=0)
            remove_job_workdir(job.id)
            self._save_queue()
            self._rebuild_queue_rows()
            self._set_status(f"Job cancelado: {os.path.basename(job.media.path)}")

    def _remove_queue_job(self, job_id: str) -> None:
        job = self._queue_job(job_id)
        if job is None:
            return
        if self.active_queue_id == job_id and self.job is not None:
            return
        remove_job_workdir(job_id)
        self.queue_jobs = [item for item in self.queue_jobs if item.id != job_id]
        self._save_queue()
        self._rebuild_queue_rows()
        self._update_controls()

    def _start_next_queue_job(self) -> None:
        if self.job is not None or not self.queue_running:
            return
        if not self.engine:
            self.queue_running = False
            self._set_status("O motor Video2X não foi encontrado.")
            self._update_queue_buttons()
            return
        item = next((job for job in self.queue_jobs if job.status == "pending"), None)
        if item is None:
            self.queue_running = False
            self._update_queue_buttons()
            if any(job.status == "paused" for job in self.queue_jobs):
                self._set_status("Fila parada: há jobs pausados. Use Retomar fila.")
            else:
                self._set_status("Fila concluída.")
            self._offer_pending_update()
            return
        if not os.path.isfile(item.media.path):
            item.touch(status="failed", message="Arquivo de origem não encontrado.")
            remove_job_workdir(item.id)
            self._save_queue()
            self._rebuild_queue_rows()
            QTimer.singleShot(0, self._start_next_queue_job)
            return
        if os.path.abspath(item.output_path) == os.path.abspath(item.media.path):
            item.touch(status="failed", message="A saída não pode ser o arquivo original.")
            self._save_queue()
            self._rebuild_queue_rows()
            QTimer.singleShot(0, self._start_next_queue_job)
            return
        self.active_queue_id = item.id
        self.job_mode = "queue"
        item.touch(status="running", message="Preparando a exportação…", progress=0)
        self._save_queue()
        self._rebuild_queue_rows()
        job = RenderJob(
            self.engine, "export", item.media, item.settings, item.output_path,
            parent=self, work_dir=job_work_dir(item.id),
        )
        self._launch_job(job, f"{os.path.basename(item.media.path)}: preparando a exportação…")

    # ============================================================== export
    def _default_output_path(self, media: MediaInfo, settings: RenderSettings) -> str:
        _w, h = target_dimensions(media.width, media.height, settings.processor,
                                  settings.scale, settings.reduce_1080)
        ext = os.path.splitext(media.path)[1].lower()
        if ext not in (".mp4", ".mkv", ".mov"):
            ext = ".mp4"
        return os.path.join(os.path.dirname(media.path),
                            f"{Path(media.path).stem}_lumina_v{__version__}_{h}p{ext}")

    def _ask_export_path(self, media: MediaInfo, settings: RenderSettings,
                         title: str = "Exportar vídeo") -> str:
        path, _ = QFileDialog.getSaveFileName(
            self, title, self._default_output_path(media, settings),
            "MP4 (*.mp4);;Matroska (*.mkv)")
        if not path:
            return ""
        if not os.path.splitext(path)[1]:
            path += ".mp4"
        if os.path.abspath(path) == os.path.abspath(media.path):
            QMessageBox.warning(self, APP_NAME, "Escolha um nome diferente do arquivo original.")
            return ""
        return path

    def add_to_queue(self) -> None:
        if not self.media or not self.engine or self._preview_busy():
            return
        settings = self.current_settings()
        path = self._ask_export_path(self.media, settings, "Adicionar à fila")
        if not path:
            return
        self._enqueue_job(self.media, settings, path, start=False)
        self.tabs.setCurrentIndex(QUEUE_TAB_INDEX)

    def add_videos_to_queue(self) -> None:
        if not self.engine or self._preview_busy():
            if not self.engine:
                QMessageBox.warning(self, APP_NAME, "O motor Video2X não foi encontrado.")
            return
        start_dir = os.path.dirname(self.media.path) if self.media else str(Path.home() / "Videos")
        filters = (
            "Vídeos (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.m2ts *.MP4 *.MKV *.MOV *.AVI);;"
            "Todos os arquivos (*)"
        )
        paths, _ = QFileDialog.getOpenFileNames(self, "Adicionar vídeos à fila", start_dir, filters)
        if not paths:
            return
        settings = self.current_settings()
        added = 0
        errors: list[str] = []
        for path in paths:
            try:
                info = ffprobe_media(path)
            except MediaError as exc:
                errors.append(f"{os.path.basename(path)}: {exc}")
                continue
            out = self._default_output_path(info, settings)
            self._enqueue_job(info, settings, self._unique_output(out), start=False)
            added += 1
        if added:
            self.tabs.setCurrentIndex(QUEUE_TAB_INDEX)
            self._set_status(
                f"{added} vídeo(s) adicionado(s) à fila. Clique em Iniciar fila para processar.")
        if errors:
            QMessageBox.warning(self, "Alguns vídeos não foram adicionados", "\n".join(errors[:12]))

    def export_video(self) -> None:
        if not self.media or self._preview_busy():
            return
        if not self.engine:
            QMessageBox.warning(self, APP_NAME, "O motor Video2X não foi encontrado.")
            return
        self.controller.pause()
        settings = self.current_settings()
        path = self._ask_export_path(self.media, settings, "Exportar vídeo")
        if not path:
            return
        self._enqueue_job(self.media, settings, path, start=True)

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
        if self._pending_update is None or self.job is not None or self.queue_running:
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
        if self.job is not None and self.job_mode == "queue":
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Icon.Question)
            box.setText("Há um job da fila em andamento.")
            box.setInformativeText(
                "Pausar e sair: o job para e pode ser retomado do último checkpoint ao abrir o app.\n"
                "Cancelar job e sair: descarta o job atual; os demais continuam na fila.")
            pause_btn = box.addButton("Pausar e sair", QMessageBox.ButtonRole.AcceptRole)
            cancel_btn = box.addButton("Cancelar job e sair", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("Voltar", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(pause_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked is not pause_btn and clicked is not cancel_btn:
                event.ignore()
                return
            self._closing = True
            item = self._queue_job(self.active_queue_id)
            if clicked is pause_btn:
                self.job.interrupt()
                self.job.wait(6000)
                if item is not None:
                    item.touch(status="paused",
                               message="Interrompido ao sair — clique em Retomar para continuar.")
                self.queue_running = False
            else:
                self.job.cancel()
                self.job.wait(6000)
                if item is not None:
                    item.touch(status="cancelled", message="Cancelado ao sair", progress=0)
                    remove_job_workdir(item.id)
            self._save_queue()
            self.job = None
        elif self.job is not None:
            answer = QMessageBox.question(
                self, APP_NAME,
                "Há uma tarefa em andamento. Deseja realmente sair?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._closing = True
            self.job.cancel()
            self.job.wait(4000)
            self.job = None
        self._save_queue()
        if self._pending_update is not None:
            try:
                Path(self._pending_update[0]).unlink(missing_ok=True)
            except OSError:
                pass
        if self.diag_worker is not None:
            self.diag_worker.cancel()
            self.diag_worker.wait(4000)
            if self._diag_dialog is not None:
                self._diag_dialog.close()
            self._clear_diagnostics()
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
