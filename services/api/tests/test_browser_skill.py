from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest

from app.browser_navigator import BrowserNavigator
from app.browser_skill import BrowserSkillClient, BrowserSkillError
from app.skill_registry import skill_registry


def _cfg(**overrides: Any) -> SimpleNamespace:
    values = {
        "wis_browserskill_enabled": True,
        "wis_browserskill_path": sys.executable,
        "wis_browserskill_home": "",
        "wis_browserskill_browser": "",
        "wis_browserskill_scope": "wis-test",
        "wis_browserskill_incognito": False,
        "wis_browserskill_auto_start": False,
        "wis_browserskill_timeout": 30.0,
        "wis_autonomy_level": "A4",
        "wis_browser_nav_enabled": True,
        "wis_browser_nav_provider": "browserskill",
        "model_enabled": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_browserskill_rejects_write_and_debug_commands() -> None:
    client = BrowserSkillClient(_cfg())
    for command in (("click", "@e1"), ("fill", "@e1"), ("evaluate", "fetch('/x')"), ("debug", "replay"), ("session", "stop", "--all")):
        with pytest.raises(BrowserSkillError) as exc_info:
            client._validate_command(command)
        assert exc_info.value.code == "command_not_allowed"


@pytest.mark.asyncio
async def test_browserskill_navigate_is_read_only_and_stops_session(monkeypatch: pytest.MonkeyPatch) -> None:
    client = BrowserSkillClient(_cfg())
    calls: list[tuple[str, ...]] = []

    async def fake_run(args: tuple[str, ...], timeout: float | None = None) -> dict[str, Any]:
        calls.append(args)
        if args[:2] == ("session", "start"):
            return {"session_id": "session-1"}
        if args[0] == "navigate":
            return {"final_url": "https://example.com/final"}
        if args[0] == "snapshot":
            return {"text": 'heading "Example"\nlink "Docs"', "truncated": False}
        if args[:2] == ("session", "stop"):
            return {"stopped": ["session-1"]}
        raise AssertionError(f"unexpected command: {args}")

    monkeypatch.setattr(client, "_run", fake_run)
    result = await client.navigate("Read this page", start_url="https://example.com")

    assert result["success"] is True
    assert result["provider"] == "browserskill"
    assert result["source_url"] == "https://example.com/final"
    assert [call[0] for call in calls] == ["session", "navigate", "snapshot", "session"]
    assert calls[-1] == ("session", "stop", "session-1")
    assert not any(call[0] in {"click", "fill", "evaluate", "debug"} for call in calls)


@pytest.mark.asyncio
async def test_browserskill_stops_session_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    client = BrowserSkillClient(_cfg())
    calls: list[tuple[str, ...]] = []

    async def fake_run(args: tuple[str, ...], timeout: float | None = None) -> dict[str, Any]:
        calls.append(args)
        if args[:2] == ("session", "start"):
            return {"session_id": "session-2"}
        if args[0] == "navigate":
            return {"final_url": "https://example.com"}
        if args[0] == "snapshot":
            raise BrowserSkillError("snapshot_failed")
        if args[:2] == ("session", "stop"):
            return {"stopped": ["session-2"]}
        raise AssertionError(f"unexpected command: {args}")

    monkeypatch.setattr(client, "_run", fake_run)
    result = await client.navigate("Read this page", start_url="https://example.com")

    assert result["error"] == "snapshot_failed"
    assert calls[-1] == ("session", "stop", "session-2")


@pytest.mark.asyncio
async def test_browserskill_blocks_private_url_before_session(monkeypatch: pytest.MonkeyPatch) -> None:
    client = BrowserSkillClient(_cfg())

    async def unexpected_run(args: tuple[str, ...], timeout: float | None = None) -> dict[str, Any]:
        raise AssertionError(f"command should not run: {args}")

    monkeypatch.setattr(client, "_run", unexpected_run)
    result = await client.navigate("Read this page", start_url="http://127.0.0.1/admin")

    assert result["error"] == "sdb_rejected:ssrf_blocked"


@pytest.mark.asyncio
async def test_browserskill_status_reports_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    client = BrowserSkillClient(_cfg())

    async def fake_run(args: tuple[str, ...], timeout: float | None = None) -> dict[str, Any]:
        assert args == ("status",)
        return {
            "pid": 123,
            "protocol_version": "1.9",
            "compatibility": {"cli_version": "0.5.0"},
            "browsers": [{"instance_id": "chrome-1"}],
            "sessions": [],
        }

    monkeypatch.setattr(client, "_run", fake_run)
    result = await client.status()

    assert result["ready"] is True
    assert result["cli_version"] == "0.5.0"
    assert result["browsers_connected"] == 1


@pytest.mark.asyncio
async def test_browser_navigator_prefers_explicit_browserskill(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_client = SimpleNamespace(
        enabled=True,
        executable="/usr/bin/bsk",
        navigate=lambda *args, **kwargs: None,
    )

    async def fake_navigate(question: str, start_url: str | None = None, max_steps: int = 6) -> dict[str, Any]:
        return {"success": True, "text": "Example page", "urls": [start_url], "source_url": start_url, "steps": 3}

    fake_client.navigate = fake_navigate
    monkeypatch.setattr("app.browser_navigator.browser_skill", fake_client)
    monkeypatch.setattr("app.browser_navigator._record_browsertrace", lambda *args: None)
    navigator = BrowserNavigator(_cfg())

    result = await navigator.navigate("Read this page", start_url="https://example.com")

    assert result.success is True
    assert result.provider == "browserskill"
    assert result.provider_id == "browser-skill"


def test_browserskill_skill_does_not_replace_research_skill() -> None:
    browser_spec = skill_registry.get_by_name("browser-skill")
    research_spec = skill_registry.get_by_task_type("research_qa")

    assert browser_spec is not None
    assert browser_spec.task_type == "browser_automation"
    assert research_spec is not None
    assert research_spec.name == "deep-research"
