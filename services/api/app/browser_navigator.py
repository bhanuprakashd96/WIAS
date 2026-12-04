from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .browser_skill import browser_skill
from .config import settings
from .sdb import SDBProposal, sdb_verifier

logger = logging.getLogger("wis.browser_navigator")


@dataclass(slots=True)
class NavResult:
    success: bool
    text: str
    urls: list[str]
    source_url: str | None
    steps: int
    degraded: list[str] = field(default_factory=list)
    trace_id: str | None = None
    provider: str = "browser_use"

    @property
    def provider_id(self) -> str:
        return "browser-skill" if self.provider == "browserskill" else self.provider.replace("_", "-")


def _record_browsertrace(question: str, start_url: str | None, result: dict[str, Any]) -> str | None:
    if not getattr(settings, "wis_browsertrace_enabled", True):
        return None
    try:
        from browsertrace import Tracer

        tracer = Tracer(home=Path(settings.data_dir) / "browsertrace")
        with tracer.run(name=f"wis-nav:{question[:60]}") as run:
            urls = result.get("urls") or ([start_url] if start_url else [])
            for idx, u in enumerate(urls[:15]):
                run.step(
                    action="navigate" if idx == 0 else "visit",
                    url=str(u),
                    model_input=question[:300] if idx == 0 else "",
                    model_output=str(result.get("text") or "")[:600] if idx == len(urls[:15]) - 1 else "",
                    status="ok" if result.get("success") else "error",
                    error=str(result.get("error") or ""),
                )
            return getattr(run, "id", None) or getattr(run, "run_id", None)
    except Exception as exc:  # noqa: BLE001
        logger.debug("browsertrace skipped: %s", exc)
        return None


def _nav_result(
    data: dict[str, Any],
    start_url: str | None,
    trace_id: str | None = None,
    provider: str = "browser_use",
    extra_degraded: list[str] | None = None,
) -> NavResult:
    text = str(data.get("text") or "")[:30000]
    urls = [str(u) for u in (data.get("urls") or []) if str(u).strip()]
    source = str(data.get("source_url") or "") or (urls[-1] if urls else start_url)
    steps = int(data.get("steps") or 0)
    success = bool(data.get("success")) and bool(text.strip())
    degraded = list(extra_degraded or []) + list(data.get("degraded") or [])
    if not success and "browser_nav_no_content" not in degraded:
        degraded.append("browser_nav_no_content")
    return NavResult(success, text, urls, source, steps, [] if success else degraded, trace_id, provider)


class BrowserNavigator:
    """Read-only browser navigation through BrowserSkill or Browser-Use with an SDB gate."""

    def __init__(self, cfg: Any = None) -> None:
        self.cfg = cfg or settings

    @property
    def provider(self) -> str:
        selected = str(getattr(self.cfg, "wis_browser_nav_provider", "auto") or "auto").lower()
        return selected if selected in {"auto", "browser_use", "browserskill"} else "auto"

    @property
    def enabled(self) -> bool:
        if not getattr(self.cfg, "wis_browser_nav_enabled", True):
            return False
        if self.provider == "browserskill":
            return browser_skill.enabled and browser_skill.executable is not None
        if self.provider == "browser_use":
            return False
        return browser_skill.enabled and browser_skill.executable is not None

    async def navigate(self, question: str, start_url: str | None = None, max_steps: int = 10) -> NavResult:
        if not self.enabled:
            code = "browserskill_disabled" if self.provider == "browserskill" else "browser_nav_disabled"
            return NavResult(False, "", [], start_url, 0, [code])
        if start_url:
            verdict = sdb_verifier.verify(
                SDBProposal(verb="navigate", url=start_url, autonomy=getattr(self.cfg, "autonomy_level", "A4"))
            )
            if not verdict.accepted:
                logger.warning("SDB blocked browser navigation (%s): %s", start_url, verdict.reason)
                return NavResult(False, "", [], start_url, 0, [f"sdb_rejected:{verdict.code}"])
        if self.provider == "browserskill" and not start_url:
            return NavResult(False, "", [], None, 0, ["browserskill_start_url_required"])

        fallback_degraded: list[str] = []
        if start_url and self.provider in {"auto", "browserskill"} and browser_skill.enabled and browser_skill.executable:
            data = await browser_skill.navigate(question, start_url=start_url, max_steps=max_steps)
            trace_id = _record_browsertrace(question, start_url, data)
            if not data.get("error"):
                return _nav_result(data, start_url, trace_id, "browserskill")
            code = str(data.get("error") or "browserskill_failed")
            logger.warning("BrowserSkill navigation degraded (%s)", code)
            if self.provider == "browserskill":
                return NavResult(False, "", [], start_url, 0, [code], trace_id, "browserskill")
            fallback_degraded.append(code)

        return NavResult(False, "", [], start_url, 0, fallback_degraded + ["browser_nav_disabled"])


browser_navigator = BrowserNavigator()
