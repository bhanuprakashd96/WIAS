from __future__ import annotations

from pathlib import Path

import pytest

from app.browser_sessions.display import DisplayHandle, DisplayManager
from app.browser_sessions.local_runtime import LocalBrowserRuntime, RuntimeHandle
from app.browser_sessions.models import BrowserProfile


class FakeProcess:
    def __init__(self, pid: int = 100) -> None:
        self.pid = pid
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = 0

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode or 0

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


class FakeDisplayManager:
    def __init__(self) -> None:
        self.process = FakeProcess(200)
        self.stopped = False

    def start(self) -> DisplayHandle:
        return DisplayHandle(number=91, process=self.process)

    def stop(self, handle: DisplayHandle) -> None:
        self.stopped = True
        self.process.terminate()


def _profile() -> BrowserProfile:
    return BrowserProfile(
        id="bprof_test",
        owner_id="local",
        domain="example.com",
        account_label="Test",
        account_hash="acct",
        retain=True,
        status="ready",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def test_display_manager_launches_private_xvfb(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.browser_sessions.display.shutil.which", lambda _name: "/usr/bin/Xvfb")
    process = FakeProcess(300)
    calls = []

    def factory(*args, **kwargs):
        calls.append((args, kwargs))
        return process

    manager = DisplayManager(process_factory=factory, socket_dir=tmp_path)
    monkeypatch.setattr(manager, "_wait_for_socket", lambda *_args: True)

    handle = manager.start()

    assert handle.number >= 90
    assert "-nolisten" in calls[0][0][0]
    assert process.poll() is None
    manager.stop(handle)
    assert process.terminated is True


def test_chrome_args_use_persistent_profile_and_loopback_debugging(tmp_path) -> None:
    runtime = LocalBrowserRuntime(profile_root=tmp_path)

    args = runtime.chrome_args(_profile(), display=":91", headless=False, proxy_url="http://127.0.0.1:8080")

    assert f"--user-data-dir={tmp_path / 'bprof_test' / 'chrome'}" in args
    assert "--remote-debugging-port=0" in args
    assert "--headless=new" not in args
    assert "--proxy-server=http://127.0.0.1:8080" in args
    assert "--ignore-certificate-errors" in args
    assert "--proxy-bypass-list=<-loopback>" in args


def test_headed_runtime_uses_private_display_and_stops_cleanly(tmp_path, monkeypatch) -> None:
    display = FakeDisplayManager()
    chrome = FakeProcess(400)
    runtime = LocalBrowserRuntime(
        profile_root=tmp_path,
        display_manager=display,
        process_factory=lambda *args, **kwargs: chrome,
    )
    monkeypatch.setattr(runtime, "_wait_for_cdp", lambda *args, **kwargs: "ws://127.0.0.1:50000/devtools/browser/test")

    handle = runtime.start(_profile(), headless=False)

    assert isinstance(handle, RuntimeHandle)
    assert handle.display == ":91"
    assert handle.cdp_url.startswith("ws://127.0.0.1:")
    runtime.stop(handle)
    assert chrome.terminated is True
    assert display.stopped is True

