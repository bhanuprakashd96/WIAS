from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.browser_sessions.display import DisplayHandle, DisplayManager
from app.browser_sessions.models import BrowserProfile


@dataclass(frozen=True, slots=True)
class RuntimeHandle:
    session_id: str
    profile_id: str
    display: str | None
    cdp_url: str
    process: Any
    headless: bool
    profile_path: Path
    display_process: Any | None = None
    display_reservation_path: Path | None = None


class LocalBrowserRuntime:
    def __init__(
        self,
        profile_root: str | Path | None = None,
        display_manager: DisplayManager | None = None,
        process_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.profile_root = Path(profile_root or "./data/browser_profiles")
        self.display_manager = display_manager or DisplayManager()
        self.process_factory = process_factory or subprocess.Popen

    def profile_path(self, profile: BrowserProfile) -> Path:
        return self.profile_root / profile.id / "chrome"

    def chrome_args(
        self,
        profile: BrowserProfile,
        display: str | None,
        headless: bool,
        proxy_url: str | None = None,
    ) -> list[str]:
        args = [
            f"--user-data-dir={self.profile_path(profile)}",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-dev-shm-usage",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows",
        ]
        if headless:
            args.extend(["--headless=new", "--window-size=1440,900"])
        if proxy_url:
            args.extend([f"--proxy-server={proxy_url}", "--proxy-bypass-list=<-loopback>", "--ignore-certificate-errors"])
        args.append("about:blank")
        return args

    def _wait_for_cdp(self, profile_path: Path, process: Any, timeout: float = 30.0) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("chrome_exited_during_start")
            try:
                port, path = (profile_path / "DevToolsActivePort").read_text().splitlines()[:2]
                return f"ws://127.0.0.1:{port}{path}"
            except (OSError, ValueError):
                time.sleep(0.05)
        raise RuntimeError("chrome_devtools_timeout")

    def start(self, profile: BrowserProfile, headless: bool, proxy_url: str | None = None) -> RuntimeHandle:
        executable = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        if not executable:
            raise RuntimeError("chrome_unavailable")
        display: DisplayHandle | None = None
        if not headless:
            display = self.display_manager.start()
        profile_path = self.profile_path(profile)
        profile_path.mkdir(parents=True, exist_ok=True)
        os.chmod(profile_path, 0o700)
        env = dict(os.environ)
        if display:
            env["DISPLAY"] = display.name
        process = self.process_factory(
            [executable, *self.chrome_args(profile, display.name if display else None, headless, proxy_url)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )
        try:
            cdp_url = self._wait_for_cdp(profile_path, process)
        except Exception:
            self._stop_process(process)
            if display:
                self.display_manager.stop(display)
            raise
        return RuntimeHandle(
            session_id=f"local_{profile.id}",
            profile_id=profile.id,
            display=display.name if display else None,
            cdp_url=cdp_url,
            process=process,
            headless=headless,
            profile_path=profile_path,
            display_process=display.process if display else None,
            display_reservation_path=display.reservation_path if display else None,
        )

    @staticmethod
    def _stop_process(process: Any) -> None:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def stop(self, handle: RuntimeHandle) -> None:
        self._stop_process(handle.process)
        if handle.display and handle.display_process is not None:
            number = int(handle.display.lstrip(":"))
            self.display_manager.stop(
                DisplayHandle(number=number, process=handle.display_process, reservation_path=handle.display_reservation_path)
            )
