# WIS — Technical Design Document (TDD)

| | |
|---|---|
| **System** | WIS — Web Intelligence Agentic System |
| **Status** | v1.0 — implementation-ready |
| **Date** | 2026-11-27 |
| **Scope** | v1 read/research path; extension points for write and monitoring |
| **Default model** | `deeprelay/deepseek-v4.1-flash` for **all** LLM roles |
| **Related** | `BRD.md`, `system_design.md`, `system_stack.md`, `system_research.md` |

---

## 1. Purpose and scope

This document specifies how WIS is built: services, contracts, data model, algorithms, security, testing, and deployment. It assumes the decisions in the BRD:

- Internal-first, product later; AGPL accepted for internal use.
- Software stack fully open source; model layer is an external OpenAI-compatible API.
- **All LLM roles default to `deeprelay/deepseek-v4.1-flash`.**
- No paid proxies or CAPTCHA; failures are labelled and escalated to a human.
- v1 delivers read/research + cited report.
- Compliance is deferred; retention and deletion are configurable from day one.

---

## 2. Architecture overview

```
Browser (Next.js 16)
  assistant-ui thread · plain Markdown answers
  separate action approvals · secure input · browser takeover controls
        │  AG-UI 1.0 over SSE
        ▼
API / BFF (FastAPI 0.165)
  auth (OIDC) · tenancy · rate limits · AG-UI encoder
        │  REST + Temporal client
        ▼
Orchestrator (Python, Temporal workflow)
  intake → route → plan → acquire → observe → evidence
        → policy → execute → verify → synthesize → report
        │
  ┌─────┼──────────────┬───────────────┬────────────────┐
  ▼     ▼              ▼               ▼                ▼
wigolo  actuation     media service   Bifrost       Postgres/MinIO
search  Browser-Use   ffmpeg/whisper  gateway       Valkey/Langfuse
        Skyvern        OCR/Docling     deepseek      Jaeger/Prometheus
```

**Dependency rule:** `domain ← application ← adapters`. The domain contains no I/O and no framework imports.

---

### 2.1 Integration-first implementation rule

**Do not create, invent, or build from scratch. Copy or import first.** Before writing a module, search the internet (GitHub, PyPI, npm, official SDKs, vendor repos, maintained OSS). Prefer official SDK → library → framework → tested OSS repo → thin adapter. Pin versions.

Do not implement commodity capability: HTTP clients, ORM/migrations, config, SSE/WebSockets, retries, queues, parsers, model clients, search/crawl, chat UI primitives, observability.

**Current integrated components:** wigolo Python SDK `wigolo==0.3.4` (search/fetch/research), **LightRAG `lightrag-hku`** (dynamic knowledge graph), **Guardrails AI `guardrails-ai` + `nsfw_text`** (content safety), FastAPI + sse-starlette (API/SSE), SQLAlchemy + SQLite (state), pydantic-settings (config), FastAPI Swagger UI `/docs` (prebuilt UI).

**Full-potential rule:** every adopted tool is configured at its strongest supported mode, not defaults. Settings are recorded in `.env.example` and this TDD.

**Allowed custom code:** orchestration glue, contracts, evidence/anchor verification, policy/SDB, observation compiler, skill governance. Each custom module records its justification.

---

## 3. Services and responsibilities

| Service | Responsibility | Runtime | Scaling |
|---|---|---|---|
| `web` | UI, event reducer, evidence rendering | Node ≥ 22 | HPA on RPS |
| `api` | Auth, validation, AG-UI encoding, REST | Python 3.12 | HPA on RPS |
| `orchestrator` | Temporal workflows, stages, policy, verification | Python 3.12 | Temporal task queue |
| `actuation` | Browser-Use / Skyvern / Agent-S workers | Python + Chromium | pool size from capacity model |
| `media` | Normalize, OCR, ASR, frames, anchors | Python + ffmpeg | queue depth |
| `wigolo` | Search/fetch/crawl/extract | Node ≥ 22 | sidecar per node |
| `searxng` | Search backend | Python | 2 replicas |
| `bifrost` | Model gateway, routing, fallback, cost | Go | 2 replicas |
| `postgres` | System of record | Postgres 16 | vertical + replicas |
| `minio`/`seaweedfs` | Objects and media | — | erasure/replication |
| `valkey` | Rate limits, locks | — | cluster |
| `keycloak` | Identity, RBAC | Java | 2 replicas |
| `openbao` | Secrets | — | HA |
| `langfuse` | LLM traces and evals | — | — |

