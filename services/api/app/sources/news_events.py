from __future__ import annotations

from typing import Any

import feedparser

from ..config import settings
from .base import Adapter, QueryContext, SearchHit, SourceMeta, get_json, get_text, iso, overlap

_DISASTER = (
    "earthquake", "quake", "seismic", "tsunami", "flood", "cyclone", "hurricane",
    "typhoon", "wildfire", "fire", "volcano", "eruption", "disaster", "storm",
)
_WEATHER = ("weather", "storm", "flood", "rain", "snow", "heat", "cold", "wind", "alert", "warning")
_CYBER = ("cve", "vulnerability", "exploit", "malware", "ransomware", "cyber", "breach", "patch")
_RESEARCH = ("paper", "study", "research", "journal", "literature", "academic", "arxiv", "doi")
_COMPANY = ("company", "corporation", "lei", "who owns", "subsidiary", "parent company", "registry")
_HEALTH = ("outbreak", "disease", "epidemic", "pandemic", "health", "virus", "cholera", "measles", "flu", "covid", "ebola", "mpox")


class GdeltAdapter:
    meta = SourceMeta(
        id="gdelt",
        name="GDELT DOC 2.0",
        homepage="https://www.gdeltproject.org/",
        license="Open data (GDELT terms)",
        terms="https://www.gdeltproject.org/about.html",
        attribution="GDELT Project",
    )

    @property
    def enabled(self) -> bool:
        return settings.gdelt_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return True

    def _query(self, ctx: QueryContext) -> str:
        query = " ".join(ctx.query.split())
        return query[:512]

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        attempts = [self._query(ctx)]
        if ctx.tokens:
            attempts.append(" OR ".join(f'"{token}"' for token in sorted(ctx.tokens)[:8]))
        for query in attempts:
            try:
                data = await get_json(
                    "https://api.gdeltproject.org/api/v2/doc/doc",
                    {
                        "query": query,
                        "mode": "artlist",
                        "format": "json",
                        "maxrecords": min(max(limit, 1), 50),
                        "timespan": f"{max(ctx.days, 1)}d",
                        "sort": "hybridrel",
                    },
                )
            except Exception:  # noqa: BLE001 - a source failure must not break the run
                continue
            articles = (data or {}).get("articles") or []
            hits = [self._hit(article) for article in articles if article.get("url")]
            if hits:
                return hits
        return []

    def _hit(self, article: dict[str, Any]) -> SearchHit:
        domain = str(article.get("domain") or "")
        country = str(article.get("sourcecountry") or "") or None
        language = str(article.get("language") or "") or None
        published = iso(str(article.get("seendate") or ""))
        snippet = " | ".join(part for part in (domain, country, language) if part)
        return SearchHit(
            url=str(article.get("url")),
            title=str(article.get("title") or domain or "GDELT article"),
            snippet=snippet,
            source=self.meta.name,
            origin=self.meta.id,
            kind="news",
            published=published,
            country=country,
            language=language,
            score=0.72,
            raw=article,
        )


class UsgsAdapter:
    meta = SourceMeta(
        id="usgs",
        name="USGS Earthquake Hazards",
        homepage="https://earthquake.usgs.gov/",
        license="Public domain (US Government)",
        terms="https://www.usgs.gov/information-policies-and-instructions",
        attribution="U.S. Geological Survey",
    )

    @property
    def enabled(self) -> bool:
        return settings.usgs_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_DISASTER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_day.geojson")
        except Exception:  # noqa: BLE001
            return []
        features = (data or {}).get("features") or []
        hits: list[SearchHit] = []
        for feature in features:
            props = feature.get("properties") or {}
            place = str(props.get("place") or "")
            title = str(props.get("title") or place)
            if ctx.tokens and overlap(place + " " + title, ctx.tokens) == 0 and not ctx.has(*_DISASTER):
                continue
            magnitude = float(props.get("mag") or 0.0)
            published = None
            if props.get("time"):
                from datetime import datetime, timezone

                published = datetime.fromtimestamp(int(props["time"]) / 1000, tz=timezone.utc).isoformat()
            hits.append(
                SearchHit(
                    url=str(props.get("url") or "https://earthquake.usgs.gov/earthquakes/map/"),
                    title=title,
                    snippet=f"Magnitude {magnitude} — {place}",
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="sensor",
                    published=published,
                    country=place.split(",")[-1].strip() or None,
                    score=min(0.95, 0.55 + magnitude / 20),
                    raw=props,
                )
            )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:limit]


