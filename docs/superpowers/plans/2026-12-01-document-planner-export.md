# Document Planner & Multi-Format Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Turn a completed grounded chat answer into a downloadable PDF, DOCX, HTML, or Markdown document, planned by a DocumentPlannerAgent and always available from the brief.

**Architecture:** A pointer-based `DocumentPlan` selects and orders existing answer content; deterministic renderers own formatting. A `DocumentService` plans, caches, renders, persists a `GeneratedDocumentRow`, and writes attachment metadata back into the stored answer. Chat auto-attaches on explicit format asks; every brief gets a Download menu.

**Tech Stack:** FastAPI, SQLAlchemy/SQLite, OpenAI SDK (existing `LLM`), WeasyPrint, markdown-it-py, python-docx 1.2.0, Next.js/assistant-ui, pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-document-planner-export-design.md`

## Global Constraints

- Formats: `pdf`, `docx`, `html`, `md` only.
- Planner sections are pointers into existing answer content; planner-authored text is non-factual titles/labels only.
- Preserve citations, numbers, table rows, and source IDs; never invent facts.
- Generated files live under `data/exports/<run_id>/documents/`; max 25 MB.
- Owner-scoped local mode: documents carry `settings.local_owner_id`; runs stay ownerless.
- Download responses use `Content-Disposition: attachment`.
- HTML rendering uses `markdown-it` with `html=False`; PDF uses WeasyPrint with `base_url=None`.
- DOCX uses `python-docx==1.2.0`; pin it in `services/api/requirements.txt`.
- Auto-attach only in `/v1/chat/completions`; menu works for any run.
- Render failure keeps the answer and adds `document_export_failed`; it never discards research.
- No new third-party dependency other than `python-docx==1.2.0`.

## Review Focus

- **Planner invents facts:** a plan with a section that is not a pointer or references unknown IDs must fall back, never render invented prose. Pinned in `test_document_planner.py`.
- **Attachment disappears on reload:** a generated document must be present in the stored run answer after creation. Pinned in `test_document_service.py`.
- **Path traversal or cross-run download:** document IDs and filenames must not escape the exports root. Pinned in `test_document_api.py`.
- **Rendering fails after research:** the chat response must still contain the grounded answer plus a degraded note. Pinned in `test_document_chat.py`.
- **Follow-up export triggers fresh research:** “export this as PDF” must reuse the prior run. Pinned in `test_document_chat.py`.

---

### Task 1: Dependency, schema, and persistence helpers

**Files:**
- Modify: `services/api/requirements.txt`
- Modify: `services/api/app/db.py`
- Test: `services/api/tests/test_documents_db.py`

**Interfaces:**
- Consumes: `db.Base`, `db.SessionLocal`, `db._now`, `settings.local_owner_id`.
- Produces: `db.GeneratedDocumentRow`; `db.save_generated_document(document_id, run_id, owner_id, format, filename, file_path, sha256, size_bytes, plan_json, answer_hash, instruction_hash, status) -> dict`; `db.get_generated_document(document_id) -> dict | None`; `db.list_generated_documents(run_id) -> list[dict]`.

- [x] **Step 1: Write the failing test**

```python
def test_generated_document_round_trip(tmp_path, monkeypatch):
    _bind_db(tmp_path, monkeypatch)
    rec = db.save_generated_document(
        "doc_1", "run_1", "local", "pdf", "report.pdf", "/tmp/report.pdf",
        "sha", 123, "{}", "answer-hash", "instr-hash", "ready",
    )
    assert rec["format"] == "pdf"
    assert db.get_generated_document("doc_1")["filename"] == "report.pdf"
    assert [r["id"] for r in db.list_generated_documents("run_1")] == ["doc_1"]
```

- [x] **Step 2: Run test to verify it fails**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_documents_db.py -v`
Expected: FAIL with `AttributeError: ... GeneratedDocumentRow` or missing save function.

- [x] **Step 3: Add the dependency and table**

Add `python-docx==1.2.0` to `requirements.txt`. Add this table after `ExportRow`:

```python
class GeneratedDocumentRow(Base):
    __tablename__ = "generated_documents"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(String, index=True, nullable=False)
    owner_id: Mapped[str] = mapped_column(String, nullable=False)
    format: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    answer_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    instruction_hash: Mapped[str] = mapped_column(String, nullable=False, default="")
    status: Mapped[str] = mapped_column(String, nullable=False, default="ready")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
```

