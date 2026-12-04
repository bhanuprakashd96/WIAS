from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .llm import LLM
from .prompts_loader import load_prompt

logger = logging.getLogger("wis.depth_breadth")

DEPTH = "depth"
BREADTH = "breadth"
MIXED = "mixed"

_SYSTEM = """You are WIS's autonomous retrieval-strategy agent. Decide DEPTH/BREADTH/MIXED and the crawl plan.
DEPTH: one canonical source answers it; drill in; recurse links; exact/complete extraction.
BREADTH: open-ended research, comparisons, recommendations, or corroboration across sources.
MIXED: independent sources plus deep reading of the best ones.
Choose crawl_max_depth from observed/task-anticipated site structure, not a fixed profile: use 1 for a single page,
2-4 for ordinary linked sections, and higher values only for nested catalogs/documentation that need them.
Choose crawl_max_pages as the minimum URL budget likely to satisfy the request, up to 100; it is a hard cap.
Choose crawl_max_rounds from 1-8 so crawling can stop early on coverage or continue when relevant links remain.
Return JSON only: {"mode":"depth|breadth|mixed","crawl_max_depth":3,"crawl_max_pages":24,
"crawl_max_rounds":4,"reason":"short","confidence":0.0}"""

_URL_RE = re.compile(r"https?://|www\.|\.com|\.org|\.gov|\.edu|\.io|\.net", re.I)
_DEPTH_WORDS = (
    "careers", "career", "jobs", "job opening", "apply", "this page", "this site", "this url",
    "recursively", "crawl", "all ", "every", "each", "exhaustive", "complete list", "full list",
    "exact", "official source", "document", "pdf", "from this", "on this site", "within", "children",
)
_BREADTH_WORDS = (
    "compare", "comparison", " vs ", "versus", "best", "top", "which", "recommend", "alternatives",
    "options", "market", "survey", "overview", "landscape", "competitors", "competitor", "review",
    "what are", "who are", "corroborate", "multiple sources", "across sources", "verify", "research",
)


@dataclass(slots=True)
class DepthBreadthDecision:
    mode: str
    resource_keep: int
    max_rounds: int
    max_total_queries: int
    recursive: bool
    crawl_max_depth: int
    crawl_max_pages: int
    crawl_max_rounds: int
    max_docs: int
    search_max_results: int
    min_independent_domains: int
    confidence: float
    reason: str
    degraded: list[str] = field(default_factory=list)

    @property
    def focus_depth(self) -> bool:
        return self.mode == DEPTH


def _profile(mode: str, reason: str, confidence: float, degraded: list[str]) -> DepthBreadthDecision:
    if mode == DEPTH:
        return DepthBreadthDecision(DEPTH, 1, 1, 1, False, 10, 100, 4, 4, 6, 1, confidence, reason, degraded)
    if mode == BREADTH:
        return DepthBreadthDecision(BREADTH, 4, 3, 8, True, 1, 8, 2, 8, 12, 3, confidence, reason, degraded)
    return DepthBreadthDecision(MIXED, 2, 2, 4, True, 3, 24, 3, 8, 12, 3, confidence, reason, degraded)


def _clamp_mode(value: Any) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in {DEPTH, BREADTH, MIXED} else MIXED


def _lexical(question: str) -> str:
    lowered = question.lower()
    has_url = bool(_URL_RE.search(question))
    depth_hits = sum(1 for w in _DEPTH_WORDS if w in lowered)
    breadth_hits = sum(1 for w in _BREADTH_WORDS if w in lowered)
    if has_url or depth_hits > breadth_hits:
        return DEPTH
    if breadth_hits > depth_hits:
        return BREADTH
    return MIXED


def _bounded_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


class DepthBreadthAgent:
    """Decides per query: go deep on one best source, or go broad across many, or mixed."""

    def __init__(self, model: LLM | None = None) -> None:
        self.model = model

    async def decide(self, question: str) -> DepthBreadthDecision:
        if self.model is not None and self.model.enabled:
            data = await self.model.complete_json(
                [
                    {"role": "system", "content": load_prompt("depth_breadth", _SYSTEM)},
                    {"role": "user", "content": f"<question>\n{question[:2000]}\n</question>"},
                ],
                temperature=0.0,
                max_tokens=200,
            )
            if data:
                mode = _clamp_mode(data.get("mode"))
                try:
                    confidence = max(0.0, min(1.0, float(data.get("confidence", 0.6))))
                except (TypeError, ValueError):
                    confidence = 0.6
                decision = _profile(mode, str(data.get("reason") or "")[:300], confidence, [])
                decision.crawl_max_depth = _bounded_int(
                    data.get("crawl_max_depth"), decision.crawl_max_depth, 1, 10
                )
                decision.crawl_max_pages = _bounded_int(
                    data.get("crawl_max_pages"), decision.crawl_max_pages, 1, 100
                )
                decision.crawl_max_rounds = _bounded_int(
                    data.get("crawl_max_rounds"), decision.crawl_max_rounds, 1, 8
                )
                return decision
            return _profile(_lexical(question), "strategy_llm_unavailable", 0.5, ["strategy_llm_unavailable"])
        return _profile(_lexical(question), "lexical_fallback", 0.5, ["strategy_llm_unavailable"])