class GdacsAdapter:
    meta = SourceMeta(
        id="gdacs",
        name="GDACS",
        homepage="https://www.gdacs.org/",
        license="Open data (GDACS)",
        terms="https://www.gdacs.org/About/terms.aspx",
        attribution="Global Disaster Alert and Coordination System",
    )

    @property
    def enabled(self) -> bool:
        return settings.gdacs_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_DISASTER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            raw = await get_text("https://www.gdacs.org/xml/rss.xml")
        except Exception:  # noqa: BLE001
            return []
        feed = feedparser.parse(raw)
        hits: list[SearchHit] = []
        for entry in feed.entries:
            title = str(entry.get("title") or "")
            summary = str(entry.get("summary") or "")
            if ctx.tokens and overlap(title + " " + summary, ctx.tokens) == 0:
                continue
            hits.append(
                SearchHit(
                    url=str(entry.get("link") or self.meta.homepage),
                    title=title,
                    snippet=summary[:300],
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="event",
                    published=iso(str(entry.get("published") or "")),
                    country=str(entry.get("gdacs_country") or "") or None,
                    score=0.8,
                    raw={"eventtype": entry.get("gdacs_eventtype"), "alertlevel": entry.get("gdacs_alertlevel")},
                )
            )
        return hits[:limit]


class NwsAdapter:
    meta = SourceMeta(
        id="nws",
        name="US National Weather Service",
        homepage="https://www.weather.gov/",
        license="Public domain (US Government)",
        terms="https://www.weather.gov/disclaimer",
        attribution="NOAA / National Weather Service",
    )

    @property
    def enabled(self) -> bool:
        return settings.nws_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_WEATHER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json(
                "https://api.weather.gov/alerts/active",
                headers={"Accept": "application/geo+json"},
            )
        except Exception:  # noqa: BLE001
            return []
        features = (data or {}).get("features") or []
        hits: list[SearchHit] = []
        for feature in features:
            props = feature.get("properties") or {}
            text = " ".join(
                str(props.get(key) or "")
                for key in ("headline", "areaDesc", "event", "description")
            )
            if ctx.tokens and overlap(text, ctx.tokens) == 0:
                continue
            headline = str(props.get("headline") or props.get("event") or "Weather alert")
            hits.append(
                SearchHit(
                    url=str(props.get("@id") or self.meta.homepage),
                    title=headline,
                    snippet=str(props.get("areaDesc") or "")[:300],
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="alert",
                    published=iso(str(props.get("effective") or "")),
                    country="United States",
                    score=0.78,
                    raw={"severity": props.get("severity"), "event": props.get("event")},
                )
            )
        return hits[:limit]


class CisaKevAdapter:
    meta = SourceMeta(
        id="cisa_kev",
        name="CISA Known Exploited Vulnerabilities",
        homepage="https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
        license="Public domain (US Government)",
        terms="https://www.cisa.gov/privacy-policy",
        attribution="Cybersecurity and Infrastructure Security Agency",
    )

    @property
    def enabled(self) -> bool:
        return settings.cisa_kev_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_CYBER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json(
                "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
            )
        except Exception:  # noqa: BLE001
            return []
        vulnerabilities = (data or {}).get("vulnerabilities") or []
        hits: list[SearchHit] = []
        for item in vulnerabilities:
            text = " ".join(
                str(item.get(key) or "")
                for key in ("cveID", "vulnerabilityName", "shortDescription", "vendorProject", "product")
            )
            if ctx.tokens and overlap(text, ctx.tokens) == 0:
                continue
            cve = str(item.get("cveID") or "")
            hits.append(
                SearchHit(
                    url=f"https://nvd.nist.gov/vuln/detail/{cve}" if cve else self.meta.homepage,
                    title=f"{cve}: {item.get('vulnerabilityName') or 'Known exploited vulnerability'}",
                    snippet=str(item.get("shortDescription") or "")[:300],
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="cyber",
                    published=iso(str(item.get("dateAdded") or "")),
                    score=0.85,
                    raw=item,
                )
            )
        return hits[:limit]


