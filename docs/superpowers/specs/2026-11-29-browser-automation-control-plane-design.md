# Browser Automation Control Plane Design

**Date:** 2026-11-29  
**Status:** Proposed for approval  
**Approach approved by user:** Local unified CDP + Playwright CLI, with Steel as a P1 remote option

## 1. Intent

Build a browser-automation control plane that lets WIS complete authorized browser tasks end to end: research, authenticated browsing, form filling, file uploads, downloads, ticket booking, ecommerce staging, and payment reminders.

The system must reuse a persistent, user-authenticated Chrome profile while keeping credentials, OTPs, CAPTCHAs, and payment secrets human-only. The chat UI must expose the actual headed browser used by automation through a **Show Browser** control. Headless sessions must not expose that control.

The outcome is not “Browser-Use can click anything.” The outcome is a durable, observable, policy-enforced workflow that selects the right browser tool for each step, pauses safely for human input, and never loses task state across UI reloads or process restarts.

## 2. Goals

1. Route informational requests to lightweight research tools and authenticated actions to a persistent browser session.
2. Use one real Chrome profile per website account, with one writer at a time.
3. Expose the same headed Chrome to the chat UI for viewing and takeover.
4. Pause automation on login, OTP, device verification, CAPTCHA, or payment.
5. Resume from durable checkpoints after pause, clarification, approval, takeover, or process restart.
6. Execute deterministic browser actions through a bounded tool surface.
7. Require explicit, live-state-bound approval before external commits.
8. Never automatically enter payment credentials or click final payment.
9. Capture uploads, downloads, receipts, and tickets as owner-scoped artifacts.
10. Deliver durable payment, expiry, confirmation, and failure reminders.
11. Preserve security, auditability, and site terms even under prompt injection or hostile page content.

## 3. Non-goals

- Automatic password, OTP, CVV, UPI PIN, or card-data handling.
- CAPTCHA solving or anti-bot bypass.
- Paywall circumvention, credential sharing, or unauthorized access.
- Unrestricted automation of sites that prohibit it.
- Replacing Browser-Use with a custom general-purpose browser agent.
- Running Browser-Use model-written Python as the transactional write executor.
- Building a custom screenshot/WebSocket streaming stack in P0.
- Running Temporal, Redis, Kubernetes, or a second Docker browser stack on the current prototype.
- Guaranteeing live success against BookMyShow or any third-party site whose UI, terms, or access controls may change.

## 4. Anti-goals

- A green UI state that falsely reports authentication or booking success.
- Approval cards generated before the actual form, price, seats, or order are known.
- Blind retry of an external commit whose outcome is unknown.
- Sharing one Chrome profile across concurrent agents.
- Exposing an unauthenticated API, CDP endpoint, live-view URL, or dashboard publicly.
- Persisting passwords, OTPs, payment data, or sensitive request bodies in WIS application storage, or copying cookies/storage state out of Chrome-owned profiles into WIS storage.
- Silently falling back from an interactive headed task to headless mode.

## 5. Current-state evidence

- Transactional requests stop at clarification or approval; no browser workflow executes: `services/api/app/engine.py:1123-1188`.
- Resume and approval only mutate status/checkpoints: `services/api/app/engine.py:352-362`, `services/api/app/routes.py:372-412`.
- Google auth creates a directory and returns readiness without launching Chrome: `services/api/app/routes.py:231-267`.
- Normal navigation creates a fresh Steel/local browser and does not reuse the Google profile: `services/api/app/browser_navigator.py:127-142`.
- Browser-Use local runs default to headless and execute in a one-off subprocess: `services/api/app/browser_runner.py:18-44`, `services/api/app/browser_runner.py:301-359`.
- Browser-Use 1.0.9 is a model-written Python REPL over raw CDP, not a typed action sandbox.
- The API has no authentication or tenant authorization.
- Chat attachments do not become backend upload IDs.
- Clarification, takeover, and ActionCard state are not rendered in chat.
- There is no durable workflow engine, hold/expiry model, idempotency ledger, reminder system, or browser-download artifact pipeline.
- `requirements.txt` pins Pydantic 2.14.4 while browser-use 1.0.9 requires 2.14.3.
- The machine has approximately 31 GB free disk, not the documented 45 GB.

The previously exposed Cloudflare quick tunnel was stopped because it exposed the unauthenticated API. Local UI and API remain available only on loopback.

## 6. Constraints

- Current prototype is single-process bare metal with one installed Google Chrome.
- Preserve at least 10 GB free disk; enforce artifact/profile TTLs and disk thresholds.
- No local model weights or observability stack.
- Model calls use the existing OpenAI-compatible DeepRelay configuration.
- Use existing WIS components where they are sound: FastAPI, SSE, SQLAlchemy, pydantic-settings, Browser-Use, Steel SDK, BrowserSkill, LightRAG, Guardrails, BrowserTrace.
- Add maintained packages for genuine gaps; do not hand-roll orchestration, notifications, auth, retries, or browser primitives.
- All package additions must pass the repository integration-first gate, official-doc review, exact-version pinning, and capability verification before implementation.

## 7. Approaches considered

### 7.1 Local unified CDP + Playwright CLI — selected

