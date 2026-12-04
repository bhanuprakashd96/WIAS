# WIS Unified Plan: Full Browser Automation, Dynamic `SKILL.md` Registry & SOTA Prompt Engineering

**Date:** 2026-11-28  
**Reference Benchmarks:** OpenAI Operator / ChatGPT Agent Mode, Anthropic Claude Computer Use & Coordinator-Subagent Pattern, [`steel-dev/awesome-web-agents`](https://github.com/steel-dev/awesome-web-agents), and WIS Architecture (`system_design.md`, `AGENTS.md`).

---

## 1. Executive Summary

To elevate WIS from a cited research assistant into a full end-to-end autonomous web ecosystem—handling **explicit URL scrape-to-`.md`**, **recursive convergence crawling**, **self-navigation**, **multi-step form filling**, **file uploads (`<input type="file">`)**, **supervised ticket booking**, and **mid-task chat clarifications (`ask_human`)**—WIS adopts three cohesive layers:

1. **Dual Classification & Dynamic `SKILL.md` Selection:** Separate safety gating (`IntentGuard`) from operational task routing (`TaskClassifier` + `SkillRegistry`), dynamically loading modular instructions and tool boundaries from [`SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/SKILL.md) and [`skills/*/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/).
2. **Coordinator-Subagent Execution Over `awesome-web-agents` OSS Substrates:** A central `CoordinatorAgent` delegates bounded work to specialized subagents (`ResearchSubagent`, `ScrapeExportSubagent`, `RecursiveCrawlerSubagent`, `ActuatorSubagent`) backed by pre-built open-source tools (`Steel.dev`, `Browser-Use`, `Crawl4AI`, `Wigolo`, `Skyvern`/`CUGA`, `Plasmate`, `BrowserTrace`, `ClawBench`), with persistent **Human-in-the-Loop (HITL)** chat pause/resume and cryptographic **`SDB ActionCard`** write approval.
3. **Centralized Prompt Registry (`prompts/*.md`) & SOTA Prompt Engineering:** Every agent prompt lives in [`prompts/`](file:///home/bhanu/Documents/Websites/WIS/prompts/README.md) with automatic `mtime` hot-reload, static KV-cache-aligned system prefixes, OWASP XML evidence quarantine (`<untrusted_evidence>`), domain neutrality, and calibrated rubrics.

---

## 2. How ChatGPT Operator & Claude Computer Use Work (vs. WIS Today)

| Dimension | ChatGPT Agent Mode / Operator | Claude Computer Use + Multi-Agent | Current WIS Baseline & Gap |
|---|---|---|---|
| **Dual Routing** | Separates compliance refusal from interactive web task mode | Orchestrator routes user goal to specialized tool-bounded subagents | `intent.py` checks safety only; no `TaskClassifier` to route scrape/crawl/form/booking flows |
| **Coordinator -> Subagents** | Planner decomposes goals and maintains persistent workflow state | Coordinator fans out specialized workers with structured compressed handoffs | `RunEngine` runs one monolithic Q&A loop (`_run`) |
| **Explicit URL -> `.md` File** | Fetches/cleans target URL and exports downloadable artifact | Tool-based DOM/document conversion into clean Markdown | `site_crawler.py` & `trafilatura` exist, but no `scrape_to_md` subagent or `/v1/exports/{id}` |
| **Recursive Goal Crawl** | Follows pagination (`Next`/`Load More`) & child paths until goal is met | Coverage-audited subagent loop stops when target facets/items saturate | Fixed single-pass `max_depth`/`max_pages`; `CoverageLedger` does not drive pagination loops |
| **Mid-Task Clarification & Takeover** | Pauses mid-session to ask preferences in chat or yield viewport for login/MFA/payment | Structured interrupt suspends execution until user tool response arrives | No `waiting_input` / `waiting_approval` state machine in `RunEngine` or UI cards |
| **File Upload (`set_input_files`)** | Attaches PDF/resume from chat and injects into Playwright file input | Stages uploaded file cleanly into browser sandbox before calling `setFiles` | No `/v1/uploads` staging endpoint, composer upload widget, or Playwright file chooser |
| **Ticket / Form Commit Gate** | Always halts before checkout/submit for user confirmation | SDB split between read/staging tools and human-approved commit action | `sdb.py` rejects all writes under `A4`; no `ActionCard` approval UI + HTTP write interceptor |

---

## 3. Target Coordinator, Dual Classifier & `SKILL.md` Architecture

```text
Chat Input (+ optional uploaded files / URLs)
        │
        ▼
[Stage 1A: IntentGuard (Safety)] ──(blocked)──► Refusal + Reason
        │ (allowed)
        ▼
[Stage 1B: TaskClassifier + SkillRegistry]
  Inspects prompt & scans skills/*/SKILL.md YAML frontmatter:
   ├── research_qa           ──► skills/deep-research/SKILL.md        ──► ResearchSubagent
   ├── scrape_to_md          ──► skills/url-scrape-markdown/SKILL.md  ──► ScrapeExportSubagent
   ├── recursive_crawl       ──► skills/recursive-crawl/SKILL.md      ──► RecursiveCrawlerSubagent
   ├── form_fill_and_upload  ──► skills/browser-form-upload/SKILL.md  ──► ActuatorSubagent
   └── booking_transactional ──► skills/booking-checkout-hitl/SKILL.md──► ActuatorSubagent
        │
        ▼
[CoordinatorAgent (SessionPool + Budget + SDBVerifier + HITL Suspend/Resume)]
  ├── Emit clarification_request (ask_human) ──► Next.js Chat Card / Upload Dropzone ──► /v1/runs/{id}/resume
  ├── Emit takeover_request (login/MFA/CAPTCHA/CVV) ──► Steel Live View iframe      ──► /v1/runs/{id}/resume
  └── Emit ActionCard (booking/submit checkout) ──► Signed params_hash review card ──► /v1/runs/{id}/approve
```

### Created Skill Catalog Files (Already Authored in Repo)
- Master skill router: [`SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/SKILL.md)
- Task skills:
  - [`skills/deep-research/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/deep-research/SKILL.md)
  - [`skills/url-scrape-markdown/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/url-scrape-markdown/SKILL.md)
  - [`skills/recursive-crawl/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/recursive-crawl/SKILL.md)
  - [`skills/browser-form-upload/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/browser-form-upload/SKILL.md)
  - [`skills/booking-checkout-hitl/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/booking-checkout-hitl/SKILL.md)

---

## 4. Reference OSS Ecosystem Mapping (`steel-dev/awesome-web-agents`)

Every automation capability composes maintained open-source components from [`steel-dev/awesome-web-agents`](https://github.com/steel-dev/awesome-web-agents) rather than custom boilerplate:

| Capability | Reference OSS Tool / Repo | License | Status in WIS & Plan |
|---|---|---|---|
| **Stateful CDP Sessions & Live View Takeover** | [`steel-dev/steel-browser`](https://github.com/steel-dev/steel-browser) (`steel-sdk==0.24.0`) | Apache-2.0 | SDK installed (`steel_client.py`); extend with warm session pooling per `run_id` & `live_view_url` UI handoff |
| **Isolated Profiles / Stealth Browser** | [`Clawbrowser`](https://github.com/clawbrowser/clawbrowser) / [`invisible-playwright`](https://github.com/feder-cr/invisible_playwright) | OSS | Optional CDP drop-in profile isolation when strict anti-bot portals block default Chrome |
| **Interactive Browser Agent & Tools** | [`Browser-Use`](https://github.com/Browser-Use/browser-use) (`1.0.9`), [`Skyvern-AI`](https://github.com/Skyvern-AI/skyvern), [`CUGA`](https://github.com/cuga-project/cuga-agent) | MIT / Apache-2.0 | `browser-use` installed in `.venv-browser`; add `@controller.action` `ask_human` & `upload_file` + `CUGA` XHR/API hybrid path |
| **Recursive Crawling & Coverage Audits** | [`Crawl4AI`](https://github.com/unclecode/crawl4ai) (`0.9.6`), [`Steel Atlas`](https://github.com/steel-dev/atlas), [`Zoom Search`](https://github.com/goofrey/zoom-search) | Apache-2.0 / MIT | `Crawl4AI` + `CoverageLedger` implemented; wire convergence loop + Playwright pagination (`Next`/`Load More`) |
| **DOM Token Compression & Shield** | [`Plasmate`](https://github.com/plasmate-labs/plasmate) (`0.4.1`), [`Agent-E`](https://github.com/EmergenceAI/Agent-E), [`Agent Browser Shield`](https://github.com/pixiebrix/agent-browser-shield) | Apache-2.0 / MIT | `trafilatura` + hidden DOM/injection sanitizer (`sanitizer.py`) active; add optional Rust `plasmate` SOM binary |
| **Self-Healing Deterministic Replay** | [`Webcmd`](https://github.com/agentrhq/webcmd) / [`Lumen`](https://github.com/omxyz/lumen) | OSS | Record verified ATS/booking step sequences into versioned `skills` recipes for <3 s replay |
| **Skills Convention, Traces & Write Interception** | [`BrowserAct`](https://github.com/browser-act/skills), [`BrowserTrace`](https://github.com/aaronlab/browsertrace) (`0.1.20`), [`ClawBench`](https://github.com/reacher-z/ClawBench) | MIT | `BrowserTrace` active; enforce Playwright HTTP `POST/PUT/DELETE` interceptor unlocked only by signed `ActionCard` |

---

## 5. Phased Browser Automation Implementation Plan

| Phase | Deliverables | Key Endpoints & UI Cards | Acceptance Gate |
|---|---|---|---|
| **Phase 1: Dynamic `SkillRegistry`, `TaskClassifier` & Explicit Scrape-to-`.md`** | `services/api/app/task_classifier.py`, `skill_registry.py` (parses `SKILL.md` frontmatter), `ScrapeExportSubagent` using `Crawl4AI` + `Wigolo` + `Trafilatura` + `MarkItDown` -> `data/exports/<run_id>/<slug>.md` | `GET /v1/exports/{export_id}`, `GET /v1/skills`; Next.js **Markdown Artifact Card** with Preview + Download `.md` | `"Scrape https://... and save to markdown"` produces clean `.md` with YAML frontmatter and download button in chat |
| **Phase 2: Convergence Recursive Crawler** | `RecursiveCrawlerSubagent` driving `Crawl4AI BFS` + `Wigolo` + `BrowserNavigator` pagination until `CoverageLedger` facets & item target saturate (or budget caps out) | Real-time `crawl.round` & `coverage.ledger` SSE events | Recursively traverses multi-page catalogs/docs beyond depth 1 without stalling on auth-walled aggregators |
| **Phase 3: Persistent CDP Pool, File Uploads & Mid-Task Chat Clarification** | `SessionPool` wrapping `Steel` / Playwright `BrowserContext`; custom `ask_human` & `upload_file` (`set_input_files`) tools; `runs.status in {"waiting_input", "waiting_approval"}` | `POST /v1/uploads`, `POST /v1/runs/{run_id}/resume`; UI composer file-attach + inline **Clarification / File Dropzone Card** | Agent asks preference or resume PDF in chat, receives user response/upload, fills `<input type="file">`, and continues live session |
| **Phase 4: Transactional Booking, Live Takeover & `ActionCard` Approval** | Playwright HTTP write interceptor + `SDB ActionCard` builder (`params_hash`, screenshot, line items, total cost); Steel `live_view_url` embed for login/2FA/CAPTCHA/payment | `POST /v1/runs/{run_id}/approve`; UI **ActionCard Modal/Card** + **Steel Live View** takeover pane + `GET /v1/traces/{run_id}` | Full flight/event/form booking pauses cleanly for seat selection, login takeover, and signed final approval with 0 unapproved writes |

---

## 6. SOTA Prompt Engineering & Centralized `prompts/` Hub

### 6.1 Centralized Architecture (Implemented)
All system prompts and browser-agent task prompts were consolidated out of inline Python strings into [`prompts/*.md`](file:///home/bhanu/Documents/Websites/WIS/prompts/README.md), loaded by [`services/api/app/prompts_loader.py`](file:///home/bhanu/Documents/Websites/WIS/services/api/app/prompts_loader.py) with `st_mtime_ns` hot-reload and optional `WIS_PROMPTS_DIR` override for side-by-side experimentation:

- `prompts/intent_guard.md` -> `IntentGuard` (adds `evasion_abuse` compliance check, `<request>` isolation)
- `prompts/depth_breadth.md` -> `DepthBreadthAgent` (explicit decision tree + tie-breakers + `<question>` fence)
- `prompts/query_planner.md` & `prompts/gap_expander.md` -> `ResearchPlanner` (removed hardcoded brand bias, moved schema into static KV-cacheable `"system"` prefix)
- `prompts/resource_selector.md` -> `ResourceSelector` (calibrated 4-band `0.0–1.0` rubric, penalizes login-walled aggregator stubs, `<documents>` quarantine)
- `prompts/crawl_sufficiency.md` -> `SiteCrawler` (concrete-fact vs. boilerplate check)
- `prompts/claim_extractor.md` -> `ClaimExtractor` (strict quote grounding + batch unit cap preventing JSON truncation)
- `prompts/response_planner.md` -> `ResponsePlanner` (BLUF + Inverted Pyramid query-type rules + mandatory tables/diagrams/charts)
- `prompts/synthesizer.md` -> `RunEngine._synthesize` (static KV-cacheable system schema, mandatory visualizations, conditional recommendations, inline `[sN]` citations)
- `prompts/memory_rewrite.md` -> `ChatMemory` (constraint-preserving follow-up resolution inside `<conversation_history>`)
- `prompts/browser_navigate.md` & `prompts/browser_search.md` -> `browser_runner.py` (domain-neutral rules, DOM prompt-injection immunity, explicit non-evasion CAPTCHA pivot)

### 6.2 Key Prompt Engineering Upgrades Applied
1. **Static System Prefix (`system` vs `user`):** Keeps instructions and JSON schemas immutable in `"system"` for KV prefix caching while isolating dynamic queries and untrusted evidence in `"user"`.
2. **OWASP LLM01 Quarantine Tags:** All web text sits inside `<untrusted_evidence>` / `<documents>` / `<excerpts>` with explicit anti-injection instructions.
3. **Domain Neutrality & Calibration:** Eliminated company-specific prompt examples and added strict relevance scoring anchors so primary official pages outrank thin aggregators.

### 6.3 Prompt Engineering & Evaluation Checklist for Remaining Automation Phases
When implementing Phases 1–4, add prompt templates under `prompts/` following the exact same static-prefix + XML-fenced contract:
- `prompts/task_classifier.md`: Strict mutually-exclusive 5-class task router (`research_qa`, `scrape_to_md`, `recursive_crawl`, `browser_form_upload`, `booking_transactional`) with deterministic confidence threshold (`>= 0.75`, else clarify in chat) and slot extraction (`target_urls`, `output_format`, `requires_write`, `missing_user_inputs`).
- `prompts/actuator_step.md`: Compact observation-action system prompt for `ActuatorSubagent` specifying semantic locator rules, `ask_human` trigger rules, `CUGA` API shortcut preference, and immutable SDB write-gate behavior.
- `prompts/recovery_reflector.md`: Reflection prompt triggered ONLY when the trajectory loop circuit breaker trips (`N = 3` repeated DOM/URL states), proposing one orthogonal recovery strategy (reload, clear blocking overlay, switch selector strategy, switch to XHR API mode, or escalate to Steel Live View / `ask_human`).

---

## 7. Zero-Tolerance Web Automation & Browser Hardening Matrix

Standard Playwright / Browser-Use flows commonly break on enterprise web apps (Stripe, Workday, Greenhouse, Eightfold, airline/ticketing SPAs, React/Next hydration). WIS enforces the following non-negotiable browser invariants across [`services/api/app/browser_runner.py`](file:///home/bhanu/Documents/Websites/WIS/services/api/app/browser_runner.py) and `ActuatorSubagent`:

| Failure Surface | Root Cause in Naive Agents | WIS Zero-Gap Architectural Solution |
|---|---|---|
| **Shadow DOM & Web Components** | XPath selectors fail completely across open Shadow roots; custom elements hide native `<input>` controls. | Enforce semantic Playwright locators (`getByRole`, `getByLabel`, `getByPlaceholder`, `getByText`) and CSS shadow-piercing chains inside `browser-use` / Playwright; strictly forbid fragile absolute XPath expressions on SPA/web-component portals. |
| **Nested & Cross-Origin Iframes** | Payment forms (Stripe Elements, Adyen), ATS embeds (Greenhouse/Lever), and CAPTCHAs live inside isolated cross-origin `<iframe>` trees where top-level DOM queries return empty. | Require frame-aware resolution using nested `page.frameLocator()` chains discovered via Accessibility/DOM tree frame IDs (`Plasmate` / Playwright frame walker), isolating sensitive payment frames strictly for Steel Live View user entry. |
| **Dynamic Dropdowns & Body-Portaled Listboxes** | React Select / MUI / Radix / HeadlessUI render options inside a detached `<div>` portal appended to `<body>` only after focus/typing. | Standardize a two-step combobox protocol: click/fill trigger `getByRole('combobox')`, wait for listbox mount, then click exact `getByRole('option', { name: ... })` inside the active portal rather than expecting `<select><option>`. |
| **Readonly & Localized Datepickers** | `<input readonly>` blocks `.fill()` and locale formats (`MM/DD` vs `DD/MM`) reject synthetic text entry. | Attempt native `fill()` first; if `readonly` or rejected, open calendar widget and loop on visible month/year header assertion until target date clicks, or dispatch `input` + `change` (`bubbles: true`) events cleanly onto bound React/Vue inputs. |
| **React/Next Hydration & Stale Element Handles** | Fast agents click before event listeners hydrate, or hold DOM references invalidated during SPA re-renders. | Ban fixed `sleep`/`waitForTimeout` calls inside actuator code; enforce Playwright auto-retrying web-first assertions (`toBeVisible`, `toBeEnabled`, network-settled clickability checks) plus an automatic stale-locator re-query retry (`max_retries=2`) when elements detach mid-action. |
| **File Uploads & Portal Downloads** | Hidden `<input type="file">` controls fail direct click automation; clicked "Download PDF/Receipt/CSV" links vanish without tracking. | Attach staged uploads (`data/uploads/<session_id>/`) directly to underlying `<input type="file">` via `set_input_files()` (or `expect_file_chooser()` when JS creates dynamic inputs); wrap export clicks with `page.expect_download()` saving verified artifacts to `data/exports/<run_id>/`. |

---

## 8. Trajectory Loop Recovery, Durable Checkpointing & Self-Healing Execution

### 8.1 Trajectory Fingerprinting & Circuit Breakers
- **State Fingerprinting:** At each browser step, compute a compact fingerprint `(canonical_url, normalized_interactive_dom_hash, action_signature)` over visible forms, modals, alerts, and button labels.
- **3-Strike Reflection / Recovery Node:** If the same `(canonical_url, interactive_dom_hash)` repeats `3` times or identical actions yield zero DOM delta twice:
  1. Interrupt normal action loop immediately (prevent token burn and infinite clicking).
  2. Enter `recovery_reflector` node: dismiss unexpected modals (`Esc` / close buttons), inspect console/network errors (`4xx`/`429`), switch locator strategy, attempt direct public XHR endpoint (`CUGA`), or pause via `ask_human` / Steel `live_view_url`.

### 8.2 Durable Checkpointing & Crash Recovery
- Persist immutable step checkpoints `(run_id, step_idx, task_type, subagent_state, current_url, pending_slots, storage_state_ref, screenshot_ref)` into SQLite (`runs` + `run_events`, structured cleanly so a Temporal Activity or LangGraph `SqliteSaver` checkpointer slots in without schema rewrites).
- Network timeouts, transient `502/503`, `429` rate limits, or API process restarts resume cleanly from the last committed `step_idx` with zero duplicated form submissions (`idempotency_key = sha256(run_id + step_idx + action_signature)`).

### 8.3 Hybrid API-First Sniffing (`CUGA`) & Self-Healing Action Cache (`Webcmd`/`Lumen`)
- **CDP XHR/Fetch Discovery (`CUGA` pattern):** Attach a lightweight Playwright `page.on("response")` listener during read/search exploration to detect clean structured JSON search/listing endpoints (e.g., Greenhouse `/v1/boards/.../jobs`, Eightfold `/api/apply/v2/jobs`). Once verified, fetch paginated JSON directly (read-only) rather than brittle UI clicking — cutting multi-minute crawls to seconds.
- **Verified Skill Cache (`Webcmd`/`Lumen` pattern):** When an agent succeeds on a multi-step portal flow, record semantic locator anchors + expected URL/DOM post-conditions into `/skills/` as a replayable macro. On selector drift, the self-healing wrapper falls back cleanly to LLM visual+DOM re-grounding and auto-demotes failing skill recipes (`system_design.md §8.3`).

---

## 9. Encrypted Authentication Persistence, OAuth/2FA & Compliance Vault

Repeated multi-step bookings or authenticated portal tasks must never prompt for credentials in plain text or leak secrets to LLMs:

1. **Zero-Knowledge User Login (`Steel Live View`):** When login, OAuth SSO, or 2FA/OTP is required, WIS pauses (`status="waiting_auth"`), opens an interactive `Steel` Live View session pane in chat, and lets the human sign in directly inside the isolated browser. Passwords, passkeys, and CVVs never touch WIS prompts, `run_events`, or LLM transcripts.
2. **Fernet-Encrypted `storageState` Persistence:** After user login finishes, capture `context.storage_state()` (cookies + `localStorage` + session metadata) and encrypt at rest using `cryptography.fernet.Fernet(WIS_AUTH_FERNET_KEY)` into `data/auth_states/<session_scope>/<etld_plus_1>.enc` (`chmod 600`).
3. **Scoped Reuse & Expiry:** Inject decrypted `storage_state` in memory only when `ActuatorSubagent` visits that authorized `<etld_plus_1>` within the same user workspace, auto-purging expired sessions and supporting one-click `"Clear saved site session"` in the UI.
4. **Hard Compliance Boundaries (`AGENTS.md` §5):** No automated CAPTCHA solving/farms, no credential brute-forcing, no unauthorized paywall bypassing.

---

## 10. End-to-End Capability Coverage & Chaos Acceptance Matrix

Every workflow class below must pass automated + staging chaos verification before considering the ecosystem complete:

| End-to-End User Workflow | Covered Gaps & Tools | Mandatory Acceptance / Chaos Test |
|---|---|---|
| **Deep Research Q&A + Media** | `Wigolo` + `Crawl4AI` + `DDGS` image/video/PDF + `@json-render/react` + `Mermaid` | Live query returns BLUF brief with >=1 table, >=1 Mermaid diagram, >=1 chart, high-relevance media only, `0` fabricated claims (`pytest` + `evals`) |
| **Explicit URL -> Clean `.md` File** | `url-scrape-markdown` skill + `Wigolo`/`Crawl4AI`/`Trafilatura`/`MarkItDown` + `GET /v1/exports/{id}` | Extracts JS-rendered SPA, PDF, or HTML table cleanly into downloadable `.md` with source frontmatter and zero nav/script bloat |
| **Recursive Site Crawl Until Complete** | `recursive-crawl` skill + `Crawl4AI BFS` + `CUGA` XHR sniff + `CoverageLedger` + `BrowserTrace` | Recurses multi-page listings up to budget/facet saturation, survives `429` backoff, and writes deduplicated structured output |
| **Form Filling + Document Upload + Mid-Task Chat** | `browser-form-upload` + Shadow/iframe locators + `expect_file_chooser` + `waiting_input` chat card | Completes multi-step sandbox form with Shadow DOM, floating React Select dropdown, readonly datepicker, and PDF upload; pauses cleanly mid-way for missing user email via chat |
| **Ticket / Appointment Booking + Payment/Auth Safety** | `booking-checkout-hitl` + `Steel Live View` + `Fernet` `storageState` + `ActionCard` + `ClawBench` interceptor | Intercepts all HTTP `POST/PUT/DELETE` at network layer until signed `ActionCard` approval; handles 2FA via Live View; survives process restart mid-booking from SQLite checkpoint |
| **Loop Breaker & Adversarial Security** | Trajectory fingerprint `N=3` breaker + `SDBVerifier` + `sanitizer.py` | Trips on infinite dummy redirect/stuck modal within 3 steps without runaway spend; strips hidden prompt injection trying to click "Delete/Buy" |
