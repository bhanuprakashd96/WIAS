from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlsplit

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app import db
from app.browser_sessions.network_guard import GuardStore
from app.browser_sessions.playwright_actor import BrowserAction, PlaywrightActor
from app.browser_sessions.proxy_policy import Capability
from app.config import settings
from app.models import new_id
from app.secure_inputs import redact_text
from app.transactions.models import ActionCard, ExecutionRecord, ReconciliationEvidence


_SENSITIVE_KEYS = {
    "name",
    "full_name",
    "email",
    "phone",
    "mobile",
    "address",
    "passenger",
    "card",
    "cvv",
    "otp",
    "password",
}
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{7,}\d)(?!\d)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mask_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "***" if key.lower() in _SENSITIVE_KEYS else _mask_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_value(item) for item in value]
    if isinstance(value, str):
        masked = _EMAIL_RE.sub("***", value)
        return _PHONE_RE.sub("***", masked)
    return value


def _card(row: db.ActionCardRow) -> ActionCard:
    return ActionCard(
        id=row.id,
        run_id=row.run_id,
        profile_id=row.profile_id,
        owner_id=row.owner_id,
        session_id=row.session_id,
        action_type=row.action_type,
        method=row.method,
        target_url=row.target_url,
        live_state_hash=row.live_state_hash,
        request_hash=row.request_hash,
        line_items=json.loads(row.line_items_json),
        total=row.total,
        currency=row.currency,
        form_preview=json.loads(row.form_preview_json),
        expires_at=row.expires_at,
        nonce=row.nonce,
        idempotency_key=row.idempotency_key,
        status=row.status,
        created_at=row.created_at,
    )


def _execution(row: db.ExecutionRow) -> ExecutionRecord:
    return ExecutionRecord(
        id=row.id,
        card_id=row.card_id,
        run_id=row.run_id,
        idempotency_key=row.idempotency_key,
        state=row.state,
        request_hash=row.request_hash,
        live_state_hash=row.live_state_hash,
        evidence_type=row.evidence_type,
        evidence=json.loads(row.evidence_json),
        created_at=row.created_at,
        updated_at=row.updated_at,
        dispatched_at=row.dispatched_at,
    )


