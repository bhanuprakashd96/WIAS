# WIS — System Design Architecture

| | |
|---|---|
| **Status** | Final v1.0 (post 3 iterations) |
| **Date** | 2026-11-27 |
| **Scope** | Web Intelligence Agentic System — read path, write path, frontend, backend, operations |
| **Audience** | Engineers implementing, reviewing, or operating WIS |
| **Companions** | `system_stack.md` (what we use), `system_research.md` (why we chose it) |

---

## 0. Reading guide & conventions

- **Must / should / may** follow RFC 2119 semantics.
- **Enforcement** means a concrete CI check, test, or runtime gate. A principle without enforcement is a preference.
- **BUILD** marks components that are ours and where the defensible IP lives.
- **SDB** = Stochastic–Deterministic Boundary (§4). The single most important concept in this document.
- Read §1–4 for intent, §5–8 for shape and runtime, §9–12 for quality attributes, §13–17 for engineering discipline, §18–22 for governance.

### Glossary (inline)

| Term | Meaning |
|---|---|
| Run | One durable execution of one task |
| Stage | A deterministic step inside a run |
| Claim | An atomic assertion extracted from synthesis |
| Anchor | `EvidenceAnchor`: byte span / bbox / time range binding a claim to a source |
| Harness | Versioned configuration + code that turns a model into an agent |
| Skill | Versioned procedural artefact loaded on demand |
| Policy mode | One of direct / verify / sandbox / clarify / approve / abstain |

---

## 1. Scope & non-goals

**In scope:** autonomous web research with cited answers; interactive navigation; deterministic write flows; monitoring and change detection; multimodal evidence (image/video/audio/PDF); human approval and takeover; multi-tenant operation.

**Non-goals (v1):** model fine-tuning, world-model pretraining, general multi-agent swarms, vector-RAG as a source of truth, operating our own proxy network, CAPTCHA-solving services.

---

## 2. Architectural drivers (quality attribute scenarios)

| Rank | Driver | Quality attribute scenario | Measured by |
|---|---|---|---|
| 1 | Grounded accuracy | Given a question, when the answer is published, then every factual claim maps to an anchor or is marked unknown | evidence precision ≥ 0.95; unsupported claims = 0 |
| 2 | Action safety | Given an irreversible write, when the agent proposes it, then it runs only after a bound approval | unverified writes = 0; security gate = 100% |
| 3 | Cost & latency | Given a standard query, when 8 sources are needed, then p50 ≤ 8 s and median cost ≤ $0.05 | $/task, p50/p95 |
| 4 | Maintainability | Given a model swap, when only the registry changes, then no application code changes | change lead time; coupling checks |
| 5 | Throughput | Given 30 runs/min, when steady state is reached, then queue depth stays bounded | Little's law concurrency; saturation |
| 6 | Operability | Given a failed run, when an engineer opens it, then the decision path is replayable | MTTR; replay fidelity |

---

## 3. Principles and their enforcement

| # | Principle | Source | Enforcement |
|---|---|---|---|
| P1 | **Evidence or silence** | Anthropic; CORE (`2611.07859`); Agent-as-a-Verifier (`2611.34132`) | Verifier blocks publish; golden-set gate |
| P2 | **Deterministic-first cascade** | AgentOccam (`2410.13825`); wigolo | Tools have no LLM by default; budget policy review |
| P3 | **Single agent, bounded fan-out** | Anthropic; MAST (`2503.13657`); LEAD-RL (`2611.17041`) | `max_parallel_subagents`; architecture review |
| P4 | **Separate perception from action** | SDO (`2606.06708`) | Actor cannot call acquisition directly (port rule) |
| P5 | **Append-only state; derive views** | AMBER (`2610.07118`); PACE (`2611.10240`) | `run_events` INSERT-only; no UPDATE grant |
| P6 | **Ports & adapters** | Hexagonal architecture | `import-linter` dependency rule |
| P7 | **Contracts as code** | API-first / DDD | Pydantic → JSON Schema → TS + Zod; CI diff |
| P8 | **Policy as data** | Policy-as-code; CASEL (`2610.36570`) | Config schema; grep gate for numeric literals |
| P9 | **Own your context** | Anthropic context engineering | `ContextBuilder` is the sole prompt writer |
| P10 | **Budget is a parameter** | ReWOO (`2305.18323`); CASEL | Every stage takes `Budget`; default deny |
| P11 | **Evaluation-driven development** | EDD (`2411.13768`) | Eval suite is part of DoD |
| P12 | **Fail closed, label degradation** | wigolo; Silent Failure (`2606.08162`) | Typed errors; response must carry `degraded[]` |
| P13 | **Every stochastic step crosses an SDB** | SDB (`2605.20173`) | Proposer/verifier/commit/reject required per tool (§4) |
| P14 | **Skills are software artefacts** | Skills as SE (`2607.25032`) | Interface separated from implementation; behavioural eval |
| P15 | **Autonomy is a level, not a binary** | Anthropic managed-agents guidance; I-HITL (`2610.35835`) | Autonomy level is configuration; irreversible actions require standing authority |
| P16 | **Authorized access before evasion** | robots/ToS policy; legal review | Domain allowlist + ToS registry; challenge handling never targets a denied site |
| P17 | **Self-healing is observed, not assumed** | Agent Rot (`2609.01660`); RegHarness (`2611.33739`) | Drift detection + skill demotion; no silent selector patching |
| P18 | **Integration-first, always** | Anthropic "simplest solution"; OSS-first policy | Dependency search before code; ADR required for any custom commodity; review gate |

