# Browser Automation P0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Deliver a local, durable, human-safe browser control plane that completes fixture booking and form/upload workflows through approved non-payment commit, live browser takeover, artifact capture, and payment reminders.

**Architecture:** WIS owns persistent Chrome profiles on private Xvfb displays. Python Playwright executes deterministic allowlisted actions over loopback CDP; Playwright CLI provides the live dashboard only. DBOS checkpoints transactional/browser workflows while SQLAlchemy remains the application source of truth for profiles, leases, approvals, executions, artifacts, secure inputs, and notifications. Browser-Use Agent is disabled in P0.

**Tech Stack:** FastAPI, SQLAlchemy/SQLite, DBOS, Python Playwright, Playwright CLI, Xvfb, mitmproxy, Apprise, ClamAV, Next.js/assistant-ui, pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-browser-automation-control-plane-design.md`

## Global Constraints

- P0 is single-owner, same-machine, loopback-only, with trusted local owner identity.
- No public tunnel or remote browser exposure until Authlib OIDC and remote authorization exist.
- Browser-Use Agent and `BrowserUseSearchProvider` are disabled by default in P0.
- Python Playwright is the deterministic action executor; Playwright CLI is dashboard/takeover only.
- One writer per browser profile; up to two concurrent profiles, each with its own Xvfb display.
- No passwords, OTPs, CVVs, card data, or payment automation.
- Personal form values use encrypted `secure_inputs`; chat text is redacted before IntentGuard/Classifier/model calls.
- Cookies/storage state remain only in owner-only Chrome profile directories.
- External commits require live-state ActionCards, single-use approval, idempotency ledger, and unknown-effect reconciliation.
- Stop before commit is terminal cancellation; Stop after dispatch is `effect_unknown`.
- P0 uploads: PDF, DOCX, TXT, PNG, JPEG; 10 MB/file, five files/request, 50 MB/run; malware scan required before external upload or download release.
- P0 egress allows public internet, configured OIDC/model/notification endpoints, and the exact loopback fixture origin only.
- Preserve at least 10 GB free disk; artifact TTL is seven days.
- No commits unless the user explicitly requests them.
- Every dependency addition must pass `precode_check`, official-doc review, exact version pinning, and `pip_search` for Python.

## Review Focus

- **Malicious page issues fetch/beacon/WebSocket write during agent mode:** fail closed in `test_network_guard.py` owned by Task 5.
- **Human types directly into Chrome outside the dashboard:** impossible in P0 because Chrome runs on a private Xvfb display; pinned by `test_local_browser_runtime.py` in Task 4.
- **Approval is replayed or state changes after approval:** fail closed in `test_transactions.py` owned by Task 7.
- **Personal values leak through chat, prompts, logs, or workflow payloads:** pinned by `test_secure_inputs.py` in Task 8.
- **Process dies after commit dispatch:** produce `effect_unknown`, never blind retry, pinned by `test_workflows.py` in Task 2 and `test_transactions.py` in Task 7.

---

### Task 1: Runtime foundation and dependency separation

**Files:**
- Modify: `services/api/requirements.txt`
- Modify: `services/api/requirements-browser.txt`
- Modify: `services/api/app/config.py`
- Modify: `services/api/app/main.py`
- Modify: `apps/web/package.json`
- Modify: `Makefile`
- Modify: `.env.example`
- Create: `services/api/app/runtime_readiness.py`
- Test: `services/api/tests/test_runtime_readiness.py`

**Interfaces:**
- Produces: `readiness_report() -> dict[str, Any]`
- Produces settings: `browser_automation_enabled`, `browser_max_concurrency`, `browser_profile_root`, `browser_artifact_ttl_seconds`, `browser_min_free_disk_gb`, `local_owner_id`, `secure_inputs_key`, `malware_scanner_command`.

- [x] **Step 1: Run integration-first package research**

Search PyPI/npm/official docs for DBOS, Playwright, Playwright CLI, mitmproxy, Apprise, and ClamAV integration. Record exact candidates and constraints with `precode_check`; run `pip_search` before Python dependency writes.

- [x] **Step 2: Write failing readiness tests**

Assert `readiness_report()` reports Browser-Use disabled, Playwright available, Xvfb available, Chrome available, scanner state, free disk, and configured model separately. Assert missing required runtime components produce explicit reasons rather than silently enabling automation.

- [x] **Step 3: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_runtime_readiness.py -v`
Expected: FAIL because `runtime_readiness` does not exist.

