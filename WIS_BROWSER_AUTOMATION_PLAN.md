# WIS Full Browser Automation & Coordinator-Subagent Ecosystem Plan

**Date:** 2026-11-28  
**Research Basis:** OpenAI Operator / ChatGPT Agent Mode (CUA + HITL Takeover + Action Confirmation), Anthropic Claude Computer Use & Coordinator-Subagent Orchestration, `browser-use` / Playwright HITL Pause-Resume + `set_input_files`, Steel Browser Live View CDP (`steel-dev/steel-browser`), and WIS `system_design.md` (§4 SDB, §6–8 Harness, §12 Security).

---

## 1. Benchmark Analysis: What Claude & ChatGPT Agent Mode Do

| Capability | ChatGPT Agent Mode (Operator / CUA) | Anthropic Claude (Computer Use + Multi-Agent) | Gap in Current WIS (`services/api/app/`) |
|---|---|---|---|
| **Dual Classification** | Separates policy refusal from task mode (research vs interactive web task) | Routes prompt via Orchestrator to specialized subagents | `intent.py` only does safety classification (`allowed\|illegal\|...`); no task classifier (`scrape_to_md`, `recursive_crawl`, `form_fill`, `booking`, `upload`) |
| **Coordinator -> Subagents** | Planner decomposes multi-step goals and tracks state | Hierarchical Coordinator manages bounded specialist workers with compressed JSON handoffs | `RunEngine` runs one monolithic `_run()` pipeline tailored only to read-only Q&A |
| **Explicit URL Scrape -> `.md` File** | Fetches/renders page, extracts clean structured content, offers downloadable artifact | Tool-based file extraction & clean Markdown artifact generation | `site_crawler.py` & `trafilatura` exist, but there is no `scrape_to_md` route, `.md` export store, or download card in UI |
| **Recursive Crawl Until Goal Met** | Iteratively follows pagination, child links, and filters until stopping condition satisfies goal | Coverage-driven subagent loop checks extracted evidence against required facets | `SiteCrawler` runs fixed single-pass depth/budget; `CoverageLedger` is passive (fires once before crawl instead of driving recursive pagination/drill-down until satisfied) |
| **Mid-Task Chat Clarification (`ask_human`)** | Pauses run mid-browser session to ask preferences (dates, seat class, missing fields) in chat | Structured interrupt returns `clarify` / `tool_result` back to suspended agent loop | Zero pause/resume state machine in `RunEngine`, `BrowserNavigator`, or `POST /v1/chat/completions` |
| **File Uploads (`<input type="file">`)** | Chat composer attaches resume/ID/PDF and injects into Playwright file chooser | Sandboxed uploads staged outside workspace for `fileChooser.setFiles` | No upload staging endpoint (`/v1/uploads`), no chat attachment UI, no `upload_file` Playwright action |
| **Ticket Booking & Write Confirmation** | Mandatory review card before payment/checkout submit + credential/MFA/CAPTCHA Live Takeover | Strict read/write split; interactive prompts before side effects | `SDBVerifier` currently hard-blocks all write verbs in A4; no `ActionCard` sign-off or `POST /v1/runs/{id}/approve` + Steel Live View embed in chat |

---

## 2. Target Architecture

```text
User (Next.js Chat UI: Composer + File Upload + Inline Clarification / ActionCard + Steel Live View)
        │
        ▼ (AG-UI / SSE + /v1/chat/completions + /v1/runs/{id}/resume)
┌──────────────────────────────────────────────────────────────────────┐
│ Stage 1A: IntentGuard (Safety) ──► Stage 1B: TaskClassifier (Intent) │
└──────────────────────────────────────┬───────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────┐
│ CoordinatorAgent (services/api/app/coordinator.py)                   │
│  - Maintains RunState, CoverageLedger, Budget, & HITL Suspend/Resume │
│  - Delegates bounded tasks to specialized Subagents                  │
└───────┬──────────────────┬───────────────────┬───────────────────────┘
        ▼                  ▼                   ▼
[ResearchSubagent] [ScrapeExportSubagent] [RecursiveCrawlerSubagent] [ActuatorSubagent]
  (Existing WIS)     (Explicit URL ->       (Goal-driven Crawl4AI/     (Stateful Steel CDP +
   Search + DKG +     Crawl4AI/Wigolo +      Wigolo/Browser-Use loop    Browser-Use + Playwright
   Markdown answer)   MarkItDown -> .md)     until CoverageLedger=1.0)  form/upload/booking +
                                                                       HITL + SDB ActionCard)
```

---

## 3. Core Subsystems to Build