---

## 4. The load-bearing primitive: Stochastic–Deterministic Boundary (SDB)

Per *A Methodology for Selecting and Composing Runtime Architecture Patterns* (`2605.20173`), production agents are systems where a stochastic model meets a deterministic runtime. That boundary must be an explicit contract, not an implicit hand-off.

**Every model-proposed action crosses one SDB:**

```
        ┌─────────────┐    proposal (typed)   ┌──────────────┐
model ─►│  PROPOSER   │──────────────────────►│   VERIFIER   │
        └─────────────┘                       └──────┬───────┘
                                                     │ accept | reject(reason)
                                              ┌──────▼───────┐
                                              │    COMMIT    │  idempotent,
                                              │  (once)      │  canonical bytes
                                              └──────┬───────┘
                                                     │
                                              ┌──────▼───────┐
                                              │ REJECT SIGNAL│──► back to model
                                              └──────────────┘     with reason
```

Rules:
1. **Proposer** emits a typed object validated against a tool schema.
2. **Verifier** checks identity, authorization closure, policy, preconditions, freshness, and type correctness. No side effects.
3. **Commit** executes exactly once with an idempotency key; the executed bytes are hashed into the audit log.
4. **Reject signal** is a typed, actionable error returned to the proposer — never a silent retry.

This single primitive gives the system its coordination, state, and control boundaries, and it is what makes "model proposes, system decides" testable.

---

## 5. C4 views

### 5.1 Context

```
User ──► WIS ──► public web (search, sites, media)
            ├──► LLM providers / local models
            ├──► Identity provider (SSO)
            └──► Delivery channels (email, Slack, webhooks)
```

### 5.2 Containers

```
┌────────────────┐  AG-UI 1.0 / SSE  ┌──────────────────┐
│ web (Next.js)  │◄─────────────────►│ api / BFF        │
│ assistant-ui   │                   │ FastAPI          │
│ ReactMarkdown  │                   └────────┬─────────┘
└────────────────┘                            │ REST + events
                                     ┌────────▼─────────┐
                                     │ orchestrator     │ Temporal workflow
                                     │ domain + stages  │
                                     └──┬───┬───┬───┬───┘
        ┌───────────────────────────────┘   │   │   └──────────────┐
        ▼                ▼                  ▼                  ▼
   wigolo 0.3.4    actuation pool      media service      model gateway
   + SearXNG       Browser-Use         ffmpeg/whisper     Bifrost
   + DDG           Skyvern/Agent-S     OCR/Docling        Ollama/vLLM
        └────────────────┴──────────────────┴──────────────────┘
                                   │
   Postgres · S3 (SeaweedFS) · Valkey · Langfuse/OTEL · Keycloak · OpenBao
```

### 5.3 Components (orchestrator)

```
application/
  intake → router → planner → acquisition → observation → evidence
        → policy → execution → verification → synthesis → report
domain/     pure: Run, Claim, Anchor, Budget, PolicyDecision, Skill
ports/      Protocol definitions only
adapters/   wigolo, browser_use, skyvern, steel, litellm, postgres, minio, langfuse
harness/    manifest, context builder, loop, policy engine, observation compiler
config/     schemas + defaults
```

### 5.4 Code map and dependency rule

```
services/orchestrator/
  domain/        models, invariants, policies        (no I/O, 100% unit-tested)
  application/   one file per stage, <200 lines
  ports/         Protocols, no implementations
  adapters/      one folder per external system
  harness/       manifest, context, loop, policy
  config/        schemas, defaults, loaders
```