class TransactionService:
    def __init__(self, owner_id: str | None = None) -> None:
        self.owner_id = owner_id or settings.local_owner_id

    def create_card(
        self,
        run_id: str,
        profile_id: str,
        action_type: str,
        target_url: str,
        live_state_hash: str,
        request_hash: str,
        line_items: list[dict[str, Any]],
        total: str,
        currency: str,
        form_preview: dict[str, Any] | None = None,
        ttl_seconds: int = 300,
        method: str = "POST",
        session_id: str = "",
    ) -> ActionCard:
        import json

        now = datetime.now(timezone.utc)
        card_id = new_id("card")
        with db.SessionLocal() as session:
            row = db.ActionCardRow(
                id=card_id,
                run_id=run_id,
                profile_id=profile_id,
                owner_id=self.owner_id,
                session_id=session_id,
                action_type=action_type,
                method=method,
                target_url=target_url,
                live_state_hash=live_state_hash,
                request_hash=request_hash,
                line_items_json=json.dumps(_mask_value(line_items), allow_nan=False),
                total=total,
                currency=currency,
                form_preview_json=json.dumps(_mask_value(form_preview or {}), allow_nan=False),
                expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
                nonce=secrets.token_urlsafe(18),
                idempotency_key=new_id("idem"),
                status="pending",
                created_at=now.isoformat(),
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _card(row)

    def approve(self, card_id: str, owner_id: str) -> ExecutionRecord:
        now = _now()
        with db.SessionLocal() as session:
            card = session.get(db.ActionCardRow, card_id)
            if not card or card.owner_id != owner_id:
                raise PermissionError("action card owner mismatch")
            if datetime.fromisoformat(card.expires_at) <= datetime.now(timezone.utc):
                raise ValueError("action card expired")
            claimed = session.execute(
                update(db.ActionCardRow)
                .where(db.ActionCardRow.id == card_id, db.ActionCardRow.owner_id == owner_id, db.ActionCardRow.status == "pending")
                .values(status="consumed", decided_at=now)
            )
            if claimed.rowcount != 1:
                raise ValueError("action card is not pending")
            execution = db.ExecutionRow(
                id=new_id("exec"),
                card_id=card.id,
                run_id=card.run_id,
                idempotency_key=card.idempotency_key,
                state="about_to_commit",
                request_hash=card.request_hash,
                live_state_hash=card.live_state_hash,
                created_at=now,
                updated_at=now,
            )
            session.add(execution)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ValueError("action card already executed") from exc
            session.refresh(execution)
            return _execution(execution)

    def reject(self, card_id: str, owner_id: str) -> None:
        with db.SessionLocal() as session:
            card = session.get(db.ActionCardRow, card_id)
            if not card or card.owner_id != owner_id:
                raise PermissionError("action card owner mismatch")
            rejected = session.execute(
                update(db.ActionCardRow)
                .where(db.ActionCardRow.id == card_id, db.ActionCardRow.owner_id == owner_id, db.ActionCardRow.status == "pending")
                .values(status="rejected", decided_at=_now())
            )
            if rejected.rowcount != 1:
                raise ValueError("action card is not pending")
            session.commit()

    def dispatch(
        self,
        execution_id: str,
        actor: PlaywrightActor,
        action: BrowserAction,
        current_state_hash: str,
        postcondition: Callable[[], bool] | None = None,
    ) -> ExecutionRecord:
        execution = db.get_execution(execution_id)
        if not execution or execution["state"] != "about_to_commit":
            raise ValueError("execution is not ready for dispatch")
        if execution["live_state_hash"] != current_state_hash:
            raise ValueError("live state changed after approval")
        if action.kind == "click" and any(token in (action.target or "").lower() for token in ("pay", "payment", "login", "otp", "password", "cvv", "card")):
            raise ValueError("payment and credential actions are human-only")
        card = db.get_action_card(execution["card_id"])
        if not card or not card["session_id"] or card["status"] != "consumed":
            raise ValueError("action card is not bound to an approved browser session")
        target = urlsplit(card["target_url"])
        capability = Capability(
            id=new_id("cap"),
            method=card["method"],
            origin=f"{target.scheme}://{target.netloc}",
            path=target.path,
            body_hash=card["request_hash"],
            expires_at=card["expires_at"],
        )
        now = _now()
        with db.SessionLocal() as session:
            claimed = session.execute(
                update(db.ExecutionRow)
                .where(db.ExecutionRow.id == execution_id, db.ExecutionRow.state == "about_to_commit")
                .values(state="dispatched", dispatched_at=now, updated_at=now)
            )
            if claimed.rowcount != 1:
                raise ValueError("execution is not ready for dispatch")
            workflow = session.get(db.BrowserWorkflowRow, execution["run_id"])
            if workflow:
                workflow.dispatch_state = "dispatched"
                workflow.state = "running"
                workflow.updated_at = now
            session.commit()
        GuardStore().put_capability(card["session_id"], capability)
        actor.set_extra_headers({"x-wis-capability-id": capability.id})
        try:
            observation = actor.execute(action)
            verified = bool(observation.success and postcondition and postcondition())
            state = "confirmed" if verified else "effect_unknown"
            error = None if verified else observation.error or "postcondition_not_verified"
        except Exception as exc:
            state = "effect_unknown"
            error = str(exc)[:1000]
        finally:
            actor.set_extra_headers({})
        with db.SessionLocal() as session:
            row = session.get(db.ExecutionRow, execution_id)
            row.state = state
            row.evidence_json = json.dumps({"error": redact_text(error)} if error else {})
            row.updated_at = _now()
            session.commit()
            session.refresh(row)
            return _execution(row)

    def reconcile(self, execution_id: str, evidence: ReconciliationEvidence) -> ExecutionRecord:
        execution = db.get_execution(execution_id)
        if not execution or execution["state"] not in {"effect_unknown", "dispatched", "failed"}:
            raise ValueError("execution does not require reconciliation")
        if evidence.type not in {"confirmation_id", "receipt", "owner_attestation"} or not evidence.value:
            raise ValueError("reconciliation evidence is required")
        import json

        state = "confirmed" if evidence.confirmed_success else "failed"
        if evidence.type == "owner_attestation":
            state = "owner_attested_unverified" if evidence.confirmed_success else "failed"
        with db.SessionLocal() as session:
            resolved = session.execute(
                update(db.ExecutionRow)
                .where(db.ExecutionRow.id == execution_id, db.ExecutionRow.state.in_(["effect_unknown", "dispatched", "failed"]))
                .values(
                    state=state,
                    evidence_type=evidence.type,
                    evidence_json=json.dumps({"value": redact_text(evidence.value)}, ensure_ascii=False),
                    updated_at=_now(),
                )
            )
            if resolved.rowcount != 1:
                raise ValueError("execution no longer requires reconciliation")
            session.commit()
            row = session.get(db.ExecutionRow, execution_id)
            return _execution(row)
