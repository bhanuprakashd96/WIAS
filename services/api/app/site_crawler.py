from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from .prompts_loader import load_prompt
from .sanitizer import distill_html, sanitize_markdown
from .sources.base import canonical_url
from .wigolo_client import WigoloClient

logger = logging.getLogger("wis.site_crawler")

MAX_CRAWL_DEPTH = 10

_URL_KEYS = ("url", "link", "href", "page_url", "final_url")
_TITLE_KEYS = ("title", "name")
_MARKDOWN_KEYS = ("markdown", "content", "text", "body")
_PARENT_KEYS = ("parent", "parent_url", "referrer", "referer", "linked_from", "from", "source_url")
_DEPTH_KEYS = ("depth", "level", "crawl_depth")
_CHILD_KEYS = ("links", "urls", "children", "child_urls", "internal_links")

_SUFFICIENT_SYSTEM = """You are WIS's sufficiency judge.
Given a question and collected page excerpts, decide if there is enough concrete information
to answer it (facts, numbers, dates, names, requirements, locations). Do not invent.
Return JSON only: {"sufficient": true|false, "reason": "..."}"""


def _first(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if item.get(key) not in (None, ""):
            return item.get(key)
    return None


def normalize_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return raw
    try:
        canonical = canonical_url(raw)
    except ValueError:
        return raw
    parts = urlsplit(canonical)
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    scheme = (parts.scheme or "https").lower()
    path = parts.path or ""
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((scheme, host, path, parts.query, ""))


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _path_segments(url: str) -> list[str]:
    try:
        path = urlsplit(url).path
    except ValueError:
        return []
    return [seg for seg in path.split("/") if seg]


def url_path_parent(url: str, root_host: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    segments = [seg for seg in parts.path.split("/") if seg]
    if not segments:
        return None
    parent_path = "/" + "/".join(segments[:-1])
    parent = normalize_url(urlunsplit((parts.scheme, parts.netloc, parent_path, "", "")))
    if _host(parent) != root_host:
        return None
    return parent


def _registrable_domain(host: str) -> str:
    parts = [p for p in (host or "").split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net", "gov", "edu", "ac"} and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _same_site(url: str, host: str) -> bool:
    candidate = _host(url)
    if not candidate or not host:
        return False
    if candidate == host:
        return True
    return _registrable_domain(candidate) == _registrable_domain(host)


@dataclass(slots=True)
class SitePage:
    url: str
    title: str
    markdown: str
    parent: str | None
    depth: int
    origin: str = "web_crawl"
    root: str | None = None

    def as_doc(self, source_id: str) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title or self.url,
            "markdown": self.markdown,
            "origin": self.origin,
            "kind": "web",
            "provider": "wigolo_crawl",
            "source_id": source_id,
            "crawl_root": self.root,
            "crawl_parent": self.parent,
            "crawl_depth": self.depth,
        }


@dataclass(slots=True)
class UrlNode:
    url: str
    root: str
    parent: str | None
    children: list[str] = field(default_factory=list)
    depth: int = 0


class SiteTree:
    """URL hierarchy graph: root / parent / child / grandchild, navigable to and fro, depth <= max_depth."""

    def __init__(self, root: str, max_depth: int = MAX_CRAWL_DEPTH) -> None:
        self.root = normalize_url(root)
        self.root_host = _host(self.root)
        self.max_depth = max(0, min(max_depth, MAX_CRAWL_DEPTH))
        self.nodes: dict[str, UrlNode] = {self.root: UrlNode(url=self.root, root=self.root, parent=None, depth=0)}

    def add(self, url: str, parent: str | None = None, depth: int | None = None) -> UrlNode | None:
        norm = normalize_url(url)
        if not norm or not _same_site(norm, self.root_host):
            return None
        resolved_parent = self._resolve_parent(norm, parent)
        node = self.nodes.get(norm)
        new_depth = self._depth_of(norm, resolved_parent, depth)
        if node is None:
            node = UrlNode(url=norm, root=self.root, parent=resolved_parent, depth=new_depth)
            self.nodes[norm] = node
        else:
            if resolved_parent and not node.parent and norm != self.root:
                node.parent = resolved_parent
            if new_depth < node.depth or (depth is not None and new_depth < node.depth):
                node.depth = new_depth
        if resolved_parent and resolved_parent in self.nodes and norm not in self.nodes[resolved_parent].children:
            self.nodes[resolved_parent].children.append(norm)
        self._reclamp_depths()
        return node

    def add_edge(self, parent: str, child: str) -> None:
        parent_node = self.add(parent)
        base_depth = parent_node.depth if parent_node else 0
        if base_depth >= self.max_depth:
            return
        self.add(child, parent=parent, depth=base_depth + 1)

    def _resolve_parent(self, url: str, parent: str | None) -> str | None:
        if url == self.root:
            return None
        if parent:
            norm_parent = normalize_url(urljoin(url, parent))
            if _same_site(norm_parent, self.root_host) and norm_parent != url:
                self._ensure(norm_parent)
                return norm_parent
        inferred = url_path_parent(url, self.root_host)
        if inferred and inferred != url:
            self._ensure(inferred)
            return inferred
        return self.root

    def _ensure(self, url: str) -> None:
        if url not in self.nodes and _same_site(url, self.root_host):
            self.add(url)

    def _depth_of(self, url: str, parent: str | None, depth: int | None) -> int:
        if url == self.root:
            return 0
        if parent and parent in self.nodes:
            return max(1, min(self.nodes[parent].depth + 1, self.max_depth))
        if depth is not None and depth >= 0:
            return max(0, min(int(depth), self.max_depth))
        return max(1, min(len(_path_segments(url)) - len(_path_segments(self.root)) or 1, self.max_depth))

    def _reclamp_depths(self) -> None:
        for node in self.nodes.values():
            if node.url == self.root:
                node.depth = 0
            elif node.parent and node.parent in self.nodes:
                node.depth = max(1, min(self.nodes[node.parent].depth + 1, self.max_depth))
            else:
                node.depth = max(1, min(node.depth, self.max_depth))

    def node(self, url: str) -> UrlNode | None:
        return self.nodes.get(normalize_url(url))

    def parent_of(self, url: str) -> str | None:
        node = self.node(url)
        return node.parent if node else None

    def root_of(self, url: str) -> str | None:
        node = self.node(url)
        return node.root if node else None

    def children_of(self, url: str) -> list[str]:
        node = self.node(url)
        return list(node.children) if node else []

    def grandchildren_of(self, url: str) -> list[str]:
        out: list[str] = []
        for child in self.children_of(url):
            out.extend(self.children_of(child))
        return out

    def ancestors(self, url: str) -> list[str]:
        chain: list[str] = []
        current = self.parent_of(url)
        seen: set[str] = set()
        while current and current not in seen:
            chain.append(current)
            seen.add(current)
            current = self.parent_of(current)
        return chain

    def descendants(self, url: str) -> list[str]:
        out: list[str] = []
        stack = list(self.children_of(url))
        seen: set[str] = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            out.append(current)
            stack.extend(self.children_of(current))
        return out

    def siblings(self, url: str) -> list[str]:
        parent = self.parent_of(url)
        if not parent:
            return []
        norm = normalize_url(url)
        return [c for c in self.children_of(parent) if c != norm]

    def to_root(self, url: str) -> list[str]:
        return list(reversed(self.ancestors(url))) + [normalize_url(url)]

    def to_parent(self, url: str) -> str | None:
        return self.parent_of(url)

    def prune_to_depth(self, max_depth: int) -> None:
        cap = max(0, min(max_depth, MAX_CRAWL_DEPTH))
        self.max_depth = cap
        for node in list(self.nodes.values()):
            if node.depth > cap:
                for parent in list(self.nodes.values()):
                    if node.url in parent.children:
                        parent.children.remove(node.url)
                del self.nodes[node.url]
        self._reclamp_depths()

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "max_depth": self.max_depth,
            "nodes": [
                {"url": n.url, "root": n.root, "parent": n.parent, "children": list(n.children), "depth": n.depth}
                for n in self.nodes.values()
            ],
        }


@dataclass(slots=True)
class _RawPage:
    url: str
    title: str
    markdown: str
    parent: str | None
    depth: int | None
    child_urls: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CrawlResult:
    root_url: str
    pages: list[SitePage]
    tree: SiteTree
    map_urls: list[str]
    degraded: list[str]


class SiteCrawler:
    """Crawl a chosen resource recursively + in parallel to max_depth, tracking a URL tree, until sufficient."""

    def __init__(self, wigolo: WigoloClient, model: Any | None = None, concurrency: int = 4) -> None:
        self.wigolo = wigolo
        self.model = model
        self.concurrency = max(1, concurrency)

    async def crawl_best(
        self,
        seed_url: str,
        max_depth: int,
        max_pages: int,
        include_patterns: list[str] | None = None,
        exclude_patterns: list[str] | None = None,
        question: str | None = None,
        max_rounds: int = 1,
        scrape_parallel: bool = True,
    ) -> CrawlResult:
        root = normalize_url(seed_url)
        depth_cap = max(0, min(max_depth, MAX_CRAWL_DEPTH))
        tree = SiteTree(root, max_depth=depth_cap)
        seed_host = _host(root)
        degraded: list[str] = []
        if not self.wigolo.enabled:
            return CrawlResult(root, [], tree, [root], ["crawl_wigolo_unavailable"])

        collected: dict[str, SitePage] = {}
        rounds = max(1, max_rounds)
        for _ in range(rounds):
            wigolo_depth = min(depth_cap, 5)
            raw = await self.wigolo.crawl(
                url=root,
                max_depth=wigolo_depth,
                max_pages=max_pages,
                extract_links=True,
                include_patterns=include_patterns,
                exclude_patterns=exclude_patterns,
            )
            raw_pages = self._pages(raw)
            map_urls = self._map_urls(raw)
            if not raw_pages and not map_urls:
                fallback = await self._crawl4ai_fallback(root, depth_cap, max_pages)
                if fallback:
                    raw_pages = fallback
                    degraded.append("crawl4ai_fallback")
                elif "crawl_empty" not in degraded:
                    degraded.append("crawl_empty")
            self._absorb(tree, seed_host, raw_pages, map_urls, depth_cap)
            for page in raw_pages:
                if not _same_site(page.url, seed_host):
                    continue
                collected.setdefault(page.url, self._site_page(page, root, tree))
            if scrape_parallel:
                await self._scrape_missing(tree, collected, root, seed_host, max_pages, depth_cap)
            if question and rounds > 1 and await self._sufficient(question, list(collected.values())):
                break

        tree.prune_to_depth(depth_cap)
        pages = sorted(collected.values(), key=lambda p: (p.depth, p.url))
        pages = [p for p in pages if p.depth <= depth_cap][:max_pages]
        return CrawlResult(root, pages, tree, sorted(tree.nodes.keys()), sorted(set(degraded)))

    def _site_page(self, page: _RawPage, root: str, tree: SiteTree) -> SitePage:
        node = tree.node(page.url)
        depth = node.depth if node else max(0, len(_path_segments(page.url)) - len(_path_segments(root)))
        parent = node.parent if node else page.parent
        return SitePage(
            url=page.url,
            title=page.title,
            markdown=page.markdown,
            parent=parent,
            depth=depth,
            root=root,
        )

    def _absorb(self, tree: SiteTree, seed_host: str, raw_pages: list[_RawPage], map_urls: list[str], depth_cap: int) -> None:
        for url in map_urls:
            norm = normalize_url(url)
            if _same_site(norm, seed_host):
                tree.add(norm)
        for page in raw_pages:
            tree.add(page.url, parent=page.parent, depth=page.depth)
            for child in page.child_urls:
                norm = normalize_url(urljoin(page.url, child))
                if _same_site(norm, seed_host):
                    tree.add_edge(page.url, norm)
        tree.prune_to_depth(depth_cap)

    async def _scrape_missing(
        self, tree: SiteTree, collected: dict[str, SitePage], root: str, seed_host: str, max_pages: int, depth_cap: int
    ) -> None:
        known = set(collected)
        skip_markers = (
            "action=edit",
            "action=history",
            "action=info",
            "special:userlogin",
            "special:createaccount",
            "special:random",
            "special:citethispage",
        )
        pending = [
            u for u in tree.nodes
            if u not in known
            and _same_site(u, seed_host)
            and u != root
            and not any(m in u.lower() for m in skip_markers)
            and tree.node(u) is not None
            and tree.node(u).depth <= depth_cap
        ]
        budget = max(0, max_pages - len(collected))
        if not pending or budget <= 0:
            return
        semaphore = asyncio.Semaphore(self.concurrency)

        async def scrape(url: str) -> SitePage | None:
            async with semaphore:
                fetched = await self.wigolo.fetch(url)
            if not fetched or not str(fetched.get("markdown") or "").strip():
                return None
            node = tree.node(url)
            return SitePage(
                url=url,
                title=str(fetched.get("title") or url),
                markdown=str(fetched.get("markdown") or ""),
                parent=node.parent if node else None,
                depth=node.depth if node else max(0, len(_path_segments(url))),
                root=root,
            )

        results = await asyncio.gather(*(scrape(u) for u in pending[:budget]), return_exceptions=True)
        for result in results:
            if isinstance(result, SitePage):
                collected.setdefault(result.url, result)

    async def _crawl4ai_fallback(self, root: str, max_depth: int, max_pages: int) -> list[_RawPage]:
        try:
            from crawl4ai import AsyncWebCrawler, BFSDeepCrawlStrategy, BrowserConfig, CrawlerRunConfig
            from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator
        except ImportError:
            return []
        try:
            browser_cfg = BrowserConfig(
                browser_type="chromium",
                headless=True,
                extra_args=["--no-sandbox"],
                chrome_channel="chrome",
            )
            strategy = BFSDeepCrawlStrategy(max_depth=min(max_depth, 5), include_external=False, max_pages=min(max_pages, 16))
            config = CrawlerRunConfig(
                deep_crawl_strategy=strategy,
                wait_until="domcontentloaded",
                page_timeout=600000,
                delay_before_return_html=2.0,
                excluded_tags=["script", "style", "noscript", "code", "svg"],
                markdown_generator=DefaultMarkdownGenerator(),
            )
            async with AsyncWebCrawler(config=browser_cfg) as crawler:
                results = await crawler.arun(url=root, config=config)
        except Exception as exc:  # noqa: BLE001
            logger.warning("crawl4ai fallback failed: %s", exc)
            return []
        seed_host = _host(root)
        out: list[_RawPage] = []
        for result in results or []:
            url = normalize_url(str(getattr(result, "url", "") or ""))
            if not url or not _same_site(url, seed_host):
                continue
            if not bool(getattr(result, "success", True)):
                continue
            markdown_obj = getattr(result, "markdown", "") or ""
            markdown = getattr(markdown_obj, "raw_markdown", None) or (markdown_obj if isinstance(markdown_obj, str) else "")
            links = getattr(result, "links", {}) or {}
            internal = links.get("internal") or []
            child_urls = [str(u.get("href")) for u in internal if isinstance(u, dict) and u.get("href")]
            child_urls += [str(u) for u in internal if isinstance(u, str)]
            out.append(
                _RawPage(
                    url=url,
                    title=str(getattr(result, "title", "") or ""),
                    markdown=str(markdown or ""),
                    parent=None,
                    depth=None,
                    child_urls=child_urls,
                )
            )
        return out

    async def fetch_rendered_markdown(self, url: str, max_chars: int = 30000) -> dict[str, Any] | None:
        """Render a JS/SPA page with Crawl4AI (Chrome) and return clean markdown + title."""
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
            from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator
        except ImportError:
            return None
        try:
            browser_cfg = BrowserConfig(
                browser_type="chromium",
                headless=True,
                extra_args=["--no-sandbox"],
                chrome_channel="chrome",
            )
            config = CrawlerRunConfig(
                wait_until="domcontentloaded",
                page_timeout=30000,
                delay_before_return_html=3.0,
                excluded_tags=["script", "style", "noscript", "code", "svg"],
                markdown_generator=DefaultMarkdownGenerator(),
            )
            async with AsyncWebCrawler(config=browser_cfg) as crawler:
                res = await crawler.arun(url=url, config=config)
        except Exception as exc:  # noqa: BLE001
            logger.warning("crawl4ai single fetch failed (%s): %s", url, exc)
            return None
        if not res or not getattr(res, "success", False):
            return None
        markdown_obj = getattr(res, "markdown", "") or ""
        markdown = getattr(markdown_obj, "raw_markdown", None) or (markdown_obj if isinstance(markdown_obj, str) else "")
        markdown = sanitize_markdown(str(markdown or "")).text
        if len(markdown) < 120 and getattr(res, "html", None):
            markdown = distill_html(str(res.html), url=url).text
        if not markdown:
            return None
        title = ""
        metadata = getattr(res, "metadata", None) or {}
        if isinstance(metadata, dict):
            title = str(metadata.get("title") or "")
        return {
            "url": url,
            "title": title or url,
            "markdown": markdown[:max_chars],
        }

    async def _sufficient(self, question: str, pages: list[SitePage]) -> bool:
        if not self.model or not getattr(self.model, "enabled", False):
            return False
        excerpts = "\n\n".join(f"[{p.url}] {p.title}\n{p.markdown[:1200]}" for p in pages[:12])[:12000]
        data = await self.model.complete_json(
            [
                {"role": "system", "content": load_prompt("crawl_sufficiency", _SUFFICIENT_SYSTEM)},
                {"role": "user", "content": f"<question>\n{question[:1000]}\n</question>\n\n<excerpts>\n{excerpts}\n</excerpts>"},
            ],
            temperature=0.0,
            max_tokens=200,
        )
        return bool(data and data.get("sufficient") is True)

    def _pages(self, raw: Any) -> list[_RawPage]:
        items: list[Any] = []
        if isinstance(raw, dict):
            for key in ("pages", "results", "documents"):
                if isinstance(raw.get(key), list):
                    items = raw[key]
                    break
        elif isinstance(raw, list):
            items = raw
        out: list[_RawPage] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = _first(item, _URL_KEYS)
            if not url:
                continue
            url = normalize_url(str(url))
            parent = _first(item, _PARENT_KEYS)
            depth_raw = _first(item, _DEPTH_KEYS)
            try:
                depth = int(depth_raw) if depth_raw is not None else None
            except (TypeError, ValueError):
                depth = None
            child_urls = _first(item, _CHILD_KEYS) or []
            if isinstance(child_urls, dict):
                child_urls = list(child_urls.values())
            child_urls = [str(c) for c in child_urls if isinstance(c, str)]
            out.append(
                _RawPage(
                    url=url,
                    title=str(_first(item, _TITLE_KEYS) or ""),
                    markdown=str(_first(item, _MARKDOWN_KEYS) or ""),
                    parent=normalize_url(urljoin(url, str(parent))) if parent else None,
                    depth=depth,
                    child_urls=child_urls,
                )
            )
        return out

    def _map_urls(self, raw: Any) -> list[str]:
        if isinstance(raw, dict) and isinstance(raw.get("urls"), list):
            return [str(u) for u in raw["urls"] if isinstance(u, str)]
        return []
