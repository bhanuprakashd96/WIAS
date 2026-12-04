from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import quote_plus, unquote, urlparse

from ..browser_runner import browser_use_python
from ..config import settings
from ..sources.base import canonical_url
from ..wigolo_client import WigoloClient

logger = logging.getLogger("wis.websearch")


@dataclass(slots=True)
class WebHit:
    url: str
    title: str
    snippet: str = ""
    provider: str = ""
    score: float = 0.6


def _blocked(url: str, exclude_domains: list[str]) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in exclude_domains)


class WebProvider(Protocol):
    id: str

    @property
    def enabled(self) -> bool: ...

    async def search(
        self,
        query: str,
        max_results: int,
        country: str,
        exclude_domains: list[str],
    ) -> list[WebHit]: ...


class WigoloProvider:
    id = "wigolo"

    def __init__(self, client: WigoloClient) -> None:
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.client.enabled

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        result = await self.client.search(
            query,
            max_results=max_results,
            country=country,
            exclude_domains=exclude_domains,
        )
        if not result:
            return []
        hits: list[WebHit] = []
        for item in result.get("results") or []:
            url = str(item.get("url") or "")
            if not url or _blocked(url, exclude_domains):
                continue
            hits.append(
                WebHit(
                    url=url,
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("snippet") or ""),
                    provider=self.id,
                    score=float(item.get("relevance_score") or 0.65),
                )
            )
        return hits[:max_results]


class DuckDuckGoProvider:
    id = "ddgs"

    @property
    def enabled(self) -> bool:
        return "ddgs" in _configured_providers()

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        try:
            from ddgs import DDGS
        except ImportError:
            return []

        region = settings.wis_ddgs_region or None

        def run(use_region: bool, backend: str = "auto") -> list[dict]:
            kwargs = {
                "max_results": min(max_results * 2, 30),
                "safesearch": settings.wis_ddgs_safesearch,
                "timeout": min(float(settings.wis_web_search_timeout), 10.0),
                "backend": backend,
            }
            if use_region and region:
                kwargs["region"] = region
            try:
                return DDGS().text(query, **kwargs) or []
            except Exception:  # noqa: BLE001
                return []

        raw = await asyncio.to_thread(run, True, "yahoo,wikipedia")
        if not raw:
            raw = await asyncio.to_thread(run, False, "yahoo")
        hits: list[WebHit] = []
        for item in raw:
            url = str(item.get("href") or item.get("url") or "")
            if not url or _blocked(url, exclude_domains):
                continue
            hits.append(
                WebHit(
                    url=url,
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("body") or item.get("snippet") or ""),
                    provider=self.id,
                    score=0.62,
                )
            )
        return hits[:max_results]


class SearxngProvider:
    id = "searxng"

    @property
    def enabled(self) -> bool:
        return bool(settings.wis_searxng_url and "searxng" in _configured_providers())

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        import httpx

        url = settings.wis_searxng_url.rstrip("/") + "/search"
        try:
            async with httpx.AsyncClient(timeout=settings.wis_web_search_timeout, headers={"User-Agent": settings.source_user_agent}) as client:
                response = await client.get(
                    url,
                    params={
                        "q": query,
                        "format": "json",
                        "language": settings.search_country,
                        "safesearch": 1,
                        "pageno": 1,
                    },
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:  # noqa: BLE001
            logger.info("searxng failed: %s", exc)
            return []
        hits: list[WebHit] = []
        for item in data.get("results") or []:
            link = str(item.get("url") or "")
            if not link or _blocked(link, exclude_domains):
                continue
            hits.append(
                WebHit(
                    url=link,
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("content") or ""),
                    provider=self.id,
                    score=0.6,
                )
            )
        return hits[:max_results]


class BraveProvider:
    id = "brave"

    @property
    def enabled(self) -> bool:
        return bool(settings.wis_brave_api_key and "brave" in _configured_providers())

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=settings.wis_web_search_timeout) as client:
                response = await client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    params={
                        "q": query,
                        "count": min(max_results, 20),
                        "country": country.upper() if country else "US",
                        "safesearch": "moderate",
                    },
                    headers={
                        "Accept": "application/json",
                        "X-Subscription-Token": settings.wis_brave_api_key,
                    },
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:  # noqa: BLE001
            logger.info("brave search failed: %s", exc)
            return []
        hits: list[WebHit] = []
        for item in (data.get("web") or {}).get("results") or []:
            link = str(item.get("url") or "")
            if not link or _blocked(link, exclude_domains):
                continue
            hits.append(
                WebHit(
                    url=link,
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("description") or ""),
                    provider=self.id,
                    score=0.66,
                )
            )
        return hits[:max_results]