WIS launches and owns one persistent Chrome process per profile. Python Playwright attaches over CDP for deterministic actions. Playwright CLI attaches to the same endpoint only for its official live dashboard and human takeover. Browser-Use Agent is deferred until it can run inside a real OS/network sandbox.

**Advantages**

- Uses the actual Chrome profile the user logs into.
- No custom streaming implementation.
- Official Playwright attach/detach and persistent-profile semantics.
- Deterministic actions can be bounded by WIS policy.
- Browser-Use is not falsely represented as read-only; it is deferred until sandboxed.
- Works locally within current disk and infrastructure constraints.

**Tradeoffs**

- Requires a small WIS browser-session manager and Node sidecar.
- The local dashboard is loopback-only in P0.
- Remote embedded viewing requires P1 Steel or an authenticated reverse proxy.

### 7.2 Steel-first remote browser

Use self-hosted or hosted Steel for profiles, CDP, live view, and handoff.

**Advantages**

- Native embeddable `debugUrl`.
- Persistent profiles and documented human handoff.
- Strong remote/public UI story.

**Tradeoffs**

- Additional service or vendor cost.
- Does not use the local Chrome profile.
- Beta/self-host feature parity must be verified.
- More operational and disk overhead.

**Decision:** retain as P1 remote option, not P0 foundation.

### 7.3 BrowserSkill-first

Use the installed `bsk` CLI to control the user's existing Chrome.

**Advantages**

- Already installed.
- Can reuse an existing logged-in browser.
- Rich command surface includes upload, download, cooperate, and request-help.

**Tradeoffs**

- Current WIS wrapper permits only five read-only commands and stops the session after one navigation.
- No embeddable live-video interface.
- Personal Chrome is not an isolation boundary for autonomous ecommerce writes.

**Decision:** keep as an optional attachment adapter for trusted local read-only or low-risk work; do not make it the primary transactional executor.

### 7.4 Rejected alternatives

- **Browser-Use-only writes:** model-written Python and raw CDP are not a hard authorization boundary.
- **Custom Playwright agent:** rebuilds browser primitives and still lacks durable workflow, profile ownership, and takeover semantics.
- **Temporal in P0:** disproportionate operational footprint; DBOS provides SQLite-backed durability without a server.
- **Skyvern/CUGA in P0:** additional services, licensing, disk, and unmeasured benefit.
- **WIS-managed storage-state vault:** makes WIS responsible for reusable session secrets; browser-owned profiles are cleaner.
- **Automatic CAPTCHA/proxy/payment:** violates authorized-access and human-only boundaries.

## 8. Target architecture

```text
Next.js / assistant-ui
  chat | uploads | clarification | takeover | ActionCard | Show Browser
  |
  | same-origin REST + resumable SSE
  v
FastAPI BFF
  Authlib OIDC | owner authorization | CSRF | rate limits
  |
  v
WIS control plane
  IntentGuard -> TaskClassifier -> SkillRegistry -> SDB/Policy
  |
  +--> DBOS durable workflows
  |      runs | events | profiles | leases | approvals | artifacts | outbox
  |
  +--> Browser Session Manager
  |      persistent Chrome | loopback CDP | lease/fencing | cleanup
  |      |
  |      +--> Python Playwright: public/authenticated deterministic actions
  |      +--> Browser-Use Agent: disabled in P0; deferred until sandboxed
  |      +--> Playwright CLI: live dashboard + human takeover
  |      +--> Human takeover: login / OTP / CAPTCHA / payment
  |
  +--> wigolo / Crawl4AI / Python Playwright headless: public research
  |
  +--> Apprise: external reminders
  |
  +--> structured logs / OTel / BrowserTrace / evals
```

### 8.1 Component responsibilities

**FastAPI BFF**

- Authenticate and authorize every request.
- Derive owner/session scope server-side.
- Validate task input and uploads.
- Start workflows and expose resumable events.
- Issue short-lived live-view capabilities only to the owner.

**TaskClassifier**

- Produce a typed task classification with confidence, required inputs, target URLs, write classification, and selected skill.
- Default ambiguous action-like requests to clarification, not silent research.

**SkillRegistry**

- Provide the active skill's instructions, allowed tools, autonomy level, and artifact requirements.
- Runtime execution must enforce the manifest.

**DBOS**

- Own durable workflow state for transactional/browser workflows only.
- Existing research runs, chat completions, history, and SSE coexist with DBOS in P0; they are not migrated wholesale.
- Own durable workflow state, queues, events, sleeps, and restart recovery.
- Use a separate SQLite system database for the prototype.
- Keep browser operations in idempotent steps.
- Never serialize Browser, Chrome, cookie, or secret objects into workflow data.

**Browser Session Manager**

- Own Chrome process lifecycle, profile directories, CDP endpoint, dashboard URL, lease, fencing token, and cleanup.
- Support local headed, local headless, and later remote Steel sessions behind one interface.
- Enforce one writer per profile.

**Browser-Use adapter — deferred**

- Browser-Use 1.0.9 executes arbitrary model-written Python and cannot be made technically read-only by prompts, a separate venv, or a browser proxy alone.
- Browser-Use Agent execution is disabled in P0 for both public and authenticated tasks.
- It may return in P1 only inside a real OS/network sandbox with no host credentials, read-only filesystem, isolated network namespace, and a fail-closed proxy.
- Authenticated and public browser execution in P0 uses Python Playwright instead.
- The existing Browser-Use search provider remains disabled by default until the same sandbox requirement is met.

