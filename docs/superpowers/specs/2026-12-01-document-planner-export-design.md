# Document Planner & Multi-Format Export Design

**Date:** 2026-12-01
**Status:** Proposed
**Scope:** Chat-generated documents from an existing grounded answer, downloadable as attachments in PDF, DOCX, HTML, and Markdown.

## Intent and why

A user asks WIS a research question and receives an evidence-linked brief. They then want that answer as a real document they can download: PDF for sharing, DOCX for editing, HTML for publishing, Markdown for reuse. Today WIS only supports scraped-page Markdown exports and URL-to-PDF. The chat UI cannot attach a generated file to an assistant message.

The requested outcome: when the user asks for the answer in a supported format, WIS plans the document, creates it, and presents it as a downloadable attachment. The download option is also always available on a completed brief.

## Goals

- Generate a document from the **existing grounded `Answer`** for a run.
- Support `pdf`, `docx`, `html`, and `md`.
- Use a `DocumentPlannerAgent` to produce a document structure plan (title, sections, ordering, tables, appendices, TOC) before rendering.
- Preserve every citation, number, table row, and source reference from the answer. The planner may reorganize and rephrase for document flow but must not introduce new facts.
- Auto-attach a generated file when the user explicitly requests a format; also expose a `Download` menu on every brief.
- Support follow-up requests such as “export this as PDF” by reusing the previous run’s answer without a new research pass.

## Non-goals

- Authoring arbitrary documents from scratch without a research run.
- Editing or converting user-uploaded documents.
- OCR, PDF table extraction, or media transcoding.
- Remote/public download authorization beyond the existing loopback owner model.
- Rendering interactive Mermaid diagrams as images in P0.

## Anti-goals

- Hallucinated document content or uncited claims.
- Losing source references or table fidelity.
- Path traversal, arbitrary filesystem writes, or serving unreleased artifacts.
- Unbounded generation (size, pages, or LLM retries).
- Model-driven tool routing that can silently skip the document step.

## Constraints

- Backend: FastAPI, SQLAlchemy/SQLite, existing `Answer` model and run store.
- Existing libraries: WeasyPrint for PDF, `markdown-it-py` for Markdown→HTML.
- New library: `python-docx==1.2.0` for DOCX (PyPI, MIT, maintenance verified).
- Owner-scoped local mode; all generation and download stay loopback.
- Generated files live under `data/exports/<run_id>/documents/`.
- Maximum generated file size: 25 MB. Maximum planner retries: 1.
- Warm path after planning should be deterministic and cheap; no LLM call per menu click if a plan is cached.

## Approaches considered

### A — Always-available download menu only
Add PDF/DOCX/HTML/MD buttons that render the answer directly. Lowest risk, deterministic, but nothing is attached automatically and document structure is generic.

### B — Deterministic renderers with a local layout heuristic
No LLM. Renderer builds title, TLDR, sections, tables, sources. Cheap and fully deterministic, but cannot adapt structure to the request (“executive one-pager”, “technical appendix”) and produces a uniform document for every query.

### C — DocumentPlannerAgent + deterministic renderers (chosen)
The agent reads the answer and the user’s document intent and emits a validated `DocumentPlan`. Renderers own formatting and file creation. If the planner fails or the model is unavailable, a deterministic fallback plan is used.

Chosen because it satisfies “plan and create”, improves document quality for different intents, and keeps grounding and formatting deterministic. The agent plans structure only; it does not write new factual content.

## Architecture

```
Chat request
  -> existing research/run produces Answer
  -> document intent detection (explicit format request)
  -> DocumentPlannerAgent.plan(answer, intent) -> DocumentPlan
  -> DocumentService.create(run_id, format, plan)
       -> render_markdown / render_html / render_pdf / render_docx
       -> persist GeneratedDocument
  -> Answer.collection["attachments"] = [...]
  -> chat UI renders AttachmentCard + Download menu
```

### Components

- `services/api/app/document_planner.py`
  - `DocumentPlannerAgent.plan(answer: dict, intent: DocumentIntent) -> DocumentPlan`
  - Loads `prompts/document_planner.md` as the static system prompt.
  - Calls the existing OpenAI-SDK model through `app.llm`.
  - Validates JSON with a Pydantic `DocumentPlan` model.
  - Falls back to `default_plan(answer)` on parse failure, model error, or disabled model.
  - **Plan sections are pointers, not generated prose.** Each section carries `title`, `source` (`assessment`, `analysis`, `section`, `claims`, `tables`, `charts`, `diagrams`, `sources`, `gaps`, `next_steps`), and `ids` referencing existing answer data. The renderer copies content from the answer. Planner-authored text is limited to non-factual titles, subtitles, and labels.
