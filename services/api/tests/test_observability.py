from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import routes
from app.browser_sessions.models import BrowserLease, BrowserProfile
from app.main import app


def test_browser_readiness_endpoint_reports_runtime() -> None:
    response = TestClient(app).get("/v1/browser/readiness")

    assert response.status_code == 200
    assert response.json()["browser_use_agent"]["enabled"] is False
    assert "components" in response.json()


def test_profile_and_session_routes_delegate_to_runtime_manager(monkeypatch) -> None:
    profile = BrowserProfile("bprof_1", "local", "bookmyshow.com", "Primary", "acct", True, "ready", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00")
    lease = BrowserLease("blease_1", "bprof_1", "bsess_1", "run_1", "fence", "agent", "active", "2099-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00")
    runtime = SimpleNamespace(
        create_profile=MagicMock(return_value=profile),
        list_profiles=MagicMock(return_value=[profile]),
        open=MagicMock(return_value=SimpleNamespace(lease=lease, handle=SimpleNamespace(headless=False))),
        status=MagicMock(return_value={"session_id": "bsess_1", "state": "running", "headless": False}),
        release=MagicMock(),
    )
    monkeypatch.setattr(routes, "browser_runtime_manager", runtime)
    client = TestClient(app)

    created = client.post("/v1/browser/profiles", json={"domain": "bookmyshow.com", "account_label": "Primary", "retain": True})
    listed = client.get("/v1/browser/profiles")
    opened = client.post("/v1/browser/sessions", json={"profile_id": "bprof_1", "run_id": "run_1", "headless": False})
    status = client.get("/v1/browser/sessions/bsess_1")

    assert created.status_code == 200
    assert listed.json()["profiles"][0]["id"] == "bprof_1"
    assert opened.json()["session_id"] == "bsess_1"
    assert status.json()["headless"] is False
    runtime.create_profile.assert_called_once()
    runtime.open.assert_called_once()
    runtime.status.assert_called_once()
