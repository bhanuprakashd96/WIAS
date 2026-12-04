from __future__ import annotations

import hashlib
import logging
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from . import db
from .browser_navigator import BrowserNavigator, browser_navigator
from .config import settings
from .models import Answer, Coverage, DiagramSpec, ReportSection, Source, new_id
from .safety import safety
from .sanitizer import convert_document_to_markdown, distill_html, sanitize_markdown
from .sdb import SDBProposal, sdb_verifier
from .site_crawler import SiteCrawler
from .wigolo_client import WigoloClient

logger = logging.getLogger("wis.scrape_export")

_DOC_EXTENSIONS = (".pdf", ".docx", ".doc", ".pptx", ".xlsx", ".csv", ".txt")
_MAX_DOC_BYTES = 25 * 1024 * 1024


def _slugify(value: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return clean[:72] or "scraped-page"


def _is_doc_url(url: str) -> bool:
    path = (urlparse(url).path or "").lower()
    return any(path.endswith(ext) for ext in _DOC_EXTENSIONS)


class ScrapeExportSubagent:
    """Extracts explicit URLs (Web/SPA/PDF/DOCX) into clean sanitized Markdown artifact files."""

    def __init__(self, wigolo: WigoloClient | None = None, crawler: SiteCrawler | None = None, navigator: BrowserNavigator | None = None) -> None:
        self.wigolo = wigolo or WigoloClient()
        self.crawler = crawler or SiteCrawler(self.wigolo)
        self.navigator = navigator or browser_navigator

    async def _extract_document(self, url: str) -> tuple[str, str, str]:
        """Download binary/doc safely within size limit and convert using MarkItDown."""
        headers = {"User-Agent": settings.source_user_agent}
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            content = resp.content[:_MAX_DOC_BYTES]
            suffix = Path(urlparse(url).path).suffix or ".pdf"
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
                tmp.write(content)
                tmp.flush()
                md = convert_document_to_markdown(tmp.name)
            return urlparse(url).path.split("/")[-1] or url, md, "markitdown"

    async def _extract_web(self, url: str) -> tuple[str, str, str]:
        fetched = await self.wigolo.fetch(url, render_js="always", force_refresh=True)
        title = str((fetched or {}).get("title") or "").strip()
        raw_md = str((fetched or {}).get("markdown") or "").strip()
        method = "wigolo_js"

        if len(raw_md) < 180 or '"themeOptions"' in raw_md[:2500]:
            c4 = await self.crawler.fetch_rendered_markdown(url, max_chars=settings.wis_fetch_max_chars * 2)
            c4_md = str((c4 or {}).get("markdown") or "").strip()
            if len(c4_md) > len(raw_md):
                raw_md = c4_md
                title = str((c4 or {}).get("title") or title).strip()
                method = "crawl4ai"

        if len(raw_md) < 150 and self.navigator.enabled:
            nav = await self.navigator.navigate(
                f"Open {url} and extract the full page content faithfully without omitting details.",
                start_url=url,
                max_steps=6,
            )
            if nav.success and len(nav.text.strip()) > len(raw_md):
                raw_md = nav.text.strip()
                method = nav.provider

        if "<html" in raw_md.lower()[:400]:
            cleaned = distill_html(raw_md, url=url)
            md_text = cleaned.text
        else:
            md_text = sanitize_markdown(raw_md).text
        return title or url, md_text, method

    async def run(self, run_id: str, question: str, urls: list[str], on_event=None) -> Answer:
        emit = on_event or (lambda *_: None)
        sources: list[Source] = []
        exports: list[dict[str, Any]] = []
        blocked: list[str] = []
        degraded: list[str] = []

        export_dir = Path(settings.data_dir) / "exports" / run_id
        export_dir.mkdir(parents=True, exist_ok=True)

        for idx, url in enumerate(urls[:5], 1):
            verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=url, autonomy="A4"))
            if not verdict.accepted:
                blocked.append(url)
                emit(run_id, "sdb.rejected", {"url": url, "code": verdict.code, "reason": verdict.reason})
                continue
            emit(run_id, "status.update", {"message": f"Scraping & converting {url}"})
            try:
                if _is_doc_url(url):
                    title, md_body, method = await self._extract_document(url)
                else:
                    title, md_body, method = await self._extract_web(url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("scrape_export failed (%s): %s", url, exc)
                degraded.append(f"scrape_failed:{idx}")
                continue

            if not md_body.strip():
                degraded.append(f"scrape_empty:{idx}")
                continue

            allowed, safety_label = await safety.scan(md_body[:12000])
            if not allowed:
                blocked.append(url)
                emit(run_id, "source.blocked", {"url": url, "reason": safety_label or "safety"})
                continue

            now_iso = datetime.now(timezone.utc).isoformat()
            sha = hashlib.sha256(md_body.encode("utf-8", "ignore")).hexdigest()
            export_id = new_id("exp")
            slug = _slugify(title if title != url else urlparse(url).netloc + "-" + urlparse(url).path)
            filename = f"{slug}.md"
            frontmatter = (
                "---\n"
                f"export_id: {export_id}\n"
                f"title: {json_escape(title)}\n"
                f"source_url: {json_escape(url)}\n"
                f"extractor: {json_escape(method)}\n"
                f"fetched_at: {now_iso}\n"
                f"sha256: {sha}\n"
                "---\n\n"
            )
            full_md = frontmatter + md_body.strip() + "\n"
            out_path = export_dir / filename
            out_path.write_text(full_md, encoding="utf-8")

            rec = db.save_export(
                export_id=export_id,
                run_id=run_id,
                source_url=url,
                title=title,
                filename=filename,
                file_path=str(out_path),
                sha256=sha,
                char_count=len(full_md),
            )
            rec["preview"] = md_body[:1800]
            rec["download_url"] = f"/v1/exports/{export_id}"
            exports.append(rec)

            src_id = f"s{len(sources) + 1}"
            doc_record = {
                "source_id": src_id,
                "url": url,
                "title": title,
                "origin": method,
                "kind": "document" if _is_doc_url(url) else "web",
                "markdown": md_body,
            }
            db.save_evidence(run_id, doc_record)
            sources.append(
                Source(
                    id=src_id,
                    url=url,
                    title=title,
                    snippet=md_body[:400],
                    origin=method,
                    kind="document" if _is_doc_url(url) else "web",
                    provider=method,
                )
            )
            emit(run_id, "export.ready", rec)

        if not exports:
            return Answer(
                title="URL Extraction Incomplete",
                query_type="scrape_to_md",
                skill_used="url-scrape-markdown",
                tldr=f"Could not extract clean content from {', '.join(urls)} ({', '.join(degraded or ['blocked'])}).",
                sources=sources,
                coverage=Coverage(searched=len(urls), fetched=0, blocked=len(blocked), gaps=["scrape_empty_or_blocked"]),
                degraded=degraded or ["scrape_empty"],
                run_id=run_id,
            )

        primary = exports[0]
        rows = [[e["filename"], e["source_url"], e["char_count"], f"/v1/exports/{e['id']}"] for e in exports]
        return Answer(
            title=f"Markdown Export: {primary['title'][:70]}",
            query_type="scrape_to_md",
            skill_used="url-scrape-markdown",
            tldr=(
                f"Extracted {len(exports)} URL(s) into sanitized Markdown artifact(s) with metadata frontmatter "
                f"({sum(e['char_count'] for e in exports):,} characters total)."
            ),
            analysis=primary["preview"],
            bullets=[f"Saved `{e['filename']}` ({e['char_count']:,} chars) from {e['source_url']} [s{i+1}]" for i, e in enumerate(exports)],
            sources=sources,
            confidence="high",
            sections=[
                ReportSection(id="direct_answer", title="Extraction Summary", body=f"Saved `{primary['filename']}` ({primary['char_count']:,} chars)."),
                ReportSection(id="findings", title="Extracted Markdown Preview", body=primary["preview"][:1600], source_ids=[s.id for s in sources]),
            ],
            tables=[{"title": "Exported Markdown Artifacts", "columns": ["File", "Source URL", "Size (chars)", "Download Endpoint"], "rows": rows}],
            diagrams=[
                DiagramSpec(
                    title="Scrape-to-Markdown Pipeline",
                    kind="architecture_diagram",
                    mermaid="flowchart LR\n  URL[Target URL] --> SDB[SDBVerifier] --> EXT[Wigolo / Crawl4AI / MarkItDown] --> SAN[DOM & Injection Shield] --> MD[.md Export]",
                )
            ],
            charts=[
                {
                    "title": "Extracted Content Size (chars)",
                    "kind": "bar",
                    "series": [{"label": e["filename"][:22], "value": e["char_count"]} for e in exports],
                }
            ],
            cards=[{"title": e["filename"], "body": f"{e['char_count']:,} chars · sha256:{e['sha256'][:12]}", "source_ids": [f"s{i+1}"]} for i, e in enumerate(exports)],
            exports=exports,
            collection={"task_type": "scrape_to_md", "exports": exports},
            coverage=Coverage(searched=len(urls), fetched=len(exports), blocked=len(blocked), independent_domains=len({urlparse(u).netloc for u in urls})),
            degraded=degraded,
            run_id=run_id,
        )


def json_escape(val: str) -> str:
    clean = str(val or "").replace('"', '\\"').replace("\n", " ").strip()
    return f'"{clean[:200]}"'
