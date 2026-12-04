---
name: url-scrape-markdown
task_type: scrape_to_md
autonomy: A4
subagent: ScrapeExportSubagent
tools:
  - wigolo_fetch
  - crawl4ai
  - browser_navigator
  - trafilatura
  - markitdown
  - sanitizer
description: Explicitly extract and clean web page or PDF/document content from user-supplied URLs and persist a downloadable Markdown (`.md`) file with metadata frontmatter.
---

# Explicit URL Scrape-to-Markdown Skill

## When Selected
User provides explicit `http(s)://` URL(s) with instructions such as "scrape this link", "extract content from URL", or "save to `.md` / markdown file".

## Procedure
1. **Validate Target URL (`SDBVerifier`):** Verify HTTP(S) scheme, SSRF protection, and `safety.domain_blocked(url)`.
2. **Tiered Extraction Cascade:**
   - If URL ends in `.pdf`, `.docx`, `.pptx`, `.xlsx`: download safely within size limit and convert via `markitdown.MarkItDown` (`convert_document_to_markdown()`).
   - Else try `wigolo.fetch(url, render_js="always")`, falling back to `Crawl4AI` (`fetch_rendered_markdown()`), and `BrowserNavigator` (Steel CDP / `browser-use`) for JS-gated portals.
3. **DOM Distillation & Injection Shield:** Clean HTML comments, nav/footer clutter, hidden DOM text, and indirect prompt injections via `distill_html()` / `sanitize_markdown()`.
4. **Structured Output & File Export:** Write clean Markdown with YAML frontmatter (`title`, `source_url`, `fetched_at`, `sha256`) to `data/exports/<run_id>/<slug>.md`, return preview in chat, and expose a **Download `.md`** button (`GET /v1/exports/{export_id}`).
