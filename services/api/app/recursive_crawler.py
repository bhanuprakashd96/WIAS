from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlparse

from . import db
from .config import settings
from .coverage import evaluate_coverage
from .depth_breadth import DepthBreadthAgent
from .models import Coverage, ReportSection, Source, new_id
from .safety import safety
from .sanitizer import sanitize_markdown
from .sdb import SDBProposal, sdb_verifier
from .site_crawler import SiteCrawler
from .task_classifier import extract_urls


class RecursiveCrawlerSubagent:
    """Goal-driven convergence crawler over existing Crawl4AI/Wigolo SiteCrawler."""

    def __init__(self, crawler: SiteCrawler) -> None:
        self.crawler = crawler

    async def run(
        self,
        run_id: str,
        question: str,
        target_urls: list[str] | None = None,
        target_item_count: int = 0,
        on_event=None,
    ) -> Any:
        emit = on_event or (lambda *_: None)
        urls = list(dict.fromkeys((target_urls or []) + extract_urls(question)))
        if not urls:
            return self._answer(run_id, question, [], [], [], ["recursive_crawl_no_target_url"], [])
        sources: list[Source] = []
        docs: list[dict[str, Any]] = []
        blocked: list[str] = []
        degraded: list[str] = []
        seen: set[str] = set()
        seeds: list[str] = []
        for seed in urls[:5]:
            verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=seed, autonomy="A4"))
            if not verdict.accepted:
                blocked.append(seed)
                emit(run_id, "sdb.rejected", {"url": seed, "code": verdict.code, "reason": verdict.reason})
                continue
            seeds.append(seed)
        if not seeds:
            return self._answer(run_id, question, sources, docs, blocked, degraded, urls)

        plan = await DepthBreadthAgent(getattr(self.crawler, "model", None)).decide(question)
        per_seed_pages = max(1, min(100, plan.crawl_max_pages) // len(seeds))

        async def crawl_seed(index: int, seed: str):
            emit(
                run_id,
                "crawl.round",
                {
                    "round": index + 1,
                    "seed_url": seed,
                    "max_depth": plan.crawl_max_depth,
                    "max_pages": per_seed_pages,
                },
            )
            return await self.crawler.crawl_best(
                seed,
                max_depth=plan.crawl_max_depth,
                max_pages=per_seed_pages,
                question=question,
                max_rounds=plan.crawl_max_rounds,
                scrape_parallel=True,
            )

        # Independent seed sites crawl concurrently; per-seed budgets keep the
        # whole run within the 100-URL hard cap.
        crawls = await asyncio.gather(
            *(crawl_seed(index, seed) for index, seed in enumerate(seeds)),
            return_exceptions=True,
        )
        rounds = len(seeds)
        for seed, crawl in zip(seeds, crawls):
            if isinstance(crawl, Exception):
                degraded.append("crawl_failed")
                emit(run_id, "crawl.failed", {"url": seed, "error": str(crawl)[:300]})
                continue
            for label in crawl.degraded:
                if label not in degraded:
                    degraded.append(label)
            emit(
                run_id,
                "crawl.done",
                {
                    "root_url": crawl.root_url,
                    "pages": len(crawl.pages),
                    "map_urls": len(crawl.map_urls),
                    "tree_nodes": len(crawl.tree.nodes),
                },
            )
            emit(run_id, "crawl.tree", crawl.tree.as_dict())
            for page in crawl.pages:
                if len(docs) >= 100:
                    break
                url = page.url
                if not url or url in seen:
                    continue
                if safety.domain_blocked(url):
                    blocked.append(url)
                    emit(run_id, "source.blocked", {"url": url, "reason": "blocklist"})
                    continue
                clean = sanitize_markdown(page.markdown or "")
                markdown = clean.text
                if not markdown.strip():
                    continue
                allowed, label = await safety.scan(markdown[:12000])
                if not allowed:
                    blocked.append(url)
                    emit(run_id, "source.blocked", {"url": url, "reason": label or "safety"})
                    continue
                seen.add(url)
                source_id = f"s{len(sources) + 1}"
                doc = page.as_doc(source_id)
                doc["markdown"] = markdown
                doc["origin"] = "web_crawl"
                doc["crawl_root"] = crawl.root_url
                doc["crawl_parent"] = page.parent
                doc["crawl_depth"] = page.depth
                docs.append(doc)
                db.save_evidence(run_id, doc)
                sources.append(
                    Source(
                        id=source_id,
                        url=url,
                        title=page.title or url,
                        snippet=markdown[:400],
                        origin="web_crawl",
                        kind="web",
                        provider="wigolo_crawl",
                    )
                )
                emit(run_id, "source.found", {"id": source_id, "url": url, "title": page.title, "origin": "web_crawl"})
            ledger = evaluate_coverage(question, docs)
            emit(run_id, "coverage.ledger", {**ledger.as_dict(), "round": rounds, "documents": len(docs), "target_item_count": target_item_count})
        return self._answer(run_id, question, sources, docs, blocked, degraded, urls)

    def _sufficient(self, ledger: Any, docs: list[dict[str, Any]], target_item_count: int) -> bool:
        if ledger.missing:
            return False
        if target_item_count and len(docs) < target_item_count:
            return False
        return len(docs) > 0

    def _answer(
        self,
        run_id: str,
        question: str,
        sources: list[Source],
        docs: list[dict[str, Any]],
        blocked: list[str],
        degraded: list[str],
        seeds: list[str],
    ) -> Any:
        from .models import Answer

        ledger = evaluate_coverage(question, docs)
        rows = [[s.id, s.title, s.url, next((d.get("origin") or "" for d in docs if d.get("url") == s.url), "")] for s in sources]
        independent_domains = len({urlparse(s.url).hostname for s in sources if urlparse(s.url).hostname})
        return Answer(
            title="Recursive Crawl Complete" if docs else "Recursive Crawl Incomplete",
            query_type="recursive_crawl",
            tldr=f"Crawled {len(docs)} page(s) across {independent_domains} domain(s); coverage score {ledger.score:.2f}.",
            analysis="; ".join(ledger.satisfied) if ledger.satisfied else "No required facets satisfied.",
            bullets=[f"[{s.id}] {s.title} ({s.url})" for s in sources[:50]],
            sources=sources,
            coverage=Coverage(
                searched=len(seeds),
                fetched=len(docs),
                blocked=len(blocked),
                gaps=list(ledger.missing) + (["no_documents"] if not docs else []),
                independent_domains=independent_domains,
                rounds=len(seeds),
            ),
            tables=[{"title": "Crawled Pages", "columns": ["Source", "Title", "URL", "Origin"], "rows": rows}],
            sections=[
                ReportSection(id="direct_answer", title="Crawl Summary", body=f"Crawled {len(docs)} page(s).", source_ids=[s.id for s in sources[:12]]),
                ReportSection(id="findings", title="Coverage", body=f"Required={ledger.required}; satisfied={ledger.satisfied}; missing={ledger.missing}", source_ids=[s.id for s in sources[:12]]),
            ],
            collection={"task_type": "recursive_crawl", "skill_name": "recursive-crawl", "coverage_ledger": ledger.as_dict()},
            degraded=list(dict.fromkeys(degraded + (["no_documents"] if not docs else []))),
            run_id=run_id or new_id("run"),
        )