class CustomJsonProvider:
    """Configurable JSON search endpoint (e.g. an OrionSearch deployment)."""

    id = "orion"

    @property
    def enabled(self) -> bool:
        return bool(settings.wis_orion_url and "orion" in _configured_providers())

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        import httpx

        headers = {"Accept": "application/json"}
        if settings.wis_orion_api_key:
            headers["Authorization"] = f"Bearer {settings.wis_orion_api_key}"
            headers["X-API-Key"] = settings.wis_orion_api_key
        try:
            async with httpx.AsyncClient(timeout=settings.wis_web_search_timeout) as client:
                response = await client.get(
                    settings.wis_orion_url,
                    params={"q": query, "query": query, "limit": max_results, "count": max_results},
                    headers=headers,
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:  # noqa: BLE001
            logger.info("custom search failed: %s", exc)
            return []
        items = data.get("results") or data.get("data") or data.get("organic_results") or []
        hits: list[WebHit] = []
        for item in items:
            link = str(item.get("url") or item.get("link") or "")
            if not link or _blocked(link, exclude_domains):
                continue
            hits.append(
                WebHit(
                    url=link,
                    title=str(item.get("title") or ""),
                    snippet=str(item.get("snippet") or item.get("description") or item.get("body") or ""),
                    provider=self.id,
                    score=0.6,
                )
            )
        return hits[:max_results]


def _reconstruct_brave_url(href: str, cite_text: str) -> str:
    if href.startswith("http") and "search.brave.com" not in href:
        return href
    raw = re.sub(r"\s+", " ", (cite_text or "").strip())
    if not raw or "://" not in raw:
        return ""
    raw = re.sub(r"^(https?://)\s+", r"\1", raw, flags=re.I)
    parts = [p.strip() for p in raw.split("›")]
    base = parts[0].replace(" ", "")
    if not base.startswith("http"):
        return ""
    segs: list[str] = []
    for seg in parts[1:]:
        if not seg or " " in seg:
            break
        segs.append(seg)
    return base.rstrip("/") + ("/" + "/".join(segs) if segs else "")


def _unwrap_yahoo_url(href: str) -> str:
    if "r.search.yahoo.com" in href:
        m = re.search(r"/RU=([^/]+)", href)
        if m:
            return unquote(m.group(1))
    return href


def _parse_yahoo_hits(html: str, max_results: int, exclude_domains: list[str], provider_id: str) -> list[WebHit]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    hits: list[WebHit] = []
    seen: set[str] = set()
    for item in soup.select("div.algo"):
        a = item.select_one("h3 a, .compTitle a")
        if not a or not a.get("href"):
            continue
        url = _unwrap_yahoo_url(str(a.get("href") or "").strip())
        if not url.startswith("http") or "search.yahoo.com" in url or url in seen or _blocked(url, exclude_domains):
            continue
        seen.add(url)
        h3 = item.select_one("h3")
        title = (h3.get_text(" ", strip=True) if h3 else a.get_text(" ", strip=True)) or url
        desc_el = item.select_one(".compText, p")
        snippet = desc_el.get_text(" ", strip=True) if desc_el else ""
        hits.append(WebHit(url=url, title=title[:240], snippet=snippet[:400], provider=provider_id, score=0.70))
        if len(hits) >= max_results:
            break
    return hits


def _parse_brave_hits(html: str, max_results: int, exclude_domains: list[str], provider_id: str) -> list[WebHit]:
    from bs4 import BeautifulSoup

    if not html or "verifying you're not a bot" in html.lower():
        return []
    soup = BeautifulSoup(html, "html.parser")
    hits: list[WebHit] = []
    seen: set[str] = set()
    for div in soup.select('[data-type="web"]'):
        a = div.find("a", href=True)
        cite = div.find("cite")
        href = str(a.get("href") or "") if a else ""
        url = _reconstruct_brave_url(href, cite.get_text(" ", strip=True) if cite else "")
        if not url or url in seen or _blocked(url, exclude_domains):
            continue
        seen.add(url)
        title_el = div.find(class_=re.compile("title"))
        desc_el = div.find(class_=re.compile("snippet-description|content"))
        title = title_el.get_text(" ", strip=True) if title_el else (a.get_text(" ", strip=True) if a else url)
        snippet = desc_el.get_text(" ", strip=True) if desc_el else ""
        hits.append(WebHit(url=url, title=title[:240], snippet=snippet[:400], provider=provider_id, score=0.68))
        if len(hits) >= max_results:
            break
    return hits


class Crawl4aiSearchProvider:
    """Fast browser-rendered SERP search via Crawl4AI (Chrome + Patchright), independent of wigolo."""

    id = "crawl4ai"

    @property
    def enabled(self) -> bool:
        if "crawl4ai" not in _configured_providers():
            return False
        try:
            import crawl4ai  # noqa: F401
            return True
        except ImportError:
            return False

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
        except ImportError:
            return []

        browser_cfg = BrowserConfig(
            browser_type="chromium",
            headless=True,
            extra_args=["--no-sandbox"],
            chrome_channel="chrome",
        )
        run_cfg = CrawlerRunConfig(
            wait_until="domcontentloaded",
            page_timeout=600000,
            delay_before_return_html=1.8,
            excluded_tags=["script", "style", "svg"],
        )
        try:
            async with AsyncWebCrawler(config=browser_cfg) as crawler:
                yahoo_url = f"https://search.yahoo.com/search?p={quote_plus(query)}"
                res = await crawler.arun(yahoo_url, config=run_cfg)
                hits = _parse_yahoo_hits(getattr(res, "html", "") or "", max_results, exclude_domains, self.id)
                if hits:
                    return hits
                brave_url = f"https://search.brave.com/search?q={quote_plus(query)}&source=web"
                res_b = await crawler.arun(brave_url, config=run_cfg)
                return _parse_brave_hits(getattr(res_b, "html", "") or "", max_results, exclude_domains, self.id)
        except Exception as exc:  # noqa: BLE001
            logger.info("crawl4ai search failed: %s", exc)
            return []


class BrowserUseSearchProvider:
    """Agentic parallel browser search using browser-use + local Chrome."""

    id = "browser_use"

    @property
    def enabled(self) -> bool:
        return False

    async def search(self, query: str, max_results: int, country: str, exclude_domains: list[str]) -> list[WebHit]:
        return []


def _configured_providers() -> set[str]:
    return {p.strip().lower() for p in settings.wis_web_search_providers.split(",") if p.strip()}


class WebSearchRouter:
    """Parallel or fallback web search across independent providers."""

    def __init__(self, wigolo: WigoloClient) -> None:
        self.providers: list[WebProvider] = [
            WigoloProvider(wigolo),
            DuckDuckGoProvider(),
            Crawl4aiSearchProvider(),
            BrowserUseSearchProvider(),
            SearxngProvider(),
            BraveProvider(),
            CustomJsonProvider(),
        ]

    def enabled_providers(self) -> list[WebProvider]:
        configured = _configured_providers()
        return [p for p in self.providers if p.id in configured and p.enabled]

    async def search(
        self,
        query: str,
        max_results: int,
        depth: str,
        country: str,
        exclude_domains: list[str] | None = None,
    ) -> dict:
        exclude = exclude_domains or []
        providers = self.enabled_providers()
        if not providers:
            return {"results": [], "engines_used": [], "provider_errors": {"all": "no providers enabled"}}

        results: list[WebHit] = []
        errors: dict[str, str] = {}
        used: list[str] = []

        if settings.wis_web_search_parallel:
            # All enabled providers race independently; merge every successful result.
            # No provider is skipped because another provider reached a quorum.
            async def run_provider(provider: WebProvider):
                tmo = max(
                    float(settings.wis_web_search_timeout),
                    65.0 if provider.id == "browser_use" else (30.0 if provider.id == "crawl4ai" else 0.0),
                )
                try:
                    outcome = await asyncio.wait_for(
                        provider.search(query, max_results, country, exclude), timeout=tmo
                    )
                    return provider.id, outcome, None
                except Exception as exc:  # noqa: BLE001
                    return provider.id, [], str(exc)[:200]

            settled = await asyncio.gather(*(run_provider(provider) for provider in providers))
            for provider_id, outcome, error in settled:
                if error:
                    errors[provider_id] = error
                if outcome:
                    used.append(provider_id)
                    results.extend(outcome)
        else:
            for provider in providers:
                try:
                    outcome = await asyncio.wait_for(
                        provider.search(query, max_results, country, exclude),
                        timeout=settings.wis_web_search_timeout,
                    )
                except Exception as exc:  # noqa: BLE001
                    errors[provider.id] = str(exc)[:200]
                    continue
                if outcome:
                    used.append(provider.id)
                    results.extend(outcome)
                    if len(results) >= max_results:
                        break

        merged: dict[str, WebHit] = {}
        for hit in results:
            key = canonical_url(hit.url)
            current = merged.get(key)
            if current is None or hit.score > current.score:
                merged[key] = hit
        ordered = sorted(merged.values(), key=lambda hit: hit.score, reverse=True)
        return {
            "results": [
                {
                    "url": hit.url,
                    "title": hit.title,
                    "snippet": hit.snippet,
                    "relevance_score": hit.score,
                    "provider": hit.provider,
                }
                for hit in ordered[: max(max_results * 2, max_results)]
            ],
            "engines_used": used,
            "provider_errors": errors,
        }
