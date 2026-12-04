from __future__ import annotations

from app.config import Settings
from app import runtime_readiness


def test_browser_use_agent_enabled_by_default(monkeypatch) -> None:
    monkeypatch.setattr(runtime_readiness.settings, "browser_use_sandbox_enabled", True)
    monkeypatch.setattr(
        runtime_readiness,
        "_command_path",
        lambda name: "/usr/bin/bwrap" if name == "bwrap" else None,
    )
    report = runtime_readiness.readiness_report()

    assert report["browser_use_agent"]["enabled"] is True
    assert report["browser_use_agent"]["reason"] is None


def test_browser_use_agent_reports_disabled_when_sandbox_disabled(monkeypatch) -> None:
    monkeypatch.setattr(runtime_readiness.settings, "browser_use_sandbox_enabled", False)
    report = runtime_readiness.readiness_report()

    assert report["browser_use_agent"]["enabled"] is False
    assert report["browser_use_agent"]["reason"] == "disabled_pending_sandbox"


def test_missing_runtime_components_block_browser_automation(monkeypatch) -> None:
    monkeypatch.setattr(runtime_readiness, "_command_path", lambda _name: None)
    monkeypatch.setattr(runtime_readiness, "_module_available", lambda _name: False)
    monkeypatch.setattr(runtime_readiness, "_playwright_cli_path", lambda: None)

    report = runtime_readiness.readiness_report()

    assert report["browser_automation_ready"] is False
    assert report["components"]["chrome"]["available"] is False
    assert report["components"]["xvfb"]["available"] is False
    assert report["components"]["playwright"]["available"] is False
    assert report["components"]["mitmproxy"]["available"] is False
    assert report["components"]["malware_scanner"]["available"] is False


def test_browser_runtime_defaults_match_p0_constraints() -> None:
    cfg = Settings(_env_file=None)

    assert cfg.local_owner_id == "local"
    assert cfg.browser_max_concurrency == 2
    assert cfg.browser_min_free_disk_gb == 10
    assert cfg.browser_artifact_ttl_seconds == 7 * 24 * 60 * 60
    assert cfg.browser_automation_enabled is True
    assert cfg.browser_use_sandbox_enabled is True
    assert cfg.wis_browserskill_enabled is True


def test_project_local_playwright_cli_is_detected() -> None:
    path = runtime_readiness._playwright_cli_path()

    assert path is not None
    assert path.endswith("apps/web/node_modules/.bin/playwright")