### 3.1 Dual Gate: Safety Classifier + Task Classifier (`services/api/app/task_classifier.py`)
Keep `IntentGuard` (`intent.py`) strictly for safety/compliance, then run a dedicated fast `TaskClassifier` producing:
- `task_type`:
  1. `research_qa` — Standard multi-source intelligence / comparison / technical report
  2. `scrape_to_md` — User explicitly supplies URL(s) and asks to scrape/extract & save to `.md`
  3. `recursive_crawl` — Crawl a domain/path recursively with stop condition (`CoverageLedger` satisfied or target item count reached)
  4. `browser_navigate` — Interactive read-only navigation on JS/authenticated flows (pagination, filters, tabs)
  5. `form_fill_and_upload` — Populate web forms, select dropdowns, upload user-provided files
  6. `booking_transactional` — Ticket/appointment/reservation workflows requiring multi-step preferences, human review, and write confirmation
- `target_urls`: Extracted explicit URLs from prompt / chat history
- `output_artifact`: `"markdown_file" | "report" | "table" | "booking_receipt"`
- `required_autonomy`: `"A4"` (read-only) vs `"A3"` / `"A5"` (supervised interactive write with ActionCard)

### 3.2 Coordinator & Bounded Subagents (`services/api/app/coordinator.py`, `services/api/app/subagents/`)
1. **`ResearchSubagent`**: Wraps existing `RunEngine` multi-engine search, extraction, DKG, Markdown synthesis, and media search.
2. **`ScrapeExportSubagent`**:
   - Accepts explicit `url` + extraction objective + optional `filename`.
   - Uses tiered fetch cascade (`wigolo(render_js="always")` -> `Crawl4AI` -> `BrowserNavigator` Steel CDP -> `MarkItDown` for `.pdf`/`.docx`) + `distill_html` / `sanitize_markdown`.
   - Persists clean Markdown into `data/exports/<run_id>/<slug>.md` with YAML frontmatter (source URL, timestamp, title, SHA-256 hash) and exposes:
     - `GET /v1/exports/{export_id}` (download `.md` file)
     - Inline **Download `.md` Artifact Card** inside chat UI.
3. **`RecursiveCrawlerSubagent`**:
   - Replaces fixed single-pass depth limits with a **goal-driven convergence loop**:
     ```
     seed URL -> crawl batch (BFS + sitemap + pagination) -> sanitize -> check CoverageLedger / LLM goal verifier
       ├── Goal met OR budget exhausted -> consolidate structured items / save .md
       └── Missing facets / next page / unhandled subpaths -> enqueue discovered child URLs & repeat
     ```
   - Supports Playwright-level pagination clickers (`Next`, `Load More`, `?page=N`) via `browser-use` when static links are absent, and tracks visited canonical URLs + content hashes to guarantee termination.
4. **`ActuatorSubagent` (Interactive Booking, Form Filling, Self-Navigation, File Upload)**:
   - Maintains a **persistent Steel Browser CDP session** (or persistent Playwright `BrowserContext` per `session_id` / `run_id`, kept warm in a `SessionPool` keyed by `run_id` rather than killed after one turn).
   - Exposes typed Playwright + `browser-use` tools gated by `SDBVerifier`:
     - **Read verbs (`A4`):** `navigate`, `click_read`, `scroll`, `extract`, `paginate`, `screenshot`
     - **Staged Form Prep (`A3/A4`):** `fill_field`, `select_option`, `check_box`, `upload_file(selector, staged_upload_id)`
     - **Guarded Commit Verbs (Require Signed `ActionCard` + `params_hash`):** `submit_form`, `confirm_booking`, `checkout_payment`

### 3.3 Human-in-the-Loop (HITL) Suspend / Resume via Chat
Matches the ChatGPT Operator & `browser-use` interrupt model cleanly over SSE + REST:
1. **Persistent Checkpoint States in `runs.status`:**
   - Add `"waiting_input"` and `"waiting_approval"` to `db.py` (non-terminal suspended states, alongside Playwright storage state + open page reference in `SessionPool`).
