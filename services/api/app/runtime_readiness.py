from __future__ import annotations

import importlib.util
import shlex
import shutil
from pathlib import Path
from typing import Any

from .config import settings


def _command_path(name: str) -> str | None:
    return shutil.which(name)


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def _configured_command(command: str) -> str | None:
    if not command.strip():
        return None
    executable = shlex.split(command)[0]
    return executable if Path(executable).is_file() or _command_path(executable) else None


def _playwright_cli_path() -> str | None:
    configured = settings.browser_playwright_cli_path.strip()
    if configured and Path(configured).is_file():
        return configured
    project_root = Path(__file__).resolve().parents[3]
    local = project_root / "apps" / "web" / "node_modules" / ".bin" / "playwright"
    if local.is_file():
        return str(local)
    return _command_path("playwright-cli") or _command_path("playwright")


def _free_disk_gb() -> float:
    path = Path(settings.data_dir)
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free / (1024**3)


def readiness_report() -> dict[str, Any]:
    chrome = _command_path("google-chrome") or _command_path("chromium") or _command_path("chromium-browser")
    xvfb = _command_path("Xvfb")
    bwrap = _command_path("bwrap")
    playwright = _module_available("playwright")
    playwright_cli = _playwright_cli_path()
    mitmproxy = _command_path("mitmdump") or (_module_available("mitmproxy") and "module")
    scanner = _configured_command(settings.malware_scanner_command) or _command_path("clamscan") or _command_path("clamdscan")
    components = {
        "chrome": {"available": bool(chrome), "path": chrome},
        "xvfb": {"available": bool(xvfb), "path": xvfb},
        "bwrap": {"available": bool(bwrap), "path": bwrap},
        "playwright": {"available": playwright},
        "playwright_cli": {"available": bool(playwright_cli), "path": playwright_cli},
        "mitmproxy": {"available": bool(mitmproxy), "path": mitmproxy},
        "malware_scanner": {"available": bool(scanner), "path": scanner},
    }
    required = ("chrome", "xvfb", "playwright", "playwright_cli", "mitmproxy", "malware_scanner")
    missing = [name for name in required if not components[name]["available"]]
    headless_required = ("chrome", "playwright", "playwright_cli", "mitmproxy", "malware_scanner")
    headless_missing = [name for name in headless_required if not components[name]["available"]]
    free_disk_gb = round(_free_disk_gb(), 2)
    disk_ok = free_disk_gb >= settings.browser_min_free_disk_gb
    headless_ready = bool(settings.browser_automation_enabled and not headless_missing and disk_ok)
    headed_ready = bool(headless_ready and components["xvfb"]["available"])
    return {
        "browser_automation_enabled": settings.browser_automation_enabled,
        "browser_automation_ready": bool(headed_ready or headless_ready),
        "headed_ready": headed_ready,
        "headless_ready": headless_ready,
        "browser_use_agent": {
            "enabled": bool(settings.browser_use_sandbox_enabled and bwrap),
            "sandbox_enabled": settings.browser_use_sandbox_enabled,
            "bwrap_available": bool(bwrap),
            "reason": (
                None
                if (settings.browser_use_sandbox_enabled and bwrap)
                else "disabled_pending_sandbox"
            ),
        },
        "components": components,
        "missing": missing,
        "free_disk_gb": free_disk_gb,
        "min_free_disk_gb": settings.browser_min_free_disk_gb,
        "disk_ok": disk_ok,
    }