Implement the three helpers using the same `SessionLocal`/`_now` patterns as `save_export`/`get_export`.

- [x] **Step 4: Run test to verify it passes**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_documents_db.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add services/api/requirements.txt services/api/app/db.py services/api/tests/test_documents_db.py
git commit -m "feat: add generated document persistence"
```

---

### Task 2: DocumentPlannerAgent, prompt, and fallback

**Files:**
- Create: `services/api/app/document_planner.py`
- Create: `prompts/document_planner.md`
- Test: `services/api/tests/test_document_planner.py`

**Interfaces:**
- Consumes: `app.llm.LLM`, `app.prompts_loader.load_prompt`.
- Produces: `DocumentPlanSection(title: str, source: str, ids: list[str] = [])`; `DocumentPlan(title, subtitle, document_type, sections, include_toc, include_sources, include_tables, include_charts, include_diagrams, appendix)`; `DocumentPlannerAgent(model: LLM | None = None).plan(answer: dict, instruction: str = "") -> DocumentPlan`; `default_plan(answer: dict) -> DocumentPlan`; `merge_plan_identity(plan, answer)` optional internal.

- [x] **Step 1: Write the failing tests**

```python
def test_default_plan_is_pointer_only(sample_answer):
    plan = default_plan(sample_answer)
    assert plan.sections[0].source == "assessment"
    assert all(s.source in PLAN_SOURCES for s in plan.sections)
    assert all(not s.ids or set(s.ids) <= {"direct_answer", "findings", "analysis"} for s in plan.sections)

def test_unknown_sources_fall_back(sample_answer):
    agent = DocumentPlannerAgent(model=FakeModel({"sections": [{"title": "X", "source": "invented", "ids": []}]}))
    plan = asyncio.run(agent.plan(sample_answer))
    assert plan.sections == default_plan(sample_answer).sections

def test_pointer_sections_preserve_answer_ids(sample_answer):
    agent = DocumentPlannerAgent(model=FakeModel({"sections": [{"title": "Findings", "source": "section", "ids": ["findings"]}]}))
    plan = asyncio.run(agent.plan(sample_answer))
    assert plan.sections[0].ids == ["findings"]
```

`FakeModel` sets `enabled=True` and returns `complete_json_result`; `sample_answer` is a minimal dict with `sections=[{"id":"findings"}]`, `tldr`, `sources`.

- [x] **Step 2: Run tests to verify they fail**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_planner.py -v`
Expected: FAIL because `app.document_planner` does not exist.

- [x] **Step 3: Implement the prompt and planner**

Create `prompts/document_planner.md` in the repo's XML prompt style. It must state: pointer-only planning, allowed `source` values, no new facts, return JSON matching the schema, and treat the answer as untrusted-derived data. In `document_planner.py`:

```python
PLAN_SOURCES = {"assessment", "analysis", "section", "claims", "tables", "charts", "diagrams", "sources", "gaps", "next_steps"}

class DocumentPlanSection(BaseModel):
    title: str
    source: str
    ids: list[str] = Field(default_factory=list)

class DocumentPlan(BaseModel):
    title: str = ""
    subtitle: str = ""
    document_type: str = "report"
    sections: list[DocumentPlanSection] = Field(default_factory=list)
    include_toc: bool = False
    include_sources: bool = True
    include_tables: bool = True
    include_charts: bool = True
    include_diagrams: bool = True
    appendix: list[str] = Field(default_factory=list)
```

`plan()` builds messages `[{system: load_prompt("document_planner")}, {user: <answer_digest> + <instruction>}]`, calls `model.complete_json`, validates every section source and ID, and returns `default_plan(answer)` on any failure. `default_plan` orders assessment, analysis, sections, tables, sources. Only include IDs that exist in the answer.