2. **Three Interactive Interrupt Primitives (Emitted as SSE Events + Rendered as Interactive Cards in Chat):**
   - **`clarification_request` (`ask_human`):**
     - When seats, dates, passenger details, or ambiguous form options are missing, `ActuatorSubagent` suspends cleanly (`await session.wait_for_human(...)`), streams an interactive prompt card in chat (`text` questions, choice buttons, or **File Upload dropzone** `requires_file: true`).
     - User replies directly in the chat composer (or uploads a resume/ID PDF via `POST /v1/uploads`), UI sends `POST /v1/runs/{run_id}/resume`, and the suspended agent wakes up with exact inputs!
   - **`takeover_request` (Login / MFA / CAPTCHA / Payment Entry):**
     - Consistent with `system_design.md §12.4` and OpenAI Operator: WIS NEVER bypasses CAPTCHAs or stores raw payment CVVs/passwords in LLM context.
     - Instead, Steel Browser exposes a **`live_view_url`**; WIS embeds the live interactive browser viewport right in a modal/split-pane in the Next.js chat UI with a **"I've completed login / verification — Resume Agent"** button!
   - **`action_card` (`sdb.approval_required`):**
     - Before clicking `"Place Order"`, `"Book Ticket"`, or `"Submit Application"`, SDB Verifier builds an immutable **`ActionCard`** from live DOM/form state (merchant/portal, exact items, total price, recipient/passenger fields, destination URL, SHA-256 `params_hash`, screenshot thumbnail) and pauses until the user clicks **Approve & Execute** or **Cancel** (`POST /v1/runs/{run_id}/approve`).

### 3.4 File Upload Pipeline
1. **Frontend (`apps/web/`):** Add paperclip file-attach button to `Thread` composer & inline `ClarificationCard` (accepts `.pdf`, `.docx`, `.png`, `.jpg`, `.csv`, `.txt`).
2. **Backend (`POST /v1/uploads`):** Validates MIME type & size (max 25 MB), computes SHA-256, stores in `data/uploads/<session_id>/<upload_id>_<safe_name>`, returns `upload_id` + extracted metadata (`MarkItDown` preview for form-filling context so the LLM knows candidate name/experience from a resume PDF without exposing raw binary bytes).
3. **Actuator Execution:** When `ActuatorSubagent` calls `upload_file(selector, upload_id)`, `SDBVerifier` checks `upload_id` belongs to the active `session_id` and resolves the path inside Playwright's `page.set_input_files(...)` / `expect_file_chooser()`.

---

## 4. Phased Implementation Roadmap (Integration-First)

| Phase | Scope | Key Modules / Libraries | Acceptance Gate |
|---|---|---|---|
| **Phase 1: Task Classification + Explicit Scrape-to-`.md` + Exports** | `TaskClassifier`, `CoordinatorAgent` dispatch, `ScrapeExportSubagent` using `Crawl4AI` + `trafilatura` + `MarkItDown`, `/v1/exports/*` + chat Download `.md` card | `trafilatura`, `markitdown`, `crawl4ai`, `OpenAI SDK` | Prompt `"Scrape https://... and save to markdown"` saves clean `.md` artifact on disk with frontmatter & download link in UI |
| **Phase 2: Recursive Goal-Driven Crawler** | `RecursiveCrawlerSubagent` looping Crawl4AI/Wigolo/Browser-Use pagination against `CoverageLedger` until goal criteria met | `crawl4ai` (`BFSDeepCrawlStrategy`), `wigolo`, `browser-use`, `CoverageLedger` | Crawls paginated/nested portals automatically until required item count or coverage threshold is reached |
| **Phase 3: Persistent Browser Pool + HITL Chat Suspend/Resume + Uploads** | Persistent CDP session manager (Steel Browser container / local Chrome), `ask_human` interrupt tool, `POST /v1/uploads`, `POST /v1/runs/{id}/resume`, composer & inline chat upload/clarification cards | `steel-sdk` (Apache-2.0), `browser-use` custom `@controller.action("ask_human")`, `playwright`, Next.js interactive cards | Agent mid-run asks user in chat for missing preference or PDF upload, receives reply/file, injects via `set_input_files`, and continues |
| **Phase 4: Transactional ActionCard + Steel Live Takeover (Tickets / Applications)** | SDB `ActionCard` builder with `params_hash`, screenshot proof, approve/reject endpoints, Steel Live View embed for login/2FA/payment/CAPTCHA handoff, `BrowserTrace` audit | `sdb.py`, `steel-sdk` Live View, `browsertrace`, WIS action controls | End-to-end ticket search -> seat preference prompt -> `ActionCard` review -> user approval or takeover -> confirmed completion with zero unapproved writes |

---

## 5. Reference Architecture Mapping from `steel-dev/awesome-web-agents` (Already-Built OSS Tools)