**Playwright actuator**

- Use the official Python Playwright SDK to attach to the same CDP endpoint.
- Execute allowlisted navigation, snapshot, click, fill, select, press, upload, download, and wait actions.
- Enforce typed action policy, request routing, postconditions, and structured results in WIS.
- Never expose arbitrary JavaScript evaluation as an agent tool.

**Playwright CLI dashboard adapter**

- Attach to the same CDP endpoint only for the official live dashboard and human takeover.
- Do not use the CLI as the deterministic action executor.
- Detach without closing the WIS-owned browser.

**SDB/Policy**

- Classify each proposed action as read, reversible staging, external commit, or human-only.
- Issue single-use capabilities for approved commits.
- Revalidate page state and approval immediately before execution.

**Artifact service**

- Store uploads/downloads with owner, run, hash, MIME, size, retention, and authorization.
- Never execute downloaded files.

**Notification service**

- Use durable outbox events and Apprise.
- Deliver in-app events always; external channels are configurable.

## 9. Routing decision tree

1. Authenticate the WIS user and authorize the requested profile/run.
2. Run IntentGuard and domain policy. Deny prohibited or unauthorized targets.
3. Prefer an official API or public HTTP feed when available and authorized.
4. Classify the task.
5. Select the lowest-cost sufficient path:
   - Public information: search -> fetch -> rendered fetch/Crawl4AI -> headless Python Playwright only if needed.
   - Authenticated read: persistent headed browser with Show Browser.
   - Form fill/upload: deterministic Playwright actions; submission remains approval-gated.
   - Booking/ecommerce: persistent browser; seat/cart/order commit is approval-gated; payment is human-only.
   - Download: deterministic browser action plus artifact capture.
   - Reminder: durable schedule plus notification outbox.
6. On login, OTP, device verification, CAPTCHA, or payment: freeze the agent and request human takeover.
7. On external commit: build a fresh ActionCard, wait for approval, revalidate, execute once, and verify.
8. On unknown outcome: reconcile application state before any retry.

### 9.1 Canonical task types

- `research_qa`
- `scrape_to_md`
- `recursive_crawl`
- `authenticated_browse`
- `form_fill_and_upload`
- `booking_transactional`
- `ecommerce_order`
- `download_artifact`
- `reminder`

Each type maps to a skill manifest containing allowed tools, required inputs, autonomy, and completion postconditions.

### 9.2 Authoritative P0 workflow scope

P0 end-to-end scope is the local fixture booking flow and local fixture form/upload flow, including Show Browser, takeover, approval, durable resume, download, confirmation, and payment reminder. Existing research/scrape/crawl paths remain supported. Arbitrary authenticated-page understanding and live ecommerce/site adapters are not P0 commitments.

`authenticated_browse` in P0 is limited to deterministic recipes and allowlisted actions/facts. Arbitrary authenticated pages require a supported recipe or a future explicitly approved model-data policy.

### 9.3 No-model operation

- Deterministic classifier fast paths, rule-based planning, and pre-authored recipes remain available when external model use is disabled.
- P0 includes a minimal recipe runtime for the local fixture booking/form/download flows.
- If a request has no deterministic recipe and model use is disabled, WIS asks the user to choose a supported recipe or explicitly enable model assistance.
- IntentGuard, classification, and planning must not silently become model-dependent for supported deterministic tasks.
- If IntentGuard is unavailable, clearly safe public read/research fast paths may continue with a degraded flag; action-like or ambiguous requests fail closed.
- If TaskClassifier is unavailable, only deterministic heuristic matches may continue. Unknown requests ask for clarification; no autonomous writes are allowed.

## 10. Browser profiles and sessions

### 10.1 Profile ownership

Use a WIS-managed persistent Chromium `user_data_dir` per website account. The user logs into this profile through Show Browser. WIS stores only an opaque profile ID, owner ID, website domain, account label, a non-sensitive verified-account identifier hash, last-verified timestamp, and lifecycle metadata.

Before any authenticated read or write, WIS verifies the profile binding using a deterministic account indicator or explicit owner attestation. A mismatch stops the run; WIS never infers the account from cookies alone.

Profile retention requires explicit owner opt-in at profile creation. Sensitive accounts default to ephemeral profiles. Owners can log out a website, delete a profile, or revoke retention from profile management. Deletion removes the local profile directory and metadata; website logout is verified before deletion is reported complete.

Do not copy the user's daily Chrome profile for transactional work. Existing-Chrome attachment through BrowserSkill or Playwright extension is optional for trusted read-only tasks.

### 10.2 Session entities

- `owner_id`: WIS principal.
- `browser_profile_id`: persistent login identity.
- `browser_session_id`: runtime browser process/session.
- `run_id`: task/workflow.
- `lease_id` and `fencing_token`: temporary authority to act.
- `control_mode`: `agent`, `human`, `view_only`, or `closed`.

### 10.3 Lease rules

- One writer per profile.
- A second run queues or receives `409 profile_busy`.
- Every browser command checks the current fencing token.
- Takeover revokes the agent lease before human input is enabled.
- Resume issues a new lease and forces a fresh page observation.
- Terminal, cancelled, and expired runs release runtime sessions but preserve opted-in profiles.
- Idle sessions expire; an orphan sweeper reconciles provider sessions and local Chrome processes.

