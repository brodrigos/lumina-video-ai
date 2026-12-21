"""Rendering engine: discovers the Video2X engine and renders previews/exports."""

from __future__ import annotations

import hashlib
import json
import math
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
    RIFE_DEFAULT_SCENE_THRESH, RIFE_MODEL, TARGET_FPS, REALCUGAN_DEFAULT_SYNCGAP,
    REALCUGAN_DEFAULT_THREADS, fps60_active, get_codec, get_model, needs_second_pass,
    rife_multiplier, target_dimensions,
)

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FRAME_RE = re.compile(r"frame=(\d+)/(\d+)")
FPS_RE = re.compile(r"fps=([0-9]+(?:\.[0-9]+)?)")
FFPROGRESS_RE = re.compile(r"out_time_us=(\d+)")
AVG_FPS_RE = re.compile(r"Average processing speed:\s*([0-9]+(?:\.[0-9]+)?)\s*FPS", re.I)
TOTAL_FRAMES_RE = re.compile(r"Total frames processed:\s*(\d+)", re.I)
# Approximate RIFE interpolation speed on the reference GPU (output frames per second),
# used only for the time estimate shown before a job starts.
RIFE_REFERENCE_FPS = 30.0
# Export jobs with a second pass split the AI stage into chunks of this length.
# Each finished chunk is checkpointed, so pausing or an interruption only redoes
# the current chunk (at most this many seconds of work).
RESUME_CHUNK_SECONDS = 30


class JobCancelled(Exception):
    pass


class JobInterrupted(Exception):
    """Raised when the app asks a job to stop so it can be resumed later."""
    pass