**Rule:** `domain ← application ← adapters`. Nothing in `domain/` imports a framework, a client library, or `application/`. Enforced in CI.

---

## 6. Runtime architecture

### 6.1 Read path

| # | Stage | Output | Failure mode |
|---|---|---|---|
| 1 | Intake | `TaskSpec` (scope, freshness, depth, budget, risk) | schema reject |
| 2 | Route | read / write / monitor; page class | low confidence → ask |
| 3 | Plan | sub-questions, acquisition strategy, budget split | budget insufficient → abstain |
| 4 | Acquire | long passages, ≥K domains, labeled failures | partial → degraded |
| 5 | Observe | short signals + spans (never raw DOM) | empty → re-plan once |
| 6 | Evidence | anchors, dedupe, consensus, freshness | conflict → flag |
| 7 | Policy | mode per proposed action | deny → reject signal |
| 8 | Synthesize | draft with citations, explicit gaps | — |
| 9 | Verify | span / contradiction / fidelity gates | fail → revise (≤2) |
| 10 | Publish | answer blocks + coverage + follow-ups | — |

### 6.2 Write path (saga)

```
plan → sandbox execute → read-back verify → ActionCard approval
     → idempotent commit → outbox event → compensation on failure
```

Only reversible steps are auto-compensated; irreversible steps require approval before commit and are never retried blindly.

### 6.3 Coordination, State, Control

| Concern | Mechanism |
|---|---|
| **Coordination** | Temporal workflow; typed activities; bounded fan-out |
| **State** | Append-only `run_events`; projections; object store by content hash |
| **Control** | Policy engine + SDB verifier + budgets + human approval |

### 6.4 Durability rules

- One workflow per run; retries are activity-level, not loop-level.
- Every side effect is idempotent and keyed.
- Outbox pattern for notifications and external events; no dual writes.
- Workflows are versioned; in-flight runs pin their manifest.

**Prototype profile:** the same state machine runs in-process inside FastAPI, checkpointed to SQLite (`run_events` append-only). Temporal replaces the runner later without changing stage code. Durability guarantees are weaker (single process), so the prototype is single-user and not HA.

### 6.5 Backpressure

Per-tenant concurrency caps, bounded queues, `429` with `Retry-After`, per-domain rate limits, and a global cost governor that can pause low-priority tenants.

### 6.6 Autonomy model

Autonomy is a configured level, applied per task class, not a global switch.

| Level | Name | Behaviour |
|---|---|---|
| A0 | Assist | Suggest only; no actions |
| A1 | Supervised | Every action needs approval |
| A2 | Checkpointed | Read actions autonomous; writes need approval |
| A3 | Delegated | Reversible writes autonomous within policy; irreversible need approval |
| A4 | Autonomous-read | Full read/research/monitor autonomy; writes still gated |
| A5 | Fully autonomous | Writes autonomous under standing authority + budget + domain allowlist |

**Roadmap target: A5** (fully autonomous writes under standing authority). **v1 effective level: A4**, because the write path is not shipped. A5 is enabled only when a signed standing-authority policy exists, the write path is live, and the domain is in the allowed registry. The loop is: observe → plan → act → verify → recover → continue. Human involvement is an **exception path**, not a step: it occurs only for an unresolved challenge or an action outside standing authority.

**Standing authority** (A5) is a signed, time-bounded policy: verbs, domains, spend ceiling, reversibility class, expiry, and revocation key. It is data, audited, and revocable — never inferred by the model.

### 6.7 Access ladder (authorized access first)

```
classify(page) →
  200 OK            → extract
  soft block        → new session/profile → retry (≤2)
  IP block / 403    → proxy tier (direct → egress pool → provider) → retry
  JS/SPA shell      → browser tier → settle → extract
  challenge         → stealth profile → solver interface (if enabled) → human takeover → labelled failure
  hard deny / ToS   → stop, label, never retry
```

Detection classification is deterministic and audited. The system records `access_outcome` and `challenge_type` for every fetch, so success rates are measured per domain and per strategy.

**Boundary:** the ladder is for sites the operator is authorized to access. It does not target a domain marked denied in the ToS registry, and it does not attempt to defeat access controls where doing so would violate law or terms. Where a site offers an official API or data feed, that path is preferred and the ladder is not used.

**Self-healing:** selector/skill repair is proposed by the agent, validated on held-out pages, signed, and promoted; it is never applied silently to a live run. Drift and rot are measured, not assumed.