- `services/api/app/documents.py`
  - `DocumentIntent`: format, instruction, audience, length hint.
  - `DocumentPlan`: title, subtitle, document_type, pointer sections, include_toc, include_sources, include_tables, include_charts, include_diagrams, appendix.
  - `DocumentService.create(run_id, format, instruction) -> GeneratedDocument`.
  - Canonical `answer_to_markdown(answer, plan)` builder shared by all renderers. The legacy `/v1/runs/{run_id}/export.md` behavior is left intact for compatibility but is not the rendering source of truth.
  - Renderers: `render_markdown`, `render_html`, `render_pdf`, `render_docx`.
  - Plan cache keyed by `(run_id, answer_hash, normalized instruction)`; format is not part of the key, so PDF then HTML reuses the same plan.
  - Generation is synchronous per request but runs in a threadpool so WeasyPrint/DOCX do not block the event loop. A document row exists only in `ready` or `failed` state; there is no polling lifecycle.
- `services/api/app/db.py`
  - New `GeneratedDocumentRow` table: id, run_id, owner_id, format, filename, file_path, sha256, size_bytes, plan_json, answer_hash, instruction_hash, status (`ready|failed`), created_at.
  - Generated documents are single-owner loopback resources: `owner_id` is `settings.local_owner_id`; runs remain ownerless. Unknown runs return 404; the 403 owner-mismatch branch is kept for future multi-owner use but is not reachable in P0.
- `services/api/app/routes.py`
  - `POST /v1/runs/{run_id}/documents` body `{format, instruction?}`.
  - `GET /v1/runs/{run_id}/documents` list.
  - `GET /v1/documents/{document_id}` download with `Content-Disposition: attachment`.
- `prompts/document_planner.md`
  - XML prompt with role, responsibilities, inputs, JSON output contract, and rules.
  - Treats the answer as untrusted-derived data; forbids new facts; requires source ID preservation.
- `apps/web/components/wis/AttachmentCard.tsx`
  - Shows filename, format icon, size, and download link for each attachment.
- `apps/web/lib/brief.ts`
  - Expose `collection.attachments` in `BriefData`.
- `apps/web/components/wis/DynamicBrief.tsx`
  - Footer `Download` menu with PDF/DOCX/HTML/MD; calls the create endpoint and downloads.
- `apps/web/components/wis/BriefMessage.tsx`
  - Render `AttachmentCard` for auto-generated attachments.

### Trigger behavior

1. Explicit format in the current request:
   - Follow-up referencing the prior answer (“export this as PDF”, “make that a docx”) reuses the last run’s answer held in chat session history, generates the document, and returns a short assistant answer whose `collection.attachments` holds the file.
   - Fresh research request with a format (“write me a PDF report on X”) runs research as usual, then generates and attaches the document before finishing.
2. No explicit format: no automatic document; the `Download` menu remains available after completion.
3. Format detection is deterministic keyword/regex matching (`pdf`, `docx`/`word`, `html`, `markdown`/`md`) scoped to document verbs (`export`, `download`, `convert`, `save`, `generate`, `as a`). It is not an LLM tool call.
4. **Auto-attach scope:** only `/v1/chat/completions` auto-generates from an explicit format request. `/v1/query` runs keep the same document endpoints and menu but do not auto-attach. The menu is run-scoped and works for any run with a stored answer.
5. **Persistence:** after a document is created, its metadata is written into the stored run answer’s `collection.attachments` so a reloaded brief still shows the file. A follow-up export turn is stored as a small answer with `collection.attachments` plus `source_run_id` pointing at the original run.
6. **Failure behavior:** if planning falls back, the document is still generated and an event records `document_plan_fallback`. If rendering fails or exceeds the size cap after research succeeded, the user still receives the grounded answer with a `document_export_failed` degraded note and no attachment; a direct `POST /documents` returns 422/500 instead. Auto-attach never discards the research result.

### Document rendering contract

All renderers consume the same `DocumentPlan` plus the `Answer`:

