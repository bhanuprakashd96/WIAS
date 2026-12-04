from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .llm import LLM
from .prompts_loader import load_prompt
from .sources.base import tokens

logger = logging.getLogger("wis.resource_selector")

_SYSTEM = """You are WIS's source-selection agent.
Given a question and a list of fetched web documents, decide which documents actually contain
information that answers the question, and rank the best resource first.
Judge substance, not style: a page that merely mentions keywords, is a list of links, an ad,
a paywall stub, an index, or a duplicate does NOT contain the answer.
Score relevance 0.0-1.0. Set contains_answer=true only if the document holds concrete facts,
numbers, dates, names, quotes, or analysis that respond to the question.
Extract key_facts verbatim from the document; never invent.
Return JSON only:
{"selections":[{"id":"<source_id>","relevance":0.0,"contains_answer":true,"reason":"...","key_facts":["..."]}],
"best":"<source_id or null>","coverage_note":"..."}"""


@dataclass(slots=True)
class SourceScore:
    source_id: str
    url: str
    title: str
    relevance: float
    contains_answer: bool
    reason: str
    key_facts: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ResourceSelection:
    selected: list[dict[str, Any]]
    scores: list[SourceScore]
    dropped: list[dict[str, Any]]
    best_source_id: str | None
    coverage_note: str
    degraded: list[str]
    best_relevance: float = 0.0
    mean_relevance: float = 0.0
    relevance_at_kept: float = 0.0


def _clamp01(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number))


def _lexical_score(question_tokens: set[str], doc: dict[str, Any]) -> float:
    if not question_tokens:
        return 0.5
    title = tokens(str(doc.get("title") or ""))
    body = tokens(str(doc.get("markdown") or "")[:8000])
    title_hits = len(question_tokens & title) / len(question_tokens)
    body_hits = len(question_tokens & body) / len(question_tokens)
    return max(0.0, min(1.0, 0.4 * title_hits + 0.6 * body_hits))


def _ordered_candidates(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [doc for doc in docs if str(doc.get("url") or "").strip()]


class ResourceSelector:
    """LLM-backed source-selection agent: keep sources that contain the answer, rank best first."""

    def __init__(self, model: LLM) -> None:
        self.model = model

    async def select(
        self,
        question: str,
        docs: list[dict[str, Any]],
        keep: int,
        min_relevance: float,
        max_chars: int,
    ) -> ResourceSelection:
        candidates = _ordered_candidates(docs)
        keep = max(1, keep)
        if not candidates:
            return ResourceSelection([], [], [], None, "", [])

        scores, coverage_note, degraded = await self._score(question, candidates, max_chars)
        kept = [s for s in scores if s.relevance >= min_relevance or s.contains_answer]
        kept.sort(key=lambda s: s.relevance, reverse=True)
        chosen = kept[:keep] if kept else sorted(scores, key=lambda s: s.relevance, reverse=True)[:1]
        if not kept and chosen:
            degraded.append("no_strong_source_found")
        chosen_ids = {s.source_id for s in chosen}
        by_id = {str(doc.get("source_id")): doc for doc in candidates}
        selected = [by_id[s.source_id] for s in chosen if s.source_id in by_id]
        dropped = [doc for doc in candidates if str(doc.get("source_id")) not in chosen_ids]
        best = chosen[0].source_id if chosen else None
        best_relevance = chosen[0].relevance if chosen else 0.0
        mean_relevance = round(sum(s.relevance for s in scores) / len(scores), 4) if scores else 0.0
        relevance_at_kept = round(sum(s.relevance for s in chosen) / len(chosen), 4) if chosen else 0.0
        return ResourceSelection(
            selected, scores, dropped, best, coverage_note, degraded,
            best_relevance=round(best_relevance, 4),
            mean_relevance=mean_relevance,
            relevance_at_kept=relevance_at_kept,
        )

    async def _score(
        self, question: str, candidates: list[dict[str, Any]], max_chars: int
    ) -> tuple[list[SourceScore], str, list[str]]:
        if not self.model.enabled:
            return self._lexical_all(question, candidates), "", ["resource_filter_llm_unavailable"]
        blocks = []
        for doc in candidates:
            excerpt = str(doc.get("markdown") or "")[:max_chars]
            blocks.append(
                f"[{doc.get('source_id')}] {doc.get('title')} ({doc.get('url')}) "
                f"origin={doc.get('origin') or 'web'}\n{excerpt}"
            )
        data = await self.model.complete_json(
            [
                {"role": "system", "content": load_prompt("resource_selector", _SYSTEM)},
                {
                    "role": "user",
                    "content": (
                        f"<question>\n{question[:2000]}\n</question>\n\n"
                        "<documents>\n" + "\n\n".join(blocks)[:60000] + "\n</documents>"
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=2400,
        )
        if not data or not isinstance(data.get("selections"), list):
            logger.warning("resource selector unavailable; lexical fallback")
            return self._lexical_all(question, candidates), "", ["resource_filter_llm_unavailable"]
        valid_ids = {str(doc.get("source_id")) for doc in candidates}
        scores = self._parse_selections(data["selections"], candidates, valid_ids, question)
        if not scores:
            return self._lexical_all(question, candidates), "", ["resource_filter_llm_unavailable"]
        return scores, str(data.get("coverage_note") or "")[:600], []

    def _parse_selections(
        self, selections: list[Any], candidates: list[dict[str, Any]], valid_ids: set[str], question: str = ""
    ) -> list[SourceScore]:
        by_id = {str(doc.get("source_id")): doc for doc in candidates}
        question_tokens = tokens(question)
        out: list[SourceScore] = []
        seen: set[str] = set()
        for item in selections:
            if not isinstance(item, dict):
                continue
            source_id = str(item.get("id") or item.get("source_id") or "").strip()
            if source_id not in valid_ids or source_id in seen:
                continue
            seen.add(source_id)
            doc = by_id[source_id]
            key_facts = [str(x)[:300] for x in (item.get("key_facts") or []) if str(x).strip()][:8]
            relevance = _clamp01(item.get("relevance"), 0.0)
            if bool(item.get("contains_answer")):
                relevance = min(1.0, relevance + 0.03)
            out.append(
                SourceScore(
                    source_id=source_id,
                    url=str(doc.get("url") or ""),
                    title=str(doc.get("title") or ""),
                    relevance=relevance,
                    contains_answer=bool(item.get("contains_answer")),
                    reason=str(item.get("reason") or "")[:300],
                    key_facts=key_facts,
                )
            )
        for doc in candidates:
            source_id = str(doc.get("source_id"))
            if source_id not in seen:
                out.append(SourceScore(source_id, str(doc.get("url") or ""), str(doc.get("title") or ""), _lexical_score(question_tokens, doc), False, "not_scored"))
        out.sort(key=lambda s: s.relevance, reverse=True)
        return out

    def _lexical_all(self, question: str, candidates: list[dict[str, Any]]) -> list[SourceScore]:
        question_tokens = tokens(question)
        scores = [
            SourceScore(
                source_id=str(doc.get("source_id")),
                url=str(doc.get("url") or ""),
                title=str(doc.get("title") or ""),
                relevance=_lexical_score(question_tokens, doc),
                contains_answer=_lexical_score(question_tokens, doc) > 0.0,
                reason="lexical_fallback",
            )
            for doc in candidates
        ]
        scores.sort(key=lambda s: s.relevance, reverse=True)
        return scores