---

## 7. Data architecture

### 7.1 Ownership matrix

| Store | Owns | Never owns |
|---|---|---|
| Postgres | tasks, runs, `run_events`, claims, anchors, skills, approvals, schedules, usage | blobs |
| S3-compatible (SeaweedFS) | raw pages, media, frames, clips, reports | query state |
| Valkey | rate limits, locks, ephemeral cache | durable state |
| wigolo SQLite | per-node retrieval cache (rebuildable) | system of record |
| Langfuse | traces, prompts, eval results | business state |

### 7.2 Event model (CQRS-lite)

```
run_events(run_id, seq, type, payload, ts)   -- append-only, per-run sequence
projections: run_summary, answer_view, cost_view, coverage_view
```

The same events drive the UI (mapped to AG-UI), the audit log, replay, and eval. One write, four consumers.

### 7.3 Evidence graph

- Nodes: `Source`, `Chunk`, `Claim`, `Anchor`, plus DKG `Entity` / `Concept`.
- Edges: `supports`, `contradicts`, `derived_from`, plus DKG `is_a`, `part_of`, `used_for`, `alternative_to`, `has_example`.
- Invariant: published claims have ≥1 `supports` and 0 unresolved `contradicts`.
- **Dynamic Knowledge Graph:** built per run by LightRAG over fetched evidence (ADR 015); every node/edge keeps `url` + `source_span` + `citation_id`. Used for graph-guided retrieval before synthesis, not as a replacement for verbatim evidence.
- **Safety:** Guardrails AI (`nsfw_text`) + domain blocklist gate fetched content and citations (ADR 016).

### 7.4 Schema evolution

Additive-only changes; `schema_version` on every event; readers tolerate unknown fields; migrations reversible; contract diff in CI.

### 7.5 Retention and PII

Per-tenant retention policy; TTL on raw payloads; PII masked before model calls; deletion propagates to object store and projections; audit records retained per compliance window.

---

## 8. Agent harness

| Component | Responsibility | Key parameter |
|---|---|---|
| Manifest | Immutable harness version (prompt, tools, encoder, policy) | `manifest_hash` |
| ContextBuilder | 4 blocks: state, evidence, skill, scratchpad | token budgets |
| Observation compiler | Full DOM/a11y → short signals + spans | `max_signal_tokens` |
| Policy engine | Six modes per action | `execution_policy` |
| Tool layer | Typed ports, single parse, idempotency | tool schemas |
| Verifier | Span, consensus, contradiction, fidelity | thresholds |
| Skill registry | Signed, non-composing, typed I/O | promotion policy |
| Budget manager | steps / tokens / seconds / $ / RPS | per-tenant, per-run |

### 8.1 Harness loop

```
observe → update state → choose action (or bounded fan-out) → SDB → repeat
```

Stop conditions: goal satisfied, budget exhausted, verifier rejects twice, or abstain threshold reached.

### 8.2 Context assembly

- Stable prefix: system + tool schemas + skill headers (prompt-cache aligned).
- Volatile middle: short observations and anchors.
- Append-only trajectory; checkpoint every N steps into a structured state note; critical IDs re-materialized at use time.
- The actor never receives raw DOM, full pages, or unbounded tool output.

### 8.3 Skills (software artefacts)

Per `2607.25032`:
- single responsibility; one skill per invocation;
- interface (typed I/O) separated from implementation;
- low coupling; no implicit composition (skills fail to compose in one call);
- shared token budget economy;
- **behavioural evaluation**, not deterministic tests;
- signed, dependency-locked, sandboxed if code-bearing;
- owner + last-verified + demotion path.

---

## 9. Accuracy engineering

1. Claim extraction → anchor alignment (byte offsets, bbox, timestamps).
2. Consensus across ≥3 independent domains.
3. Contradiction graph; no unresolved conflict at publish.
4. Freshness gate against the requested window.
5. Calibrated abstention (conformal thresholds fit on the golden set).
6. Two-pass verification only for low-confidence claims.
7. Judge audits: anytime-valid, label-balanced, periodically human-calibrated.
8. Report fidelity: the narrative must match recorded state, not model memory.

---

## 10. Efficiency and capacity

### 10.1 Cache hierarchy

| Cache | Key | TTL |
|---|---|---|
| Browser session | tenant + profile | minutes |
| HTTP | canonical URL + ETag | hours |
| Retrieval | query + engine + recency bucket | hours |
| Prompt prefix | manifest hash | session |
| Media derivative | content hash | immutable |
| Answer | canonical query + evidence hash | configurable |

