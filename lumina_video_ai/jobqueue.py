"""Persistent export queue jobs (state, checkpoint work folders, queue file)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .engine import RenderSettings
from .media import MediaInfo
from .models import (
    RIFE_DEFAULT_SCENE_THRESH, RIFE_MODEL, REALCUGAN_DEFAULT_SYNCGAP,
    REALCUGAN_DEFAULT_THREADS,
)

TERMINAL_STATUSES = ("done", "failed", "cancelled")
QUEUE_STATUSES = ("pending", "running", "paused") + TERMINAL_STATUSES


def state_dir() -> Path:
    """Folder for the queue file and resumable work folders."""
    override = os.environ.get("LUMINA_STATE_DIR")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
        path = Path(base) / "lumina-video-ai"
    path.mkdir(parents=True, exist_ok=True)
    return path


def jobs_work_root() -> Path:
    path = state_dir() / "work"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_work_dir(job_id: str) -> Path:
    return jobs_work_root() / job_id


def remove_job_workdir(job_id: str) -> None:
    shutil.rmtree(job_work_dir(job_id), ignore_errors=True)


def _int_from(data: dict, key: str, default: int) -> int:
    try:
        value = data.get(key)
        return default if value is None else int(value)
    except (TypeError, ValueError):
        return default


def _settings_from_dict(data: dict) -> RenderSettings:
    return RenderSettings(
        processor=str(data.get("processor") or "realesrgan"),
        model=str(data.get("model") or "realesrgan-plus"),
        scale=_int_from(data, "scale", 4),
        reduce_1080=bool(data.get("reduce_1080", False)),
        codec=str(data.get("codec") or "libx264"),
        preset=str(data.get("preset") or "medium"),
        quality=_int_from(data, "quality", 18),
        realcugan_noise=_int_from(data, "realcugan_noise", 0),
        fps60=bool(data.get("fps60", False)),
        realcugan_threads=max(1, _int_from(data, "realcugan_threads", REALCUGAN_DEFAULT_THREADS)),
        realcugan_syncgap=_int_from(data, "realcugan_syncgap", REALCUGAN_DEFAULT_SYNCGAP),
        rife_model=str(data.get("rife_model") or RIFE_MODEL),
        rife_uhd=bool(data.get("rife_uhd", False)),
        rife_scene_thresh=_int_from(data, "rife_scene_thresh", RIFE_DEFAULT_SCENE_THRESH),
    )


def _media_from_dict(data: dict) -> MediaInfo | None:
    try:
        return MediaInfo(
            path=str(data["path"]),
            width=int(data["width"]),
            height=int(data["height"]),
            fps=float(data["fps"]),
            duration_ms=int(data["duration_ms"]),
            video_codec=str(data.get("video_codec") or "?"),
            pix_fmt=str(data.get("pix_fmt") or "yuv420p"),
            has_audio=bool(data.get("has_audio", False)),
            audio_codec=str(data.get("audio_codec") or ""),
            nb_frames=int(data["nb_frames"]) if data.get("nb_frames") is not None else None,
            size_bytes=int(data.get("size_bytes") or 0),
        )
    except (KeyError, TypeError, ValueError):
        return None


@dataclass
class QueueJob:
    id: str
    media: MediaInfo
    settings: RenderSettings
    output_path: str
    status: str = "pending"
    progress: int = 0
    message: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def touch(self, status: str | None = None, message: str | None = None,
              progress: int | None = None) -> None:
        if status is not None:
            self.status = status
        if message is not None:
            self.message = message
        if progress is not None:
            self.progress = max(0, min(100, int(progress)))
        self.updated_at = time.time()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "media": asdict(self.media),
            "settings": self.settings.key(),
            "output_path": self.output_path,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "QueueJob | None":
        media = _media_from_dict(data.get("media") or {})
        if media is None:
            return None
        status = str(data.get("status") or "pending")
        if status not in QUEUE_STATUSES:
            status = "pending"
        job = cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            media=media,
            settings=_settings_from_dict(data.get("settings") or {}),
            output_path=str(data.get("output_path") or ""),
            status=status,
            progress=int(data.get("progress") or 0),
            message=str(data.get("message") or ""),
            created_at=float(data.get("created_at") or time.time()),
            updated_at=float(data.get("updated_at") or time.time()),
        )
        if not job.output_path:
            return None
        if job.status == "running":
            # The app was closed or killed while this job was running. Keep its work
            # folder so the user can resume from the last checkpoint.
            job.status = "paused"
            job.message = "Interrompido — clique em Retomar para continuar."
        return job


class QueueStore:
    """Reads and writes the queue as JSON in the state folder."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else state_dir() / "queue.json"

    def load(self) -> list[QueueJob]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items = raw.get("jobs") if isinstance(raw, dict) else raw
        jobs: list[QueueJob] = []
        if not isinstance(items, list):
            return jobs
        for entry in items:
            if not isinstance(entry, dict):
                continue
            job = QueueJob.from_dict(entry)
            if job is not None:
                jobs.append(job)
        return jobs

    def save(self, jobs: list[QueueJob]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "saved_at": time.time(), "jobs": [job.to_dict() for job in jobs]}
        fd, tmp = tempfile.mkstemp(prefix="queue-", suffix=".json", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
