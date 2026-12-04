from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

FRESH = "fresh"
AGING = "aging"
STALE = "stale"
UNKNOWN = "unknown"


@dataclass(slots=True)
class Freshness:
    status: str
    published: str | None
    age_days: float | None
    fresh_within_days: int
    stale_after_days: int

    def as_dict(self) -> dict[str, str | float | int | None]:
        return {
            "status": self.status,
            "published": self.published,
            "age_days": self.age_days,
            "fresh_within_days": self.fresh_within_days,
            "stale_after_days": self.stale_after_days,
        }


def assess(
    published: str | None,
    now: datetime | None = None,
    fresh_within_days: int = 7,
    stale_after_days: int = 90,
) -> Freshness:
    now = now or datetime.now(timezone.utc)
    if fresh_within_days < 0:
        fresh_within_days = 0
    if stale_after_days < fresh_within_days:
        stale_after_days = fresh_within_days
    parsed = _parse_published(published) if published else None
    if parsed is None:
        return Freshness(UNKNOWN, published, None, fresh_within_days, stale_after_days)
    published_dt = parsed
    iso_value = published_dt.isoformat()
    age_days = (now - published_dt).total_seconds() / 86400.0
    if age_days < 0:
        age_days = 0.0
    if age_days <= fresh_within_days:
        status = FRESH
    elif age_days >= stale_after_days:
        status = STALE
    else:
        status = AGING
    return Freshness(status, iso_value, round(age_days, 2), fresh_within_days, stale_after_days)


def _parse_published(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    candidate = text.replace("Z", "+00:00")
    parsed: datetime | None = None
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%d %b %Y", "%B %d, %Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
