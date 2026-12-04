from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

from .config import Settings, settings as default_settings

logger = logging.getLogger("wis.steel")


@dataclass(slots=True)
class SteelSessionInfo:
    cdp_url: str | None = None
    session_id: str | None = None
    session_viewer_url: str | None = None
    debug_url: str | None = None

    @property
    def live_view_url(self) -> str | None:
        return self.debug_url or self.session_viewer_url


class SteelSessionManager:
    """Optional Steel Browser (Apache-2.0) CDP session substrate via official steel-sdk."""

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or default_settings

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.cfg, "wis_steel_url", "") or getattr(self.cfg, "wis_steel_api_key", ""))

    @asynccontextmanager
    async def session_with_viewer(self, timeout_ms: int | None = None) -> AsyncIterator[SteelSessionInfo]:
        if not self.enabled:
            yield SteelSessionInfo()
            return
        try:
            from steel import AsyncSteel
        except ImportError:
            yield SteelSessionInfo()
            return

        client = AsyncSteel(
            base_url=getattr(self.cfg, "wis_steel_url", None) or None,
            steel_api_key=getattr(self.cfg, "wis_steel_api_key", None) or None,
        )
        sess: Any = None
        try:
            kwargs: dict[str, Any] = {}
            if timeout_ms:
                kwargs["timeout"] = timeout_ms
            sess = await client.sessions.create(**kwargs)
            ws_url = getattr(sess, "websocket_url", None) or getattr(sess, "cdp_url", None)
            yield SteelSessionInfo(
                cdp_url=ws_url,
                session_id=getattr(sess, "id", None),
                session_viewer_url=getattr(sess, "session_viewer_url", None),
                debug_url=getattr(sess, "debug_url", None),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Steel session unavailable, falling back to local Chrome: %s", exc)
            yield SteelSessionInfo()
        finally:
            if sess is not None and getattr(sess, "id", None):
                try:
                    await client.sessions.release(sess.id)
                except Exception:  # noqa: BLE001
                    pass
            try:
                await client.close()
            except Exception:  # noqa: BLE001
                pass

    @asynccontextmanager
    async def session(self) -> AsyncIterator[str | None]:
        async with self.session_with_viewer() as info:
            yield info.cdp_url


steel_sessions = SteelSessionManager()
