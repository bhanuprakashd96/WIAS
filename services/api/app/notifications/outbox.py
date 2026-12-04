from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import new_id


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True, slots=True)
class Reminder:
    owner_id: str
    run_id: str
    kind: str
    due_at: str
    dedupe_key: str
    payload: dict[str, Any]


class OutboxStore:
    def schedule(self, reminder: Reminder) -> str:
        with db.SessionLocal() as session:
            existing = session.scalar(
                select(db.NotificationRow).where(db.NotificationRow.dedupe_key == reminder.dedupe_key)
            )
            if existing:
                return existing.id
            row = db.NotificationRow(
                id=new_id("ntf"),
                owner_id=reminder.owner_id,
                run_id=reminder.run_id,
                kind=reminder.kind,
                due_at=reminder.due_at,
                dedupe_key=reminder.dedupe_key,
                payload_json=json.dumps(reminder.payload, ensure_ascii=False),
                created_at=_now(),
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = session.scalar(
                    select(db.NotificationRow).where(db.NotificationRow.dedupe_key == reminder.dedupe_key)
                )
                return existing.id
            return row.id

    def due(self, limit: int = 20) -> list[dict[str, Any]]:
        return db.list_due_notifications(limit)

    def mark_sent(self, notification_id: str) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.NotificationRow, notification_id)
            if row:
                row.status = "sent"
                row.sent_at = _now()
                row.last_error = None
                session.commit()

    def mark_failed(self, notification_id: str, error: str) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.NotificationRow, notification_id)
            if not row:
                return
            row.attempts += 1
            row.last_error = error[:500]
            row.status = "failed" if row.attempts >= 3 else "pending"
            session.commit()

    def acknowledge(self, notification_id: str, owner_id: str) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.NotificationRow, notification_id)
            if not row or row.owner_id != owner_id:
                raise PermissionError("notification owner mismatch")
            row.status = "acknowledged"
            session.commit()
