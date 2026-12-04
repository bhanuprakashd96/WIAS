from __future__ import annotations

from app.site_crawler import (
    MAX_CRAWL_DEPTH,
    SiteCrawler,
    SiteTree,
    normalize_url,
    url_path_parent,
)


def test_max_crawl_depth_is_10():
    assert MAX_CRAWL_DEPTH == 10
    t = SiteTree("https://x.com/", max_depth=10)
    assert t.max_depth == 10
    t2 = SiteTree("https://x.com/", max_depth=99)
    assert t2.max_depth == MAX_CRAWL_DEPTH


def test_normalize_url_strips_www_tracking_slash_fragment():
    assert normalize_url("https://www.Micron.com/about/careers/") == "https://micron.com/about/careers"
    assert normalize_url("https://x.com/a?utm_source=t&x=1#frag") == "https://x.com/a?x=1"
    assert normalize_url("https://micron.com/about/careers") == normalize_url("https://www.micron.com/about/careers/")


def test_url_path_parent():
    assert url_path_parent("https://x.com/a/b/c", "x.com") == "https://x.com/a/b"
    assert url_path_parent("https://x.com/", "x.com") is None
    assert url_path_parent("https://x.com/a", "x.com") == "https://x.com"
    assert url_path_parent("https://other.com/a/b", "x.com") is None


def _tree():
    t = SiteTree("https://www.micron.com/about/careers", max_depth=10)
    t.add("https://micron.com/about/careers/jobs", parent="https://www.micron.com/about/careers")
    t.add("https://micron.com/about/careers/jobs/ai-engineer", parent="https://micron.com/about/careers/jobs")
    t.add("https://micron.com/about/careers/jobs/ai-engineer/apply", parent="https://micron.com/about/careers/jobs/ai-engineer")
    return t


def test_root_child_grandchild_and_to_and_fro():
    t = _tree()
    root = "https://micron.com/about/careers"
    jobs = "https://micron.com/about/careers/jobs"
    grand = "https://micron.com/about/careers/jobs/ai-engineer"
    apply = "https://micron.com/about/careers/jobs/ai-engineer/apply"
    assert t.root == root
    assert t.parent_of(jobs) == root
    assert t.parent_of(grand) == jobs
    assert grand in t.children_of(jobs)
    assert jobs in t.children_of(root)
    assert grand in t.grandchildren_of(root)
    assert t.root_of(grand) == root
    assert t.ancestors(apply) == [grand, jobs, root]
    assert t.to_root(apply) == [root, jobs, grand, apply]
    assert t.to_parent(apply) == grand
    assert jobs in t.ancestors(apply)
    assert apply in t.descendants(root)
    assert grand in t.descendants(jobs)


def test_parent_inference_from_url_path():
    t = SiteTree("https://x.com/a")
    t.add("https://x.com/a/b/c/d/e")  # no explicit parent
    assert t.parent_of("https://x.com/a/b/c/d/e") == "https://x.com/a/b/c/d"
    assert t.node("https://x.com/a/b").url == "https://x.com/a/b"


def test_external_domain_rejected():
    t = SiteTree("https://x.com/a")
    assert t.add("https://evil.com/x", parent="https://x.com/a") is None
    assert all(_host(x) == "x.com" for x in t.nodes)


def _host(u):
    from urllib.parse import urlsplit
    return (urlsplit(u).hostname or "").removeprefix("www.")


def test_cycle_safe():
    t = SiteTree("https://x.com/a")
    t.add("https://x.com/a/b", parent="https://x.com/a")
    t.node("https://x.com/a").parent = "https://x.com/a/b"
    assert len(t.ancestors("https://x.com/a/b")) <= len(t.nodes)
    assert len(t.descendants("https://x.com/a")) <= len(t.nodes)


def test_depth_clamped_to_cap_and_pruned():
    t = SiteTree("https://x.com", max_depth=10)
    cur = "https://x.com"
    for i in range(1, 20):
        child = f"https://x.com/{'/'.join(['n'] * i)}"
        t.add(child, parent=cur, depth=i)
        cur = child
    assert all(n.depth <= 10 for n in t.nodes.values())
    t.prune_to_depth(3)
    assert all(n.depth <= 3 for n in t.nodes.values())


def test_as_dict_shape():
    t = _tree()
    d = t.as_dict()
    assert d["root"] == "https://micron.com/about/careers"
    assert d["max_depth"] == 10
    assert isinstance(d["nodes"], list) and d["nodes"]
    node = d["nodes"][0]
    assert {"url", "root", "parent", "children", "depth"} <= set(node)


class FakeWigolo:
    enabled = True

    def __init__(self, pages):
        self.pages = pages
        self.fetched = []

    async def crawl(self, url, **kwargs):
        return self.pages

    async def fetch(self, url):
        self.fetched.append(url)
        return {"url": url, "title": "x", "markdown": "some real content here for extraction"}


async def test_site_crawler_builds_tree_and_parallel_scrapes():
    root = "https://micron.com/about/careers"
    pages = [
        {"url": root, "title": "Careers", "markdown": "root", "links": [root + "/jobs", root + "/locations"], "depth": 0},
        {"url": root + "/jobs", "title": "Jobs", "markdown": "jobs", "parent": root, "depth": 1, "links": [root + "/jobs/ai-engineer"]},
    ]
    crawler = SiteCrawler(FakeWigolo(pages), model=None, concurrency=4)
    result = await crawler.crawl_best(root, max_depth=10, max_pages=40, scrape_parallel=True)
    assert result.root_url == root
    assert result.tree.root == root
    urls = result.tree.nodes.keys()
    assert root + "/jobs" in urls
    assert root + "/jobs/ai-engineer" in urls
    assert root + "/locations" in urls
    assert result.tree.parent_of(root + "/jobs/ai-engineer") == root + "/jobs"
    assert result.tree.grandchildren_of(root)
    assert any(p.url == root + "/jobs" for p in result.pages)


async def test_crawl_depth_capped_at_10():
    crawler = SiteCrawler(FakeWigolo([]), model=None)
    result = await crawler.crawl_best("https://x.com", max_depth=99, max_pages=5)
    assert result.tree.max_depth == 10


async def test_wigolo_unavailable_degrades():
    class Disabled:
        enabled = False
    result = await SiteCrawler(Disabled()).crawl_best("https://x.com", max_depth=10, max_pages=5)
    assert "crawl_wigolo_unavailable" in result.degraded