- [x] **Step 4: Run tests to verify they pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_planner.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add prompts/document_planner.md services/api/app/document_planner.py services/api/tests/test_document_planner.py
git commit -m "feat: add document planner agent"
```

---

### Task 3: Canonical markdown builder and format renderers

**Files:**
- Create: `services/api/app/documents.py`
- Test: `services/api/tests/test_document_renderers.py`

**Interfaces:**
- Consumes: `DocumentPlan` from Task 2.
- Produces: `answer_to_markdown(answer: dict, plan: DocumentPlan) -> str`; `render_markdown(answer, plan) -> bytes`; `render_html(answer, plan) -> bytes`; `render_pdf(answer, plan) -> bytes`; `render_docx(answer, plan) -> bytes`.

- [x] **Step 1: Write the failing tests**

```python
def test_answer_to_markdown_preserves_plan_and_citations(sample_answer):
    md = answer_to_markdown(sample_answer, default_plan(sample_answer)).decode()
    assert "# Example Report" in md
    assert "[s1]" in md
    assert "| Column |" in md

def test_html_and_pdf_render(sample_answer):
    plan = default_plan(sample_answer)
    html = render_html(sample_answer, plan)
    pdf = render_pdf(sample_answer, plan)
    assert b"<html" in html.lower()
    assert "<script" not in html.lower()
    assert pdf.startswith(b"%PDF")

def test_docx_is_valid_zip_with_document_xml(sample_answer):
    data = render_docx(sample_answer, default_plan(sample_answer))
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "word/document.xml" in archive.namelist()
        assert b"Example Report" in archive.read("word/document.xml")
```

- [x] **Step 2: Run tests to verify they fail**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_renderers.py -v`
Expected: FAIL because `app.documents` does not exist.

- [x] **Step 3: Implement the builder and renderers**

Implement `answer_to_markdown` to walk `plan.sections`:
- `assessment` → `## Executive summary` + `answer["tldr"]`
- `analysis` → `## Analysis` + `answer["analysis"]`
- `section` with IDs → each matching `answer["sections"]` heading/body/bullets
- `claims` → numbered bullets with `[sN]` anchors
- `tables`, `charts`, `diagrams`, `sources`, `gaps`, `next_steps` → their existing answer structures
- `appendix` entries → source list, gaps, next steps as requested
Always append a `## Sources` list with `[sN] title — url`.

`render_html` = `markdown_it` (`commonmark`, `{"html": False}`) wrapped in a standalone document with embedded CSS and escaped title. `render_pdf` = WeasyPrint `HTML(string=html).write_pdf()` (set `base_url=None`). `render_docx` = `python-docx` parsing the markdown line by line: headings, bullets, numbered items, tables, and paragraphs; hyperlinks as plain text. No remote fetches, no macros.

- [x] **Step 4: Run tests to verify they pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_renderers.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add services/api/app/documents.py services/api/tests/test_document_renderers.py
git commit -m "feat: render answers to pdf, docx, html, and markdown"
```

---

### Task 4: DocumentService, intent parsing, caching, and attachment persistence

**Files:**
- Modify: `services/api/app/documents.py`
- Test: `services/api/tests/test_document_service.py`

**Interfaces:**
- Consumes: Task 1 DB helpers, Task 2 planner, Task 3 renderers, `db.get_run`, `db.save_run_answer`.
- Produces: `DocumentIntent(format: str, instruction: str = "")`; `DocumentService(root: Path | None = None, planner: DocumentPlannerAgent | None = None, model=None)`; `DocumentService.create(run_id: str, fmt: str, instruction: str = "") -> dict`; `DocumentService.list(run_id: str) -> list[dict]`; `detect_document_intent(question: str) -> DocumentIntent | None`; `merge_attachment(answer: dict, record: dict) -> dict`.

- [x] **Step 1: Write the failing tests**

```python
def test_detect_document_intent():
    assert detect_document_intent("export this as a PDF").format == "pdf"
    assert detect_document_intent("make that a word doc").format == "docx"
    assert detect_document_intent("save it as markdown").format == "md"
    assert detect_document_intent("what is the weather") is None

def test_create_persists_file_and_answer_attachment(tmp_path, monkeypatch, sample_run):
    _bind_db(tmp_path, monkeypatch)
    service = DocumentService(root=tmp_path / "exports", planner=FakePlanner())
    rec = service.create(sample_run.id, "md")
    assert Path(rec["file_path"]).is_file()
    run = db.get_run(sample_run.id)
    assert run["answer"]["collection"]["attachments"][0]["document_id"] == rec["id"]

