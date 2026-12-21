"""Built-in AppImage auto-updater based on GitHub Releases."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import threading
import urllib.error
import urllib.request
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import APPIMAGE_NAME, GITHUB_OWNER, GITHUB_REPO, __version__

USER_AGENT = f"LuminaVideoAI/{__version__} (+https://github.com/{GITHUB_OWNER}/{GITHUB_REPO})"
DEFAULT_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


class UpdateError(Exception):
    pass


def api_url() -> str:
    return os.environ.get("LUMINA_UPDATE_API_URL", DEFAULT_API_URL)


def _ssl_context() -> ssl.SSLContext:
    """HTTPS context that also works when the frozen app's OpenSSL uses another CA path."""
    ctx = ssl.create_default_context()
    try:
        if ctx.cert_store_stats().get("x509", 0) == 0:
            for candidate in (
                os.environ.get("SSL_CERT_FILE"),
                "/etc/ssl/certs/ca-certificates.crt",
                "/etc/pki/tls/certs/ca-bundle.crt",
                "/etc/ssl/cert.pem",
                "/usr/lib/ssl/cert.pem",
            ):
                if candidate and os.path.isfile(candidate):
                    ctx.load_verify_locations(cafile=candidate)
                    break
    except Exception:
        pass
    return ctx


def parse_version(version: str) -> tuple[int, ...]:
    text = (version or "").strip().lstrip("vV")
    main = re.split(r"[-+]", text)[0]
    parts: list[int] = []
    for piece in main.split("."):
        digits = re.sub(r"\D", "", piece)
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    a, b = list(parse_version(latest)), list(parse_version(current))
    size = max(len(a), len(b))
    a += [0] * (size - len(a))
    b += [0] * (size - len(b))
    return a > b


def fetch_latest_release(url: str | None = None, timeout: float = 12.0) -> dict:
    req = urllib.request.Request(
        url or api_url(),
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("Nenhuma versão publicada encontrada.") from exc
        raise UpdateError(f"O GitHub respondeu HTTP {exc.code}.") from exc
    except Exception as exc:
        raise UpdateError(f"Falha de conexão: {exc}") from exc
    if not isinstance(data, dict):
        raise UpdateError("Resposta inválida do GitHub.")
    return data


def pick_asset(release: dict) -> dict | None:
    assets = release.get("assets") or []
    for asset in assets:
        if asset.get("name") == APPIMAGE_NAME:
            return asset
    for asset in assets:
        if str(asset.get("name") or "").lower().endswith(".appimage"):
            return asset
    return None


def _download_sha256_asset(release: dict, asset: dict, timeout: float = 12.0) -> str | None:
    for candidate in release.get("assets") or []:
        name = str(candidate.get("name") or "")
        if name == asset.get("name") + ".sha256":
            url = candidate.get("browser_download_url")
            if not url:
                return None
            try:
                req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
                    text = resp.read().decode("utf-8", "ignore").strip()
                token = text.split()[0] if text else ""
                if re.fullmatch(r"[0-9a-fA-F]{64}", token):
                    return token.lower()
            except Exception:
                return None
    return None


def sha256_of(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_asset(path: str | Path, asset: dict, release: dict | None = None) -> bool:
    """Verify the downloaded file against the GitHub asset digest (SHA-256), when available."""
    expected = ""
    digest = str(asset.get("digest") or "")
    if digest.lower().startswith("sha256:"):
        expected = digest.split(":", 1)[1].strip().lower()
    if not expected and release is not None:
        expected = _download_sha256_asset(release, asset) or ""
    if not expected:
        return True  # nothing to compare against
    return sha256_of(path) == expected


def download_file(url: str, dest_path: str | Path, progress=None, cancel_event: threading.Event | None = None,
                  timeout: float = 30.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            if progress:
                progress(done, total)
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise UpdateError("Download cancelado.")
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        os.replace(part, dest)
        return str(dest)
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def apply_update(downloaded: str | Path, target: str | Path) -> str:
    """Replace the running AppImage with the downloaded one. Returns the backup path."""
    target_p = Path(target).resolve()
    backup = target_p.with_name(target_p.name + ".old")
    if not target_p.is_file():
        raise UpdateError(f"AppImage atual não encontrado em {target_p}.")
    try:
        if backup.exists():
            backup.unlink()
        os.replace(target_p, backup)
    except OSError as exc:
        raise UpdateError(f"Sem permissão para substituir {target_p}: {exc}") from exc
    try:
        shutil.move(str(downloaded), str(target_p))
    except Exception:
        try:
            os.replace(backup, target_p)
        except OSError:
            pass
        raise
    os.chmod(target_p, 0o755)
    return str(backup)


def cleanup_old_backup() -> None:
    appimage = os.environ.get("APPIMAGE")
    if not appimage:
        return
    old = Path(appimage + ".old")
    if old.exists():
        try:
            old.unlink()
        except OSError:
            pass


def check_now(url: str | None = None) -> tuple[bool, str]:
    """Synchronous update check used by the CLI (--check-updates) and tests."""
    try:
        release = fetch_latest_release(url)
    except UpdateError as exc:
        return False, str(exc)
    latest = str(release.get("tag_name") or release.get("name") or "")
    asset = pick_asset(release)
    if not is_newer(latest, __version__):
        return True, f"Você está na versão mais recente (v{__version__}; última publicada: {latest or '?'})."
    if asset:
        return True, (
            f"Nova versão disponível: {latest} (atual: v{__version__}). "
            f"Arquivo: {asset.get('name')} ({int(asset.get('size') or 0)} bytes)."
        )
    return True, f"Nova versão disponível: {latest} (atual: v{__version__}), mas o release não tem AppImage."


class UpdateCheckWorker(QThread):
    checked = Signal(bool, dict, str)  # available, release, error message

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self) -> None:
        try:
            release = fetch_latest_release()
        except UpdateError as exc:
            self.checked.emit(False, {}, str(exc))
            return
        latest = str(release.get("tag_name") or release.get("name") or "")
        try:
            newer = is_newer(latest, __version__)
        except Exception:
            newer = False
        self.checked.emit(newer, release, "")


class UpdateDownloadWorker(QThread):
    progress = Signal(int, int)  # downloaded bytes, total bytes (0 if unknown)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, url: str, dest_path: str, parent=None):
        super().__init__(parent)
        self.url = url
        self.dest_path = dest_path
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        try:
            path = download_file(
                self.url, self.dest_path,
                progress=lambda done, total: self.progress.emit(int(done), int(total)),
                cancel_event=self._cancel,
            )
            self.done.emit(path)
        except Exception as exc:
            self.error.emit(str(exc))