---

## 4. Domain model

| Entity | Invariants |
|---|---|
| `Run` | Belongs to one tenant; pins one `manifest_hash`; terminal states are immutable |
| `TaskSpec` | Schema-valid; budget positive; scope explicit |
| `Stage` | Ordered; emits exactly one terminal outcome |
| `Source` | Canonical URL + content hash; immutable once fetched |
| `Claim` | At most one published state; must reference ≥1 anchor to publish |
| `Anchor` | Kind ∈ {text,image,video,audio,pdf}; offsets valid for the source |
| `PolicyDecision` | Deterministic for the same manifest + input; records matched rule |
| `ActionCard` | Bound to `params_hash`; expires; single-use |
| `Skill` | Versioned; signed; typed I/O; owner; last-verified |
| `Budget` | Monotonic consumption; never negative; hard stop at zero |

```python
@dataclass(frozen=True)
class Budget:
    steps: int
    tokens: int
    seconds: float
    usd: Decimal
    def spend(self, **kw) -> "Budget": ...   # returns a new Budget, never mutates
    @property
    def exhausted(self) -> bool: ...
```

---

## 5. Data model

### 5.1 Postgres (sketch)

```sql
create table runs (
  id uuid primary key,
  tenant_id uuid not null,
  manifest_hash text not null,
  status text not null check (status in ('queued','running','succeeded','degraded','failed','abstained')),
  task jsonb not null,
  created_at timestamptz not null default now(),
  finished_at timestamptz
);

create table run_events (
  run_id uuid not null references runs(id),
  seq bigint not null,
  type text not null,
  payload jsonb not null,
  created_at timestamptz not null default now(),
  primary key (run_id, seq)
);  -- INSERT-only

create table sources (
  id uuid primary key,
  run_id uuid not null references runs(id),
  url text not null,
  canonical_url text not null,
  content_hash text not null,
  fetched_at timestamptz not null,
  status text not null
);

create table claims (
  id uuid primary key,
  run_id uuid not null references runs(id),
  text text not null,
  confidence numeric not null,
  published boolean not null default false
);

create table anchors (
  id uuid primary key,
  claim_id uuid not null references claims(id),
  source_id uuid not null references sources(id),
  kind text not null,
  locator jsonb not null,       -- span | bbox | time range | page
  quote text
);

create table skills (
  id text not null,
  version text not null,
  manifest jsonb not null,
  signature text not null,
  status text not null check (status in ('candidate','active','deprecated')),
  primary key (id, version)
);

create table approvals (
  id uuid primary key,
  run_id uuid not null references runs(id),
  action jsonb not null,
  params_hash text not null,
  decision text,
  expires_at timestamptz not null
);

create table usage (
  tenant_id uuid not null,
  run_id uuid not null,
  stage text not null,
  tokens_in int, tokens_out int,
  usd numeric not null,
  seconds numeric not null
);
```

Enable **RLS** on every tenant-scoped table (`tenant_id = current_setting('app.tenant')`).

### 5.2 Object store keys

```
raw/{content_hash}                 # fetched page
media/{content_hash}               # normalized image/video/audio
frames/{content_hash}/{ts_ms}.jpg
clips/{content_hash}/{start}-{end}.mp4
docs/{content_hash}/page-{n}.png
reports/{run_id}/report.pdf
```
Content-addressed, immutable, TTL by policy.

### 5.3 Event envelope

```json
{ "run_id": "…", "seq": 42, "type": "evidence.found",
  "ts": "2026-11-27T10:00:00Z",
  "payload": { "...": "…" },
  "schema_version": 1, "manifest_hash": "sha256:…" }
```
Consumers ignore unknown fields; producers never mutate past events.

---

## 6. Interfaces

