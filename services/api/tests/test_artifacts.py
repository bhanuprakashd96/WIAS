from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app import routes
from app.artifacts import ArtifactStore
from app.main import app
from app.malware import ScanResult


@pytest.fixture
def artifact_store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'artifacts.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    root = tmp_path / "artifacts"
    root.mkdir()
    return ArtifactStore(root=root), root


def _pdf(path):
    path.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n")
    return path


def test_artifact_is_quarantined_until_clean_scan(artifact_store) -> None:
    store, root = artifact_store
    source = _pdf(root / "source.pdf")

    artifact = store.create_quarantined("local", "run_1", source, "resume.pdf", "application/pdf")
    assert artifact.status == "quarantined"
    assert artifact.scan_status == "pending"
    assert artifact.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()

    rejected = store.release(artifact.id, ScanResult(clean=False, infected=True, signature="EICAR", returncode=1))
    assert rejected.status == "rejected"

    with pytest.raises(ValueError):
        store.release(artifact.id, ScanResult(clean=True, infected=False, signature=None, returncode=0))


def test_scanner_error_does_not_release_artifact(artifact_store) -> None:
    store, root = artifact_store
    source = _pdf(root / "source.pdf")
    artifact = store.create_quarantined("local", "run_1", source, "resume.pdf", "application/pdf")

    with pytest.raises(ValueError):
        store.release(artifact.id, ScanResult(clean=False, infected=False, signature=None, returncode=2, error="scanner failed"))

    assert store.get_for_owner(artifact.id, "local").status == "quarantined"


def test_artifact_access_is_owner_scoped(artifact_store) -> None:
    store, root = artifact_store
    source = _pdf(root / "source.pdf")
    artifact = store.create_quarantined("local", "run_1", source, "resume.pdf", "application/pdf")

    with pytest.raises(PermissionError):
        store.get_for_owner(artifact.id, "other")


def test_capture_download_uses_quarantine_pipeline(artifact_store) -> None:
    store, root = artifact_store
    source = root / "ticket.txt"
    source.write_text("WIS-FIXTURE-TICKET")

    artifact = store.capture_download("local", "run_1", source, "ticket.txt", "text/plain")

    assert artifact.status == "quarantined"
    assert artifact.filename == "ticket.txt"


def test_disallowed_or_mismatched_mime_is_rejected(artifact_store) -> None:
    store, root = artifact_store
    source = root / "resume.pdf"
    source.write_bytes(b"not a pdf")

    with pytest.raises(ValueError):
        store.create_quarantined("local", "run_1", source, "resume.pdf", "application/pdf")

    executable = root / "payload.exe"
    executable.write_bytes(b"MZ fake executable")
    with pytest.raises(ValueError):
        store.create_quarantined("local", "run_1", executable, "payload.exe", "application/octet-stream")


def test_oversized_artifact_is_rejected(artifact_store) -> None:
    store, root = artifact_store
    source = root / "large.pdf"
    source.write_bytes(b"%PDF-1.4\n" + b"0" * (10 * 1024 * 1024))

    with pytest.raises(ValueError):
        store.create_quarantined("local", "run_1", source, "large.pdf", "application/pdf")


def test_upload_route_scans_and_releases_clean_pdf(artifact_store, monkeypatch) -> None:
    store, _root = artifact_store
    monkeypatch.setattr(routes, "artifact_store", store)
    monkeypatch.setattr(routes, "malware_scanner", SimpleNamespace(scan=lambda _path: ScanResult(True, False, None, 0)))
    client = TestClient(app)

    response = client.post(
        "/v1/uploads",
        files={"file": ("resume.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"session_id": "chat_1"},
    )

    assert response.status_code == 200
    artifact_id = response.json()["id"]
    assert response.json()["artifact"]["status"] == "released"
    downloaded = client.get(f"/v1/artifacts/{artifact_id}")
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"%PDF")


def test_upload_route_keeps_unscanned_file_quarantined(artifact_store, monkeypatch) -> None:
    store, _root = artifact_store
    monkeypatch.setattr(routes, "artifact_store", store)
    monkeypatch.setattr(
        routes,
        "malware_scanner",
        SimpleNamespace(scan=lambda _path: ScanResult(False, False, None, None, "scanner_unavailable")),
    )
    client = TestClient(app)

    response = client.post(
        "/v1/uploads",
        files={"file": ("resume.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        data={"session_id": "chat_2"},
    )

    assert response.status_code == 200
    assert response.json()["artifact"]["status"] == "quarantined"
    assert response.json()["scan_error"] == "scanner_unavailable"
    assert client.get(f"/v1/artifacts/{response.json()['id']}").status_code == 409


def test_upload_route_rejects_executable(artifact_store, monkeypatch) -> None:
    store, _root = artifact_store
    monkeypatch.setattr(routes, "artifact_store", store)
    client = TestClient(app)

    response = client.post(
        "/v1/uploads",
        files={"file": ("payload.exe", b"MZ fake executable", "application/octet-stream")},
        data={"session_id": "chat_3"},
    )

    assert response.status_code == 415
