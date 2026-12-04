# WIS — Business Review Document (BRD)

| | |
|---|---|
| **Product** | WIS — Web Intelligence Agentic System |
| **Status** | v1.0 — decisions resolved |
| **Date** | 2026-11-27 |
| **Classification** | Internal |
| **Default model** | `deeprelay/deepseek-v4.1-flash` (OpenAI-compatible endpoint) |
| **Related** | `system_design.md`, `system_stack.md`, `system_research.md`, `TDD.md` |

---

## 1. Executive summary

WIS is an internal research and web-intelligence platform. A user asks a question in natural language; WIS searches the live web, reads and extracts the relevant content (text, images, video, documents), verifies every claim against its source, and returns a cited answer with a drill-down evidence panel.

The product bet is simple: **people do not need more answers, they need answers they can check.** Every factual sentence in a WIS answer is bound to a byte span, image region, or video timestamp. If evidence is missing, WIS says so instead of guessing.

v1 is deliberately narrow: **read and research, ending in a cited report.** Write actions, monitoring, and delivery integrations follow only after the evidence pipeline is proven.

The software stack is entirely open source. **All LLM roles default to `deeprelay/deepseek-v4.1-flash`** through an OpenAI-compatible endpoint. Local open-weight models are supported as an optional fallback, not the default.

---

## 2. Problem and opportunity

| Problem today | Consequence |
|---|---|
| Analysts manually search, open, read, and cross-check 10–40 pages per question | Hours per brief; inconsistent coverage |
| Chat assistants produce fluent but unverifiable prose | Rework, trust loss, occasional reputational risk |
| Scrapers and RPA break when sites change | Maintenance cost; silent data gaps |
| Existing tools report success without evidence | Decisions made on invented confidence |
| Research artifacts are scattered across tabs and docs | No audit trail, no reuse |

**Opportunity:** a single system that converts a question into an auditable dossier — with coverage, gaps, and confidence stated explicitly — and eventually performs controlled web actions under approval.

---

## 3. Vision, goals, and non-goals

**Vision:** *Every answer is a dossier: claim, source, span, timestamp, confidence.*

| Goal | Measure |
|---|---|
| G1 Reduce research time | ≥ 60% reduction on the golden task set |
| G2 Make answers auditable | evidence precision ≥ 95%; zero unsupported claims published |
| G3 Handle the open web honestly | every blocked/paywalled/stale source is labelled |
| G4 Be cheap enough to use freely | median ≤ $0.05 per query |
| G5 Create a reusable platform | same API powers UI, CLI, and future workflows |

**Non-goals for v1:** multi-tenant SaaS, billing, write actions, monitoring/alerting, Slack/email delivery, non-English UI, model fine-tuning, CAPTCHA solving, residential proxies.

---

## 4. Scope

### In scope — v1

- Natural-language query with optional scope controls (domains, freshness, depth, output format).
- Multi-engine search and crawl; static, JavaScript, PDF, image, video, and audio handling.
- Authorized access ladder: stealth profiles, session rotation, challenge classification, and human takeover for unresolved sites.
- Autonomous read loop (A4): no human in the research path; humans only for unresolved challenges or actions beyond standing authority.
- Cited answer with inline evidence chips and a side-by-side evidence viewer.
- Coverage statement: what was searched, what was inaccessible, what remains unknown.
- Conversation follow-ups within a thread.
- Export to Markdown and PDF.
- Run history, replay, and cost/budget display.
- REST API and CLI over the same contract as the web UI.
- Admin configuration of engines, models, budgets, policy, and allowlists.

### Out of scope — v1 (planned later)

- Write actions (forms, submissions, purchases) and approval cards.
- Scheduled monitoring, change alerts, and notifications.
- Multi-tenant isolation, billing, usage metering, and customer onboarding.
- Non-English UI (content ingestion remains multilingual).
- Mobile clients.

---

## 5. Stakeholders and personas

| Stakeholder | Interest |
|---|---|
| Research analyst | Fast, trustworthy briefs with sources |
| Operations analyst | Repeatable monitoring (v2) |
| Engineer | Stable API, replayable runs, clear errors |
| Security | No exfiltration, no unapproved actions, audit trail |
| Legal / compliance | Source respect, retention control, licence clarity |
| Management | Time saved, cost per query, adoption |

**Primary persona — "Maya, research analyst."** Asks 15–30 questions a week, needs to defend every number in a meeting, currently keeps 20 tabs open. Success for Maya is a brief she can send without re-checking sources, plus the ability to click any sentence and see the exact paragraph.

