from __future__ import annotations

import hashlib
import os

from app.browser_sessions.network_guard import GuardStore
from app.browser_sessions.proxy_policy import GuardRequest


class GuardAddon:
    def request(self, flow) -> None:
        from mitmproxy import http

        session_id = os.environ.get("WIS_GUARD_SESSION_ID", "")
        store = GuardStore()
        policy = store.get_policy(session_id)
        if not policy:
            flow.response = http.Response.make(403, b"WIS guard policy missing", {"Content-Type": "text/plain"})
            return
        body = flow.request.content or b""
        request = GuardRequest(
            method=flow.request.method,
            url=flow.request.pretty_url,
            body=body,
            headers={key.lower(): value for key, value in flow.request.headers.items()},
            websocket=getattr(flow, "websocket", None) is not None,
            capability_id=flow.request.headers.get("x-wis-capability-id"),
            body_hash=hashlib.sha256(body).hexdigest(),
        )
        decision = policy.evaluate(request)
        if decision.allowed and decision.capability_id and not store.consume(decision.capability_id):
            flow.response = http.Response.make(403, b"capability_already_consumed", {"Content-Type": "text/plain"})
            return
        if not decision.allowed:
            flow.response = http.Response.make(403, decision.reason.encode(), {"Content-Type": "text/plain"})


addons = [GuardAddon()]