P0 supports up to two concurrent browser sessions on different profiles, each with its own Xvfb display and lease. A configurable global semaphore bounds capacity. One profile still permits only one writer.

### 10.4 Local launch contract

- Chrome is launched with a dedicated `user_data_dir` inside a WIS-owned Xvfb display.
- The physical desktop does not expose the automation window; all human input goes through the Playwright CLI dashboard.
- Remote debugging binds to `127.0.0.1` only.
- The CDP endpoint is never exposed through the public UI or API.
- Browser-Use Agent is not attached in P0.
- Python Playwright uses `connect_over_cdp` for public and authenticated observation/actions.
- Playwright CLI uses `attach --cdp=http://127.0.0.1:<port>` only for the live dashboard and takeover.
- Playwright/CLI detach must leave the WIS-owned Chrome running.
- Headless mode is explicit and permitted only for read-only/public tasks.

## 11. Live view and human takeover

### 11.1 Show Browser

- Render the button only when `headless=false` and a live-view capability exists.
- P0 local mode opens the official Playwright CLI dashboard on loopback.
- Opening the dashboard immediately pauses the agent and enters `human` mode; P0 does not expose a separate view-only mode.
- **Take Control** is the same transition as Show Browser in P0.
- The user can watch, interact, log in, or cancel.
- A **Resume automation** control verifies the page and issues a new agent lease.
- P1 Steel adds true view-only viewing during normal agent work.
- If the UI is remote and no authenticated remote viewer exists, return `remote_view_unavailable` rather than exposing the dashboard.

### 11.2 Takeover state machine

```text
RUNNING_AGENT
  -> challenge detected
FREEZE_AGENT
  revoke lease | stop commands | stop sensitive capture
  -> WAITING_AUTH / WAITING_PAYMENT
HUMAN_CONTROL
  credentials / OTP / CAPTCHA / payment entered directly by human
  -> VERIFY_STATE
  URL / account / order / booking postcondition checked
  -> RUNNING_AGENT with new lease and fresh observation
```

Rules:

- Python Playwright fully detaches from CDP before human control; the CLI dashboard is the only attached controller.
- The agent does not observe credential or payment entry.
- Recording, screenshots, HAR, and body capture stop during sensitive takeover.
- The owner may extend a takeover, approval, or payment wait before expiry.
- On expiry, the run becomes `waiting_expired`, releases the runtime browser session, sends a reminder, and preserves only opted-in profiles.
- Resume after expiry creates a new session and revalidates profile/account/page state.
- Closing the live view does not imply success.
- Authentication hosts are never sent to LightRAG, extraction, or model prompts.

### 11.3 P1 remote viewer

Use Steel `debugUrl` with `headless=False`, `recording=False`, CAPTCHA solving disabled, and explicit session timeout. Use view-only mode during normal agent work and interactive mode only after owner authorization and agent freeze.

## 12. Durable workflow and resume

- `run_id` is the DBOS workflow ID.
- Persist the complete task specification, upload IDs, profile binding, required inputs, approval IDs, and execution cursor.
- Use DBOS events/messages for pause, clarification, takeover completion, approval, rejection, cancellation, and reminder acknowledgement.
- `/resume` sends an idempotent workflow message; it does not merely set status to running.
- Stop before commit dispatch is a terminal `cancelled` run; it is not resumable. The user may start a new run.
- Stop after commit dispatch becomes `effect_unknown` and requires reconciliation.
- Read steps may retry with bounded backoff.
- Fill steps may retry only when setting the same value is safe.
- External commit steps never automatically retry.
- Persist `about_to_commit` before the external effect.
- If the process dies after commit dispatch but before recording the result, mark `effect_unknown` and inspect application state.
- Stop or cancellation after commit dispatch also produces `effect_unknown` until verified; it must never report a false cancellation or success.
- Automatic reconciliation is preferred; manual reconciliation is acceptable when the site cannot be inspected safely.
- On restart, reattach to a live session or relaunch the exact profile and re-observe the page.

### 12.1 Storage and atomicity

- DBOS owns workflow execution state in its separate SQLite system database.
- The SQLAlchemy application database owns profiles, leases, approvals, idempotency/execution records, artifacts, and notification outbox rows.
- Approval consumption and `about_to_commit` recording occur in one application-database transaction with unique constraints.
- Cross-database atomicity is not assumed. If the workflow crashes between systems, the application execution record is authoritative for reconciliation.
- External commits use a WIS-ledger idempotency key and are never retried automatically after dispatch.
- P0 does not assume the target site supports idempotency keys; the ledger provides dispatch journaling and reconciliation, not site-level exactly-once semantics. The local fixture implements deduplication for tests.

### 12.2 Backward compatibility

- Research runs remain readable.
- Existing paused automation runs are marked `legacy_unsupported` and must be restarted because they never had a real executor.
- P0 does not dual-write legacy checkpoints or approvals.
- Existing browser profile directories may be adopted only after ownership and integrity checks; existing auth-vault state is not imported into new transactional profiles.
- Legacy `/v1/auth/google/*` storage-state APIs and the GoogleAuthButton are disabled in P0 and replaced by profile login/takeover. Existing `auth_states/*.enc` files are not read; owners may delete them through profile management.