**Secondary persona — "Arun, engineer."** Wants to automate a weekly question and read results as JSON. Success is a stable API and a trace when something fails.

---

## 6. Use cases and user journeys

| ID | Use case | v1? |
|---|---|---|
| UC-1 | Ask a market/competitor question and receive a cited brief | ✅ |
| UC-2 | Drill into a specific claim and see the exact source span | ✅ |
| UC-3 | Compare two vendors across several dimensions | ✅ |
| UC-4 | Summarise a long PDF or a video into evidence-backed points | ✅ |
| UC-5 | Re-run a past question and compare answers | ✅ |
| UC-6 | Export a brief to PDF for a meeting | ✅ |
| UC-7 | Fill a form on a supplier portal | v2 |
| UC-8 | Monitor a pricing page and alert on change | v2 |
| UC-9 | Deliver a weekly digest to Slack/email | v2 |

**Journey (UC-1).** Maya types a question → sees a one-line plan and a live status ("searching 8 sources") → receives a TL;DR and findings with `[1]`-style chips → clicks a chip, sees the source paragraph and timestamp → notices the coverage note ("2 sources paywalled") → asks a follow-up → exports PDF.

---

## 7. Functional requirements (MoSCoW)

| ID | Requirement | Priority |
|---|---|---|
| FR-01 | Accept a natural-language query and optional scope (domains, freshness, depth, format) | Must |
| FR-02 | Ask at most one clarifying question, only when ambiguity changes the answer | Must |
| FR-03 | Search across multiple engines with fallback and per-engine health reporting | Must |
| FR-04 | Fetch static pages, JavaScript apps, PDFs, images, audio, and video | Must |
| FR-05 | Produce a TL;DR and structured findings, each claim with an inline citation | Must |
| FR-06 | Show an evidence viewer with exact span, image crop, page, or video timestamp | Must |
| FR-07 | State coverage: sources searched, fetched, blocked, and remaining gaps | Must |
| FR-08 | Abstain or mark low confidence when evidence is insufficient | Must |
| FR-09 | Support thread follow-ups without losing prior evidence | Must |
| FR-10 | Export the answer as Markdown and PDF | Must |
| FR-11 | Persist runs and allow replay of the decision path | Must |
| FR-12 | Display elapsed time and cost against the configured budget | Must |
| FR-13 | Admin configuration of engines, models, budgets, policy, and allowlists | Must |
| FR-14 | Provide REST API and CLI parity with the UI | Must |
| FR-15 | Handle multilingual source content (UI remains English) | Should |
| FR-16 | Generate follow-up suggestions from gaps | Should |
| FR-17 | Run a write action behind an explicit approval card | Could (v2) |
| FR-18 | Schedule recurring runs and detect changes | Could (v2) |
| FR-19 | Deliver results to Slack/email/webhook | Could (v2) |
| FR-20 | Support multiple users with roles and per-tenant quotas | Won't (v1) |

---

## 8. Non-functional requirements

| ID | Requirement | Target |
|---|---|---|
| NFR-01 | Answer latency | p50 ≤ 8 s, p95 ≤ 25 s for 8 sources |
| NFR-02 | Grounded accuracy | evidence precision ≥ 95%; unsupported claims = 0 |
| NFR-03 | Task success | ≥ 85% on the 200-task golden set |
| NFR-04 | Availability | 99.5% monthly (internal) |
| NFR-05 | Cost | median ≤ $0.05, p95 ≤ $0.15 per query |
| NFR-06 | Security | 100% pass on the injection/SSRF/approval suite |
| NFR-07 | Privacy | PII masked before model calls; configurable retention |
| NFR-08 | Accessibility | WCAG 2.2 AA for the web UI |
| NFR-09 | Observability | every run traceable and replayable end to end |
| NFR-10 | Maintainability | model/prompt/policy changes require no application code |
| NFR-11 | Portability | runs on a single machine (compose) and on Kubernetes |
| NFR-12 | Source respect | robots.txt and per-domain rate limits by default |

---

## 9. Constraints and assumptions

