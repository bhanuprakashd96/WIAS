from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_SERVICE_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_BROWSER_PYTHON = _SERVICE_ROOT / ".venv-browser" / "bin" / "python"
_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
_URL_RE = re.compile(r"https?://[^\s\)\]>\"'\`]+")


def _browser_from_payload(payload: dict[str, Any]) -> Any:
    from browser_use import Browser

    exe = payload.get("executable_path") or detect_chrome_executable()
    cdp_url = payload.get("cdp_url")
    keep_alive = bool(payload.get("keep_alive", False))
    headless = bool(payload.get("headless", True))
    kind = str(payload.get("kind") or payload.get("browser_kind") or "chromium").lower()
    allowed_domains = [str(domain) for domain in (payload.get("allowed_domains") or []) if str(domain).strip()]
    browser_guards = {
        "allowed_domains": allowed_domains or None,
        "block_ip_addresses": bool(payload.get("block_ip_addresses", True)),
    }
    if cdp_url:
        return Browser(cdp_url=str(cdp_url), keep_alive=keep_alive, **browser_guards)
    if kind == "chrome":
        return Browser(
            "chrome",
            profile=payload.get("profile") or payload.get("chrome_profile") or None,
            headless=headless,
            executable_path=exe,
            keep_alive=keep_alive,
            **browser_guards,
        )
    if kind == "cloud":
        return Browser(
            keep_alive=keep_alive,
            cloud_profile_id=payload.get("cloud_profile_id") or None,
            captcha_solver=False,
            **browser_guards,
        )
    return Browser(
        "chromium",
        headless=headless,
        executable_path=exe,
        user_data_dir=payload.get("user_data_dir") or None,
        keep_alive=keep_alive,
        **browser_guards,
    )


def _load_task_prompt(name: str, fallback: str, **variables: Any) -> str:
    override = os.environ.get("WIS_PROMPTS_DIR", "").strip()
    pdir = Path(override) if override else _PROMPTS_DIR
    path = pdir / f"{name}.md"
    text = fallback
    try:
        if path.is_file():
            raw = path.read_text(encoding="utf-8", errors="ignore")
            cleaned = re.sub(r"^\s*<!--.*?-->\s*", "", raw, count=1, flags=re.DOTALL).strip()
            if cleaned:
                text = cleaned
    except OSError:
        pass
    for k, v in variables.items():
        text = text.replace(f"{{{k}}}", str(v))
    return text

_NAV_TASK = """You are a web navigation and action agent. Complete this task:
{question}
{start}
Write policy: {write_policy}
Rules (hard):
- You may navigate (open pages, click links, scroll, expand sections, paginate, filter/search, open detail panels) and, when the task requires it, fill fields, select options, and submit forms such as booking or order forms.
- When viewing a list (e.g. job openings, products, entries), open or inspect multiple items so you capture real titles, locations, IDs, URLs, and requirements/details — not just page chrome.
- Never enter passwords, OTPs, CVV, UPI PIN, card numbers, or other payment/credential data. Stop and request human takeover for login or payment.
- Never solve or bypass CAPTCHAs, bot checks, or access controls; stop and report the challenge.
- Do not create accounts, post public content, or send messages unless the task explicitly asks for it.
Report: every extracted item in full detail (names/titles, locations, IDs, requirements/specs, dates, exact URLs), every action taken, every URL visited, and any blocker that needs a human."""

_SEARCH_TASK = """You are an autonomous web search and discovery agent.
Find up to {max_results} high-signal, directly relevant web pages for this query:
{query}
{country_note}
{exclude_note}
Rules:
- Start directly by navigating to Yahoo Search (`https://search.yahoo.com/search?p=...`) or directly to the authoritative site URL (e.g. `https://careers.micron.com/careers?query=AI` when searching Micron AI jobs). Avoid DuckDuckGo/Brave if they stall or show bot checks.
- Do NOT try to solve or bypass a CAPTCHA/bot check — immediately use Yahoo Search or the authoritative target domain instead.
- Return real, observed URLs, page titles, and short factual snippets containing concrete details from the rendered page. Never invent URLs."""


