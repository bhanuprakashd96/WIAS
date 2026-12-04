from __future__ import annotations

import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.browser_sessions.local_runtime import RuntimeHandle
from app.browser_sessions.models import BrowserLease
from app.runtime_readiness import _playwright_cli_path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _playwright_cli() -> str:
    path = _playwright_cli_path()
    if not path:
        raise RuntimeError("playwright_cli_unavailable")
    return path


@dataclass(frozen=True, slots=True)
class DashboardHandle:
    session_id: str
    url: str
    process: Any


class DashboardManager:
    def __init__(self, process_factory: Callable[..., Any] | None = None) -> None:
        self.process_factory = process_factory or subprocess.Popen

    def open(self, lease: BrowserLease, handle: RuntimeHandle) -> DashboardHandle:
        if handle.headless:
            raise ValueError("show_browser_requires_headed_session")
        cli = _playwright_cli()
        session = lease.session_id
        subprocess.run(
            [cli, f"-s={session}", "attach", f"--cdp={handle.cdp_url}"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        port = _free_port()
        process = self.process_factory(
            [cli, f"-s={session}", "show", "--port", str(port), "--host", "127.0.0.1"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return DashboardHandle(session_id=session, url=f"http://127.0.0.1:{port}", process=process)

    def close(self, handle: DashboardHandle) -> None:
        cli = _playwright_cli()
        try:
            subprocess.run(
                [cli, f"-s={handle.session_id}", "detach"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
        finally:
            if handle.process.poll() is None:
                handle.process.terminate()
                try:
                    handle.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    handle.process.kill()
                    handle.process.wait(timeout=5)