**Constraints**
- Software stack must be open source. AGPL components are accepted for internal use; no commercial distribution in this phase.
- Model layer: **all LLM roles use `deeprelay/deepseek-v4.1-flash`** via an OpenAI-compatible endpoint, routed through Bifrost.
- Local open-weight models are optional and opt-in, not the default path.
- No paid proxy or CAPTCHA infrastructure in the default path. The access ladder uses open-source stealth, session rotation, and human takeover; an operator-supplied solver provider can be enabled, off by default.
- Autonomy target: **A5 — fully autonomous writes under signed standing authority**. v1 is effectively A4 because the write path is not shipped.
- Authorized access only: `denied` domains are a hard stop; official APIs are preferred.
- **Prototype infrastructure is the current PC**: Ryzen 9 5900X, 62 GB RAM, 45 GB free disk, no active GPU driver. No Kubernetes, no observability stack, no local LLM weights. Disk is the binding constraint.
- Python-first backend; Next.js frontend.
- **Integration-first:** every commodity capability must use an existing package, SDK, or tested OSS repo; custom code only for differentiators and integration glue.
- No vector-RAG index as a source of truth.
- English UI in v1.

**Assumptions**
- A1 Internal users have SSO accounts.
- A2 The model endpoint is reachable and rate limits are documented (to be confirmed).
- A3 A single region is sufficient for v1.
- A4 The team can operate Postgres, object storage, and a small Kubernetes/compose deployment.
- A5 Legal review will precede any external distribution or commercial use.
- A6 The prototype runs on the current developer PC (45 GB free disk); disk-heavy capabilities are therefore deferred.
- A7 The RTX 3080 driver is inactive; all LLM work goes through the deeprelay API for the prototype.

---

## 10. Success metrics (KPIs)

| KPI | Baseline | Target (90 days) |
|---|---|---|
| Evidence precision | — | ≥ 95% |
| Unsupported claims published | — | 0 |
| Supported success (golden set) | — | ≥ 85% |
| Median time to brief | ~2–4 h manual | ≤ 10 min |
| Median cost per query | — | ≤ $0.05 |
| Weekly active analysts | 0 | ≥ 10 |
| Re-run / replay usage | — | ≥ 30% of runs |
| User-reported trust (survey, 1–5) | — | ≥ 4.0 |

---

## 11. Cost model (indicative)

| Cost driver | Assumption | Monthly (30 analysts × 100 queries) |
|---|---|---|
| Deep model tokens | ~40k in / 8k out per query, cascade | model-dependent |
| Local small models | CPU/GPU already provisioned | infra only |
| Browser seconds | ~25% of queries, ~40 s each | small |
| Storage | raw pages + media, 30-day TTL | small |
| Infrastructure | 3-node cluster + Postgres + object store | fixed |

**Guardrail:** per-user daily budget and a global monthly cap; the system degrades by reducing depth/breadth (fewer sources, shallower verification) before it stops answering.

---

## 12. Risks (business view)

| Risk | Impact | Mitigation |
|---|---|---|
| Model endpoint outage or price change | service degraded | Bifrost fallback chain + local model profile |
| Hostile sites block scraping | lower coverage | authorized access ladder; stealth; human takeover; label failures; official APIs first |
| CAPTCHA / anti-bot arms race | rising cost, legal risk | accept labelled failure; solver providers off by default; no CAPTCHA farms; legal review before enabling |
| Legal challenge on source terms | reputational | robots-first, domain policy, rate limits, internal-only use |
| AGPL exposure if productized | legal | accepted internally; decide before external launch |
| Single-maintainer OSS dependency (wigolo) | continuity | pin, wrap behind port, keep Crawl4AI fallback |
| Over-trust by users | bad decisions | confidence, coverage, and evidence always visible |
| Scope creep into write/monitor | delay | v1 gate: read path only |

---

## 13. Compliance and legal posture

- **Internal use only** for now; no commercial distribution. AGPL obligations therefore do not currently attach, but this must be re-validated before any external release.
- **Source respect:** robots.txt, per-domain rate limits, polite crawl volumes, no circumvention of paywalls.
- **Data:** PII masked before model calls; retention configurable; deletion API from day one even though compliance regime is deferred.
- **Transparency:** answers carry coverage, confidence, and evidence; AI-generated content is labelled.

### Lawful use policy

WIS operates only on sources the operator is authorized to access. The following are out of scope and not implemented: unrestricted/anonymous dark-web access, anonymity evasion, CAPTCHA farms, credential sharing, paywall circumvention, and interaction with illegal marketplaces. Tor is not used for evasion. Any threat-intelligence work on `.onion` sources requires a separately approved, legal-reviewed scope with audit and a kill switch.
- **Trademarks:** do not rebrand wigolo; follow its attribution requirements.