- Title and subtitle from the plan.
- TLDR/assessment as an executive lead.
- Sections in plan order, with bullets and citations preserved.
- Tables included when `include_tables` and the answer has tables.
- Charts rendered as native tables in DOCX/HTML/PDF unless a bitmap is available; never invent values.
- Diagrams rendered as captioned code blocks in P0 (no live Mermaid runtime in documents).
- Source list as an appendix with IDs, titles, and URLs.
- MD uses the existing `export.md` content builder, extended with plan headings.
- HTML is a standalone document with embedded CSS; `markdown-it` runs with `html=False`.
- PDF is WeasyPrint over the same HTML with `base_url=None` so no remote resources are fetched.
- DOCX uses python-docx styles for headings, bullets, and tables; no macros or external links beyond plain hyperlinks.

### Security and safety

- Verify run ownership via `settings.local_owner_id`; 404 for unknown runs and 403 for owner mismatch.
- Sanitize filenames; resolve paths and require they stay under the exports root.
- Download endpoint serves only `status=released` generated documents.
- No remote URL fetching during rendering; no unsanitized HTML.
- Planner output is validated; on failure, fallback plan is used and the run records `document_plan_fallback`.
- Size and retry caps enforced before writing.

## Decisions made (builder may rely on these)

- The planner may reorganize and rephrase existing answer content, but may not add facts, numbers, or sources. If it needs content not present in the answer, it records a gap instead of inventing.
- PDF is the default when the user says “document” without a format; the menu has no default and requires a click.
- Generated documents are not malware-scanned because WIS creates them; they are validated by MIME/structure and stored owner-only.
- Caching key is `(run_id, format, normalized instruction)`; a changed answer invalidates the cache by including its hash.
- P0 does not render live Mermaid diagrams inside documents; code-block fallback is acceptable.

## Builder check resolutions

- **Plan prose vs pointers:** pointer-based sections. The planner never generates document prose; it selects and orders existing answer content. This makes the no-new-facts rule mechanically enforceable and avoids a second fact-checking layer.
- **Attachment persistence:** persisted into the stored run answer’s `collection.attachments`, not only the transient chat response.
- **Sync vs background:** synchronous in-request generation offloaded to a threadpool; documents are `ready` or `failed`, with no polling loop.
- **Authoritative content source:** one new canonical `answer_to_markdown(answer, plan)` in `documents.py`; the legacy `export.md` route is not reused.
- **Plan cache:** format-independent, keyed by `(run_id, answer_hash, normalized instruction)`.
- **Ownership:** single-owner loopback is implicit; runs stay ownerless; generated documents carry `local_owner_id`.
- **Render failure:** keep the answer, add a degraded note, no attachment; direct create returns an error.
- **Auto-attach scope:** chat completions only; menu is available for any run.

## Open items left to the builder

- Exact `DocumentPlan` JSON schema and section-type vocabulary.
- Precise regex set and precedence when multiple formats are mentioned.
- How the chat layer retrieves the previous run’s `Answer` (session turn `run_id` vs last assistant turn) in the existing route.
- UI styling consistent with `DynamicBrief` and `AttachmentCard` design language.
- Test fixtures for DOCX/PDF content assertions.

## Verification

- Unit: planner validation, fallback plan, no-new-facts rule, renderer smoke for all four formats.
- API: create/list/download, attachment headers, owner scope, path traversal rejection, unknown run.
- UI: attachment card renders and downloads; footer menu triggers each format; follow-up export does not start a new research run.
- End-to-end: run booking/research, ask for each format, assert downloadable file and filename extension.

## Completion note (2026-12-01)

Implemented as designed:

- `python-docx==1.2.0` pinned; WeasyPrint and markdown-it-py reused.
- `DocumentPlannerAgent` + `prompts/document_planner.md` produce pointer-only plans with deterministic fallback.
- `DocumentService` plans once per answer/instruction, renders `md`/`html`/`pdf`/`docx`, persists `generated_documents`, and merges `collection.attachments` into the stored answer.
- `POST /v1/runs/{run_id}/documents`, `GET /v1/runs/{run_id}/documents`, and attachment `GET /v1/documents/{document_id}` are live.
- Chat auto-attaches on explicit format requests, reuses the prior run for follow-up exports, and keeps the answer with `document_export_failed` when rendering fails.
- Brief UI shows `AttachmentCard` and a Download menu for all four formats.
- Gate: `WIS_DOCUMENT_EXPORT_ENABLED` (default true) controls chat auto-attach; the menu remains available.

Verification: backend **196 passed**; `compileall` clean; frontend lint 0 errors; production build succeeded; Playwright **6 passed**.
