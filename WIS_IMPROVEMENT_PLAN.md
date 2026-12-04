# WIS Improvement Plan — State-of-the-Art Roadmap

**Date:** 2026-11-28  
**Benchmark Reference:** [`steel-dev/awesome-web-agents`](https://github.com/steel-dev/awesome-web-agents) + WIS architecture specs (`system_design.md`, `system_stack.md`, `TDD.md`) vs. current codebase (`services/api/app/`).

---

## 1. Executive Summary

WIS already has strong architectural foundations on paper (SDB proposer/verifier/commit/reject, append-only `run_events`, multi-provider `WebSearchRouter`, LightRAG DKG, Guardrails AI, `ResourceSelector`, `SiteCrawler`, `BrowserNavigator`). However, auditing the running system and comparing it against SOTA tooling in `steel-dev/awesome-web-agents` reveals **major gaps between design and implementation**, plus **missing capabilities** required to make WIS fast, deterministic, deeply grounded, and production-grade.

### Current Reality Check (Observed Today)
- **What we just fixed:** `source_id="None"` bug in `ResourceSelector`, premature Round 1 loop exit, `wigolo.fetch` missing `render_js="always"`, `wigolo.crawl(max_depth=10)` exceeding wigolo's `maximum: 5` schema, `SiteCrawler._same_site()` blocking sibling subdomains (`micron.com` → `careers.micron.com`), `tokens()` dropping 2-char keywords like `ai`/`ml`, missing `crawl4ai`/`browser-use` runtime packages, no parallel alternative search engines (`Crawl4aiSearchProvider` via Yahoo/Brave + `BrowserUseSearchProvider`), and `LLM.complete_json()` hanging on `response_format={"type": "json_object"}` retries.
- **What is still missing or shallow:** true DOM/SOM observation compression, reusable action caching, Steel-backed isolated browser sessions, Playwright-level trace debugging, an actual evaluation suite (`evals/` is currently empty), SDB enforcement in runtime code, temporal/durable execution, multimodal media anchors, and real-time DKG/contradiction enforcement.

---

## 2. Audit of Current Gaps, Issues, Bugs & Limitations

| Area | Current State in Codebase | Gap / Bug / Limitation | Impact |
|---|---|---|---|
| **1. Evaluation & Benchmarks (`evals/`)** | `evals/` directory is **empty**; only 54 unit tests exist in `services/api/tests/`. | Zero golden-set accuracy/latency/cost benchmarks; no regression gate on live sites or drifting UIs. | Regressions (like `source_id=None`, `max_depth=10`, or Yahoo/Bing poisoning) reach runtime undetected. |
| **2. Browser Session Substrate** | `BrowserNavigator` and `Crawl4aiSearchProvider` spawn fresh headless Chrome processes per call (`--no-sandbox`), no session reuse, no live-view/human-takeover handoff, no per-profile cookies/proxy isolation. | High cold-start latency (~3–6 s per browser launch), no persistent authenticated sessions, no live takeover when hitting CAPTCHAs/2FA. | Slow runs, brittle multi-step navigation, impossible to hand off login/CAPTCHA gates to a human cleanly. |
| **3. Page Representation / Token Waste** | Raw markdown up to `30,000` chars (`_is_spa_shell` + `excluded_tags` helps, but still raw markdown); `ClaimExtractor` and `_synthesize` truncate to `15,000` / `8,000` chars. | No **Semantic Object Model (SOM)** or DOM distillation; large pages burn tokens on nav/footer/facets and lose items past char limits. | High latency (`deeprelay` > 60 s on large syntheses), missed items below the fold or past char cutoffs. |
| **4. No Action/Site Memory or Replay** | Every query re-discovers how to search/paginate a portal (e.g. Eightfold on `careers.micron.com`) from scratch via LLM steps. | No self-healing deterministic replay or compiled site adapters; repeats 6–10 LLM browser steps on recurring sites. | ~25–60 s and unnecessary LLM cost on every repeat query to known portals. |
| **5. SDB & Policy Engine Missing in Runtime** | `system_design.md` defines SDB (`PROPOSER → VERIFIER → COMMIT → REJECT`) and `PolicyEngine` (`direct/verify/sandbox/clarify/approve/abstain`), but `services/api/app/` has no `sdb.py` or `policy.py`. | `BrowserNavigator` relies solely on prompt rules ("do NOT submit forms") rather than deterministic network/action interception. | Write path (A3/A5) cannot safely ship without runtime SDB + HTTP-method interception. |
| **6. Prompt Injection & Untrusted Content Sanitization** | `SafetyGate` only runs `guardrails-ai` `nsfw_text` + domain blocklist (`safety.py`). `WIS_GUARDRAILS_ENABLED=false` in `.env`. | No indirect prompt-injection filter, PII masker, or hidden-text/CSS-hidden-element stripper before fetched DOM/markdown enters LLM prompts. | Untrusted web pages can inject instructions into `ResourceSelector`, `BrowserNavigator`, and `_synthesize`. |
| **7. Search Diversity & Coverage Ledger** | `WebSearchRouter` runs `wigolo`, `ddgs`, `crawl4ai` (Yahoo/Brave), `browser_use`. `WIS_SEARCH_COUNTRY=in` skews global queries. `dkg_enabled=false`. | No semantic/neural search (`Exa` / `Jina` / `SearXNG` locally exposed), no per-query geo override, and no ledger tracking *which sub-questions/facets are covered vs missing*. | Geo-skewed results (e.g. India-only Micron roles when user wanted global), and shallow single-pass coverage. |
| **8. Verification & Fidelity Gates** | `engine.py` uses lexical `_best_anchor()` / `_supporting()` token overlap (`engine.py:65-106`) and doesn't verify claims against an NLI/LLM contradiction graph or re-synthesize if `tables` are empty. | Lexical overlap can anchor a claim to an unrelated paragraph sharing 2 keywords; `contradictions` array in `ClaimCluster` is always `[]` (never populated). | Inflated `verified` claim counts (`run_77859ad19b67` reported `10/10 verified` while answering "no jobs found"). |
| **9. Durability & Concurrency** | `RunEngine` uses in-memory `asyncio.Task` dict (`_tasks`) + SQLite polling; no Temporal, no per-domain rate limiter, no `Budget` enforcement object. | Server restart kills in-flight runs (`stale after restart`); parallel `browser_use` + `crawl4ai` + `wigolo` have no shared token/cost/time budget governor. | Runs can exceed 180 s (as seen in `run_45329e1813d4` synthesis retries) with no budget preemption. |
| **10. Observability & Trace Replay** | Logs go to stdout (`uvicorn`) and `run_events` JSON; no OpenTelemetry traces, no Playwright/Browser-Use action recordings or screenshots. | Debugging why `browser_use` timed out or which DOM element it clicked requires manual reproduction. | Slow MTTR on browser/extraction failures. |
| **11. Multimodal & Document Pipeline** | `url_pdf.py` exists (`WeasyPrint` export), no `Docling`/`MarkItDown` ingestion, no `ffmpeg`/`faster-whisper` media anchors, no Set-of-Mark visual grounding. | PDFs, charts, video/audio, and canvas-rendered tables cannot be extracted with byte/bbox/timestamp anchors. | Blind on PDF annual reports, job brochures, and video briefings. |

---

## 3. State-of-the-Art Capabilities from `awesome-web-agents` to Adopt

### 3.1 Browser Infrastructure & Stealth (`Steel.dev`, `Clawbrowser`, `invisible-playwright`)
- **Adopt [Steel Browser (`steel-dev/steel-browser`, Apache-2.0)](https://github.com/steel-dev/steel-browser)** as the unified headless browser substrate replacing ad-hoc Chromium launches across `Crawl4aiSearchProvider`, `SiteCrawler`, and `BrowserNavigator`:
  - Provides **persistent CDP browser sessions**, **cookie/profile isolation**, **built-in live view** (for human takeover on CAPTCHA/login per `system_design.md §6.7`), and **session recording**.
  - Fits the 31 GB free disk constraint via a single shared Steel container/process instead of spawning multiple Chrome instances.
- **Evaluate [`invisible-playwright`](https://github.com/feder-cr/invisible_playwright) / [`Clawbrowser`](https://clawbrowser.ai)** for sites that block standard Playwright/Chromium despite `patchright` (e.g., LinkedIn, Indeed, Glassdoor, Cloudflare Turnstile).

### 3.2 Coverage-Audited Deep Research (`Atlas`, `Zoom Search`, `Caesar`)
- **Adopt patterns from [`steel-dev/atlas`](https://github.com/steel-dev/atlas)** (Steel's open-source deep research harness):
  - **Ledger-based coverage audits:** Maintain an explicit `CoverageLedger` per run tracking every required facet of the user's question (for `"Micron AI jobs with locations and requirements"`: `[title, location, job_id, requirements, apply_url]` across geographies). Do not enter synthesis until either all ledger slots meet a threshold or max budget is hit.
  - **Pluggable search + Steel-backed fetch:** Route `site:` / deep queries to browser-backed SERPs (`Crawl4ai`/`Yahoo`, `Exa.ai` MCP/API, `SearXNG`) and dynamically disable/penalize providers that return off-topic domains (e.g. `wigolo` returning travel blogs).
- **Adopt [`Zoom Search`](https://github.com/goofrey/zoom-search) patterns** (OSS): automatic **source-domain zoom-in** (once an authoritative domain like `careers.micron.com` or `sec.gov` is spotted, rewrite follow-up queries to zoom into subpaths `/careers/job/` and pagination endpoints) and **structured sourced outputs**.
- **Adopt [`Caesar`](https://github.com/jasonzliang/caesar-agent) adversarial redrafting**: add a lightweight verifier pass before publishing (`verify` stage) that checks every table row and claim against raw evidence and strips/downgrades unsupported claims.

### 3.3 High-Efficiency DOM Representation (`Plasmate`, `Agent-E`, `WebTaskBench`)
- **Adopt [`Plasmate` (Rust, Apache-2.0)](https://github.com/plasmate-labs/plasmate)** or **HTML DOM Distillation ([`Agent-E`](https://github.com/EmergenceAI/Agent-E))** to convert verbose HTML into a compact **Semantic Object Model (SOM)** (Plasmate achieves ~17.5x token compression vs raw HTML per `WebTaskBench`).
  - Why it fixes WIS's synthesis latency: instead of feeding `30,000` chars of noisy markdown per page into `_synthesize()`, SOM/distilled JSON keeps `1,500–2,500` tokens of pure structured content (headings, tables, list items, job cards, requirements), cutting LLM synthesis time from `>60s` to `<10s` and eliminating JSON parse timeouts.

### 3.4 Self-Healing Action Cache & Compiled Site Adapters (`Lumen`, `Webcmd`, `Webagent-cloud`)
- **Adopt [`Webcmd`](https://github.com/agentrhq/webcmd) / [`Lumen`](https://github.com/omxyz/lumen) action-caching pattern**:
  - When `BrowserNavigator` (`browser-use`) succeeds on a recurring site pattern (e.g. `careers.micron.com`, `*.eightfold.ai`, `*.myworkdayjobs.com`, `*.greenhouse.io`), record the verified navigation steps / JSON API endpoints / CSS selectors into a **versioned Skill Cache** (`skills` table in `TDD.md`).
  - Future queries on the same ATS platform replay deterministically in **<3 seconds with zero vision/navigation tokens**, falling back to `browser-use` only if replay fails (self-healing).

### 3.5 Security, Prompt-Injection Shield & Write-Path Safety (`Agent Browser Shield` pattern, `CUGA`, `ClawBench`)
- **Build an open-source DOM/Markdown Sanitizer** inspired by [`Agent Browser Shield`](https://github.com/pixiebrix/agent-browser-shield) (using MIT-licensed `llm-guard` + `Presidio` + BeautifulSoup, avoiding PolyForm licensing):
  - Strip invisible/CSS-hidden DOM nodes (`display:none`, `visibility:hidden`, zero-font text), HTML comments, and prompt-injection payloads before content reaches `ResourceSelector`, `BrowserNavigator`, or `_synthesize()`.
- **Enforce SDB + Network Request Interception** (inspired by [`ClawBench`](https://github.com/reacher-z/ClawBench) and `system_design.md §4`):
  - Wrap `BrowserNavigator` and future write tools in a Playwright/CDP request interceptor that **deterministically blocks all `POST`/`PUT`/`PATCH`/`DELETE` requests and form submissions** during A4 read-only runs, and gates writes behind signed `ActionCard` approval + `params_hash` verification for A3/A5.
- **Evaluate [`CUGA`](https://github.com/cuga-project/cuga-agent) (Apache-2.0)** for hybrid API + Browser execution (e.g. querying an ATS's public JSON search endpoint directly when discovered, instead of clicking 20 UI cards).

### 3.6 Trace Observability & Automated Eval Suite (`BrowserTrace`, `ClawBench`, `HUD`, `WebArena`)
- **Adopt [`BrowserTrace`](https://github.com/aaronlab/browsertrace)** (local-first trace viewer for Browser-Use & Playwright) + OpenTelemetry spans per stage (`plan`, `search`, `fetch`, `filter`, `crawl`, `browser_nav`, `extract`, `synthesize`, `verify`).
- **Populate `evals/` immediately** using patterns from [`ClawBench`](https://github.com/reacher-z/ClawBench), [`HUD`](https://github.com/hud-evals/hud-python) (MIT), and [`Bananalyzer`](https://github.com/reworkd/bananalyzer) (MIT):
  - Create a 30–50 task golden set covering:
    1. Live JS/SPA portals (e.g. Micron/Workday/Greenhouse job openings with locations & requirements)
    2. Multi-source technical/market comparisons
    3. Freshness-sensitive news/CVEs
    4. Adversarial prompt-injection & off-topic lexical traps (`"Micrometre"` vs `"Micron"`)
  - Track 4 KPIs in CI: **Fact/Table Recall**, **Anchor Precision (≥0.95)**, **p50 Latency (≤15s)**, **Cost/Query (≤$0.05)**.

---

## 4. Prioritized Implementation Roadmap

### Phase 1 — Stability, Speed & Extraction Quality (Week 1, Prototype P0)
1. **Unblock LLM synthesis & enforce per-stage `Budget`**:
   - Keep `wis_synthesis_max_tokens <= 6000` (already updated), add structured **table-first extraction** for list queries (`JobPosting` / `Product` / `Comparison` schemas via `wigolo.extract(named_schema="JobPosting")` or `pydantic` extraction) so `_synthesize()` receives pre-structured records instead of 30k raw chars.
   - Add a `Budget(steps, tokens, seconds, usd)` tracker passed through `RunEngine._run()`.
2. **Fix geo-routing & semantic search**:
   - Make `country` query-aware (only pass `country="in"` when query mentions India or local news; use `us`/global for multinational queries like Micron Technology).
   - Add an optional `Exa` / `Jina` / `Tavily` / local `SearXNG` adapter in `WebSearchRouter`.
3. **Add `Plasmate` / DOM distillation**:
   - Strip nav/footer/facets/hidden DOM nodes before `ClaimExtractor` and `_synthesize()`.
4. **Upgrade `BrowserNavigator` (`browser-use`)**:
   - Support structured `output_model_schema` directly in `navigate` mode when the query asks for a list (returning clean JSON rows for `tables`), and reuse a warm Chrome/CDP session via **Steel Browser**.

### Phase 2 — Coverage Ledger, Security & Eval Harness (Weeks 2–3)
1. **Implement `CoverageLedger` + `Verify` gate** (inspired by `Atlas` & `Caesar`):
   - Check that every requested facet (e.g. `role`, `location`, `requirements`) is populated before stopping search/navigation; implement real NLI/LLM contradiction checks instead of empty `contradictions: []`.
2. **Implement Runtime SDB & Prompt-Injection Sanitizer**:
   - Add Playwright/CDP read-only network guard (`block non-GET` in A4 mode) and `llm-guard` + DOM hidden-text sanitizer in `SafetyGate`.
3. **Build `evals/` + `BrowserTrace` integration**:
   - Add 30+ golden tasks (`evals/golden.jsonl`) + automated runner measuring recall, anchor precision, latency, and cost; attach `BrowserTrace` links per `run_id`.

### Phase 3 — Self-Healing Action Cache, Multimodal & Durability (Weeks 4–6)
1. **Skill/Action Cache (`Webcmd` / `Lumen` pattern)**:
   - Cache verified ATS/site navigation recipes (Eightfold, Workday, Greenhouse, Lever) so repeat queries bypass LLM browser loops.
2. **Hybrid Browser + API Execution (`CUGA`)**:
   - Auto-detect XHR/JSON endpoints captured during Steel/Playwright navigation (e.g. Eightfold `/api/apply/v2/jobs?...`) to fetch all 20+ openings with exact locations and requirements in one read-only HTTP request.
3. **Multimodal & Temporal**:
   - Wire `Docling` for PDF/table ingestion, `LightRAG` DKG on verified clean docs, and `Temporal` workers for durable retries and scheduled watches (`watch`).
