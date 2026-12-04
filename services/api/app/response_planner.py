from __future__ import annotations

import logging
from typing import Any

from .llm import LLM, llm as default_llm
from .models import ViewSpec
from .prompts_loader import render_prompt

logger = logging.getLogger("wis.response_planner")

SECTION_MENU = {
    "direct_answer": "Direct Answer — crisp 2-4 sentence bottom-line answer (BLUF)",
    "executive_summary": "Executive Summary — high-level takeaways and scope",
    "description": "Overview & Description — definitions, background, and context",
    "architecture": "Architecture — components, layers, data flow, and interfaces",
    "methodology": "Methodology — retrieval/evaluation approach, criteria, or workflow",
    "findings": "Findings — specific evidence-backed results with source citations",
    "comparative_analysis": "Comparative Analysis — structured side-by-side trade-offs, pros and cons",
    "benchmarks": "Benchmarks & Metrics — quantitative performance, numbers, latency, cost",
    "analysis": "Analysis — deeper reasoning weighing evidence quality, drivers, and conflicts",
    "limitations": "Limitations & Caveats — gaps, stale data, single-source risks, edge cases",
    "recommendations": "Recommendations — actionable, evidence-grounded next steps",
}

SECTION_TITLES = {
    "direct_answer": "Summary",
    "executive_summary": "Executive Summary",
    "description": "Overview",
    "architecture": "Architecture",
    "methodology": "Methodology",
    "findings": "Findings",
    "comparative_analysis": "Comparative Analysis",
    "benchmarks": "Benchmarks & Metrics",
    "analysis": "Analysis",
    "limitations": "Limitations & Caveats",
    "recommendations": "Recommendations",
}

VISUALIZATION_MENU = {
    "comparison_table": "comparison/listing/specs table",
    "architecture_diagram": "mermaid flowchart / architecture / sequence diagram",
    "metric_cards": "compact KPI summary cards",
    "trend_chart": "bar or line series chart",
    "timeline": "chronological dated timeline",
    "entity_network": "entity/relationship network graph",
    "geo_map": "geographic distribution map",
    "source_gallery": "image or video media gallery",
}

VIEW_MENU = {
    "narrative": "summary, structured sections, findings, analysis, recommendations",
    "metrics": "confidence, coverage, verified claims, source mix",
    "timeline": "dated events in chronological order",
    "table": "compare rows: options, jobs, specs, benchmarks",
    "chart": "bar/line series for numeric or trend data",
    "evidence": "source cards with origin, title, URL, snippet, image",
    "gallery": "image cards with captions and source attribution",
    "video": "video links/thumbnails with source attribution",
    "cards": "compact entity/metric cards",
    "network": "entities, relations, sources and claims as a graph",
    "geo": "countries/states/places with event intensity or counts",
    "dossier": "single entity profile: what it is, key facts, status, sources",
    "inspector": "extracted evidence units, claim clusters, and raw sanitized source documents",
}

_QUERY_PRESETS: dict[str, dict[str, list[str]]] = {
    "architecture_technical": {
        "sections": ["direct_answer", "architecture", "findings", "limitations"],
        "visualizations": ["architecture_diagram"],
    },
    "comparison": {
        "sections": ["direct_answer", "comparative_analysis", "analysis", "limitations"],
        "visualizations": ["comparison_table"],
    },
    "lookup_list": {
        "sections": ["direct_answer", "findings", "limitations"],
        "visualizations": ["comparison_table"],
    },
    "profile": {
        "sections": ["direct_answer", "description", "findings"],
        "visualizations": [],
    },
    "research": {
        "sections": ["direct_answer", "findings", "analysis", "limitations"],
        "visualizations": [],
    },
}

_VIZ_TO_VIEW = {
    "comparison_table": "table",
    "metric_cards": "cards",
    "trend_chart": "chart",
    "timeline": "timeline",
    "entity_network": "network",
    "geo_map": "geo",
    "source_gallery": "gallery",
}

_SYSTEM = """You are WIS's response template architect (Perplexity / Deep Research BLUF + Inverted Pyramid style).
Choose the cleanest, most readable section structure and visualizations tailored specifically to the user's question.
Always put `direct_answer` first so the reader grasps the bottom line in 5 seconds, then add only focused sections and visualizations genuinely supported by the evidence. Return JSON only."""


def classify_query_type(question: str) -> str:
    q = (question or "").lower()
    if any(w in q for w in ("architecture", "system design", "how does", "pipeline", "diagram", "workflow", "protocol", "internals", "implementation")):
        return "architecture_technical"
    if any(w in q for w in ("compare", "comparison", " versus ", " vs ", "alternatives", "benchmark", "benchmarks", "difference between")):
        return "comparison"
    if any(w in q for w in ("job", "jobs", "opening", "openings", "careers", "list of", "top ", "best ", "options", "tools", "products")):
        return "lookup_list"
    if any(w in q for w in ("who is", "who owns", "profile", "dossier", "cve-", "company overview")):
        return "profile"
    return "research"


