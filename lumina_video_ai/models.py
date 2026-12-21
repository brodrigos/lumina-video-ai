"""AI engine catalog (processors, models) and resolution helpers."""

from __future__ import annotations

import math
from dataclasses import dataclass

TARGET_FPS = 60
RIFE_MODEL = "rife-v4.6"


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
                key="realesrgan-plus-anime",
                label="Plus Anime (anime, 4x)",
                scales=(4,),
                note="Para anime e desenho animado.",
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
                note="Anime; preserva a textura/ruído original.",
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
                key="anime4k-v4-b+b",
                label="Anime4K B+B",
                scales=(2, 3, 4),
                note="Muito rápido; suaviza e reforça bordas.",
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

REALCUGAN_NOISE_LEVELS: tuple[tuple[int, str], ...] = (
    (-1, "Sem redução de ruído"),
    (0, "Conservadora"),
    (1, "Leve"),
    (2, "Média"),
    (3, "Forte"),
)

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
