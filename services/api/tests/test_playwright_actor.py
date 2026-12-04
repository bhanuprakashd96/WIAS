from __future__ import annotations

import pytest

from app.browser_sessions.local_runtime import LocalBrowserRuntime
from app.browser_sessions.models import BrowserProfile
from app.browser_sessions.playwright_actor import BrowserAction, PlaywrightActor
from app.runtime_readiness import readiness_report


def _profile() -> BrowserProfile:
    return BrowserProfile(
        id="bprof_actor",
        owner_id="local",
        domain="example.com",
        account_label="Actor",
        account_hash="acct",
        retain=False,
        status="ready",
        created_at="2026-01-01T00:00:00+00:00",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def test_actor_does_not_expose_arbitrary_javascript_evaluation() -> None:
    actor = PlaywrightActor()

    assert not hasattr(actor, "evaluate")
    with pytest.raises(ValueError):
        actor.execute(BrowserAction(kind="eval", value="alert(1)"))


@pytest.mark.skipif(
    not readiness_report()["components"]["chrome"]["available"] or not readiness_report()["components"]["playwright"]["available"],
    reason="local Chrome or Playwright unavailable",
)
def test_real_headless_chrome_fill_snapshot_detach_and_stop(tmp_path) -> None:
    runtime = LocalBrowserRuntime(profile_root=tmp_path / "profiles")
    handle = runtime.start(_profile(), headless=True)
    actor = PlaywrightActor()
    try:
        actor.connect(handle)
        navigated = actor.execute(
            BrowserAction(
                kind="navigate",
                url="data:text/html,<html><body><input id='name' value=''></body></html>",
            )
        )
        assert navigated.success is True
        assert navigated.url.startswith("data:text/html")

        filled = actor.execute(BrowserAction(kind="fill", target="#name", value="Ada"))
        assert filled.success is True
        observed = actor.execute(BrowserAction(kind="snapshot", target="#name"))
        assert observed.success is True
        assert observed.value == "Ada"
        assert "textbox" in observed.snapshot
        assert "Ada" in observed.snapshot

        actor.detach()
        assert handle.process.poll() is None
    finally:
        actor.detach()
        runtime.stop(handle)

    assert handle.process.poll() is not None


@pytest.mark.skipif(
    not readiness_report()["components"]["chrome"]["available"] or not readiness_report()["components"]["playwright"]["available"],
    reason="local Chrome or Playwright unavailable",
)
def test_download_action_captures_file(tmp_path) -> None:
    runtime = LocalBrowserRuntime(profile_root=tmp_path / "profiles")
    handle = runtime.start(_profile(), headless=True)
    actor = PlaywrightActor()
    destination = tmp_path / "ticket.txt"
    try:
        actor.connect(handle)
        actor.execute(
            BrowserAction(
                kind="navigate",
                url="data:text/html,<a id='download' download='ticket.txt' href='data:text/plain,hello'>Download</a>",
            )
        )
        downloaded = actor.execute(BrowserAction(kind="download", target="#download", path=str(destination)))
        assert downloaded.success is True
        assert destination.read_text() == "hello"
    finally:
        actor.detach()
        runtime.stop(handle)