### 6.1 REST

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/query` | create a run; returns `run_id` |
| GET | `/v1/runs/{id}` | run status + answer projection |
| GET | `/v1/runs/{id}/events` | AG-UI SSE stream (resumable via `Last-Event-ID`) |
| POST | `/v1/runs/{id}/steer` | add focus/constraint within budget |
| POST | `/v1/runs/{id}/cancel` | stop and return partial |
| GET | `/v1/runs/{id}/export?format=md\|pdf` | export |
| POST | `/v1/approvals/{id}` | approve/deny an `ActionCard` |
| GET | `/v1/config` | effective config for the caller (redacted) |

### 6.2 AG-UI event mapping

| Internal event | AG-UI |
|---|---|
| `run.started` | `RUN_STARTED` |
| `plan.ready` | `CUSTOM{name:"plan"}` |
| `status.update` | `STATE_DELTA` |
| `source.found` | `CUSTOM{name:"source"}` |
| `evidence.found` | `CUSTOM{name:"evidence"}` |
| `answer.delta` | `TEXT_MESSAGE_CONTENT` |
| `answer.block` | `CUSTOM{name:"block"}` |
| `policy.decision` | `CUSTOM{name:"policy"}` |
| `approval.required` | `CUSTOM{name:"approval"}` + interrupt |
| `run.finished` | `RUN_FINISHED` |

### 6.3 Error taxonomy

| Code | HTTP | Retriable | User message |
|---|---|---|---|
| `INVALID_TASK` | 400 | no | "Check the request." |
| `POLICY_DENIED` | 403 | no | "This action is not permitted." |
| `CHALLENGE_WALL` | 200* | yes | "Source blocked automated access." |
| `RATE_LIMITED` | 429 | yes | "Too many requests; retry shortly." |
| `UPSTREAM_TIMEOUT` | 504 | yes | "Source took too long." |
| `SCHEMA_DRIFT` | 200* | yes | "Page format changed; re-extracting." |
| `BUDGET_EXHAUSTED` | 200* | no | "Answer is partial: budget reached." |
| `ABSTAINED` | 200* | no | "Not enough evidence to answer." |
| `CHALLENGE_UNRESOLVED` | 200* | no | "Source requires human verification; it was excluded." |
| `ACCESS_DENIED_POLICY` | 403 | no | "This domain is not permitted." |

\* delivered as a labelled partial answer, not a failed request.

---

## 7. Core algorithms

### 7.1 SDB — every model proposal becomes one of four outcomes

```python
def cross_sdb(proposal: Proposal, ctx: Context) -> Outcome:
    typed = validate_schema(proposal)                  # proposer
    if not typed: return Reject("schema_invalid")
    if not identity_pinned(typed.tool): return Reject("unknown_tool")
    if not authorized(typed, ctx.tenant): return Reject("policy_denied")
    if not policy_allows(typed, ctx): return Reject("policy_denied")
    if not fresh_preconditions(typed, ctx): return Reject("stale_state")
    result = execute_once(typed, idempotency_key=hash(typed))   # commit
    audit(bytes_hash(result.request))
    return Accept(result)
```

`Reject` carries a machine code plus a human-readable reason; the actor receives it as a tool result and must adapt.

### 7.2 Observation compiler

```
full DOM / a11y tree / screenshot
  → strip chrome, ads, nav, cookie banners
  → rank blocks by relevance to the current sub-question
  → compress to Typed Spatial Markdown (type, label, role, bbox, state)
  → emit ≤ max_signal_tokens with byte spans
  → attach a structural fingerprint for pre-commit revalidation
```

The actor never sees raw HTML. Re-expansion is available only to the verifier, on demand.

### 7.3 Policy engine

```python
MODES = ["direct", "verify", "sandbox", "clarify", "approve", "abstain"]

def decide(action: Action, risk: Risk, cfg: PolicyConfig) -> str:
    for rule in cfg.rules:                     # top-down, first match
        if rule.match.evaluate(action, risk):
            return rule.mode
    return cfg.default

