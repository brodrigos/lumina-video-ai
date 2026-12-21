"""FFmpeg/ffprobe helpers, media probing and encoder detection."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

from .models import CODECS, CodecSpec


class MediaError(Exception):
    pass


@dataclass
class MediaInfo:
    path: str
    width: int
    height: int
    fps: float
    duration_ms: int
    video_codec: str
    pix_fmt: str
    has_audio: bool
    audio_codec: str
    nb_frames: int | None
    size_bytes: int


def find_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise MediaError(f"'{name}' não foi encontrado. Instale o FFmpeg no sistema.")
    return path


def child_env() -> dict[str, str]:
    """Environment for external programs (ffmpeg, ffprobe, video2x, xdg-open, desktop apps).

    PyInstaller points LD_LIBRARY_PATH to its bundled libraries (FFmpeg from Qt Multimedia,
    libstdc++ and others). System programs then load those mismatched libraries and fail with
    symbol errors. Restore the original value saved by PyInstaller (LD_LIBRARY_PATH_ORIG) and
    drop bundled _internal entries (this also covers a restart launched by an older AppImage
    process). Outside the frozen app the environment is returned unchanged.
    """
    env = dict(os.environ)
    orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig is not None:
        base = orig
    elif getattr(sys, "frozen", False):
        base = env.get("LD_LIBRARY_PATH", "")
    else:
        return env
    parts = [p for p in base.split(":") if p and not p.rstrip("/").endswith("_internal")]
    if parts:
        env["LD_LIBRARY_PATH"] = ":".join(parts)
    else:
        env.pop("LD_LIBRARY_PATH", None)
    return env


def launch_detached(program: str, *args: str) -> bool:
    """Start a program detached from this app, with a clean environment."""
    try:
        subprocess.Popen(
            [program, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, env=child_env(),
        )
        return True
    except Exception:
        return False


def open_external(target: str) -> bool:
    """Open a URL or local path with the desktop's default handler (clean environment)."""
    return launch_detached("xdg-open", target)


def _parse_rate(rate: str | None) -> float:
    if not rate:
        return 0.0
    try:
        num, den = rate.split("/")
        den_f = float(den)
        return float(num) / den_f if den_f else 0.0
    except Exception:
        try:
            return float(rate)
        except Exception:
            return 0.0


def ffprobe_media(path: str) -> MediaInfo:
    try:
        ffprobe = find_tool("ffprobe")
    except MediaError:
        raise
    cmd = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", path,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=child_env())
    except Exception as exc:
        raise MediaError(f"Não foi possível ler o vídeo: {exc}") from exc
    if res.returncode != 0:
        detail = (res.stderr or "").strip().splitlines()
        raise MediaError("Arquivo inválido ou ilegível" + (f": {detail[-1]}" if detail else ""))
    try:
        data = json.loads(res.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("Resposta inválida do ffprobe") from exc

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    vstream = None
    for st in streams:
        if st.get("codec_type") == "video" and not (st.get("disposition") or {}).get("attached_pic"):
            vstream = st
            break
    if vstream is None:
        raise MediaError("O arquivo não tem uma faixa de vídeo.")
    astream = next((st for st in streams if st.get("codec_type") == "audio"), None)

    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise MediaError("Não foi possível obter a resolução do vídeo.")

    fps = _parse_rate(vstream.get("avg_frame_rate")) or _parse_rate(vstream.get("r_frame_rate")) or 25.0

    duration = 0.0
    for candidate in (fmt.get("duration"), vstream.get("duration")):
        try:
            if candidate is not None and float(candidate) > 0:
                duration = float(candidate)
                break
        except (TypeError, ValueError):
            continue
    nb_frames = None
    try:
        if vstream.get("nb_frames"):
            nb_frames = int(vstream["nb_frames"])
    except (TypeError, ValueError):
        nb_frames = None
    if duration <= 0 and nb_frames and fps > 0:
        duration = nb_frames / fps
    duration_ms = int(round(duration * 1000))
    if duration_ms <= 0:
        raise MediaError("Não foi possível obter a duração do vídeo.")

    try:
        size_bytes = os.path.getsize(path)
    except OSError:
        size_bytes = 0

    return MediaInfo(
        path=path,
        width=width,
        height=height,
        fps=fps,
        duration_ms=duration_ms,
        video_codec=str(vstream.get("codec_name") or "?"),
        pix_fmt=str(vstream.get("pix_fmt") or "yuv420p"),
        has_audio=astream is not None,
        audio_codec=str((astream or {}).get("codec_name") or ""),
        nb_frames=nb_frames,
        size_bytes=size_bytes,
    )


_cached_codecs: list[CodecSpec] | None = None


def detect_codecs() -> list[CodecSpec]:
    """Return the codecs usable on this machine (checks ffmpeg and NVENC availability)."""
    global _cached_codecs
    if _cached_codecs is not None:
        return _cached_codecs
    try:
        ffmpeg = find_tool("ffmpeg")
    except MediaError:
        _cached_codecs = [CODECS[0]]
        return _cached_codecs
    try:
        res = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20,
                             env=child_env())
        listing = res.stdout or ""
    except Exception:
        listing = ""
    usable: list[CodecSpec] = []
    for codec in CODECS:
        if codec.key not in listing:
            continue
        if codec.kind == "nvenc":
            try:
                probe = subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                     "-i", "color=c=black:s=320x240:d=0.2:r=25", "-c:v", codec.key,
                     "-preset", codec.presets[0], "-f", "null", "-"],
                    capture_output=True, timeout=25, env=child_env(),
                )
                if probe.returncode != 0:
                    continue
            except Exception:
                continue
        usable.append(codec)
    if not usable:
        usable = [CODECS[0]]
    _cached_codecs = usable
    return _cached_codecs


def format_clock(ms: int) -> str:
    """HH:MM:SS (or MM:SS when under one hour)."""
    ms = max(0, int(ms))
    total_s = ms // 1000
    h, rem = divmod(total_s, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_seconds(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        return f"{seconds / 60:.1f} min".replace(".", ",")
    return f"{seconds / 3600:.1f} h".replace(".", ",")


def format_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} GB"
