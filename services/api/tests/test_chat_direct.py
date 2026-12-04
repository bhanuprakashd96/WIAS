from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db, routes
from app.main import app
from app.task_classifier import TaskClassification


SAMPLE_ANSWER = {
    "title": "Example Report",
    "tldr": "Bottom line [s1].",
    "sources": [{"id": "s1", "title": "Primary", "url": "https://example.com"}],
    "sections": [{"id": "direct_answer", "title": "Answer", "body": "Body"}],
}


async def _prepare(_session_id, current_question, _raw_messages):
    return SimpleNamespace(resolved_question=current_question, context_text="", prior_run_ids=[], is_followup=False)


def _setup(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'chat.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(routes.chat_memory, "prepare", _prepare)

    async def allowed(question):
        return {"allowed": True, "category": "allowed", "reason": "ok"}

    async def research_task(_question, has_uploads=False):
        return TaskClassification("research_qa", "deep-research", 0.9)

    monkeypatch.setattr(routes.intent, "classify", allowed)
    monkeypatch.setattr(routes.task_classifier, "classify", research_task)
    return TestClient(app)


def test_simple_definition_uses_direct_answer(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(routes.engine, "start", lambda task: pytest.fail("research must not run"))

    async def direct(question, **kwargs):
        return "A Bloom filter is a compact probabilistic structure for set membership checks."

    monkeypatch.setattr(routes.llm, "complete", direct)

    resp = client.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "Define a Bloom filter briefly"}],
        },
    )

    assert resp.status_code == 200
    content = resp.json()["choices"][0]["message"]["content"]
    assert "probabilistic structure" in content
    run_id = resp.json()["wis_run_id"]
    assert db.get_run(run_id)["status"] == "succeeded"


def test_current_events_question_still_researches(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    db.create_run("run_1", "CVE question")
    db.save_run_answer("run_1", SAMPLE_ANSWER)
    db.set_status("run_1", "succeeded")
    started: list[str] = []
    monkeypatch.setattr(routes, "engine", SimpleNamespace(start=lambda task, task_classification=None: started.append(task.question) or "run_1"))

    async def direct(question, **kwargs):
        pytest.fail("direct answer must not run for current-events questions")

    monkeypatch.setattr(routes.llm, "complete", direct)

    resp = client.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "What are the latest exploited vulnerabilities this week?"}],
        },
    )

    assert resp.status_code == 200
    assert started


def test_action_task_classification_prevents_direct_answer_shortcut(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    classification = TaskClassification(
        "booking_transactional",
        "booking-checkout-hitl",
        0.95,
        requires_write=True,
    )
    monkeypatch.setattr(routes.task_classifier, "classify", AsyncMock(return_value=classification))
    started: list[TaskClassification | None] = []

    def start(task, task_classification=None):
        started.append(task_classification)
        db.create_run("run_browser_route", task.question)
        db.finish_run("run_browser_route", "succeeded", SAMPLE_ANSWER)
        return "run_browser_route"

    monkeypatch.setattr(routes.engine, "start", start)

    async def direct(_question, **_kwargs):
        pytest.fail("an action task must not be answered in the direct-answer lane")

    monkeypatch.setattr(routes.llm, "complete", direct)
    response = client.post(
        "/v1/chat/completions",
        json={
            "stream": False,
            "messages": [{"role": "user", "content": "Tell me how to book tickets for a concert"}],
        },
    )

    assert response.status_code == 200
    assert started == [classification]


def test_complex_followup_uses_resolved_question_not_direct_shortcut(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)

    async def prepare(_session_id, _question, _messages):
        return SimpleNamespace(
            resolved_question="Explain the failure modes of cache invalidation in this architecture",
            context_text="Prior architecture research",
            prior_run_ids=["run_previous"],
            is_followup=True,
        )

    monkeypatch.setattr(routes.chat_memory, "prepare", prepare)
    started: list[str] = []

    def start(task, task_classification=None):
        started.append(task.question)
        db.create_run("run_followup", task.question)
        db.finish_run("run_followup", "succeeded", SAMPLE_ANSWER)
        return "run_followup"

    monkeypatch.setattr(routes.engine, "start", start)

    async def direct(_question, **_kwargs):
        pytest.fail("a complex resolved follow-up must use research synthesis")

    monkeypatch.setattr(routes.llm, "complete", direct)
    response = client.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "Tell me more"}]},
    )

    assert response.status_code == 200
    assert started == ["Explain the failure modes of cache invalidation in this architecture"]
