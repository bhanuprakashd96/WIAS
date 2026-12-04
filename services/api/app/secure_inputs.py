from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken

from app import db
from app.config import settings
from app.models import new_id


_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{7,}\d)(?!\d)")


def redact_text(text: str) -> str:
    return _PHONE_RE.sub("***", _EMAIL_RE.sub("***", text or ""))


class SecureInputKeyMissing(RuntimeError):
    pass


class SecureInputUnavailable(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fernet() -> Fernet:
    if not settings.secure_inputs_key:
        raise SecureInputKeyMissing("secure input encryption key is not configured")
    try:
        return Fernet(settings.secure_inputs_key.encode())
    except (ValueError, TypeError) as exc:
        raise SecureInputKeyMissing("secure input encryption key is invalid") from exc


class SecureInputStore:
    def put(self, owner_id: str, run_id: str, values: dict[str, str], ttl_seconds: int) -> str:
        ciphertext = _fernet().encrypt(json.dumps(values, ensure_ascii=False).encode()).decode()
        input_id = new_id("sinp")
        now = datetime.now(timezone.utc)
        with db.SessionLocal() as session:
            session.add(
                db.SecureInputRow(
                    id=input_id,
                    owner_id=owner_id,
                    run_id=run_id,
                    ciphertext=ciphertext,
                    expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
                    created_at=now.isoformat(),
                )
            )
            session.commit()
        return input_id

    def get(self, input_id: str, owner_id: str) -> dict[str, str]:
        row = db.get_secure_input(input_id)
        if not row or row["owner_id"] != owner_id:
            raise PermissionError("secure input owner mismatch")
        if datetime.fromisoformat(row["expires_at"]) <= datetime.now(timezone.utc):
            self.delete(input_id, owner_id)
            raise ValueError("secure input expired")
        try:
            decrypted = _fernet().decrypt(row["ciphertext"].encode())
        except InvalidToken as exc:
            raise SecureInputUnavailable("secure input cannot be decrypted; re-entry required") from exc
        return json.loads(decrypted)

    def delete(self, input_id: str, owner_id: str) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.SecureInputRow, input_id)
            if not row or row.owner_id != owner_id:
                raise PermissionError("secure input owner mismatch")
            session.delete(row)
            session.commit()
