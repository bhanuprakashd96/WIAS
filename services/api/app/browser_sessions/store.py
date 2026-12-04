from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import db
from app.browser_sessions.models import BrowserLease, BrowserProfile
from app.models import new_id


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _profile(row: db.BrowserProfileRow) -> BrowserProfile:
    return BrowserProfile(
        id=row.id,
        owner_id=row.owner_id,
        domain=row.domain,
        account_label=row.account_label,
        account_hash=row.account_hash,
        retain=bool(row.retain),
        status=row.status,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _lease(row: db.BrowserLeaseRow) -> BrowserLease:
    return BrowserLease(
        lease_id=row.lease_id,
        profile_id=row.profile_id,
        session_id=row.session_id,
        run_id=row.run_id,
        fencing_token=row.fencing_token,
        control_mode=row.control_mode,
        status=row.status,
        expires_at=row.expires_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class BrowserSessionStore:
    def create_profile(
        self,
        owner_id: str,
        domain: str,
        account_label: str,
        account_hash: str,
        retain: bool,
    ) -> BrowserProfile:
        now = _now()
        with db.SessionLocal() as session:
            row = db.BrowserProfileRow(
                id=new_id("bprof"),
                owner_id=owner_id,
                domain=domain,
                account_label=account_label,
                account_hash=account_hash,
                retain=int(retain),
                status="ready",
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return _profile(row)

    def get_profile(self, profile_id: str, owner_id: str) -> BrowserProfile | None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserProfileRow, profile_id)
            if not row or row.owner_id != owner_id:
                return None
            return _profile(row)

    def list_profiles(self, owner_id: str) -> list[BrowserProfile]:
        with db.SessionLocal() as session:
            rows = session.scalars(
                select(db.BrowserProfileRow).where(db.BrowserProfileRow.owner_id == owner_id).order_by(db.BrowserProfileRow.created_at)
            )
            return [_profile(row) for row in rows]

    def delete_profile(self, profile_id: str) -> None:
        with db.SessionLocal() as session:
            session.delete(session.get(db.BrowserProfileRow, profile_id))
            session.commit()

    def logout(self, profile_id: str) -> None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserProfileRow, profile_id)
            if not row:
                return
            row.status = "logged_out"
            row.account_hash = ""
            row.updated_at = _now()
            session.commit()

    def acquire(self, profile_id: str, run_id: str, ttl_seconds: int, max_concurrency: int) -> tuple[str, BrowserLease | None]:
        now = datetime.now(timezone.utc)
        with db.SessionLocal() as session:
            active = session.scalar(
                select(db.BrowserLeaseRow).where(
                    db.BrowserLeaseRow.profile_id == profile_id,
                    db.BrowserLeaseRow.status == "active",
                )
            )
            if active:
                return "busy", None
            active_count = session.scalar(
                select(func.count()).select_from(db.BrowserLeaseRow).where(db.BrowserLeaseRow.status == "active")
            )
            if int(active_count or 0) >= max_concurrency:
                return "capacity", None
            session_id = new_id("bsess")
            lease_id = new_id("blease")
            session.add(
                db.BrowserSessionRow(
                    id=session_id,
                    profile_id=profile_id,
                    owner_id=session.get(db.BrowserProfileRow, profile_id).owner_id,
                    state="active",
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                )
            )
            session.add(
                db.BrowserLeaseRow(
                    lease_id=lease_id,
                    profile_id=profile_id,
                    session_id=session_id,
                    run_id=run_id,
                    fencing_token=new_id("fence"),
                    control_mode="agent",
                    status="active",
                    expires_at=(now + timedelta(seconds=ttl_seconds)).isoformat(),
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                )
            )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return "busy", None
            row = session.get(db.BrowserLeaseRow, lease_id)
            return "acquired", _lease(row)

    def get_lease(self, lease_id: str) -> BrowserLease | None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserLeaseRow, lease_id)
            return _lease(row) if row else None

    def get_active_lease_for_session(self, session_id: str) -> BrowserLease | None:
        with db.SessionLocal() as session:
            row = session.scalar(
                select(db.BrowserLeaseRow).where(
                    db.BrowserLeaseRow.session_id == session_id,
                    db.BrowserLeaseRow.status == "active",
                )
            )
            return _lease(row) if row else None

    def update_lease(
        self,
        lease_id: str,
        *,
        fencing_token: str | None = None,
        control_mode: str | None = None,
        status: str | None = None,
        expires_at: str | None = None,
    ) -> BrowserLease | None:
        with db.SessionLocal() as session:
            row = session.get(db.BrowserLeaseRow, lease_id)
            if not row:
                return None
            if fencing_token is not None:
                row.fencing_token = fencing_token
            if control_mode is not None:
                row.control_mode = control_mode
            if status is not None:
                row.status = status
            if expires_at is not None:
                row.expires_at = expires_at
            row.updated_at = _now()
            session.commit()
            session.refresh(row)
            return _lease(row)

    def release(self, lease_id: str) -> bool:
        with db.SessionLocal() as session:
            lease = session.get(db.BrowserLeaseRow, lease_id)
            if not lease:
                return False
            lease.status = "released"
            lease.updated_at = _now()
            browser_session = session.get(db.BrowserSessionRow, lease.session_id)
            if browser_session:
                browser_session.state = "closed"
                browser_session.updated_at = _now()
            profile = session.get(db.BrowserProfileRow, lease.profile_id)
            if profile and not profile.retain:
                session.delete(profile)
            session.commit()
            return True