- [x] **Step 4: Implement dependency and configuration separation**

Remove browser-use from the main API dependency path, retain it only in `.venv-browser`, add exact P0 dependency pins, add Playwright CLI and `@playwright/test` to the web/Node toolchain, add a `test:e2e` script/config, and add browser settings to `config.py`/`.env.example`.

- [x] **Step 5: Implement readiness reporting and startup gating**

Create `runtime_readiness.py`; call it from `/v1/health` and FastAPI lifespan. Browser workflows remain disabled unless required local components are ready.

- [x] **Step 6: Run tests and static checks**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_runtime_readiness.py -v && .venv/bin/python -m compileall -q app`
Expected: PASS.

---

### Task 2: Durable browser workflow runtime

**Files:**
- Create: `services/api/app/workflows/__init__.py`
- Create: `services/api/app/workflows/runtime.py`
- Create: `services/api/app/workflows/browser.py`
- Create: `services/api/app/workflows/schemas.py`
- Modify: `services/api/app/db.py`
- Modify: `services/api/app/engine.py`
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_workflows.py`

**Interfaces:**
- Consumes: `TaskSpec` from `app.models`.
- Produces: `WorkflowManager.start(task: TaskSpec) -> str`
- Produces: `WorkflowManager.resume(run_id: str, event: dict[str, Any]) -> None`
- Produces: `WorkflowManager.pause(run_id: str, reason: str) -> None`
- Produces: `WorkflowManager.cancel(run_id: str) -> None`
- Produces: `WorkflowManager.status(run_id: str) -> dict[str, Any]`

- [x] **Step 1: Write failing workflow tests**

Assert a browser task persists its full spec; clarification pauses and resumes; pre-dispatch cancel is terminal; post-dispatch cancel becomes `effect_unknown`; restart recovers from the last completed step; research runs do not require DBOS.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_workflows.py -v`
Expected: FAIL because `app.workflows` does not exist.

- [x] **Step 3: Add workflow persistence schema**

Add a `browser_workflow_runs` table containing run ID, serialized task spec, DBOS workflow ID, state, current step, dispatch state, and timestamps. Add unique constraints on run ID and idempotency key.

- [x] **Step 4: Implement DBOS runtime**

Create a separate SQLite DBOS system database. Implement `start`, `pause`, `resume`, `cancel`, and `status` with deterministic workflow steps and event waits. Browser operations are steps; LLM/model calls are outside workflow determinism.

- [x] **Step 5: Route transactional classifications to DBOS**

Modify `engine.py` so `booking_transactional`, `form_fill_and_upload`, and later browser task types start durable workflows instead of returning after approval. Leave research on the existing engine.

- [x] **Step 6: Replace status-only resume behavior**

Modify `/v1/runs/{run_id}/resume` and `/cancel` to call `WorkflowManager`; persist paused answers for UI reload.

- [x] **Step 7: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_workflows.py -v`
Expected: PASS.

---

### Task 3: Browser profiles, sessions, and leases

**Files:**
- Create: `services/api/app/browser_sessions/__init__.py`
- Create: `services/api/app/browser_sessions/models.py`
- Create: `services/api/app/browser_sessions/store.py`
- Create: `services/api/app/browser_sessions/manager.py`
- Modify: `services/api/app/db.py`
- Test: `services/api/tests/test_browser_sessions.py`

**Interfaces:**
- Produces: `BrowserProfile` dataclass/model with `id`, `owner_id`, `domain`, `account_label`, `account_hash`, `retain`, `status`.
- Produces: `BrowserLease` with `lease_id`, `profile_id`, `session_id`, `fencing_token`, `control_mode`, `expires_at`.
- Produces: `BrowserSessionManager.create_profile(...) -> BrowserProfile`
- Produces: `BrowserSessionManager.acquire(profile_id: str, run_id: str) -> BrowserLease`
- Produces: `BrowserSessionManager.heartbeat(lease: BrowserLease) -> None`
- Produces: `BrowserSessionManager.takeover(lease: BrowserLease) -> BrowserLease`
- Produces: `BrowserSessionManager.resume(lease: BrowserLease) -> BrowserLease`
- Produces: `BrowserSessionManager.release(lease: BrowserLease) -> None`