class ResponsePlanner:
    """Chooses query-adaptive report sections, visualizations, and view specs."""

    def __init__(self, model: LLM | None = None) -> None:
        self.model = model or default_llm

    @property
    def enabled(self) -> bool:
        return bool(self.model.enabled)

    async def plan_structure(self, question: str, source_digest: str) -> dict[str, Any]:
        qtype = classify_query_type(question)
        preset = _QUERY_PRESETS.get(qtype, _QUERY_PRESETS["research"])
        sections = list(preset["sections"])
        visualizations = list(preset["visualizations"])
        raw_views: list[dict[str, Any]] = []

        if self.enabled:
            section_menu = "\n".join(f"- {k}: {v}" for k, v in SECTION_MENU.items())
            viz_menu = "\n".join(f"- {k}: {v}" for k, v in VISUALIZATION_MENU.items())
            sys_prompt = render_prompt(
                "response_planner",
                _SYSTEM,
                section_menu=section_menu,
                visualization_menu=viz_menu,
            )
            data = await self.model.complete_json(
                [
                    {"role": "system", "content": sys_prompt},
                    {
                        "role": "user",
                        "content": (
                            f"<question>\n{question}\n</question>\n\n"
                            f"<evidence_digest>\n{source_digest[:3500]}\n</evidence_digest>"
                        ),
                    },
                ],
                temperature=0.1,
                max_tokens=700,
            )
            if isinstance(data, dict):
                cand_qtype = str(data.get("query_type") or "").strip()
                if cand_qtype in _QUERY_PRESETS:
                    qtype = cand_qtype
                cand_sec = [str(s).strip() for s in (data.get("sections") or []) if str(s).strip() in SECTION_MENU]
                if cand_sec:
                    if "direct_answer" not in cand_sec:
                        cand_sec.insert(0, "direct_answer")
                    sections = list(dict.fromkeys(cand_sec))[:9]
                cand_viz = [str(v).strip() for v in (data.get("visualizations") or []) if str(v).strip() in VISUALIZATION_MENU]
                visualizations = list(dict.fromkeys(cand_viz))[:6]
                if isinstance(data.get("views"), list):
                    raw_views = data["views"]
        views = self._sanitize(raw_views, question, visualizations)
        return {
            "query_type": qtype,
            "sections": sections,
            "visualizations": visualizations,
            "views": views,
        }

    async def plan(self, question: str, source_digest: str) -> list[ViewSpec]:
        structured = await self.plan_structure(question, source_digest)
        return structured["views"]

    def _sanitize(self, raw: Any, question: str, visualizations: list[str] | None = None) -> list[ViewSpec]:
        views: list[ViewSpec] = []
        seen: set[str] = set()
        for item in raw if isinstance(raw, list) else []:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "").strip().lower()
            if kind not in VIEW_MENU or kind in seen:
                continue
            seen.add(kind)
            views.append(
                ViewSpec(
                    type=kind,
                    title=str(item.get("title") or VIEW_MENU[kind].split(",")[0])[:80],
                    priority=int(item.get("priority") or len(views) + 1),
                    config=item.get("config") if isinstance(item.get("config"), dict) else {},
                )
            )
            if len(views) >= 4:
                break

        for viz in visualizations or []:
            mapped = _VIZ_TO_VIEW.get(viz)
            if mapped and mapped in VIEW_MENU and mapped not in seen and len(views) < 4:
                seen.add(mapped)
                views.append(ViewSpec(type=mapped, title=VIEW_MENU[mapped].split(",")[0], priority=len(views) + 1))

        text = question.lower()
        geo_signals = ("map", "where", "region", "state", "province", "city", "country", "india", "china", "us", "uk", "europe", "africa", "asia", "middle east")
        entity_signals = ("cve-", "company", "corporation", "who is", "who owns", "profile", "dossier", "ownership", "lei")
        views = [
            view
            for view in views
            if not (view.type == "geo" and not any(word in text for word in geo_signals))
            and not (view.type == "dossier" and not any(word in text for word in entity_signals))
        ]
        seen = {view.type for view in views}
        if not views:
            return self._fallback(question)
        if "narrative" not in seen:
            views.insert(0, ViewSpec(type="narrative", title="Summary", priority=0))
        return sorted(views, key=lambda view: view.priority)[:4]

    def _fallback(self, question: str) -> list[ViewSpec]:
        text = question.lower()
        kinds: list[str] = ["narrative"]
        if any(word in text for word in (
            "map", "where", "region", "state", "province", "city", "country",
            "india", "china", "us", "uk", "europe", "africa", "asia", "middle east",
        )):
            kinds.append("geo")
        if any(word in text for word in (
            "today", "latest", "yesterday", "week", "month", "timeline", "happened",
            "event", "attack", "protest", "war", "conflict", "election", "flood",
            "earthquake", "outbreak", "crisis",
        )):
            kinds.append("timeline")
        if any(word in text for word in ("compare", "versus", " vs ", "top", "list", "job", "jobs", "options", "trends")):
            kinds.append("table")
        if any(word in text for word in ("price", "rate", "trend", "growth", "count", "number", "how many", "percentage", "benchmark")):
            kinds.append("chart")
        if any(word in text for word in ("who owns", "ownership", "relations", "network", "connected", "links", "actors")):
            kinds.append("network")
        if any(word in text for word in ("who is", "cve-", "company", "dossier", "profile", "ownership")):
            kinds.append("dossier")
        if any(word in text for word in ("image", "photo", "picture", "visual", "video", "footage", "watch")):
            kinds.append("gallery")
        kinds.extend(["metrics", "evidence"])
        unique: list[str] = []
        for kind in kinds:
            if kind not in unique:
                unique.append(kind)
        return [ViewSpec(type=kind, title=VIEW_MENU[kind].split(",")[0], priority=index) for index, kind in enumerate(unique[:4])]


def layout_for(views: list[ViewSpec]) -> str:
    return "dashboard" if len(views) >= 3 else "split" if len(views) == 2 else "brief"


planner_agent = ResponsePlanner()
