from __future__ import annotations

import asyncio
import re
from typing import Any

from ..config import settings
from ..search import WebSearchRouter
from ..wigolo_client import WigoloClient
from .base import Adapter, QueryContext, SearchHit, canonical_url, overlap, tokens
from ..realtime import hub
from .news_events import (
    CdcAdapter,
    CisaKevAdapter,
    EmscAdapter,
    GdacsAdapter,
    GdeltAdapter,
    GleifAdapter,
    NvdAdapter,
    NwsAdapter,
    OpenAlexAdapter,
    RssAdapter,
    UsgsAdapter,
    WhoAdapter,
)

_EVENT_WORDS = (
    "news", "latest", "today", "yesterday", "this week", "breaking", "update",
    "happening", "event", "attack", "protest", "war", "conflict", "election",
    "flood", "earthquake", "storm", "fire", "outbreak", "crisis", "strike",
)


def _freshness_boost(published: str | None, urgent: bool = False) -> float:
    if not published:
        return 0.0
    try:
        from datetime import datetime, timezone
        from ..freshness import _parse_published

        parsed = _parse_published(published)
        if parsed is None:
            return 0.0
        age = max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds() / 86400)
        scale = 1.5 if urgent else 1.0
        if age <= 1:
            return 0.20 * scale
        if age <= 7:
            return 0.15 * scale
        if age <= 30:
            return 0.10 * scale
        if age <= 180:
            return 0.04 * scale
        if age <= 365:
            return 0.0
        return -0.05
    except Exception:
        return 0.0