- [x] **Step 1: Write failing profile/lease tests**

Assert profile creation is owner-scoped and retention is opt-in; one profile cannot have two writers; stale fencing tokens are rejected; takeover revokes the agent token; resume issues a new token; release preserves only retained profiles; account mismatch blocks acquisition.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_browser_sessions.py -v`
Expected: FAIL because `browser_sessions` does not exist.

- [x] **Step 3: Add profile/session/lease tables**

Add owner-scoped tables with unique active-lease constraints, account-binding hash, retention flag, state, and expiry fields.

- [x] **Step 4: Implement store and manager**

Implement transactional lease acquisition, fencing checks, heartbeat, takeover/resume, idle expiry, and profile deletion/logout metadata. Enforce the global two-session semaphore.

- [x] **Step 5: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_browser_sessions.py -v`
Expected: PASS.

---

### Task 4: Local Chrome, Xvfb, and Python Playwright runtime

**Files:**
- Create: `services/api/app/browser_sessions/display.py`
- Create: `services/api/app/browser_sessions/local_runtime.py`
- Create: `services/api/app/browser_sessions/playwright_actor.py`
- Test: `services/api/tests/test_local_browser_runtime.py`
- Test: `services/api/tests/test_playwright_actor.py`

**Interfaces:**
- Produces: `RuntimeHandle` with `session_id`, `profile_id`, `display`, `cdp_url`, `process`, `headless`.
- Produces: `LocalBrowserRuntime.start(profile: BrowserProfile, headless: bool) -> RuntimeHandle`
- Produces: `LocalBrowserRuntime.stop(handle: RuntimeHandle) -> None`
- Produces: `PlaywrightActor.connect(handle: RuntimeHandle) -> None`
- Produces: `PlaywrightActor.execute(action: BrowserAction) -> Observation`
- Produces: `PlaywrightActor.detach() -> None`

- [x] **Step 1: Write failing runtime tests**

Assert headed sessions receive a private Xvfb display; CDP binds to loopback; persistent profile path is used; stop closes Chrome cleanly; detach leaves Chrome alive; arbitrary JavaScript evaluation is not exposed; action results include URL, snapshot, and postcondition status.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_local_browser_runtime.py tests/test_playwright_actor.py -v`
Expected: FAIL because runtime modules do not exist.

- [x] **Step 3: Implement Xvfb and Chrome process management**

Launch one Xvfb display per headed session, Chrome with dedicated `user_data_dir`, `--remote-debugging-port=0`, and the display environment. Read `DevToolsActivePort`; never expose the port externally.

- [x] **Step 4: Implement Python Playwright actor**

Connect over CDP and expose only typed actions: navigate, snapshot, click, fill, select, press, upload, download, wait. Every action checks the lease/fencing token and returns structured observations.

- [x] **Step 5: Add real Chrome smoke test**

Open the local fixture or `about:blank`, navigate to a data URL, fill an input, read it back, detach, and verify Chrome remains running. Skip only when runtime readiness explicitly reports missing components.

- [x] **Step 6: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_local_browser_runtime.py tests/test_playwright_actor.py -v`
Expected: PASS.

---

### Task 5: Loopback network guard and action policy

**Files:**
- Create: `services/api/app/browser_sessions/network_guard.py`
- Create: `services/api/app/browser_sessions/proxy_policy.py`
- Test: `services/api/tests/test_network_guard.py`

**Interfaces:**
- Produces: `ProxyHandle` with `session_id`, `http_url`, `process`, `policy_name`.
- Produces: `NetworkGuard.start(session_id: str, policy: ProxyPolicy) -> ProxyHandle`
- Produces: `NetworkGuard.stop(handle: ProxyHandle) -> None`
- Produces: `ProxyDecision` with `allowed`, `reason`, `operation_class`.
- Produces: `ProxyPolicy.evaluate(request: GuardRequest) -> ProxyDecision`

