from __future__ import annotations

import asyncio
import logging
import re
from typing import Any
from urllib.parse import urlparse

from .safety import safety
from .sources.base import canonical_url

logger = logging.getLogger("wis.media_search")

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "best", "bring", "by", "compare",
    "comparison", "describe", "details", "do", "does", "explain", "find", "focused",
    "for", "from", "give", "how", "in", "info", "information", "into", "is", "it",
    "its", "job", "jobs", "latest", "list", "locations", "me", "more", "of", "on",
    "opening", "openings", "or", "overview", "provide", "requirements", "research",
    "show", "summary", "tell", "that", "the", "their", "these", "this", "those",
    "to", "top", "using", "vs", "versus", "what", "when", "where", "which", "who",
    "why", "with",
}

_JUNK_MEDIA_RE = re.compile(
    r"(favicon|logo|sprite|avatar|icon[-_.]|1x1|blank\.|pixel|doubleclick|adservice|googlesyndication|\.svg(?:\?|$)|data:image)",
    re.I,
)
_DOC_EXT_RE = re.compile(r"\.(?:pdf|docx?|pptx?|xlsx?|csv)(?:[?#].*)?$", re.I)
_VIDEO_HOST_RE = re.compile(r"(youtube\.com/watch|youtu\.be/|vimeo\.com/\d+)", re.I)
_AUTHORITATIVE_DOC_RE = re.compile(r"(arxiv\.org/pdf/|/whitepaper|/datasheet|/documentation|/docs/)", re.I)


def extract_query_keywords(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9][a-z0-9.+-]{1,}", (question or "").lower())
    seen: set[str] = set()
    keywords: list[str] = []
    for w in words:
        w = w.strip(".,-+")
        if len(w) < 2 or w in _STOP_WORDS or w in seen:
            continue
        seen.add(w)
        keywords.append(w)
    return keywords[:10]


def _host_domain(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _blocked(url: str, exclude_domains: list[str]) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return True
    if safety.domain_blocked(url):
        return True
    return False


def _media_queries(question: str, docs: list[dict[str, Any]], keywords: list[str]) -> list[str]:
    """Build a small, high-precision query set from the request and fetched evidence."""
    base = " ".join(keywords[:8]) if keywords else question[:160]
    queries = [base]
    for doc in docs[:3]:
        title = re.sub(r"\s+", " ", str(doc.get("title") or "")).strip()
        if title and len(title) >= 8:
            queries.append(f"{base} {title[:100]}")
    return list(dict.fromkeys(q.strip() for q in queries if q.strip()))[:3]


def _source_domains(docs: list[dict[str, Any]]) -> set[str]:
    return {_host_domain(str(doc.get("url") or "")) for doc in docs if doc.get("url")}


def _recency_boost(value: Any) -> float:
    if not value:
        return 0.0
    try:
        from .freshness import _parse_published
        from datetime import datetime, timezone

        parsed = _parse_published(str(value))
        if parsed is None:
            return 0.0
        age = max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds() / 86400)
        if age <= 7:
            return 0.12
        if age <= 30:
            return 0.09
        if age <= 180:
            return 0.05
        if age <= 365:
            return 0.02
        return -min(0.10, (age - 365) / 3650)
    except Exception:
        return 0.0