def test_plan_is_reused_across_formats(tmp_path, monkeypatch, sample_run):
    _bind_db(tmp_path, monkeypatch)
    planner = CountingPlanner()
    service = DocumentService(root=tmp_path / "exports", planner=planner)
    service.create(sample_run.id, "md")
    service.create(sample_run.id, "html")
    assert planner.calls == 1

def test_render_failure_returns_error_and_keeps_answer(tmp_path, monkeypatch, sample_run):
    _bind_db(tmp_path, monkeypatch)
    service = DocumentService(root=tmp_path / "exports", planner=FakePlanner(), renderers={"pdf": raising_renderer})
    with pytest.raises(DocumentRenderError):
        service.create(sample_run.id, "pdf")
    assert db.get_run(sample_run.id)["answer"]["tldr"] == sample_answer["tldr"]
```

- [x] **Step 2: Run tests to verify they fail**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_service.py -v`
Expected: FAIL because the service/intent functions do not exist.

- [x] **Step 3: Implement the service**

- `detect_document_intent`: regex for formats `pdf`, `docx|word doc`, `html`, `md|markdown` plus a document verb (`export|download|convert|save|generate|make|write|as a`); return the first matched format.
- `DocumentService.create`: load run and answer, hash `json.dumps(answer, sort_keys=True)`, normalize instruction, reuse a cached plan keyed `(run_id, answer_hash, instruction_hash)`, call planner once, render to bytes, enforce 25 MB, write to `root/<run_id>/documents/<doc_id>_<slug>.<ext>`, compute sha256, persist via `db.save_generated_document`, then `merge_attachment` into the stored answer and `db.save_run_answer`.
- `merge_attachment` appends to `answer.setdefault("collection", {}).setdefault("attachments", [])`, replacing an entry with the same `document_id`.
- Wrap renderer exceptions in `DocumentRenderError`. Planner fallback is not an error.

- [x] **Step 4: Run tests to verify they pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_service.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add services/api/app/documents.py services/api/tests/test_document_service.py
git commit -m "feat: add document service and intent detection"
```

---

### Task 5: Document API endpoints

**Files:**
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_document_api.py`

**Interfaces:**
- Consumes: `DocumentService`, `db.get_run`, `settings.data_dir`.
- Produces: `POST /v1/runs/{run_id}/documents` → `{"document": {...}}`; `GET /v1/runs/{run_id}/documents` → `{"documents": [...]}`; `GET /v1/documents/{document_id}` → `FileResponse` attachment.

- [x] **Step 1: Write the failing tests**

```python
def test_create_and_download_document(client, sample_run):
    created = client.post(f"/v1/runs/{sample_run.id}/documents", json={"format": "md"})
    assert created.status_code == 200
    doc = created.json()["document"]
    downloaded = client.get(f"/v1/documents/{doc['id']}")
    assert downloaded.status_code == 200
    assert "attachment" in downloaded.headers["content-disposition"]
    assert downloaded.headers["content-type"].startswith("text/markdown")

def test_unknown_run_and_document_are_404(client):
    assert client.post("/v1/runs/run_missing/documents", json={"format": "pdf"}).status_code == 404
    assert client.get("/v1/documents/doc_missing").status_code == 404

def test_download_cannot_escape_exports_root(client, sample_run):
    rec = service.create(sample_run.id, "md")
    db.save_generated_document(rec["id"], sample_run.id, "local", "md", "x.md", "/etc/passwd", "", 0, "{}", "", "", "ready")
    assert client.get(f"/v1/documents/{rec['id']}").status_code == 404
```

- [x] **Step 2: Run tests to verify they fail**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_api.py -v`
Expected: FAIL with 404/405 for the new routes.

- [x] **Step 3: Implement the routes**

Add `DocumentCreateRequest(format: str, instruction: str = "")`. `POST` validates format, loads the run (404 if missing), calls the service, returns the record. `GET /v1/documents/{id}` loads the record, resolves `file_path`, requires it to be a real file under `Path(settings.data_dir)/"exports"`, and returns `FileResponse(media_type=<mime>, filename=<filename>, headers={"Content-Disposition": f'attachment; filename="{filename}"'})`.

- [x] **Step 4: Run tests to verify they pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_api.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add services/api/app/routes.py services/api/tests/test_document_api.py
git commit -m "feat: expose document creation and download API"
```

