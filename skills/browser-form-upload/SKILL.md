---
name: browser-form-upload
task_type: form_fill_and_upload
autonomy: A3
subagent: ActuatorSubagent
tools:
  - steel_browser_cdp
  - browser_use_hitl
  - playwright_set_input_files
  - sdb_verifier
  - browsertrace
  - skyvern_or_cuga
description: Stateful interactive web form filling, self-navigation, mid-task chat clarification (`ask_human`), and document/file uploads via Steel CDP + Browser-Use/Playwright.
---

# Interactive Form Filling & File Upload Skill

## When Selected
User asks WIS to navigate a portal, fill multi-page forms (e.g., job application, registration, support intake), or upload local files (resume/ID/PDF/image).

## Procedure
1. **Acquire Persistent Session:** Start or reuse a warm `Steel` CDP session (`steel_sessions`) or isolated Playwright `BrowserContext` bound to `(session_id, run_id)`.
2. **Pre-Fill Parse:** If user attached a resume/document in chat (`POST /v1/uploads`), parse safe fields via `MarkItDown` and stage the file path for Playwright.
3. **Step Loop with `ask_human` Interrupt:**
   - Navigate & fill known fields using **semantic Playwright locators (`getByRole`, `getByLabel`) + nested `frameLocator()`** (Shadow DOM & cross-origin iframe safe; avoid fragile XPath and never use fixed `waitForTimeout` sleeps).
   - Handle custom JS dropdowns (`combobox` -> floating `option` portal), readonly datepickers (calendar assertion loop or event dispatch), and invoke `upload_file(selector, upload_id)` (`set_input_files` / `expect_file_chooser`).
   - Whenever required fields are missing, choices are ambiguous, or a **Trajectory Fingerprint loop (`3` identical DOM/URL states)** triggers, suspend cleanly (`status="waiting_input"`) with an inline chat clarification card.
   - Resume idempotently from persisted SQLite step checkpoint on `POST /v1/runs/{run_id}/resume`.
4. **Write Gate (`ActionCard`) & Downloads:** Before clicking final `Submit` / `Apply`, capture screenshot + form summary hash (`SDBProposal`), emit `ActionCard`, wait for explicit user approval (`POST /v1/runs/{run_id}/approve`), capture any generated receipt via `expect_download()`, and log redacted steps via `BrowserTrace`.
5. **Login / OAuth / CAPTCHA Handoff & Vault:** Yield Steel `live_view_url` in chat for manual user completion; optionally persist `context.storage_state()` encrypted at rest with `Fernet` (`WIS_AUTH_FERNET_KEY`) for same-tenant reuse. Never store plaintext passwords or auto-solve CAPTCHAs.
