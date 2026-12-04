from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db, routes
from app.document_planner import default_plan
from app.documents import DocumentService
from app.main import app


SAMPLE_ANSWER = {
    "title": "End to End Report",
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


def test_all_formats_download_from_a_completed_run(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'e2e.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(routes.settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(
        routes,
        "document_service",
        DocumentService(root=tmp_path / "exports", planner=FakePlanner()),
    )
    db.create_run("run_e2e", "Example question")
    db.save_run_answer("run_e2e", SAMPLE_ANSWER)
    db.set_status("run_e2e", "succeeded")
    client = TestClient(app)

    for fmt, magic in (("md", b"#"), ("html", b"<"), ("pdf", b"%PDF"), ("docx", b"PK")):
        created = client.post("/v1/runs/run_e2e/documents", json={"format": fmt})
        assert created.status_code == 200, (fmt, created.text)
        document = created.json()["document"]
        downloaded = client.get(f"/v1/documents/{document['id']}")
        assert downloaded.status_code == 200
        assert downloaded.content.startswith(magic), fmt

    assert len(client.get("/v1/runs/run_e2e/documents").json()["documents"]) == 4