### 10.2 Cost model

```
cost = Σ(tokens_in × p_in + tokens_out × p_out)
     + browser_seconds × p_browser
     + proxy_gb × p_proxy
     + storage_gb_month × p_storage
```

Target: median ≤ $0.05, p95 ≤ $0.15 per run. Cost is emitted as a metric per stage so regressions are attributable.

### 10.3 Capacity model

Little's law: `concurrency = arrival_rate × service_time`.

Example: 30 runs/min × 90 s = **45 concurrent runs**. If 25% need a browser, that is ~12 browser slots; at 1.5× headroom → **18 browser workers**. Size Temporal workers and Postgres connections from the same formula, not from guesses.

### 10.4 Latency budget (p50)

queue 0.1 s · route 0.15 s · plan 2 s · acquire 3 s (parallel) · observe 1.5 s · evidence 0.5 s · first token 1.5 s · verify 1 s.

---

## 11. Reliability (SRE for agents)

### 11.1 SLOs and error budgets

| SLO | Target | Monthly error budget |
|---|---|---|
| Availability | 99.5% | ~3 h 39 m |
| Answer p95 | ≤ 25 s | 5% of requests |
| Supported success | ≥ 85% | 15% |
| Unsupported claims | 0 | 0 (hard gate) |
| Cost per run | ≤ $0.05 median | 10% over budget |

### 11.2 Reliability metrics

Adopt from `2603.29231`:
- **RDC** — Reliability Decay Curve across task length.
- **VAF** — Variance Amplification Factor across attempts.
- **GDS** — Graceful Degradation Score under partial failure.
- **MOP** — Meltdown Onset Point (horizon where success collapses).

Plus agent-rot tracking (`2609.01660`): re-baseline monthly and alert on downward drift.

### 11.3 Degradation ladder

`full → no-browser → cache-only → answer-with-gaps → abstain`. Every rung must set `degraded[]` in the response.

### 11.4 Silent-failure detectors (`2606.08162`)

- success-without-evidence
- repeated action / loop detection
- cost anomaly per stage
- empty-but-successful tool output
- entropy/novelty collapse in observations
- coverage drop versus the same query class

### 11.5 Chaos tests

Kill a browser mid-run · revoke a proxy · throttle the model · corrupt the cache · return 500 from search · make a source stale · break a schema.

---

## 12. Security architecture

### 12.1 Threat model (abridged)

| Threat | Vector | Control |
|---|---|---|
| Indirect / visual prompt injection | page text, images, OCR, video captions | dual-LLM quarantine; data/instruction separation; VPI suite |
| Tool-call smuggling | multiple JSON parsers | single parse; canonical bytes; executed-byte hash |
| Provider misbinding | MCP tool metadata | pinned `(server, tool, schema_hash, version)` |
| Approval hijack | model-influenced approval text | ActionCard rebuilt from ground truth; bound `params_hash` |
| Data exfiltration | reachable-but-unauthorized sources | authorization closure |
| Resource amplification | runaway loops | per-tenant caps; loop detection |
| SSRF / internal network | user-supplied URLs | allowlist, DNS pinning, egress policy |
| Skill supply chain | scripts + deps | signed registry, dependency lock, sandbox |

### 12.2 Pattern mapping (`2506.08837`)

Dual-LLM for untrusted content · plan-then-execute for writes · action-selector for fixed workflows · context minimization for PII · LLM map-reduce for parallel extraction · code-then-execute only inside the sandbox.

### 12.3 Controls

Default-deny egress; least-privilege service accounts; secrets in OpenBao; OIDC + RBAC; Postgres RLS; signed artefacts; SBOM; audit log.

### 12.4 Challenge handling and authorized access

- Every fetch records `access_outcome`, `challenge_type`, `strategy_used`, `proxy_tier`, `domain_policy`.
- Proxy tier is explicit: `none` → `egress_pool` (self-hosted cloud IPs) → `provider` (operator-supplied paid residential/mobile, off by default).
- Solver providers are **pluggable and off by default**. If enabled, they are supplied by the operator, are not part of the open-source stack, and are excluded from the OSS claim.
- Human takeover is the default exception for unresolved challenges (live session view + replay), consistent with A5's "autonomous unless unresolved".
- A domain can be marked `denied`, `api-only`, `rate-limited`, or `allowed`. Denied domains are never retried by the ladder.
- No credential sharing, no paywall circumvention, no CAPTCHA farms. These are outside the system's authority boundary.

