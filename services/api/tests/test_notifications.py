from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.config import settings
from app.notifications import NotificationService, Reminder


class FakeNotifier:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = []

    def notify(self, title: str, body: str) -> None:
        self.calls.append((title, body))
        if self.fail:
            raise RuntimeError("delivery failed")


@pytest.fixture
def notification_service(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'notifications.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(settings, "notification_destinations", "json://example.invalid")
    notifier = FakeNotifier()
    return NotificationService(notifier=notifier), notifier


def _reminder(**overrides):
    values = {
        "owner_id": "local",
        "run_id": "run_1",
        "kind": "payment_due",
        "due_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
        "dedupe_key": "run_1:payment_due",
        "payload": {"message": "Complete payment", "phone": "+91 99999 99999"},
    }
    values.update(overrides)
    return Reminder(**values)


def test_schedule_is_deduplicated_and_survives_restart(notification_service) -> None:
    service, _notifier = notification_service
    reminder = _reminder()

    first = service.schedule(reminder)
    second = service.schedule(reminder)
    restarted = NotificationService(notifier=FakeNotifier())

    assert first == second
    assert len(db.list_notifications("local", "run_1")) == 1
    assert restarted.acknowledge(first, "local") is None


def test_send_due_emits_in_app_event_and_external_notification(notification_service) -> None:
    service, notifier = notification_service
    reminder_id = service.schedule(_reminder())

    results = service.send_due()

    assert results[0].status == "sent"
    assert notifier.calls
    events = db.list_events("run_1")
    assert any(event["type"] == "notification.ready" for event in events)
    assert db.get_notification(reminder_id)["status"] == "sent"


def test_unconfigured_external_delivery_still_sends_in_app(notification_service, monkeypatch) -> None:
    service, notifier = notification_service
    monkeypatch.setattr(settings, "notification_destinations", "")
    service.schedule(_reminder())

    result = service.send_due()[0]

    assert result.status == "sent"
    assert notifier.calls == []
    assert db.list_events("run_1")


def test_delivery_retries_are_bounded(notification_service) -> None:
    service, _notifier = notification_service
    service.notifier = FakeNotifier(fail=True)
    reminder_id = service.schedule(_reminder())

    service.send_due()
    service.send_due()
    result = service.send_due()[0]

    assert result.status == "failed"
    assert db.get_notification(reminder_id)["attempts"] == 3


def test_payload_is_redacted_before_persistence_and_delivery(notification_service) -> None:
    service, notifier = notification_service
    reminder_id = service.schedule(_reminder(payload={"message": "Pay for ada@example.com", "phone": "+91 99999 99999"}))

    stored = db.get_notification(reminder_id)
    service.send_due()

    assert "ada@example.com" not in stored["payload_json"]
    assert "99999" not in stored["payload_json"]
    assert "ada@example.com" not in notifier.calls[0][1]
    assert "99999" not in notifier.calls[0][1]


def test_acknowledge_is_owner_bound(notification_service) -> None:
    service, _notifier = notification_service
    reminder_id = service.schedule(_reminder())

    with pytest.raises(PermissionError):
        service.acknowledge(reminder_id, "other")
    service.acknowledge(reminder_id, "local")

    assert db.get_notification(reminder_id)["status"] == "acknowledged"
