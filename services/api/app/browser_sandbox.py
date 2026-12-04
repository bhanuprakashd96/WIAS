from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.config import settings

_SERVICE_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_BROWSER_PYTHON = _SERVICE_ROOT / ".venv-browser" / "bin" / "python"


def _bwrap_path() -> str:
    configured = settings.browser_sandbox_bwrap_path.strip()
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("bwrap")
    if not found:
        raise RuntimeError("bwrap_unavailable")
    return found


def _browser_python() -> str:
    if _DEFAULT_BROWSER_PYTHON.is_file():
        return str(_DEFAULT_BROWSER_PYTHON)
    found = shutil.which("python")
    if not found:
        raise RuntimeError("python_unavailable")
    return found


_EMPTY_FILE = _SERVICE_ROOT / ".sandbox-empty"
_EMPTY_DIR = _SERVICE_ROOT / ".sandbox-empty-dir"


def _ensure_empty_mounts() -> None:
    _EMPTY_FILE.write_text("")
    _EMPTY_DIR.mkdir(parents=True, exist_ok=True)


def _mask_targets() -> list[Path]:
    """Absolute host paths the sandboxed agent must never read."""
    home = Path.home()
    targets = [
        _SERVICE_ROOT / ".env",
        _SERVICE_ROOT / "data" / "wis.db",
        _SERVICE_ROOT / "data" / "wis_workflows.db",
        home / ".ssh",
        home / ".config" / "google-chrome",
        home / ".config" / "chromium",
    ]
    # Also mask any on-disk browser profiles under the profile root.
    profile_root = Path(settings.browser_profile_root).expanduser().resolve()
    if profile_root.exists():
        targets.append(profile_root)
    return [p for p in targets if p.exists()]


def _mask_args() -> list[str]:
    """bwrap 0.9.0 has no --mask; overlay an empty file/dir over each secret."""
    _ensure_empty_mounts()
    args: list[str] = []
    for target in _mask_targets():
        mount = str(_EMPTY_DIR) if target.is_dir() else str(_EMPTY_FILE)
        args += ["--bind", mount, str(target)]
    return args


def build_bwrap_args(mode: str, proxy_address: str, payload: dict[str, Any]) -> list[str]:
    """Build a bwrap argv that runs the existing browser_runner read-only.

    The agent sees a read-only root, a scratch /tmp, no host secrets, and only
    a scoped CDP URL + a proxy through NetworkGuard. It never sees .env, the
    database, SSH keys, or on-disk browser profiles. ``payload`` is delivered on
    stdin (the runner reads ``sys.stdin``), so nothing sensitive touches disk.
    """
    bwrap = _bwrap_path()
    python = _browser_python()

    args = [
        bwrap,
        "--ro-bind", "/", "/",
        "--tmpfs", "/tmp",
        "--proc", "/proc",
        "--dev", "/dev",
        "--unshare-pid",
        "--die-with-parent",
    ]
    for masked in _mask_args():
        args += [masked]
    # Run the existing runner module inside the sandbox; it reads JSON from stdin.
    args += [
        "--chdir", str(_SERVICE_ROOT),
        "env",
        f"HTTPS_PROXY={proxy_address}",
        f"HTTP_PROXY={proxy_address}",
        f"https_proxy={proxy_address}",
        f"http_proxy={proxy_address}",
        f"NO_PROXY=127.0.0.1,localhost",
        "PYTHONPATH=" + str(_SERVICE_ROOT),
        python, "-m", "app.browser_runner",
        "--mode", mode,
    ]
    return args


def run_sandboxed(
    mode: str,
    payload: dict[str, Any],
    proxy_address: str,
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Spawn the sandboxed agent and return its parsed JSON result dict."""
    argv = build_bwrap_args(mode, proxy_address, payload)
    payload_text = json.dumps(payload, ensure_ascii=False)
    try:
        proc = subprocess.run(
            argv,
            input=payload_text.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"browser_sandbox_timeout: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.decode(errors="ignore")[:2000]
        return {"success": False, "error": "sandbox_process_failed", "detail": stderr}
    try:
        return json.loads(proc.stdout.decode(errors="ignore"))
    except json.JSONDecodeError:
        return {
            "success": False,
            "error": "sandbox_output_unparseable",
            "detail": proc.stdout.decode(errors="ignore")[:2000],
        }