Per `AGENTS.md` §0 (*Integration-First*), WIS composes **verified open-source frameworks from [`steel-dev/awesome-web-agents`](https://github.com/steel-dev/awesome-web-agents)** instead of building custom browser primitives from scratch:

| Automation Layer | OSS Tool / Repo from `awesome-web-agents` | License | Role in WIS Ecosystem |
|---|---|---|---|
| **Browser Session & Live Takeover** | [`steel-dev/steel-browser`](https://github.com/steel-dev/steel-browser) (`steel-sdk==0.24.0`, installed) | Apache-2.0 | Persistent CDP sessions, cookie isolation, `live_view_url` iframe for human takeover (login, 2FA, CAPTCHA, CVV payment) |
| **Isolated Multi-Profile Chromium** | [`Clawbrowser`](https://github.com/clawbrowser/clawbrowser) / [`invisible-playwright`](https://github.com/feder-cr/invisible_playwright) | OSS | Per-profile fingerprint/proxy isolation over standard CDP when strict anti-bot sites block shared profiles |
| **Autonomous Form & Flow Execution** | [`Browser-Use`](https://github.com/Browser-Use/browser-use) (`1.0.9`, installed) + [`Skyvern-AI`](https://github.com/Skyvern-AI/skyvern) + [`CUGA`](https://github.com/cuga-project/cuga-agent) | MIT / AGPL / Apache-2.0 | Vision+DOM multi-step navigation, dropdown/date pickers, hybrid API + browser execution (`CUGA`), `@controller.action` `ask_human` & `upload_file` |
| **Recursive Crawl & Coverage** | [`Crawl4AI`](https://github.com/unclecode/crawl4ai) (`0.9.6`, installed) + [`Steel Atlas`](https://github.com/steel-dev/atlas) + [`Zoom Search`](https://github.com/goofrey/zoom-search) | Apache-2.0 / MIT | `BFSDeepCrawlStrategy`, `CoverageLedger` convergence audits, authoritative domain zoom-in |
| **DOM Compression & Prompt Shield** | [`Plasmate`](https://github.com/plasmate-labs/plasmate) (`0.4.1`, installed) + [`Agent-E`](https://github.com/EmergenceAI/Agent-E) + [`Agent Browser Shield`](https://github.com/pixiebrix/agent-browser-shield) pattern | Apache-2.0 / MIT | SOM DOM token compression (`17.5x`) + hidden CSS/comment stripping + indirect prompt injection & PII scrubbing |
| **Self-Healing Action Replay** | [`Webcmd`](https://github.com/agentrhq/webcmd) / [`Lumen`](https://github.com/omxyz/lumen) | OSS | Record successful multi-step site recipes (ATS search, login flow, pagination) into compiled repeatable skills |
| **Skill Contract & Trace Audit** | [`BrowserAct`](https://github.com/browser-act/skills) + [`BrowserTrace`](https://github.com/aaronlab/browsertrace) (`0.1.20`, installed) + [`ClawBench`](https://github.com/reacher-z/ClawBench) | MIT | Modular `SKILL.md` conventions, redacted local step-by-step traces, and deterministic HTTP-write request interception (`POST/PUT/DELETE` blocked until `ActionCard` approval) |

---

## 6. WIS Skill Catalog (`SKILL.md` & Dynamic Runtime Registry)

To mirror Claude's skill-loaded subagent delegation cleanly at runtime, WIS uses modular `SKILL.md` definitions scanned by a lightweight `SkillRegistry` (`services/api/app/skill_registry.py`):

- **Master Coordinator Skill:** [`SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/SKILL.md)
- **Modular Task Skills (dynamically selected per `TaskClassifier` output):**
  1. [`skills/deep-research/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/deep-research/SKILL.md) — `research_qa` (`ResearchSubagent`)
  2. [`skills/url-scrape-markdown/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/url-scrape-markdown/SKILL.md) — `scrape_to_md` (`ScrapeExportSubagent`)
  3. [`skills/recursive-crawl/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/recursive-crawl/SKILL.md) — `recursive_crawl` (`RecursiveCrawlerSubagent`)
  4. [`skills/browser-form-upload/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/browser-form-upload/SKILL.md) — `form_fill_and_upload` (`ActuatorSubagent`)
  5. [`skills/booking-checkout-hitl/SKILL.md`](file:///home/bhanu/Documents/Websites/WIS/skills/booking-checkout-hitl/SKILL.md) — `booking_transactional` (`ActuatorSubagent`)

### How Dynamic Skill Routing Works at Runtime
```text
Request -> IntentGuard (Safety) -> TaskClassifier (research_qa | scrape_to_md | recursive_crawl | form_fill_and_upload | booking_transactional)
        -> SkillRegistry.match(task_type, question) loads matching SKILL.md (allowed tools, autonomy level A3/A4, HITL policy, output contract)
        -> CoordinatorAgent spawns bounded Subagent with loaded Skill instructions & SDB gate
```