## 13. Policy, approval, and payment boundary

| Zone | Examples | Policy |
|---|---|---|
| Green | Search, filter, inspect, paginate | Autonomous read |
| Amber | Fill non-sensitive fields, select options, stage/upload files, add to cart where reversible | Agent allowed; no external commit |
| Red | Seat hold, reservation, form submission, order placement, terms acceptance | Explicit per-action approval |
| Black | Password, OTP, CVV, UPI PIN, card data, CAPTCHA, final payment | Human-only; no agent tool |

### 13.1 ActionCard contract

An ActionCard is built immediately before commit from deterministic DOM/network facts and includes:

- owner, run, profile, action, and step IDs;
- merchant, event/order, date/time, venue, seats/items, quantity;
- unit price, fees, total, currency;
- recipient/passenger and cancellation/refund terms;
- canonical request/body hash and page-state fingerprint;
- sanitized screenshot only when safe and enabled;
- expiry, nonce, idempotency key, policy version, and server signature.

Approval must be authenticated, CSRF-protected, single-use, and atomically consumed. Any changed price, seat, form digest, URL, or expiry invalidates the card.

For generic forms, the card displays field labels, masked previews for personal values, attachment filenames and hashes, target domain, submission action, required terms/checkboxes, expiry, and page-state hash. Raw personal values and request bodies are never persisted in the card.

### 13.2 Payment boundary

Approval is not payment authorization. WIS may hold seats or stage an order only after explicit approval. It must not enter payment credentials or click final payment. The user pays in the live browser. WIS then verifies confirmation and captures the receipt/ticket.

### 13.3 Verification evidence

- Login success requires a deterministic postcondition such as an authenticated URL, account indicator, or accessible account page.
- Payment/booking/order success preferably requires a confirmation ID, confirmation page, or receipt.
- Owner attestation alone may resolve `effect_unknown`, but the resulting state is `owner_attested_unverified`, not `confirmed`.
- Manual reconciliation records the evidence type and timestamp without storing sensitive page content.
- The reconciliation UI offers: confirmed success, confirmed failure, or manual review required.
- A new commit after attested failure requires a new ActionCard and a new idempotency key; the original execution record is never reused.
- WIS never reports success solely because the human closed the live view or clicked Done.

## 14. Browser action boundary

Browser-Use 1.0.9 executes model-written Python and is not a sandbox. Therefore:

- Browser-Use Agent is disabled in P0.
- Python Playwright executes only WIS-allowlisted deterministic actions.
- Page content is untrusted data; sanitize observations before model input.
- Use fresh semantic refs and explicit postconditions.
- P0 uses typed SDB checks, Python Playwright request routing, and a loopback mitmproxy network guard for transactional profiles.
- The P0 adversarial matrix includes fetch, beacon, service-worker, GraphQL, and WebSocket write attempts; unsupported transports fail closed.
- P1 hardens the network guard for remote Steel sessions and additional site-specific operations.
- Do not treat every POST as a write or every GET as a read; maintain operation-aware policy.
- Never persist request bodies, HAR files, cookies, or sensitive responses.

### 14.1 Authenticated-page model data boundary

Authenticated page content stays on the local host by default. WIS may send only an allowlisted, redacted subset of transactional facts to DeepRelay when model-assisted planning is necessary: movie/product names, venue, showtime, seat labels, price, currency, availability, and non-sensitive form labels.

The following never leave the host for model processing: account pages, orders, personal data, addresses, payment pages, credentials, OTPs, cookies, tokens, raw DOM, screenshots, and request/response bodies. Owners may disable external model use for authenticated tasks entirely; deterministic workflows continue to function.

## 15. Task workflows

### 15.1 BookMyShow booking

1. Parse city, date, party size, budget, optional movie/venue/showtime/seat preferences.
2. Ask a clarification card for missing required inputs; do not guess city or budget.
3. Open the selected persistent profile and show the browser.
4. If login is required, freeze and hand control to the user.
5. Search shows using read-only actions.
6. Present eligible options using a configurable deterministic ranking policy.
7. WIS proposes specific seats without holding them and includes the exact seats in the ActionCard.
8. The user may approve the proposed seats or request alternatives; no seat hold occurs before approval.
9. After approval, revalidate and hold exactly the approved seats once.
10. Stop before payment and create a durable payment reminder with hold expiry.
11. Human completes payment in the live browser.
12. Verify booking ID/confirmation, capture the ticket/receipt, emit confirmation, and clean up.

If the site prohibits automation or presents an unhandled challenge, WIS stops with a manual deep link and explanation.

### 15.2 Ecommerce order

1. Search and inspect products read-only.
2. Add to cart only when reversible and permitted.
3. Build an ActionCard from live cart state before order placement.
4. Require approval for address/order submission.
5. Stop before payment; remind the user if checkout is abandoned.
6. Verify order confirmation and capture the receipt.

### 15.3 Form fill and upload

1. Validate required fields and owner-scoped uploads.
2. Fill non-sensitive fields and upload files through deterministic actions.
3. Verify each attachment appears on the page.
4. Build a submission preview from live form state.
5. Require approval before final submission.
6. Verify confirmation and capture any reference number.