# Risk carries: calibrated_failure_p, reversible, consequence,
# ambiguity, evidence_freshness, tenant_scope.
```

Determinism: the same `(action, risk, config, manifest_hash)` must yield the same mode. The matched rule id is recorded in the event log.

### 7.4 Budget manager

```
run_budget = min(tenant_remaining, config.run, request.override)
stage_budget = split(run_budget, weights)
spend(stage, actual) -> remaining; if remaining <= 0: raise BudgetExhausted
```
Budget exhaustion is **not** an error to the user; it produces a labelled partial answer with coverage.

### 7.5 Search harness (two-tier)

```
queries = planner.sub_questions
passages = wigolo.search(queries, depth=…)        # long passages
observations = [compress(p, max_tokens) for p in top_k(passages)]
evidence = pin_spans(observations)                 # short, citable
re-expand(claim) only when the verifier needs more context
```
Broad queries are fanned out ≤ `max_parallel_queries`; each engine's failures are recorded, not retried blindly.

**Search routing:** `/v1/search` is always called with an explicit `country` (default from `WIS_SEARCH_COUNTRY`, e.g. `in`) and `exclude_domains` from the safety blocklist. Bing HTML with `mkt=en-US` returns poisoned results from some networks; `country=in` renders correct results. `/v1/research` has no `country` parameter, so the DKG path orchestrates `search → fetch` itself instead of using the all-in-one research call.

### 7.5b Dynamic Knowledge Graph (DKG) stage

```
docs    = wigolo.fetch(urls)                      # verbatim markdown + metadata
docs    = safety_gate(docs)                        # Guardrails AI + domain blocklist
graph   = LightRAG.insert(docs)                    # entities, relations, claims (LLM extraction)
context = LightRAG.query(question, mode="mix")     # local + global + neighbor/path retrieval
answer  = synthesize(question, context, evidence)  # every claim anchored to source_span
```

- **Engine:** LightRAG `lightrag-hku` (MIT), adopted per ADR 015. Embedded storage; incremental insert; local/global/hybrid/mix retrieval.
- **Dynamic:** graph is built per run from the current evidence set and can be persisted incrementally for follow-up queries.
- **Provenance invariant:** every graph node/edge retains `url`, `source_span`, and `citation_id` from wigolo; a claim with no resolvable anchor is dropped by the verifier (§7.6).
- **Answer shape:** what/why/when/how/example are derived from graph structure (definitions, `is_a`, `part_of`, `used_for`, `alternative_to`, `has_example`), not from a flat summary.
- **Fallback:** if graph extraction fails or yields no entities, fall back to wigolo brief/highlights and mark the run `degraded: dkg_unavailable`.

### 7.5d Self-evolving query loop (graph-guided recursion)

A single-pass "search 5 URLs → summarize" is insufficient for depth. Research is an expanding tree:

```
frontier = decompose(question)                       # seed facets
while budget and not saturated:
    results   = wigolo.search(frontier, country, exclude_domains)
    docs      = wigolo.fetch(results)
    docs      = safety_gate(docs)
    LightRAG.insert(docs)                             # grow the graph
    gaps      = graph.gaps(frontier)                  # missing properties/relations
    frontier  = expand(gaps)                          # e.g. treatments, qualifications, examples
    stop when: no new entities/claims | confidence met | budget exhausted
