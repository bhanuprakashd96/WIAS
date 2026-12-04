from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Index, Integer, String, Text, UniqueConstraint, create_engine, event, func, inspect, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings

TERMINAL = {"succeeded", "degraded", "failed", "abstained", "cancelled"}
PAUSED = {"waiting_input", "waiting_approval", "waiting_auth", "waiting_payment", "waiting_expired", "effect_unknown"}
RETURNABLE = TERMINAL | PAUSED


class Base(DeclarativeBase):
    pass


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="queued")
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String, nullable=True)


class EventRow(Base):
    __tablename__ = "run_events"

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    ts: Mapped[str] = mapped_column(String, nullable=False)


class IntelEventRow(Base):
    __tablename__ = "intel_events"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String, nullable=False)
    origin: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    published: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    first_seen: Mapped[str] = mapped_column(String, nullable=False)
    last_seen: Mapped[str] = mapped_column(String, nullable=False)
    seen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")



class EvidenceRow(Base):
    __tablename__ = "evidence_docs"

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    source_id: Mapped[str] = mapped_column(String, primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    origin: Mapped[str] = mapped_column(String, nullable=False, default="web")
    kind: Mapped[str] = mapped_column(String, nullable=False, default="web")
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    image: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    fetched_at: Mapped[str] = mapped_column(String, nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class ChatSessionRow(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    entities: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    active_urls: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class ChatTurnRow(Base):
    __tablename__ = "chat_turns"

    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    ts: Mapped[str] = mapped_column(String, nullable=False)


class ExportRow(Base):
    __tablename__ = "exports"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False, default="")
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class GeneratedDocumentRow(Base):
    __tablename__ = "generated_documents"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True, nullable=False)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    answer_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    instruction_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="ready")
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class UploadRow(Base):
    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False, default="application/octet-stream")
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class RunCheckpointRow(Base):
    __tablename__ = "run_checkpoints"

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    step_idx: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_type: Mapped[str] = mapped_column(String, nullable=False, default="research_qa")
    subagent: Mapped[str] = mapped_column(String, nullable=False, default="ResearchSubagent")
    state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    current_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    storage_state_ref: Mapped[str] = mapped_column(Text, nullable=False, default="")
    screenshot_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class ActionApprovalRow(Base):
    __tablename__ = "action_approvals"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    verb: Mapped[str] = mapped_column(String, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    line_items_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    total_cost: Mapped[str] = mapped_column(String, nullable=False, default="")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    params_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    screenshot_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class BrowserWorkflowRow(Base):
    __tablename__ = "browser_workflow_runs"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_browser_workflow_idempotency"),)

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    task_json: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False, default="running")
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dispatch_state: Mapped[str] = mapped_column(String, nullable=False, default="not_dispatched")
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrowserProfileRow(Base):
    __tablename__ = "browser_profiles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    domain: Mapped[str] = mapped_column(String, nullable=False)
    account_label: Mapped[str] = mapped_column(String, nullable=False, default="")
    account_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    retain: Mapped[bool] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String, nullable=False, default="ready")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrowserSessionRow(Base):
    __tablename__ = "browser_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(String, nullable=False)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrowserLeaseRow(Base):
    __tablename__ = "browser_leases"
    __table_args__ = (
        Index("uq_active_browser_profile_lease", "profile_id", unique=True, sqlite_where=text("status = 'active'")),
    )

    lease_id: Mapped[str] = mapped_column(String, primary_key=True)
    profile_id: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    fencing_token: Mapped[str] = mapped_column(String, nullable=False)
    control_mode: Mapped[str] = mapped_column(String, nullable=False, default="agent")
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrowserGuardPolicyRow(Base):
    __tablename__ = "browser_guard_policies"

    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    mode: Mapped[str] = mapped_column(String, nullable=False)
    fixture_origins_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    human_origins_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrowserGuardCapabilityRow(Base):
    __tablename__ = "browser_guard_capabilities"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False)
    origin: Mapped[str] = mapped_column(String, nullable=False)
    path: Mapped[str] = mapped_column(String, nullable=False)
    body_hash: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    consumed_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ActionCardRow(Base):
    __tablename__ = "browser_action_cards"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_action_card_idempotency"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    profile_id: Mapped[str] = mapped_column(String, nullable=False)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False, default="")
    action_type: Mapped[str] = mapped_column(String, nullable=False)
    method: Mapped[str] = mapped_column(String, nullable=False, default="POST")
    target_url: Mapped[str] = mapped_column(Text, nullable=False)
    live_state_hash: Mapped[str] = mapped_column(String, nullable=False)
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    line_items_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    total: Mapped[str] = mapped_column(String, nullable=False, default="")
    currency: Mapped[str] = mapped_column(String, nullable=False, default="")
    form_preview_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    nonce: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    decided_at: Mapped[str | None] = mapped_column(String, nullable=True)


