from __future__ import annotations

import hashlib
import re
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import filetype

from app import db
from app.config import settings
from app.malware import ScanResult
from app.models import new_id


_ALLOWED_MIME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "image/png",
    "image/jpeg",
}


@dataclass(frozen=True, slots=True)
class Artifact:
    id: str
    owner_id: str
    run_id: str
    filename: str
    file_path: str
    content_type: str
    size_bytes: int
    sha256: str
    status: str
    scan_status: str
    scan_signature: str | None
    expires_at: str
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "run_id": self.run_id,
            "filename": self.filename,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "status": self.status,
            "scan_status": self.scan_status,
            "expires_at": self.expires_at,
            "created_at": self.created_at,
        }


def _safe_name(name: str) -> str:
    base = Path(name or "artifact").name
    return re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._") or "artifact"


def _detect_mime(path: Path, filename: str) -> str | None:
    kind = filetype.guess(path)
    mime = kind.mime if kind else None
    suffix = Path(filename).suffix.lower()
    if suffix == ".docx" and mime in {None, "application/zip", "application/x-zip-compressed"}:
        try:
            with zipfile.ZipFile(path) as archive:
                if "word/document.xml" in archive.namelist() and "[Content_Types].xml" in archive.namelist():
                    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except zipfile.BadZipFile:
            return None
    if suffix == ".txt" and mime is None:
        try:
            data = path.read_bytes()[:4096]
            data.decode("utf-8")
            if b"\x00" not in data:
                return "text/plain"
        except UnicodeDecodeError:
            return None
    return mime


def _artifact(row: db.ArtifactRow) -> Artifact:
    return Artifact(
        id=row.id,
        owner_id=row.owner_id,
        run_id=row.run_id,
        filename=row.filename,
        file_path=row.file_path,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        status=row.status,
        scan_status=row.scan_status,
        scan_signature=row.scan_signature,
        expires_at=row.expires_at,
        created_at=row.created_at,
    )


class ArtifactStore:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or Path(settings.data_dir) / "artifacts")

    def create_quarantined(
        self,
        owner_id: str,
        run_id: str,
        source: str | Path,
        filename: str,
        content_type: str,
    ) -> Artifact:
        source_path = Path(source)
        if not source_path.is_file():
            raise ValueError("artifact source not found")
        size = source_path.stat().st_size
        if size > 10 * 1024 * 1024:
            raise ValueError("artifact exceeds 10 MB limit")
        safe_name = _safe_name(filename)
        detected = _detect_mime(source_path, safe_name)
        if detected not in _ALLOWED_MIME or detected != content_type:
            raise ValueError("artifact type is not allowed or does not match content type")
        artifact_id = new_id("art")
        destination = self.root / owner_id / run_id / f"{artifact_id}_{safe_name}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, destination)
        now = datetime.now(timezone.utc)
        with db.SessionLocal() as session:
            row = db.ArtifactRow(
                id=artifact_id,
                owner_id=owner_id,
                run_id=run_id,
                filename=safe_name,
                file_path=str(destination.resolve()),
                content_type=detected,
                size_bytes=size,
                sha256=hashlib.sha256(source_path.read_bytes()).hexdigest(),
                status="quarantined",
                scan_status="pending",
                expires_at=(now + timedelta(seconds=settings.browser_artifact_ttl_seconds)).isoformat(),
                created_at=now.isoformat(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _artifact(row)

    def capture_download(
        self,
        owner_id: str,
        run_id: str,
        source: str | Path,
        filename: str,
        content_type: str,
    ) -> Artifact:
        return self.create_quarantined(owner_id, run_id, source, filename, content_type)

    def release(self, artifact_id: str, scan_result: ScanResult) -> Artifact:
        with db.SessionLocal() as session:
            row = session.get(db.ArtifactRow, artifact_id)
            if not row:
                raise KeyError(artifact_id)
            if row.status == "rejected":
                raise ValueError("infected artifact is terminal")
            if scan_result.infected:
                row.status = "rejected"
                row.scan_status = "infected"
                row.scan_signature = scan_result.signature
                session.commit()
                session.refresh(row)
                return _artifact(row)
            if not scan_result.clean or scan_result.error:
                raise ValueError("artifact scan did not complete cleanly")
            row.status = "released"
            row.scan_status = "clean"
            row.scan_signature = None
            session.commit()
            session.refresh(row)
            return _artifact(row)

    def get_for_owner(self, artifact_id: str, owner_id: str) -> Artifact:
        record = db.get_artifact(artifact_id)
        if not record or record["owner_id"] != owner_id:
            raise PermissionError("artifact owner mismatch")
        if datetime.fromisoformat(record["expires_at"]) <= datetime.now(timezone.utc):
            raise ValueError("artifact expired")
        with db.SessionLocal() as session:
            row = session.get(db.ArtifactRow, artifact_id)
            return _artifact(row)