answer = synthesize(question, LightRAG.query(mode="mix"), evidence)
```

- **Drivers:** the DKG is the source of the next questions — missing node properties (`definition`, `causes`, `treatments`, `qualifications`, `examples`, `comparisons`) and weakly-connected entities become new sub-queries.
- **Bounds:** max depth, max breadth, max queries, token/time budget (per run) — no unbounded crawling.
- **Saturation:** stop when a round adds fewer than `min_new_claims` claims or graph coverage stops increasing.
- **Provenance:** every new claim inherits `url` + `source_span`; duplicates are merged, contradictions flagged.
- **Engine:** candidate frameworks evaluated — GPT-Researcher Deep Research (Apache-2.0, tree-like depth/breadth), LangChain Local Deep Researcher (MIT, IterDRAG loop), DeerFlow (MIT, long-horizon), STORM (MIT, perspective questions). Decision recorded as ADR 017.

### 7.5c Safety gate (intent screening + Guardrails AI + site blocklist)

- **Pre-query:** the default DeepSeek model classifies request intent (`allowed`, `sexual_explicit`, `illegal`, `harmful`, `private_data`) before any search. Disallowed requests are refused at stage one and recorded as `blocked_by_intent`; an unavailable classifier degrades to `intent_unavailable` and the remaining gates still apply.
- **Pre-fetch:** adult/illegal domains are passed to wigolo as `exclude_domains` (hard filter) and checked against the local blocklist.
- **Post-fetch:** Guardrails AI `nsfw_text` (Apache-2.0) scans fetched content before it reaches the graph or synthesis; failures are dropped and recorded as `blocked_by_safety`.
- **Synthesis:** the answer validator rejects unsafe content and citations to blocked domains.
- **Config:** `WIS_INTENT_ENABLED`, `WIS_BLOCKLIST_PATH`, `WIS_GUARDRAILS_ENABLED`, `WIS_GUARDRAILS_VALIDATORS`.

### 7.6 Verifier

Gates in order; the first failure routes to a bounded revision (≤ `max_critic_rounds`):

1. schema of the answer,
2. every claim has ≥1 anchor,
3. anchor offsets resolve inside the source,
4. no unresolved contradiction,
5. freshness within the requested window,
6. ≥ `consensus_domains` for consensus claims,
7. confidence ≥ `abstain_below_confidence`, else abstain,
8. report matches recorded state (fidelity).

### 7.7 Memory selection

Memories are stored with provenance and features; selection scores **predicted utility for the next action**, not semantic similarity. A memory that does not change the action is not injected. Append-only; compaction is a derived projection, never a destructive rewrite.

### 7.8 Skill lifecycle

```
candidate → eval on held-out tasks → human review → sign → active
active → drift detected → deprecated
```
Skills are invoked one at a time with typed I/O. No skill is composed in a single prompt.

### 7.9 Autonomy controller

```python
LEVELS = ["A0","A1","A2","A3","A4","A5"]

def may_act(action, task, tenant) -> Decision:
    level = tenant.autonomy_level          # A5 target; v1 ships A4 (write path disabled)
    if level == "A0": return Deny("assist_only")
    if action.kind == "read":
        return Allow if level >= "A4" else RequireApproval
    # writes
    if level < "A3": return RequireApproval
    if action.reversible and within_standing_authority(action, tenant):
        return Allow
    if level == "A5" and standing_authority_covers(action, tenant):
        return Allow
    return RequireApproval
```

`standing_authority` is a signed policy: verbs, domains, spend ceiling, reversibility class, expiry. The model cannot grant it.

### 7.10 Access ladder

```python
def acquire(url, policy) -> AccessResult:
    if policy.domain_policy(url) == "denied": return Denied(label="policy")
    if policy.has_api(url): return fetch_api(url)          # always first
    for strategy in ["http", "egress_pool", "stealth_http", "browser", "new_profile"]:
        r = attempt(url, strategy)
        if r.ok: return r
        if r.is_hard_deny: return Denied(label=r.challenge_type)
    if settings.solver_enabled:
        r = solver.resolve(url)                             # off by default
        if r.ok: return r
    return NeedsHuman(url, challenge_type=last.challenge_type)
```

Every attempt writes `access_outcome{strategy, challenge_type, latency, domain_policy}`. The ladder never retries a `denied` domain and never targets paywalls.

### 7.11 Self-healing

A failed extraction or selector emits a **repair candidate**. The candidate is validated on held-out pages, scored, signed, and promoted through the skill registry. Live runs never receive an unreviewed patch. Drift is measured per domain; a degraded skill is demoted automatically.

---

## 8. LLM integration

### 8.1 Endpoint and gateway

| Setting | Value |
|---|---|
| Protocol | OpenAI-compatible |
| Gateway | Bifrost (`http://bifrost:8080`) |
| Default model | `deeprelay/deepseek-v4.1-flash` |
| Roles | router, planner, synthesizer, extractor, verifier — **all** the same model by default |
| Temperature | 0.0 for router/extractor/verifier; 0.2 for planner/synthesizer |
| Outputs | JSON-schema constrained (Pydantic → JSON Schema) |
| Fallback | `deeprelay_secondary` if configured; otherwise fail closed |
| Timeouts | connect 5 s, read 60 s, total 90 s |
| Retries | ≤ 2, exponential backoff + jitter, only on 429/5xx/timeout |