def _clean_line(raw: bytes) -> str:
    return ANSI_RE.sub("", raw.decode("utf-8", "ignore")).strip()


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _proc_starttime(pid: int) -> str | None:
    """Linux process start time (clock ticks), used to detect a stale active child."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="ignore")
        tail = raw[raw.rfind(")") + 2:].split()
        return tail[19] if len(tail) > 19 else None
    except (OSError, ValueError, IndexError):
        return None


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
    realcugan_noise: int = 0
    fps60: bool = False
    realcugan_threads: int = REALCUGAN_DEFAULT_THREADS
    realcugan_syncgap: int = REALCUGAN_DEFAULT_SYNCGAP
    rife_model: str = RIFE_MODEL
    rife_uhd: bool = False
    rife_scene_thresh: int = RIFE_DEFAULT_SCENE_THRESH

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
            "realcugan_threads": self.realcugan_threads,
            "realcugan_syncgap": self.realcugan_syncgap,
            "fps60": self.fps60,
            "rife_model": self.rife_model,
            "rife_uhd": self.rife_uhd,
            "rife_scene_thresh": self.rife_scene_thresh,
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


# Models bundled under their own names, mapped to the Video2X 6.4.0 name that loads them:
# model key -> (Video2X model name, scale, bundled file stem, display name)
_MODEL_ALIASES = {
    "realesr-generalv3": ("realesrgan-plus", 4, "realesr-generalv3-x4", "General v3"),
    "realesr-openproteus": ("realesr-animevideov3", 2, "realesr-openproteus-x2", "OpenProteus"),
}


def model_alias_workdir(engine: EngineInfo, model_key: str) -> Path:
    """Directory that exposes a bundled model under a Real-ESRGAN name accepted by Video2X 6.4.0.

    Video2X 6.4.0 accepts only fixed Real-ESRGAN model names, but it loads model files from
    the current directory first. Symlinks in this folder map its accepted names to the
    model files bundled with the engine (General v3, OpenProteus).
    """
    alias, scale, stem, label = _MODEL_ALIASES[model_key]
    if not engine.models_dir:
        raise RuntimeError(f"O motor Video2X não tem a pasta de modelos necessária para o {label}.")
    source = Path(engine.models_dir) / "realesrgan"
    param = source / f"{stem}.param"
    weights = source / f"{stem}.bin"
    if not (param.is_file() and weights.is_file()):
        raise RuntimeError(f"Os arquivos do modelo {label} não estão instalados neste motor Video2X.")
    links = app_cache_dir() / "aliases" / "models" / "realesrgan"
    links.mkdir(parents=True, exist_ok=True)
    for src, name in ((param, f"{alias}-x{scale}.param"), (weights, f"{alias}-x{scale}.bin")):
        dest = links / name
        try:
            if dest.is_symlink() and dest.resolve() == src.resolve():
                continue
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            dest.symlink_to(src)
        except OSError:
            shutil.copy2(src, dest)
    return links.parents[1]


def _processor_args(settings: RenderSettings, media: MediaInfo) -> list[str]:
    args = ["-p", settings.processor]
    if settings.processor == "libplacebo":
        w, h = target_dimensions(media.width, media.height, settings.processor,
                                 settings.scale, settings.reduce_1080)
        return args + ["--libplacebo-shader", settings.model, "-w", str(w), "-h", str(h)]
    args += ["-s", str(settings.scale)]
    if settings.processor == "realesrgan":
        alias = _MODEL_ALIASES.get(settings.model)
        args += ["--realesrgan-model", alias[0] if alias else settings.model]
    elif settings.processor == "realcugan":
        args += [
            "--realcugan-model", settings.model,
            "-n", str(settings.realcugan_noise),
            "--realcugan-threads", str(max(1, int(settings.realcugan_threads))),
            "--realcugan-syncgap", str(max(0, min(3, int(settings.realcugan_syncgap)))),
        ]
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
    pausedState = Signal(bool)

    def __init__(self, engine: EngineInfo, mode: str, media: MediaInfo, settings: RenderSettings,
                 output_path: str, start_ms: int = 0, end_ms: int = 0, parent=None,
                 work_dir: str | Path | None = None):
        super().__init__(parent)
        self.engine = engine
        self.mode = mode
        self.media = media
        self.settings = settings
        self.output_path = output_path
        self.start_ms = int(start_ms)
        self.end_ms = int(end_ms)
        self.work_dir = Path(work_dir) if work_dir else None
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._interrupt = threading.Event()
        self._lines: deque[str] = deque(maxlen=30)

    @property
    def is_paused(self) -> bool:
        return self._pause.is_set()

    def pause(self) -> None:
        """Freeze the running child process (SIGSTOP). Progress and outputs stay intact."""
        self._pause.set()

    def resume(self) -> None:
        """Thaw a paused child process (SIGCONT)."""
        self._pause.clear()

    def cancel(self) -> None:
        """Cancel the job and discard its checkpoint work folder."""
        self._cancel.set()

    def interrupt(self) -> None:
        """Stop the job for app exit but keep the checkpoint so it can be resumed later."""
        self._interrupt.set()

    # ------------------------------------------------------------------
    def _emit(self, pct: float, text: str) -> None:
        if self._pause.is_set():
            # Keep the UI frozen while paused; the next real progress line updates it after resume.
            return
        self.progress.emit(max(0, min(100, int(round(pct)))), text)

    def _signal_group(self, proc: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except Exception:
            try:
                proc.send_signal(sig)
            except Exception:
                pass

    def _terminate(self, proc: subprocess.Popen) -> None:
        # A stopped process (SIGSTOP) needs SIGCONT before it can handle SIGTERM.
        self._signal_group(proc, signal.SIGCONT)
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

    def _check_stop(self) -> None:
        if self._cancel.is_set():
            raise JobCancelled()
        if self._interrupt.is_set():
            raise JobInterrupted()

    def _failure_detail(self, exc: Exception) -> str:
        detail = str(exc)
        tail = [ln for ln in list(self._lines)[-5:] if ln]
        if tail and tail[-1] not in detail:
            detail += "\n" + "\n".join(tail)
        return detail

    def _wait_if_paused(self) -> None:
        """Hold between stages while paused (no child process is running yet)."""
        announced = False
        while self._pause.is_set():
            self._check_stop()
            if not announced:
                announced = True
                self.pausedState.emit(True)
            time.sleep(0.08)
        if announced:
            self.pausedState.emit(False)
        self._check_stop()

    def _run(self, cmd: list[str], on_line=None) -> None:
        self._lines.clear()
        self._wait_if_paused()
        env = child_env()
        if self.engine.bundled and cmd and cmd[0] == self.engine.binary and self.engine.models_dir:
            # libvideo2x resolves its models as $APPDIR/usr/share/video2x/models. Inside the AppImage the
            # engine lives under usr/share/lumina/engine, so point APPDIR to the engine root.
            env["APPDIR"] = str(Path(self.engine.models_dir).parents[3])
        cwd = None
        if (cmd and cmd[0] == self.engine.binary and self.settings.processor == "realesrgan"
                and self.settings.model in _MODEL_ALIASES):
            cwd = str(model_alias_workdir(self.engine, self.settings.model))
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=True, env=env, cwd=cwd,
            )
        except OSError as exc:
            raise RuntimeError(f"Não foi possível executar {cmd[0]}: {exc}") from exc
        self._write_active_pid(proc)
        fd = proc.stdout.fileno()
        buf = b""
        stopped = False
        try:
            while True:
                if self._cancel.is_set() or self._interrupt.is_set():
                    self._terminate(proc)
                    self._check_stop()
                if self._pause.is_set():
                    self._signal_group(proc, signal.SIGSTOP)
                    stopped = True
                    self.pausedState.emit(True)
                    while (self._pause.is_set() and not self._cancel.is_set()
                           and not self._interrupt.is_set()):
                        time.sleep(0.08)
                    if self._cancel.is_set() or self._interrupt.is_set():
                        self._terminate(proc)
                        stopped = False
                        self._check_stop()
                    self._signal_group(proc, signal.SIGCONT)
                    stopped = False
                    self.pausedState.emit(False)
                    continue
                ready, _, _ = select.select([fd], [], [], 0.05)
                if self._pause.is_set() or self._cancel.is_set() or self._interrupt.is_set():
                    continue
                if ready:
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    buf += chunk
                    parts = re.split(rb"[\r\n]", buf)
                    buf = parts[-1]
                    for raw_line in parts[:-1]:
                        line = _clean_line(raw_line)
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
                    line = _clean_line(raw_line)
                    if line:
                        self._lines.append(line)
                        if on_line:
                            on_line(line)
            rc = proc.wait()
        finally:
            if stopped:
                try:
                    self._signal_group(proc, signal.SIGCONT)
                except Exception:
                    pass
            try:
                proc.stdout.close()
            except Exception:
                pass
            self._clear_active_pid()
        self._check_stop()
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
            "-m", str(mul), "--rife-model", self.settings.rife_model or RIFE_MODEL,
            "-t", f"{float(self.settings.rife_scene_thresh):g}",
        ]
        if self.settings.rife_uhd:
            cmd.append("--rife-uhd")
        cmd += [
            "-c", "libx264", "-e", enc[0], "-e", enc[1],
            "--pix-fmt", "yuv420p", "--no-copy-streams", "--log-level", "error",
        ]
        label = f"Interpolando para {TARGET_FPS} fps…"
        self._run(cmd, self._v2x_handler(base, span, label, total_frames * mul))
        if not dst.is_file():
            raise RuntimeError("O motor não gerou o vídeo interpolado (RIFE).")

    @staticmethod
    def _has_file(path: Path) -> bool:
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def _ai_cmd(self, src: str | Path, dst: Path, encode_args: list[str], interp: bool,
                keep_streams: bool = False) -> list[str]:
        """Video2X command for an upscale pass. Only the single-pass export keeps audio and streams."""
        cmd = [self.engine.binary, "-i", str(src), "-o", str(dst)]
        cmd += _processor_args(self.settings, self.media)
        cmd += encode_args + ["--pix-fmt", "yuv420p"]
        if not keep_streams:
            cmd.append("--no-copy-streams")
        if interp:
            # B-frames delay frames in the decoded stream; RIFE must see every source frame.
            cmd += ["--max-b-frames", "0"]
        cmd += ["--log-level", "error"]
        return cmd

    def _ai_stage(self, src: str | Path, dst: Path, interp: bool, base: float, span: float,
                  label: str, frames: int) -> None:
        """Run one Video2X upscale pass (full file or one chunk) and check its output."""
        encode = ["-c", "libx264", "-e", "preset=veryfast", "-e", "crf=5"]
        self._run(self._ai_cmd(src, dst, encode, interp), self._v2x_handler(base, span, label, frames))
        if not self._has_file(dst):
            raise RuntimeError(f"O motor não gerou o vídeo ampliado ({dst.name}).")

    # ---------------------------------------------------- checkpoint helpers
    def _write_active_pid(self, proc: subprocess.Popen) -> None:
        if self.work_dir is None:
            return
        try:
            start = _proc_starttime(proc.pid)
            (self.work_dir / "active.pid").write_text(f"{proc.pid}\n{start or ''}\n", encoding="utf-8")
        except OSError:
            pass

    def _clear_active_pid(self) -> None:
        if self.work_dir is None:
            return
        try:
            (self.work_dir / "active.pid").unlink(missing_ok=True)
        except OSError:
            pass

    def _cleanup_stale_process(self) -> None:
        """Kill an orphan child left behind by a previous app crash before resuming."""
        if self.work_dir is None:
            return
        marker = self.work_dir / "active.pid"
        if not marker.is_file():
            return
        try:
            lines = marker.read_text(encoding="utf-8").split()
        except OSError:
            lines = []
        if len(lines) >= 2:
            try:
                pid = int(lines[0])
                start = lines[1]
            except ValueError:
                pid, start = 0, ""
            if pid > 0 and start and _proc_starttime(pid) == start:
                for sig, wait in ((signal.SIGCONT, 0.0), (signal.SIGTERM, 0.4), (signal.SIGKILL, 0.2)):
                    try:
                        os.killpg(pid, sig)
                    except OSError:
                        break
                    if wait:
                        time.sleep(wait)
                    if _proc_starttime(pid) != start:
                        break
        _unlink(marker)

    @staticmethod
    def _load_cp(workdir: Path) -> dict:
        try:
            data = json.loads((workdir / "checkpoint.json").read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _save_cp(workdir: Path, cp: dict) -> None:
        tmp = workdir / "checkpoint.json.tmp"
        tmp.write_text(json.dumps(cp, indent=1), encoding="utf-8")
        os.replace(tmp, workdir / "checkpoint.json")

    @classmethod
    def _ready(cls, cp: dict, key: str, path: Path) -> bool:
        return bool(cp.get(key)) and cls._has_file(path)

    # ------------------------------------------------------------------
    def run(self) -> None:  # noqa: D401
        outp = Path(self.output_path)
        outp.parent.mkdir(parents=True, exist_ok=True)
        work = outp.with_name(outp.stem + ".part" + (outp.suffix or ".mp4"))
        resumable = self.mode == "export" and self.work_dir is not None
        if resumable:
            workdir = self.work_dir
            assert workdir is not None
            workdir.mkdir(parents=True, exist_ok=True)
            self._cleanup_stale_process()
        else:
            workdir = app_cache_dir() / "tmp" / uuid.uuid4().hex[:12]
            workdir.mkdir(parents=True, exist_ok=True)
        keep_workdir = False
        try:
            _unlink(work)
            if self.mode == "preview":
                self._render_preview(workdir, work)
                if not self._has_file(work):
                    raise RuntimeError("O arquivo de saída não foi gerado.")
                os.replace(work, outp)
            else:
                result = self._render_export(workdir)
                if not self._has_file(result):
                    raise RuntimeError("O arquivo de saída não foi gerado.")
                shutil.copyfile(result, work)
                os.replace(work, outp)
            self.completed.emit(str(outp))
        except JobCancelled:
            _unlink(work)
            self.failed.emit("cancelado")
        except JobInterrupted:
            _unlink(work)
            keep_workdir = resumable
            self.failed.emit("interrompido")
        except Exception as exc:
            _unlink(work)
            self.failed.emit(self._failure_detail(exc))
        finally:
            if not resumable or not keep_workdir:
                shutil.rmtree(workdir, ignore_errors=True)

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
        if not self._has_file(snippet):
            raise RuntimeError("Falha ao recortar o trecho do vídeo.")

        interp = fps60_active(media.fps, settings.fps60)
        second = needs_second_pass(settings.processor, settings.reduce_1080) or interp
        v2x_out = (tmpdir / "mid.mp4") if second else work
        self._emit(6, "Carregando o modelo de IA…")
        encode = ["-c", "libx264", "-e", "preset=ultrafast", "-e", "crf=14"]
        ai_span = 62 if interp else (89 if second else 94)
        total_frames = max(1, int(round(dur_ms / 1000.0 * media.fps)))
        self._run(self._ai_cmd(snippet, v2x_out, encode, interp),
                  self._v2x_handler(6, ai_span, "Pré-visualizando…", total_frames))
        if not self._has_file(v2x_out):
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

    def _render_export(self, workdir: Path) -> Path:
        """Render (or resume) an export inside the persistent work folder. Returns the final file."""
        ffmpeg = find_tool("ffmpeg")
        settings, media = self.settings, self.media
        interp = fps60_active(media.fps, settings.fps60)
        second = needs_second_pass(settings.processor, settings.reduce_1080) or interp
        total_frames = max(1, int(round(media.duration_ms / 1000.0 * media.fps)))
        out_suffix = Path(self.output_path).suffix.lower() or ".mp4"
        cp = self._load_cp(workdir)

        if not second:
            # Single Video2X pass with the chosen codec. Interrupted here, this stage restarts.
            target = workdir / f"ai_final{out_suffix}"
            if not self._ready(cp, "ai_done", target):
                _unlink(target)
                self._emit(1, "Carregando o modelo de IA…")
                cmd = self._ai_cmd(media.path, target, _encoder_args_video2x(settings),
                                   interp=False, keep_streams=True)
                self._run(cmd, self._v2x_handler(1, 98, "Exportando…", total_frames))
                if not self._has_file(target):
                    raise RuntimeError("O motor não gerou o arquivo final.")
                cp["ai_done"] = True
                self._save_cp(workdir, cp)
            else:
                self._emit(98, "Etapa de IA já concluída (retomando do checkpoint)…")
            self._emit(99, "Finalizando o arquivo…")
            return target

        mid = workdir / "mid.mp4"
        ai_span = 69.0 if interp else 90.0
        if not self._ready(cp, "ai_done", mid):
            self._ai_upscale_stage(workdir, cp, mid, interp, ai_span, total_frames, ffmpeg)
        else:
            self._emit(1 + ai_span, "Etapa de IA já concluída (retomando do checkpoint)…")

        final_src = mid
        if interp:
            mid60 = workdir / "mid60.mp4"
            if not self._ready(cp, "rife_done", mid60):
                _unlink(mid60)
                self._rife_stage(mid, mid60, media, total_frames, 1 + ai_span, 19.0, preview=False)
                if not self._has_file(mid60):
                    raise RuntimeError("O motor não gerou o vídeo interpolado (RIFE).")
                cp["rife_done"] = True
                self._save_cp(workdir, cp)
            else:
                self._emit(1 + ai_span + 19.0, "Interpolação RIFE já concluída (retomando do checkpoint)…")
            final_src = mid60

        final = workdir / f"final{out_suffix}"
        if not self._ready(cp, "final_done", final):
            _unlink(final)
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
            if out_suffix == ".mp4":
                cmd += ["-movflags", "+faststart"]
            cmd += ["-stats_period", "0.25", "-progress", "pipe:1", "-nostats", str(final)]
            out_fps = float(TARGET_FPS) if interp else media.fps
            self._run(cmd, self._ffmpeg_handler(media.duration_ms, 92, 7, "Codificando na resolução final…", out_fps))
            if not self._has_file(final):
                raise RuntimeError("O FFmpeg não gerou o arquivo final.")
            cp["final_done"] = True
            self._save_cp(workdir, cp)
        return final

    def _ai_upscale_stage(self, workdir: Path, cp: dict, mid: Path, interp: bool,
                          ai_span: float, total_frames: int, ffmpeg: str) -> None:
        """Upscale with Video2X. Long exports are split into checkpointed chunks."""
        settings, media = self.settings, self.media
        duration = max(1, int(media.duration_ms))
        chunk_ms = RESUME_CHUNK_SECONDS * 1000

        if duration <= chunk_ms:
            _unlink(mid)
            self._emit(1, "Carregando o modelo de IA…")
            self._ai_stage(media.path, mid, interp, 1, ai_span, "Ampliando com IA…", total_frames)
            cp["ai_done"] = True
            self._save_cp(workdir, cp)
            return

        total_chunks = max(1, math.ceil(duration / chunk_ms))
        done_map = cp.get("ai_chunks")
        if not isinstance(done_map, dict):
            done_map = {}
        chunk_paths: list[Path] = []
        for index in range(total_chunks):
            start_ms = index * chunk_ms
            end_ms = min(duration, start_ms + chunk_ms)
            dur_ms = end_ms - start_ms
            out_path = workdir / f"chunk_{index:04d}.mp4"
            chunk_paths.append(out_path)
            if done_map.get(str(index)) and self._has_file(out_path):
                self._emit(1 + ai_span * (index + 1) / total_chunks,
                           f"Parte {index + 1}/{total_chunks} já concluída (checkpoint)")
                continue
            base = 1 + ai_span * index / total_chunks
            span = ai_span / total_chunks
            src_path = workdir / f"chunk_{index:04d}.src.mkv"
            self._emit(base, f"Preparando a parte {index + 1}/{total_chunks}…")
            cut = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-ss", f"{start_ms / 1000:.3f}", "-i", media.path, "-t", f"{dur_ms / 1000:.3f}",
                "-map", "0:v:0", "-an", "-sn", "-dn",
                "-c:v", "ffv1", "-level", "3", "-threads", "0", str(src_path),
            ]
            self._run(cut)
            if not self._has_file(src_path):
                raise RuntimeError(f"Falha ao preparar a parte {index + 1} do vídeo.")
            _unlink(out_path)
            chunk_frames = max(1, int(round(dur_ms / 1000.0 * media.fps)))
            self._ai_stage(src_path, out_path, interp, base, span,
                           f"Ampliando com IA (parte {index + 1}/{total_chunks})…", chunk_frames)
            _unlink(src_path)
            done_map[str(index)] = True
            cp["ai_chunks"] = done_map
            self._save_cp(workdir, cp)
            self._emit(base + span, f"Parte {index + 1}/{total_chunks} concluída")

        self._emit(1 + ai_span - 0.5, "Juntando as partes ampliadas…")
        concat_file = workdir / "concat.txt"
        lines = []
        for path in chunk_paths:
            escaped = str(path).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp_mid = workdir / "mid.tmp.mp4"
        _unlink(tmp_mid)
        concat_cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(tmp_mid),
        ]
        self._run(concat_cmd)
        if not self._has_file(tmp_mid):
            raise RuntimeError("Falha ao juntar as partes ampliadas.")
        os.replace(tmp_mid, mid)
        cp["ai_done"] = True
        self._save_cp(workdir, cp)
        # Chunk files are only removed after the checkpoint says the joined file is ready.
        for path in chunk_paths:
            _unlink(path)
        _unlink(concat_file)


def classify_bottleneck(ai_fps: float, encode_fps: float) -> str:
    """Compare benchmark FPS (no encoding) with the same pass with encoding.

    Returns "ia" (encoder costs less than 15%), "misto" (15-40%) or "codificacao"
    (encoder costs more than 40%), and "desconhecido" when a value is missing.
    """
    if not ai_fps or ai_fps <= 0 or not encode_fps or encode_fps <= 0:
        return "desconhecido"
    ratio = encode_fps / ai_fps
    if ratio >= 0.85:
        return "ia"
    if ratio >= 0.60:
        return "misto"
    return "codificacao"


class DiagnosticWorker(RenderJob):
    """Measure Video2X on a short sample: benchmark (-b, no encoding) vs. with encoding."""

    results = Signal(dict)

    def __init__(self, engine: EngineInfo, media: MediaInfo, settings: RenderSettings,
                 start_ms: int, end_ms: int, parent=None):
        super().__init__(engine, "diagnostic", media, settings, "", start_ms, end_ms, parent)

    def run(self) -> None:  # noqa: D401
        tmpdir = app_cache_dir() / "tmp" / ("diag_" + uuid.uuid4().hex[:12])
        tmpdir.mkdir(parents=True, exist_ok=True)
        try:
            self.results.emit(self._diagnose(tmpdir))
        except JobCancelled:
            self.failed.emit("cancelado")
        except Exception as exc:
            self.failed.emit(self._failure_detail(exc))
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _measure(self, cmd: list[str], base: float, span: float, label: str,
                 total_frames: int) -> tuple[float, int]:
        """Run one Video2X command with --log-level info and read its summary FPS."""
        stats = {"fps": 0.0, "frames": 0}
        inner = self._v2x_handler(base, span, label, total_frames)

        def handler(line: str) -> None:
            match = AVG_FPS_RE.search(line)
            if match:
                stats["fps"] = float(match.group(1))
            match = TOTAL_FRAMES_RE.search(line)
            if match:
                stats["frames"] = int(match.group(1))
            inner(line)

        started = time.monotonic()
        self._run(cmd, handler)
        elapsed = max(0.001, time.monotonic() - started)
        fps, frames = stats["fps"], stats["frames"] or total_frames
        if fps <= 0:
            # Fallback when the summary is missing: use the elapsed time and the sample size.
            fps = frames / elapsed
        return fps, frames

    def _diagnose(self, tmpdir: Path) -> dict:
        ffmpeg = find_tool("ffmpeg")
        settings, media = self.settings, self.media
        start = max(0, min(self.start_ms, media.duration_ms - 100))
        end = max(start + 100, min(self.end_ms, media.duration_ms))
        dur_ms = end - start

        snippet = tmpdir / "snippet.mkv"
        self._emit(1, "Preparando o trecho…")
        cut = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
            "-ss", f"{start / 1000:.3f}", "-i", media.path, "-t", f"{dur_ms / 1000:.3f}",
            "-map", "0:v:0", "-an", "-sn", "-dn",
            "-c:v", "ffv1", "-level", "3", "-threads", "0",
            "-progress", "pipe:1", "-nostats", str(snippet),
        ]
        self._run(cut, self._ffmpeg_handler(dur_ms, 1, 3, "Preparando o trecho…"))
        if not self._has_file(snippet):
            raise RuntimeError("Falha ao preparar o trecho para o diagnóstico.")

        total_frames = max(1, int(round(dur_ms / 1000.0 * media.fps)))
        interp = fps60_active(media.fps, settings.fps60)
        second = needs_second_pass(settings.processor, settings.reduce_1080) or interp
        proc_args = _processor_args(settings, media)

        # 1) Benchmark: -b discards frames, so it runs decode + AI without encoding.
        self._emit(4, "Medindo a IA sem codificação (benchmark -b)…")
        bench_cmd = [
            self.engine.binary, "-i", str(snippet), "-o", str(tmpdir / "benchmark.mp4"),
            *proc_args, "-b", "--log-level", "info",
        ]
        ai_fps, _ = self._measure(bench_cmd, 4, 46, "IA sem codificação (benchmark)", total_frames)

        # 2) Same Video2X pass the export uses, but with encoding enabled.
        self._emit(50, "Medindo a IA com codificação…")
        if second:
            encode = ["-c", "libx264", "-e", "preset=veryfast", "-e", "crf=5"]
            encode_label = "x264 veryfast (intermediário)"
        else:
            encode = _encoder_args_video2x(settings)
            encode_label = (f"{get_codec(settings.codec).label} · {settings.preset} · "
                            f"qualidade {settings.quality}")
        enc_out = tmpdir / "encoded.mp4"
        enc_cmd = [
            self.engine.binary, "-i", str(snippet), "-o", str(enc_out),
            *proc_args, *encode, "--pix-fmt", "yuv420p",
        ]
        if second:
            enc_cmd.append("--no-copy-streams")
        if interp:
            enc_cmd += ["--max-b-frames", "0"]
        enc_cmd += ["--log-level", "info"]
        encode_fps, frames = self._measure(enc_cmd, 50, 49, "IA com codificação", total_frames)
        if not self._has_file(enc_out):
            raise RuntimeError("O Video2X não gerou o arquivo de teste com codificação.")
        if ai_fps <= 0 or encode_fps <= 0:
            raise RuntimeError("O Video2X não informou a velocidade média do diagnóstico.")

        extras: list[str] = []
        if second:
            if settings.reduce_1080 and settings.processor != "libplacebo":
                extras.append("redução para 1080p")
            if interp:
                extras.append("RIFE para 60 fps")

        return {
            "ai_fps": ai_fps,
            "encode_fps": encode_fps,
            "frames": frames,
            "start_ms": start,
            "end_ms": end,
            "second_pass": second,
            "extras": extras,
            "encode_label": encode_label,
            "bottleneck": classify_bottleneck(ai_fps, encode_fps),
        }
