from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import parse_qsl, unquote_plus, urlsplit


_READ_METHODS = {"GET", "HEAD", "OPTIONS"}
_MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_SENSITIVE_PATH_RE = re.compile(
    r"/(?:login|sign[-_]?in|auth|oauth|checkout|payment|pay|otp|2fa|captcha|book(?:ing)?|reserve|reservation|purchase|order)(?:/|$)",
    re.IGNORECASE,
)
_SENSITIVE_BODY_RE = re.compile(
    r"\b(?:password|passwd|passcode|one[_ -]?time|otp|2fa|cvv|cvc|card[_ -]?number|credit[_ -]?card|captcha|payment[_ -]?token|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret|auth(?:orization)?[_ -]?token|private[_ -]?key)\b",
    re.IGNORECASE,
)
_SENSITIVE_QUERY_KEYS = {
    "token", "accesstoken", "refreshtoken", "idtoken", "apikey", "secret", "password", "passwd",
    "otp", "2fa", "auth", "authorization", "session", "sessionid", "sid", "csrftoken",
    "credential", "cvv", "cvc", "card", "cardnumber", "creditcard", "paymenttoken",
}


def _sensitive_agent_write(request: GuardRequest, path: str) -> bool:
    if _SENSITIVE_PATH_RE.search(path) or request.headers.get("authorization"):
        return True
    parsed = urlsplit(request.url)
    if any(re.sub(r"[^a-z0-9]", "", key.lower()) in _SENSITIVE_QUERY_KEYS for key, _value in parse_qsl(parsed.query, keep_blank_values=True)):
        return True
    body = unquote_plus(request.body.decode("utf-8", errors="ignore"))[:16000]
    return bool(_SENSITIVE_BODY_RE.search(body))


@dataclass(frozen=True, slots=True)
class GuardRequest:
    method: str
    url: str
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)
    websocket: bool = False
    capability_id: str | None = None
    body_hash: str | None = None


@dataclass(frozen=True, slots=True)
class ProxyDecision:
    allowed: bool
    reason: str
    operation_class: str
    capability_id: str | None = None


@dataclass(frozen=True, slots=True)
class Capability:
    id: str
    method: str
    origin: str
    path: str
    body_hash: str
    expires_at: str


@dataclass(frozen=True, slots=True)
class ProxyPolicy:
    session_id: str
    mode: str
    fixture_origins: tuple[str, ...] = ()
    human_origins: tuple[str, ...] = ()
    capabilities: tuple[Capability, ...] = ()
    allow_mutations: bool = True

    def evaluate(self, request: GuardRequest) -> ProxyDecision:
        parsed = urlsplit(request.url)
        method = request.method.upper()
        origin = f"{parsed.scheme}://{parsed.netloc}"
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https", "ws", "wss"} or not hostname:
            return ProxyDecision(False, "invalid_url", "unknown")
        if request.websocket:
            if self.mode == "human" and origin in self.human_origins:
                return ProxyDecision(True, "human_websocket_allowed", "websocket")
            return ProxyDecision(False, "websocket_blocked", "websocket")
        if method not in _READ_METHODS | _MUTATION_METHODS:
            return ProxyDecision(False, "method_not_allowed", "unknown")
        is_fixture = False
        if hostname in {"localhost", "127.0.0.1", "::1"}:
            if origin not in self.fixture_origins:
                return ProxyDecision(False, "loopback_blocked", "ssrf")
            is_fixture = True
            if method in _READ_METHODS:
                return ProxyDecision(True, "fixture_origin_allowed", "fixture")
            if self.mode == "human":
                return ProxyDecision(True, "human_fixture_allowed", "human")
        if not is_fixture:
            try:
                address = ipaddress.ip_address(hostname)
            except ValueError:
                address = None
            if address and (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved):
                return ProxyDecision(False, "private_address_blocked", "ssrf")
            if self.mode == "human" and origin in self.human_origins:
                return ProxyDecision(True, "human_origin_allowed", "human")
            if address is None:
                try:
                    resolved = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme in {"https", "wss"} else 80), type=socket.SOCK_STREAM)
                except socket.gaierror:
                    return ProxyDecision(False, "dns_resolution_failed", "ssrf")
                for item in resolved:
                    peer = ipaddress.ip_address(item[4][0])
                    if peer.is_private or peer.is_loopback or peer.is_link_local or peer.is_reserved:
                        return ProxyDecision(False, "resolved_private_address_blocked", "ssrf")
        if self.mode == "human":
            return ProxyDecision(False, "human_origin_blocked", "mutation" if method in _MUTATION_METHODS else "read")
        if method in _READ_METHODS:
            return ProxyDecision(True, "public_read_allowed", "read")
        path = parsed.path.lower()
        if self.mode == "agent_readonly":
            return ProxyDecision(False, "agent_mutation_disabled", "mutation")
        if self.mode == "agent_write":
            if origin not in self.human_origins:
                return ProxyDecision(False, "agent_write_origin_not_allowed", "mutation")
            if method == "DELETE":
                return ProxyDecision(False, "destructive_write_requires_human", "mutation")
            if _sensitive_agent_write(request, path):
                return ProxyDecision(False, "sensitive_agent_write_blocked", "sensitive")
            return ProxyDecision(True, "agent_task_write_allowed", "mutation")
        if self.allow_mutations:
            if _sensitive_agent_write(request, path):
                return ProxyDecision(False, "sensitive_agent_write_blocked", "sensitive")
            return ProxyDecision(True, "agent_mutation_allowed", "mutation")
        if "graphql" in path or "graphql" in request.headers.get("content-type", "").lower():
            return ProxyDecision(False, "graphql_blocked", "graphql")
        if any(token in path for token in ("/beacon", "/analytics", "/collect")):
            return ProxyDecision(False, "background_write_blocked", "mutation")
        capability = next((item for item in self.capabilities if item.id == request.capability_id), None)
        if not capability:
            return ProxyDecision(False, "capability_required", "mutation")
        if capability.method != method or capability.origin != origin or capability.path != parsed.path:
            return ProxyDecision(False, "capability_target_mismatch", "mutation")
        if capability.body_hash == "*":
            if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
                return ProxyDecision(False, "capability_body_mismatch", "mutation")
        elif capability.body_hash != request.body_hash:
            return ProxyDecision(False, "capability_body_mismatch", "mutation")
        try:
            expires = datetime.fromisoformat(capability.expires_at)
        except ValueError:
            return ProxyDecision(False, "capability_invalid_expiry", "mutation")
        if expires <= datetime.now(timezone.utc):
            return ProxyDecision(False, "capability_expired", "mutation")
        return ProxyDecision(True, "capability_allowed", "mutation", capability.id)
