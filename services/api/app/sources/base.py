from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from ..config import settings

_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "with", "that", "this", "from",
    "have", "has", "had", "not", "but", "you", "your", "its", "their", "they",
    "can", "will", "would", "should", "could", "about", "into", "than", "then",
    "there", "these", "those", "when", "what", "which", "who", "how", "why",
    "today", "latest", "news", "give", "find", "show", "tell", "please",
    "in", "of", "to", "on", "at", "by", "or", "an", "as", "is", "it", "be",
    "we", "me", "my", "do", "no", "so", "up", "if", "he", "us", "am",
}

_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid"}


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]{2,}", text.lower())
    return {_stem(w) for w in words if w not in _STOPWORDS}


def overlap(text: str, query_tokens: set[str]) -> int:
    return len(tokens(text) & query_tokens)


def canonical_url(url: str) -> str:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = parts.netloc.lower()
    if host.endswith(".m.wikipedia.org"):
        host = host.replace(".m.wikipedia.org", ".wikipedia.org", 1)
    elif host == "m.wikipedia.org":
        host = "wikipedia.org"
    query = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in _TRACKING]
    return urlunsplit((parts.scheme, host, parts.path.rstrip("/"), urlencode(query), ""))


def iso(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            parsed = datetime.strptime(value, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


@dataclass(slots=True)
class SourceMeta:
    id: str
    name: str
    homepage: str
    license: str
    terms: str
    attribution: str


@dataclass(slots=True)
class SearchHit:
    url: str
    title: str
    snippet: str = ""
    source: str = ""
    origin: str = ""
    kind: str = "web"
    published: str | None = None
    country: str | None = None
    language: str | None = None
    score: float = 0.5
    raw: dict[str, Any] = field(default_factory=dict)

    def as_result(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "snippet": self.snippet[:400],
            "source": self.source,
            "origin": self.origin,
            "kind": self.kind,
            "published": self.published,
            "country": self.country,
            "language": self.language,
        }


@dataclass(slots=True)
class QueryContext:
    query: str
    country: str | None = None
    language: str | None = None
    days: int = 7
    tokens: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not self.tokens:
            self.tokens = tokens(self.query)

    def has(self, *words: str) -> bool:
        text = self.query.lower()
        return any(word in text for word in words)


class Adapter(Protocol):
    meta: SourceMeta

    @property
    def enabled(self) -> bool: ...

    def should_run(self, ctx: QueryContext) -> bool: ...

    async def search(self, ctx: QueryContext, limit: int) -> list[SearchHit]: ...


async def get_json(url: str, params: dict[str, Any] | None = None, *, headers: dict[str, str] | None = None, timeout: float | None = None) -> Any:
    merged = {"User-Agent": settings.source_user_agent}
    if headers:
        merged.update(headers)
    async with httpx.AsyncClient(timeout=timeout or settings.source_timeout, follow_redirects=True, headers=merged) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


async def get_text(url: str, *, headers: dict[str, str] | None = None, timeout: float | None = None) -> str:
    merged = {"User-Agent": settings.source_user_agent}
    if headers:
        merged.update(headers)
    async with httpx.AsyncClient(timeout=timeout or settings.source_timeout, follow_redirects=True, headers=merged) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text