- [x] **Step 1: Write failing guard tests**

Assert private/link-local/metadata destinations are denied except the exact fixture loopback origin; mutation methods are denied in agent mode unless matched by a one-time capability; fetch, beacon, GraphQL, service-worker, and WebSocket writes fail closed; human mode permits only approved auth/payment origins; unknown operations are denied.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_network_guard.py -v`
Expected: FAIL because guard modules do not exist.

- [x] **Step 3: Implement mitmproxy addon and process manager**

Run mitmproxy on loopback with a WIS addon. Generate a dedicated CA and trust it only inside the WIS-managed Chrome profile. Load policy from the application database, support agent/human/view modes, and never persist flows or bodies.

- [x] **Step 4: Configure Chrome to use the guard**

Launch Chrome with the loopback proxy and explicit bypass only for the fixture origin when required. Verify proxy startup before enabling browser actions.

- [x] **Step 5: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_network_guard.py -v`
Expected: PASS.

---

### Task 6: Show Browser dashboard and takeover state machine

**Files:**
- Create: `services/api/app/browser_sessions/dashboard.py`
- Create: `services/api/app/browser_sessions/takeover.py`
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_takeover.py`

**Interfaces:**
- Produces: `DashboardHandle` with `session_id`, `url`, `process`.
- Produces: `DashboardManager.open(lease: BrowserLease) -> DashboardHandle`
- Produces: `DashboardManager.close(handle: DashboardHandle) -> None`
- Produces: `TakeoverManager.begin(lease: BrowserLease, reason: str) -> dict[str, Any]`
- Produces: `TakeoverManager.complete(lease: BrowserLease, evidence: dict[str, Any]) -> BrowserLease`
- Produces: `TakeoverManager.expire(lease: BrowserLease) -> None`

- [x] **Step 1: Write failing takeover tests**

Assert Show Browser is unavailable for headless sessions; opening it revokes the agent lease and detaches Python Playwright; CLI attaches to the same CDP endpoint; completion requires evidence; resume creates a new lease and fresh observation; expiry releases the runtime session and emits a reminder.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_takeover.py -v`
Expected: FAIL because dashboard/takeover modules do not exist.

- [x] **Step 3: Implement Playwright CLI dashboard adapter**

Start `playwright-cli -s=<session> attach --cdp=...`, then `playwright-cli -s=<session> show --port=<loopback-port> --host=127.0.0.1`. Return a local capability URL only to the local owner session.

- [x] **Step 4: Implement takeover state machine**

Detach Python Playwright, revoke fencing token, switch proxy policy, wait for completion/expiry, verify postconditions, detach CLI, and issue a new agent lease.

- [x] **Step 5: Add API endpoints**

Add `POST /v1/browser/sessions/{id}/show`, `POST /v1/browser/sessions/{id}/takeover/complete`, and `POST /v1/browser/sessions/{id}/resume`.

- [x] **Step 6: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_takeover.py -v`
Expected: PASS.

---

### Task 7: ActionCards, idempotency, and reconciliation

**Files:**
- Create: `services/api/app/transactions/__init__.py`
- Create: `services/api/app/transactions/models.py`
- Create: `services/api/app/transactions/service.py`
- Modify: `services/api/app/db.py`
- Modify: `services/api/app/sdb.py`
- Modify: `services/api/app/actuator.py`
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_transactions.py`

**Interfaces:**
- Produces: `ActionCard` with action ID, run/profile IDs, live-state hash, masked line items, total/currency, expiry, nonce, idempotency key, and status.
- Produces: `ExecutionRecord` with `about_to_commit`, `dispatched`, `confirmed`, `failed`, or `effect_unknown`.
- Produces: `TransactionService.create_card(...) -> ActionCard`
- Produces: `TransactionService.approve(card_id: str, owner_id: str) -> ExecutionRecord`
- Produces: `TransactionService.dispatch(execution_id: str) -> ExecutionRecord`
- Produces: `TransactionService.reconcile(execution_id: str, evidence: ReconciliationEvidence) -> ExecutionRecord`

- [x] **Step 1: Write failing transaction tests**

