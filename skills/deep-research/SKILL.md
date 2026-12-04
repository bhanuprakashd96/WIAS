---
name: deep-research
task_type: research_qa
autonomy: A4
subagent: ResearchSubagent
tools:
  - wigolo
  - crawl4ai
  - ddgs
  - browser_use
  - browserskill
  - trafilatura
  - media_search
  - json_render_catalog
description: Multi-source cited web research, comparison, technical architecture analysis, and list extraction with mandatory BLUF Inverted Pyramid structure, tables, Mermaid diagrams, analytics charts, and relevant images/videos/PDFs.
---

# Deep Research Skill

## When Selected
Use for informational, analytical, comparative, architectural, or multi-item lookup queries where no mutation/booking is requested.

## Procedure
1. **Plan Subqueries & Geo:** `planner.plan()` generates targeted subqueries; `coverage.query_country()` avoids local geo skew on global English queries.
2. **Parallel Multi-Engine Search:** Run `WigoloProvider`, `DuckDuckGoProvider`, `Crawl4aiSearchProvider`, and fallback `BrowserUseSearchProvider` concurrently.
3. **Fetch, Distill & Sanitize:** Fetch top candidates, retry SPA shells with `render_js="always"` -> `Crawl4AI`, strip hidden DOM/prompt-injection directives via `sanitizer.py`.
4. **Coverage & Recursive Deepening:** Audit `CoverageLedger` (`evaluate_coverage()`); invoke `SiteCrawler` / `BrowserNavigator` when required facets remain missing.
5. **Attach Media:** Run `media_search.attach_relevant_media()` to retrieve high-relevance images, videos, and PDFs/docs (`relevance >= 0.42`).
6. **Markdown Synthesis:** Use `ResponsePlanner` to select answer sections and render evidence-grounded Markdown. Omit unsupported tables, diagrams, and charts; the chat UI displays the response as plain Markdown text.
