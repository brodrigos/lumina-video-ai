"""Rendering engine: discovers the Video2X engine and renders previews/exports."""

from __future__ import annotations

import hashlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .media import MediaInfo, child_env, find_tool
from .models import (
    RIFE_MODEL, TARGET_FPS, fps60_active, get_model, needs_second_pass, rife_multiplier,
    target_dimensions,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FRAME_RE = re.compile(r"frame=(\d+)/(\d+)")
FPS_RE = re.compile(r"fps=([0-9]+(?:\.[0-9]+)?)")
FFPROGRESS_RE = re.compile(r"out_time_us=(\d+)")
# Approximate RIFE interpolation speed on the reference GPU (output frames per second),
# used only for the time estimate shown before a job starts.
RIFE_REFERENCE_FPS = 30.0


class CancelledError(Exception):
    pass


def app_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    path = Path(base) / "lumina-video-ai"
    path.mkdir(parents=True, exist_ok=True)
    return path


def previews_dir() -> Path:
    path = app_cache_dir() / "previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class EngineInfo:
    binary: str
    models_dir: str | None
    version: str
    gpu: str
    bundled: bool


def _engine_candidates():
    env = os.environ.get("LUMINA_ENGINE_BIN")
    if env:
        yield Path(env)
    for base in (os.environ.get("LUMINA_APPIMAGE_DIR"), os.environ.get("APPDIR")):
        if base:
            yield Path(base) / "usr/share/lumina/engine/usr/bin/video2x"
    try:
        exe = Path(sys.executable).resolve()
        for parent in list(exe.parents)[:4]:
            yield parent / "share/lumina/engine/usr/bin/video2x"
    except Exception:
        pass
    system = shutil.which("video2x")
    if system:
        yield Path(system)


def discover_engine() -> EngineInfo | None:
    """Find a usable Video2X binary (bundled inside the AppImage, or the system one)."""
    seen: set[str] = set()
    for cand in _engine_candidates():
        try:
            key = str(cand.resolve())
        except OSError:
            key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        try:
            if not cand.is_file() or not os.access(cand, os.X_OK):
                continue
        except OSError:
            continue
        try:
            proc = subprocess.run([str(cand), "--version"], capture_output=True, text=True, timeout=20,
                                  env=child_env())
        except Exception:
            continue
        version = ""
        for line in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines():
            if "version" in line.lower():
                version = line.split("version")[-1].strip()
        if not version and (proc.stdout or "").strip():
            version = proc.stdout.strip().splitlines()[-1]
        if proc.returncode != 0 and not version:
            continue
        gpu = ""
        try:
            dev = subprocess.run([str(cand), "--list-devices"], capture_output=True, text=True, timeout=25,
                                 env=child_env())
            out = (dev.stdout or "") + "\n" + (dev.stderr or "")
            match = re.search(r"^\s*0\.\s+(.+?)\s*$", out, re.M)
            if match:
                gpu = match.group(1)
        except Exception:
            pass
        models_dir = cand.parent.parent / "share" / "video2x" / "models"
        base = os.environ.get("LUMINA_APPIMAGE_DIR")
        bundled = bool(base) and str(cand).startswith(os.path.abspath(base))
        return EngineInfo(
            binary=str(cand),
            models_dir=str(models_dir) if models_dir.is_dir() else None,
            version=version or "?",
            gpu=gpu or "GPU Vulkan",
            bundled=bundled,
        )
    return None


@dataclass
class RenderSettings:
    processor: str
    model: str
    scale: int
    reduce_1080: bool
    codec: str
    preset: str
    quality: int
    realcugan_noise: int = 1
    fps60: bool = False

    def key(self) -> dict:
        return asdict(self)

    def ai_key(self) -> dict:
        """Settings that actually affect the rendered pixels (used for preview cache/invalidation)."""
        return {
            "processor": self.processor,
            "model": self.model,
            "scale": self.scale,
            "reduce_1080": self.reduce_1080,
            "realcugan_noise": self.realcugan_noise,
            "fps60": self.fps60,
        }


def preview_cache_path(media: MediaInfo, start_ms: int, end_ms: int,
                       settings: RenderSettings, engine: EngineInfo) -> Path:
    try:
        st = os.stat(media.path)
        size, mtime = st.st_size, st.st_mtime_ns
    except OSError:
        size, mtime = 0, 0
    payload = json.dumps({
        "app": "lumina-preview-v2",
        "path": media.path,
        "size": size,
        "mtime": mtime,
        "start": start_ms,
        "end": end_ms,
        "settings": settings.ai_key(),
        "engine": engine.version,
    }, sort_keys=True)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
    return previews_dir() / f"prev_{digest}.mp4"


def estimate_seconds(media: MediaInfo, settings: RenderSettings, duration_ms: int) -> float | None:
    model = get_model(settings.processor, settings.model)
    fps = model.calibrated_fps
    if not fps:
        return None
    frames = max(1.0, duration_ms / 1000.0 * media.fps)
    seconds = frames / fps + 3.0
    if fps60_active(media.fps, settings.fps60):
        seconds += frames * rife_multiplier(media.fps) / RIFE_REFERENCE_FPS
    return seconds


def _encoder_args_ffmpeg(settings: RenderSettings) -> list[str]:
    codec = settings.codec
    quality = str(int(settings.quality))
    preset = settings.preset
    if codec == "libsvtav1":
        return ["-c:v", "libsvtav1", "-crf", quality, "-preset", preset, "-pix_fmt", "yuv420p"]
    if codec in ("h264_nvenc", "hevc_nvenc"):
        return ["-c:v", codec, "-rc", "vbr", "-cq", quality, "-preset", preset,
                "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", codec, "-crf", quality, "-preset", preset, "-pix_fmt", "yuv420p"]


def _encoder_args_video2x(settings: RenderSettings) -> list[str]:
    codec = settings.codec
    quality = str(int(settings.quality))
    preset = settings.preset
    if codec in ("h264_nvenc", "hevc_nvenc"):
        return ["-c", codec, "-e", f"preset={preset}", "-e", f"cq={quality}",
                "-e", "rc=vbr", "-e", "b:v=0"]
    return ["-c", codec, "-e", f"preset={preset}", "-e", f"crf={quality}"]


def _processor_args(settings: RenderSettings, media: MediaInfo) -> list[str]:
    args = ["-p", settings.processor]
    if settings.processor == "libplacebo":
        w, h = target_dimensions(media.width, media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        return args + ["--libplacebo-shader", settings.model, "-w", str(w), "-h", str(h)]
    args += ["-s", str(settings.scale)]
    if settings.processor == "realesrgan":
        args += ["--realesrgan-model", settings.model]
    elif settings.processor == "realcugan":
        args += ["--realcugan-model", settings.model, "-n", str(settings.realcugan_noise)]
    return args


def _final_video_filter(media: MediaInfo, settings: RenderSettings, w: int, h: int) -> str:
    """FFmpeg filter for the final encode: Lanczos scale plus optional 60 fps output.

    RIFE does not emit the (mul - 1) frames interpolated after the last source frame, so the
    last frame is held for that missing time before forcing the exact 60 fps rate.
    """
    vf = f"scale={w}:{h}:flags=lanczos"
    if fps60_active(media.fps, settings.fps60):
        mul = rife_multiplier(media.fps)
        missing_s = (mul - 1) / (mul * media.fps)
        vf += f",tpad=stop_mode=clone:stop_duration={missing_s:.6f},fps={TARGET_FPS}"
    return vf


class RenderJob(QThread):
    """Runs a preview or export in a background thread and reports progress."""

    progress = Signal(int, str)
    completed = Signal(str)  # NOTE: "finished" is reserved by QThread itself
    failed = Signal(str)

    def __init__(self, engine: EngineInfo, mode: str, media: MediaInfo, settings: RenderSettings,
                 output_path: str, start_ms: int = 0, end_ms: int = 0, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.mode = mode
        self.media = media
        self.settings = settings
        self.output_path = output_path
        self.start_ms = int(start_ms)
        self.end_ms = int(end_ms)
        self._cancel = threading.Event()
        self._lines: deque[str] = deque(maxlen=30)

    def cancel(self) -> None:
        self._cancel.set()

    # ------------------------------------------------------------------
    def _emit(self, pct: float, text: str) -> None:
        self.progress.emit(max(0, min(100, int(round(pct)))), text)

    def _terminate(self, proc: subprocess.Popen) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=2)
        except Exception:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass

    def _run(self, cmd: list[str], on_line=None) -> None:
        self._lines.clear()
        env = child_env()
        if self.engine.bundled and cmd and cmd[0] == self.engine.binary and self.engine.models_dir:
            # libvideo2x resolves its models as $APPDIR/usr/share/video2x/models. Inside the AppImage the
            # engine lives under usr/share/lumina/engine, so point APPDIR to the engine root.
            env["APPDIR"] = str(Path(self.engine.models_dir).parents[3])
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=True, env=env,
            )
        except OSError as exc:
            raise RuntimeError(f"Não foi possível executar {cmd[0]}: {exc}") from exc
        fd = proc.stdout.fileno()
        buf = b""
        try:
            while True:
                if self._cancel.is_set():
                    self._terminate(proc)
                    raise CancelledError()
                ready, _, _ = select.select([fd], [], [], 0.15)
                if ready:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    buf += chunk
                    parts = re.split(rb"[\r\n]", buf)
                    buf = parts[-1]
                    for raw_line in parts[:-1]:
                        line = ANSI_RE.sub("", raw_line.decode("utf-8", "ignore")).strip()
                        if line:
                            self._lines.append(line)
                            if on_line:
                                on_line(line)
                elif proc.poll() is not None:
                    try:
                        rest = os.read(fd, 65536)
                    except OSError:
                        rest = b""
                    if rest:
                        buf += rest
                        continue
                    break
            if buf:
                for raw_line in re.split(rb"[\r\n]", buf):
                    line = ANSI_RE.sub("", raw_line.decode("utf-8", "ignore")).strip()
                    if line:
                        self._lines.append(line)
                        if on_line:
                            on_line(line)
            rc = proc.wait()
        finally:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if self._cancel.is_set():
            raise CancelledError()
        if rc != 0:
            detail = ""
            for line in reversed(list(self._lines)):
                low = line.lower()
                if any(k in low for k in ("error", "erro", "fail", "critical", "invalid", "denied", "no such", "unable")):
                    detail = line
                    break
            raise RuntimeError(detail or f"O processo falhou (código {rc}).")

    def _ffmpeg_handler(self, expected_ms: float, base: float, span: float, label: str,
                        out_fps: float = 0):
        expected_us = max(1.0, float(expected_ms) * 1000.0)
        samples: deque[tuple[float, float]] = deque()

        def handler(line: str) -> None:
            match = FFPROGRESS_RE.search(line)
            if not match:
                return
            out_us = int(match.group(1))
            done = out_us / expected_us
            text = label
            if out_fps > 0:
                now = time.monotonic()
                frames = out_us / 1_000_000.0 * out_fps
                samples.append((now, frames))
                while len(samples) > 2 and now - samples[0][0] > 3.0:
                    samples.popleft()
                fps = None
                if len(samples) >= 2:
                    dt = samples[-1][0] - samples[0][0]
                    df = samples[-1][1] - samples[0][1]
                    if dt >= 0.2 and df > 0:
                        fps = df / dt
                if fps:
                    text = f"{label} {fps:.1f}".replace(".", ",") + " fps"
            self._emit(base + span * min(1.0, done), text)

        return handler

    def _v2x_handler(self, base: float, span: float, label: str, total_hint: float = 0):
        samples: deque[tuple[float, int]] = deque()
        reported = {"fps": None}

        def handler(line: str) -> None:
            match = FRAME_RE.search(line)
            if not match:
                return
            done_frames, total_frames = int(match.group(1)), int(match.group(2))
            if total_frames <= 0:
                total_frames = int(total_hint) or 1
            now = time.monotonic()
            fps_match = FPS_RE.search(line)
            if fps_match and done_frames > 1:
                try:
                    value = float(fps_match.group(1))
                    if 0 < value < 10000:
                        reported["fps"] = value
                except ValueError:
                    pass
            samples.append((now, done_frames))
            while len(samples) > 2 and now - samples[0][0] > 5.0:
                samples.popleft()
            fps = None
            if len(samples) >= 2:
                dt = samples[-1][0] - samples[0][0]
                df = samples[-1][1] - samples[0][1]
                if dt >= 0.8 and df > 0:
                    fps = df / dt
            if not fps:
                fps = reported["fps"]
            text = f"{label} {done_frames}/{total_frames} quadros"
            if fps:
                text += " · " + f"{fps:.1f}".replace(".", ",") + " fps"
            frac = min(1.0, done_frames / total_frames)
            self._emit(base + span * frac, text)

        return handler

    def _rife_stage(self, src: Path, dst: Path, media: MediaInfo, total_frames: int,
                    base: float, span: float, preview: bool) -> None:
        """Interpolate frames with RIFE (GPU) so the output reaches at least 60 fps."""
        mul = rife_multiplier(media.fps)
        enc = ("preset=ultrafast", "crf=14") if preview else ("preset=veryfast", "crf=5")
        cmd = [
            self.engine.binary, "-i", str(src), "-o", str(dst), "-p", "rife",
            "-m", str(mul), "--rife-model", RIFE_MODEL,
            "-c", "libx264", "-e", enc[0], "-e", enc[1],
            "--pix-fmt", "yuv420p", "--no-copy-streams", "--log-level", "error",
        ]
        label = f"Interpolando para {TARGET_FPS} fps…"
        self._run(cmd, self._v2x_handler(base, span, label, total_frames * mul))
        if not dst.is_file():
            raise RuntimeError("O motor não gerou o vídeo interpolado (RIFE).")

    # ------------------------------------------------------------------
    def run(self) -> None:  # noqa: D401
        outp = Path(self.output_path)
        outp.parent.mkdir(parents=True, exist_ok=True)
        work = outp.with_name(outp.stem + ".part" + (outp.suffix or ".mp4"))
        tmpdir = app_cache_dir() / "tmp" / uuid.uuid4().hex[:12]
        tmpdir.mkdir(parents=True, exist_ok=True)
        try:
            if work.exists():
                work.unlink()
            if self.mode == "preview":
                self._render_preview(tmpdir, work)
            else:
                self._render_export(tmpdir, work)
            if not work.is_file() or work.stat().st_size == 0:
                raise RuntimeError("O arquivo de saída não foi gerado.")
            os.replace(work, outp)
            self.completed.emit(str(outp))
        except CancelledError:
            try:
                work.unlink()
            except OSError:
                pass
            self.failed.emit("cancelado")
        except Exception as exc:
            try:
                work.unlink()
            except OSError:
                pass
            detail = str(exc)
            tail = [ln for ln in list(self._lines)[-5:] if ln]
            if tail and tail[-1] not in detail:
                detail += "\n" + "\n".join(tail)
            self.failed.emit(detail)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    def _render_preview(self, tmpdir: Path, work: Path) -> None:
        ffmpeg = find_tool("ffmpeg")
        settings, media = self.settings, self.media
        start = max(0, min(self.start_ms, media.duration_ms - 100))
        end = max(start + 100, min(self.end_ms, media.duration_ms))
        dur_ms = end - start

        snippet = tmpdir / "snippet.mkv"
        self._emit(1, "Recortando o trecho…")
        cut = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{start / 1000:.3f}", "-i", media.path, "-t", f"{dur_ms / 1000:.3f}",
            "-map", "0:v:0", "-an", "-sn", "-dn",
            "-c:v", "ffv1", "-level", "3", "-threads", "0",
            "-progress", "pipe:1", "-nostats", str(snippet),
        ]
        self._run(cut, self._ffmpeg_handler(dur_ms, 1, 5, "Recortando o trecho…"))
        if not snippet.is_file():
            raise RuntimeError("Falha ao recortar o trecho do vídeo.")

        interp = fps60_active(media.fps, settings.fps60)
        second = needs_second_pass(settings.processor, settings.reduce_1080) or interp
        v2x_out = (tmpdir / "mid.mp4") if second else work
        self._emit(6, "Carregando o modelo de IA…")
        v2x_cmd = [self.engine.binary, "-i", str(snippet), "-o", str(v2x_out)]
        v2x_cmd += _processor_args(settings, media)
        v2x_cmd += ["-c", "libx264", "-e", "preset=ultrafast", "-e", "crf=14",
                    "--pix-fmt", "yuv420p", "--no-copy-streams", "--log-level", "error"]
        if interp:
            # B-frames delay frames in the decoded stream; RIFE must see every source frame.
            v2x_cmd += ["--max-b-frames", "0"]
        ai_span = 62 if interp else (89 if second else 94)
        total_frames = max(1, int(round(dur_ms / 1000.0 * media.fps)))
        self._run(v2x_cmd, self._v2x_handler(6, ai_span, "Pré-visualizando…", total_frames))
        if not v2x_out.is_file():
            raise RuntimeError("O motor não gerou a pré-visualização.")

        if second:
            final_src = v2x_out
            if interp:
                mid60 = tmpdir / "mid60.mp4"
                self._rife_stage(v2x_out, mid60, media, total_frames, 6 + ai_span, 24, preview=True)
                final_src = mid60
            w, h = target_dimensions(media.width, media.height, settings.processor,
                                     settings.scale, settings.reduce_1080)
            self._emit(95, "Redimensionando para a resolução final…")
            fin = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-i", str(final_src), "-vf", _final_video_filter(media, settings, w, h),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", "-an",
                "-stats_period", "0.25", "-progress", "pipe:1", "-nostats", str(work),
            ]
            out_fps = float(TARGET_FPS) if interp else media.fps
            self._run(fin, self._ffmpeg_handler(dur_ms, 95, 5, "Finalizando a pré-visualização…", out_fps))

    def _render_export(self, tmpdir: Path, work: Path) -> None:
        ffmpeg = find_tool("ffmpeg")
        settings, media = self.settings, self.media
        interp = fps60_active(media.fps, settings.fps60)
        second = needs_second_pass(settings.processor, settings.reduce_1080) or interp
        total_frames = max(1, int(round(media.duration_ms / 1000.0 * media.fps)))

        if not second:
            self._emit(1, "Carregando o modelo de IA…")
            cmd = [self.engine.binary, "-i", media.path, "-o", str(work)]
            cmd += _processor_args(settings, media)
            cmd += _encoder_args_video2x(settings)
            cmd += ["--pix-fmt", "yuv420p", "--log-level", "error"]
            self._run(cmd, self._v2x_handler(1, 99, "Exportando…", total_frames))
            if not work.is_file():
                raise RuntimeError("O motor não gerou o arquivo final.")
            return

        mid = tmpdir / "mid.mp4"
        self._emit(1, "Carregando o modelo de IA…")
        v2x_cmd = [self.engine.binary, "-i", media.path, "-o", str(mid)]
        v2x_cmd += _processor_args(settings, media)
        v2x_cmd += ["-c", "libx264", "-e", "preset=veryfast", "-e", "crf=5",
                    "--pix-fmt", "yuv420p", "--no-copy-streams", "--log-level", "error"]
        if interp:
            # B-frames delay frames in the decoded stream; RIFE must see every source frame.
            v2x_cmd += ["--max-b-frames", "0"]
        ai_span = 69 if interp else 90
        self._run(v2x_cmd, self._v2x_handler(1, ai_span, "Ampliando com IA…", total_frames))
        if not mid.is_file():
            raise RuntimeError("O motor não gerou o vídeo intermediário.")

        final_src = mid
        if interp:
            mid60 = tmpdir / "mid60.mp4"
            self._rife_stage(mid, mid60, media, total_frames, 1 + ai_span, 19, preview=False)
            final_src = mid60

        w, h = target_dimensions(media.width, media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        self._emit(92, "Codificando na resolução final…")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-i", str(final_src), "-i", media.path,
            "-map", "0:v:0", "-map", "1:a?",
            "-vf", _final_video_filter(media, settings, w, h),
        ]
        cmd += _encoder_args_ffmpeg(settings)
        cmd += ["-c:a", "copy"]
        if work.suffix.lower() == ".mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += ["-stats_period", "0.25", "-progress", "pipe:1", "-nostats", str(work)]
        out_fps = float(TARGET_FPS) if interp else media.fps
        self._run(cmd, self._ffmpeg_handler(media.duration_ms, 92, 8, "Codificando na resolução final…", out_fps))
        if not work.is_file():
            raise RuntimeError("O FFmpeg não gerou o arquivo final.")