Environment:

```bash
DEEPRELAY_BASE_URL=https://…        # OpenAI-compatible
DEEPRELAY_API_KEY=…                 # from OpenBao
WIS_DEFAULT_MODEL=deeprelay/deepseek-v4.1-flash
BIFROST_URL=http://bifrost:8080
```

### 8.2 Prompt assembly

- Stable prefix: system + tool schemas + skill headers (cache-aligned).
- Volatile middle: compiled observations and anchors.
- No handler concatenates prompts; `ContextBuilder` is the only writer.
- Token counts are recorded per call; cost uses a configurable price table because vendor pricing can change.

### 8.3 Structured output discipline

Every LLM call returns a typed object or a typed failure. Free-text is allowed only for the final narrative, and even then claims are extracted and re-anchored before publication.

---

## 9. Configuration

Precedence: `defaults.yaml → env/{env}.yaml → tenant.yaml → run override (allowlisted)`.
All layers validate against the same JSON Schema. Effective config is written to the run event log.

```yaml
models:
  gateway: http://bifrost:8080
  default: deeprelay/deepseek-v4.1-flash
  roles: { router: default, planner: default, synthesizer: default,
           extractor: default, verifier: default }

budgets:
  run:    { steps: 24, tokens: 120000, seconds: 180, usd: 0.15 }
  stage:  { observe: 4000, evidence: 20000, synthesize: 16000 }
  tenant: { daily_usd: 50, concurrent_runs: 20 }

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
    - { match: { confidence_lt: 0.7 },                   mode: clarify }
    - { match: { evidence_stale: true },                 mode: verify }

autonomy:
  target_level: A5            # roadmap: fully autonomous writes
  effective_level: A4         # v1: write path disabled
  standing_authority: null    # signed policy required before A5 writes

access:
  ladder: [api, http, stealth_http, browser, new_profile]
  max_strategy_attempts: 4
  solver: { enabled: false, provider: null }
  human_takeover: true
  domain_policies:
    - { pattern: "*.example.com", policy: allowed }
    - { pattern: "*.denied.example", policy: denied }
```

**No magic numbers:** numeric thresholds live only in `config/`; CI rejects literals in `domain/` and `application/`.

---

## 10. Security design

| Control | Implementation |
|---|---|
| Untrusted content | dual-channel handling; page text, OCR, and captions are data, never instructions |
| Injection detection | `llm-guard` + in-house rules; high-risk content is quarantined |
| PII | `Presidio` masking before model calls; raw values never enter prompts |
| Tool identity | pinned `(server, tool, schema_hash, version)`; description diff alarm |
| Single parse | canonical JSON once; guard and executor receive the same object; hash executed bytes |
| Approval binding | `ActionCard` rebuilt from ground truth; `params_hash`; TTL; single use |
| Authorization | closure over reachable sources; deny reachable-but-unauthorized |
| SSRF | allowlist, DNS pinning, block private ranges |
| Media | re-encode, strip EXIF, cap size/duration, sanitise SVG |
| Secrets | OpenBao; no secrets in env files or logs |
| Tenancy | Postgres RLS + `tenant_id` in every query |
| Egress | default deny; allowlist per service |
| Access governance | domain policy registry; denied = hard stop; official APIs first |
| Challenge handling | classify and record; solver off by default; human takeover default; no CAPTCHA farms or paywall bypass |

### Lawful-use boundary

WIS runs only on sources the operator is authorized to access. Not implemented: unrestricted/anonymous dark-web access, anonymity evasion, CAPTCHA farms, credential sharing, paywall circumvention, or interaction with illegal marketplaces. Tor is not used for evasion. Any `.onion` threat-intelligence work requires a separately approved, legal-reviewed scope with audit and a kill switch.

---

## 11. Reliability

**Error taxonomy** is typed and mapped to retry policy. **Circuit breakers** per engine, per domain, and per model provider. **Degradation ladder:** full → no-browser → cache-only → answer-with-gaps → abstain, always labelled.

**Silent-failure detectors:** success-without-evidence, repeated action, empty-but-successful tool output, cost anomaly, coverage drop.

