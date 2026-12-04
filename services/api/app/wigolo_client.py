from __future__ import annotations

import logging
from typing import Any

from wigolo import AsyncClient, WigoloError

from .config import Settings, settings as default_settings

logger = logging.getLogger("wis.wigolo")

_SEARCH_DEPTHS = {"ultra-fast", "fast", "balanced", "deep"}
_RENDER_MODES = {"auto", "always", "never"}


def _depth(value: str | None) -> str:
    return value if value in _SEARCH_DEPTHS else "balanced"


def _render_js(value: str | None) -> str | None:
    return value if value in _RENDER_MODES else None


class WigoloClient:
    """Thin adapter over the official wigolo Python SDK. No research logic here."""

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or default_settings
        self._client: AsyncClient | None = None
        if self.enabled:
            self._client = AsyncClient(
                base_url=self.cfg.wigolo_url or None,
                token=self.cfg.wigolo_token or None,
            )

    @property
    def enabled(self) -> bool:
        return self.cfg.wigolo_enabled

    async def health(self) -> bool:
        if self._client is None:
            return False
        try:
            report = await self._client.health()
        except (WigoloError, OSError):
            return False
        return isinstance(report, dict) and bool(report)

    async def search(
        self,
        query: str,
        max_results: int | None = None,
        depth: str | None = None,
        country: str | None = None,
        exclude_domains: list[str] | None = None,
    ) -> dict[str, Any] | None:
        if self._client is None:
            return None
        try:
            result = await self._client.search(
                query=query,
                max_results=max_results or self.cfg.wis_search_max_results,
                search_depth=_depth(depth or self.cfg.search_depth),
                country=country or self.cfg.search_country,
                exclude_domains=list(exclude_domains or []),
                timeout=600,
            )
        except (WigoloError, OSError) as exc:
            logger.warning("wigolo search failed: %s", exc)
            return None
        return result if isinstance(result, dict) else None

    async def fetch(
        self,
        url: str,
        max_chars: int | None = None,
        render_js: str | None = None,
        force_refresh: bool | None = None,
    ) -> dict[str, Any] | None:
        if self._client is None:
            return None
        try:
            result = await self._client.fetch(
                url=url,
                render_js=_render_js(render_js),
                force_refresh=force_refresh,
                include_full_markdown=True,
                max_chars=max_chars or self.cfg.wis_fetch_max_chars,
                timeout=600,
            )
        except (WigoloError, OSError) as exc:
            logger.warning("wigolo fetch failed (%s): %s", url, exc)
            return None
        return result if isinstance(result, dict) else None

    async def crawl(
        self,
        url: str,
        max_depth: int | None = None,
        max_pages: int | None = None,
        strategy: str | None = None,
        include_patterns: list[str] | None = None,
        exclude_patterns: list[str] | None = None,
        extract_links: bool | None = None,
        max_total_chars: int | None = None,
    ) -> dict[str, Any] | None:
        if self._client is None:
            return None
        clamped_depth = max(0, min(int(max_depth), 5)) if max_depth is not None else None
        try:
            result = await self._client.crawl(
                url=url,
                max_depth=clamped_depth,
                max_pages=min(int(max_pages), 200) if max_pages is not None else None,
                strategy=strategy,
                include_patterns=list(include_patterns) if include_patterns else None,
                exclude_patterns=list(exclude_patterns) if exclude_patterns else None,
                extract_links=extract_links,
                max_total_chars=max_total_chars,
                include_full_markdown=True,
                timeout=600,
            )
        except (WigoloError, OSError) as exc:
            logger.warning("wigolo crawl failed (%s): %s", url, exc)
            return None
        return result if isinstance(result, dict) else {"pages": result}

    async def research(
        self, question: str, max_sources: int, depth: str = "standard"
    ) -> dict[str, Any] | None:
        if self._client is None:
            return None
        try:
            result = await self._client.research(
                question=question,
                depth=depth,
                max_sources=max_sources,
                include_full_markdown=True,
                exclude_domains=[],
            )
        except (WigoloError, OSError) as exc:
            logger.warning("wigolo research failed: %s", exc)
            return None
        return result if isinstance(result, dict) else None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