---

## 13. Maintainability

### 13.1 Module rules

- **Integration-first:** before adding a module, verify no maintained package, SDK, or tested OSS repo already provides it. If one exists, wire it; do not write an equivalent.
- Custom modules are limited to differentiators and glue: orchestration, contracts, evidence/verification, policy/SDB, observation compiler, skill governance. Each gets a one-line justification in the ADR.

- One stage per file; one adapter per external system.
- Domain is pure and fully unit-tested.
- Protocols in `ports/`, no implementations.
- Size limits: functions < 50 lines, files < 800, nesting ≤ 4.
- Immutability: frozen dataclasses; no in-place mutation.
- Typed error taxonomy: `ChallengeWall`, `RateLimited`, `Timeout`, `SchemaDrift`, `Unsupported`, `PolicyDenied`.

### 13.2 Testing strategy

| Layer | Scope |
|---|---|
| Unit | domain invariants, policy engine, budget algebra |
| Contract | Pydantic ↔ JSON Schema ↔ TS/Zod |
| Integration | real wigolo, Postgres, S3, Valkey |
| Replay | recorded traces reproduce decisions under a pinned manifest |
| Eval | golden set, RDC/VAF/GDS/MOP |
| Security | VPI, GapLeak, smuggling, SSRF |
| Chaos | failure injection |
| E2E | Playwright user journeys |

Coverage ≥ 80% overall, ≥ 95% on critical paths.

### 13.3 ADRs

Every irreversible decision gets an ADR; index in §18.

---

## 14. Parameterization

### 14.1 Precedence

`defaults.yaml → env/{dev,staging,prod}.yaml → tenant.yaml → run override (allowlisted)`

Each layer is schema-validated; every override is logged with the run.

### 14.2 Configuration (representative)

```yaml
models:
  gateway:    { url: http://bifrost:8080, protocol: openai }
  # Default policy: ALL LLM roles use deeprelay/deepseek-v4.1-flash.
  router:     { provider: deeprelay, name: deeprelay/deepseek-v4.1-flash, temperature: 0.0 }
  planner:    { provider: deeprelay, name: deeprelay/deepseek-v4.1-flash, temperature: 0.2 }
  synthesizer:{ provider: deeprelay, name: deeprelay/deepseek-v4.1-flash, temperature: 0.2 }
  extractor:  { provider: deeprelay, name: deeprelay/deepseek-v4.1-flash, temperature: 0.0 }
  verifier:   { provider: deeprelay, name: deeprelay/deepseek-v4.1-flash, temperature: 0.0 }
  fallbacks:  [deeprelay_secondary]   # optional; local models are opt-in, not default

budgets:
  run:      { steps: 24, tokens: 120000, seconds: 180, usd: 0.15 }
  stage:    { observe: 4000, evidence: 20000, synthesize: 16000 }
  tenant:   { daily_usd: 50, concurrent_runs: 20 }

retrieval:
  engines: [searxng, duckduckgo]
  max_parallel_queries: 5
  min_independent_domains: 3
  freshness_default_days: 90

observation:
  encoder: typed_spatial_markdown
  max_signal_tokens: 1200
  include_screenshot: on_ambiguity

verification:
  min_evidence_precision: 0.95
  consensus_domains: 3
  abstain_below_confidence: 0.55
  max_critic_rounds: 2

execution_policy:
  default: verify
  rules:
    - { match: { verb: read_page },                      mode: direct }
    - { match: { verb: submit_form, reversible: false }, mode: approve }
    - { match: { consequence: external_commit },         mode: approve }
    - { match: { confidence_lt: 0.7 },                   mode: clarify }
    - { match: { evidence_stale: true },                 mode: verify }
```

### 14.3 Policy semantics

Rules are evaluated **top-down, first match wins**, and are pure/deterministic. A denied rule emits a typed reject signal. No rule means the default applies. Policy is versioned with the manifest.

### 14.4 Model registry and deprecation

Models are referenced by role, never by literal name, in application code. A deprecation window (≥ 30 days) is declared in the registry; a CI job warns when a role resolves to a deprecated model.

---

## 15. Observability and evaluation

### 15.1 Signals

- One trace per run; one span per stage; tool I/O redacted; anchors attached.
- Metrics: SLO set + cache hit, re-prefill tokens, policy-mode distribution, block rate, human override, cost per stage.
- Structured logs with `run_id`, `tenant_id`, `manifest_hash`.

### 15.2 Evaluation-driven development

