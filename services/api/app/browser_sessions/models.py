from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BrowserProfile:
    id: str
    owner_id: str
    domain: str
    account_label: str
    account_hash: str
    retain: bool
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class BrowserLease:
    lease_id: str
    profile_id: str
    session_id: str
    run_id: str
    fencing_token: str
    control_mode: str
    status: str
    expires_at: str
    created_at: str
    updated_at: str
