from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app import db
from app import routes
from app.main import app
from app.browser_sessions.network_guard import GuardStore
from app.browser_sessions.playwright_actor import BrowserAction, Observation
from app.browser_sessions.proxy_policy import ProxyPolicy
from app.transactions import TransactionService


class FakeActor:
    def __init__(self, *, success: bool = True, error: Exception | None = None) -> None:
        self.success = success
        self.error = error
        self.calls = []
        self.header_updates = []

    def set_extra_headers(self, headers: dict[str, str]) -> None:
        self.header_updates.append(headers)

    def execute(self, action: BrowserAction) -> Observation:
        self.calls.append(action)
        if self.error:
            raise self.error
        return Observation(
            success=self.success,
            url="https://bookmyshow.com/confirmation",
            snapshot="confirmed",
            error=None if self.success else "unknown",
            postcondition=self.success,
        )


@pytest.fixture
def transaction_service(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'transactions.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    return TransactionService(owner_id="local")


def _card(service: TransactionService, **overrides):
    values = {
        "run_id": "run_1",
        "profile_id": "bprof_1",
        "session_id": "bsess_1",
        "action_type": "seat_hold",
        "target_url": "https://bookmyshow.com/api/hold",
        "live_state_hash": "state_1",
        "request_hash": "request_1",
        "line_items": [{"description": "2 tickets", "price": "500"}],
        "total": "500",
        "currency": "INR",
        "form_preview": {"name": "Ada Lovelace", "phone": "+91 99999 99999", "movie": "Example"},
    }
    values.update(overrides)
    return service.create_card(**values)


def test_card_masks_personal_values_and_persists_live_state(transaction_service) -> None:
    card = _card(transaction_service)

    assert card.live_state_hash == "state_1"
    assert card.form_preview["name"] == "***"
    assert card.form_preview["phone"] == "***"
    assert card.form_preview["movie"] == "Example"
    stored = db.get_action_card(card.id)
    assert stored["request_hash"] == "request_1"


def test_approval_is_owner_bound_and_single_use(transaction_service) -> None:
    card = _card(transaction_service)

    with pytest.raises(PermissionError):
        transaction_service.approve(card.id, "other")
    execution = transaction_service.approve(card.id, "local")
    assert execution.state == "about_to_commit"
    with pytest.raises(ValueError):
        transaction_service.approve(card.id, "local")


def test_expired_card_cannot_be_approved(transaction_service) -> None:
    card = _card(transaction_service, ttl_seconds=-1)

    with pytest.raises(ValueError):
        transaction_service.approve(card.id, "local")


def test_rejected_card_cannot_be_approved(transaction_service) -> None:
    card = _card(transaction_service)

    transaction_service.reject(card.id, "local")

    assert db.get_action_card(card.id)["status"] == "rejected"
    with pytest.raises(ValueError):
        transaction_service.approve(card.id, "local")


def test_changed_state_invalidates_dispatch(transaction_service) -> None:
    card = _card(transaction_service)
    execution = transaction_service.approve(card.id, "local")
    actor = FakeActor()

    with pytest.raises(ValueError):
        transaction_service.dispatch(execution.id, actor, BrowserAction(kind="click", target="#hold"), current_state_hash="state_2")

    assert actor.calls == []


def test_duplicate_dispatch_cannot_repeat_commit(transaction_service) -> None:
    card = _card(transaction_service)
    execution = transaction_service.approve(card.id, "local")
    actor = FakeActor()
    action = BrowserAction(kind="click", target="#hold")

    first = transaction_service.dispatch(execution.id, actor, action, current_state_hash="state_1", postcondition=lambda: True)
    with pytest.raises(ValueError):
        transaction_service.dispatch(execution.id, actor, action, current_state_hash="state_1", postcondition=lambda: True)

    assert first.state == "confirmed"
    assert len(actor.calls) == 1


def test_actor_exception_after_dispatch_becomes_effect_unknown(transaction_service) -> None:
    card = _card(transaction_service)
    execution = transaction_service.approve(card.id, "local")
    actor = FakeActor(error=RuntimeError("connection lost after click"))

    result = transaction_service.dispatch(
        execution.id,
        actor,
        BrowserAction(kind="click", target="#hold"),
        current_state_hash="state_1",
        postcondition=lambda: True,
    )

    assert result.state == "effect_unknown"


def test_reconciliation_records_owner_attestation(transaction_service) -> None:
    card = _card(transaction_service)
    execution = transaction_service.approve(card.id, "local")
    transaction_service.dispatch(
        execution.id,
        FakeActor(success=False),
        BrowserAction(kind="click", target="#hold"),
        current_state_hash="state_1",
        postcondition=lambda: True,
    )

    resolved = transaction_service.reconcile(
        execution.id,
        type("Evidence", (), {"type": "owner_attestation", "value": "I saw the confirmation page", "confirmed_success": True})(),
    )

    assert resolved.state == "owner_attested_unverified"
    assert resolved.evidence_type == "owner_attestation"


def test_attested_failure_requires_new_card_and_key(transaction_service) -> None:
    first = _card(transaction_service)
    execution = transaction_service.approve(first.id, "local")
    transaction_service.dispatch(
        execution.id,
        FakeActor(success=False),
        BrowserAction(kind="click", target="#hold"),
        current_state_hash="state_1",
        postcondition=lambda: True,
    )
    transaction_service.reconcile(
        execution.id,
        type("Evidence", (), {"type": "owner_attestation", "value": "No booking was created", "confirmed_success": False})(),
    )

    second = _card(transaction_service, live_state_hash="state_2", request_hash="request_2")

    assert second.id != first.id
    assert second.idempotency_key != first.idempotency_key


def test_approve_route_uses_single_use_transaction_service(transaction_service, monkeypatch) -> None:
    db.create_run("run_1", "Book a ticket")
    card = _card(transaction_service)
    monkeypatch.setattr(routes, "transaction_service", transaction_service)
    client = TestClient(app)

    response = client.post("/v1/runs/run_1/approve", json={"action_id": card.id, "approved": True})

    assert response.status_code == 200
    assert response.json()["approved"] is True
    assert response.json()["execution"]["state"] == "about_to_commit"
    with pytest.raises(ValueError):
        transaction_service.approve(card.id, "local")


def test_dispatch_installs_single_use_network_capability(transaction_service) -> None:
    store = GuardStore()
    store.put_policy(ProxyPolicy(session_id="bsess_1", mode="agent"))
    card = _card(transaction_service, session_id="bsess_1", method="POST")
    execution = transaction_service.approve(card.id, "local")
    actor = FakeActor()

    transaction_service.dispatch(
        execution.id,
        actor,
        BrowserAction(kind="click", target="#hold"),
        current_state_hash="state_1",
        postcondition=lambda: True,
    )

    policy = store.get_policy("bsess_1")
    assert policy is not None
    assert len(policy.capabilities) == 1
    assert actor.header_updates[0]["x-wis-capability-id"] == policy.capabilities[0].id
    assert "x-wis-body-hash" not in actor.header_updates[0]
    assert actor.header_updates[-1] == {}


def test_action_card_schema_migration_adds_session_and_method(tmp_path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE browser_action_cards (id VARCHAR PRIMARY KEY)"))
    monkeypatch.setattr(db, "engine", engine)

    db.ensure_browser_schema()

    columns = {column["name"] for column in inspect(engine).get_columns("browser_action_cards")}
    assert "session_id" in columns
    assert "method" in columns
