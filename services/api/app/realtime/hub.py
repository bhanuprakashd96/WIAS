from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .. import db
from ..config import settings
from ..sources.base import Adapter, QueryContext, SearchHit, canonical_url, overlap
from ..sources.news_events import (
    CdcAdapter,
    EmscAdapter,
    GdacsAdapter,
    GdeltAdapter,
    NwsAdapter,
    RssAdapter,
    UsgsAdapter,
    WhoAdapter,
)

logger = logging.getLogger("wis.realtime")

_GLOBAL_QUERY = (
    "breaking OR crisis OR conflict OR protest OR earthquake OR flood OR "
    "outbreak OR wildfire OR election OR sanctions"
)


@dataclass(slots=True)
class PollSpec:
    adapter: Adapter
    interval_seconds: int
    limit: int
    query: str = _GLOBAL_QUERY


class RealtimeHub:
    """Continuous polling of open feeds into a deduplicated intelligence store."""

    def __init__(self) -> None:
        self._tasks: list[asyncio.Task] = []
        self._running = False
        self.specs = [
            PollSpec(GdeltAdapter(), settings.wis_realtime_gdelt_seconds, 40),
            PollSpec(UsgsAdapter(), settings.wis_realtime_usgs_seconds, 30, ""),
            PollSpec(EmscAdapter(), settings.wis_realtime_emsc_seconds, 30, ""),
            PollSpec(GdacsAdapter(), settings.wis_realtime_gdacs_seconds, 30, ""),
            PollSpec(NwsAdapter(), settings.wis_realtime_nws_seconds, 30, ""),
            PollSpec(WhoAdapter(), settings.wis_realtime_rss_seconds, 20, ""),
            PollSpec(CdcAdapter(), settings.wis_realtime_rss_seconds, 20, ""),
            PollSpec(RssAdapter(), settings.wis_realtime_rss_seconds, 20, ""),
        ]

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running or not settings.wis_realtime_enabled:
            return
        self._running = True
        for spec in self.specs:
            if not spec.adapter.enabled:
                continue
            self._tasks.append(asyncio.create_task(self._loop(spec), name=f"wis-rt-{spec.adapter.meta.id}"))
        logger.info("realtime hub started with %d pollers", len(self._tasks))

    async def stop(self) -> None:
        self._running = False
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _loop(self, spec: PollSpec) -> None:
        interval = max(int(spec.interval_seconds), 30)
        await asyncio.sleep(2)
        while True:
            try:
                await self._poll(spec)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("poll %s failed: %s", spec.adapter.meta.id, exc)
            await asyncio.sleep(interval)

    async def _poll(self, spec: PollSpec) -> None:
        ctx = QueryContext(query=spec.query, days=1, tokens=set())
        hits = await spec.adapter.search(ctx, spec.limit)
        stored = 0
        for hit in hits:
            if not hit.url:
                continue
            event_id = hashlib.sha1(f"{hit.origin}|{canonical_url(hit.url)}".encode()).hexdigest()
            db.upsert_intel_event(
                {
                    "id": event_id,
                    "source": hit.source,
                    "origin": hit.origin,
                    "kind": hit.kind,
                    "title": hit.title,
                    "url": hit.url,
                    "summary": hit.snippet,
                    "published": hit.published,
                    "country": hit.country,
                    "language": hit.language,
                    "payload": hit.raw,
                }
            )
            stored += 1
        if stored:
            logger.info("poll %s stored %d events", spec.adapter.meta.id, stored)

    def recent(self, ctx: QueryContext, limit: int = 40) -> list[SearchHit]:
        if not settings.wis_realtime_enabled:
            return []
        since = (
            datetime.now(timezone.utc) - timedelta(minutes=settings.wis_realtime_max_age_minutes)
        ).isoformat()
        rows = db.recent_intel_events(since, limit=1000)
        buckets: dict[str, list[SearchHit]] = {}
        seen_titles: set[str] = set()
        for row in rows:
            if ctx.tokens and overlap(f"{row['title']} {row['summary']}", ctx.tokens) == 0:
                if not (ctx.country and row.get("country") and ctx.country.lower() in row["country"].lower()):
                    continue
            title_key = " ".join(str(row.get("title") or "").lower().split())[:140]
            if title_key and title_key in seen_titles:
                continue
            seen_titles.add(title_key)
            hit = SearchHit(
                url=row["url"],
                title=row["title"],
                snippet=row["summary"],
                source=row["source"],
                origin="realtime",
                kind=row["kind"],
                published=row.get("published"),
                country=row.get("country"),
                language=row.get("language"),
                score=self._recency_score(row["last_seen"], row["kind"], row["seen_count"]),
                raw={
                    "first_seen": row["first_seen"],
                    "seen_count": row["seen_count"],
                    "realtime_origin": row["origin"],
                },
            )
            buckets.setdefault(str(row.get("origin") or "web"), []).append(hit)

        for bucket in buckets.values():
            bucket.sort(key=lambda item: item.score, reverse=True)

        # One event per origin per pass keeps the feed mixed instead of
        # letting the noisiest sensor dominate the rail.
        ordered: list[SearchHit] = []
        while len(ordered) < limit and any(buckets.values()):
            for key in sorted(
                buckets,
                key=lambda name: buckets[name][0].score if buckets[name] else 0,
                reverse=True,
            ):
                if not buckets[key]:
                    continue
                ordered.append(buckets[key].pop(0))
                if len(ordered) >= limit:
                    break
        return ordered

    def status(self) -> dict:
        return {
            "running": self._running,
            "pollers": [spec.adapter.meta.id for spec in self.specs if spec.adapter.enabled],
            "events": db.intel_event_count(),
        }

    def _recency_score(self, last_seen: str, kind: str, seen_count: int) -> float:
        try:
            seen = datetime.fromisoformat(last_seen)
        except ValueError:
            seen = datetime.now(timezone.utc)
        age_minutes = max((datetime.now(timezone.utc) - seen).total_seconds() / 60, 0)
        base = 0.9 if age_minutes < 60 else 0.8 if age_minutes < 360 else 0.7 if age_minutes < 1440 else 0.55
        if kind in {"sensor", "alert", "event"}:
            base += 0.05
        if seen_count and seen_count > 1:
            base += 0.03
        return min(base, 0.97)


hub = RealtimeHub()
