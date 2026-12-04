from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.browser_sessions import BrowserSessionManager
from app.browser_sessions.manager import AccountMismatchError, CapacityError, ProfileBusyError, StaleLeaseError


@pytest.fixture
def session_manager(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'browser-sessions.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    return BrowserSessionManager(owner_id="local", max_concurrency=2, lease_ttl_seconds=300)


def _profile(manager: BrowserSessionManager, label: str = "Primary", retain: bool = False, account_hash: str = "acct_hash"):
    return manager.create_profile(
        domain="bookmyshow.com",
        account_label=label,
        account_hash=account_hash,
        retain=retain,
    )


def test_profile_creation_is_owner_scoped_and_retention_is_opt_in(session_manager) -> None:
    profile = _profile(session_manager)

    assert profile.owner_id == "local"
    assert profile.retain is False
    assert profile.status == "ready"
    assert session_manager.store.get_profile(profile.id, owner_id="other") is None


def test_one_profile_cannot_have_two_writers(session_manager) -> None:
    profile = _profile(session_manager)
    first = session_manager.acquire(profile.id, "run_1")

    with pytest.raises(ProfileBusyError):
        session_manager.acquire(profile.id, "run_2")

    assert first.control_mode == "agent"


def test_stale_fencing_tokens_are_rejected(session_manager) -> None:
    profile = _profile(session_manager)
    lease = session_manager.acquire(profile.id, "run_1")

    with pytest.raises(StaleLeaseError):
        session_manager.heartbeat(replace(lease, fencing_token="stale"))


def test_takeover_and_resume_rotate_control_tokens(session_manager) -> None:
    profile = _profile(session_manager)
    lease = session_manager.acquire(profile.id, "run_1")

    human = session_manager.takeover(lease)
    assert human.control_mode == "human"
    assert human.fencing_token != lease.fencing_token
    with pytest.raises(StaleLeaseError):
        session_manager.heartbeat(lease)

    agent = session_manager.resume(human)
    assert agent.control_mode == "agent"
    assert agent.fencing_token != human.fencing_token


def test_release_preserves_only_retained_profiles(session_manager) -> None:
    retained = _profile(session_manager, "Retained", retain=True)
    ephemeral = _profile(session_manager, "Ephemeral", retain=False, account_hash="acct_ephemeral")
    retained_lease = session_manager.acquire(retained.id, "run_retained")
    ephemeral_lease = session_manager.acquire(ephemeral.id, "run_ephemeral")

    session_manager.release(retained_lease)
    session_manager.release(ephemeral_lease)

    assert session_manager.store.get_profile(retained.id, owner_id="local") is not None
    assert session_manager.store.get_profile(ephemeral.id, owner_id="local") is None


def test_account_mismatch_blocks_acquisition(session_manager) -> None:
    profile = _profile(session_manager, account_hash="account_a")

    with pytest.raises(AccountMismatchError):
        session_manager.acquire(profile.id, "run_1", expected_account_hash="account_b")


def test_global_capacity_is_bounded_across_profiles(session_manager) -> None:
    first = _profile(session_manager, "First", account_hash="acct_1")
    second = _profile(session_manager, "Second", account_hash="acct_2")
    third = _profile(session_manager, "Third", account_hash="acct_3")
    session_manager.acquire(first.id, "run_1")
    session_manager.acquire(second.id, "run_2")

    with pytest.raises(CapacityError):
        session_manager.acquire(third.id, "run_3")


def test_logout_marks_profile_and_blocks_reuse(session_manager) -> None:
    profile = _profile(session_manager, retain=True)

    session_manager.logout(profile.id)

    stored = session_manager.store.get_profile(profile.id, owner_id="local")
    assert stored is not None
    assert stored.status == "logged_out"
    assert stored.account_hash == ""
    with pytest.raises(RuntimeError):
        session_manager.acquire(profile.id, "run_after_logout")
