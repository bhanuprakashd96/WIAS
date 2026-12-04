from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app import routes
from app.main import app
from app.browser_sessions.dashboard import DashboardHandle, DashboardManager
from app.browser_sessions.local_runtime import RuntimeHandle
from app.browser_sessions.manager import BrowserSessionManager
from app.browser_sessions.takeover import TakeoverManager


class FakeProcess:
    pid = 1
    returncode = None

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.returncode = 0

    def wait(self, timeout=None) -> int:
        return self.returncode or 0

    def kill(self) -> None:
        self.returncode = -9


class FakeDashboardManager:
    def __init__(self) -> None:
        self.opened = []
        self.closed = []

    def open(self, lease, handle):
        dashboard = DashboardHandle(lease.session_id, "http://127.0.0.1:19090", FakeProcess())
        self.opened.append((lease, handle, dashboard))
        return dashboard

    def close(self, dashboard) -> None:
        self.closed.append(dashboard)


class FakeActor:
    def __init__(self) -> None:
        self.detached = False
        self.connections = []
        self.observations = []

    def detach(self) -> None:
        self.detached = True

    def connect(self, handle, lease=None, lease_validator=None) -> None:
        self.connections.append((handle, lease))

    def execute(self, action):
        self.observations.append(action)
        return SimpleNamespace(success=True, url="https://example.com/account", snapshot="account", value=None, error=None, postcondition=True)


class FakeRuntime:
    def __init__(self) -> None:
        self.stopped = []

    def stop(self, handle) -> None:
        self.stopped.append(handle)


class FakeGuard:
    def __init__(self) -> None:
        self.stopped = []
        self.policy = SimpleNamespace(mode="agent")

    def stop(self, handle) -> None:
        self.stopped.append(handle)


@pytest.fixture
def takeover_manager(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'takeover.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    sessions = BrowserSessionManager(owner_id="local", max_concurrency=2)
    profile = sessions.create_profile("example.com", "Account", "acct", retain=True)
    lease = sessions.acquire(profile.id, "run_1")
    handle = RuntimeHandle(
        session_id=lease.session_id,
        profile_id=profile.id,
        display=":91",
        cdp_url="ws://127.0.0.1:50000/devtools/browser/test",
        process=FakeProcess(),
        headless=False,
        profile_path=tmp_path / "profile",
    )
    actor = FakeActor()
    runtime = FakeRuntime()
    guard = FakeGuard()
    guard_handle = SimpleNamespace(session_id=lease.session_id)
    reminders = []
    manager = TakeoverManager(
        sessions=sessions,
        dashboard=FakeDashboardManager(),
        actor=actor,
        runtime=runtime,
        guard=guard,
        guard_handle=guard_handle,
        on_reminder=lambda payload: reminders.append(payload),
    )
    return manager, lease, handle, actor, runtime, guard, reminders


def test_show_browser_revokes_agent_and_opens_same_cdp_session(takeover_manager) -> None:
    manager, lease, handle, actor, _runtime, _guard, _reminders = takeover_manager

    result = manager.begin(lease, "login", handle)

    assert result["status"] == "waiting_auth"
    assert result["live_view_url"] == "http://127.0.0.1:19090"
    assert actor.detached is True
    assert manager.dashboard.opened[0][1].cdp_url == handle.cdp_url
    assert manager.sessions.get_lease(lease.lease_id).fencing_token != lease.fencing_token


def test_show_browser_is_unavailable_for_headless_sessions(takeover_manager) -> None:
    manager, lease, handle, *_rest = takeover_manager

    with pytest.raises(ValueError):
        manager.begin(lease, "login", replace(handle, headless=True))


def test_completion_requires_evidence_and_resume_issues_new_lease(takeover_manager) -> None:
    manager, lease, handle, actor, *_rest = takeover_manager
    human = manager.begin(lease, "login", handle)["lease"]

    with pytest.raises(ValueError):
        manager.complete(human, {})

    resumed = manager.complete(human, {"type": "account_indicator", "value": "signed-in"})

    assert resumed.control_mode == "agent"
    assert resumed.fencing_token != human.fencing_token
    assert actor.connections[-1][1].lease_id == resumed.lease_id
    assert actor.observations


def test_expiry_releases_runtime_and_emits_reminder(takeover_manager) -> None:
    manager, lease, handle, _actor, runtime, guard, reminders = takeover_manager
    human = manager.begin(lease, "login", handle)["lease"]

    manager.expire(human)

    assert runtime.stopped == [handle]
    assert guard.stopped == [manager.guard_handle]
    assert reminders


def test_dashboard_manager_attaches_and_starts_loopback_view(tmp_path, monkeypatch) -> None:
    commands = []
    process = FakeProcess()
    monkeypatch.setattr("app.browser_sessions.dashboard.subprocess.run", lambda args, **kwargs: commands.append(args) or SimpleNamespace(returncode=0))
    monkeypatch.setattr("app.browser_sessions.dashboard._free_port", lambda: 19090)
    monkeypatch.setattr("app.browser_sessions.dashboard._playwright_cli", lambda: "/web/node_modules/.bin/playwright")
    manager = DashboardManager(process_factory=lambda args, **kwargs: process)
    lease = SimpleNamespace(session_id="bsess_1")
    handle = SimpleNamespace(cdp_url="ws://127.0.0.1:50000/devtools/browser/test", headless=False)

    dashboard = manager.open(lease, handle)

    assert commands[0][:4] == ["/web/node_modules/.bin/playwright", "-s=bsess_1", "attach", "--cdp=ws://127.0.0.1:50000/devtools/browser/test"]
    assert dashboard.url == "http://127.0.0.1:19090"
    manager.close(dashboard)


def test_browser_routes_delegate_to_runtime_manager(monkeypatch) -> None:
    runtime = SimpleNamespace(
        show=MagicMock(return_value={"status": "waiting_auth", "live_view_url": "http://127.0.0.1:19090"}),
        complete=MagicMock(return_value={"status": "running"}),
        resume=MagicMock(return_value={"status": "running"}),
    )
    monkeypatch.setattr(routes, "browser_runtime_manager", runtime)
    client = TestClient(app)

    shown = client.post("/v1/browser/sessions/bsess_1/show", json={"reason": "login"})
    completed = client.post(
        "/v1/browser/sessions/bsess_1/takeover/complete",
        json={"type": "account_indicator", "value": "signed-in"},
    )
    resumed = client.post("/v1/browser/sessions/bsess_1/resume", json={})

    assert shown.status_code == 200
    assert completed.status_code == 200
    assert resumed.status_code == 200
    runtime.show.assert_called_once()
    runtime.complete.assert_called_once()
    runtime.resume.assert_called_once()
