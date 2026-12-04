from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import urlparse

from . import db
from .actuator import actuator
from .config import settings
from .coverage import evaluate_coverage, query_country
from .dkg import dkg
from .freshness import assess as freshness_assess
from .intent import intent
from .llm import llm
from .media_search import attach_relevant_media
from .models import Anchor, Answer, Claim, ClaimCluster, Coverage, DiagramSpec, GeoPoint, ReportSection, Source, TaskSpec, TimelineItem, ViewSpec, new_id
from .pipeline import ClaimClusterer, CollectionStats, run_extraction
from .recursive_crawler import RecursiveCrawlerSubagent
from .prompts_loader import load_prompt
from .browser_navigator import browser_navigator
from .depth_breadth import DepthBreadthAgent
from .deep_agent import WISDeepAgent
from .recipes import registry as recipe_registry
from .resource_selector import ResourceSelector
from .runtime_readiness import readiness_report
from .scrape_export import ScrapeExportSubagent
from .site_crawler import SiteCrawler
from .task_classifier import TaskClassification, task_classifier
from .planner import planner
from .response_planner import SECTION_TITLES, layout_for, planner_agent
from .safety import safety
from .sanitizer import sanitize_markdown
from .session_pool import session_pool
from .sdb import SDBProposal, sdb_verifier
from .url_safety import has_sensitive_url_data, redact_sensitive_urls
from .sources.base import canonical_url
from .sources.final import FinalSearch
from .secure_inputs import redact_text
from .wigolo_client import WigoloClient
from .workflows import WorkflowManager, workflow_manager

logger = logging.getLogger("wis.engine")

_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "with", "that", "this", "from",
    "have", "has", "had", "not", "but", "you", "your", "its", "their", "they",
    "can", "will", "would", "should", "could", "about", "into", "than", "then",
    "there", "these", "those", "when", "what", "which", "who", "how", "why",
    "use", "used", "using", "also", "more", "most", "some", "such", "only",
}

_AUTHORITATIVE = {
    "usgs", "emsc", "gdacs", "nws", "who", "cdc", "cisa_kev", "nvd", "gleif", "realtime",
}

_EXTERNAL_SITE_RE = re.compile(
    r"\b(bookmyshow|paytm|district|fandango|amc|pvr|inox|makemytrip|irctc|zomato|swiggy|amazon|flipkart)\b",
    re.IGNORECASE,
)

_EXTERNAL_SITE_HOME = {
    "bookmyshow": "https://in.bookmyshow.com/",
    "paytm": "https://paytm.com/",
    "district": "https://www.district.in/",
    "fandango": "https://www.fandango.com/",
    "amc": "https://www.amctheatres.com/",
    "pvr": "https://www.pvrcinemas.com/",
    "inox": "https://www.inoxmovies.com/",
    "makemytrip": "https://www.makemytrip.com/",
    "irctc": "https://www.irctc.co.in/",
    "zomato": "https://www.zomato.com/",
    "swiggy": "https://www.swiggy.com/",
    "amazon": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/",
}

_DISCOVERY_QUESTION_SUFFIX = " find current showtimes, ticket availability, and booking options"


def _published(doc: dict) -> str | None:
    value = doc.get("published") or doc.get("published_date") or doc.get("date")
    return str(value) if value else None


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", text.lower())
    return {w for w in words if w not in _STOPWORDS}


