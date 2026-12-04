from __future__ import annotations

import time

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.config import settings
from app.secure_inputs import SecureInputKeyMissing, SecureInputStore, SecureInputUnavailable, redact_text


@pytest.fixture
def secure_store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'secure-inputs.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    key = Fernet.generate_key()
    monkeypatch.setattr(settings, "secure_inputs_key", key.decode())
    return SecureInputStore(), key


def test_values_are_encrypted_at_rest_and_owner_bound(secure_store) -> None:
    store, _key = secure_store

    input_id = store.put("local", "run_1", {"name": "Ada", "phone": "+91 99999 99999"}, ttl_seconds=60)
    row = db.get_secure_input(input_id)

    assert "Ada" not in row["ciphertext"]
    assert "+91" not in row["ciphertext"]
    assert store.get(input_id, "local")["name"] == "Ada"
    with pytest.raises(PermissionError):
        store.get(input_id, "other")


def test_values_survive_restart_with_same_key(secure_store) -> None:
    store, _key = secure_store
    input_id = store.put("local", "run_1", {"email": "ada@example.com"}, ttl_seconds=60)

    restarted = SecureInputStore()

    assert restarted.get(input_id, "local")["email"] == "ada@example.com"


def test_values_expire(secure_store) -> None:
    store, _key = secure_store
    input_id = store.put("local", "run_1", {"name": "Ada"}, ttl_seconds=-1)

    with pytest.raises(ValueError):
        store.get(input_id, "local")


def test_missing_or_changed_key_requires_reentry(secure_store, monkeypatch) -> None:
    store, _key = secure_store
    input_id = store.put("local", "run_1", {"name": "Ada"}, ttl_seconds=60)
    monkeypatch.setattr(settings, "secure_inputs_key", "")

    with pytest.raises(SecureInputKeyMissing):
        SecureInputStore().get(input_id, "local")

    monkeypatch.setattr(settings, "secure_inputs_key", Fernet.generate_key().decode())
    with pytest.raises(SecureInputUnavailable):
        SecureInputStore().get(input_id, "local")


def test_delete_is_owner_bound(secure_store) -> None:
    store, _key = secure_store
    input_id = store.put("local", "run_1", {"name": "Ada"}, ttl_seconds=60)

    with pytest.raises(PermissionError):
        store.delete(input_id, "other")
    store.delete(input_id, "local")

    assert db.get_secure_input(input_id) is None


def test_redaction_removes_email_and_phone_from_model_input() -> None:
    redacted = redact_text("Book for ada@example.com and +91 99999 99999 today")

    assert "ada@example.com" not in redacted
    assert "99999" not in redacted
    assert "Book for" in redacted
