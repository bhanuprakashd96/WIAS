from __future__ import annotations

from typing import Any

import httpx

from .config import settings
from .url_safety import assert_public_http_url

_CACHE: dict[str, dict[str, Any] | None] = {}


async def geocode_place(query: str, limit: int = 1) -> dict[str, Any] | None:
    key = query.strip().lower()
    if not key:
        return None
    if key in _CACHE:
        return _CACHE[key]
    base = (settings.nominatim_url or "https://nominatim.openstreetmap.org").rstrip("/")
    url = f"{base}/search"
    assert_public_http_url(url)
    params = {"q": query[:300], "format": "jsonv2", "limit": max(1, min(limit, 5)), "addressdetails": 1}
    headers = {"User-Agent": settings.source_user_agent or "WorldWebIntelligenceSystem/0.1", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=15.0) as client:
            resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        _CACHE[key] = None
        return None
    if not isinstance(data, list) or not data:
        _CACHE[key] = None
        return None
    item = data[0]
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        _CACHE[key] = None
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        _CACHE[key] = None
        return None
    result = {
        "label": str(item.get("display_name") or query),
        "name": str(item.get("name") or query),
        "lat": lat,
        "lng": lon,
        "lon": lon,
        "value": 1,
        "source": "OpenStreetMap Nominatim",
        "license": "ODbL",
        "osm_type": item.get("osm_type"),
        "osm_id": item.get("osm_id"),
        "boundingbox": item.get("boundingbox"),
    }
    _CACHE[key] = result
    return result
