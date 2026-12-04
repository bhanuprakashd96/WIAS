from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.document_planner import DocumentPlan, DocumentPlanSection, default_plan
from app.documents import DocumentRenderError, DocumentService, detect_document_intent

SAMPLE_ANSWER = {
    "title": "Example Report",
    "tldr": "Bottom line [s1].",
    "analysis": "Cross-source analysis [s1].",
    "confidence": "high",
    "sections": [{"id": "findings", "title": "Findings", "body": "Concrete body.", "bullets": ["Fact [s1]"]}],
    "claims": [{"text": "Fact [s1]", "anchors": [{"source_id": "s1"}]}],
    "tables": [{"title": "Comparison", "columns": ["Column", "Value"], "rows": [["A", "1"]]}],
    "sources": [{"id": "s1", "title": "Primary", "url": "https://example.com"}],
    "coverage": {"gaps": ["missing detail"]},
}


class FakePlanner:
    def __init__(self) -> None:
        self.calls = 0

    async def plan(self, answer, instruction=""):
        self.calls += 1
        return default_plan(answer)


def _bind_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'documents.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))


def _run(run_id: str = "run_1") -> str:
    db.create_run(run_id, "Example question")
    db.save_run_answer(run_id, SAMPLE_ANSWER)
    return run_id


def test_detect_document_intent():
    assert detect_document_intent("export this as a PDF").format == "pdf"
    assert detect_document_intent("make that a word doc").format == "docx"
    assert detect_document_intent("save it as markdown").format == "md"
    assert detect_document_intent("convert to html please").format == "html"
    assert detect_document_intent("make this a document").format == "pdf"
    assert detect_document_intent("what is the weather") is None


def test_create_persists_file_and_answer_attachment(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    run_id = _run()
    service = DocumentService(root=tmp_path / "exports", planner=FakePlanner())

    rec = service.create(run_id, "md")

    assert Path(rec["file_path"]).is_file()
    answer = db.get_run(run_id)["answer"]
    assert answer["collection"]["attachments"][0]["document_id"] == rec["id"]


def test_plan_is_reused_across_formats(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    run_id = _run()
    planner = FakePlanner()
    service = DocumentService(root=tmp_path / "exports", planner=planner)

    service.create(run_id, "md")
    service.create(run_id, "html")

    assert planner.calls == 1


def test_render_failure_returns_error_and_keeps_answer(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    run_id = _run()

    def raising_renderer(answer, plan):
        raise RuntimeError("boom")

    service = DocumentService(
        root=tmp_path / "exports",
        planner=FakePlanner(),
        renderers={"pdf": raising_renderer},
    )

    with pytest.raises(DocumentRenderError):
        service.create(run_id, "pdf")
    assert db.get_run(run_id)["answer"]["tldr"] == SAMPLE_ANSWER["tldr"]


def test_planner_failure_emits_fallback_event(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    run_id = _run()

    class BrokenPlanner:
        async def plan(self, answer, instruction=""):
            raise RuntimeError("model down")

    service = DocumentService(root=tmp_path / "exports", planner=BrokenPlanner())
    service.create(run_id, "md")

    assert any(event["type"] == "document_plan_fallback" for event in db.list_events(run_id))


def test_unknown_run_raises_key_error(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    service = DocumentService(root=tmp_path / "exports", planner=FakePlanner())
    with pytest.raises(KeyError):
        service.create("run_missing", "md")