### 15.4 Download artifact

1. Trigger the download through an allowlisted action.
2. Capture to a run-scoped staging directory.
3. Validate size, hash, and MIME.
4. Store as an owner-scoped artifact with TTL.
5. Render an authenticated download card in chat.

## 16. Uploads, downloads, and artifacts

- Chat attachments upload first to `/v1/uploads`; returned IDs are preserved in the task request.
- P0 allows PDF, DOCX, TXT, PNG, and JPEG only, with a 10 MB per-file limit, five files per request, and 50 MB per run.
- Enforce server-derived ownership, extension/MIME consistency, magic-byte validation, quotas, and short TTL.
- P0 form/upload is transfer-only; document-content extraction is disabled for secure uploads and extracted content is never sent to a model.
- If extraction is later enabled, it must use a constrained process, redaction, and an explicit data policy.
- P0 provisions a maintained ClamAV scanner or equivalent sidecar; scanner availability is part of the upload-enabled release gate.
- Files remain quarantined until the scanner reports clean; if scanning is unavailable, external browser upload is disabled with a clear reason.
- Browser uploads use Python Playwright or BrowserSkill local file transfer.
- Remote Steel downloads require the Files API or an explicit artifact transfer path.
- Downloads are quarantined and scanned before release; scanner unavailability blocks download release but preserves metadata.
- Downloads are never executed.
- Artifact records include owner, run, profile, source URL, filename, MIME, size, SHA-256, created/expiry time, and scan status.

## 17. Notifications and reminders

Use DBOS delayed workflows/sleep plus Apprise.

Events:

- clarification required;
- login/takeover required;
- approval required;
- booking/order confirmed;
- payment due;
- checkout/hold expiring;
- session expiring;
- upload/download ready;
- failure requiring reconciliation.

Rules:

- In-app events are always emitted.
- External channels are configurable per owner.
- Store only redacted metadata and an authenticated deep link.
- Use stable notification IDs and provider deduplication where supported.
- External delivery is at-least-once; retries must be bounded and observable.

## 18. Frontend requirements

- Render clarification, takeover, ActionCard, approval, artifact, and reminder cards from persisted run state.
- Add Show Browser only for headed sessions with a live-view capability.
- Add Take Control and Resume Automation controls.
- Upload composer attachments before submitting chat.
- Call `/cancel` when the user presses Stop.
- Yield only SSE deltas with stable stream IDs.
- Reconnect using the resumable event cursor.
- Persist paused-answer snapshots so reload restores interactive state.
- Never render raw endpoint instructions as user-facing next steps.

## 19. Security requirements

- P0 is single-owner, same-machine, loopback-only, and uses a trusted local owner identity. Authlib OIDC is required before any remote/public exposure; Google is the initial configurable provider.
- Authorize every run, profile, upload, approval, artifact, trace, and viewer request.
- Use same-site cookies, CSRF protection, exact CORS origins, and rate limits.
- Bind API, CDP, and Playwright dashboard to loopback by default.
- Treat live-view URLs as bearer capabilities; never log or send them to analytics.
- P0 browser egress is enforced by mitmproxy and permits public internet destinations, explicitly configured OIDC/model/notification endpoints, and the exact loopback fixture origin/port; other private, link-local, and metadata ranges are denied.
- WIS API/subprocess outbound traffic uses an explicit application-level endpoint allowlist. OS-level firewall enforcement is P1 hardening.
- During `HUMAN_CONTROL`, the proxy permits user-driven login/payment traffic only to explicitly approved authentication and payment origins; other origins fail closed, and unknown operations are blocked.
- Intranet automation requires a separate owner-approved network policy and is not part of P0.
- Revalidate redirects and browser requests; initial-URL checks are insufficient.
- Keep secrets in environment/managed secret storage; fail startup when required secrets are absent.
- Allowlist subprocess environment variables.
- Encrypt sensitive artifacts and restrict profile directories to the owner.
- Do not back up logged-in browser profiles with application databases.
- Respect site terms and authorized-access policy.

### 19.1 P0 local threat model

P0 protects against remote network exposure, cross-origin browser requests, malicious page content, accidental duplicate writes, and UI-level authorization mistakes. It does not claim to resist a hostile process or different OS user already running as the same local account. Profile, artifact, and database directories are owner-only; API, CDP, dashboard, and proxy bind to loopback.

The trusted local owner is a fixed `owner_id="local"` derived from the loopback deployment and OS account. Mutating API requests require a local session token and CSRF token; live-view capabilities are issued only to that local session.

### 19.2 Personal-field handling

- Personal values are collected through dedicated secure UI fields and an encrypted `secure_inputs` API payload, not through the initial chat message.
- Intake order is local session/CSRF validation -> encryption -> redaction of chat text -> IntentGuard/Classifier -> workflow.
- If personal values are pasted into chat, WIS redacts them before any model/classifier call and asks the user to re-enter them through secure fields.
- WIS may fill owner-provided name, email, phone, address, and passenger details through deterministic encrypted task inputs.
- These values never enter model prompts, logs, traces, notifications, or plaintext application tables.
- Encrypted values must survive process restarts while a run is paused. They are stored in the application database using a configured encryption key, never in DBOS workflow data.
- If the key is unavailable after restart, the run returns to `waiting_secure_input` and the owner must re-enter the values.
- Encrypted values have a short TTL and are deleted after the run unless the owner explicitly saves a profile field.
- The user may instead fill personal fields directly during human takeover.
- Sensitive-field detection blocks agent entry into password, OTP, CVV, card, and UPI fields.

