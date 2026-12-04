from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from app.browser_sessions.dashboard import DashboardManager
from app.browser_sessions.local_runtime import LocalBrowserRuntime, RuntimeHandle
from app.browser_sessions.manager import BrowserSessionManager
from app.browser_sessions.models import BrowserLease, BrowserProfile
from app.browser_sessions.network_guard import GuardStore, NetworkGuard, ProxyHandle
from app.browser_sessions.playwright_actor import BrowserAction, PlaywrightActor
from app.browser_sessions.proxy_policy import ProxyPolicy
from app.browser_sessions.takeover import TakeoverManager
from app import db
from app.config import settings


@dataclass(slots=True)
class RuntimeContext:
    profile: BrowserProfile
    lease: BrowserLease
    handle: RuntimeHandle
    actor: PlaywrightActor
    guard_handle: ProxyHandle
    takeover: TakeoverManager


class BrowserRuntimeManager:
    def __init__(
        self,
        sessions: BrowserSessionManager | None = None,
        runtime: LocalBrowserRuntime | None = None,
        guard: NetworkGuard | None = None,
        dashboard: DashboardManager | None = None,
    ) -> None:
        self.sessions = sessions or BrowserSessionManager()
        self.runtime = runtime or LocalBrowserRuntime(profile_root=settings.browser_profile_root)
        self.guard = guard or NetworkGuard()
        self.dashboard = dashboard or DashboardManager()
        self.guard_store = GuardStore()
        self._contexts: dict[str, RuntimeContext] = {}

    def create_profile(self, domain: str, account_label: str, account_hash: str = "", retain: bool = False) -> BrowserProfile:
        return self.sessions.create_profile(domain, account_label, account_hash, retain)

    def list_profiles(self) -> list[BrowserProfile]:
        return self.sessions.store.list_profiles(self.sessions.owner_id)

    def status(self, session_id: str) -> dict[str, Any]:
        context = self.get(session_id)
        return {
            "session_id": session_id,
            "lease_id": context.lease.lease_id,
            "run_id": context.lease.run_id,
            "state": context.lease.control_mode,
            "headless": context.handle.headless,
            "profile_id": context.profile.id,
        }

    def open(
        self,
        profile_id: str,
        run_id: str,
        headless: bool,
        expected_account_hash: str | None = None,
    ) -> RuntimeContext:
        profile = self.sessions.store.get_profile(profile_id, self.sessions.owner_id)
        if not profile:
            raise KeyError(profile_id)
        lease = self.sessions.acquire(profile_id, run_id, expected_account_hash)
        policy = ProxyPolicy(
            session_id=lease.session_id,
            mode="agent",
            fixture_origins=(settings.browser_fixture_origin,),
            human_origins=(),
        )
        guard_handle = None
        handle = None
        actor = None
        try:
            guard_handle = self.guard.start(lease.session_id, policy)
            handle = self.runtime.start(profile, headless=headless, proxy_url=guard_handle.http_url)
            actor = PlaywrightActor()
            actor.connect(handle, lease, self.sessions._active_lease)
        except Exception:
            if actor:
                actor.detach()
            if handle:
                self.runtime.stop(handle)
            if guard_handle:
                self.guard.stop(guard_handle)
            try:
                self.sessions.release(lease)
            except Exception:
                pass
            raise
        takeover = TakeoverManager(
            sessions=self.sessions,
            dashboard=self.dashboard,
            actor=actor,
            runtime=self.runtime,
            guard=self.guard,
            guard_handle=guard_handle,
            guard_store=self.guard_store,
        )
        context = RuntimeContext(profile, lease, handle, actor, guard_handle, takeover)
        self._contexts[lease.session_id] = context
        db.append_event(
            run_id,
            "browser.session.opened",
            {"session_id": lease.session_id, "lease_id": lease.lease_id, "profile_id": profile.id, "headless": headless},
        )
        return context

    def get(self, session_id: str) -> RuntimeContext:
        context = self._contexts.get(session_id)
        if not context:
            raise KeyError(session_id)
        return context

    def show(self, session_id: str, reason: str, human_origins: list[str] | None = None) -> dict[str, Any]:
        context = self.get(session_id)
        result = context.takeover.begin(context.lease, reason, context.handle, human_origins or [])
        context.lease = result["lease"]
        db.append_event(context.lease.run_id, "browser.takeover.requested", {"session_id": session_id, "lease_id": context.lease.lease_id, "reason": reason})
        return {"status": result["status"], "reason": result["reason"], "live_view_url": result["live_view_url"]}

    def complete(self, session_id: str, evidence: dict[str, Any]) -> dict[str, Any]:
        context = self.get(session_id)
        context.lease = context.takeover.complete(context.lease, evidence)
        db.append_event(context.lease.run_id, "browser.takeover.completed", {"session_id": session_id, "lease_id": context.lease.lease_id, "evidence_type": evidence.get("type")})
        return {"status": "running", "lease": asdict(context.lease)}

    def resume(self, session_id: str) -> dict[str, Any]:
        context = self.get(session_id)
        context.actor.detach()
        context.lease = self.sessions.resume(context.lease)
        context.actor.connect(context.handle, context.lease, self.sessions._active_lease)
        observation = context.actor.execute(BrowserAction(kind="snapshot"))
        if not observation.success:
            raise RuntimeError("post-resume observation failed")
        db.append_event(context.lease.run_id, "browser.session.resumed", {"session_id": session_id, "lease_id": context.lease.lease_id})
        return {"status": "running", "lease": asdict(context.lease)}

    def release(self, session_id: str) -> None:
        context = self._contexts.pop(session_id, None)
        if not context:
            return
        for cleanup in (
            context.actor.detach,
            lambda: self.runtime.stop(context.handle),
            lambda: self.guard.stop(context.guard_handle),
            lambda: self.sessions.release(context.lease),
        ):
            try:
                cleanup()
            except Exception:
                pass
        db.append_event(context.lease.run_id, "browser.session.released", {"session_id": session_id, "lease_id": context.lease.lease_id})

    def close_all(self) -> None:
        for session_id in list(self._contexts):
            self.release(session_id)


browser_runtime_manager = BrowserRuntimeManager()