Golden set → CI gate → canary 5% → shadow → promote. Harness changes require an eval delta; opinions are not evidence.

### 15.3 Eval statistics

Report confidence intervals, not point estimates. Size the golden set for the effect you care about (power analysis). Treat judge calibration as perishable: re-audit on every label distribution shift.

---

## 16. Deployment and DR

| Env | Shape |
|---|---|
| **prototype (now)** | one `docker compose`: `api`, `wigolo`; SQLite + `./data`; direct model client; no proxy; single user; UI via FastAPI `/docs` |
| dev | compose + optional searxng, ollama, postgres, seaweedfs, valkey |
| staging | k8s, 1 replica, synthetic traffic, full eval suite |
| prod | k8s pools: api (HPA/RPS), browser (memory, NetworkPolicy), media (no egress), gpu (vLLM); Temporal workers scale on queue depth |

**DR:** Postgres PITR + Velero; object-store replication; RPO ≤ 15 min, RTO ≤ 1 h; quarterly restore drill; runbooks for search outage, model outage, and browser-pool exhaustion.

---

## 17. Definition of Done and gates

A change ships only if: **integration-first check recorded** · unit + contract + integration tests pass · eval delta non-negative · security suite 100% · p95 and $/task within budget · zero unsupported claims on the golden set · traces present · ADR updated if irreversible · no new high/critical static-analysis findings.

---

## 18. ADR index

| ADR | Decision | Rejected |
|---|---|---|
| 001 | No RAG index; evidence-first store | vector RAG |
| 002 | Single agent, bounded fan-out | multi-agent swarm |
| 003 | wigolo as acquisition layer | Crawl4AI-only |
| 004 | OpenUI for presentation, A2UI for approvals (superseded by ADR 014) | OpenUI for both |
| 005 | assistant-ui + custom AG-UI runtime | CopilotKit-first |
| 006 | Postgres as system of record | wigolo SQLite |
| 007 | Temporal for durability | Celery/Redis queues |
| 008 | Event-sourced UI | request/response state |
| 009 | SDB as the action primitive | implicit tool hand-off |
| 010 | AGPL accepted pending legal review | immediate replacement |
| 011 | A5 target with signed standing authority; v1 effective A4 until write path ships | full autonomy without standing authority |
| 012 | Authorized access ladder; human-in-loop as exception; solver providers off by default | autonomous CAPTCHA farms |
| 013 | Proxy: direct → OSS egress pool (Envoy + cloud) → optional paid provider | free proxy lists, Tor, discontinued Scrapoxy |
| 014 | Plain Markdown assistant responses; keep workflow controls separate | OpenUI response component trees |
| 014 | Integration-first: use existing SDKs/packages/repos; custom code only for differentiators and glue | rebuilding commodity code |
| 015 | Dynamic Knowledge Graph via **LightRAG** (`lightrag-hku`, MIT) over fetched evidence; per-run graph + optional incremental persistence | Microsoft GraphRAG (batch/expensive), Graphiti+Kuzu (heavier), hand-rolled extractor |
| 016 | Content safety via **Guardrails AI** (`guardrails-ai` + `nsfw_text`) plus a domain blocklist enforced as wigolo `exclude_domains` | bespoke profanity filter, unfiltered fetch |
| 017 | Self-evolving query loop via **GPT-Researcher Deep Research** (Apache-2.0) wired to wigolo retrieval + LightRAG graph | hand-rolled recursive controller, DeerFlow, model-specific agents |

---

## 19. Traceability matrix

| Driver | Principle | Component | Gate |
|---|---|---|---|
| Accuracy | P1, P11 | Verifier, Evidence graph | unsupported claims = 0 |
| Safety | P8, P12, P13 | SDB, Policy engine, ActionCard | security suite 100% |
| Cost/latency | P2, P10 | Cascade, caches, budgets | $/task, p95 |
| Maintainability | P6, P7, P14 | Ports, contracts, skills | import-linter, contract diff |
| Throughput | P5, P10 | Temporal, pools, backpressure | Little's-law concurrency |
| Operability | P5, P11 | Event log, replay, Langfuse | replay fidelity |

---

## 20. Failure modes (FMEA, abridged)

| Failure | S | O | D | Mitigation |
|---|---|---|---|---|
| Hallucinated claim | H | M | L | anchor gate |
| Prompt injection executes action | H | M | M | dual-LLM + policy |
| Approval mismatch | H | L | H | bound `params_hash` |
| Browser pool exhaustion | M | M | L | queue + autoscale |
| Model deprecation | M | H | L | registry window |
| Judge drift | M | M | H | anytime-valid audits |
| Silent success-without-evidence | H | M | H | detector + alert |
| Skill supply-chain RCE | H | L | M | signing + sandbox |