---

## 14. Delivery roadmap

| Phase | Outcome | Exit criteria |
|---|---|---|
| **P0 Foundation** | compose stack, contracts, tracing, golden set (50 tasks) | one query end-to-end with citations |
| **P1 Read path** | search → fetch → observe → extract → synthesize | answer works on 50 tasks; cost within budget |
| **P2 Trust** | verifier, coverage, confidence, evidence UI, export | evidence precision ≥ 95%; zero unsupported claims |
| **P3 Robustness** | security suite, degradation, replay, admin config | security suite 100%; replay fidelity |
| **P4 v1 launch** | 200-task golden set, accessibility, runbook | all v1 Must requirements accepted |
| **P5 Write path** | approvals, read-back verification, sandbox | zero unverified writes |
| **P6 Monitoring** | schedules, diff, notifications | change detection precision ≥ 95% |

---

## 15. Acceptance criteria for v1

1. A user can ask a question and receive a cited answer in under 25 seconds (p95).
2. Every factual claim is clickable to its exact source span, image crop, or video timestamp.
3. When sources are blocked or insufficient, the answer states it and does not invent content; `challenge_type` is recorded and shown.
4. Answer cost and elapsed time are visible and within the configured budget.
5. A past run can be replayed and produces the same decision path under the same harness version.
6. The security suite passes (injection, SSRF, smuggling, approval binding).
7. Markdown and PDF export preserve citations.
8. The web UI meets WCAG 2.2 AA for the core query/answer flow.
9. The same query works through the API and CLI.
10. Legal/security sign-off on the internal-use posture and data retention.

---

## 16. Resolved decisions

| # | Decision | Resolution |
|---|---|---|
| D1 | Deployment model | **Internal first, product later** |
| D2 | AGPL posture | **Accepted for internal use; revisit before distribution** |
| D3 | Model serving | **OpenAI-compatible endpoint** |
| D4 | Model routing | **All roles use `deeprelay/deepseek-v4.1-flash`**; local models optional |
| D5 | OSS scope | **Software OSS only; external model APIs allowed** |
| D6 | Anti-bot policy | **Authorized access ladder; OSS stealth by default; solver providers off by default; human takeover** |
| D7 | v1 scope | **Read/research + cited report** |
| D8 | Compliance | **Deferred; design for configurability** |
| D9 | Default model | **`deeprelay/deepseek-v4.1-flash`** |
| D10 | Autonomy level | **A5 target; v1 effective A4** (writes gated until the write path ships) |
| D11 | Prototype infrastructure | **Current PC only**: compose `web`+`api`+`wigolo`, SQLite, local files, direct model client; no k8s/observability stack |
| D12 | Delivery rule | **Integration-first**: wire existing SDKs/packages/repos; custom code only for differentiators and glue |
| D13 | Understanding layer | **Dynamic Knowledge Graph via LightRAG** over fetched evidence; graph-guided synthesis, not flat summarization |
| D14 | Content safety | **Guardrails AI + domain blocklist**; unsafe sources are excluded before graph/synthesis |
| D15 | Tool configuration | **Full potential, not defaults**: each adopted tool runs at its strongest supported mode, verified on real data |
| D16 | Research depth | **Self-evolving query loop**: recursive sub-queries driven by knowledge-graph gaps via GPT-Researcher Deep Research |

---

## 17. Open items (non-blocking)

| # | Item | Owner | Needed by |
|---|---|---|---|
| O1 | Confirm model endpoint base URL, rate limits, and pricing | Platform | P0 |
| O2 | Actuation bake-off (Browser-Use vs Agent-S vs CUGA) | Engineering | P5 |
| O3 | Local model choice and hardware profile | Platform | P1 |
| O4 | Retention defaults and deletion policy | Security | P2 |
| O5 | External distribution / AGPL decision | Legal | before P6 |
| O6 | Non-English UI | Product | post-v1 |

---

## 18. Glossary

| Term | Meaning |
|---|---|
| Claim | An atomic factual assertion in an answer |
| Anchor | Exact source location (span, bbox, timestamp) supporting a claim |
| Coverage | What was searched, fetched, blocked, and still unknown |
| Harness | Versioned prompts, tools, policies, and budgets that define agent behaviour |
| Skill | Versioned procedural artefact loaded on demand |
| SDB | Stochastic–deterministic boundary: the contract by which a model proposal becomes a system action |
| Golden set | Fixed task set with expected evidence, used for regression gating |