def detect_chrome_executable() -> str | None:
    for candidate in (
        os.environ.get("WIS_CHROME_PATH", "").strip(),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def browser_use_python() -> str | None:
    try:
        import browser_use  # noqa: F401
        return sys.executable
    except ImportError:
        pass
    configured = os.environ.get("WIS_BROWSER_PYTHON", "").strip()
    if configured and Path(configured).is_file():
        return configured
    if _DEFAULT_BROWSER_PYTHON.is_file():
        return str(_DEFAULT_BROWSER_PYTHON)
    return None


def _extract_urls_from_text(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for match in _URL_RE.findall(text or ""):
        cleaned = match.rstrip(".,;:!?")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def _extract_text(history: Any) -> str:
    for attr in ("final_result", "extracted_content", "content"):
        value = getattr(history, attr, None)
        if callable(value):
            try:
                value = value()
            except TypeError:
                value = None
        if isinstance(value, str) and value.strip():
            return value[:30000]
        if isinstance(value, list):
            joined = "\n".join(str(v) for v in value if v)
            if joined.strip():
                return joined[:30000]
    return ""


def _extract_urls(history: Any) -> list[str]:
    urls: list[str] = []
    candidates: list[Any] = []
    for attr in ("urls", "visited_urls", "history"):
        value = getattr(history, attr, None)
        if callable(value):
            try:
                value = value()
            except TypeError:
                value = None
        if isinstance(value, list):
            candidates.extend(value)
    for item in candidates:
        if isinstance(item, str):
            urls.append(item)
        elif isinstance(item, dict):
            for key in ("url", "link", "href"):
                if isinstance(item.get(key), str):
                    urls.append(item[key])
                    break
        else:
            url = getattr(item, "url", None)
            if isinstance(url, str):
                urls.append(url)
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _steps(history: Any) -> int:
    for attr in ("number_of_steps", "steps", "n_steps"):
        value = getattr(history, attr, None)
        if callable(value):
            try:
                value = value()
            except TypeError:
                value = None
        if isinstance(value, int):
            return value
        if isinstance(value, list):
            return len(value)
    return 0


async def _run_navigate_in_process(payload: dict[str, Any]) -> dict[str, Any]:
    from pydantic import BaseModel, Field
    from browser_use import Agent, Browser
    try:
        from browser_use.llm import ChatOpenAI
    except ImportError:
        from langchain_openai import ChatOpenAI  # type: ignore

    llm = ChatOpenAI(
        base_url=payload["base_url"],
        api_key=payload["api_key"],
        model=payload["model"],
        temperature=0.0,
    )
    start_url = payload.get("start_url")
    task = _load_task_prompt(
        "browser_navigate",
        _NAV_TASK,
        question=str(payload.get("question") or "")[:2000],
        start=f"Start at: {start_url}" if start_url else "Choose an appropriate starting page.",
        write_policy=(
            "User-authorized, task-specific writes are enabled only on the explicit target origin."
            if payload.get("allow_writes")
            else "Read/navigation only; do not submit or mutate website state."
        ),
    )

    class Finding(BaseModel):
        title: str
        detail: str
        url: str = ""

    class NavigationOutput(BaseModel):
        completed: bool
        summary: str
        findings: list[Finding] = Field(default_factory=list)
        limitations: list[str] = Field(default_factory=list)

    browser = _browser_from_payload(payload)
    max_steps = max(3, min(int(payload.get("max_steps") or 16), 40))
    timeout = max(15, min(int(payload.get("agent_timeout") or 75), 900))
    agent = Agent(
        task=task,
        llm=llm,
        browser=browser,
        output_model_schema=NavigationOutput,
        reasoning="high",
        judge=True,
        judge_context="Check that the requested browser task is complete, findings are directly observed, and URLs are in the actual visited URL list.",
    )
    history = await agent.run(max_steps=max_steps, timeout=timeout)
    urls = _extract_urls(history)
    structured = getattr(history, "structured_output", None)
    if structured is None:
        return {
            "success": False,
            "status": str(getattr(history, "status", "error")),
            "error": "structured_output_missing",
            "summary": _extract_text(history),
            "findings": [],
            "limitations": ["Browser-Use did not return the required structured result."],
            "urls": urls,
            "source_url": urls[-1] if urls else None,
            "steps": _steps(history),
        }

    findings = [item.model_dump() for item in structured.findings]
    visited = set(urls)
    findings = [item for item in findings if not item["url"] or item["url"] in visited]
    is_done = bool(history.is_done())
    reported_success = history.is_successful()
    success = bool(structured.completed and is_done and reported_success is not False)
    text = _extract_text(history)
    return {
        "success": success,
        "status": str(getattr(history, "status", "error")),
        "summary": str(structured.summary or "").strip(),
        "findings": findings,
        "limitations": [str(item) for item in structured.limitations],
        "text": text[:30000],
        "urls": urls,
        "source_url": urls[-1] if urls else None,
        "steps": _steps(history),
        "degraded": [] if success else ["browser_task_incomplete"],
    }


async def _run_search_in_process(payload: dict[str, Any]) -> dict[str, Any]:
    from pydantic import BaseModel
    from browser_use import Agent, Browser
    try:
        from browser_use.llm import ChatOpenAI
    except ImportError:
        from langchain_openai import ChatOpenAI  # type: ignore

    class _Hit(BaseModel):
        url: str
        title: str
        snippet: str = ""

    class _SearchOut(BaseModel):
        results: list[_Hit]

    llm = ChatOpenAI(
        base_url=payload["base_url"],
        api_key=payload["api_key"],
        model=payload["model"],
        temperature=0.0,
    )
    max_results = max(1, min(int(payload.get("max_results") or 8), 15))
    country = str(payload.get("country") or "").strip()
    exclude = [str(d).strip() for d in (payload.get("exclude_domains") or []) if str(d).strip()]
    task = _load_task_prompt(
        "browser_search",
        _SEARCH_TASK,
        max_results=max_results,
        query=str(payload.get("query") or "")[:500],
        country_note=f"Market/country context: {country}." if country else "",
        exclude_note=f"Exclude domains: {', '.join(exclude[:15])}." if exclude else "",
    )
    browser = _browser_from_payload(payload)
    max_steps = max(3, int(payload.get("max_steps") or 6))
    agent = Agent(task=task, llm=llm, browser=browser, judge=False, output_model_schema=_SearchOut)
    history = await agent.run(max_steps=max_steps)

    hits: list[dict[str, str]] = []
    structured = getattr(history, "structured_output", None)
    if structured is not None and getattr(structured, "results", None):
        for item in structured.results:
            url = str(getattr(item, "url", "") or "").strip()
            if url.startswith("http"):
                hits.append(
                    {
                        "url": url,
                        "title": str(getattr(item, "title", "") or url),
                        "snippet": str(getattr(item, "snippet", "") or ""),
                    }
                )
    if not hits:
        text = _extract_text(history)
        try:
            parsed = json.loads(text)
            for item in parsed.get("results") or []:
                if isinstance(item, dict) and str(item.get("url") or "").startswith("http"):
                    hits.append(
                        {
                            "url": str(item["url"]),
                            "title": str(item.get("title") or item["url"]),
                            "snippet": str(item.get("snippet") or ""),
                        }
                    )
        except Exception:
            for url in _extract_urls_from_text(text):
                hits.append({"url": url, "title": url, "snippet": ""})
    return {"results": hits[:max_results]}


async def run_browser_task(mode: str, payload: dict[str, Any], timeout: float = 90.0) -> dict[str, Any]:
    from app.browser_sandbox import run_sandboxed
    from app.browser_sessions.network_guard import NetworkGuard
    from app.browser_sessions.proxy_policy import ProxyPolicy
    from app.config import settings

    if not settings.browser_use_sandbox_enabled:
        return {"error": "browser_use_agent_disabled"}

    session_id = str(payload.get("session_id") or "sandbox-agent")
    allow_writes = bool(payload.get("allow_writes")) and not settings.browser_sandbox_readonly
    target = urlsplit(str(payload.get("start_url") or ""))
    if allow_writes and (target.scheme not in {"http", "https"} or not target.netloc):
        return {"error": "browser_write_target_required"}
    guard = NetworkGuard()
    configured_fixture = urlsplit(settings.browser_fixture_origin)
    task_target = urlsplit(str(payload.get("start_url") or ""))
    fixture_origins = ()
    if configured_fixture.scheme and configured_fixture.netloc == task_target.netloc and configured_fixture.scheme == task_target.scheme:
        fixture_origins = (f"{configured_fixture.scheme}://{configured_fixture.netloc}",)
    target_origin = f"{target.scheme}://{target.netloc}" if target.scheme and target.netloc else ""
    proxy = guard.start(
        session_id,
        ProxyPolicy(
            session_id=session_id,
            mode="agent_write" if allow_writes else "agent_readonly",
            fixture_origins=fixture_origins,
            human_origins=(target_origin,) if allow_writes else (),
            allow_mutations=allow_writes,
        ),
    )
    try:
        proxy_address = proxy.http_url
        # Keep the model endpoint reachable; only public web reads are allowed by
        # the guard. The scoped cdp_url is supplied by the caller.
        result = await asyncio.to_thread(
            run_sandboxed, mode, payload, proxy_address, timeout
        )
    finally:
        guard.stop(proxy)
    return result


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("navigate", "search"), required=True)
    args = parser.parse_args()
    payload = json.loads(sys.stdin.read() or "{}")
    if args.mode == "search":
        out = asyncio.run(_run_search_in_process(payload))
    else:
        out = asyncio.run(_run_navigate_in_process(payload))
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    _main()