## 20. Observability and audit

Correlate:

- run/workflow ID;
- owner ID;
- profile/session ID;
- action ID;
- lease/fencing token;
- policy/manifest version;
- provider;
- notification ID.

Record:

- state transitions and control handoffs;
- action proposals, verdicts, approvals, and effect state;
- browser/session lifecycle and cleanup;
- token/cost/time per stage;
- blocked writes and unknown effects;
- notification lag and disk usage.

Never record raw DOM, credentials, OTPs, CVVs, cookies, request bodies, or live-view URLs. BrowserTrace is supplemental; official Playwright/Steel traces are primary. Add structured logs and optional OTel export without sensitive content.

## 21. Testing and evaluation

### 21.1 Unit/integration

- Classifier taxonomy and confidence handling.
- Profile/session lease and fencing.
- Approval expiry, replay, tampering, owner mismatch, and changed state.
- Artifact ownership and retention.
- Notification deduplication and retry.
- Playwright attach/detach and dashboard lifecycle.
- Browser-Use provider disabled by default.
- Dependency/environment separation.

### 21.2 Browser fixtures

P0 includes a local fixture web application, built as test infrastructure, with:

- simulated Google-style account chooser and OTP takeover;
- movie search, showtime selection, seat hold, checkout, payment handoff, confirmation, and ticket download;
- form fill, file upload, submission preview, approval, confirmation, and receipt download;
- hold expiry and payment reminder;
- shadow DOM, iframes, React dropdowns, datepickers, and custom widgets;
- duplicate click, lost lease, and session expiry;
- prompt injection and unexpected navigation;
- fetch, beacon, service-worker, GraphQL, and WebSocket write attempts.

The fixture is part of P0 delivery and is the authoritative release gate. Ecommerce cart/order fixtures are P1. Live-site adapters are not required for P0 acceptance.

### 21.3 Durability/chaos

- Kill/restart at every workflow checkpoint.
- Cancel during navigation, fill, upload, approval wait, and commit.
- Duplicate resume/approval messages.
- Unknown outcome after commit.
- Orphaned Chrome/Steel sessions.
- Disk threshold behavior.

### 21.4 Release gates

- 100% pass for security and state-machine suites.
- At least 95% pass for authorized fixture booking/form flows.
- No live third-party booking is the sole release gate.

## 22. Deployment and dependencies

### 22.1 P0 runtime

- Bare-metal FastAPI, Next.js, DBOS SQLite, local Chrome, Python Playwright actuator, loopback mitmproxy guard, Xvfb displays, and Playwright CLI dashboard sidecar.
- No duplicate Docker browser stack.
- Enforce a 10 GB free-disk reserve and seven-day artifact TTL.
- Disable video/HAR/body recording by default.

### 22.2 Dependency separation

- Main API environment excludes browser-use.
- Browser-Use 1.0.9 runs in `.venv-browser` with its compatible Pydantic 2.14.3.
- Pin Python Playwright directly for deterministic CDP actions and request routing.
- Pin Playwright CLI as a Node sidecar for the live dashboard only.
- Candidate P0 additions, subject to integration-first verification: DBOS, Apprise, Playwright, Playwright CLI, and mitmproxy.
- Authlib is required before remote/public exposure and may land in P1.

### 22.3 P1 remote runtime

P1 remote access remains single-owner. Add self-hosted or hosted Steel only after measuring disk and cost. Use explicit profiles, headed mode, recording off, CAPTCHA solver off, adequate timeout, and authenticated live-view embedding. Multi-tenant access is P2.

## 23. Implementation phases

### P0 — visible, durable, human-safe interaction

1. Trusted local owner mode, startup readiness, and dependency separation.
2. DBOS workflow integration and durable resume/cancel.
3. Browser Session Manager, profile storage, leases, fencing, and cleanup.
4. Python Playwright actuator, loopback mitmproxy guard, and Playwright CLI Show Browser dashboard.
5. Takeover state machine and session verification.
6. Expanded classifier and runtime skill/tool manifests.
7. Live-state ActionCards, single-use approval capabilities, idempotency ledger, and unknown-effect reconciliation.
8. Interactive chat cards, uploads, downloads, SSE fixes, and Stop cancellation.
9. Apprise reminders and durable outbox.
10. Structured logging, metrics, disk guards, malware-scan gate, and critical tests.
11. Authorized fixture booking/form flows through approved non-payment commit and human payment/confirmation.

### P1 — transactional hardening and remote access

1. Authlib OIDC, remote authorization, CSRF, and rate limiting before public exposure.
2. Harden the network guard for remote Steel sessions and additional site-specific operations.
3. Steel profiles, headed sessions, and authenticated embedded live view.
4. Additional authorized booking/ecommerce site recipes after terms and access review.
5. Real browser traces, broader chaos/security tests, and hardened reconciliation adapters.

### P2 — scale and production hardening