**SLOs:** p95 ≤ 25 s; availability 99.5%; evidence precision ≥ 95%; zero unsupported claims; $/query within budget.

---

## 12. Performance and capacity

**Little's law:** `concurrency = arrival_rate × service_time`.
At 30 runs/min × 90 s = 45 concurrent runs; ~25% need a browser → 12 browser slots → 18 with 1.5× headroom.

**Latency budget (p50):** queue 0.1 s · route 0.15 s · plan 2 s · acquire 3 s · observe 1.5 s · evidence 0.5 s · first token 1.5 s · verify 1 s.

**Caches:** HTTP (ETag), retrieval (query+bucket), prompt prefix (manifest hash), media (content hash), answer (query+evidence hash).

**Backpressure:** per-tenant concurrency, bounded queues, 429 with `Retry-After`, global cost governor.

---

## 13. Observability

- One trace per run; one span per stage; anchors and policy decisions attached.
- Attributes: `run_id`, `tenant_id`, `manifest_hash`, `stage`, `tokens`, `usd`, `degraded`.
- Metrics: SLOs + cache hit rate + policy-mode distribution + block rate + human override.
- Logs: structured JSON; no PII, no secrets.
- Replay: fold `run_events` under the pinned manifest; divergence is a defect.

---

## 14. Testing

| Layer | What |
|---|---|
| Unit | domain invariants, policy engine, budget algebra |
| Contract | Pydantic ↔ JSON Schema ↔ TS/Zod |
| Integration | real wigolo, Postgres, object store, Valkey |
| Replay | recorded traces reproduce decisions |
| Eval | 200-task golden set; evidence precision; RDC/VAF/GDS/MOP |
| Security | injection, VPI, SSRF, tool smuggling, approval hijack |
| Access | ladder strategy order, challenge classification, denied-domain hard stop, human takeover |
| Chaos | browser kill, proxy revoke, model throttle, cache corruption |
| E2E | Playwright: query → answer → evidence → export |

**Gates (CI):** unsupported claims = 0 · evidence precision ≥ 0.95 · security suite 100% · p95 and $/task within budget · contract diff clean · no high/critical static analysis.

---

## 15. Deployment

### Prototype (current PC, default)

`docker compose up --build` with exactly two services: `api`, `wigolo`. SQLite + `./data`. Direct model client. No proxy, no SearXNG, no observability stack, no Kubernetes. The P0 interface is the prebuilt FastAPI Swagger UI at `/docs`; the assistant-ui app is a later integration.

Measured host: Ryzen 9 5900X (12C/24T) · 62 GB RAM · **45 GB free disk (binding constraint)** · RTX 3080 driver inactive (unused). Target usage: 3–5 GB RAM, ≤ 8 GB disk, startup < 60 s. Bare-metal `make dev` (uvicorn + next dev + wigolo) is the fallback when disk is tight.

```bash
DEEPRELAY_BASE_URL=…
DEEPRELAY_API_KEY=…
WIS_DEFAULT_MODEL=deeprelay/deepseek-v4.1-flash
DATABASE_URL=sqlite:///./data/wis.db
DATA_DIR=./data
WIGOLO_URL=http://127.0.0.1:3333
WIGOLO_TOKEN=…
WIS_AUTONOMY_LEVEL=A4
```

### Production (later)

**Dev (compose):** `web api worker wigolo searxng bifrost postgres seaweedfs valkey langfuse keycloak openbao`.

**Prod (Kubernetes):** node pools for api, browser, media, and optional GPU; Temporal workers on task queues; PDBs; NetworkPolicies; egress gateway; Velero + Postgres PITR; RPO ≤ 15 min, RTO ≤ 1 h.

**Production env:**

```bash
DEEPRELAY_BASE_URL=…
DEEPRELAY_API_KEY=…          # injected from OpenBao
WIS_DEFAULT_MODEL=deeprelay/deepseek-v4.1-flash
DATABASE_URL=postgresql://…
S3_ENDPOINT=… S3_BUCKET=… S3_ACCESS_KEY=… S3_SECRET_KEY=…
VALKEY_URL=…
TEMPORAL_HOST=…
OIDC_ISSUER=… OIDC_CLIENT_ID=… OIDC_CLIENT_SECRET=…
WIS_AUTONOMY_LEVEL=A5        # requires signed standing authority
# Optional, disabled by default and NOT part of the OSS stack:
SOLVER_PROVIDER=            # empty = human takeover
SOLVER_API_KEY=             # from OpenBao
PROXY_POOL_URL=             # operator-supplied
LANGFUSE_HOST=… LANGFUSE_PUBLIC_KEY=… LANGFUSE_SECRET_KEY=…
```