Assert cards are built from live-state facts; personal values are masked; approval is owner-bound, expiring, single-use, and state-hash-bound; changed price/seats/form invalidate approval; duplicate approve/dispatch cannot duplicate execution; crash after dispatch yields `effect_unknown`; attested failure requires a new card/key.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_transactions.py -v`
Expected: FAIL because `transactions` does not exist.

- [x] **Step 3: Add transaction tables and constraints**

Extend approval storage and add execution records with unique idempotency keys, state, request/state hashes, evidence type, and timestamps.

- [x] **Step 4: Implement card creation and approval consumption**

Build cards from structured observations; persist `about_to_commit` and consume approval atomically in the application database.

- [x] **Step 5: Implement dispatch and reconciliation**

Dispatch through Python Playwright only after fresh state verification. Record unknown outcomes and expose owner reconciliation choices.

- [x] **Step 6: Replace legacy self-signed approval path**

Modify existing approval routes to use `TransactionService`; remove server-self-signing and generic URL-only unlock as the commit authority.

- [x] **Step 7: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_transactions.py -v`
Expected: PASS.

---

### Task 8: Secure inputs, artifact store, and malware gate

**Files:**
- Create: `services/api/app/secure_inputs.py`
- Create: `services/api/app/artifacts.py`
- Create: `services/api/app/malware.py`
- Modify: `services/api/app/db.py`
- Modify: `services/api/app/routes.py`
- Test: `services/api/tests/test_secure_inputs.py`
- Test: `services/api/tests/test_artifacts.py`
- Test: `services/api/tests/test_malware.py`

**Interfaces:**
- Produces: `SecureInputStore.put(owner_id, run_id, values, ttl_seconds) -> str`
- Produces: `SecureInputStore.get(input_id, owner_id) -> dict[str, str]`
- Produces: `SecureInputStore.delete(input_id, owner_id) -> None`
- Produces: `ArtifactStore.create_quarantined(...) -> Artifact`
- Produces: `ArtifactStore.release(artifact_id, scan_result) -> Artifact`
- Produces: `ArtifactStore.get_for_owner(artifact_id, owner_id) -> Artifact`
- Produces: `MalwareScanner.scan(path: Path) -> ScanResult`

- [x] **Step 1: Write failing security/artifact tests**

Assert personal values are encrypted at rest, survive restart, expire, never appear in workflow payloads/logs, and require re-entry if the key is unavailable. Assert uploads enforce type/size/count limits and ownership. Assert uploads/downloads stay quarantined until clean; scanner failure blocks release. Assert transfer-only upload does not extract content.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_secure_inputs.py tests/test_artifacts.py tests/test_malware.py -v`
Expected: FAIL because modules do not exist.

- [x] **Step 3: Implement encrypted secure-input store**

Use the configured encryption key, owner/run binding, TTL, and application database storage. Add redaction before IntentGuard/Classifier/model calls.

- [x] **Step 4: Implement artifact store and scanner adapter**

Add owner/run-scoped artifact records, hash/MIME/size validation, quarantine/release states, seven-day TTL, and ClamAV/equivalent command adapter.

- [x] **Step 5: Wire upload/download APIs**

Replace 25 MB generic upload behavior with P0 limits, secure ownership, scanner gate, and no content extraction. Add authenticated artifact download and browser-download capture.

- [x] **Step 6: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_secure_inputs.py tests/test_artifacts.py tests/test_malware.py -v`
Expected: PASS.

---

### Task 9: Deterministic recipes and local fixture application

**Files:**
- Create: `services/api/app/recipes/__init__.py`
- Create: `services/api/app/recipes/registry.py`
- Create: `services/api/app/recipes/booking.py`
- Create: `services/api/app/recipes/form_upload.py`
- Create: `fixtures/browser_app/__init__.py`
- Create: `fixtures/browser_app/app.py`
- Create: `fixtures/browser_app/static/index.html`
- Create: `fixtures/browser_app/static/app.js`
- Test: `services/api/tests/test_recipes.py`
- Test: `services/api/tests/test_fixture_app.py`

