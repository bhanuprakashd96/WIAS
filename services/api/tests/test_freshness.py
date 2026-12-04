from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.freshness import AGING, FRESH, STALE, UNKNOWN, assess

NOW = datetime(2026, 11, 27, tzinfo=timezone.utc)


def test_fresh():
    f = assess("2026-11-25", NOW, fresh_within_days=7, stale_after_days=90)
    assert f.status == FRESH and f.age_days == 2.0 and f.published == "2026-11-25T00:00:00+00:00"


def test_aging():
    assert assess("2026-10-01", NOW, 7, 90).status == AGING


def test_stale():
    assert assess("2025-01-01", NOW, 7, 90).status == STALE
    assert assess("20251125", NOW, 7, 90).status == STALE


def test_unknown():
    assert assess(None, NOW).status == UNKNOWN
    assert assess("", NOW).status == UNKNOWN
    assert assess("not a date", NOW).status == UNKNOWN
    assert assess("garbage", NOW).age_days is None


def test_future_is_fresh_zero_age():
    f = assess("2026-12-30", NOW, 7, 90)
    assert f.status == FRESH and f.age_days == 0.0


def test_thresholds_clamped():
    f = assess("2026-11-20", NOW, fresh_within_days=-5, stale_after_days=-1)
    assert f.fresh_within_days == 0 and f.stale_after_days == 0


def test_naive_datetime_treated_as_utc_not_local():
    f = assess("2026-11-25T00:00:00", NOW, 7, 90)
    assert f.published == "2026-11-25T00:00:00+00:00" and f.age_days == 2.0


def test_zulu_suffix():
    f = assess("2026-11-25T00:00:00Z", NOW, 7, 90)
    assert f.age_days == 2.0


def test_as_dict():
    d = assess("2026-11-25", NOW, 7, 90).as_dict()
    assert d["status"] == FRESH and "age_days" in d