class NvdAdapter:
    meta = SourceMeta(
        id="nvd",
        name="NIST National Vulnerability Database",
        homepage="https://nvd.nist.gov/",
        license="Public domain (US Government)",
        terms="https://www.nist.gov/nvd-terms-use",
        attribution="NIST",
    )

    @property
    def enabled(self) -> bool:
        return settings.nvd_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_CYBER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        keyword = " ".join(sorted(ctx.tokens)[:6]) or ctx.query
        headers = {"apiKey": settings.nvd_api_key} if settings.nvd_api_key else None
        try:
            data = await get_json(
                "https://services.nvd.nist.gov/rest/json/cves/2.0",
                {"keywordSearch": keyword, "resultsPerPage": min(max(limit, 1), 20)},
                headers=headers,
            )
        except Exception:  # noqa: BLE001
            return []
        hits: list[SearchHit] = []
        for item in (data or {}).get("vulnerabilities") or []:
            cve = item.get("cve") or {}
            cve_id = str(cve.get("id") or "")
            descriptions = cve.get("descriptions") or []
            description = next((d.get("value") for d in descriptions if d.get("lang") == "en"), "")
            hits.append(
                SearchHit(
                    url=f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                    title=f"{cve_id}: {str(description)[:120]}",
                    snippet=str(description or "")[:300],
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="cyber",
                    published=iso(str(cve.get("published") or "")),
                    score=0.8,
                    raw={"id": cve_id},
                )
            )
        return hits[:limit]


class OpenAlexAdapter:
    meta = SourceMeta(
        id="openalex",
        name="OpenAlex",
        homepage="https://openalex.org/",
        license="CC0 1.0",
        terms="https://docs.openalex.org/",
        attribution="OpenAlex",
    )

    @property
    def enabled(self) -> bool:
        return settings.openalex_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_RESEARCH)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json(
                "https://api.openalex.org/works",
                {"search": ctx.query[:300], "per-page": min(max(limit, 1), 25)},
            )
        except Exception:  # noqa: BLE001
            return []
        hits: list[SearchHit] = []
        for work in (data or {}).get("results") or []:
            title = str(work.get("title") or work.get("display_name") or "")
            doi = str(work.get("doi") or "")
            url = doi if doi.startswith("http") else f"https://openalex.org/{work.get('id', '').rsplit('/', 1)[-1]}"
            hits.append(
                SearchHit(
                    url=url,
                    title=title or "OpenAlex work",
                    snippet=str(work.get("publication_year") or ""),
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="research",
                    published=iso(str(work.get("publication_date") or "")),
                    language=str(work.get("language") or "") or None,
                    score=0.7,
                    raw={"cited_by_count": work.get("cited_by_count")},
                )
            )
        return hits[:limit]


class GleifAdapter:
    meta = SourceMeta(
        id="gleif",
        name="GLEIF LEI Records",
        homepage="https://www.gleif.org/",
        license="CC0 1.0",
        terms="https://www.gleif.org/en/about/terms-of-use",
        attribution="GLEIF",
    )

    @property
    def enabled(self) -> bool:
        return settings.gleif_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_COMPANY)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json(
                "https://api.gleif.org/api/v1/lei-records",
                {"filter[fulltext]": ctx.query[:200], "page[size]": min(max(limit, 1), 20)},
            )
        except Exception:  # noqa: BLE001
            return []
        hits: list[SearchHit] = []
        for record in (data or {}).get("data") or []:
            attributes = record.get("attributes") or {}
            entity = attributes.get("entity") or {}
            legal_name = str((entity.get("legalName") or {}).get("name") or "")
            lei = str(attributes.get("lei") or record.get("id") or "")
            hits.append(
                SearchHit(
                    url=f"https://search.gleif.org/#/record/{lei}" if lei else self.meta.homepage,
                    title=f"{legal_name} ({lei})" if lei else legal_name,
                    snippet=str((entity.get("legalAddress") or {}).get("country") or ""),
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="registry",
                    country=str((entity.get("legalAddress") or {}).get("country") or "") or None,
                    score=0.75,
                    raw={"lei": lei, "status": attributes.get("registration", {}).get("status")},
                )
            )
        return hits[:limit]


