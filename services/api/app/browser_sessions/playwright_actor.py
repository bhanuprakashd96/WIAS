from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.browser_sessions.local_runtime import RuntimeHandle
from app.browser_sessions.models import BrowserLease


@dataclass(frozen=True, slots=True)
class BrowserAction:
    kind: str
    target: str | None = None
    value: str | None = None
    url: str | None = None
    files: list[str] = field(default_factory=list)
    path: str | None = None
    timeout_ms: int = 30_000


@dataclass(frozen=True, slots=True)
class Observation:
    success: bool
    url: str
    snapshot: str = ""
    value: str | None = None
    error: str | None = None
    postcondition: bool = False


class PlaywrightActor:
    def __init__(self) -> None:
        self._playwright: Any | None = None
        self._browser: Any | None = None
        self._context: Any | None = None
        self._page: Any | None = None
        self._lease: BrowserLease | None = None
        self._lease_validator: Callable[[BrowserLease], None] | None = None

    def connect(
        self,
        handle: RuntimeHandle,
        lease: BrowserLease | None = None,
        lease_validator: Callable[[BrowserLease], None] | None = None,
    ) -> None:
        self.detach()
        self._lease = lease
        self._lease_validator = lease_validator
        self._playwright = self._start_playwright()
        self._browser = self._playwright.chromium.connect_over_cdp(handle.cdp_url)
        self._context = self._browser.contexts[0]
        self._page = self._context.pages[0] if self._context.pages else self._context.new_page()

    @staticmethod
    def _start_playwright() -> Any:
        from playwright.sync_api import sync_playwright

        return sync_playwright().start()

    def set_extra_headers(self, headers: dict[str, str]) -> None:
        if not self._context:
            raise RuntimeError("playwright actor is not connected")
        self._context.set_extra_http_headers(headers)

    def _check_lease(self) -> None:
        if self._lease_validator and self._lease:
            self._lease_validator(self._lease)
        if self._lease and self._lease.control_mode != "agent":
            raise RuntimeError("browser is under human control")

    def _observation(self, *, success: bool, snapshot: str = "", value: str | None = None, error: str | None = None) -> Observation:
        return Observation(
            success=success,
            url=self._page.url if self._page else "",
            snapshot=snapshot,
            value=value,
            error=error,
            postcondition=success,
        )

    def execute(self, action: BrowserAction) -> Observation:
        allowed = {"navigate", "snapshot", "click", "fill", "select", "press", "upload", "download", "wait", "wait_url"}
        if action.kind not in allowed:
            raise ValueError(f"unsupported browser action: {action.kind}")
        if not self._page:
            raise RuntimeError("playwright actor is not connected")
        self._check_lease()
        try:
            if action.kind == "navigate":
                self._page.goto(action.url or "about:blank", wait_until="domcontentloaded", timeout=action.timeout_ms)
            elif action.kind == "snapshot":
                locator = self._page.locator(action.target or "body")
                snapshot = locator.aria_snapshot()
                value = None
                if action.target:
                    try:
                        value = locator.input_value(timeout=1_000)
                    except Exception:
                        value = None
                return self._observation(success=True, snapshot=snapshot, value=value)
            elif action.kind == "click":
                self._page.locator(action.target or "").click(timeout=action.timeout_ms)
            elif action.kind == "fill":
                self._page.locator(action.target or "").fill(action.value or "", timeout=action.timeout_ms)
            elif action.kind == "select":
                self._page.locator(action.target or "").select_option(action.value or "", timeout=action.timeout_ms)
            elif action.kind == "press":
                self._page.keyboard.press(action.value or "Enter")
            elif action.kind == "upload":
                self._page.locator(action.target or "").set_input_files(action.files, timeout=action.timeout_ms)
            elif action.kind == "download":
                with self._page.expect_download(timeout=action.timeout_ms) as download_info:
                    self._page.locator(action.target or "").click()
                download = download_info.value
                if action.path:
                    Path(action.path).parent.mkdir(parents=True, exist_ok=True)
                    download.save_as(action.path)
            elif action.kind == "wait":
                self._page.locator(action.target or "body").wait_for(state="visible", timeout=action.timeout_ms)
            elif action.kind == "wait_url":
                self._page.wait_for_url(action.value or "**", timeout=action.timeout_ms)
            return self._observation(success=True)
        except Exception as exc:
            return self._observation(success=False, error=str(exc)[:1000])

    def detach(self) -> None:
        if self._browser:
            try:
                self._browser.close()
            except Exception:
                pass
        if self._playwright:
            try:
                self._playwright.stop()
            except Exception:
                pass
        self._browser = None
        self._context = None
        self._page = None
        self._playwright = None
        self._lease = None
        self._lease_validator = None
