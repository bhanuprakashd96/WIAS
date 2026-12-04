from __future__ import annotations

from app.depth_breadth import BREADTH, DEPTH, MIXED, DepthBreadthAgent, _clamp_mode, _lexical, _profile


class NoLLM:
    enabled = False


class FakeLLM:
    enabled = True

    def __init__(self, payload):
        self.payload = payload

    async def complete_json(self, messages, temperature=0.0, max_tokens=1400):
        return self.payload


def test_clamp_mode():
    assert _clamp_mode("depth") == DEPTH
    assert _clamp_mode("BREADTH") == BREADTH
    assert _clamp_mode("nonsense") == MIXED
    assert _clamp_mode(None) == MIXED


def test_lexical_depth_on_named_site_and_completeness():
    assert _lexical("https://www.micron.com/about/careers list every job opening") == DEPTH
    assert _lexical("Micron careers jobs on this site") == DEPTH
    assert _lexical("crawl recursively all children pages") == DEPTH


def test_lexical_breadth_on_comparison():
    assert _lexical("compare top 5 AI job boards and recommend best") == BREADTH
    assert _lexical("what are alternatives vs competitors, multiple sources") == BREADTH


def test_lexical_mixed_default():
    assert _lexical("tell me about micron") == MIXED


def test_profiles_depth_not_breadth():
    d = _profile(DEPTH, "x", 0.9, [])
    assert d.focus_depth and d.resource_keep == 1 and d.max_rounds == 1 and not d.recursive and d.crawl_max_depth == 10
    b = _profile(BREADTH, "x", 0.9, [])
    assert not b.focus_depth and b.resource_keep >= 3 and b.max_rounds >= 2 and b.recursive and b.crawl_max_depth == 1
    m = _profile(MIXED, "x", 0.9, [])
    assert not m.focus_depth and m.recursive


async def test_agent_lexical_without_model():
    d = await DepthBreadthAgent(NoLLM()).decide("https://www.micron.com/about/careers list every job opening")
    assert d.mode == DEPTH
    assert "strategy_llm_unavailable" in d.degraded


async def test_agent_llm_decision():
    agent = DepthBreadthAgent(FakeLLM({"mode": "depth", "reason": "one canonical site", "confidence": 0.88}))
    d = await agent.decide("anything")
    assert d.mode == DEPTH and d.focus_depth and d.confidence == 0.88 and d.reason == "one canonical site"


async def test_agent_llm_failure_falls_back():
    d = await DepthBreadthAgent(FakeLLM(None)).decide("compare best AI job boards")
    assert d.mode in {BREADTH, MIXED, DEPTH}
    assert "strategy_llm_unavailable" in d.degraded
