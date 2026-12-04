# Answer Depth and Plain Response Implementation Plan

> **For agentic workers:** Follow `AGENTS.md`: implement behavior first and add/update regression tests after implementation; do not use test-first.

**Goal:** Improve answer depth and task routing while rendering assistant answers as plain Markdown text, without OpenUI/report panels.

**Architecture:** Keep the existing FastAPI/OpenAI-compatible research pipeline, task classifier, sandboxed Browser-Use navigation, approved action workflows, assistant-ui chat runtime, and ReactMarkdown. Remove the structured report renderer and plan-preview UI. Parse hidden answer metadata only for workflow controls, not for rendering the answer.

**Tech Stack:** Python 3.12, FastAPI, existing OpenAI Python SDK, Next.js/React, assistant-ui, ReactMarkdown, pytest and Playwright already in the repository.

**Spec:** `docs/superpowers/specs/2026-12-03-answer-depth-dynamic-structure-design.md`

## Global Constraints

- Complex explanations and analysis must not use the concise general-knowledge shortcut.
- Task classification chooses research/search, browser automation, or an existing action workflow before direct answers.
- Browser-Use stays inside bwrap/NetworkGuard; sensitive data and high-impact writes remain behind the project controls.
- Non-sensitive Browser-Use writes require classifier `requires_write=true`, an explicit target URL, and an origin-scoped NetworkGuard policy.
- A Browser-Use write is enabled only when the classifier marks an explicit task as state-changing and the user supplied a target URL; NetworkGuard scopes the write to that origin and blocks credential/payment/CAPTCHA flows.
- Do not manufacture charts, tables, or diagrams when evidence does not support them.
- Visible assistant answer is Markdown text only. Keep separate action/secure-input/browser-takeover/document controls where required by a workflow.
- Remove OpenUI/JSON-render/map/chart/diagram frontend dependencies that no longer have callers.
- Implement before updating tests. Do not commit unless explicitly requested.

## Review Focus

- Complex requests must bypass the direct-answer shortcut.
- Browser navigation requests must reach the task classifier and Browser-Use only with a validated target; booking/form writes remain on existing workflows.
- Classifier-approved writes may reach only the requested origin; secret-bearing URL/query/body data, credentials, OTP, CAPTCHA, payment, checkout, and DELETE operations must be blocked or handed to a human.
- Browser-Use result URLs must be actually visited and pass URL, domain, and content safety checks.
- Model failure must remain visibly degraded and must not turn source snippets into ordinary claims.
- Unsupported visualizations must remain absent.
- WIS metadata and legacy plan markers must never appear in visible Markdown, and no report panels/tabs/components should render.
- Existing approval, secure-input, browser-control, attachment, and history behavior must not regress.

---

### Task 1: Improve routing and synthesis behavior

**Files:**
- Modify: `services/api/app/routes.py`
- Modify: `services/api/app/task_classifier.py`
- Modify: `services/api/app/engine.py`
- Modify: `services/api/app/response_planner.py`
- Modify: `services/api/app/browser_runner.py`
- Modify: `services/api/app/recipes/booking.py`
- Modify: `services/api/app/recipes/form_upload.py`
- Modify: `prompts/task_classifier.md`
- Modify: `prompts/browser_navigate.md`
- Modify: `prompts/response_planner.md`
- Modify: `prompts/synthesizer.md`

**Interfaces:**
- Preserve `_should_direct_answer(question, upload_ids, inputs)`; it only permits simple direct requests and not complex/browser/action tasks.
- `RunEngine.start(task, task_classification=None)` reuses the validated chat classification; other callers still use the engine's classifier fallback.
- Browser-Use 1.0.9 navigation returns typed completion, summary, findings, limitations, and actually visited URLs.
- Existing form/booking write workflows keep their current approval and human-takeover contracts.

- [ ] Route complex questions through evidence search and synthesis; preserve simple direct answers.
- [ ] Classify chat tasks before direct answers and pass that classification to the engine to avoid double classification.
- [ ] Route explicit browser navigation/inspection to Browser-Use; route booking/form actions to existing workflows; keep external checkout/payment at the human handoff.
- [ ] Use Browser-Use 1.0.9 typed output and configured run budgets while preserving bwrap, NetworkGuard, URL validation, and content safety.
- [ ] Remove forced sections/visualizations and synthetic fallback analytics; make synthesis failure explicit and degraded without raw-snippet claims.
- [ ] Enrich the response planner's digest with evidence and corroborated clusters.

### Task 2: Backend regressions after implementation

**Files:**
- Modify: `services/api/tests/test_fixes.py`
- Modify: `services/api/tests/test_improvements.py`
- Modify: `services/api/tests/test_chat_direct.py`
- Modify: `services/api/tests/test_document_chat.py`
- Modify: `services/api/tests/test_workflows.py`

- [ ] Cover direct/simple vs complex routing, Browser-Use/action classification, and classification reuse in the chat route.
- [ ] Cover evidence-conditional visualizations and explicit degraded fallback behavior.
- [ ] Cover Browser-Use result URL/content filtering and task completion without a live model/browser.
- [ ] Run focused API tests and record missing environment dependencies if collection remains blocked.

### Task 3: Replace structured report UI with plain Markdown

**Files:**
- Modify: `apps/web/components/wis/BriefMessage.tsx`
- Modify: `apps/web/components/wis/AttachmentCard.tsx`
- Modify: `apps/web/app/RuntimeProvider.tsx`
- Modify: `services/api/app/routes.py` (remove chat-only response-plan deltas)
- Add: `apps/web/lib/answer-metadata.ts`
- Delete: `apps/web/lib/brief.ts`
- Delete: `apps/web/components/wis/DynamicBrief.tsx`
- Delete: `apps/web/components/wis/ReportCatalog.tsx`
- Delete: `apps/web/components/wis/OpenUIMap.tsx`
- Delete: `apps/web/types/svg-maps.d.ts`
- Delete: `apps/web/public/maplibre-gl-worker.mjs`
- Update: `apps/web/package.json` and `apps/web/package-lock.json`

**Interfaces:**
- `BriefMessage` renders cleaned Markdown through the existing ReactMarkdown/remark-gfm path.
- `parseAnswerMetadata` extracts only `run_id`, `collection`, and generated-document attachments needed by task-control surfaces.
- Hidden `WIS_BRIEF` and legacy `WIS_PLAN` comments never appear in visible output.
- Preserve workflow cards, secure-input forms, browser takeover controls, and generated-document links only when corresponding metadata exists.

- [ ] Replace the report-card branch with plain Markdown rendering.
- [ ] Remove the plan-preview marker protocol from `RuntimeProvider` and the chat SSE response.
- [ ] Remove unused OpenUI/JSON-render components, map assets, and dependencies.
- [ ] Keep answer metadata hidden while retaining explicit workflow controls.

### Task 4: Frontend regression coverage and verification

**Files:**
- Replace: `apps/web/tests/dynamic-report.spec.ts` with `apps/web/tests/plain-response.spec.ts`
- Modify: `apps/web/playwright.config.ts` to support an already-running server via `WIS_E2E_BASE_URL`

- [ ] Assert Markdown renders and metadata remains hidden; ensure no report tabs or OpenUI components appear.
- [ ] Assert explicit action controls remain available when the metadata requests them.
- [ ] Run `npm run lint`, `npm run build`, and the focused Playwright test.
- [ ] Run focused API pytest tests; record environment blockers without claiming they passed.
- [ ] Inspect changed files and perform a final read-only review; do not commit.
