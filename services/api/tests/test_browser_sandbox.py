from __future__ import annotations

import asyncio

from app import runtime_readiness
from app.browser_runner import run_browser_task
from app.browser_sandbox import build_bwrap_args
from app.config import settings


def test_run_browser_task_returns_disabled_when_flag_off():
    settings.browser_use_sandbox_enabled = False
    result = asyncio.run(run_browser_task("navigate", {"question": "x"}))
    assert result == {"error": "browser_use_agent_disabled"}


def test_bwrap_args_mask_secrets_and_set_proxy():
    argv = build_bwrap_args(
        "navigate", "http://127.0.0.1:8123", {"cdp_url": "ws://127.0.0.1:1/a"}
    )
    joined = " ".join(argv)
    # Read-only root + scratch tmp, no host network isolation so the guard is reachable.
    assert "--ro-bind" in argv
    rb = argv[argv.index("--ro-bind") : argv.index("--ro-bind") + 3]
    assert rb == ["--ro-bind", "/", "/"]
    assert "--tmpfs" in argv and argv[argv.index("--tmpfs") + 1] == "/tmp"
    assert "--unshare-pid" in argv
    # Proxy is forced through NetworkGuard.
    assert "HTTPS_PROXY=http://127.0.0.1:8123" in joined
    assert "HTTP_PROXY=http://127.0.0.1:8123" in joined
    # Host secrets are masked.
    assert any(".env" in a for a in argv)
    assert any("wis.db" in a for a in argv)
    # The agent entrypoint reads the scoped payload on stdin.
    assert "-m" in argv and "app.browser_runner" in argv
    assert argv[-2] == "--mode"
    assert argv[-1] == "navigate"


def test_readiness_reports_bwrap_and_optin_state():
    settings.browser_use_sandbox_enabled = False
    report = runtime_readiness.readiness_report()
    assert report["components"]["bwrap"]["available"] is True
    assert report["browser_use_agent"]["enabled"] is False
    assert report["browser_use_agent"]["sandbox_enabled"] is False

    settings.browser_use_sandbox_enabled = True
    try:
        report = runtime_readiness.readiness_report()
        assert report["browser_use_agent"]["enabled"] is True
        assert report["browser_use_agent"]["sandbox_enabled"] is True
    finally:
        settings.browser_use_sandbox_enabled = False