class ExecutionRow(Base):
    __tablename__ = "browser_executions"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_execution_idempotency"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    card_id: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    state: Mapped[str] = mapped_column(String, nullable=False, default="about_to_commit")
    request_hash: Mapped[str] = mapped_column(String, nullable=False)
    live_state_hash: Mapped[str] = mapped_column(String, nullable=False)
    evidence_type: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    dispatched_at: Mapped[str | None] = mapped_column(String, nullable=True)


class SecureInputRow(Base):
    __tablename__ = "secure_inputs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class ArtifactRow(Base):
    __tablename__ = "browser_artifacts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="quarantined")
    scan_status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    scan_signature: Mapped[str | None] = mapped_column(String, nullable=True)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class NotificationRow(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_notification_dedupe"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    run_id: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    due_at: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    dedupe_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    sent_at: Mapped[str | None] = mapped_column(String, nullable=True)


engine = create_engine(
    f"sqlite:///{settings.database_path}",
    connect_args={"check_same_thread": False, "timeout": 30.0},
    pool_pre_ping=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_connection, connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base.metadata.create_all(engine)


def ensure_browser_schema() -> None:
    inspector = inspect(engine)
    if "browser_action_cards" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("browser_action_cards")}
    additions = {
        "session_id": "VARCHAR NOT NULL DEFAULT ''",
        "method": "VARCHAR NOT NULL DEFAULT 'POST'",
    }
    with engine.begin() as connection:
        for name, definition in additions.items():
            if name not in columns:
                connection.execute(text(f"ALTER TABLE browser_action_cards ADD COLUMN {name} {definition}"))


def init_db() -> None:
    Base.metadata.create_all(engine)
    ensure_browser_schema()
    with SessionLocal() as session:
        session.execute(
            update(ExecutionRow)
            .where(ExecutionRow.state == "dispatched")
            .values(state="effect_unknown", updated_at=_now())
        )
        session.execute(
            update(BrowserWorkflowRow)
            .where(BrowserWorkflowRow.dispatch_state == "dispatched")
            .values(state="effect_unknown", updated_at=_now())
        )
        rows = session.scalars(
            select(RunRow).where(RunRow.status.in_(["running", "queued"]))
        ).all()
        for row in rows:
            row.status = "failed"
            row.error = "stale after restart"
        session.execute(
            update(BrowserWorkflowRow)
            .where(BrowserWorkflowRow.state.in_(["running", "queued"]))
            .values(state="failed", updated_at=_now())
        )
        session.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_run(run_id: str, question: str) -> None:
    with SessionLocal() as session:
        session.add(RunRow(id=run_id, question=question, status="queued", created_at=_now()))
        session.commit()


def create_browser_workflow(run_id: str, workflow_id: str, task_json: str, idempotency_key: str) -> None:
    now = _now()
    with SessionLocal() as session:
        session.add(
            BrowserWorkflowRow(
                run_id=run_id,
                workflow_id=workflow_id,
                task_json=task_json,
                idempotency_key=idempotency_key,
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()


def get_browser_workflow(run_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(BrowserWorkflowRow, run_id)
        if not row:
            return None
        return {
            "run_id": row.run_id,
            "workflow_id": row.workflow_id,
            "task_json": row.task_json,
            "state": row.state,
            "current_step": row.current_step,
            "dispatch_state": row.dispatch_state,
            "idempotency_key": row.idempotency_key,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }


def update_browser_workflow(
    run_id: str,
    *,
    state: str | None = None,
    current_step: int | None = None,
    dispatch_state: str | None = None,
    task_json: str | None = None,
    workflow_id: str | None = None,
) -> None:
    with SessionLocal() as session:
        row = session.get(BrowserWorkflowRow, run_id)
        if not row:
            return
        if state is not None:
            row.state = state
        if current_step is not None:
            row.current_step = current_step
        if dispatch_state is not None:
            row.dispatch_state = dispatch_state
        if task_json is not None:
            row.task_json = task_json
        if workflow_id is not None:
            row.workflow_id = workflow_id
        row.updated_at = _now()
        session.commit()


def list_browser_workflows(state: str | None = None) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        query = select(BrowserWorkflowRow)
        if state:
            query = query.where(BrowserWorkflowRow.state == state)
        return [
            {
                "run_id": row.run_id,
                "workflow_id": row.workflow_id,
                "state": row.state,
                "current_step": row.current_step,
                "dispatch_state": row.dispatch_state,
            }
            for row in session.scalars(query)
        ]


def get_action_card(card_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ActionCardRow, card_id)
        if not row:
            return None
        return {
            "id": row.id,
            "run_id": row.run_id,
            "profile_id": row.profile_id,
            "owner_id": row.owner_id,
            "session_id": row.session_id,
            "action_type": row.action_type,
            "method": row.method,
            "target_url": row.target_url,
            "live_state_hash": row.live_state_hash,
            "request_hash": row.request_hash,
            "line_items": json.loads(row.line_items_json),
            "total": row.total,
            "currency": row.currency,
            "form_preview": json.loads(row.form_preview_json),
            "expires_at": row.expires_at,
            "nonce": row.nonce,
            "idempotency_key": row.idempotency_key,
            "status": row.status,
            "created_at": row.created_at,
            "decided_at": row.decided_at,
        }


def get_execution(execution_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ExecutionRow, execution_id)
        if not row:
            return None
        return {
            "id": row.id,
            "card_id": row.card_id,
            "run_id": row.run_id,
            "idempotency_key": row.idempotency_key,
            "state": row.state,
            "request_hash": row.request_hash,
            "live_state_hash": row.live_state_hash,
            "evidence_type": row.evidence_type,
            "evidence": json.loads(row.evidence_json),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "dispatched_at": row.dispatched_at,
        }


def get_secure_input(input_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(SecureInputRow, input_id)
        if not row:
            return None
        return {
            "id": row.id,
            "owner_id": row.owner_id,
            "run_id": row.run_id,
            "ciphertext": row.ciphertext,
            "expires_at": row.expires_at,
            "created_at": row.created_at,
        }


def list_artifacts(owner_id: str, run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ArtifactRow).where(ArtifactRow.owner_id == owner_id, ArtifactRow.run_id == run_id)
        )
        return [
            {
                "id": row.id,
                "filename": row.filename,
                "size_bytes": row.size_bytes,
                "status": row.status,
                "scan_status": row.scan_status,
            }
            for row in rows
        ]


def get_artifact(artifact_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ArtifactRow, artifact_id)
        if not row:
            return None
        return {
            "id": row.id,
            "owner_id": row.owner_id,
            "run_id": row.run_id,
            "filename": row.filename,
            "file_path": row.file_path,
            "content_type": row.content_type,
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "status": row.status,
            "scan_status": row.scan_status,
            "scan_signature": row.scan_signature,
            "expires_at": row.expires_at,
            "created_at": row.created_at,
        }


def get_notification(notification_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(NotificationRow, notification_id)
        if not row:
            return None
        return {
            "id": row.id,
            "owner_id": row.owner_id,
            "run_id": row.run_id,
            "kind": row.kind,
            "due_at": row.due_at,
            "status": row.status,
            "dedupe_key": row.dedupe_key,
            "payload_json": row.payload_json,
            "attempts": row.attempts,
            "last_error": row.last_error,
            "created_at": row.created_at,
            "sent_at": row.sent_at,
        }


def list_notifications(owner_id: str, run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(NotificationRow).where(NotificationRow.owner_id == owner_id, NotificationRow.run_id == run_id)
        )
        return [
            {
                "id": row.id,
                "kind": row.kind,
                "due_at": row.due_at,
                "status": row.status,
                "attempts": row.attempts,
            }
            for row in rows
        ]


def list_due_notifications(limit: int = 20) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(NotificationRow)
            .where(NotificationRow.status == "pending", NotificationRow.due_at <= _now())
            .order_by(NotificationRow.due_at)
            .limit(limit)
        )
        return [
            {
                "id": row.id,
                "owner_id": row.owner_id,
                "run_id": row.run_id,
                "kind": row.kind,
                "due_at": row.due_at,
                "payload": json.loads(row.payload_json),
                "attempts": row.attempts,
            }
            for row in rows
        ]


def set_status(run_id: str, status: str) -> None:
    with SessionLocal() as session:
        row = session.get(RunRow, run_id)
        if row:
            row.status = status
            session.commit()


def finish_run(run_id: str, status: str, answer: dict | None = None, error: str | None = None) -> None:
    with SessionLocal() as session:
        row = session.get(RunRow, run_id)
        if not row:
            return
        row.status = status
        row.answer = json.dumps(answer, default=str, allow_nan=False) if answer is not None else None
        row.error = error
        row.finished_at = _now()
        session.commit()


def save_run_answer(run_id: str, answer: dict[str, Any]) -> None:
    with SessionLocal() as session:
        row = session.get(RunRow, run_id)
        if row:
            row.answer = json.dumps(answer, default=str, allow_nan=False)
            session.commit()


def get_run(run_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(RunRow, run_id)
        if not row:
            return None
        return {
            "id": row.id,
            "question": row.question,
            "status": row.status,
            "answer": json.loads(row.answer) if row.answer else None,
            "error": row.error,
            "created_at": row.created_at,
            "finished_at": row.finished_at,
        }


def append_event(run_id: str, type_: str, payload: dict) -> int:
    with SessionLocal() as session:
        current = session.scalar(
            select(func.coalesce(func.max(EventRow.seq), 0)).where(EventRow.run_id == run_id)
        )
        seq = int(current or 0) + 1
        session.add(
            EventRow(
                run_id=run_id,
                seq=seq,
                type=type_,
                payload=            json.dumps(payload, default=str, allow_nan=False),
                ts=_now(),
            )
        )
        session.commit()
        return seq


def list_events(run_id: str, after: int = 0) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(EventRow)
            .where(EventRow.run_id == run_id, EventRow.seq > after)
            .order_by(EventRow.seq)
        ).all()
        return [
            {"seq": r.seq, "type": r.type, "payload": json.loads(r.payload), "ts": r.ts}
            for r in rows
        ]


def upsert_intel_event(event: dict[str, Any]) -> None:
    now = _now()
    with SessionLocal() as session:
        row = session.get(IntelEventRow, event["id"])
        if row is None:
            session.add(
                IntelEventRow(
                    id=event["id"],
                    source=event.get("source", ""),
                    origin=event.get("origin", ""),
                    kind=event.get("kind", "web"),
                    title=event.get("title", ""),
                    url=event.get("url", ""),
                    summary=event.get("summary", ""),
                    published=event.get("published"),
                    country=event.get("country"),
                    language=event.get("language"),
                    first_seen=now,
                    last_seen=now,
                    seen_count=1,
                    payload=json.dumps(event.get("payload") or {}, default=str),
                )
            )
        else:
            row.last_seen = now
            row.seen_count = int(row.seen_count or 1) + 1
            if event.get("title"):
                row.title = event["title"]
            if event.get("summary"):
                row.summary = event["summary"]
        session.commit()


def recent_intel_events(since: str, limit: int = 500) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(IntelEventRow)
            .where(IntelEventRow.last_seen >= since)
            .order_by(IntelEventRow.last_seen.desc())
            .limit(limit)
        ).all()
        return [
            {
                "id": r.id,
                "source": r.source,
                "origin": r.origin,
                "kind": r.kind,
                "title": r.title,
                "url": r.url,
                "summary": r.summary,
                "published": r.published,
                "country": r.country,
                "language": r.language,
                "first_seen": r.first_seen,
                "last_seen": r.last_seen,
                "seen_count": r.seen_count,
                "payload": json.loads(r.payload) if r.payload else {},
            }
            for r in rows
        ]


def intel_event_count() -> int:
    with SessionLocal() as session:
        return int(session.scalar(select(func.count()).select_from(IntelEventRow)) or 0)


def save_evidence(run_id: str, doc: dict[str, Any]) -> None:
    markdown = str(doc.get("markdown") or "")
    digest = hashlib.sha1(markdown.encode("utf-8", "ignore")).hexdigest()
    with SessionLocal() as session:
        row = session.get(EvidenceRow, (run_id, doc.get("source_id", "")))
        if row is None:
            session.add(
                EvidenceRow(
                    run_id=run_id,
                    source_id=str(doc.get("source_id") or ""),
                    url=str(doc.get("url") or ""),
                    title=str(doc.get("title") or ""),
                    origin=str(doc.get("origin") or "web"),
                    kind=str(doc.get("kind") or "web"),
                    language=doc.get("language"),
                    country=doc.get("country"),
                    image=doc.get("image"),
                    content_hash=digest,
                    fetched_at=_now(),
                    markdown=markdown,
                    payload=json.dumps(doc.get("evidence") or [], default=str),
                )
            )
        else:
            row.markdown = markdown
            row.content_hash = digest
            row.fetched_at = _now()
        session.commit()


def list_evidence(run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(EvidenceRow)
            .where(EvidenceRow.run_id == run_id)
            .order_by(EvidenceRow.source_id)
        ).all()
        return [
            {
                "source_id": r.source_id,
                "url": r.url,
                "title": r.title,
                "origin": r.origin,
                "kind": r.kind,
                "language": r.language,
                "country": r.country,
                "image": r.image,
                "content_hash": r.content_hash,
                "fetched_at": r.fetched_at,
                "markdown": r.markdown,
                "evidence": json.loads(r.payload) if r.payload else [],
            }
            for r in rows
        ]


def upsert_chat_session(
    session_id: str,
    title: str = "",
    summary: str | None = None,
    entities: list[str] | None = None,
    active_urls: list[str] | None = None,
) -> None:
    now = _now()
    with SessionLocal() as session:
        row = session.get(ChatSessionRow, session_id)
        if row is None:
            session.add(
                ChatSessionRow(
                    id=session_id,
                    title=title[:200],
                    summary=summary or "",
                    entities=json.dumps(entities or []),
                    active_urls=json.dumps(active_urls or []),
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            if title and not row.title:
                row.title = title[:200]
            if summary is not None:
                row.summary = summary
            if entities is not None:
                row.entities = json.dumps(entities[:40])
            if active_urls is not None:
                row.active_urls = json.dumps(active_urls[:20])
            row.updated_at = now
        session.commit()


def append_chat_turn(
    session_id: str,
    role: str,
    content: str,
    run_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> int:
    upsert_chat_session(session_id, title=content[:120] if role == "user" else "")
    with SessionLocal() as session:
        current = session.scalar(
            select(func.coalesce(func.max(ChatTurnRow.seq), 0)).where(ChatTurnRow.session_id == session_id)
        )
        seq = int(current or 0) + 1
        session.add(
            ChatTurnRow(
                session_id=session_id,
                seq=seq,
                role=role,
                content=content,
                run_id=run_id,
                metadata_json=json.dumps(metadata or {}, default=str),
                ts=_now(),
            )
        )
        session.commit()
        return seq


def list_chat_turns(session_id: str, limit: int = 20) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ChatTurnRow)
            .where(ChatTurnRow.session_id == session_id)
            .order_by(ChatTurnRow.seq.desc())
            .limit(limit)
        ).all()
        rows.reverse()
        return [
            {
                "seq": r.seq,
                "role": r.role,
                "content": r.content,
                "run_id": r.run_id,
                "metadata": json.loads(r.metadata_json) if r.metadata_json else {},
                "ts": r.ts,
            }
            for r in rows
        ]


def get_chat_session(session_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ChatSessionRow, session_id)
        if not row:
            return None
        return {
            "id": row.id,
            "title": row.title,
            "summary": row.summary,
            "entities": json.loads(row.entities) if row.entities else [],
            "active_urls": json.loads(row.active_urls) if row.active_urls else [],
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "turns": list_chat_turns(session_id, limit=50),
        }


def list_chat_sessions(limit: int = 30) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ChatSessionRow).order_by(ChatSessionRow.updated_at.desc()).limit(limit)
        ).all()
        return [
            {
                "id": r.id,
                "title": r.title,
                "summary": r.summary,
                "entities": json.loads(r.entities) if r.entities else [],
                "created_at": r.created_at,
                "updated_at": r.updated_at,
            }
            for r in rows
        ]


def delete_chat_session(session_id: str) -> bool:
    with SessionLocal() as session:
        row = session.get(ChatSessionRow, session_id)
        if not row:
            return False
        for turn in session.scalars(select(ChatTurnRow).where(ChatTurnRow.session_id == session_id)).all():
            session.delete(turn)
        session.delete(row)
        session.commit()
        return True


def rename_chat_session(session_id: str, title: str) -> bool:
    clean = (title or "").strip()[:200]
    if not clean:
        return False
    with SessionLocal() as session:
        row = session.get(ChatSessionRow, session_id)
        if not row:
            return False
        row.title = clean
        row.updated_at = _now()
        session.commit()
        return True


def list_evidence_for_runs(run_ids: list[str], limit: int = 6) -> list[dict[str, Any]]:
    if not run_ids:
        return []
    with SessionLocal() as session:
        rows = session.scalars(
            select(EvidenceRow).where(EvidenceRow.run_id.in_(run_ids)).limit(limit)
        ).all()
        return [
            {
                "run_id": r.run_id,
                "source_id": r.source_id,
                "url": r.url,
                "title": r.title,
                "origin": r.origin,
                "kind": r.kind,
                "markdown": r.markdown,
            }
            for r in rows
        ]


def save_export(
    export_id: str,
    run_id: str,
    source_url: str,
    title: str,
    filename: str,
    file_path: str,
    sha256: str,
    char_count: int,
) -> dict[str, Any]:
    now = _now()
    with SessionLocal() as session:
        session.add(
            ExportRow(
                id=export_id,
                run_id=run_id,
                source_url=source_url,
                title=title[:300],
                filename=filename[:160],
                file_path=file_path,
                sha256=sha256,
                char_count=char_count,
                created_at=now,
            )
        )
        session.commit()
    return {
        "id": export_id,
        "run_id": run_id,
        "source_url": source_url,
        "title": title,
        "filename": filename,
        "sha256": sha256,
        "char_count": char_count,
        "created_at": now,
    }


def get_export(export_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ExportRow, export_id)
        if not row:
            return None
        return {
            "id": row.id,
            "run_id": row.run_id,
            "source_url": row.source_url,
            "title": row.title,
            "filename": row.filename,
            "file_path": row.file_path,
            "sha256": row.sha256,
            "char_count": row.char_count,
            "created_at": row.created_at,
        }


def list_exports_for_run(run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(select(ExportRow).where(ExportRow.run_id == run_id)).all()
        return [
            {
                "id": r.id,
                "run_id": r.run_id,
                "source_url": r.source_url,
                "title": r.title,
                "filename": r.filename,
                "sha256": r.sha256,
                "char_count": r.char_count,
                "created_at": r.created_at,
            }
            for r in rows
        ]


def _generated_document(row: GeneratedDocumentRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "owner_id": row.owner_id,
        "format": row.format,
        "filename": row.filename,
        "file_path": row.file_path,
        "sha256": row.sha256,
        "size_bytes": row.size_bytes,
        "plan_json": row.plan_json,
        "answer_hash": row.answer_hash,
        "instruction_hash": row.instruction_hash,
        "status": row.status,
        "created_at": row.created_at,
    }


def save_generated_document(
    document_id: str,
    run_id: str,
    owner_id: str,
    format: str,
    filename: str,
    file_path: str,
    sha256: str,
    size_bytes: int,
    plan_json: str,
    answer_hash: str,
    instruction_hash: str,
    status: str = "ready",
) -> dict[str, Any]:
    now = _now()
    with SessionLocal() as session:
        session.add(
            GeneratedDocumentRow(
                id=document_id,
                run_id=run_id,
                owner_id=owner_id,
                format=format,
                filename=filename[:200],
                file_path=file_path,
                sha256=sha256,
                size_bytes=size_bytes,
                plan_json=plan_json,
                answer_hash=answer_hash,
                instruction_hash=instruction_hash,
                status=status,
                created_at=now,
            )
        )
        session.commit()
    return {
        "id": document_id,
        "run_id": run_id,
        "owner_id": owner_id,
        "format": format,
        "filename": filename[:200],
        "file_path": file_path,
        "sha256": sha256,
        "size_bytes": size_bytes,
        "plan_json": plan_json,
        "answer_hash": answer_hash,
        "instruction_hash": instruction_hash,
        "status": status,
        "created_at": now,
    }


def get_generated_document(document_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(GeneratedDocumentRow, document_id)
        return _generated_document(row) if row else None


def list_generated_documents(run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(GeneratedDocumentRow)
            .where(GeneratedDocumentRow.run_id == run_id)
            .order_by(GeneratedDocumentRow.created_at)
        ).all()
        return [_generated_document(row) for row in rows]


def save_upload(
    upload_id: str,
    session_id: str,
    filename: str,
    content_type: str,
    file_path: str,
    size_bytes: int,
    sha256: str,
    summary: str = "",
) -> dict[str, Any]:
    now = _now()
    with SessionLocal() as session:
        session.add(
            UploadRow(
                id=upload_id,
                session_id=session_id,
                filename=filename[:160],
                content_type=content_type[:120],
                file_path=file_path,
                size_bytes=size_bytes,
                sha256=sha256,
                summary=summary[:4000],
                created_at=now,
            )
        )
        session.commit()
    return {
        "id": upload_id,
        "session_id": session_id,
        "filename": filename,
        "content_type": content_type,
        "file_path": file_path,
        "size_bytes": size_bytes,
        "sha256": sha256,
        "summary": summary[:600],
        "created_at": now,
    }


def get_upload(upload_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(UploadRow, upload_id)
        if not row:
            return None
        return {
            "id": row.id,
            "session_id": row.session_id,
            "filename": row.filename,
            "content_type": row.content_type,
            "file_path": row.file_path,
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "summary": row.summary,
            "created_at": row.created_at,
        }


def list_uploads_for_session(session_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(UploadRow).where(UploadRow.session_id == session_id).order_by(UploadRow.created_at.desc())
        ).all()
        return [
            {
                "id": r.id,
                "session_id": r.session_id,
                "filename": r.filename,
                "content_type": r.content_type,
                "file_path": r.file_path,
                "size_bytes": r.size_bytes,
                "sha256": r.sha256,
                "summary": r.summary[:400],
                "created_at": r.created_at,
            }
            for r in rows
        ]


def save_checkpoint(
    run_id: str,
    step_idx: int,
    task_type: str,
    subagent: str,
    state: dict[str, Any],
    current_url: str = "",
    storage_state_ref: str = "",
    screenshot_path: str = "",
) -> None:
    now = _now()
    with SessionLocal() as session:
        row = session.get(RunCheckpointRow, (run_id, step_idx))
        if row is None:
            session.add(
                RunCheckpointRow(
                    run_id=run_id,
                    step_idx=step_idx,
                    task_type=task_type,
                    subagent=subagent,
                    state_json=json.dumps(state, default=str, allow_nan=False),
                    current_url=current_url,
                    storage_state_ref=storage_state_ref,
                    screenshot_path=screenshot_path,
                    updated_at=now,
                )
            )
        else:
            row.state_json = json.dumps(state, default=str, allow_nan=False)
            row.current_url = current_url
            row.storage_state_ref = storage_state_ref
            row.screenshot_path = screenshot_path
            row.updated_at = now
        session.commit()


def get_latest_checkpoint(run_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.scalars(
            select(RunCheckpointRow)
            .where(RunCheckpointRow.run_id == run_id)
            .order_by(RunCheckpointRow.step_idx.desc())
            .limit(1)
        ).first()
        if not row:
            return None
        return {
            "run_id": row.run_id,
            "step_idx": row.step_idx,
            "task_type": row.task_type,
            "subagent": row.subagent,
            "state": json.loads(row.state_json) if row.state_json else {},
            "current_url": row.current_url,
            "storage_state_ref": row.storage_state_ref,
            "screenshot_path": row.screenshot_path,
            "updated_at": row.updated_at,
        }


def create_action_approval(
    action_id: str,
    run_id: str,
    verb: str,
    url: str,
    provider: str,
    summary: str,
    line_items: list[dict[str, Any]],
    total_cost: str,
    params: dict[str, Any],
    params_hash: str,
    screenshot_path: str = "",
) -> dict[str, Any]:
    now = _now()
    with SessionLocal() as session:
        session.add(
            ActionApprovalRow(
                id=action_id,
                run_id=run_id,
                verb=verb,
                url=url,
                provider=provider,
                summary=summary,
                line_items_json=json.dumps(line_items, default=str),
                total_cost=total_cost,
                params_json=json.dumps(params, default=str, allow_nan=False),
                params_hash=params_hash,
                screenshot_path=screenshot_path,
                status="pending",
                created_at=now,
            )
        )
        session.commit()
    return {
        "id": action_id,
        "run_id": run_id,
        "verb": verb,
        "url": url,
        "provider": provider,
        "summary": summary,
        "line_items": line_items,
        "total_cost": total_cost,
        "params": params,
        "params_hash": params_hash,
        "screenshot_path": screenshot_path,
        "status": "pending",
        "created_at": now,
    }


def get_action_approval(action_id: str) -> dict[str, Any] | None:
    with SessionLocal() as session:
        row = session.get(ActionApprovalRow, action_id)
        if not row:
            return None
        return {
            "id": row.id,
            "run_id": row.run_id,
            "verb": row.verb,
            "url": row.url,
            "provider": row.provider,
            "summary": row.summary,
            "line_items": json.loads(row.line_items_json) if row.line_items_json else [],
            "total_cost": row.total_cost,
            "params": json.loads(row.params_json) if row.params_json else {},
            "params_hash": row.params_hash,
            "screenshot_path": row.screenshot_path,
            "status": row.status,
            "created_at": row.created_at,
            "decided_at": row.decided_at,
        }


def list_pending_approvals(run_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = session.scalars(
            select(ActionApprovalRow)
            .where(ActionApprovalRow.run_id == run_id, ActionApprovalRow.status == "pending")
            .order_by(ActionApprovalRow.created_at.desc())
        ).all()
        return [
            {
                "id": r.id,
                "run_id": r.run_id,
                "verb": r.verb,
                "url": r.url,
                "provider": r.provider,
                "summary": r.summary,
                "line_items": json.loads(r.line_items_json) if r.line_items_json else [],
                "total_cost": r.total_cost,
                "params_hash": r.params_hash,
                "screenshot_path": r.screenshot_path,
                "status": r.status,
            }
            for r in rows
        ]


def decide_action_approval(action_id: str, approved: bool) -> dict[str, Any] | None:
    now = _now()
    with SessionLocal() as session:
        row = session.get(ActionApprovalRow, action_id)
        if not row:
            return None
        row.status = "approved" if approved else "rejected"
        row.decided_at = now
        session.commit()
    return get_action_approval(action_id)