---

### Task 6: Chat auto-attach and follow-up reuse

**Files:**
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_document_chat.py`

**Interfaces:**
- Consumes: `detect_document_intent`, `DocumentService.create`, `merge_attachment`, `chat_memory.prepare(...).prior_run_ids`, `_answer_text`.
- Produces: chat responses whose stored answer has `collection.attachments`; follow-up export turns with no new research run.

- [x] **Step 1: Write the failing tests**

```python
def test_explicit_fresh_request_auto_attaches(client, sample_run, monkeypatch):
    monkeypatch.setattr(routes.document_service, "create", fake_create)
    resp = client.post("/v1/chat/completions", json={
        "stream": False,
        "messages": [{"role": "user", "content": "Write me a PDF report on Example"}],
    })
    assert "WIS_BRIEF" in resp.json()["choices"][0]["message"]["content"]
    assert fake_create.called_with_format == "pdf"

def test_followup_export_reuses_prior_run(client, sample_run, monkeypatch):
    monkeypatch.setattr(chat_memory, "prepare", lambda *a, **k: SimpleNamespace(resolved_question="export this as pdf", context_text="", prior_run_ids=[sample_run.id]))
    monkeypatch.setattr(routes.document_service, "create", fake_create)
    monkeypatch.setattr(routes.engine, "start", lambda task: pytest.fail("must not start research"))
    resp = client.post("/v1/chat/completions", json={
        "stream": False,
        "messages": [{"role": "user", "content": "export this as pdf"}],
    })
    assert resp.status_code == 200

def test_render_failure_keeps_answer(client, sample_run, monkeypatch):
    monkeypatch.setattr(routes.document_service, "create", lambda *a, **k: (_ for _ in ()).throw(DocumentRenderError("boom")))
    resp = client.post("/v1/chat/completions", json={
        "stream": False,
        "messages": [{"role": "user", "content": "export this as pdf"}],
    })
    content = resp.json()["choices"][0]["message"]["content"]
    assert "WIS_BRIEF" in content
    assert "document_export_failed" in content
```

- [x] **Step 2: Run tests to verify they fail**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_chat.py -v`
Expected: FAIL because auto-attach is not wired.

- [x] **Step 3: Implement chat integration**

In `chat_completions`, after `mem_ctx = await chat_memory.prepare(...)`:
- `intent = detect_document_intent(question)`.
- If `intent` and the question is a follow-up export (contains `this|that|it|the report|the brief|previous|above` or ≤12 words) and `mem_ctx.prior_run_ids`: load the latest prior run, call `document_service.create(prior_run_id, intent.format, intent.instruction)`, build a small answer dict with `collection.attachments`, record the assistant turn with `run_id=prior_run_id`, and return/stream `_answer_text(answer)` without calling `engine.start`.
- Otherwise run research as today. After the run reaches a returnable state and `intent` is set, call `document_service.create(run_id, intent.format, intent.instruction)` in a threadpool, `merge_attachment` into the local answer and the stored answer, and record the assistant turn with the attachment.
- On `DocumentRenderError`, add `document_export_failed` to `answer["degraded"]`, do not attach, and continue delivering the answer.
- For streaming, perform the same generation before yielding the final text chunk.

- [x] **Step 4: Run tests to verify they pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_document_chat.py -v`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add services/api/app/routes.py services/api/tests/test_document_chat.py
git commit -m "feat: auto-attach generated documents in chat"
```

---

### Task 7: UI attachment card and download menu

**Files:**
- Modify: `apps/web/lib/brief.ts`
- Create: `apps/web/components/wis/AttachmentCard.tsx`
- Modify: `apps/web/components/wis/DynamicBrief.tsx`
- Modify: `apps/web/components/wis/BriefMessage.tsx`
- Test: `apps/web/tests/document-export.spec.ts`

**Interfaces:**
- Consumes: `collection.attachments` entries `{document_id, format, filename, download_url, size_bytes}`.
- Produces: `<AttachmentCard attachments={...} />`; footer Download menu buttons named `Download PDF`, `Download DOCX`, `Download HTML`, `Download Markdown`.