class EmscAdapter:
    meta = SourceMeta(
        id="emsc",
        name="EMSC Seismic Portal",
        homepage="https://www.seismicportal.eu/",
        license="Open data (EMSC)",
        terms="https://www.seismicportal.eu/",
        attribution="European-Mediterranean Seismological Centre",
    )

    @property
    def enabled(self) -> bool:
        return settings.emsc_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_DISASTER)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        try:
            data = await get_json(
                "https://www.seismicportal.eu/fdsnws/event/1/query",
                {"format": "json", "limit": min(max(limit, 1), 50), "orderby": "time"},
            )
        except Exception:  # noqa: BLE001
            return []
        hits: list[SearchHit] = []
        for feature in (data or {}).get("features") or []:
            props = feature.get("properties") or {}
            place = str(props.get("flynn_region") or "")
            if ctx.tokens and overlap(place, ctx.tokens) == 0:
                continue
            magnitude = float(props.get("mag") or 0.0)
            unid = str(props.get("unid") or "")
            hits.append(
                SearchHit(
                    url=f"https://www.seismicportal.eu/eventdetails.html?unid={unid}" if unid else self.meta.homepage,
                    title=f"M{magnitude:.1f} — {place}",
                    snippet=f"Magnitude {magnitude} — {place}",
                    source=self.meta.name,
                    origin=self.meta.id,
                    kind="sensor",
                    published=iso(str(props.get("time") or "")),
                    country=place.split(",")[-1].strip() or None,
                    score=min(0.95, 0.55 + magnitude / 20),
                    raw=props,
                )
            )
        return hits[:limit]


class WhoAdapter:
    meta = SourceMeta(
        id="who",
        name="WHO News",
        homepage="https://www.who.int/",
        license="CC BY-NC-SA 3.0 IGO (WHO content)",
        terms="https://www.who.int/about/policies/publishing/copyright",
        attribution="World Health Organization",
    )

    @property
    def enabled(self) -> bool:
        return settings.who_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_HEALTH)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        return await _rss_search(
            ctx,
            "https://www.who.int/rss-feeds/news-english.xml",
            self.meta,
            limit,
            kind="health",
        )


class CdcAdapter:
    meta = SourceMeta(
        id="cdc",
        name="US CDC News",
        homepage="https://www.cdc.gov/",
        license="Public domain (US Government)",
        terms="https://www.cdc.gov/other/policies.html",
        attribution="Centers for Disease Control and Prevention",
    )

    @property
    def enabled(self) -> bool:
        return settings.wis_who_enabled

    def should_run(self, ctx: QueryContext) -> bool:
        return ctx.has(*_HEALTH)

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        return await _rss_search(
            ctx,
            "https://tools.cdc.gov/api/v2/resources/media/132608.rss",
            self.meta,
            limit,
            kind="health",
        )


class RssAdapter:
    """Generic RSS/Atom adapter for curated local/regional feeds."""

    meta = SourceMeta(
        id="rss",
        name="Curated RSS/Atom feeds",
        homepage="",
        license="Per feed",
        terms="Per feed",
        attribution="Feed publishers",
    )

    @property
    def enabled(self) -> bool:
        return bool(settings.wis_rss_feeds.strip())

    def should_run(self, ctx: QueryContext) -> bool:
        return True

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]:
        hits: list[SearchHit] = []
        for url in settings.wis_rss_feeds.split(","):
            url = url.strip()
            if not url:
                continue
            meta = SourceMeta(
                id="rss",
                name=url.split("/")[2] if "://" in url else url,
                homepage=url,
                license="Per feed",
                terms="Per feed",
                attribution=url,
            )
            hits.extend(await _rss_search(ctx, url, meta, limit, kind="rss"))
        return hits[:limit]


async def _rss_search(ctx: QueryContext, url: str, meta: SourceMeta, limit: int, kind: str) -> list[SearchHit]:
    try:
        raw = await get_text(url)
    except Exception:  # noqa: BLE001
        return []
    feed = feedparser.parse(raw)
    hits: list[SearchHit] = []
    for entry in feed.entries:
        title = str(entry.get("title") or "")
        summary = str(entry.get("summary") or entry.get("description") or "")
        text = title + " " + summary
        if ctx.tokens and overlap(text, ctx.tokens) == 0:
            continue
        hits.append(
            SearchHit(
                url=str(entry.get("link") or meta.homepage),
                title=title or meta.name,
                snippet=summary[:300],
                source=meta.name,
                origin=meta.id,
                kind=kind,
                published=iso(str(entry.get("published") or entry.get("updated") or "")),
                score=0.7,
                raw={"feed": url},
            )
        )
    return hits[:limit]
