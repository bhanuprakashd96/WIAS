from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.browser_sessions.models import BrowserLease, BrowserProfile
from app.browser_sessions.store import BrowserSessionStore
from app.config import settings
from app.models import new_id


class ProfileBusyError(RuntimeError):
    pass


class CapacityError(RuntimeError):
    pass


class StaleLeaseError(RuntimeError):
    pass


class AccountMismatchError(RuntimeError):
    pass


class BrowserSessionManager:
    def __init__(
        self,
        owner_id: str | None = None,
        max_concurrency: int | None = None,
        lease_ttl_seconds: int = 300,
        store: BrowserSessionStore | None = None,
    ) -> None:
        self.owner_id = owner_id or settings.local_owner_id
        self.max_concurrency = max_concurrency or settings.browser_max_concurrency
        self.lease_ttl_seconds = lease_ttl_seconds
        self.store = store or BrowserSessionStore()

    def create_profile(
        self,
        domain: str,
        account_label: str,
        account_hash: str = "",
        retain: bool = False,
    ) -> BrowserProfile:
        return self.store.create_profile(
            owner_id=self.owner_id,
            domain=domain,
            account_label=account_label,
            account_hash=account_hash,
            retain=retain,
        )

    def acquire(self, profile_id: str, run_id: str, expected_account_hash: str | None = None) -> BrowserLease:
        profile = self.store.get_profile(profile_id, self.owner_id)
        if not profile:
            raise KeyError(profile_id)
        if profile.status != "ready":
            raise RuntimeError("browser profile is not ready")
        if expected_account_hash is not None and profile.account_hash != expected_account_hash:
            raise AccountMismatchError("browser profile account does not match the requested account")
        result, lease = self.store.acquire(profile_id, run_id, self.lease_ttl_seconds, self.max_concurrency)
        if result == "busy":
            raise ProfileBusyError("browser profile already has an active writer")
        if result == "capacity":
            raise CapacityError("browser session capacity reached")
        if not lease:
            raise RuntimeError("browser lease was not created")
        return lease

    def _active_lease(self, lease: BrowserLease) -> BrowserLease:
        current = self.store.get_lease(lease.lease_id)
        if not current or current.status != "active" or current.fencing_token != lease.fencing_token:
            raise StaleLeaseError("browser lease fencing token is stale")
        if datetime.fromisoformat(current.expires_at) <= datetime.now(timezone.utc):
            raise StaleLeaseError("browser lease has expired")
        return current

    def get_lease(self, lease_id: str) -> BrowserLease | None:
        return self.store.get_lease(lease_id)

    def get_active_lease(self, session_id: str) -> BrowserLease | None:
        return self.store.get_active_lease_for_session(session_id)

    def heartbeat(self, lease: BrowserLease) -> None:
        current = self._active_lease(lease)
        expires = datetime.now(timezone.utc) + timedelta(seconds=self.lease_ttl_seconds)
        self.store.update_lease(current.lease_id, expires_at=expires.isoformat())

    def takeover(self, lease: BrowserLease) -> BrowserLease:
        current = self._active_lease(lease)
        updated = self.store.update_lease(
            current.lease_id,
            fencing_token=new_id("fence"),
            control_mode="human",
        )
        if not updated:
            raise StaleLeaseError("browser lease no longer exists")
        return updated

    def resume(self, lease: BrowserLease) -> BrowserLease:
        current = self._active_lease(lease)
        if current.control_mode != "human":
            raise StaleLeaseError("browser lease is not in human control")
        updated = self.store.update_lease(
            current.lease_id,
            fencing_token=new_id("fence"),
            control_mode="agent",
        )
        if not updated:
            raise StaleLeaseError("browser lease no longer exists")
        return updated

    def release(self, lease: BrowserLease) -> None:
        current = self._active_lease(lease)
        self.store.release(current.lease_id)

    def logout(self, profile_id: str) -> None:
        profile = self.store.get_profile(profile_id, self.owner_id)
        if not profile:
            raise KeyError(profile_id)
        self.store.logout(profile_id)
