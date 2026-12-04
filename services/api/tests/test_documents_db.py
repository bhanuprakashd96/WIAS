from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db


def _bind_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'documents.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))


def test_generated_document_round_trip(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    rec = db.save_generated_document(
        "doc_1",
        "run_1",
        "local",
        "pdf",
        "report.pdf",
        "/tmp/report.pdf",
        "sha",
        123,
        "{}",
        "answer-hash",
        "instr-hash",
        "ready",
    )

    assert rec["format"] == "pdf"
    assert rec["size_bytes"] == 123
    assert db.get_generated_document("doc_1")["filename"] == "report.pdf"
    assert [row["id"] for row in db.list_generated_documents("run_1")] == ["doc_1"]


def test_missing_generated_document_is_none(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    assert db.get_generated_document("doc_missing") is None
    assert db.list_generated_documents("run_missing") == []
