from __future__ import annotations

import pytest

from app.resource_selector import ResourceSelector, _clamp01, _lexical_score
from app.sources.base import tokens


class NoLLM:
    enabled = False


class FakeLLM:
    enabled = True

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def complete_json(self, messages, temperature=0.0, max_tokens=1400):
        self.calls.append(messages)
        return self.payload


def _doc(sid, url, title, markdown):
    return {"source_id": sid, "url": url, "title": title, "markdown": markdown}


QUESTION = "Micron Technology job openings focused on AI, with locations and requirements"

CAREERS = _doc(
    "s1",
    "https://www.micron.com/about/careers",
    "Micron Careers",
    "Micron Technology job openings focused on AI. Apply now. Locations and requirements listed.",
)
JUNK = _doc("s2", "https://example.com/blog", "Random blog", "a story about sandwiches and weather today")


def test_clamp01():
    assert _clamp01(1.5, 0.0) == 1.0
    assert _clamp01(-1, 0.0) == 0.0
    assert _clamp01("nope", 0.3) == 0.3
    assert _clamp01(None, 0.4) == 0.4


def test_lexical_score_prefers_relevant():
    qt = tokens(QUESTION)
    assert _lexical_score(qt, CAREERS) > _lexical_score(qt, JUNK)


async def test_lexical_fallback_filters_junk_and_picks_best():
    sel = ResourceSelector(NoLLM())
    res = await sel.select(QUESTION, [CAREERS, JUNK], keep=4, min_relevance=0.30, max_chars=1600)
    assert res.best_source_id == "s1"
    assert [d["source_id"] for d in res.selected] == ["s1"]
    assert [d["source_id"] for d in res.dropped] == ["s2"]
    assert "resource_filter_llm_unavailable" in res.degraded
    assert res.best_relevance > 0


async def test_empty_input():
    res = await ResourceSelector(NoLLM()).select(QUESTION, [], keep=1, min_relevance=0.3, max_chars=100)
    assert res.selected == [] and res.best_source_id is None


async def test_keep_at_least_one_when_no_strong_source():
    only_junk = [JUNK]
    res = await ResourceSelector(NoLLM()).select(QUESTION, only_junk, keep=1, min_relevance=0.99, max_chars=100)
    assert len(res.selected) == 1
    assert "no_strong_source_found" in res.degraded


async def test_llm_selection_and_hybrid_rerank():
    payload = {
        "selections": [
            {"id": "s2", "relevance": 0.1, "contains_answer": False, "reason": "junk", "key_facts": []},
            {"id": "s1", "relevance": 0.9, "contains_answer": True, "reason": "careers", "key_facts": ["AI jobs"]},
        ],
        "coverage_note": "careers page found",
    }
    llm = FakeLLM(payload)
    res = await ResourceSelector(llm).select(QUESTION, [CAREERS, JUNK], keep=1, min_relevance=0.30, max_chars=1600)
    assert res.best_source_id == "s1"
    assert res.selected[0]["source_id"] == "s1"
    assert res.coverage_note == "careers page found"
    assert res.best_relevance >= 0.9
    assert 0.0 <= res.mean_relevance <= 1.0
    assert res.relevance_at_kept == pytest.approx(res.best_relevance)
    scores = {s.source_id: s for s in res.scores}
    assert scores["s1"].key_facts == ["AI jobs"]


async def test_llm_failure_falls_back_to_lexical():
    llm = FakeLLM(None)
    res = await ResourceSelector(llm).select(QUESTION, [CAREERS, JUNK], keep=1, min_relevance=0.3, max_chars=100)
    assert res.best_source_id == "s1"
    assert "resource_filter_llm_unavailable" in res.degraded


async def test_unknown_ids_are_ignored_and_missing_scored():
    payload = {"selections": [{"id": "nope", "relevance": 1.0, "contains_answer": True}]}
    res = await ResourceSelector(FakeLLM(payload)).select(QUESTION, [CAREERS], keep=1, min_relevance=0.3, max_chars=100)
    ids = {s.source_id for s in res.scores}
    assert "nope" not in ids
    assert "s1" in ids