1. Multi-tenant identity, authorization, quotas, and data isolation.
2. Postgres and multi-process workflow recovery.
3. Evaluate Temporal only if DBOS recovery limits are reached.
4. Centralized secrets, backups, restore drills, egress policy, and managed malware-scanning operations.
5. Expanded golden-set evals and dashboards.
6. Compliant browser resilience and recipe reuse with revalidation.

## 24. Acceptance criteria

### Functional

- Show Browser opens the exact headed Chrome within two seconds.
- Interactive runs never silently fall back to headless.
- Login/OTP/payment takeover prevents all agent browser commands until handback.
- Clarification, approval, and takeover survive UI reload and SSE reconnect.
- Uploads/downloads are owner-bound, hashed, authorized, and cleaned up.
- Payment reminders survive restart and fire within configured tolerance.
- Booking/form fixture flows complete through the human payment/confirmation boundary.

### Safety

- Zero passwords, OTPs, CVVs, or card data in WIS DB, files, logs, traces, notifications, or model inputs.
- Cookies/storage state remain only inside owner-only Chrome profile directories and never enter WIS DB, logs, traces, notifications, or model inputs.
- Zero unapproved writes across the adversarial request matrix.
- Payment endpoints are never callable by the agent.
- Approval tampering, expiry, replay, owner mismatch, and changed price/state fail closed.
- No duplicate commit across injected crashes.
- Unknown-effect commits are never retried automatically.
- Live-view URLs are never logged and are accessible only to the authorized owner.

### Durability and operations

- API kill/restart at every checkpoint resumes correctly within 60 seconds.
- Two runs cannot write the same profile concurrently.
- Cancel, timeout, and restart leave no orphan browser sessions.
- Disk guards prevent new browser/artifact work below the free-space threshold.
- Core interactive UI meets WCAG 2.2 AA.

## 25. Risks and mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Third-party site changes UI or blocks automation | High | Authorized manual fallback; fixture-based release gates |
| Browser-Use arbitrary Python/prompt injection | Critical | Disabled in P0; requires OS/network sandbox before reintroduction |
| Double submit/approval race | Critical | Fencing, single-use capability, revalidation, `effect_unknown` |
| Secret capture in screenshots/HAR/recordings | Critical | Capture off during sensitive work, no body persistence |
| Shared-profile account crossover | High | One writer, exact profile/account verification, owner-bound leases |
| Session expiry during takeover | High | Explicit timeout, heartbeat, reminder, reattach/re-login |
| Local dashboard exposure | Critical | Loopback only, authenticated BFF, no public CDP/dashboard |
| SQLite/single-process limits | Medium | P0 prototype only; Postgres/HA decision in P2 |
| Disk exhaustion | High | 10 GB reserve, TTLs, no video by default, no Docker duplication |
| Malicious uploads/downloads | High | Type/size validation, constrained parsing, scanning, never execute |
| Notification duplicates | Medium | Stable IDs and provider deduplication |

## 26. Decisions already made

- Approach A is approved: local unified CDP + Playwright CLI.
- Human enters credentials, OTP, CAPTCHA, and payment.
- Show Browser is required for headed sessions and hidden for headless sessions.
- Google SSO may reuse the persistent profile, but challenges always fall back to human takeover.
- Payment reminders are required.
- Browser-Use Agent is disabled in P0 because its arbitrary Python cannot be technically constrained; it may return only after OS/network sandboxing.
- P0 is single-owner, same-machine, loopback-only, and uses trusted local owner identity; OIDC is required before remote exposure.
- Python Playwright is the deterministic action executor; Playwright CLI is used only for the live dashboard/takeover.
- P0 includes a loopback network guard and the full adversarial write matrix before any transactional commit is enabled.
- P0 permits approved non-payment commits only after live-state ActionCards, single-use approval, idempotency, and unknown-effect reconciliation are present.
- Stop or crash after commit dispatch produces `effect_unknown` until verified; manual reconciliation is acceptable.
- P0 egress is public-only plus configured OIDC/model/notification endpoints; intranet access is excluded.
- P0 uploads are limited to PDF, DOCX, TXT, PNG, and JPEG with explicit size/count limits and a malware-scan gate before external upload.
- Authenticated page content remains local except allowlisted redacted transactional facts; owners may disable external model use for authenticated tasks.
- P0/P1 acceptance is fixture-first. Live BookMyShow automation is best-effort and subject to site terms; no ecommerce target is assumed until selected.

## 27. Configuration decisions deferred to implementation

- Exact OIDC client setup and deployment secrets.
- External notification channels per owner.
- BookMyShow-specific default ranking once city/budget/date inputs exist.
- First live ecommerce target and its terms/access review.
- Exact DBOS queue names, retry timings, and UI layout.
- Whether P1 Steel is self-hosted or hosted after disk/cost measurement.

These do not change the architecture and can be resolved as configuration or builder-level details.

## 28. Sources

- https://github.com/steel-dev/awesome-web-agents
- https://playwright.dev/agent-cli/sessions
- https://playwright.dev/agent-cli/commands/attach
- https://playwright.dev/agent-cli/capabilities
- https://docs.browser-use.com/open-source/browsers
- https://steel.dev/docs/observability/live-view
- https://steel.dev/docs/observability/hand-control-to-a-human
- https://steel.dev/docs/logins/profiles
- https://docs.dbos.dev/python/programming-guide
