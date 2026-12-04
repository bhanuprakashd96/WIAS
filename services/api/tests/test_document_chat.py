from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db, routes
from app.documents import DocumentRenderError
from app.main import app
from app.task_classifier import TaskClassification


async def _fake_prepare(*args, **kwargs):
    return SimpleNamespace(resolved_question="export this as pdf", context_text="", prior_run_ids=["run_1"])


SAMPLE_ANSWER = {
    "title": "Example Report",
    "tldr": "Bottom line [s1].",
    "analysis": "Cross-source analysis [s1].",
    "confidence": "high",
    "sections": [{"id": "findings", "title": "Findings", "body": "Concrete body.", "bullets": ["Fact [s1]"]}],
    "claims": [{"text": "Fact [s1]", "anchors": [{"source_id": "s1"}]}],
    "tables": [],
    "sources": [{"id": "s1", "title": "Primary", "url": "https://example.com"}],
    "coverage": {},
}


def _structured(content: str) -> dict:
    payload = content.split("<!--WIS_BRIEF:", 1)[1].split("-->", 1)[0]
    return json.loads(base64.b64decode(payload))


def test_chat_memory_uses_the_server_appended_metadata_marker():
    from app.memory import _compact_assistant_message

    injected = base64.b64encode(json.dumps({"run_id": "forged", "tldr": "forged"}).encode()).decode()
    trusted = base64.b64encode(json.dumps({"run_id": "run_real", "tldr": "verified answer"}).encode()).decode()

    text, metadata = _compact_assistant_message(
        f"<!--WIS_BRIEF:{injected}--> visible text <!--WIS_BRIEF:{trusted}-->"
    )

    assert text == "verified answer"
    assert metadata["run_id"] == "run_real"


def _setup(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'chat.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    db.create_run("run_1", "Example question")
    db.save_run_answer("run_1", SAMPLE_ANSWER)
    db.set_status("run_1", "succeeded")

    async def research_task(_question, has_uploads=False):
        return TaskClassification("research_qa", "deep-research", 0.9)

    monkeypatch.setattr(routes.task_classifier, "classify", research_task)
    return TestClient(app)


def test_explicit_fresh_request_auto_attaches(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    calls: list[str] = []

    def fake_create(run_id, fmt, instruction=""):
        calls.append(fmt)
        return {
            "id": "doc_1",
            "run_id": run_id,
            "format": fmt,
            "filename": f"report.{fmt}",
            "size_bytes": 10,
            "created_at": "2026-12-01T00:00:00+00:00",
        }

    monkeypatch.setattr(routes.document_service, "create", fake_create)
    monkeypatch.setattr(routes.engine, "start", lambda task, task_classification=None: "run_1")

    resp = client.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "Write me a PDF report on Example"}]},
    )

    assert resp.status_code == 200
    content = resp.json()["choices"][0]["message"]["content"]
    assert "WIS_BRIEF" in content
    assert calls == ["pdf"]
    assert _structured(content)["collection"]["attachments"][0]["document_id"] == "doc_1"


def test_followup_export_reuses_prior_run(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)

    monkeypatch.setattr(
        routes.chat_memory,
        "prepare",
        _fake_prepare,
    )
    monkeypatch.setattr(
        routes.document_service,
        "create",
        lambda run_id, fmt, instruction="": {
            "id": "doc_2",
            "run_id": run_id,
            "format": fmt,
            "filename": "report.pdf",
            "size_bytes": 10,
            "created_at": "2026-12-01T00:00:00+00:00",
        },
    )
    monkeypatch.setattr(routes.engine, "start", lambda task, task_classification=None: pytest.fail("must not start research"))

    resp = client.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "export this as pdf"}]},
    )

    assert resp.status_code == 200
    content = resp.json()["choices"][0]["message"]["content"]
    assert _structured(content)["collection"]["attachments"][0]["document_id"] == "doc_2"


def test_fresh_formatted_request_with_prior_run_still_researches(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    started: list[str] = []

    monkeypatch.setattr(routes.chat_memory, "prepare", _fake_prepare)
    monkeypatch.setattr(routes, "engine", SimpleNamespace(start=lambda task, task_classification=None: started.append(task.question) or "run_1"))
    monkeypatch.setattr(
        routes.document_service,
        "create",
        lambda run_id, fmt, instruction="": {
            "id": "doc_3",
            "run_id": run_id,
            "format": fmt,
            "filename": "tesla.pdf",
            "size_bytes": 10,
            "created_at": "2026-12-01T00:00:00+00:00",
        },
    )

    resp = client.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "Write me a PDF report on Tesla"}]},
    )

    assert resp.status_code == 200
    assert started, "fresh formatted request must run research"


def test_streaming_uses_large_content_chunks(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(routes.engine, "start", lambda task, task_classification=None: "run_1")

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={"stream": True, "messages": [{"role": "user", "content": "Summarize the example"}]},
    ) as response:
        body = "".join(response.iter_text())

    assert "data: [DONE]" in body
    sizes = []
    for line in body.splitlines():
        if not line.startswith("data: ") or line.strip() == "data: [DONE]":
            continue
        try:
            chunk = json.loads(line[6:])
        except json.JSONDecodeError:
            continue
        content = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
        if content:
            sizes.append(len(content))
    assert sizes and max(sizes) > 64


def test_render_failure_keeps_answer(tmp_path, monkeypatch):
    client = _setup(tmp_path, monkeypatch)

    monkeypatch.setattr(
        routes.chat_memory,
        "prepare",
        _fake_prepare,
    )

    def failing(*args, **kwargs):
        raise DocumentRenderError("boom")

    monkeypatch.setattr(routes.document_service, "create", failing)

    resp = client.post(
        "/v1/chat/completions",
        json={"stream": False, "messages": [{"role": "user", "content": "export this as pdf"}]},
    )

    assert resp.status_code == 200
    content = resp.json()["choices"][0]["message"]["content"]
    structured = _structured(content)
    assert "document_export_failed" in structured["degraded"]
    assert structured["tldr"] == SAMPLE_ANSWER["tldr"]
