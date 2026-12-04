from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

from .llm import llm
from .prompts_loader import load_prompt

logger = logging.getLogger("wis.browser_hardening")

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_AUTH_WRITE_ALLOWLIST = ("/api/search", "/graphql")  # overridden dynamically if needed


def state_fingerprint(url: str, interactive_dom_text: str, action_sig: str = "") -> str:
    """Compute a compact fingerprint over canonical URL + interactive DOM digest."""
    parts = urlsplit(url or "")
    canon = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/").lower()
    norm_dom = re.sub(r"\s+", " ", (interactive_dom_text or "")[:6000]).strip().lower()
    raw = f"{canon}|{hashlib.sha256(norm_dom.encode('utf-8', 'ignore')).hexdigest()[:16]}|{action_sig[:80]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


@dataclass(slots=True)
class RecoveryDecision:
    strategy: str
    reason: str
    next_hint: str


class TrajectoryGuard:
    """3-strike Trajectory Fingerprint loop breaker + Reflection node."""

    def __init__(self, threshold: int = 3) -> None:
        self.threshold = max(2, int(threshold))
        self.history: list[tuple[str, str, str]] = []
        self.counts: dict[str, int] = {}

    def record(self, url: str, interactive_dom_text: str, action_sig: str = "") -> tuple[bool, str]:
        fp = state_fingerprint(url, interactive_dom_text, action_sig)
        self.history.append((fp, url, action_sig))
        self.counts[fp] = self.counts.get(fp, 0) + 1
        if self.counts[fp] >= self.threshold:
            return True, fp
        if len(self.history) >= self.threshold and len({h[0] for h in self.history[-self.threshold :]}) == 1:
            return True, fp
        return False, fp

    async def reflect(self, recent_error: str = "") -> RecoveryDecision:
        sys_prompt = load_prompt(
            "recovery_reflector",
            "Choose one recovery strategy: dismiss_overlay, switch_locator, use_xhr_api, reload_reset, escalate_hitl. Return JSON.",
        )
        trace = "\n".join(f"- step={i+1} url={u} action={a} fp={fp}" for i, (fp, u, a) in enumerate(self.history[-6:]))
        data = await llm.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"<trajectory_state>\n{trace}\nerror={recent_error[:300]}\n</trajectory_state>"},
            ],
            temperature=0.0,
            max_tokens=250,
        )
        if isinstance(data, dict) and data.get("strategy"):
            return RecoveryDecision(
                strategy=str(data.get("strategy") or "escalate_hitl"),
                reason=str(data.get("reason") or "Repeated identical browser state")[:200],
                next_hint=str(data.get("next_hint") or "")[:200],
            )
        return RecoveryDecision(
            strategy="escalate_hitl",
            reason=f"Loop breaker tripped after {self.threshold} identical states.",
            next_hint="Escalate to user clarification or Steel Live View.",
        )


def attach_xhr_sniffer(page: Any, out_endpoints: list[dict[str, Any]], limit: int = 20) -> None:
    """CUGA-pattern passive Playwright response listener capturing clean JSON API endpoints."""

    async def _on_response(response: Any) -> None:
        if len(out_endpoints) >= limit:
            return
        try:
            req = response.request
            if getattr(req, "resource_type", "") not in {"xhr", "fetch"}:
                return
            if response.status != 200:
                return
            ctype = (response.headers.get("content-type") or "").lower()
            if "json" not in ctype:
                return
            url = str(response.url or "")
            if any(bad in url.lower() for bad in ("analytics", "telemetry", "sentry", "doubleclick", "pixel")):
                return
            body = await response.text()
            if len(body) < 80 or len(body) > 400_000:
                return
            out_endpoints.append({"url": url, "method": getattr(req, "method", "GET"), "sample": body[:3000]})
        except Exception:  # noqa: BLE001
            pass

    page.on("response", _on_response)


async def install_write_interceptor(
    context: Any,
    is_write_unlocked: Callable[[str, str], bool],
    blocked_log: list[dict[str, str]] | None = None,
) -> None:
    """ClawBench-pattern Playwright route interceptor halting unapproved HTTP mutations."""

    async def _handle_route(route: Any) -> None:
        req = route.request
        method = str(getattr(req, "method", "GET") or "GET").upper()
        url = str(getattr(req, "url", "") or "")
        if method in _WRITE_METHODS and not is_write_unlocked(method, url):
            if blocked_log is not None:
                blocked_log.append({"method": method, "url": url})
            await route.abort("blockedbyclient")
            return
        await route.continue_()

    await context.route("**/*", _handle_route)


async def resolve_semantic_locator(page: Any, target: str) -> Any:
    """Resolve semantic locators across main frame + nested iframes cleanly (avoid brittle XPath)."""
    raw = (target or "").strip()
    roots = [page]
    try:
        for frame in getattr(page, "frames", [])[1:8]:
            roots.append(frame)
    except Exception:
        pass

    for root in roots:
        for getter in (
            lambda r: r.get_by_label(raw, exact=False),
            lambda r: r.get_by_placeholder(raw, exact=False),
            lambda r: r.get_by_role("button", name=raw),
            lambda r: r.get_by_role("link", name=raw),
            lambda r: r.get_by_text(raw, exact=False),
        ):
            try:
                loc = getter(root).first
                if await loc.count() > 0:
                    return loc
            except Exception:
                continue
    return page.locator(raw).first


async def stale_safe_action(action_fn: Callable[[], Awaitable[Any]], retries: int = 2) -> Any:
    """Retry Playwright web-first actions if SPA hydration detaches an element mid-flight."""
    last_exc: Exception | None = None
    for attempt in range(max(1, retries + 1)):
        try:
            return await action_fn()
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).lower()
            last_exc = exc
            if attempt < retries and any(k in msg for k in ("detached", "stale", "intercepted", "not attached")):
                continue
            raise
    if last_exc:
        raise last_exc


async def select_combobox_option(page: Any, trigger_label: str, option_text: str) -> None:
    """Handle React Select / MUI / Radix body-portaled dynamic comboboxes cleanly."""
    trigger = page.get_by_role("combobox", name=trigger_label).first
    if await trigger.count() == 0:
        trigger = await resolve_semantic_locator(page, trigger_label)
    await trigger.click()
    option = page.get_by_role("option", name=option_text).first
    await option.wait_for(state="visible", timeout=5000)
    await option.click()


async def fill_datepicker_safe(page: Any, selector_or_label: str, iso_date: str) -> None:
    """Fill native or readonly SPA date inputs cleanly with input/change event dispatch."""
    loc = await resolve_semantic_locator(page, selector_or_label)
    readonly = await loc.get_attribute("readonly")
    if readonly is not None:
        await loc.evaluate(
            "(el, val) => { el.removeAttribute('readonly'); el.value = val; el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); }",
            iso_date,
        )
    else:
        await loc.fill(iso_date)


async def capture_download(page: Any, trigger_fn: Callable[[], Awaitable[Any]], out_dir: Path) -> Path:
    """Wrap export/receipt clicks in page.expect_download() storing verified artifacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    async with page.expect_download(timeout=30000) as dl_info:
        await trigger_fn()
    download = await dl_info.value
    suggested = re.sub(r"[^A-Za-z0-9._-]", "_", download.suggested_filename or "download.bin")
    dest = out_dir / suggested
    await download.save_as(str(dest))
    return dest
