from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from .config import settings
from .steel_client import SteelSessionInfo

@dataclass(slots=True)
class SessionPoolEntry:
    info: SteelSessionInfo
    client: Any | None = None
    steel_session: Any | None = None
    approved_writes: set[str] | None = None

class SessionPool:
    """Persistent CDP session pool keyed by run/session id over official Steel SDK."""

    def __init__(self) -> None:
        self._entries: dict[str, SessionPoolEntry] = {}
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(getattr(settings, "wis_steel_url", "") or getattr(settings, "wis_steel_api_key", ""))

    async def acquire(self, session_id: str, timeout_ms: int | None = None) -> SteelSessionInfo:
        key = session_id or "default"
        async with self._lock:
            existing = self._entries.get(key)
            if existing is not None:
                return existing.info
            info = SteelSessionInfo()
            client: Any | None = None
            steel_session: Any | None = None
            if self.enabled:
                try:
                    from steel import AsyncSteel

                    client = AsyncSteel(
                        base_url=getattr(settings, "wis_steel_url", None) or None,
                        steel_api_key=getattr(settings, "wis_steel_api_key", None) or None,
                    )
                    kwargs: dict[str, Any] = {}
                    if timeout_ms:
                        kwargs["timeout"] = timeout_ms
                    steel_session = await client.sessions.create(**kwargs)
                    info = SteelSessionInfo(
                        cdp_url=getattr(steel_session, "websocket_url", None) or getattr(steel_session, "cdp_url", None),
                        session_id=getattr(steel_session, "id", None),
                        session_viewer_url=getattr(steel_session, "session_viewer_url", None),
                        debug_url=getattr(steel_session, "debug_url", None),
                    )
                except Exception:
                    info = SteelSessionInfo()
                    client = None
                    steel_session = None
            self._entries[key] = SessionPoolEntry(info=info, client=client, steel_session=steel_session, approved_writes=set())
            return info

    def get(self, session_id: str) -> SteelSessionInfo | None:
        entry = self._entries.get(session_id or "default")
        return entry.info if entry else None

    async def release(self, session_id: str) -> None:
        key = session_id or "default"
        async with self._lock:
            entry = self._entries.pop(key, None)
        if entry is None:
            return
        if entry.steel_session is not None and entry.client is not None and getattr(entry.steel_session, "id", None):
            try:
                await entry.client.sessions.release(entry.steel_session.id)
            except Exception:
                pass
        if entry.client is not None:
            try:
                await entry.client.close()
            except Exception:
                pass

    async def close(self) -> None:
        for key in list(self._entries):
            await self.release(key)

    def unlock_write(self, session_id: str, key: str) -> None:
        entry = self._entries.get(session_id or "default")
        if entry is None:
            return
        if entry.approved_writes is None:
            entry.approved_writes = set()
        entry.approved_writes.add(key)

    def lock_write(self, session_id: str, key: str) -> None:
        entry = self._entries.get(session_id or "default")
        if entry is not None and entry.approved_writes is not None:
            entry.approved_writes.discard(key)

    def is_write_unlocked(self, session_id: str, method: str, url: str) -> bool:
        entry = self._entries.get(session_id or "default")
        if entry is None or not entry.approved_writes:
            return False
        return f"{method.upper()}:{url}" in entry.approved_writes

session_pool = SessionPool()
