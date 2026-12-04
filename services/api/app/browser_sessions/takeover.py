from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable

from app.browser_sessions.dashboard import DashboardHandle, DashboardManager
from app.browser_sessions.local_runtime import RuntimeHandle
from app.browser_sessions.manager import BrowserSessionManager
from app.browser_sessions.models import BrowserLease
from app.browser_sessions.network_guard import GuardStore, ProxyHandle
from app.browser_sessions.playwright_actor import BrowserAction, PlaywrightActor
from app.config import settings


@dataclass(slots=True)
class ActiveTakeover:
    lease: BrowserLease
    handle: RuntimeHandle
    dashboard: DashboardHandle
    reason: str


class TakeoverManager:
    def __init__(
        self,
        sessions: BrowserSessionManager,
        dashboard: DashboardManager,
        actor: PlaywrightActor,
        runtime: Any,
        guard: Any,
        guard_handle: ProxyHandle,
        on_reminder: Callable[[dict[str, Any]], None] | None = None,
        guard_store: GuardStore | None = None,
    ) -> None:
        self.sessions = sessions
        self.dashboard = dashboard
        self.actor = actor
        self.runtime = runtime
        self.guard = guard
        self.guard_handle = guard_handle
        self.on_reminder = on_reminder or (lambda _payload: None)
        self.guard_store = guard_store or GuardStore()
        self._active: dict[str, ActiveTakeover] = {}

    def _set_guard_mode(self, mode: str, human_origins: list[str] | None = None) -> None:
        policy = self.guard_store.get_policy(self.guard_handle.session_id)
        configured = tuple(item.strip() for item in settings.browser_human_origins.split(",") if item.strip())
        allowed = tuple(dict.fromkeys([*configured, *policy.human_origins])) if policy else configured
        if policy:
            self.guard_store.put_policy(replace(policy, mode=mode, human_origins=allowed))
        if hasattr(self.guard, "policy"):
            self.guard.policy.mode = mode

    def begin(
        self,
        lease: BrowserLease,
        reason: str,
        handle: RuntimeHandle,
        human_origins: list[str] | None = None,
    ) -> dict[str, Any]:
        if handle.headless:
            raise ValueError("show_browser_requires_headed_session")
        self.actor.detach()
        human = self.sessions.takeover(lease)
        self._set_guard_mode("human", human_origins)
        dashboard = self.dashboard.open(human, handle)
        self._active[human.lease_id] = ActiveTakeover(human, handle, dashboard, reason)
        return {
            "status": "waiting_auth",
            "reason": reason,
            "lease": human,
            "live_view_url": dashboard.url,
        }

    def complete(self, lease: BrowserLease, evidence: dict[str, Any]) -> BrowserLease:
        evidence_type = str(evidence.get("type") or "")
        if evidence_type not in {"url", "account_indicator", "owner_attestation"} or not evidence.get("value"):
            raise ValueError("verification evidence is required")
        active = self._active.get(lease.lease_id)
        if not active:
            raise ValueError("no active takeover for lease")
        self.dashboard.close(active.dashboard)
        resumed = self.sessions.resume(lease)
        self._set_guard_mode("agent")
        self.actor.connect(active.handle, resumed, self.sessions._active_lease)
        observation = self.actor.execute(BrowserAction(kind="snapshot"))
        if not observation.success:
            raise RuntimeError("post-takeover observation failed")
        if evidence_type == "url":
            verified = str(evidence["value"]) in observation.url
        elif evidence_type == "account_indicator":
            haystack = f"{observation.url}\n{observation.snapshot}".lower()
            indicator = str(evidence["value"]).lower()
            authenticated_page = any(
                token in haystack
                for token in ("/account", "account", "signed in", "signed-in", "logged in", "logged-in", "dashboard", "profile")
            )
            verified = indicator in haystack or authenticated_page
        else:
            verified = True
        if not verified:
            raise RuntimeError("takeover evidence does not match the current page")
        self._active.pop(lease.lease_id, None)
        return resumed

    def expire(self, lease: BrowserLease) -> None:
        active = self._active.pop(lease.lease_id, None)
        if active:
            self.dashboard.close(active.dashboard)
        self.sessions.release(lease)
        if active:
            self.runtime.stop(active.handle)
        self.guard.stop(self.guard_handle)
        self.on_reminder({"kind": "takeover_expired", "session_id": lease.session_id, "run_id": lease.run_id})
