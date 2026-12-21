"""AI engine catalog (processors, models), model parameters and resolution helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass

TARGET_FPS = 60
RIFE_MODEL = "rife-v4.6"

# Defaults matching the Video2X 6.4.0 command line.
REALCUGAN_DEFAULT_THREADS = 1
REALCUGAN_DEFAULT_SYNCGAP = 3
RIFE_DEFAULT_SCENE_THRESH = 100


@dataclass(frozen=True)
class ModelSpec:
    key: str
    label: str
    scales: tuple[int, ...]
    note: str = ""
    speed_hint: str = ""
    # Speed measured on this project's reference machine (RTX 3070 Ti, 480x360 input).
    calibrated_fps: float | None = None


@dataclass(frozen=True)
class ProcessorSpec:
    key: str
    label: str
    tagline: str
    models: tuple[ModelSpec, ...]


@dataclass(frozen=True)
class CodecSpec:
    key: str
    label: str
    kind: str  # "cpu" | "nvenc"
    presets: tuple[str, ...]
    default_preset: str
    default_crf: int
    note: str = ""


PROCESSORS: tuple[ProcessorSpec, ...] = (
    ProcessorSpec(
        key="realesrgan",
        label="Real-ESRGAN",
        tagline="IA no Vulkan — melhor qualidade",
        models=(
            ModelSpec(
                key="realesrgan-plus",
                label="Plus — Live-action (alta qualidade)",
                scales=(4,),
                note="Para filmes, séries e cenas reais. Só funciona em 4x.",
                speed_hint="≈ 1,7 fps (480×360)",
                calibrated_fps=1.7,
            ),
            ModelSpec(
                key="realesr-generalv3",
                label="General v3 — Live-action (rápido)",
                scales=(4,),
                note="Para filmes e séries. Modelo leve: bem mais rápido que o Plus, com menos recuperação de detalhe. Só funciona em 4x.",
                speed_hint="≈ 3–8× mais rápido que o Plus (estimado)",
            ),
            ModelSpec(
                key="realesr-openproteus",
                label="OpenProteus — Live-action (2×, muito rápido)",
                scales=(2,),
                note="Para filmes e séries em HD limpo. Modelo compacto: muito rápido, mas só amplia 2×. Para chegar a 1080p a partir de fontes menores, use “Reduzir para 1080p”.",
                speed_hint="≈ 10–15× mais rápido que o Plus (estimado)",
            ),
            ModelSpec(
                key="realesrgan-plus-anime",
                label="Plus Anime (anime, 4x)",
                scales=(4,),
                note="Para anime e desenho animado. Só funciona em 4x.",
                speed_hint="moderado",
            ),
            ModelSpec(
                key="realesr-animevideov3",
                label="Anime Video v3 (muito rápido)",
                scales=(2, 3, 4),
                note="Modelo leve, ótimo para anime e para testar rápido.",
                speed_hint="≈ 25 fps (480×360)",
                calibrated_fps=25.0,
            ),
        ),
    ),
    ProcessorSpec(
        key="realcugan",
        label="Real-CUGAN",
        tagline="IA no Vulkan — para anime",
        models=(
            ModelSpec(
                key="models-se",
                label="SE — Anime (2x/3x/4x)",
                scales=(2, 3, 4),
                note="Anime; melhor qualidade do Real-CUGAN.",
                speed_hint="rápido",
            ),
            ModelSpec(
                key="models-pro",
                label="Pro — Anime (2x/3x)",
                scales=(2, 3),
                note="Anime; equilíbrio entre qualidade e velocidade.",
                speed_hint="rápido",
            ),
            ModelSpec(
                key="models-nose",
                label="No-Denoise — Anime (2x)",
                scales=(2,),
                note="Anime; preserva a textura/ruído original. Só 2x e sem redução de ruído.",
                speed_hint="rápido",
            ),
        ),
    ),
    ProcessorSpec(
        key="libplacebo",
        label="Anime4K v4 (libplacebo)",
        tagline="Shader em tempo real — o mais rápido",
        models=(
            ModelSpec(
                key="anime4k-v4-a",
                label="Anime4K A",
                scales=(2, 3, 4),
                note="Muito rápido; bom para anime e para pré-visualizar.",
                speed_hint="≈ 14–17 fps (480×360)",
                calibrated_fps=14.0,
            ),
            ModelSpec(
                key="anime4k-v4-a+a",
                label="Anime4K A+A",
                scales=(2, 3, 4),
                note="Muito rápido; contorno mais forte.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
            ModelSpec(
                key="anime4k-v4-b",
                label="Anime4K B",
                scales=(2, 3, 4),
                note="Muito rápido; suaviza linhas e reduz serrilhado.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
            ModelSpec(
                key="anime4k-v4-b+b",
                label="Anime4K B+B",
                scales=(2, 3, 4),
                note="Muito rápido; suaviza e reforça bordas.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
            ModelSpec(
                key="anime4k-v4-c",
                label="Anime4K C",
                scales=(2, 3, 4),
                note="Muito rápido; realça detalhes finos e texturas.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
            ModelSpec(
                key="anime4k-v4-c+a",
                label="Anime4K C+A",
                scales=(2, 3, 4),
                note="Muito rápido; combinação de contorno e detalhe.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
            ModelSpec(
                key="anime4k-v4.1-gan",
                label="Anime4K 4.1 GAN",
                scales=(2, 3, 4),
                note="Muito rápido; redução de ruído mais suave.",
                speed_hint="≈ 12 fps (480×360)",
                calibrated_fps=12.0,
            ),
        ),
    ),
)

# Real-CUGAN noise levels accepted by the Video2X 6.4.0 command line (0..3).
# -1 (conservative) exists in the model folder, but Video2X 6.4.0 rejects it on
# the command line, so it is not offered.
REALCUGAN_NOISE_LABELS: dict[int, str] = {
    0: "Sem redução de ruído",
    1: "Leve (1x)",
    2: "Média (2x)",
    3: "Forte (3x)",
}

REALCUGAN_NOISE_TIPS: dict[int, str] = {
    0: "Usa o modelo no-denoise: preserva grão, textura e traços originais. "
       "Funciona em qualquer modelo e escala do Real-CUGAN.",
    1: "Usa o modelo denoise1x: remove pouco ruído. Só existe no modelo SE em 2×.",
    2: "Usa o modelo denoise2x: remove ruído moderado. Só existe no modelo SE em 2×.",
    3: "Usa o modelo denoise3x: remove mais ruído, mas pode suavizar detalhes finos. "
       "Disponível em SE (2×/3×/4×) e Pro (2×/3×).",
}

REALCUGAN_SYNCGAPS: tuple[tuple[int, str, str], ...] = (
    (0, "0 — Sem sincronização",
     "Processa cada quadro sem esperar os quadros seguintes. É o mais rápido e o único modo do No-Denoise."),
    (1, "1 — Sincronização precisa",
     "Espera os quadros vizinhos antes de gerar a saída. Reduz cintilação, com mais uso de memória."),
    (2, "2 — Sincronização aproximada",
     "Meio-termo entre velocidade e estabilidade entre quadros."),
    (3, "3 — Sincronização mínima (padrão)",
     "Pouca espera entre quadros: rápido, mas pode mostrar pequena cintilação em cenas com movimento."),
)

RIFE_MODELS: tuple[tuple[str, str, str], ...] = (
    ("rife-v4.6", "RIFE v4.6 (recomendado)",
     "Modelo incluído no AppImage. Bom equilíbrio entre qualidade e velocidade para 60 fps."),
    ("rife-v4.25", "RIFE v4.25",
     "Modelo mais novo incluído no AppImage. Pode gerar quadros mais limpos em movimento rápido."),
    ("rife-v4.26", "RIFE v4.26",
     "Versão mais recente incluída no AppImage. Compare em um trecho curto antes de exportar."),
)


def get_processor(key: str) -> ProcessorSpec:
    for proc in PROCESSORS:
        if proc.key == key:
            return proc
    return PROCESSORS[0]


def get_model(processor_key: str, model_key: str) -> ModelSpec:
    proc = get_processor(processor_key)
    for model in proc.models:
        if model.key == model_key:
            return model
    return proc.models[0]


def realcugan_noise_levels(model_key: str, scale: int) -> tuple[int, ...]:
    """Noise levels that have bundled model files for this Real-CUGAN model and scale."""
    if model_key == "models-nose":
        return (0,)
    if model_key == "models-se" and int(scale) == 2:
        return (0, 1, 2, 3)
    return (0, 3)


def model_param_summary(processor_key: str, model_key: str) -> str:
    """Short description of the Video2X parameters available for this model."""
    if processor_key == "realesrgan":
        model = get_model(processor_key, model_key)
        scales = "/".join(f"{s}×" for s in model.scales)
        aliases = {
            "realesr-generalv3": ("realesrgan-plus",
                                 " (os arquivos do General v3 são carregados no lugar do Plus, "
                                 "por limitação do Video2X 6.4.0)"),
            "realesr-openproteus": ("realesr-animevideov3",
                                   " (os arquivos do OpenProteus são carregados no lugar do Anime Video v3 2×, "
                                   "por limitação do Video2X 6.4.0)"),
        }
        name, extra = aliases.get(model.key, (model.key, ""))
        return (
            f"Parâmetros Video2X: --realesrgan-model {name}{extra} e escala {scales}. "
            "Não há ajuste de ruído nem de shader neste modelo."
        )
    if processor_key == "realcugan":
        return (
            "Parâmetros Video2X: --realcugan-model, escala, nível de ruído (-n), "
            "--realcugan-threads e --realcugan-syncgap. As opções de ruído mudam com o modelo e a escala."
        )
    if processor_key == "libplacebo":
        return (
            "Parâmetros Video2X: --libplacebo-shader e largura/altura de saída (-w/-h). "
            "A escala ou a redução para 1080p define o tamanho final."
        )
    return ""


CODECS: tuple[CodecSpec, ...] = (
    CodecSpec(
        key="libx264",
        label="H.264 (x264) — compatível",
        kind="cpu",
        presets=("ultrafast", "veryfast", "fast", "medium", "slow", "veryslow"),
        default_preset="medium",
        default_crf=18,
        note="Toca em qualquer aparelho.",
    ),
    CodecSpec(
        key="libx265",
        label="H.265 (x265) — arquivo menor",
        kind="cpu",
        presets=("ultrafast", "veryfast", "fast", "medium", "slow", "veryslow"),
        default_preset="medium",
        default_crf=20,
        note="Boa compressão; mais lento que o H.264.",
    ),
    CodecSpec(
        key="libsvtav1",
        label="AV1 (SVT-AV1) — melhor compressão",
        kind="cpu",
        presets=("4", "6", "8", "10", "12"),
        default_preset="8",
        default_crf=26,
        note="Preset 4 = mais lento/qualidade; 12 = mais rápido.",
    ),
    CodecSpec(
        key="h264_nvenc",
        label="H.264 (NVENC — GPU NVIDIA)",
        kind="nvenc",
        presets=("p1", "p3", "p5", "p7"),
        default_preset="p5",
        default_crf=21,
        note="Codificação na GPU NVIDIA (rápida).",
    ),
    CodecSpec(
        key="hevc_nvenc",
        label="H.265 (NVENC — GPU NVIDIA)",
        kind="nvenc",
        presets=("p1", "p3", "p5", "p7"),
        default_preset="p5",
        default_crf=23,
        note="Codificação na GPU NVIDIA (rápida).",
    ),
)


def get_codec(key: str) -> CodecSpec:
    for codec in CODECS:
        if codec.key == key:
            return codec
    return CODECS[0]


def even_round(value: float) -> int:
    return max(2, int(round(value / 2.0)) * 2)


def target_dimensions(src_w: int, src_h: int, processor: str, scale: int, reduce_1080: bool) -> tuple[int, int]:
    """Final output dimensions for the selected settings."""
    if reduce_1080:
        return even_round(src_w * 1080.0 / src_h), 1080
    return even_round(src_w * scale), even_round(src_h * scale)


def needs_second_pass(processor: str, reduce_1080: bool) -> bool:
    """True when Video2X cannot output the final size directly and ffmpeg must finish it."""
    if processor == "libplacebo":
        return False
    return bool(reduce_1080)


def fps60_active(src_fps: float, fps60: bool) -> bool:
    """True when the 60 fps output option should interpolate this source."""
    return bool(fps60) and src_fps < TARGET_FPS - 0.5


def rife_multiplier(src_fps: float) -> int:
    """Smallest integer frame-rate multiplier that reaches at least 60 fps."""
    if src_fps <= 0:
        return 2
    return max(2, int(math.ceil(TARGET_FPS / src_fps - 0.02)))