**Interfaces:**
- Produces: `RecipeContext` with lease, actor, guard, secure inputs, artifacts, transaction service, and event emitter.
- Produces: `RecipeResult` with status, observations, action card ID, execution ID, artifact IDs, and next event.
- Produces: `RecipeRegistry.get(task_type: str) -> Recipe`
- Produces: `Recipe.run(context: RecipeContext) -> RecipeResult`

- [x] **Step 1: Write failing recipe/fixture tests**

Assert the fixture exposes login/OTP, movie search, seat proposal/hold, checkout, payment handoff, confirmation, ticket download, form upload, submission approval, and receipt download. Assert booking proposes seats before hold; form upload verifies attachment presence; both stop before payment/submission until approval.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_recipes.py tests/test_fixture_app.py -v`
Expected: FAIL because recipes/fixture do not exist.

- [x] **Step 3: Build the local fixture application**

Serve a small deterministic fixture on an exact loopback origin/port. Use test-only state and no real credentials, payment, or personal data.

- [x] **Step 4: Implement recipe registry and booking/form recipes**

Encode finite recipe steps with typed actions, postconditions, takeover points, ActionCard creation, approved commit, confirmation verification, and artifact capture. No general model planner is required.

- [x] **Step 5: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_recipes.py tests/test_fixture_app.py -v`
Expected: PASS.

---

### Task 10: Durable notifications and payment reminders

**Files:**
- Create: `services/api/app/notifications/__init__.py`
- Create: `services/api/app/notifications/service.py`
- Create: `services/api/app/notifications/outbox.py`
- Modify: `services/api/app/db.py`
- Test: `services/api/tests/test_notifications.py`

**Interfaces:**
- Produces: `Reminder` with ID, owner/run IDs, kind, due_at, status, dedupe key, and redacted payload.
- Produces: `NotificationService.schedule(reminder: Reminder) -> str`
- Produces: `NotificationService.send_due() -> list[NotificationResult]`
- Produces: `NotificationService.acknowledge(reminder_id: str, owner_id: str) -> None`

- [x] **Step 1: Write failing notification tests**

