from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Protocol

from app import db
from app.config import settings
from app.notifications.outbox import OutboxStore, Reminder
from app.secure_inputs import redact_text


class Notifier(Protocol):
    def notify(self, title: str, body: str) -> None: ...


class AppriseNotifier:
    def notify(self, title: str, body: str) -> None:
        destinations = [item.strip() for item in settings.notification_destinations.split(",") if item.strip()]
        if not destinations:
            return
        import apprise

        client = apprise.Apprise()
        for destination in destinations:
            client.add(destination)
        client.notify(title=title, body=body)


@dataclass(frozen=True, slots=True)
class NotificationResult:
    id: str
    status: str
    kind: str
    error: str | None = None


class NotificationService:
    def __init__(self, notifier: Notifier | None = None, store: OutboxStore | None = None) -> None:
        self.notifier = notifier or AppriseNotifier()
        self.store = store or OutboxStore()

    def schedule(self, reminder: Reminder) -> str:
        payload = json.loads(redact_text(json.dumps(reminder.payload, ensure_ascii=False)))
        return self.store.schedule(
            Reminder(
                owner_id=reminder.owner_id,
                run_id=reminder.run_id,
                kind=reminder.kind,
                due_at=reminder.due_at,
                dedupe_key=reminder.dedupe_key,
                payload=payload,
            )
        )

    def send_due(self) -> list[NotificationResult]:
        results: list[NotificationResult] = []
        for item in self.store.due():
            payload = item["payload"]
            title = f"WIS: {item['kind'].replace('_', ' ')}"
            body = str(payload.get("message") or json.dumps(payload, ensure_ascii=False))
            db.append_event(item["run_id"], "notification.ready", {"notification_id": item["id"], "kind": item["kind"]})
            try:
                if settings.notification_destinations:
                    self.notifier.notify(title, body)
                self.store.mark_sent(item["id"])
                results.append(NotificationResult(item["id"], "sent", item["kind"]))
            except Exception as exc:
                self.store.mark_failed(item["id"], str(exc))
                record = db.get_notification(item["id"]) or {}
                results.append(NotificationResult(item["id"], record.get("status", "pending"), item["kind"], str(exc)[:500]))
        return results

    def acknowledge(self, reminder_id: str, owner_id: str) -> None:
        self.store.acknowledge(reminder_id, owner_id)


class NotificationWorker:
    def __init__(self, service: NotificationService, interval_seconds: float = 1.0) -> None:
        self.service = service
        self.interval_seconds = interval_seconds
        self._task: asyncio.Task | None = None
        self._stopping = asyncio.Event()

    async def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                await asyncio.to_thread(self.service.send_due)
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                continue

    def start(self) -> None:
        if self._task is None:
            self._stopping.clear()
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stopping.set()
        if self._task:
            await self._task
            self._task = None
