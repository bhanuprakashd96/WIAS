---
name: booking-checkout-hitl
task_type: booking_transactional
autonomy: A3
subagent: ActuatorSubagent
tools:
  - steel_browser_cdp
  - steel_live_view
  - browser_use_hitl
  - sdb_action_card
  - clawbench_interceptor
  - browsertrace
description: End-to-end supervised ticket/appointment/reservation workflows with live chat preference selection, Steel Live View authentication/payment takeover, and cryptographic SDB ActionCard confirmation before checkout.
---

# Supervised Booking & Transactional Workflow Skill

## When Selected
User asks to search, configure, reserve, or book tickets, flights, trains, events, or appointments through web interfaces.

## Procedure
1. **Search & Option Discovery (A4 Read-Only):** Navigate booking portal using `Steel` + `Browser-Use` (`CUGA`-style XHR/Fetch JSON API discovery + Shadow/iframe-safe Playwright locators) with network write interceptor blocking accidental mutations and a `3`-strike trajectory loop circuit breaker.
2. **Preference Clarification (`waiting_input`):** Suspend to present shortlisted options (prices, times, seats, cancellation rules) as interactive cards in chat and ask user selection, checkpointing step state to SQLite for crash-safe resumption.
3. **Booking Configuration & Guest Details:** Fill passenger/attendee fields using ARIA/semantic locators, body-portaled dropdown handling, and datepicker event dispatch (`ask_human` if anything is missing).
4. **Mandatory Takeover / Confirmation Gate:**
   - **Login / 2FA / CAPTCHA / Payment Entry:** Surface Steel Live View URL in UI so the user enters sensitive payment/CVV or completes MFA/CAPTCHA directly; optionally save `Fernet`-encrypted Playwright `storage_state` for returning authenticated sessions.
   - **Final Submit (`ActionCard`):** Build an immutable `ActionCard` (`provider`, `items`, `total_cost`, `seat/date`, `url`, `params_hash`, screenshot) and block HTTP `POST/PUT/DELETE` until signed approval via `POST /v1/runs/{run_id}/approve`.
5. **Receipt & Trace Archive:** Capture any confirmation PDF via `page.expect_download()` into `data/exports/<run_id>/` and save redacted `BrowserTrace` run into session history.