S = severity, O = occurrence, D = detection difficulty.

---

## 21. Anti-patterns explicitly avoided

Chat history as state · one giant prompt · agent writes production HTML · framework hides prompts · retry without idempotency · multi-agent by default · RAG bolted on · unbounded loops · silent fallbacks · hardcoded thresholds · screenshots as the primary channel · reused judge calibration · implicit tool hand-off.

---

## 22. Iteration log (three passes)

**Iteration 1 — structural and research alignment.** Introduced the SDB as the core primitive; added RDC/VAF/GDS/MOP reliability metrics; added agent-rot tracking; adopted the skill-as-software-artefact rules; added the FMEA and quality-attribute scenarios.

**Iteration 2 — efficiency and parameterization.** Added the capacity model (Little's law) with worked numbers; formalized the cost model; added the full config precedence and policy semantics; added eval statistics and model-deprecation windows; added retention/PII and DR.

**Iteration 3 — readability and consistency.** Added the reading guide and glossary; consolidated ownership into one matrix; removed duplicated prose; unified naming across design/stack/research; added the traceability matrix and DoD; verified all versions and licenses against registries and `LICENSE` files.

---

## 23. References

**Anthropic engineering:** Building effective agents · Effective context engineering for AI agents · Writing effective tools for agents · How we built our multi-agent research system · Claude Code best practices · Building agents with the Claude Agent SDK · Agent Skills.

**Papers (verified via arXiv API):** ReAct `2210.03629` · Reflexion `2303.11366` · Voyager `2305.16291` · ReWOO `2305.18323` · Mind2Web `2306.06070` · Lost in the Middle `2307.03172` · WebArena `2307.13854` · ExpeL `2308.10144` · CoALA `2309.02427` · MemGPT `2310.08560` · Set-of-Mark `2310.11441` · WebVoyager `2401.13919` · SWE-agent ACI `2405.15793` · Compound AI Blueprint `2406.00584` · Agent Workflow Memory `2409.07429` · AgentOccam `2410.13825` · Magentic-One `2411.04468` · BrowserGym `2412.05467` · UI-TARS `2501.12326` · MAST `2503.13657` · Agent S2 `2504.00906` · BrowseComp `2504.12516` · Securing LLM Agents `2506.08837` · SDO `2606.06708` · Silent Failure `2606.08162` · Believe Their Eyes `2607.04334` · Skills as SE `2607.25032` · ComponentBench `2608.18307` · Agent Rot `2609.01660` · DualStake `2609.00935` · CASEL `2610.36570` · CLIFT `2610.06829` · AMBER `2610.07118` · SumOne `2611.06445` · Latent Compression `2611.06500` · Signal-driven follow-ups `2611.07976` · CORE `2611.07859` · PRISM `2611.11539` · Harness Matters `2611.11971` · LEAD-RL `2611.17041` · GapLeak `2611.22223` · MemCredit `2611.15600` · Type-Confusion `2611.20298` · Router Commitments `2611.20417` · Provider Misbinding `2611.21577` · Judge Label Bias `2611.26881` · OPCP `2611.26966` · Metadata Poisoning `2611.27041` · Apsis `2611.28469` · DMC-5 `2611.30412` · Transport-Safe Eval `2611.30742` · ContextLure `2611.31424` · Reliable Skills `2611.33739` · Agent-as-a-Verifier `2611.34132` · Skills Compose `2611.34398` · WebArena-Pro `2611.17955` · OverServe `2611.14808` · Auditing the Judge `2611.33065` · WebHarbor `2611.03634` · Reliability Science `2603.29231` · Runtime Patterns/SDB `2605.20173` · EDD `2411.13768` · Agentic Design Patterns `2601.19752` · Agentic Communities `2601.03624` · Leto `2611.33005` · How Much to Remember `2611.26361` · QRAE `2611.07976` · One Step Four Clocks `2611.31522` · Conartist `2611.29977` · AdaptiveVPI `2611.29268` · DR Pixel `2611.03097` · Agent Board `2611.04100` · Agentic Path Maps `2611.04183` · Verifiable Action Card `2609.18411` · Loopjacking `2609.21081` · I-HITL `2610.35835` · Permission Policies `2608.27443` · How Agents Ask `2607.13718`.