def score_media_relevance(
    keywords: list[str],
    title: str,
    description: str,
    url: str,
    width: int = 0,
    height: int = 0,
) -> float:
    """Compute strict [0.0, 1.0] topical relevance for an image/video/document candidate."""
    if not url or _JUNK_MEDIA_RE.search(url) or _JUNK_MEDIA_RE.search(title):
        return 0.0
    if width and height and (width < 280 or height < 180):
        return 0.0
    haystack = f"{title} {description} {url}".lower()
    if not keywords:
        return 0.5
    hits = sum(1 for kw in keywords if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", haystack))
    min_needed = 1 if len(keywords) <= 2 else 2
    if hits < min_needed:
        return 0.0
    ratio = hits / len(keywords)
    title_hits = sum(1 for kw in keywords if kw in title.lower())
    score = 0.55 * ratio + 0.35 * (title_hits / max(len(keywords), 1))
    if width >= 640 and height >= 360:
        score += 0.1
    return min(round(score, 3), 1.0)


async def attach_relevant_media(
    question: str,
    docs: list[dict[str, Any]],
    exclude_domains: list[str] | None = None,
    max_images: int = 6,
    max_videos: int = 4,
    max_docs: int = 4,
) -> list[dict[str, Any]]:
    """Search images, videos, and external PDFs/docs concurrently and keep only high-relevance results."""
    exclude = exclude_domains or []
    keywords = extract_query_keywords(question)
    evidence_words = extract_query_keywords(" ".join(str(d.get("title") or "") for d in docs[:3]))
    keywords = list(dict.fromkeys(keywords + evidence_words))[:14]
    queries = _media_queries(question, docs, keywords)
    source_domains = _source_domains(docs)

    def _ddgs_images(query: str) -> list[dict[str, Any]]:
        try:
            from ddgs import DDGS

            return DDGS().images(query, max_results=16) or []
        except Exception as exc:  # noqa: BLE001
            logger.debug("ddgs image search failed: %s", exc)
            return []

    def _ddgs_videos(query: str) -> list[dict[str, Any]]:
        try:
            from ddgs import DDGS

            return DDGS().videos(query, max_results=12) or []
        except Exception as exc:  # noqa: BLE001
            logger.debug("ddgs video search failed: %s", exc)
            return []

    def _ddgs_pdfs(query: str) -> list[dict[str, Any]]:
        try:
            from ddgs import DDGS

            return DDGS().text(f"{query} filetype:pdf", max_results=8, timeout=8) or []
        except Exception as exc:  # noqa: BLE001
            logger.debug("ddgs pdf search failed: %s", exc)
            return []

    tasks = []
    for query in queries:
        tasks.extend(
            [
                asyncio.to_thread(_ddgs_images, query),
                asyncio.to_thread(_ddgs_videos, query),
                asyncio.to_thread(_ddgs_pdfs, query),
            ]
        )
    try:
        settled = await asyncio.wait_for(asyncio.gather(*tasks), timeout=600.0)
    except Exception:  # noqa: BLE001
        settled = []
    raw_imgs: list[dict[str, Any]] = []
    raw_vids: list[dict[str, Any]] = []
    raw_pdfs: list[dict[str, Any]] = []
    for index, result in enumerate(settled):
        target = (raw_imgs, raw_vids, raw_pdfs)[index % 3]
        target.extend(result or [])

    seen: set[str] = set()
    images: list[dict[str, Any]] = []
    for item in raw_imgs:
        img_url = str(item.get("image") or "").strip()
        thumb_url = str(item.get("thumbnail") or "").strip()
        page_url = str(item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        try:
            w = int(item.get("width") or 0)
            h = int(item.get("height") or 0)
        except (TypeError, ValueError):
            w, h = 0, 0
        if not img_url or _blocked(img_url, exclude) or (page_url and _blocked(page_url, exclude)):
            continue
        page_domain = _host_domain(page_url or img_url)
        context = " ".join(
            str(doc.get("title") or "")
            for doc in docs[:6]
            if _host_domain(str(doc.get("url") or "")) == page_domain
        )
        published = item.get("published") or item.get("date") or item.get("datetime")
        rel = score_media_relevance(keywords, title, f"{page_url} {context}", img_url, width=w, height=h)
        if page_domain and page_domain in source_domains:
            rel += 0.08
        rel = min(1.0, round(rel + _recency_boost(published), 3))
        if rel < 0.38:
            continue
        canon = canonical_url(img_url)
        if canon in seen:
            continue
        seen.add(canon)
        images.append(
            {
                "type": "image",
                "url": img_url,
                "thumbnail": thumb_url or img_url,
                "page_url": page_url,
                "title": title[:180],
                "domain": _host_domain(page_url or img_url),
                "width": w,
                "height": h,
                "published": str(published or "") or None,
                "relevance": rel,
            }
        )

    videos: list[dict[str, Any]] = []
    for item in raw_vids:
        vid_url = str(item.get("content") or item.get("url") or "").strip()
        title = str(item.get("title") or "").strip()
        desc = str(item.get("description") or "").strip()
        imgs_obj = item.get("images") if isinstance(item.get("images"), dict) else {}
        thumb = str(imgs_obj.get("medium") or imgs_obj.get("large") or imgs_obj.get("small") or "").strip()
        if not vid_url or _blocked(vid_url, exclude):
            continue
        published = item.get("published") or item.get("date") or item.get("upload_date")
        rel = score_media_relevance(keywords, title, desc, vid_url)
        if _VIDEO_HOST_RE.search(vid_url):
            rel += 0.04
        if _host_domain(vid_url) in source_domains:
            rel += 0.08
        rel = min(1.0, round(rel + _recency_boost(published), 3))
        if rel < 0.38:
            continue
        canon = canonical_url(vid_url)
        if canon in seen:
            continue
        seen.add(canon)
        videos.append(
            {
                "type": "video",
                "url": vid_url,
                "thumbnail": thumb,
                "title": title[:180],
                "duration": str(item.get("duration") or ""),
                "publisher": str(item.get("publisher") or _host_domain(vid_url)),
                "uploader": str(item.get("uploader") or ""),
                "published": str(published or "") or None,
                "domain": _host_domain(vid_url),
                "relevance": rel,
            }
        )

    documents: list[dict[str, Any]] = []
    # 1) External PDFs/docs from fetched source documents or links
    for doc in docs:
        doc_url = str(doc.get("url") or "").strip()
        doc_title = str(doc.get("title") or doc_url)
        if doc_url and (_DOC_EXT_RE.search(doc_url) or _AUTHORITATIVE_DOC_RE.search(doc_url)) and not _blocked(doc_url, exclude):
            rel = score_media_relevance(keywords, doc_title, str(doc.get("markdown") or "")[:400], doc_url)
            if rel >= 0.40:
                canon = canonical_url(doc_url)
                if canon not in seen:
                    seen.add(canon)
                    ext = (_DOC_EXT_RE.search(doc_url).group(0).lstrip(".").split("?")[0].lower() if _DOC_EXT_RE.search(doc_url) else "doc")
                    documents.append(
                        {
                            "type": "document",
                            "url": doc_url,
                            "title": doc_title[:180],
                            "source_id": str(doc.get("source_id") or ""),
                            "format": ext,
                            "domain": _host_domain(doc_url),
                            "relevance": rel,
                        }
                    )
        # Inspect explicit linked PDFs/videos inside fetched markdown
        for m in re.findall(r"https?://[^\s\)\]>\"']+", str(doc.get("markdown") or "")[:12000]):
            clean_u = m.rstrip(".,;:!?")
            if _blocked(clean_u, exclude):
                continue
            canon = canonical_url(clean_u)
            if canon in seen:
                continue
            if _DOC_EXT_RE.search(clean_u) or "arxiv.org/pdf/" in clean_u.lower():
                rel = score_media_relevance(keywords, doc_title, clean_u, clean_u)
                if rel >= 0.45:
                    seen.add(canon)
                    ext = (_DOC_EXT_RE.search(clean_u).group(0).lstrip(".").split("?")[0].lower() if _DOC_EXT_RE.search(clean_u) else "pdf")
                    documents.append(
                        {
                            "type": "document",
                            "url": clean_u,
                            "title": f"{doc_title} ({ext.upper()})"[:180],
                            "source_id": str(doc.get("source_id") or ""),
                            "format": ext,
                            "domain": _host_domain(clean_u),
                            "relevance": rel,
                        }
                    )
            elif _VIDEO_HOST_RE.search(clean_u) and len(videos) < max_videos:
                rel = score_media_relevance(keywords, doc_title, clean_u, clean_u)
                if rel >= 0.48:
                    seen.add(canon)
                    videos.append(
                        {
                            "type": "video",
                            "url": clean_u,
                            "thumbnail": "",
                            "title": doc_title[:180],
                            "publisher": _host_domain(clean_u),
                            "domain": _host_domain(clean_u),
                            "relevance": rel,
                        }
                    )

    # 2) DDGS filetype:pdf search hits
    for item in raw_pdfs:
        pdf_url = str(item.get("href") or item.get("url") or "").strip()
        title = str(item.get("title") or pdf_url).strip()
        desc = str(item.get("body") or item.get("snippet") or "").strip()
        if not pdf_url or _blocked(pdf_url, exclude):
            continue
        if not (_DOC_EXT_RE.search(pdf_url) or "arxiv.org/pdf/" in pdf_url.lower() or "pdf" in pdf_url.lower()):
            continue
        rel = score_media_relevance(keywords, title, desc, pdf_url)
        if rel < 0.45:
            continue
        canon = canonical_url(pdf_url)
        if canon in seen:
            continue
        seen.add(canon)
        documents.append(
            {
                "type": "document",
                "url": pdf_url,
                "title": title[:180],
                "format": "pdf",
                "domain": _host_domain(pdf_url),
                "relevance": rel,
            }
        )

    images.sort(key=lambda x: x["relevance"], reverse=True)
    videos.sort(key=lambda x: x["relevance"], reverse=True)
    documents.sort(key=lambda x: x["relevance"], reverse=True)
    return images[:max_images] + videos[:max_videos] + documents[:max_docs]
