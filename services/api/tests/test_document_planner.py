from __future__ import annotations

import asyncio

from app.document_planner import PLAN_SOURCES, DocumentPlannerAgent, default_plan


SAMPLE_ANSWER = {
    "title": "Example Report",
    "tldr": "Bottom line [s1].",
    "analysis": "Cross-source analysis.",
    "sections": [
        {"id": "direct_answer", "title": "Summary", "body": "Answer body"},
        {"id": "findings", "title": "Findings", "bullets": ["Fact [s1]"]},
    ],
    "claims": [{"text": "Fact [s1]"}],
    "tables": [{"title": "Comparison", "columns": ["Column"], "rows": [["Value"]]}],
    "sources": [{"id": "s1", "title": "Primary", "url": "https://example.com"}],
    "coverage": {"gaps": ["missing detail"]},
}


class FakeModel:
    enabled = True

    def __init__(self, payload):
        self.payload = payload

    async def complete_json(self, messages, temperature=0.0, max_tokens=900):
        return self.payload


def test_default_plan_is_pointer_only():
    plan = default_plan(SAMPLE_ANSWER)

    assert plan.sections[0].source == "assessment"
    assert all(section.source in PLAN_SOURCES for section in plan.sections)
    assert all(not section.ids or set(section.ids) <= {"direct_answer", "findings"} for section in plan.sections)


def test_unknown_sources_fall_back():
    agent = DocumentPlannerAgent(model=FakeModel({"sections": [{"title": "X", "source": "invented", "ids": []}]}))

    plan = asyncio.run(agent.plan(SAMPLE_ANSWER))

    assert [section.source for section in plan.sections] == [section.source for section in default_plan(SAMPLE_ANSWER).sections]


def test_pointer_sections_preserve_answer_ids():
    agent = DocumentPlannerAgent(
        model=FakeModel({"title": "Planned", "sections": [{"title": "Findings", "source": "section", "ids": ["findings"]}]})
    )

    plan = asyncio.run(agent.plan(SAMPLE_ANSWER))

    assert plan.title == "Planned"
    assert plan.sections[0].ids == ["findings"]


def test_unknown_section_id_falls_back():
    agent = DocumentPlannerAgent(
        model=FakeModel({"sections": [{"title": "X", "source": "section", "ids": ["not-real"]}]})
    )

    plan = asyncio.run(agent.plan(SAMPLE_ANSWER))

    assert any(section.source == "assessment" for section in plan.sections)