---

## 16. Rollout

1. Shadow mode: run WIS alongside manual research; compare outputs, publish nothing.
2. Internal canary: 5% of users; watch evidence precision, cost, and p95.
3. Full internal: enable for all analysts.
4. Only then: evaluate write path and external distribution (AGPL/legal decision).

Rollback: manifests and configs are versioned; a rollback is a config/manifest pin, not a code revert.

---

## 17. Open technical questions

| # | Question | Needed by |
|---|---|---|
| T1 | Exact model endpoint limits and pricing | P0 |
| T2 | Local model profile (optional) and hardware | post-v1 |
| T3 | Markdown answer rendering and hidden metadata stripping | P2 |
| T4 | Actuation bake-off winner | P5 |
| T5 | Judge calibration drift cadence | P2 |
| T6 | Image/video anchor accuracy thresholds | P2 |

---

## 18. Definition of done

**Integration-first check recorded** (existing package used, or ADR justifies custom code) · unit + contract + integration + replay pass · eval delta non-negative · security suite 100% · p95 and $/task in budget · zero unsupported claims on the golden set · traces present · ADR updated for irreversible changes · no new high/critical static-analysis findings.

---

## Appendix A — EvidenceAnchor

```json
{
  "kind": "text | image | video | audio | pdf",
  "source_id": "uuid",
  "url": "https://…",
  "content_hash": "sha256:…",
  "quote": "verbatim text",
  "span": { "start": 1042, "end": 1305 },
  "bbox": [0.12, 0.34, 0.40, 0.10],
  "page": 3,
  "start_ms": 83000,
  "end_ms": 96500,
  "frame_key": "sha256:…",
  "confidence": 0.91
}
```

## Appendix B — ActionCard

```json
{
  "action_id": "act-42",
  "verb": "submit_form",
  "target": "https://…",
  "params": { "…": "…" },
  "params_hash": "sha256:…",
  "reversible": false,
  "consequence": "external_commit",
  "evidence": ["src-7"],
  "expires_at": "2026-11-27T10:05:00Z"
}
```

## Appendix C — RunEvent

```json
{
  "run_id": "uuid", "seq": 42, "type": "evidence.found",
  "schema_version": 1, "manifest_hash": "sha256:…",
  "ts": "2026-11-27T10:00:00Z",
  "payload": { "claim_id": "…", "anchor": { "…": "…" } }
}
```

## Appendix D — Repository layout

```
wis/
  apps/web/                 Next.js UI
  services/api/             FastAPI BFF
  services/orchestrator/    domain, application, ports, adapters, harness, config
  services/actuation/       browser-use / skyvern / agent-s workers
  services/media/           normalize → analyze → anchor
  packages/contracts/       schemas + generated TS/Py types
  evals/                    golden set, runners, gates
  infra/                    compose, k8s, opentofu
```

## Appendix E — Module rules

- `domain/` imports only standard library + domain types.
- `application/` imports domain + ports.
- `adapters/` imports external SDKs.
- One stage per file; functions < 50 lines; files < 800; nesting ≤ 4; frozen dataclasses; no magic numbers.

## Appendix F — StandingAuthority (A5)

```json
{
  "id": "sa-2026-11",
  "issued_by": "tenant-admin@example.com",
  "verbs": ["submit_form", "upload_file"],
  "domains": ["*.authorized-partner.example"],
  "max_usd_per_run": 0.50,
  "reversible_only": true,
  "expires_at": "2026-12-31T23:59:59Z",
  "revocation_key": "…",
  "signature": "…"
}
```

Validation order: signature → expiry → verb ∈ allowlist → domain policy → spend ceiling → reversibility. Any failure returns to the approval path; the model never mints or edits this object.