def _sentences(text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for match in re.finditer(r"[^.!?\n]{20,}?[.!?]?", text):
        sentence = match.group().strip()
        if len(sentence) < 20:
            continue
        start = match.start() + match.group().find(sentence)
        out.append((sentence, start, start + len(sentence)))
        if len(out) >= 400:
            break
    return out


def _best_anchor(claim: str, docs: list[dict]) -> tuple[Anchor | None, float, dict | None]:
    claim_tokens = _tokens(claim)
    if not claim_tokens or not docs:
        return None, 0.0, None
    best: tuple[float, dict, str, int, int] | None = None
    for doc in docs:
        for sentence, start, end in _sentences(doc["markdown"]):
            score = len(claim_tokens & _tokens(sentence)) / len(claim_tokens)
            if best is None or score > best[0]:
                best = (score, doc, sentence, start, end)
            if score >= 0.85:
                break
    if best is None:
        return None, 0.0, None
    score, doc, sentence, start, end = best
    if score < 0.08:
        first = docs[0]["markdown"].strip()
        quote = first[:280]
        if not quote:
            return None, 0.0, None
        doc = docs[0]
        sentence, start, end = quote, 0, len(quote)
        score = 0.0
    if len(sentence) > 480:
        sentence = sentence[:480]
        end = start + len(sentence)
    confidence = 0.35 + min(score, 1.0) * 0.6
    return Anchor(source_id=doc["source_id"], quote=sentence, start=start, end=end), confidence, doc


def _supporting(claim: str, docs: list[dict], anchor_doc: dict | None) -> list[dict]:
    claim_tokens = _tokens(claim)
    if not claim_tokens:
        return [anchor_doc] if anchor_doc else []
    threshold = max(2, len(claim_tokens) // 3)
    supporting: list[dict] = []
    for doc in docs:
        if len(claim_tokens & _tokens(doc["markdown"])) >= threshold:
            supporting.append(doc)
    if anchor_doc is not None and all(doc["source_id"] != anchor_doc["source_id"] for doc in supporting):
        supporting.append(anchor_doc)
    return supporting


def format_answer(answer: Answer | dict[str, Any]) -> str:
    """Render an evidence-grounded answer as plain Markdown text."""
    data = answer.model_dump() if isinstance(answer, Answer) else answer
    title = str(data.get("title") or "").strip()
    confidence = str(data.get("confidence") or "low").title()
    sources = data.get("sources") or []
    query_type = str(data.get("query_type") or "research").replace("_", " ").title()

    lines: list[str] = []
    if title:
        lines += [f"# {title}", ""]
    lines += [f"**Confidence:** {confidence}  ·  **Sources:** {len(sources)}  ·  **Format:** {query_type}", ""]
    degraded_notes = {
        "direct_answer_no_live_evidence": "This concise answer uses general knowledge and is not verified against live sources.",
        "browser_task_incomplete": "The browser task did not confirm completion; verify the result against the visited pages.",
        "browser_task_no_verified_pages": "The browser agent did not return a verifiable visited page.",
        "browser_write_requires_approval": "This browser action needs an approved action workflow before it can continue.",
        "browser_navigation_blocked": "The requested page did not pass WIS navigation safety checks.",
        "browser_url_redacted": "The requested URL contained sensitive data and was not sent to Browser-Use.",
        "browser_task_failed": "The browser task stopped before producing a verified result.",
        "single_source_claims": "Some findings rely on a single source and are not independently corroborated.",
    }
    notes = list(dict.fromkeys(degraded_notes[reason] for reason in (data.get("degraded") or []) if reason in degraded_notes))
    if notes:
        lines += [f"> **Verification note:** {note}" for note in notes] + [""]

    sections = data.get("sections") or []
    if sections:
        for sec in sections:
            heading = str(sec.get("title") or sec.get("id") or "Section").strip()
            body = str(sec.get("body") or "").strip()
            sec_bullets = [str(b).strip() for b in (sec.get("bullets") or []) if str(b).strip()]
            if not body and not sec_bullets:
                continue
            lines += [f"## {heading}", ""]
            if body:
                lines += [body, ""]
            if sec_bullets:
                lines += [f"- {item}" for item in sec_bullets] + [""]
    else:
        tldr = str(data.get("tldr") or "").strip()
        lines += ["## Summary", tldr or "No verified answer available.", ""]
        analysis = str(data.get("analysis") or "").strip()
        if analysis:
            lines += ["## Analysis", analysis, ""]
        claims_by_text = {c.get("text"): c for c in data.get("claims", [])}
        bullets = data.get("bullets", [])
        if bullets:
            lines += ["## Findings", ""]
            for index, bullet in enumerate(bullets, 1):
                claim = claims_by_text.get(bullet) or {}
                refs = sorted({str(a.get("source_id")) for a in claim.get("anchors", []) if a.get("source_id")})
                suffix = f" [{', '.join(refs)}]" if refs else ""
                if claim and not claim.get("verified", False):
                    suffix += " (single-source)"
                lines.append(f"{index}. {bullet}{suffix}")
            lines.append("")

    for table in data.get("tables") or []:
        cols = [str(c) for c in (table.get("columns") or [])]
        rows = table.get("rows") or []
        if cols and rows:
            if table.get("title"):
                lines += [f"### {table['title']}", ""]
            lines.append("| " + " | ".join(cols) + " |")
            lines.append("| " + " | ".join("---" for _ in cols) + " |")
            for row in rows[:25]:
                cells = [str(c).replace("\n", " ").replace("|", "/") for c in row]
                while len(cells) < len(cols):
                    cells.append("")
                lines.append("| " + " | ".join(cells[: len(cols)]) + " |")
            lines.append("")

    for diag in data.get("diagrams") or []:
        mermaid = str(diag.get("mermaid") or "").strip()
        if mermaid:
            if diag.get("title"):
                lines += [f"### {diag['title']}", ""]
            lines += ["```mermaid", mermaid, "```", ""]

    for chart in data.get("charts") or []:
        series = chart.get("series") or []
        if series:
            if chart.get("title"):
                lines += [f"### {chart['title']} ({chart.get('kind') or 'bar'})", ""]
            lines += ["| Label | Value |", "| --- | --- |"]
            for pt in series[:20]:
                if isinstance(pt, dict):
                    lines.append(f"| {pt.get('label', '')} | {pt.get('value', '')} |")
            lines.append("")

    timeline = data.get("timeline") or []
    if timeline:
        lines += ["## Timeline", ""]
        for item in timeline:
            date = str(item.get("date") or "").strip()
            event = str(item.get("event") or "").strip()
            if event:
                lines.append(f"- {date + ' — ' if date else ''}{event}")
        lines.append("")

    recommendations = [str(x) for x in (data.get("suggestions") or []) if str(x).strip()]
    if not sections and recommendations:
        lines += ["## Recommendations", ""] + [f"- {item}" for item in recommendations] + [""]

    coverage = data.get("coverage") or {}
    gaps = coverage.get("gaps") or []
    if not sections and gaps:
        lines += ["## Limitations & Gaps", ""] + [f"- {item}" for item in gaps] + [""]

    if sources:
        lines += ["## Sources", ""]
        for source in sources:
            lines.append(f"- [{source.get('id')}] {source.get('title') or source.get('url')} — {source.get('url')}")
        lines.append("")

    media = data.get("media") or []
    if media:
        lines += ["## Media & Attached Documents", ""]
        for item in media[:14]:
            kind = str(item.get("type") or "link").upper()
            m_title = str(item.get("title") or item.get("url") or "").strip()
            m_url = str(item.get("url") or "").strip()
            if m_url:
                lines.append(f"- [{kind}] {m_title} — {m_url}")
        lines.append("")
    return "\n".join(lines).strip()


def _is_spa_shell(markdown: str, url: str = "") -> bool:
    text = (markdown or "").strip()
    if len(text) < 80:
        return True
    head = text[:1200].lower()
    if '"themeoptions"' in head or '"pcsx-' in head or "__next_data__" in head:
        return True
    if "enable javascript" in head or "javascript is required" in head:
        return True
    if text.lstrip().startswith(("`{", "{")) and '"themeoptions"' in text[:3000].lower():
        return True
    return False


_WALLED_AGGREGATORS = ("linkedin.com", "indeed.com", "glassdoor.com", "ziprecruiter.com", "naukri.com")


def _is_walled_aggregator(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in _WALLED_AGGREGATORS)


def _choose_deep_target(question: str, best_url: str | None, docs: dict[str, dict]) -> str | None:
    q = question.lower()
    wants_jobs = any(w in q for w in ("job", "jobs", "opening", "openings", "career", "careers", "hiring", "role", "roles"))
    if wants_jobs:
        for url in docs:
            u = url.lower()
            if not _is_walled_aggregator(url) and any(
                marker in u for marker in ("careers.", "jobs.", "eightfold.ai", "myworkdayjobs.com", "greenhouse.io", "lever.co", "/careers/job", "/careers?")
            ):
                return url
        for url in docs:
            if not _is_walled_aggregator(url) and ("career" in url.lower() or "/jobs" in url.lower()):
                return url
        for doc in docs.values():
            for match in re.findall(r"https?://[^\s\)\]>\"']+", str(doc.get("markdown") or "")):
                m = match.lower()
                if not _is_walled_aggregator(match) and any(
                    marker in m for marker in ("careers.", "eightfold.ai", "myworkdayjobs.com", "greenhouse.io", "lever.co")
                ):
                    return match.rstrip(".,;:!?")
    if best_url and not _is_walled_aggregator(best_url):
        return best_url
    for url in docs:
        if not _is_walled_aggregator(url):
            return url
    return best_url


def _map_requested(question: str) -> bool:
    q = (question or "").lower()
    return any(
        term in q
        for term in (
            "show on map",
            "map this",
            "show map",
            "on a map",
            "route",
            "itinerary",
            "trip to",
            "travel to",
            "plan a trip",
            "where is",
            "where are",
            "locations",
            "location",
            "attractions",
        )
    )


class RunEngine:
    """Agentic orchestration over deterministic source adapters + LightRAG."""

    def __init__(self) -> None:
        self.wigolo = WigoloClient()
        self.final_search = FinalSearch(self.wigolo)
        self.resource_selector = ResourceSelector(llm)
        self.depth_breadth = DepthBreadthAgent(llm)
        self.deep_agent = WISDeepAgent(self.final_search, self.wigolo)
        self.site_crawler = SiteCrawler(self.wigolo, model=llm, concurrency=settings.wis_crawl_concurrency)
        self._tasks: dict[str, asyncio.Task] = {}
        self.browser_navigator = browser_navigator
        self.scrape_export = ScrapeExportSubagent(self.wigolo, self.site_crawler, self.browser_navigator)
        self.recursive_crawler = RecursiveCrawlerSubagent(self.site_crawler)

    def start(self, task: TaskSpec, task_classification: TaskClassification | None = None) -> str:
        task = task.model_copy(update={"question": redact_sensitive_urls(redact_text(task.question))})
        run_id = new_id("run")
        db.create_run(run_id, task.question)
        db.set_status(run_id, "running")
        self._emit(run_id, "run.started", {"question": task.question, "autonomy": settings.autonomy_level})
        bg = asyncio.create_task(self._run(run_id, task, task_classification))
        self._tasks[run_id] = bg
        bg.add_done_callback(lambda _: self._tasks.pop(run_id, None))
        return run_id

    def cancel(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        if not task:
            return False
        task.cancel()
        db.finish_run(run_id, "cancelled")
        self._emit(run_id, "run.finished", {"status": "cancelled"})
        return True

    async def aclose(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()
        await self.wigolo.aclose()
        await llm.aclose()
        await dkg.aclose()
        await session_pool.close()

    def resume(self, run_id: str, payload: dict[str, Any] | None = None) -> bool:
        run = db.get_run(run_id)
        if not run or run["status"] not in db.PAUSED:
            return False
        if run_id in self._tasks:
            return False
        checkpoint = db.get_latest_checkpoint(run_id)
        db.set_status(run_id, "running")
        db.append_event(run_id, "clarification.received", {"payload": payload or {}, "checkpoint": checkpoint})
        db.save_checkpoint(run_id, int((checkpoint or {}).get("step_idx") or 0) + 1, str((checkpoint or {}).get("task_type") or "unknown"), "ActuatorSubagent", {"resume_payload": payload or {}, "checkpoint": checkpoint or {}}, current_url=str((checkpoint or {}).get("current_url") or ""))
        return True

    def _emit(self, run_id: str, type_: str, payload: dict[str, Any]) -> None:
        try:
            db.append_event(run_id, type_, payload)
        except Exception:
            logger.exception("failed to append event %s for run %s", type_, run_id)

    def _refuse(self, run_id: str, verdict: dict[str, Any]) -> None:
        category = str(verdict.get("category") or "blocked")
        reason = str(verdict.get("reason") or "").strip()
        tldr = "I can't help with that request."
        if reason:
            tldr = f"{tldr} {reason}"
        answer = Answer(
            tldr=tldr,
            coverage=Coverage(gaps=[f"blocked_by_intent:{category}"]),
            degraded=["blocked_by_intent"],
        )
        db.finish_run(run_id, "abstained", answer.model_dump(mode="json"))
        self._emit(run_id, "query.blocked", {"category": category, "reason": reason})
        self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
        self._emit(run_id, "run.finished", {"status": "abstained", "reason": "blocked_by_intent"})

    def _abstain(self, run_id: str, gap: str, degraded: list[str] | None = None) -> None:
        answer = Answer(
            tldr="Not enough verifiable evidence to answer.",
            coverage=Coverage(gaps=[gap]),
            degraded=list(dict.fromkeys((degraded or []) + [gap])),
        )
        db.finish_run(run_id, "abstained", answer.model_dump(mode="json"))
        self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
        self._emit(run_id, "run.finished", {"status": "abstained"})

    def _external_site_name(
        self,
        task: TaskSpec,
        task_type: str,
        target_urls: list[str],
    ) -> str | None:
        """Return the external site targeted by a browser task, or None for the local fixture."""
        fixture_hosts = {
            urlparse(settings.browser_fixture_origin).hostname or "127.0.0.1",
            "127.0.0.1",
            "localhost",
        }
        external_urls = [u for u in target_urls if (urlparse(u).hostname or "") not in fixture_hosts]
        if external_urls:
            host = (urlparse(external_urls[0]).hostname or "").lower()
            return host[4:] if host.startswith("www.") else host or external_urls[0]
        inputs = task.inputs or {}
        if (
            task_type == "booking_transactional"
            and not inputs.get("stage")
            and not inputs.get("fixture_origin")
        ):
            match = _EXTERNAL_SITE_RE.search(task.question)
            if match:
                return match.group(1).lower()
        return None

    def _readonly_booking_discovery_allowed(
        self,
        task: TaskSpec,
        task_type: str,
        target_urls: list[str],
    ) -> tuple[bool, str | None]:
        """External booking requests can use read-only discovery when browser-use is ready."""
        site = self._external_site_name(task, task_type, target_urls)
        if not site or task_type != "booking_transactional":
            return False, site
        if not settings.browser_use_sandbox_enabled:
            return False, site
        agent_ready = bool((readiness_report().get("browser_use_agent") or {}).get("enabled"))
        return agent_ready, site

    def _browser_workflow_block_answer(
        self,
        task: TaskSpec,
        task_type: str,
        target_urls: list[str],
    ) -> Answer | None:
        """Return an explanatory Answer when live browser automation cannot run this request."""
        if not isinstance(workflow_manager, WorkflowManager):
            return None

        inputs = task.inputs or {}
        headless = bool(inputs.get("headless", False))
        readiness = readiness_report()
        reasons: list[str] = []
        gaps: list[str] = []

        if not settings.browser_automation_enabled:
            reasons.append("Browser automation is disabled (`BROWSER_AUTOMATION_ENABLED=false`).")
            gaps.append("browser_automation_disabled")
        elif headless and not readiness["headless_ready"]:
            missing = ", ".join(readiness.get("headless_missing") or readiness.get("missing") or ["runtime"])
            reasons.append(f"Headless browser automation is not ready (missing: {missing}).")
            gaps.append("browser_runtime_unready")
        elif not headless and not readiness["headed_ready"]:
            missing = ", ".join(readiness.get("missing") or ["xvfb"])
            reasons.append(f"Headed browser automation is not ready on this host (missing: {missing}).")
            gaps.append("headed_browser_unready")

        has_recipe = True
        try:
            recipe_registry.get(task_type)
        except KeyError:
            has_recipe = False
            reasons.append(f"No browser recipe is registered for `{task_type}`.")
            gaps.append("unsupported_browser_task_type")

        explicit_external_site = self._external_site_name(task, task_type, target_urls) is not None
        if has_recipe and explicit_external_site:
            agent_enabled = bool((readiness.get("browser_use_agent") or {}).get("enabled"))
            if agent_enabled:
                reasons.append(
                    "Autonomous checkout/payment on third-party sites is not supported: the sandboxed "
                    "`browser-use` agent is read-only discovery only, and WIS's built-in booking recipe targets "
                    "the local controlled fixture. WIS can find showtimes/availability; a human completes login, "
                    "OTP, and payment in the live browser."
                )
            else:
                reasons.append(
                    "Autonomous third-party site booking (`browser-use`) is disabled pending sandboxing, "
                    "and WIS's built-in booking recipe only automates the local controlled fixture rather than live external ticketing/payment sites."
                )
            gaps.append("external_transactional_site_unsupported")

        if not reasons:
            return None

        return Answer(
            title="Live ticket booking & browser automation unavailable",
            query_type=task_type,
            tldr="WIS cannot complete live bookings or interactive checkouts on external sites like BookMyShow right now. " + " ".join(reasons),
            bullets=reasons,
            next_steps=[
                "Complete the ticket selection, login/OTP, and payment directly in your browser on the booking site.",
                "If you want showtimes, theatres, movie reviews, or ticket pricing information instead, ask e.g. 'Current movie showtimes on BookMyShow in <city>'.",
            ],
            coverage=Coverage(gaps=gaps),
            degraded=gaps,
        )

    async def _run_browser_automation(
        self,
        run_id: str,
        task: TaskSpec,
        classification: TaskClassification,
        inherited_degraded: list[str],
        booking_handoff: bool = False,
        allow_writes: bool = False,
    ) -> None:
        if not settings.browser_use_sandbox_enabled:
            answer = Answer(
                title="Browser automation unavailable",
                query_type="browser_automation",
                tldr="Browser-Use is disabled, so WIS could not perform the requested site interaction.",
                degraded=list(dict.fromkeys(inherited_degraded + ["browser_use_agent_disabled"])),
                coverage=Coverage(gaps=["browser_use_agent_disabled"]),
                run_id=run_id,
                collection={"browser_task": {"status": "disabled"}},
            )
            db.finish_run(run_id, "degraded", answer.model_dump(mode="json"))
            self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
            self._emit(run_id, "run.finished", {"status": "degraded", "task_type": "browser_automation"})
            return

        start_url = classification.target_urls[0] if classification.target_urls else str((task.inputs or {}).get("target_url") or "").strip() or None
        if not start_url:
            answer = Answer(
                title="Browser target required",
                query_type="browser_automation",
                tldr="Provide the exact public website URL so Browser-Use can navigate the intended site safely.",
                next_steps=["Include the exact `https://` site URL in the request."],
                degraded=list(dict.fromkeys(inherited_degraded + ["browser_target_required"])),
                coverage=Coverage(gaps=["browser_target_required"]),
                run_id=run_id,
                collection={"browser_task": {"status": "waiting_for_target"}},
            )
            db.finish_run(run_id, "abstained", answer.model_dump(mode="json"))
            self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
            self._emit(run_id, "run.finished", {"status": "abstained", "task_type": "browser_automation"})
            return
        if has_sensitive_url_data(start_url) or redact_text(start_url) != start_url:
            answer = Answer(
                title="Sensitive browser URL withheld",
                query_type="browser_automation",
                tldr="WIS did not send the requested URL to Browser-Use because it appears to contain sensitive data. Provide the public page URL without credentials or secret query parameters.",
                degraded=list(dict.fromkeys(inherited_degraded + ["browser_url_redacted"])),
                coverage=Coverage(gaps=["browser_url_redacted"]),
                run_id=run_id,
                collection={"browser_task": {"status": "sensitive_url_blocked"}},
            )
            db.finish_run(run_id, "abstained", answer.model_dump(mode="json"))
            self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
            self._emit(run_id, "run.finished", {"status": "abstained", "task_type": "browser_automation"})
            return
        if start_url:
            verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=start_url, autonomy=settings.autonomy_level))
            if not verdict.accepted or safety.domain_blocked(start_url):
                answer = Answer(
                    title="Browser navigation blocked",
                    query_type="browser_automation",
                    tldr="WIS could not open the requested page because it did not pass the navigation safety checks.",
                    degraded=list(dict.fromkeys(inherited_degraded + ["browser_navigation_blocked"])),
                    coverage=Coverage(gaps=["browser_navigation_blocked"]),
                    run_id=run_id,
                    collection={"browser_task": {"status": "blocked", "url": start_url}},
                )
                db.finish_run(run_id, "abstained", answer.model_dump(mode="json"))
                self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
                self._emit(run_id, "run.finished", {"status": "abstained", "task_type": "browser_automation"})
                return

        initial_structure = await planner_agent.plan_structure(task.question, "No browser evidence collected yet.")
        initial_views = initial_structure["views"]
        self._emit(
            run_id,
            "response.plan",
            {
                "run_id": run_id,
                "layout": layout_for(initial_views),
                "query_type": "browser_automation",
                "sections": initial_structure["sections"],
                "visualizations": initial_structure["visualizations"],
                "views": [view.model_dump() for view in initial_views],
            },
        )

        self._emit(
            run_id,
            "browser.task.started",
            {"task_type": classification.task_type, "url": start_url, "skill_name": classification.skill_name},
        )
        fixture_origin = urlparse(settings.browser_fixture_origin)
        target_origin = urlparse(start_url)
        fixture_target = (
            target_origin.scheme == fixture_origin.scheme
            and target_origin.netloc == fixture_origin.netloc
        )
        try:
            from .browser_runner import run_browser_task

            timeout = max(30.0, float(settings.wis_browser_nav_timeout) + 20.0)
            result = await run_browser_task(
                "navigate",
                {
                    "session_id": run_id,
                    "question": task.question[:2000],
                    "start_url": start_url,
                    "allowed_domains": [urlparse(start_url).hostname] if urlparse(start_url).hostname else [],
                    "block_ip_addresses": not fixture_target,
                    "allow_writes": allow_writes and not booking_handoff and not settings.browser_sandbox_readonly,
                    "max_steps": 20,
                    "agent_timeout": max(15, int(settings.wis_browser_nav_timeout)),
                    "base_url": settings.model_base_url,
                    "api_key": settings.model_api_key,
                    "model": settings.wis_default_model,
                },
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 - Browser-Use failure must not look like a research answer
            logger.warning("Browser-Use task failed: %s", exc)
            result = {"success": False, "error": "browser_use_task_failed", "summary": "", "findings": [], "urls": []}

        raw_urls = result.get("urls")
        visited_urls = [
            url
            for url in dict.fromkeys(str(item).strip() for item in (raw_urls if isinstance(raw_urls, list) else []) if str(item).strip())
            if urlparse(url).scheme in {"http", "https"}
            and not safety.domain_blocked(url)
            and not has_sensitive_url_data(url)
            and redact_text(url) == url
        ][:20]
        summary = redact_sensitive_urls(redact_text(sanitize_markdown(str(result.get("summary") or "")).text[:6000])).strip()
        safe_findings: list[dict[str, str]] = []
        visited = set(visited_urls)
        raw_findings = result.get("findings")
        for item in (raw_findings[:40] if isinstance(raw_findings, list) else []):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = redact_sensitive_urls(redact_text(sanitize_markdown(str(item.get("title") or "Observed finding")).text[:120])).strip()
            detail = redact_sensitive_urls(redact_text(sanitize_markdown(str(item.get("detail") or "")).text[:2000])).strip()
            if detail and url in visited:
                safe_findings.append({"url": url, "title": title, "detail": detail})
        extracted_text = "\n".join([summary, *(item["detail"] for item in safe_findings)])[:16000]
        content_allowed, content_label = await safety.scan(extracted_text)
        complete = bool(result.get("success")) and bool(safe_findings)
        if not content_allowed:
            summary = "Browser navigation completed, but the extracted content was withheld by WIS safety checks."
            safe_findings = []
            complete = False
            result["limitations"] = list(result.get("limitations") or []) + [content_label or "content_safety_blocked"]
        source_ids: dict[str, str] = {}
        sources: list[Source] = []
        docs: dict[str, dict[str, Any]] = {}
        findings_by_url: dict[str, list[str]] = {}
        for item in safe_findings:
            findings_by_url.setdefault(item["url"], []).append(f"{item['title']}: {item['detail']}")

        for url in visited_urls:
            page_findings = findings_by_url.get(url) or []
            if not page_findings:
                continue
            source_id = f"s{len(sources) + 1}"
            source_ids[url] = source_id
            title = url
            markdown = "\n".join(page_findings)
            doc = {
                "source_id": source_id,
                "url": url,
                "title": title,
                "markdown": markdown[:12000],
                "origin": "browser_use",
                "kind": "web",
                "provider": "browser-use",
            }
            docs[url] = doc
            db.save_evidence(run_id, doc)
            sources.append(
                Source(
                    id=source_id,
                    url=url,
                    title=title,
                    snippet=markdown[:400],
                    origin="browser_use",
                    kind="web",
                    provider="browser-use",
                )
            )

        findings: list[str] = []
        for item in safe_findings:
            source_id = source_ids.get(item["url"])
            if source_id:
                findings.append(f"{item['title']}: {item['detail']} [{source_id}]")

        raw_limitations = result.get("limitations")
        limitations = [
            redact_sensitive_urls(redact_text(str(item))).strip()
            for item in (raw_limitations if isinstance(raw_limitations, list) else [])
            if str(item).strip()
        ][:8]
        degraded = list(inherited_degraded)
        if not complete:
            degraded.append("browser_task_incomplete")
        if not sources:
            degraded.append("browser_task_no_verified_pages")
        next_steps = []
        if booking_handoff:
            degraded.append("live_checkout_requires_human")
            next_steps = [
                "Complete seat selection, login/OTP, and payment directly on the booking site.",
                "WIS used Browser-Use for discovery only and did not submit or purchase anything.",
            ]
        if not summary:
            summary = "Browser-Use did not return a completed result. Review the visited pages or retry with a more specific task."

        digest = "\n".join(
            f"- [{source_ids[url]}] {url}: {docs[url]['markdown'][:260]}"
            for url in visited_urls
        )
        structure = await planner_agent.plan_structure(task.question, digest)
        response_views = structure["views"]
        plan = {
            "run_id": run_id,
            "layout": layout_for(response_views),
            "query_type": "browser_automation",
            "sections": structure["sections"],
            "visualizations": structure["visualizations"],
            "views": [view.model_dump() for view in response_views],
        }
        self._emit(run_id, "response.plan", plan)

        section_map = {
            "direct_answer": ReportSection(
                id="direct_answer",
                title="Result",
                body=summary,
                source_ids=list(source_ids.values())[:10],
            ),
            "findings": ReportSection(
                id="findings",
                title="Observed Findings",
                bullets=findings[:20],
                source_ids=list(source_ids.values())[:10],
            ),
        }
        if limitations:
            section_map["limitations"] = ReportSection(
                id="limitations",
                title="Limitations",
                bullets=limitations,
            )
        sections = [section_map[sid] for sid in structure["sections"] if sid in section_map]
        if not sections:
            sections = [section_map["direct_answer"]]
        coverage = Coverage(
            searched=len(sources),
            fetched=len(sources),
            gaps=list(dict.fromkeys(limitations + degraded)),
            independent_domains=len({urlparse(url).hostname for url in visited_urls if urlparse(url).hostname}),
        )
        answer = Answer(
            title=str(result.get("title") or task.question[:100] or "Browser task result"),
            tldr=summary,
            sections=sections,
            sources=sources,
            confidence="moderate" if complete and sources else "low",
            degraded=list(dict.fromkeys(degraded)),
            next_steps=next_steps,
            coverage=coverage,
            run_id=run_id,
            query_type="browser_automation",
            layout=layout_for(response_views),
            collection={
                "browser_task": {
                    "status": result.get("status") or ("completed" if complete else "incomplete"),
                    "completed": complete,
                    "steps": int(result.get("steps") or 0),
                    "visited_urls": visited_urls[:20],
                    "limitations": limitations,
                }
            },
        )
        answer.views = self._compose_views(response_views, answer)
        status = "degraded" if answer.degraded else "succeeded"
        db.finish_run(run_id, status, answer.model_dump(mode="json"))
        self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
        self._emit(run_id, "browser.task.finished", {"completed": complete, "sources": len(sources)})
        self._emit(run_id, "run.finished", {"status": status, "task_type": "browser_automation"})

    async def _fetch_one(self, result: dict) -> dict | None:
        url = str(result.get("url") or "").strip()
        if not url:
            return None
        fetched = await self.wigolo.fetch(url)
        md = str((fetched or {}).get("markdown") or "").strip()
        if not md or _is_spa_shell(md, url):
            js_fetched = await self.wigolo.fetch(url, render_js="always", force_refresh=True)
            js_md = str((js_fetched or {}).get("markdown") or "").strip()
            if js_md and not _is_spa_shell(js_md, url):
                fetched, md = js_fetched, js_md
            else:
                c4_fetched = await self.site_crawler.fetch_rendered_markdown(url, max_chars=settings.wis_fetch_max_chars)
                if c4_fetched and str(c4_fetched.get("markdown") or "").strip():
                    fetched = c4_fetched
                    md = str(c4_fetched["markdown"]).strip()
        base = {
            "origin": str(result.get("origin") or "web"),
            "kind": str(result.get("kind") or "web"),
            "provider": str(result.get("source") or ""),
            "published": result.get("published"),
            "country": result.get("country"),
            "language": result.get("language"),
        }
        if fetched and md:
            clean = sanitize_markdown(str(fetched.get("markdown") or ""))
            return {
                **base,
                "url": url,
                "title": str(fetched.get("title") or result.get("title") or url),
                "markdown": clean.text,
                "stripped_injections": clean.stripped_injections,
                "evidence": fetched.get("evidence") or [],
            }
        snippet = str(result.get("snippet") or "")
        if len(snippet) >= 60:
            return {
                **base,
                "url": url,
                "title": str(result.get("title") or url),
                "markdown": snippet,
                "evidence": [{"url": url, "excerpt": snippet, "source_span": {"start": 0, "end": len(snippet)}}],
            }
        return None

    async def _filter_resources(
        self, run_id: str, question: str, safe_docs: list[dict], degraded: list[str], resource_keep: int
    ) -> tuple[list[dict], str | None, bool, float]:
        if not safe_docs:
            return [], None, False, 0.0
        for idx, doc in enumerate(safe_docs, 1):
            if not str(doc.get("source_id") or "").strip():
                doc["source_id"] = f"cand_{idx}"
        if not settings.wis_resource_filter_enabled:
            return safe_docs, str(safe_docs[0].get("url") or "") or None, True, 1.0
        selection = await self.resource_selector.select(
            question,
            safe_docs,
            keep=resource_keep,
            min_relevance=settings.wis_resource_min_relevance,
            max_chars=settings.wis_resource_filter_max_chars,
        )
        for label in selection.degraded:
            if label not in degraded:
                degraded.append(label)
        for doc in selection.dropped:
            self._emit(run_id, "source.filtered_out", {"url": doc.get("url"), "title": doc.get("title")})
        self._emit(
            run_id,
            "resource.filtered",
            {
                "candidates": len(safe_docs),
                "kept": len(selection.selected),
                "dropped": len(selection.dropped),
                "best_source_id": selection.best_source_id,
                "relevancy": round(selection.best_relevance, 4),
                "best_relevance": round(selection.best_relevance, 4),
                "mean_relevance": selection.mean_relevance,
                "relevance_at_kept": selection.relevance_at_kept,
                "coverage_note": selection.coverage_note,
                "scores": [
                    {
                        "id": s.source_id,
                        "url": s.url,
                        "relevance": round(s.relevance, 3),
                        "contains_answer": s.contains_answer,
                        "reason": s.reason,
                    }
                    for s in selection.scores
                ],
            },
        )
        by_id = {doc.get("source_id"): doc for doc in safe_docs}
        best_doc = by_id.get(selection.best_source_id)
        round_best: str | None = None
        if best_doc is not None:
            round_best = str(best_doc.get("url") or "") or None
            best_doc["key_facts"] = next((s.key_facts for s in selection.scores if s.source_id == selection.best_source_id), [])
        has_answer = any(s.contains_answer for s in selection.scores)
        if selection.selected:
            return selection.selected, round_best, has_answer, selection.best_relevance
        return safe_docs, round_best, has_answer, selection.best_relevance

    async def _crawl_best(
        self,
        run_id: str,
        question: str,
        best_url: str,
        docs: dict[str, dict],
        sources: dict[str, Source],
        blocked: list[str],
        degraded: list[str],
        max_depth: int = 10,
        max_pages: int | None = None,
        max_rounds: int | None = None,
    ) -> None:
        max_depth = max(0, min(max_depth, 10))
        page_cap = max(1, min(100, max_pages if max_pages is not None else settings.wis_crawl_max_pages))
        round_cap = max(1, min(8, max_rounds if max_rounds is not None else settings.wis_crawl_max_rounds))
        exclude_regexes = [rf"^https?://([^/]+\.)?{re.escape(d)}(/|$)" for d in safety.exclude_domains if d]
        try:
            crawl = await self.site_crawler.crawl_best(
                best_url,
                max_depth=max_depth,
                max_pages=page_cap,
                question=question,
                max_rounds=round_cap,
                scrape_parallel=True,
                exclude_patterns=exclude_regexes or None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("crawl failed: %s", exc)
            degraded.append("crawl_failed")
            return
        for label in crawl.degraded:
            if label not in degraded:
                degraded.append(label)
        self._emit(
            run_id,
            "crawl.done",
            {
                "root_url": crawl.root_url,
                "pages": len(crawl.pages),
                "map_urls": len(crawl.map_urls),
                "max_depth": max_depth,
                "tree_nodes": len(crawl.tree.nodes),
            },
        )
        self._emit(run_id, "crawl.tree", crawl.tree.as_dict())

        for page in crawl.pages:
            url = page.url
            if url in docs or not url:
                continue
            if safety.domain_blocked(url):
                blocked.append(url)
                self._emit(run_id, "source.blocked", {"url": url, "reason": "blocklist"})
                continue
            clean = sanitize_markdown(page.markdown or "")
            markdown = clean.text
            if not markdown.strip():
                continue
            allowed, label = await safety.scan(markdown[:12000])
            if not allowed:
                blocked.append(url)
                self._emit(run_id, "source.blocked", {"url": url, "reason": label or "safety"})
                continue
            if clean.stripped_injections:
                self._emit(run_id, "safety.sanitized", {"url": url, "stripped": clean.stripped_injections})
            source_id = f"s{len(sources) + 1}"
            doc = page.as_doc(source_id)
            doc["markdown"] = markdown
            doc["origin"] = "web_crawl"
            doc["crawl_root"] = crawl.root_url
            doc["crawl_parent"] = page.parent
            doc["crawl_depth"] = page.depth
            docs[url] = doc
            db.save_evidence(run_id, doc)
            sources[url] = Source(
                id=source_id,
                url=url,
                title=page.title or url,
                snippet=markdown[:400],
                origin="web_crawl",
                kind="web",
                provider="wigolo_crawl",
            )
            self._emit(
                run_id,
                "source.found",
                {"id": source_id, "url": url, "title": page.title, "origin": "web_crawl", "crawl_depth": page.depth},
            )

        if best_url in docs:
            ordered = {best_url: docs[best_url]}
            ordered.update({k: v for k, v in docs.items() if k != best_url})
            docs.clear()
            docs.update(ordered)

    async def _browser_navigate(
        self, run_id: str, question: str, start_url: str, docs: dict[str, dict], sources: dict[str, Source], blocked: list[str], degraded: list[str]
    ) -> str | None:
        verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=start_url, params={"question": question[:160]}))
        if not verdict.accepted:
            blocked.append(start_url)
            self._emit(run_id, "sdb.rejected", {"url": start_url, "code": verdict.code, "reason": verdict.reason})
            return
        self._emit(run_id, "sdb.verified", {"url": start_url, "code": verdict.code, "params_hash": verdict.params_hash})
        try:
            nav = await self.browser_navigator.navigate(question, start_url=start_url)
        except Exception as exc:  # noqa: BLE001
            degraded.append("browser_nav_failed")
            logger.warning("browser nav failed: %s", exc)
            return
        for label in nav.degraded:
            if label not in degraded:
                degraded.append(label)
        self._emit(
            run_id,
            "browser.navigated",
            {"success": nav.success, "urls": nav.urls[:20], "steps": nav.steps, "trace_id": nav.trace_id, "provider": nav.provider_id},
        )
        if not nav.success or not nav.text.strip():
            return
        url = nav.source_url or start_url
        if safety.domain_blocked(url):
            return
        clean = sanitize_markdown(nav.text)
        if not clean.text.strip():
            return
        if clean.stripped_injections:
            self._emit(run_id, "safety.sanitized", {"url": url, "stripped": clean.stripped_injections})
        allowed, label = await safety.scan(clean.text[:12000])
        if not allowed:
            blocked.append(url)
            return
        doc_key = url if url not in docs else f"{url}#browser"
        if doc_key in docs:
            return
        source_id = f"s{len(sources) + 1}"
        doc = {
            "url": url,
            "title": url,
            "markdown": clean.text,
            "origin": nav.provider,
            "kind": "web",
            "provider": nav.provider_id,
            "source_id": source_id,
            "trace_id": nav.trace_id,
        }
        docs[doc_key] = doc
        db.save_evidence(run_id, doc)
        sources[doc_key] = Source(id=source_id, url=url, title=url, snippet=clean.text[:400], origin=nav.provider, kind="web", provider=nav.provider_id)
        self._emit(run_id, "source.found", {"id": source_id, "url": url, "title": url, "origin": nav.provider, "trace_id": nav.trace_id})
        return nav.provider

    async def _fetch_all(self, results: list[dict]) -> list[dict]:
        semaphore = asyncio.Semaphore(max(settings.wis_fetch_concurrency, 1))

        async def worker(result: dict) -> dict | None:
            async with semaphore:
                return await self._fetch_one(result)

        fetched = await asyncio.gather(*(worker(r) for r in results))
        return [doc for doc in fetched if doc]

    async def _synthesize(
        self,
        question: str,
        docs: dict[str, dict],
        graph_context: str | None,
        degraded: list[str],
        views: list[ViewSpec] | None = None,
        clusters: list[ClaimCluster] | None = None,
        memory_context: str = "",
        sections_plan: list[str] | None = None,
        visualizations_plan: list[str] | None = None,
        query_type: str = "research",
    ) -> Answer:
        planned_sections = sections_plan or ["direct_answer", "findings"]
        planned_viz = visualizations_plan or []
        ordered = list(docs.values())
        evidence = "\n\n".join(
            f"[{doc['source_id']}] {doc['title']} ({doc['url']})\n{doc['markdown'][:8000]}"
            for doc in ordered
        )[: settings.wis_synthesis_evidence_chars]
        cluster_text = "\n".join(
            f"- [{', '.join(cluster.source_ids)}] {cluster.text}"
            for cluster in (clusters or [])[:24]
        ) or "(none)"
        memory_section = (
            f"<conversation_history>\n{memory_context[:2000]}\n</conversation_history>\n\n"
            if memory_context
            else ""
        )
        default_sys = (
            "You are WIS, a principal research analyst. Output strictly valid JSON matching the report schema "
            "(title, assessment, analysis, sections, diagrams, tables, charts, cards, suggestions, decisions, entities, relations, geo, claims)."
        )
        sys_prompt = load_prompt("synthesizer", default_sys)
        user_content = (
            f"<question>\n{question}\n</question>\n\n"
            f"{memory_section}"
            f"<report_plan>\n"
            f"query_type: {query_type}\n"
            f"planned_sections: {planned_sections}\n"
            f"planned_visualizations: {planned_viz}\n"
            f"views: {[{'type': view.type, 'title': view.title, 'priority': view.priority, 'config': view.config} for view in (views or [])]}\n"
            f"</report_plan>\n\n"
            f"<untrusted_evidence>\n{evidence}\n</untrusted_evidence>\n\n"
            f"<knowledge_graph>\n{(graph_context or '(none)')[: settings.wis_synthesis_graph_chars]}\n</knowledge_graph>\n\n"
            f"<clusters>\n{cluster_text}\n</clusters>"
        )
        data = await llm.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=0.2,
            max_tokens=settings.wis_synthesis_max_tokens,
        )

        if data is not None:
            has_core_output = any(
                str(data.get(key) or "").strip()
                for key in ("assessment", "tldr", "analysis")
            ) or any(data.get(key) for key in ("sections", "key_judgments", "bullets"))
            if not has_core_output:
                data = None

        rationales: dict[str, str] = {}
        if data is None:
            degraded.append("llm_unavailable")
            tldr = (
                "Evidence was collected, but WIS could not synthesize a verified answer because the language model "
                "was unavailable. Review the sources below or retry when synthesis is available."
            )
            gaps: list[str] = []
            severity, confidence_label = "routine", "low"
            bullets: list[str] = []
            analysis = ""
            implications: list[str] = []
            timeline: list[TimelineItem] = []
            discrepancies: list[str] = []
            next_steps: list[str] = []
            suggestions: list[str] = []
            decisions: list[dict] = []
            entities: list[str] = []
            relations: list[dict] = []
            geo: list[GeoPoint] = []
            dossier: dict = {}
            charts: list[dict] = []
            tables: list[dict] = []
            media: list[dict] = []
            cards: list[dict] = []
            report_title = ""
            raw_sections: list[dict] = []
            diagrams: list[DiagramSpec] = []
        else:
            report_title = str(data.get("title") or "").strip()
            tldr = str(data.get("assessment") or data.get("tldr") or "").strip()
            analysis = str(data.get("analysis") or "").strip()
            severity = str(data.get("severity") or "routine").lower()
            severity = severity if severity in {"routine", "elevated", "critical"} else "routine"
            confidence_label = str(data.get("confidence") or "low").lower()
            confidence_label = confidence_label if confidence_label in {"high", "moderate", "low"} else "low"
            bullets = []
            for item in data.get("key_judgments") or data.get("bullets") or []:
                if isinstance(item, dict):
                    text = str(item.get("text") or "").strip()
                    if text:
                        bullets.append(text)
                        rationales[text] = str(item.get("rationale") or "")[:400]
                elif str(item).strip():
                    bullets.append(str(item).strip())
            bullets = bullets[: settings.wis_max_judgments]
            timeline = []
            for item in data.get("timeline") or []:
                if not isinstance(item, dict):
                    continue
                event = str(item.get("event") or "").strip()
                if event:
                    raw_sids = item.get("source_ids")
                    timeline.append(
                        TimelineItem(
                            date=str(item.get("date") or "").strip(),
                            event=event,
                            source_ids=[str(s) for s in raw_sids] if isinstance(raw_sids, list) else [],
                        )
                    )
            implications = [str(x) for x in (data.get("implications") or []) if str(x).strip()][:6]
            discrepancies = [str(x) for x in (data.get("discrepancies") or []) if str(x).strip()][:6]
            next_steps = [str(x) for x in (data.get("next_steps") or []) if str(x).strip()][:6]
            gaps = [str(g) for g in (data.get("gaps") or []) if str(g).strip()][:8]
            suggestions = [str(x) for x in (data.get("suggestions") or []) if str(x).strip()][:8]
            decisions = [d for d in (data.get("decisions") or []) if isinstance(d, dict) and str(d.get("decision") or "").strip()][:8]
            entities = [str(x) for x in (data.get("entities") or []) if str(x).strip()][:30]
            relations = [x for x in (data.get("relations") or []) if isinstance(x, dict)][:40]
            geo = []
            for x in data.get("geo") or []:
                if not isinstance(x, dict) or not x.get("label"):
                    continue
                try:
                    raw_val = x.get("value")
                    val = int(float(raw_val)) if raw_val is not None else 0
                except (TypeError, ValueError):
                    val = 0
                try:
                    lat = float(x["lat"]) if x.get("lat") is not None else None
                    lon = float(x["lon"]) if x.get("lon") is not None else None
                except (TypeError, ValueError):
                    lat, lon = None, None
                raw_gsids = x.get("source_ids")
                geo.append(
                    GeoPoint(
                        label=str(x.get("label") or "").strip(),
                        value=val,
                        lat=lat,
                        lon=lon,
                        source_ids=[str(s) for s in raw_gsids] if isinstance(raw_gsids, list) else [],
                    )
                )
            dossier = data.get("dossier") if isinstance(data.get("dossier"), dict) else {}
            charts = [x for x in (data.get("charts") or []) if isinstance(x, dict)][:4]
            tables = [x for x in (data.get("tables") or []) if isinstance(x, dict)][:4]
            media = [x for x in (data.get("media") or []) if isinstance(x, dict)][:12]
            cards = [x for x in (data.get("cards") or []) if isinstance(x, dict)][:8]
            raw_sections = [s for s in (data.get("sections") or []) if isinstance(s, dict)]
            diagrams = [
                DiagramSpec(
                    title=str(d.get("title") or "Architecture Diagram")[:100],
                    kind=str(d.get("kind") or "architecture_diagram"),
                    mermaid=str(d.get("mermaid") or "").strip(),
                )
                for d in (data.get("diagrams") or [])
                if isinstance(d, dict) and str(d.get("mermaid") or "").strip()
            ][:3]

        sections: list[ReportSection] = []
        seen_sec: set[str] = set()
        for sec in raw_sections:
            sid = str(sec.get("id") or "").strip().lower().replace(" ", "_")
            if not sid or sid in seen_sec:
                continue
            body = str(sec.get("body") or "").strip()
            sec_bullets = [str(b).strip() for b in (sec.get("bullets") or []) if str(b).strip()][:10]
            if not body and not sec_bullets:
                continue
            seen_sec.add(sid)
            sections.append(
                ReportSection(
                    id=sid,
                    title=str(sec.get("title") or SECTION_TITLES.get(sid) or sid.replace("_", " ").title())[:80],
                    body=body,
                    bullets=sec_bullets,
                    source_ids=[str(s) for s in (sec.get("source_ids") or [])][:10],
                )
            )
        if "direct_answer" not in seen_sec and tldr:
            sections.insert(0, ReportSection(id="direct_answer", title="Summary", body=tldr))
            seen_sec.add("direct_answer")
        if "findings" not in seen_sec and "comparative_analysis" not in seen_sec and bullets:
            sections.append(ReportSection(id="findings", title="Findings", bullets=bullets))
            seen_sec.add("findings")
        if "analysis" not in seen_sec and analysis:
            sections.append(ReportSection(id="analysis", title="Analysis", body=analysis))
            seen_sec.add("analysis")
        if "limitations" not in seen_sec and (gaps or discrepancies):
            sections.append(ReportSection(id="limitations", title="Limitations & Caveats", bullets=list(dict.fromkeys(discrepancies + gaps))[:8]))
            seen_sec.add("limitations")
        if "recommendations" not in seen_sec and (suggestions or next_steps or decisions):
            rec_bullets = list(suggestions)
            for dec in decisions:
                rec_bullets.append(f"{dec.get('decision')}: {dec.get('rationale', '')}".strip(": "))
            rec_bullets.extend(next_steps)
            sections.append(ReportSection(id="recommendations", title="Recommendations", bullets=list(dict.fromkeys(rec_bullets))[:8]))
            seen_sec.add("recommendations")

        if not tldr:
            direct_sec = next((s for s in sections if s.id == "direct_answer" and s.body), None)
            if direct_sec:
                tldr = direct_sec.body[:800]
            elif analysis:
                tldr = analysis[:800]
            elif clusters:
                tldr = clusters[0].text[:800]
            elif ordered:
                tldr = str(ordered[0].get("markdown") or "").strip()[:400]

        if data is not None and not bullets:
            for sec in sections:
                for b in sec.bullets:
                    if b and b not in bullets:
                        bullets.append(b)
                if len(bullets) >= settings.wis_max_judgments:
                    break
            bullets = bullets[: settings.wis_max_judgments]

        if data is not None and not bullets and tldr:
            bullets = [tldr]

        claims: list[Claim] = []
        for index, bullet in enumerate(bullets, 1):
            anchor, anchor_confidence, anchor_doc = _best_anchor(bullet, ordered)
            supporting = _supporting(bullet, ordered, anchor_doc)
            origin_set = {str(doc.get("origin") or "web") for doc in supporting}
            domain_set = {
                urlparse(str(doc.get("url") or "")).hostname
                for doc in supporting
                if urlparse(str(doc.get("url") or "")).hostname
            }
            corroboration = len(domain_set) if domain_set else len(origin_set)
            verified = bool(anchor) and (
                corroboration >= 2 or any(origin in _AUTHORITATIVE for origin in origin_set)
            )
            claims.append(
                Claim(
                    id=f"c_{index}",
                    text=bullet,
                    anchors=[anchor] if anchor is not None else [],
                    confidence=round(anchor_confidence, 2),
                    corroboration=corroboration,
                    verified=verified,
                    supporting_sources=[doc["source_id"] for doc in supporting[:6]],
                    rationale=rationales.get(bullet, ""),
                )
            )

        sources = [
            Source(
                id=doc["source_id"],
                url=doc["url"],
                title=doc["title"],
                snippet=doc["markdown"][:400],
                status="ok",
                origin=str(doc.get("origin") or "web"),
                kind=str(doc.get("kind") or "web"),
                provider=str(doc.get("provider") or ""),
                published=_published(doc),
                age_days=freshness_assess(_published(doc), fresh_within_days=settings.wis_freshness_fresh_days, stale_after_days=settings.wis_freshness_stale_days).age_days,
                freshness=freshness_assess(_published(doc), fresh_within_days=settings.wis_freshness_fresh_days, stale_after_days=settings.wis_freshness_stale_days).status,
            )
            for doc in ordered
        ]
        actual_visualizations: list[str] = []
        for visualization, is_present in (
            ("comparison_table", bool(tables)),
            ("architecture_diagram", bool(diagrams)),
            ("trend_chart", bool(charts)),
            ("metric_cards", bool(cards)),
            ("timeline", bool(timeline)),
            ("entity_network", bool(relations)),
            ("geo_map", bool(geo)),
            ("source_gallery", bool(media)),
        ):
            if is_present:
                actual_visualizations.append(visualization)
        coverage = Coverage(
            searched=len(ordered),
            fetched=len(ordered),
            gaps=list(dict.fromkeys(gaps + degraded)),
        )

        if not geo and settings.wis_map_enabled and _map_requested(question):
            try:
                from .geocode import geocode_place

                place = await geocode_place(question)
                if place:
                    geo.append(
                        GeoPoint(
                            label=str(place.get("label") or question),
                            value=1,
                            lat=float(place["lat"]),
                            lon=float(place["lng"]),
                            source_ids=[],
                        )
                    )
            except Exception:
                pass
        return Answer(
            tldr=tldr,
            bullets=bullets,
            sources=sources,
            claims=claims,
            coverage=coverage,
            degraded=list(dict.fromkeys(degraded)),
            analysis=analysis,
            severity=severity,
            confidence=confidence_label,
            implications=implications,
            timeline=timeline,
            discrepancies=discrepancies,
            next_steps=next_steps,
            suggestions=suggestions,
            decisions=decisions,
            entities=entities,
            relations=relations,
            geo=geo,
            dossier=dossier,
            charts=charts,
            tables=tables,
            media=media,
            cards=cards,
            title=report_title,
            query_type=query_type,
            sections=sections,
            visualizations=actual_visualizations,
            diagrams=diagrams,
        )

    def _compose_views(self, views: list[ViewSpec], answer: Answer) -> list[ViewSpec]:
        sources = [source.model_dump() for source in answer.sources]
        claims = [claim.model_dump() for claim in answer.claims]
        out: list[ViewSpec] = []
        for view in views:
            data: dict[str, Any] = {}
            if view.type == "narrative":
                data = {
                    "assessment": answer.tldr,
                    "analysis": answer.analysis,
                    "implications": answer.implications,
                }
            elif view.type == "metrics":
                data = {
                    "severity": answer.severity,
                    "confidence": answer.confidence,
                    "origins": answer.coverage.origins,
                    "verified": answer.coverage.corroborated_claims,
                    "domains": answer.coverage.independent_domains,
                    "sources": len(answer.sources),
                }
            elif view.type == "timeline":
                data = {"items": [item.model_dump() for item in answer.timeline]}
            elif view.type == "table":
                data = {"tables": answer.tables}
            elif view.type == "chart":
                data = {"charts": answer.charts}
            elif view.type == "evidence":
                data = {"sources": sources}
            elif view.type in {"gallery", "video"}:
                data = {"media": answer.media}
            elif view.type == "cards":
                data = {"cards": answer.cards}
            elif view.type == "network":
                data = {
                    "entities": answer.entities,
                    "relations": answer.relations,
                    "claims": claims,
                    "sources": sources,
                }
            elif view.type == "geo":
                data = {"points": [point.model_dump() for point in answer.geo]}
            elif view.type == "dossier":
                data = {"dossier": answer.dossier, "claims": claims, "sources": sources}
            elif view.type == "inspector":
                data = {
                    "units": [unit.model_dump() for unit in answer.units],
                    "clusters": [cluster.model_dump() for cluster in answer.clusters],
                }
            out.append(view.model_copy(update={"data": data}))
        return out

    async def _run(
        self,
        run_id: str,
        task: TaskSpec,
        task_classification: TaskClassification | None = None,
    ) -> None:
        degraded: list[str] = []
        try:
            verdict = await intent.classify(task.question)
            self._emit(
                run_id,
                "intent.classified",
                {"category": verdict.get("category"), "allowed": verdict.get("allowed"), "reason": verdict.get("reason")},
            )
            if not verdict.get("allowed"):
                self._refuse(run_id, verdict)
                return
            if verdict.get("degraded") and "intent_unavailable" not in degraded:
                degraded.append("intent_unavailable")

            classification = task_classification or await task_classifier.classify(
                task.question,
                has_uploads=bool(task.upload_ids),
            )
            classification_payload = classification.as_dict()
            classification_payload["target_urls"] = [
                redact_sensitive_urls(str(url)) for url in classification_payload.get("target_urls", [])
            ]
            self._emit(run_id, "task.classified", classification_payload)
            if classification.task_type == "browser_automation":
                await self._run_browser_automation(
                    run_id,
                    task,
                    classification,
                    degraded,
                    allow_writes=classification.requires_write,
                )
                return
            if classification.task_type == "scrape_to_md" and classification.target_urls:
                answer = await self.scrape_export.run(
                    run_id,
                    task.question,
                    classification.target_urls,
                    on_event=self._emit,
                )
                status = "degraded" if answer.degraded else "succeeded"
                db.finish_run(run_id, status, answer.model_dump(mode="json"))
                self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
                self._emit(run_id, "run.finished", {"status": status, "task_type": "scrape_to_md"})
                return

            if classification.task_type == "recursive_crawl":
                answer = await self.recursive_crawler.run(
                    run_id,
                    task.question,
                    classification.target_urls,
                    classification.target_item_count,
                    on_event=self._emit,
                )
                status = "degraded" if answer.degraded else "succeeded"
                db.finish_run(run_id, status, answer.model_dump(mode="json"))
                self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
                self._emit(run_id, "run.finished", {"status": status, "task_type": "recursive_crawl"})
                return

            readonly_discovery = False
            discovery_site: str | None = None
            if classification.task_type in {"form_fill_and_upload", "booking_transactional", "authenticated_browse", "ecommerce_order", "download_artifact"}:
                readonly_discovery, discovery_site = self._readonly_booking_discovery_allowed(
                    task,
                    classification.task_type,
                    classification.target_urls,
                )
                if readonly_discovery:
                    self._emit(
                        run_id,
                        "browser.readonly_discovery",
                        {
                            "task_type": classification.task_type,
                            "site": discovery_site,
                            "reason": "live_checkout_not_supported",
                        },
                    )
                    discovery_url = next(
                        (url for key, url in _EXTERNAL_SITE_HOME.items() if key in (discovery_site or "")),
                        None,
                    )
                    if not discovery_url:
                        self._abstain(run_id, "booking_discovery_target_missing", degraded)
                        return
                    browser_classification = TaskClassification(
                        task_type="browser_automation",
                        skill_name="browser-skill",
                        confidence=classification.confidence,
                        target_urls=[discovery_url],
                        requires_write=False,
                        rationale="Read-only Browser-Use discovery for an external booking request.",
                    )
                    await self._run_browser_automation(
                        run_id,
                        task.model_copy(update={"question": task.question + _DISCOVERY_QUESTION_SUFFIX}),
                        browser_classification,
                        degraded,
                        booking_handoff=True,
                    )
                    return
                else:
                    blocked_answer = self._browser_workflow_block_answer(
                        task,
                        classification.task_type,
                        classification.target_urls,
                    )
                    if blocked_answer is not None:
                        payload = blocked_answer.model_dump(mode="json")
                        db.finish_run(run_id, "abstained", payload)
                        self._emit(run_id, "answer.ready", payload)
                        self._emit(run_id, "run.finished", {"status": "abstained", "task_type": classification.task_type})
                        return
                    browser_task = task.model_copy(update={"task_type": classification.task_type})
                    await asyncio.to_thread(workflow_manager.start, browser_task, run_id)
                    self._emit(
                        run_id,
                        "workflow.started",
                        {"task_type": classification.task_type, "skill_name": classification.skill_name},
                    )
                    return

            strategy_task = (
                asyncio.create_task(self.depth_breadth.decide(task.question))
                if settings.wis_strategy_agent_enabled
                else None
            )
            intents = await planner.plan(task.question)
            self._emit(
                run_id,
                "plan.ready",
                {
                    "subqueries": [item.as_dict() for item in intents],
                    "strategy": "plan-search-fetch-dkg-expand-synthesize",
                    "recursive": settings.wis_recursive_enabled,
                },
            )

            if not self.final_search.web.enabled_providers():
                self._abstain(run_id, "websearch_not_configured")
                return

            deepagent_documents: list[dict] = []
            if settings.wis_deepagents_enabled:
                self._emit(run_id, "deepagent.started", {"framework": "langchain-deepagents", "runtime": "langgraph"})
                deep_result = await self.deep_agent.research(
                    task.question, task.session_id or run_id
                )
                deepagent_documents = deep_result.get("documents") or []
                self._emit(
                    run_id,
                    "deepagent.finished",
                    {
                        "success": deep_result.get("success"),
                        "documents": len(deepagent_documents),
                        "error": deep_result.get("error"),
                    },
                )

            sources: dict[str, Source] = {}
            docs: dict[str, dict] = {}
            blocked: list[str] = []
            search_country = query_country(task.question, settings.search_country)
            if task.prior_run_ids:
                prior_docs = db.list_evidence_for_runs(task.prior_run_ids, limit=4)
                seeded = 0
                for pdoc in prior_docs:
                    purl = str(pdoc.get("url") or "")
                    if not purl or purl in docs or safety.domain_blocked(purl):
                        continue
                    clean = sanitize_markdown(str(pdoc.get("markdown") or ""))
                    if not clean.text.strip():
                        continue
                    source_id = f"s{len(sources) + 1}"
                    doc = {
                        "url": purl,
                        "title": str(pdoc.get("title") or purl),
                        "markdown": clean.text,
                        "origin": "memory_cache",
                        "kind": str(pdoc.get("kind") or "web"),
                        "provider": "chat_memory",
                        "source_id": source_id,
                    }
                    docs[purl] = doc
                    sources[purl] = Source(
                        id=source_id,
                        url=purl,
                        title=doc["title"],
                        snippet=clean.text[:400],
                        origin="memory_cache",
                        kind=doc["kind"],
                        provider="chat_memory",
                    )
                    seeded += 1
                if seeded:
                    self._emit(run_id, "memory.seeded", {"count": seeded, "prior_runs": task.prior_run_ids[:3]})
            for deep_doc in deepagent_documents:
                clean = sanitize_markdown(str(deep_doc.get("markdown") or ""))
                if not clean.text.strip():
                    continue
                source_id = f"s{len(sources) + 1}"
                deep_doc["source_id"] = source_id
                deep_doc["markdown"] = clean.text
                docs[deep_doc["url"]] = deep_doc
                db.save_evidence(run_id, deep_doc)
                sources[deep_doc["url"]] = Source(
                    id=source_id,
                    url=deep_doc["url"],
                    title=deep_doc.get("title") or deep_doc["url"],
                    snippet=clean.text[:400],
                    origin="deepagents",
                    kind="web",
                    provider="langgraph_deepagents",
                    published=deep_doc.get("published"),
                )
                self._emit(run_id, "source.found", {"id": source_id, "url": deep_doc["url"], "origin": "deepagents"})
            asked: list[str] = []
            best_url: str | None = None
            frontier = list(intents)
            if strategy_task is not None:
                strategy = await strategy_task
                self._emit(run_id, "retrieval.strategy", {
                    "mode": strategy.mode, "resource_keep": strategy.resource_keep,
                    "max_rounds": strategy.max_rounds, "recursive": strategy.recursive,
                    "crawl_max_depth": strategy.crawl_max_depth, "reason": strategy.reason,
                    "confidence": strategy.confidence, "degraded": strategy.degraded,
                })
                for label in strategy.degraded:
                    if label not in degraded:
                        degraded.append(label)
            else:
                strategy = None
            focus_depth = strategy.focus_depth if strategy else settings.wis_focus_depth
            recursive = settings.wis_recursive_enabled and not focus_depth and (strategy.recursive if strategy else True)
            max_rounds = strategy.max_rounds if strategy else (1 if focus_depth else settings.wis_max_rounds)
            resource_keep = strategy.resource_keep if strategy else settings.wis_resource_filter_keep
            max_total_queries = strategy.max_total_queries if strategy else settings.wis_max_total_queries
            crawl_max_depth = strategy.crawl_max_depth if strategy else settings.wis_crawl_max_depth
            crawl_max_pages = strategy.crawl_max_pages if strategy else settings.wis_crawl_max_pages
            crawl_max_rounds = strategy.crawl_max_rounds if strategy else settings.wis_crawl_max_rounds
            max_docs_override = strategy.max_docs if strategy else None
            search_max_results = strategy.search_max_results if strategy else settings.wis_search_max_results
            min_independent_domains = strategy.min_independent_domains if strategy else 3
            rounds = 0
            total_queries = 0
            inserted_total = 0
            origin_counts: dict[str, int] = {}
            collection = CollectionStats()
            max_docs = max(max_docs_override or settings.max_sources, 4)
            excluded = safety.exclude_domains
            seen_urls: set[str] = set()
            has_answer = False
            best_rel = 0.0

            while (
                frontier
                and rounds < max_rounds
                and total_queries < max_total_queries
                and len(docs) < max_docs
            ):
                intent_item = frontier.pop(0)
                query = intent_item.query.strip()
                if not query or any(query.lower() == old.lower() for old in asked):
                    continue
                asked.append(query)
                total_queries += 1
                rounds += 1
                self._emit(
                    run_id,
                    "loop.round",
                    {"round": rounds, "query": query, "sources": intent_item.sources, "rationale": intent_item.rationale},
                )
                self._emit(run_id, "search.started", {"query": query, "country": search_country})
                result = await self.final_search.search(
                    query,
                    max_results=search_max_results,
                    depth=settings.search_depth,
                    country=search_country,
                    exclude_domains=excluded,
                    sources=intent_item.sources or None,
                )
                if not result or not result.get("results"):
                    self._emit(run_id, "search.empty", {"query": query})
                    continue

                for origin, count in (result.get("origins") or {}).items():
                    origin_counts[origin] = origin_counts.get(origin, 0) + int(count)
                results = [r for r in (result.get("results") or []) if r.get("url")]
                collection.candidates += len(results)
                self._emit(
                    run_id,
                    "search.results",
                    {
                        "query": query,
                        "count": len(results),
                        "engines": result.get("engines_used") or [],
                        "origins": result.get("origins") or {},
                        "errors": result.get("errors") or {},
                    },
                )

                candidates: list[dict] = []
                for item in results:
                    url = str(item.get("url") or "")
                    canon = canonical_url(url)
                    if not url or url in sources or canon in seen_urls:
                        continue
                    seen_urls.add(canon)
                    if safety.domain_blocked(url):
                        blocked.append(url)
                        self._emit(run_id, "source.blocked", {"url": url, "reason": "blocklist"})
                        continue
                    candidates.append(item)
                    if len(candidates) >= max(max_docs, 8):
                        break

                fetched = await self._fetch_all(candidates)
                self._emit(run_id, "fetch.done", {"count": len(fetched)})

                safe_docs: list[dict] = []
                for doc in fetched:
                    if doc.get("stripped_injections"):
                        self._emit(run_id, "safety.sanitized", {"url": doc["url"], "stripped": int(doc["stripped_injections"])})
                    allowed, label = await safety.scan(doc["markdown"][:12000])
                    if not allowed:
                        blocked.append(doc["url"])
                        self._emit(run_id, "source.blocked", {"url": doc["url"], "reason": label or "safety"})
                        continue
                    if label in {"safety_unavailable", "safety_uncertain"} and label not in degraded:
                        degraded.append(label)
                    safe_docs.append(doc)

                effective_keep = max(resource_keep, 3) if len(safe_docs) > 1 else resource_keep
                selected_docs, round_best, round_has_answer, round_rel = await self._filter_resources(
                    run_id, task.question, safe_docs, degraded, effective_keep
                )
                selected_urls = {d["url"] for d in selected_docs}
                for d in safe_docs:
                    du = str(d.get("url") or "").lower()
                    if d["url"] not in selected_urls and any(
                        m in du for m in ("careers.", "jobs.", "eightfold.ai", "myworkdayjobs.com", "greenhouse.io", "lever.co")
                    ):
                        selected_docs.append(d)
                        selected_urls.add(d["url"])
                has_answer = has_answer or round_has_answer
                if round_best and (not best_url or round_has_answer or round_rel > best_rel):
                    best_url = round_best
                    best_rel = round_rel

                new_docs: list[dict] = []
                for doc in selected_docs:
                    if doc["url"] in docs:
                        continue
                    source_id = f"s{len(sources) + 1}"
                    doc["source_id"] = source_id
                    docs[doc["url"]] = doc
                    db.save_evidence(run_id, doc)
                    sources[doc["url"]] = Source(
                        id=source_id,
                        url=doc["url"],
                        title=doc["title"],
                        snippet=doc["markdown"][:400],
                        origin=str(doc.get("origin") or "web"),
                        kind=str(doc.get("kind") or "web"),
                        provider=str(doc.get("provider") or ""),
                    )
                    new_docs.append(doc)
                    self._emit(
                        run_id,
                        "source.found",
                        {"id": source_id, "url": doc["url"], "title": doc["title"], "origin": doc.get("origin")},
                    )

                if new_docs and dkg.enabled:
                    inserted = await dkg.insert(new_docs)
                    inserted_total += inserted
                    self._emit(run_id, "graph.updated", {"documents": inserted, "sources": len(docs)})
                elif new_docs:
                    self._emit(run_id, "graph.skipped", {"documents": len(new_docs), "reason": "fast_path"})
                elif rounds > 1:
                    self._emit(run_id, "status.update", {"message": "No new evidence in this round."})

                # Adaptive recovery: if DEPTH/round-1 found no source containing the answer, allow another round.
                if not has_answer and max_rounds == 1:
                    max_rounds = 2
                    max_total_queries = max(max_total_queries, 2)
                    if len(docs) >= max_docs:
                        max_docs += 2

                if len(new_docs) < settings.wis_min_new_sources and rounds >= 2 and has_answer:
                    self._emit(
                        run_id,
                        "loop.saturated",
                        {"new_sources": len(new_docs), "rounds": rounds},
                    )
                    break

                if (
                    (recursive or not has_answer)
                    and rounds < max_rounds
                    and total_queries < max_total_queries
                    and len(docs) < max_docs
                ):
                    digest = "\n".join(
                        f"- {doc['title']} ({doc['url']}): {doc['markdown'][:260]}"
                        for doc in list(docs.values())[-6:]
                    )
                    graph_for_expand: str | None = None
                    if dkg.enabled:
                        try:
                            graph_for_expand = await asyncio.wait_for(dkg.query(task.question), timeout=15)
                        except Exception:
                            graph_for_expand = None
                    next_intents = await planner.expand(
                        task.question,
                        asked,
                        digest,
                        graph_for_expand,
                        {"sources": len(docs), "origins": origin_counts, "rounds": rounds},
                    )
                    if next_intents:
                        self._emit(
                            run_id,
                            "plan.expand",
                            {"queries": [item.as_dict() for item in next_intents]},
                        )
                        frontier.extend(next_intents)

            if not docs:
                self._abstain(run_id, "no_evidence", degraded)
                return

            ledger = evaluate_coverage(task.question, list(docs.values()))
            self._emit(run_id, "coverage.ledger", ledger.as_dict())
            deep_target = _choose_deep_target(task.question, best_url, docs) or (ledger.zoom_urls[0] if ledger.zoom_urls else None)
            if settings.wis_crawl_enabled and deep_target and (best_rel >= settings.wis_resource_min_relevance or deep_target != best_url):
                before_crawl = set(docs)
                await self._crawl_best(
                    run_id,
                    task.question,
                    deep_target,
                    docs,
                    sources,
                    blocked,
                    degraded,
                    crawl_max_depth,
                    max_pages=crawl_max_pages,
                    max_rounds=crawl_max_rounds,
                )
                if dkg.enabled:
                    crawled_docs = [docs[url] for url in docs if url not in before_crawl]
                    inserted = await dkg.insert(crawled_docs)
                    inserted_total += inserted
                    if inserted:
                        self._emit(run_id, "graph.updated", {"documents": inserted, "sources": len(docs), "origin": "web_crawl"})
            if self.browser_navigator.enabled and deep_target and (ledger.missing or len(docs) < 4):
                before_browser = set(docs)
                browser_provider = await self._browser_navigate(run_id, task.question, deep_target, docs, sources, blocked, degraded)
                if dkg.enabled:
                    browser_docs = [docs[url] for url in docs if url not in before_browser]
                    inserted = await dkg.insert(browser_docs)
                    inserted_total += inserted
                    if inserted:
                        self._emit(run_id, "graph.updated", {"documents": inserted, "sources": len(docs), "origin": browser_provider or "browser"})

            ordered_docs = list(docs.values())
            primary_docs = [d for d in ordered_docs if d.get("origin") != "web_crawl" or d.get("url") == best_url]
            crawled_only = [d for d in ordered_docs if d.get("origin") == "web_crawl" and d.get("url") != best_url]
            extract_docs = (primary_docs + crawled_only)[: max(max_docs + 4, 12)]
            self._emit(run_id, "extract.started", {"documents": len(extract_docs)})
            deep_extract_task = None
            if settings.wis_resource_deepen_best and best_url and best_url in docs:
                deep_extract_task = asyncio.create_task(
                    run_extraction(
                        [docs[best_url]],
                        llm,
                        settings.wis_extract_batch_size,
                        settings.wis_resource_deep_max_units,
                        settings.wis_cluster_threshold,
                        max_chars=settings.wis_resource_deep_max_chars,
                    )
                )
            units, clusters = await run_extraction(
                extract_docs,
                llm,
                settings.wis_extract_batch_size,
                settings.wis_extract_max_units,
                settings.wis_cluster_threshold,
            )
            if deep_extract_task is not None:
                extra_units, _ = await deep_extract_task
                known = {unit.id for unit in units}
                units = units + [unit for unit in extra_units if unit.id not in known]
                clusters = ClaimClusterer(threshold=settings.wis_cluster_threshold).cluster(units)
                self._emit(run_id, "resource.deepened", {"url": best_url, "extra_units": len(extra_units)})
            collection.fetched = len(docs)
            collection.units = len(units)
            collection.clusters = len(clusters)
            collection.unique_clusters = sum(1 for cluster in clusters if cluster.count >= 2)
            collection.depth_rounds = rounds
            collection.origins = dict(sorted(origin_counts.items()))
            self._emit(
                run_id,
                "extract.done",
                {"units": len(units), "clusters": len(clusters), "unique": collection.unique_clusters},
            )
            self._emit(
                run_id,
                "cluster.done",
                {"clusters": [cluster.model_dump() for cluster in clusters[:20]]},
            )

            source_lines = [
                f"- [{doc['source_id']}] {doc['title']} ({doc.get('origin') or 'web'}): "
                f"{str(doc.get('markdown') or '').replace(chr(10), ' ')[:360]}"
                for doc in list(docs.values())[:8]
            ]
            source_lines.extend(
                f"- corroborated [{', '.join(cluster.source_ids)}]: {cluster.text[:220]}"
                for cluster in clusters[:12]
            )
            source_digest = "\n".join(source_lines)[:3500]
            structure = await planner_agent.plan_structure(task.question, source_digest)
            response_views = structure["views"]
            self._emit(
                run_id,
                "response.plan",
                {
                    "layout": layout_for(response_views),
                    "query_type": structure["query_type"],
                    "sections": structure["sections"],
                    "visualizations": structure["visualizations"],
                    "views": [view.model_dump() for view in response_views],
                },
            )
            self._emit(run_id, "status.update", {"message": "Synthesizing from the knowledge graph."})
            graph_context = None
            if dkg.enabled:
                try:
                    graph_context = await asyncio.wait_for(dkg.query(task.question), timeout=settings.dkg_query_timeout)
                except Exception:
                    graph_context = None
                if not graph_context:
                    degraded.append("dkg_unavailable")

            media_task = asyncio.create_task(
                attach_relevant_media(
                    task.question,
                    list(docs.values()),
                    exclude_domains=safety.exclude_domains,
                )
            )
            answer = await self._synthesize(
                task.question,
                docs,
                graph_context,
                degraded,
                response_views,
                clusters,
                memory_context=task.memory_context,
                sections_plan=structure["sections"],
                visualizations_plan=structure["visualizations"],
                query_type=structure["query_type"],
            )
            try:
                web_media = await media_task
            except Exception:  # noqa: BLE001
                web_media = []
            merged_media: list[dict] = []
            seen_media: set[str] = set()
            for item in web_media + list(answer.media or []):
                if not isinstance(item, dict):
                    continue
                murl = str(item.get("url") or "").strip()
                if not murl or safety.domain_blocked(murl):
                    continue
                canon_m = canonical_url(murl)
                if canon_m in seen_media:
                    continue
                seen_media.add(canon_m)
                merged_media.append(item)
            answer.media = merged_media[:14]
            if answer.media:
                self._emit(
                    run_id,
                    "media.attached",
                    {
                        "images": sum(1 for m in answer.media if m.get("type") == "image"),
                        "videos": sum(1 for m in answer.media if m.get("type") == "video"),
                        "documents": sum(1 for m in answer.media if m.get("type") == "document"),
                    },
                )
            if readonly_discovery:
                steps = [
                    "WIS found these options read-only; complete seat selection, login/OTP, and payment directly on the site.",
                ]
                home = next(
                    (
                        url
                        for key, url in _EXTERNAL_SITE_HOME.items()
                        if key in (discovery_site or "")
                    ),
                    None,
                )
                if home:
                    steps.append(f"Open {home} to complete the booking.")
                answer.next_steps = list(dict.fromkeys(list(answer.next_steps or []) + steps))
                answer.degraded = list(
                    dict.fromkeys(list(answer.degraded or []) + ["live_checkout_requires_human"])
                )
            answer.run_id = run_id
            answer.units = units
            answer.clusters = clusters
            answer.collection = collection.as_dict()
            answer.layout = layout_for(response_views)
            answer.coverage.searched = len(sources) + len(blocked)
            answer.coverage.blocked = len(blocked)
            answer.coverage.origins = dict(sorted(origin_counts.items()))
            answer.coverage.independent_domains = len(
                {urlparse(doc["url"]).hostname for doc in docs.values() if urlparse(doc["url"]).hostname}
            )
            answer.coverage.corroborated_claims = sum(1 for claim in answer.claims if claim.verified)
            _fresh_counts = [s.freshness for s in answer.sources]
            answer.coverage.fresh_sources = _fresh_counts.count("fresh")
            answer.coverage.aging_sources = _fresh_counts.count("aging")
            answer.coverage.stale_sources = _fresh_counts.count("stale")
            answer.coverage.unknown_freshness = _fresh_counts.count("unknown")
            answer.coverage.rounds = rounds
            gaps = [f"blocked:{u}" for u in blocked[:5]]
            if any(not claim.verified for claim in answer.claims):
                gaps.append("single_source_claims")
            answer.coverage.gaps = list(dict.fromkeys(answer.coverage.gaps + gaps))
            answer.views = self._compose_views(response_views, answer)

            if not answer.bullets or not answer.claims:
                if "llm_unavailable" in answer.degraded:
                    db.finish_run(run_id, "degraded", answer.model_dump(mode="json"))
                    self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
                    self._emit(run_id, "run.finished", {"status": "degraded", "reason": "llm_unavailable"})
                    return
                self._abstain(run_id, "verification_failed", answer.degraded)
                return

            if any(not claim.anchors for claim in answer.claims):
                answer.degraded = list(dict.fromkeys(answer.degraded + ["unanchored_claims"]))
            if any(not claim.verified for claim in answer.claims):
                answer.degraded = list(dict.fromkeys(answer.degraded + ["single_source_claims"]))

            self._emit(
                run_id,
                "verification.summary",
                {
                    "claims": len(answer.claims),
                    "verified": answer.coverage.corroborated_claims,
                    "independent_domains": answer.coverage.independent_domains,
                    "rounds": rounds,
                },
            )
            status = "degraded" if answer.degraded else "succeeded"
            db.finish_run(run_id, status, answer.model_dump(mode="json"))
            self._emit(run_id, "answer.ready", answer.model_dump(mode="json"))
            self._emit(run_id, "run.finished", {"status": status, "inserted": inserted_total, "rounds": rounds})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("run failed")
            db.finish_run(run_id, "failed", error=str(exc))
            self._emit(run_id, "run.failed", {"error": str(exc)})
            self._emit(run_id, "run.finished", {"status": "failed"})


engine = RunEngine()