Assert reminders survive restart, are deduplicated, retry with bounds, emit in-app events, use Apprise for configured external channels, and contain no personal/payment data.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_notifications.py -v`
Expected: FAIL because notifications do not exist.

- [x] **Step 3: Add outbox/reminder tables and worker**

Add unique dedupe keys, due/status timestamps, retry count, and redacted payload. Run a bounded worker from FastAPI lifespan and DBOS schedules.

- [x] **Step 4: Implement Apprise adapter**

Support configurable destinations; in-app SSE remains mandatory. Disable external delivery when unconfigured without failing the workflow.

- [x] **Step 5: Run tests and verify pass**

Run: `cd services/api && .venv/bin/python -m pytest tests/test_notifications.py -v`
Expected: PASS.

---

### Task 11: Chat UI interaction controls and transport fixes

**Files:**
- Create: `apps/web/components/wis/BrowserControl.tsx`
- Create: `apps/web/components/wis/InteractionCards.tsx`
- Create: `apps/web/components/wis/SecureInputForm.tsx`
- Create: `apps/web/playwright.config.ts`
- Modify: `apps/web/app/RuntimeProvider.tsx`
- Modify: `apps/web/app/page.tsx`
- Modify: `apps/web/components/wis/BriefMessage.tsx`
- Modify: `apps/web/components/wis/DynamicBrief.tsx`
- Modify: `apps/web/components/wis/GoogleAuthButton.tsx`
- Test: `apps/web/tests/browser-control.spec.ts`
- Test: `apps/web/tests/interaction-cards.spec.ts`

**Interfaces:**
- Produces: `<BrowserControl sessionId headless liveViewUrl onTakeover onResume />`
- Produces: `<InteractionCards answer onClarify onApprove onReject onReconcile />`
- Produces: `<SecureInputForm runId fields onSubmit />`

- [x] **Step 1: Write failing UI tests**

Assert Show Browser is hidden for headless sessions; Show Browser calls takeover; Resume calls resume; clarification/approval/reconciliation cards render from persisted answer state; attachments upload before chat submit; Stop calls `/cancel`; SSE yields deltas only and reconnects with a cursor.

- [x] **Step 2: Run tests and verify failure**

Run: `cd apps/web && npm run test:e2e -- tests/browser-control.spec.ts tests/interaction-cards.spec.ts`
Expected: FAIL because components/tests do not exist.

- [x] **Step 3: Implement local session/CSRF handling**

Add local session bootstrap, HttpOnly cookie usage, CSRF token header, and API helper. Remove dependence on legacy Google auth storage-state APIs.

- [x] **Step 4: Implement interaction components**

Add BrowserControl, InteractionCards, and SecureInputForm. Render persisted `answer.collection` states instead of raw endpoint instructions.

- [x] **Step 5: Fix adapter upload/SSE/cancel behavior**

Upload attachments to `/v1/uploads`, pass IDs in chat requests, emit only deltas with stable IDs, call `/cancel` on Stop, and reconnect with `after=` event cursor.

- [x] **Step 6: Run UI tests, lint, and build**

Run: `cd apps/web && npm run test:e2e -- tests/browser-control.spec.ts tests/interaction-cards.spec.ts && npm run lint && npm run build`
Expected: PASS.

---

### Task 12: End-to-end P0 verification and observability

**Files:**
- Create: `evals/browser_p0/booking.yaml`
- Create: `evals/browser_p0/form_upload.yaml`
- Create: `evals/browser_p0/adversarial.yaml`
- Create: `services/api/tests/e2e/test_browser_p0.py`
- Modify: `services/api/app/routes.py`
- Modify: `services/api/app/main.py`
- Test: `services/api/tests/test_observability.py`

**Interfaces:**
- Produces: `/v1/browser/readiness`
- Produces: `/v1/browser/profiles`
- Produces: `/v1/browser/sessions/{id}`
- Produces: `/v1/browser/sessions/{id}/show`
- Produces: structured events keyed by `run_id`, `session_id`, `lease_id`, `action_id`, and `execution_id`.

- [x] **Step 1: Write failing E2E and observability tests**

Assert fixture booking reaches approved seat hold, human payment handoff, confirmation, ticket artifact, and reminder. Assert form/upload reaches approved submission and receipt. Assert adversarial writes are blocked, secrets are absent from persisted artifacts/logs, and restart/cancel/duplicate approval paths behave as specified.

- [x] **Step 2: Run tests and verify failure**

Run: `cd services/api && .venv/bin/python -m pytest tests/e2e/test_browser_p0.py tests/test_observability.py -v`
Expected: FAIL because E2E wiring does not exist.

- [x] **Step 3: Implement readiness/profile/session endpoints and structured events**

Expose owner-scoped browser APIs and redacted lifecycle events. Never return CDP URLs or raw dashboard tokens in logs.

- [x] **Step 4: Run E2E flows against the local fixture**

Use real Chrome, Xvfb, Playwright, mitmproxy, DBOS, scanner adapter, and fixture. Simulate human events through test hooks rather than bypassing policy.

- [x] **Step 5: Run full verification**

Run: `cd services/api && .venv/bin/python -m pytest -q && .venv/bin/python -m compileall -q app`
Run: `cd apps/web && npm run lint && npm run build`
Expected: PASS.

- [x] **Step 6: Produce P0 completion report**

Report implemented capabilities, test evidence, runtime configuration, disabled/deferred items, and P1 recommendations. Do not claim live third-site automation or Browser-Use execution.

---

## P0 Completion Report

**Status:** Complete. P0 is verified against the local fixture only. It does not claim live third-site automation, arbitrary authenticated-page understanding, or Browser-Use execution.

### Implemented capabilities

- **Runtime foundation:** browser dependencies are separated from the main API path; `dbos==3.7.0`, `playwright==1.65.2`, `mitmproxy==12.3.1`, and `apprise==2.3.0` are pinned; Browser-Use remains isolated in `requirements-browser.txt`.
- **Readiness gating:** `/v1/health` and FastAPI lifespan report Chrome, Xvfb, Python Playwright, Playwright CLI, mitmproxy, malware scanner, free disk, and model configuration separately. Automation stays disabled unless required components are ready.
- **Durable workflows:** DBOS checkpoints browser workflow stages and recovers from the last completed step. Clarification, approval, takeover, payment wait, cancel, and `effect_unknown` states persist across restart.
- **Profiles, sessions, leases:** owner-scoped profiles, retention opt-in, single-writer leases, fencing tokens, heartbeat, takeover/resume token rotation, account binding, and the two-session semaphore.
- **Local browser runtime:** private Xvfb display per headed session, Chrome with a dedicated persistent `user_data_dir` and loopback-only CDP, and typed Python Playwright actions (navigate, snapshot, click, fill, select, press, upload, download, wait) with lease/fencing checks.
- **Network guard:** mitmproxy addon with agent/human modes, exact-fixture loopback allowance, private/link-local/metadata SSRF denial, one-time capability checks for mutations, and fail-closed fetch/beacon/GraphQL/WebSocket writes.
- **Show Browser / takeover:** Playwright CLI dashboard on loopback, agent detach and lease revocation on takeover, evidence-checked completion, new lease plus fresh observation on resume, and expiry release with reminder.
- **ActionCards and transactions:** live-state-bound cards, masked previews, owner-bound expiring single-use approval, idempotency ledger, fresh-state dispatch, and reconciliation producing `effect_unknown` instead of blind retry.
- **Secure inputs and artifacts:** Fernet-encrypted owner/run-bound inputs with TTL, redaction before model/intent calls, quarantine/release artifact states, MIME/size/count limits, seven-day TTL, and scanner-gated uploads/downloads.
- **Recipes and fixture:** deterministic booking (discover, approval, hold, payment handoff, confirmation, ticket download) and form/upload (attachment verification, approval, submission, receipt) recipes against a local fixture.
- **Notifications:** durable outbox reminders with dedupe keys, bounded retries, in-app events, and optional Apprise delivery.
- **Chat UI:** BrowserControl, InteractionCards, and SecureInputForm; local session/CSRF handling; attachment upload before chat submit; SSE deltas with cursor reconnect; Stop calls `/cancel`.
- **Observability and E2E:** owner-scoped readiness/profile/session endpoints, redacted lifecycle events, and fixture-backed booking/form/adversarial suites.

### Test evidence

- Backend: `cd services/api && .venv/bin/python -m pytest -q` → **169 passed**.
- Backend syntax: `.venv/bin/python -m compileall -q app` → pass.
- Frontend E2E: `cd apps/web && npx playwright test` → **4 passed**.
- Frontend lint: `npm run lint` → 0 errors, 3 `react-hooks/exhaustive-deps` warnings.
- Frontend build: `npm run build` → compiled and prerendered successfully.

### Runtime configuration

Configured via `.env.example`: `BROWSER_AUTOMATION_ENABLED`, `BROWSER_MAX_CONCURRENCY=2`, `BROWSER_PROFILE_ROOT`, `BROWSER_ARTIFACT_TTL_SECONDS=604800`, `BROWSER_MIN_FREE_DISK_GB=10`, `BROWSER_FIXTURE_ORIGIN`, `BROWSER_HUMAN_ORIGINS`, `BROWSER_WORKFLOW_DB_PATH`, `BROWSER_DASHBOARD_HOST=127.0.0.1`, `BROWSER_PLAYWRIGHT_CLI_PATH`, `LOCAL_OWNER_ID`, `SECURE_INPUTS_KEY`, `MALWARE_SCANNER_COMMAND`, `NOTIFICATION_DESTINATIONS`.

### Disabled / deferred

- Browser-Use Agent and `BrowserUseSearchProvider` execution are disabled.
- `BROWSER_AUTOMATION_ENABLED` defaults to `false`; automation requires explicit opt-in and passing readiness.
- No public tunnel, remote viewer, or remote authorization; loopback-only.
- No password, OTP, CVV, card entry, or payment automation; payment is human-only in the live browser.
- Steel view-only sessions, arbitrary third-site adapters, and model-driven planning are P1+.

### P1 recommendations

- Add Authlib OIDC and authenticated remote takeover before exposing any browser surface beyond loopback.
- Add Steel or equivalent view-only viewing for normal agent operation.
- Formalize third-site adapters behind the recipe registry with per-site postconditions.
- Add structured SLO/alerting around workflow latency, takeover expiry, dispatch unknown rate, and scanner failures.
- Expand adversarial network-guard coverage with live mitmproxy integration tests.