- [x] **Step 1: Write the failing UI test**

```ts
test("download menu creates and downloads a pdf", async ({ page }) => {
  await page.route("**/wis-api/v1/runs/run_1/documents", async (route) => {
    await route.fulfill({ json: { document: { id: "doc_1", format: "pdf", filename: "report.pdf", download_url: "/v1/documents/doc_1" } } });
  });
  await page.goto("/dev/ui");
  await page.getByRole("button", { name: "Download" }).click();
  await expect(page.getByRole("menuitem", { name: "Download PDF" })).toBeVisible();
});

test("attachment card renders a download link", async ({ page }) => {
  await page.goto("/dev/ui?attachments=1");
  await expect(page.getByRole("link", { name: /report\.pdf/ })).toHaveAttribute("href", /\/v1\/documents\/doc_1/);
});
```

- [x] **Step 2: Run test to verify it fails**

Run: `cd apps/web && npm run test:e2e -- tests/document-export.spec.ts`
Expected: FAIL because the controls/components do not exist.

- [x] **Step 3: Implement the UI**

- Add `BriefAttachment` to `brief.ts` and map `answer.collection?.attachments`.
- `AttachmentCard` renders filename, format badge, size, and an anchor with `download` to `download_url`.
- `BriefText` renders `<AttachmentCard attachments={brief.attachments} />` next to the brief.
- `DynamicBrief` footer adds a Download menu. Each item POSTs to `/v1/runs/{runId}/documents` with `{format}` and then navigates to the returned `download_url`.
- Extend `/dev/ui` fixture to expose an attachment-mode sample for the e2e test.

- [x] **Step 4: Run test, lint, and build**

Run: `cd apps/web && npm run test:e2e -- tests/document-export.spec.ts && npm run lint && npm run build`
Expected: PASS, 0 lint errors.

- [x] **Step 5: Commit**

```bash
git add apps/web/lib/brief.ts apps/web/components/wis/AttachmentCard.tsx apps/web/components/wis/DynamicBrief.tsx apps/web/components/wis/BriefMessage.tsx apps/web/tests/document-export.spec.ts
git commit -m "feat: show document attachments and download menu"
```

---

### Task 8: End-to-end verification and rollout documentation

**Files:**
- Create: `services/api/tests/e2e/test_document_export.py`
- Modify: `.env.example`
- Modify: `docs/superpowers/specs/2026-12-01-document-planner-export-design.md` (completion note)
- Test: full suites.

**Interfaces:**
- Consumes: all prior tasks.
- Produces: evidence that all four formats download and that chat follow-up reuses the prior run.

- [x] **Step 1: Write the failing E2E test**

```python
def test_all_formats_download_from_a_completed_run(api_client, completed_run):
    for fmt, magic in (("md", b"#"), ("html", b"<"), ("pdf", b"%PDF"), ("docx", b"PK")):
        created = api_client.post(f"/v1/runs/{completed_run}/documents", json={"format": fmt})
        assert created.status_code == 200
        doc = created.json()["document"]
        body = api_client.get(f"/v1/documents/{doc['id']}").content
        assert body.startswith(magic)
```

- [x] **Step 2: Run test to verify it fails**

Run: `cd services/api && .venv/bin/python -m pytest tests/e2e/test_document_export.py -v`
Expected: FAIL if any format, endpoint, or header is missing.

- [x] **Step 3: Add configuration/documentation**

Add `WIS_DOCUMENT_EXPORT_ENABLED=true` to `.env.example` and gate auto-attach on it (menu still works when true). Record the dependency, endpoints, and disabled-state behavior in the design doc completion note.

- [x] **Step 4: Run full verification**

Run: `cd services/api && .venv/bin/python -m pytest -q && .venv/bin/python -m compileall -q app`
Run: `cd apps/web && npm run lint && npm run build && npm run test:e2e`
Expected: all backend tests pass, compileall clean, lint 0 errors, build succeeds, UI tests pass.

- [x] **Step 5: Commit**

```bash
git add services/api/tests/e2e/test_document_export.py .env.example docs/superpowers/specs/2026-12-01-document-planner-export-design.md
git commit -m "test: verify document export end to end"
```
