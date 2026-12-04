---
name: recursive-crawl
task_type: recursive_crawl
autonomy: A4
subagent: RecursiveCrawlerSubagent
tools:
  - crawl4ai_bfs
  - wigolo_crawl
  - browser_navigator
  - coverage_ledger
  - plasmate_som
description: Goal-driven recursive site crawler that iteratively traverses child paths and paginated views (`Next`, `Load More`) until user criteria / `CoverageLedger` facets are met or budgets cap out.
---

# Recursive Goal-Driven Crawl Skill

## When Selected
User asks to recursively crawl a domain/section (`site`, `all pages`, `every job`, `paginate through`) until a completeness goal or item quota is satisfied.

## Procedure
1. **Normalize Root & Boundary:** Constrain traversal to registered domain + sibling subdomains (`_same_site()`); respect `robots`/blocklist and `SDBVerifier`.
2. **Iterative Convergence Loop:**
   - Round `k`: crawl pending frontier batch (`CUGA`-style read-only XHR JSON API shortcut when clean public endpoints appear -> `Wigolo` map/crawl -> `Crawl4AI BFSDeepCrawlStrategy` -> `BrowserNavigator` pagination clicker with Playwright `expect_download()` for attached docs).
   - Distill content (`Trafilatura` / `Plasmate` SOM when available), strip hidden DOM/injections (`sanitize_markdown()`), and guard pagination with a `3`-strike Trajectory Fingerprint loop breaker + SQLite step checkpoints for `429`/restart recovery.
   - Deduplicate by canonical URL + content SHA-256 hash.
   - Check `CoverageLedger` + LLM goal checker: stop if target items/facets are satisfied, frontier is empty, or max budget/depth is reached.
3. **Artifact Output:** Emit structured table/clusters in chat AND optionally save consolidated `.md` / `.json` export under `data/exports/`.
