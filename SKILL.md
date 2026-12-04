---
name: wis-coordinator
description: WIS Master Coordinator & Dynamic Skill Router. Uses dual Safety IntentGuard + TaskClassifier to select specialized skills from `/skills/*/SKILL.md` and delegate to bounded subagents over pre-built OSS tools from `steel-dev/awesome-web-agents` (Steel, Browser-Use, Crawl4AI, Wigolo, Trafilatura, MarkItDown, BrowserTrace, CUGA/Skyvern).
version: 1.0.0
---

# WIS Skill Registry & Coordinator Guide

Every incoming chat request passes through a **two-stage gate** before execution:
1. **Stage 1A — Safety Gate (`services/api/app/intent.py`):** Filters disallowed requests (`sexual_explicit`, `illegal`, `harmful`, `private_data`, CAPTCHA bypass, unauthorized paywall/credential evasion).
2. **Stage 1B — Task Classification (`TaskClassifier` -> `SkillRegistry`):** Classifies the operational task type and dynamically loads the matching skill from `/skills/*/SKILL.md` to select the subagent, OSS tool stack, output contract, and autonomy boundary.

## Dynamic Skill Selection Matrix

| Task Type | Trigger Signals | Selected Skill (`skills/*/SKILL.md`) | Subagent | Primary OSS Tools (`awesome-web-agents`) |
|---|---|---|---|---|
| `research_qa` | Open-ended question, comparison, market/technical research, job search, CVE/entity brief | [`deep-research`](skills/deep-research/SKILL.md) | `ResearchSubagent` | `Wigolo`, `Crawl4AI`, `DDGS`, `LightRAG`, ReactMarkdown plain-text answer |
| `scrape_to_md` | Explicit URL + "scrape", "extract page", "save as .md / markdown" | [`url-scrape-markdown`](skills/url-scrape-markdown/SKILL.md) | `ScrapeExportSubagent` | `Wigolo (render_js=always)`, `Crawl4AI`, `Trafilatura`, `MarkItDown` |
| `recursive_crawl` | "crawl whole site", "recursively scrape", "all pages/jobs until complete" | [`recursive-crawl`](skills/recursive-crawl/SKILL.md) | `RecursiveCrawlerSubagent` | `Crawl4AI BFS`, `Wigolo`, `Browser-Use`, `Plasmate` SOM, `CoverageLedger` |
| `browser_form_upload` | "fill form", "apply", "upload resume/PDF", multi-step interactive navigation | [`browser-form-upload`](skills/browser-form-upload/SKILL.md) | `ActuatorSubagent` | `Steel Browser` CDP, `Browser-Use` + `ask_human`, Playwright `set_input_files`, `Skyvern` / `CUGA` |
| `booking_transactional` | "book ticket", "reserve", "checkout", "schedule appointment" | [`booking-checkout-hitl`](skills/booking-checkout-hitl/SKILL.md) | `ActuatorSubagent` | `Steel Browser` Live View, `SDBVerifier` `ActionCard`, `ClawBench` write guard, `BrowserTrace` |

## Shared Mandatory Invariants
- **Stochastic–Deterministic Boundary (`sdb.py`):** Every write/commit action crosses `PROPOSER → VERIFIER → COMMIT | REJECT`.
- **No Reinvention (`AGENTS.md` §0):** Compose maintained OSS libraries (`steel-sdk`, `browser-use`, `crawl4ai`, `wigolo`, `trafilatura`, `markitdown`, `browsertrace`) rather than writing bespoke Playwright loops or custom parsers.
- **Zero-Gap Browser Reliability:** Enforce Playwright semantic/`frameLocator` locators (Shadow DOM + cross-origin iframes), ARIA listbox + readonly datepicker protocols, `expect_download()` artifact capture, `3`-strike Trajectory Fingerprinting loop breakers, SQLite step checkpointing, and `Fernet`-encrypted `storage_state` session persistence.
- **Interactive HITL Over Evasion:** Pause cleanly in chat for missing user preferences, file uploads, login/MFA, or CAPTCHA takeover via Steel Live View. Never solve CAPTCHAs automatically or commit financial/irreversible actions without signed `ActionCard` confirmation.
