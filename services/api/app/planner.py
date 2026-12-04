from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .config import settings
from .llm import LLM, llm as default_llm
from .prompts_loader import render_prompt

logger = logging.getLogger("wis.planner")

_SOURCE_MENU = (
    "web (general web search), gdelt (global news events, 65 languages), "
    "usgs/emsc (earthquakes), gdacs (disasters), nws (US weather alerts), "
    "who/cdc (health outbreaks), cisa_kev/nvd (cyber vulnerabilities), "
    "openalex (research papers), gleif (company registry), realtime (live event store)"
)


@dataclass(slots=True)
class QueryIntent:
    query: str
    sources: list[str] = field(default_factory=list)
    rationale: str = ""
    kind: str = "seed"

    def as_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "sources": self.sources,
            "rationale": self.rationale,
            "kind": self.kind,
        }


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def _similar(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    return len(ta & tb) / len(ta | tb) >= 0.8


class ResearchPlanner:
    """Intelligent recursive query planning: decompose, route, expand on gaps."""

    def __init__(self, model: LLM | None = None) -> None:
        self.model = model or default_llm

    @property
    def enabled(self) -> bool:
        return bool(settings.wis_recursive_enabled and self.model.enabled)

    async def plan(self, question: str) -> list[QueryIntent]:
        if not self.enabled:
            return [QueryIntent(question)]
        sys_prompt = render_prompt(
            "query_planner",
            "You are a careful research planner. Output JSON only.",
            source_menu=_SOURCE_MENU,
        )
        data = await self.model.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"<question>\n{question}\n</question>"},
            ],
            temperature=0.0,
            max_tokens=500,
        )
        intents = self._sanitize((data or {}).get("queries") or [], [], kind="seed")
        return intents[: settings.wis_max_queries_per_round] or [QueryIntent(question)]

    async def expand(
        self,
        question: str,
        asked: list[str],
        evidence_digest: str,
        graph_context: str | None,
        coverage: dict[str, Any],
    ) -> list[QueryIntent]:
        if not self.enabled:
            return []
        sys_prompt = render_prompt(
            "gap_expander",
            "You are a research gap analyst. Output JSON only.",
            source_menu=_SOURCE_MENU,
        )
        data = await self.model.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"<question>\n{question}\n</question>\n\n"
                        f"<asked_queries>\n{asked}\n</asked_queries>\n\n"
                        f"<coverage>\n{coverage}\n</coverage>\n\n"
                        f"<evidence_digest>\n{evidence_digest[:6000]}\n</evidence_digest>\n\n"
                        f"<knowledge_graph>\n{(graph_context or '(none)')[:3000]}\n</knowledge_graph>"
                    ),
                },
            ],
            temperature=0.1,
            max_tokens=600,
        )
        intents = self._sanitize((data or {}).get("queries") or [], asked, kind="gap")
        return intents[: settings.wis_max_queries_per_round]

    def _sanitize(self, raw: Any, asked: list[str], kind: str) -> list[QueryIntent]:
        intents: list[QueryIntent] = []
        seen = list(asked)
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, str):
                query, sources, rationale = item, [], ""
            elif isinstance(item, dict):
                query = str(item.get("query") or "").strip()
                sources = [str(s).strip().lower() for s in (item.get("sources") or []) if str(s).strip()]
                rationale = str(item.get("rationale") or "")[:300]
            else:
                continue
            if len(query) < 4 or len(query) > 200:
                continue
            if any(_similar(query, old) for old in seen):
                continue
            seen.append(query)
            intents.append(QueryIntent(query=query, sources=sources, rationale=rationale, kind=kind))
            if len(intents) >= settings.wis_max_queries_per_round:
                break
        return intents


planner = ResearchPlanner()
