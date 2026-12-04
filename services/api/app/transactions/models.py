from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ActionCard:
    id: str
    run_id: str
    profile_id: str
    owner_id: str
    session_id: str
    action_type: str
    method: str
    target_url: str
    live_state_hash: str
    request_hash: str
    line_items: list[dict[str, Any]]
    total: str
    currency: str
    form_preview: dict[str, Any]
    expires_at: str
    nonce: str
    idempotency_key: str
    status: str
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ExecutionRecord:
    id: str
    card_id: str
    run_id: str
    idempotency_key: str
    state: str
    request_hash: str
    live_state_hash: str
    evidence_type: str | None
    evidence: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    dispatched_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ReconciliationEvidence:
    type: str
    value: str
    confirmed_success: bool
