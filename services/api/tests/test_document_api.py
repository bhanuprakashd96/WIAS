from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db, routes
from app.document_planner import default_plan
from app.documents import DocumentService
from app.main import app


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
    async def plan(self, answer, instruction=""):
        return default_plan(answer)


def _setup(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'api.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(routes.settings, "data_dir", str(tmp_path))
    service = DocumentService(root=tmp_path / "exports", planner=FakePlanner())
    monkeypatch.setattr(routes, "document_service", service)
    db.create_run("run_1", "Example question")
    db.save_run_answer("run_1", SAMPLE_ANSWER)
    return TestClient(app), service


def test_create_and_download_document(tmp_path, monkeypatch):
    client, _service = _setup(tmp_path, monkeypatch)

    created = client.post("/v1/runs/run_1/documents", json={"format": "md"})
    assert created.status_code == 200
    doc = created.json()["document"]
    downloaded = client.get(f"/v1/documents/{doc['id']}")

    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert downloaded.headers["content-type"].startswith("text/markdown")
    assert downloaded.content.startswith(b"# Example Report")


def test_list_documents(tmp_path, monkeypatch):
    client, _service = _setup(tmp_path, monkeypatch)
    client.post("/v1/runs/run_1/documents", json={"format": "md"})

    listed = client.get("/v1/runs/run_1/documents")

    assert listed.status_code == 200
    assert len(listed.json()["documents"]) == 1


def test_unknown_run_and_document_are_404(tmp_path, monkeypatch):
    client, _service = _setup(tmp_path, monkeypatch)

    assert client.post("/v1/runs/run_missing/documents", json={"format": "pdf"}).status_code == 404
    assert client.get("/v1/documents/doc_missing").status_code == 404
    assert client.get("/v1/runs/run_missing/documents").status_code == 404


def test_download_cannot_escape_exports_root(tmp_path, monkeypatch):
    client, service = _setup(tmp_path, monkeypatch)
    rec = service.create("run_1", "md")
    db.save_generated_document(
        "doc_escape",
        "run_1",
        "local",
        "md",
        "x.md",
        "/etc/passwd",
        "",
        0,
        "{}",
        "",
        "",
        "ready",
    )

    assert client.get("/v1/documents/doc_escape").status_code == 404
    assert rec["id"]
