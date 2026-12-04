from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from .config import settings
from .safety import safety
from .url_safety import is_public_http_url

_READ_VERBS = {"navigate", "scroll", "click_read", "extract", "search", "paginate", "filter_read", "upload_file"}
_WRITE_VERBS = {
    "submit_form",
    "post",
    "put",
    "patch",
    "delete",
    "purchase",
    "login",
    "enter_credentials",
    "submit",
    "apply",
    "book",
    "reserve",
    "checkout",
    "confirm",
    "pay",
    "click_write",
}
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True, slots=True)
class SDBProposal:
    verb: str
    url: str
    params: dict[str, Any] = field(default_factory=dict)
    autonomy: str = "A4"
    idempotency_key: str = ""

    @property
    def params_hash(self) -> str:
        canonical = json.dumps({"verb": self.verb, "url": self.url, "params": self.params}, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class SDBVerdict:
    accepted: bool
    reason: str = ""
    code: str = "ok"
    params_hash: str = ""


class SDBVerifier:
    """Deterministic Stochastic-Deterministic Boundary (SDB) gate for web/browser actions."""

    def verify(
        self,
        proposal: SDBProposal,
        *,
        approved: bool = False,
        approval_signature: str | None = None,
    ) -> SDBVerdict:
        verb = (proposal.verb or "").strip().lower()
        url = (proposal.url or "").strip()
        p_hash = proposal.params_hash

        if not verb:
            return SDBVerdict(False, "Missing action verb.", "missing_verb", p_hash)

        if url:
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"}:
                return SDBVerdict(False, f"Disallowed URL scheme '{parsed.scheme}'.", "disallowed_scheme", p_hash)
            host = (parsed.hostname or "").lower()
            if not is_public_http_url(url):
                return SDBVerdict(False, f"SSRF guard blocked non-public host '{host}'.", "ssrf_blocked", p_hash)
            if safety.domain_blocked(url):
                return SDBVerdict(False, f"Domain '{host}' is on blocklist.", "domain_blocked", p_hash)

        is_write = verb in _WRITE_VERBS or verb not in _READ_VERBS
        if is_write:
            if not approved:
                return SDBVerdict(False, f"Action '{verb}' blocked without signed ActionCard approval.", "write_blocked_by_autonomy", p_hash)
            expected = self.sign(proposal)
            if not approval_signature or not hmac.compare_digest(approval_signature, expected):
                return SDBVerdict(False, "Invalid ActionCard signature.", "invalid_approval_signature", p_hash)

        return SDBVerdict(True, "verified", "ok", p_hash)

    def sign(self, proposal: SDBProposal) -> str:
        canonical = json.dumps({"verb": proposal.verb, "url": proposal.url, "params": proposal.params}, sort_keys=True, default=str)
        key = (
            getattr(settings, "wis_sdb_signing_key", "")
            or os.environ.get("WIS_SDB_SIGNING_KEY", "")
            or getattr(settings, "wis_auth_fernet_key", "")
            or os.environ.get("WIS_AUTH_FERNET_KEY", "")
        )
        return hmac.new(str(key).encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()

    def build_action_card(self, proposal: SDBProposal, *, screenshot: str | None = None, summary: str = "", items: list[dict[str, Any]] | None = None, total_cost: Any = None) -> dict[str, Any]:
        return {
            "provider": urlparse(proposal.url).hostname or proposal.url,
            "verb": proposal.verb,
            "url": proposal.url,
            "items": list(items or []),
            "total_cost": total_cost,
            "summary": summary,
            "params_hash": proposal.params_hash,
            "signature": self.sign(proposal),
            "screenshot": screenshot,
            "idempotency_key": proposal.idempotency_key or proposal.params_hash,
        }

    def approve(self, proposal: SDBProposal) -> SDBVerdict:
        return self.verify(proposal, approved=True, approval_signature=self.sign(proposal))


sdb_verifier = SDBVerifier()