class FinalSearch:
    """Final search = standard web search + specialised source adapters."""

    def __init__(self, wigolo: WigoloClient) -> None:
        self.wigolo = wigolo
        self.web = WebSearchRouter(wigolo)
        self.adapters: list[Adapter] = [
            GdeltAdapter(),
            UsgsAdapter(),
            EmscAdapter(),
            GdacsAdapter(),
            NwsAdapter(),
            CisaKevAdapter(),
            NvdAdapter(),
            OpenAlexAdapter(),
            GleifAdapter(),
            WhoAdapter(),
            CdcAdapter(),
            RssAdapter(),
        ]

    async def search(
        self,
        query: str,
        max_results: int,
        depth: str,
        country: str,
        exclude_domains: list[str] | None = None,
        sources: list[str] | None = None,
    ) -> dict[str, Any]:
        ctx = QueryContext(query=query, days=settings.source_days)
        hints = {s.strip().lower() for s in sources or [] if s.strip()}
        allowed = {s for s in hints if s not in {"web", "realtime"}} or None
        include_realtime = allowed is None or "realtime" in hints
        selected = [
            a
            for a in self.adapters
            if a.enabled
            and a.should_run(ctx)
            and (allowed is None or a.meta.id in allowed)
        ]

        tasks: list[asyncio.Future | Any] = [
            self._standard(query, max_results, depth, country, exclude_domains or [])
        ]
        tasks.extend(self._run_adapter(adapter, ctx, max_results) for adapter in selected)
        results = await asyncio.gather(*tasks, return_exceptions=True)

        standard: dict[str, Any] = results[0] if isinstance(results[0], dict) else {}
        hits: list[SearchHit] = [self._web_hit(item, ctx) for item in standard.get("results") or []]
        origins: dict[str, int] = {"web": len(hits)}
        errors: dict[str, str] = dict(standard.get("provider_errors") or {})
        engines: list[str] = standard.get("engines_used") or []

        for adapter, result in zip(selected, results[1:]):
            if isinstance(result, Exception):
                errors[adapter.meta.id] = str(result)[:200]
                continue
            adapter_hits = result or []
            origins[adapter.meta.id] = len(adapter_hits)
            hits.extend(adapter_hits)

        if include_realtime:
            recent = hub.recent(ctx, max_results)
            if recent:
                origins["realtime"] = len(recent)
                hits.extend(recent)

        merged: dict[str, SearchHit] = {}
        for hit in hits:
            if not hit.url:
                continue
            key = canonical_url(hit.url)
            current = merged.get(key)
            if current is None or hit.score > current.score:
                merged[key] = hit

        merged = self._relevance_filter(merged, query)

        # Query rewrite fallback: providers can return dictionary/retail junk
        # for long unquoted queries. Retry with short quoted core phrases.
        if len(merged) < 2:
            fallbacks = list(self._fallback_queries(query))
            fallback_results = await asyncio.gather(
                *(
                    self._standard(fallback, max_results, depth, country, exclude_domains or [])
                    for fallback in fallbacks
                ),
                return_exceptions=True,
            )
            for fallback, standard_fallback in zip(fallbacks, fallback_results):
                if not isinstance(standard_fallback, dict) or not standard_fallback:
                    continue
                fallback_hits = [
                    self._web_hit(item, ctx)
                    for item in standard_fallback.get("results") or []
                ]
                fallback_map = {
                    canonical_url(hit.url): hit for hit in fallback_hits if hit.url
                }
                fallback_filtered = self._relevance_filter(fallback_map, fallback)
                if len(fallback_filtered) >= 2:
                    merged = fallback_filtered
                    origins = {"web": len(fallback_filtered)}
                    engines = standard_fallback.get("engines_used") or engines
                    break

        urgent = any(word in query.lower() for word in _EVENT_WORDS) or any(
            word in query.lower() for word in ("current", "recent", "now", "tonight")
        )
        ordered = sorted(
            merged.values(),
            key=lambda hit: (
                hit.score + _freshness_boost(hit.published, urgent),
                hit.published or "",
            ),
            reverse=True,
        )
        limit = max(max_results * 3, max_results)
        return {
            "results": [hit.as_result() for hit in ordered[:limit]],
            "origins": origins,
            "errors": errors,
            "engines_used": engines,
            "web_providers": engines,
        }

    def _relevance_filter(self, hits: dict[str, SearchHit], query: str) -> dict[str, SearchHit]:
        query_tokens = tokens(query)
        threshold = 2 if len(query_tokens) >= 2 else 1
        filtered: dict[str, SearchHit] = {}
        allow = {"usgs", "emsc", "gdacs", "nws", "who", "cdc", "cisa_kev", "nvd", "gleif", "openalex", "rss"}
        for key, hit in hits.items():
            combined_hits = len(tokens(f"{hit.title} {hit.snippet}") & query_tokens)
            title_hits = overlap(hit.title, query_tokens)
            if hit.origin in allow or combined_hits >= threshold or (len(query_tokens) == 1 and title_hits >= 1) or not hit.snippet:
                filtered[key] = hit
        if not filtered and hits:
            with_overlap = [
                h for h in hits.values()
                if h.url and len(tokens(f"{h.title} {h.snippet}") & query_tokens) >= 1
            ]
            top = sorted(with_overlap, key=lambda h: h.score, reverse=True)[:3]
            return {canonical_url(h.url): h for h in top if h.url}
        return filtered

    def _fallback_queries(self, query: str) -> list[str]:
        lowered = query.lower()
        if '"' in lowered:
            return []
        words = [w for w in re.findall(r"[a-zA-Z0-9+#.]+", lowered)]
        generic = {
            "best", "top", "latest", "new", "review", "reviews", "comparison",
            "compare", "guide", "list", "market", "provide", "give", "find",
            "show", "tell", "please", "today", "2024", "2025", "2026", "in",
            "the", "for", "and", "of", "to", "me", "about", "what", "which",
        }
        content = [w for w in words if w not in generic and len(w) > 1]
        if len(content) < 2:
            return []
        out: list[str] = []
        # Prefer known compound concepts.
        joined = set(content)
        if {"ai", "coding", "tools"} <= joined:
            out.append('"AI coding tools"')
        if {"ai", "coding", "assistant"} <= joined:
            out.append('"AI coding assistant"')
        if {"github", "copilot"} <= joined:
            out.append('"GitHub Copilot"')
        # Quote the strongest adjacent 2-3 word windows.
        for size in (3, 2):
            for start in range(0, max(0, len(content) - size + 1)):
                phrase = " ".join(content[start : start + size])
                if len(phrase) >= 5:
                    out.append(f'"{phrase}"')
        seen: set[str] = set()
        unique: list[str] = []
        for item in out:
            if item not in seen:
                seen.add(item)
                unique.append(item)
        return unique[:4]

    async def _standard(
        self,
        query: str,
        max_results: int,
        depth: str,
        country: str,
        exclude_domains: list[str],
    ) -> dict[str, Any] | None:
        return await self.web.search(
            query,
            max_results=max_results,
            depth=depth,
            country=country,
            exclude_domains=exclude_domains,
        )

    async def _run_adapter(self, adapter: Adapter, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            return await adapter.search(ctx, limit)
        except Exception as exc:  # noqa: BLE001 - one source must not break the run
            raise RuntimeError(f"{adapter.meta.id}: {exc}") from exc

    def _web_hit(self, item: dict[str, Any], ctx: QueryContext) -> SearchHit:
        try:
            relevance = float(item.get("relevance_score") or 0.6)
        except (TypeError, ValueError):
            relevance = 0.6
        return SearchHit(
            url=str(item.get("url") or ""),
            title=str(item.get("title") or ""),
            snippet=str(item.get("snippet") or ""),
            source=f"Web search ({item.get('provider') or 'web'})",
            origin="web",
            kind="web",
            published=str(item.get("published_date") or "") or None,
            score=max(0.55, min(0.85, relevance)),
            raw=item,
        )


def eventish(query: str) -> bool:
    lowered = query.lower()
    return any(word in lowered for word in _EVENT_WORDS)
