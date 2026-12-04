# WIS — Agent Instructions

## 0. Mandatory: Integration-First

**Do not create, invent, or build from scratch. Copy or import first.**

Before writing any code, search the internet: GitHub, PyPI, npm, official SDKs, vendor repos, maintained OSS projects. Prefer, in order: official SDK → maintained library → framework → tested OSS repo → thin adapter. Pin exact versions. Write custom code **only** for integration glue or the product differentiator; record why.

Never hand-roll: HTTP clients, ORMs/migrations, auth, SSE/WebSockets, retries, queues, parsers, chat UI primitives, model clients, search/crawl, observability.

If it already exists, wiring it is the task. Writing it is the bug. **Search first, then write glue.**

**Enforced by the global opencode plugin** `~/.config/opencode/plugins/integration-first.ts`: it injects this rule into every prompt and blocks code writes until the `precode_check` tool records the search decision. It also runs **pipseek** (`pip_search`) against PyPI, and a `.py` write is blocked until pipseek evidence exists.

## 0.1 Mandatory: Full-Potential Configuration

**A default install is a floor, not a solution.** For every framework/tool cloned or imported, implement it at its **highest optimal configuration** for the required functionality — not just defaults.

- Read the full capability surface (docs, config reference, advanced flags, plugin/hook system, source).
- Replace degraded/keyless/default fallbacks with the tool's strongest mode (LLM synthesis, multi-engine search, browser tier, rerankers, caching, concurrency).
- Tune timeouts, retries, budgets, limits, pooling, and provider/model choices deliberately.
- Verify at full capability against real data; measure quality, latency, and cost.
- Record non-default settings in the TDD/ADR and `.env.example`.
- Explore deeply: use the tool to its full potential before writing any glue.

## 0.2 Mandatory: No Test-First

**Never write tests before implementation.** Do not use TDD/test-first in this project (this overrides the global CLAUDE.md TDD rule).

- Implement the change first.
- Verify with real runs: live API calls, actual browser/web-search execution, and log/output inspection.
- Add or update tests only when explicitly requested, or to lock in a confirmed regression after the fix.
- Do not expand scope with test scaffolding while the user is asking for working behavior.

## 1. What is already integrated (do not rewrite)

| Capability | Existing component |
|---|---|
| Search / fetch / crawl / extract / research | **wigolo** Python SDK `wigolo==0.3.4` (client for `/v1/research`, `/v1/search`, `/v1/fetch`) |
| Dynamic knowledge graph | **LightRAG** `lightrag-hku` (entities/relations/claims, graph-guided retrieval) |
| Request screening | Default DeepSeek intent classifier (pre-query, fail-open with degraded flag) |
| Content safety / blocklist | **Guardrails AI** `guardrails-ai` + `nsfw_text`; domains passed to wigolo `exclude_domains` |
| Self-evolving / recursive research | **GPT-Researcher** `gpt-researcher==0.17.0` Deep Research (tree-like depth/breadth), wigolo as retriever |
| Model access | **OpenAI Python SDK** against `deeprelay/deepseek-v4.1-flash` |
| API + SSE | **FastAPI** + **sse-starlette** |
| Persistence | **SQLAlchemy** + SQLite |
| Config | **pydantic-settings** |
| UI | Next.js + React + assistant-ui + ReactMarkdown (plain response; workflow controls remain separate) |
| Web agents (later) | Browser-Use, Skyvern, Agent-S, CUGA |

## 2. Custom code allowed (differentiators)

- Orchestration glue mapping wigolo output to the WIS contract.
- Evidence/anchor verification gates.
- Policy/SDB enforcement and standing authority.
- Observation compiler (later).
- Skill registry governance (later).

## 3. Project map

- `system_design.md` — architecture
- `system_stack.md` — stack, licences, prototype profile
- `system_research.md` — research log
- `BRD.md` — business review + requirements
- `TDD.md` — technical design
- `services/api/` — FastAPI prototype (P0 UI is Swagger `/docs`)
- `apps/web/` — Next.js chat UI with plain Markdown answers and separate task-control surfaces
- `evals/` — golden set and acceptance gates

## 4. Prototype constraints

Current PC only: Ryzen 9 5900X, 62 GB RAM, **45 GB free disk** (binding), RTX 3080 driver inactive. No Kubernetes, no local model weights, no observability stack. Model calls go to deeprelay. Disk hygiene is mandatory.

## 5. Compliance

Authorized access only. No unrestricted dark-web access, anonymity evasion, CAPTCHA farms, credential sharing, or paywall circumvention.

## 6. Browser automation posture

- The browser-use agent is **write-capable**: the network guard allows `POST/PUT/PATCH/DELETE` to public origins in agent mode, and the navigation prompt permits form fills and submissions (including booking forms).
- Still enforced and **not** removable by configuration: SSRF/private-IP/loopback blocking, no credential/OTP/card/payment-data entry (human takeover), and no CAPTCHA/anti-bot or access-control bypass.
- Live third-party checkout still needs a dedicated external booking executor; until one exists, external booking requests return discovery results with a human-checkout handoff.
- Search and navigation are domain-agnostic: no domain allowlist or exclusion list is applied. Any public domain may be searched; private-network/SSRF checks still apply.
- Retrieval is parallel across providers, page fetches, extraction batches, and independent crawl seeds. Crawl depth is selected dynamically by the retrieval/coverage agents; **100 URLs per crawl run is a hard cap**.
- Source and media ranking uses observed published/modified timestamps to prefer fresh information for time-sensitive queries; undated primary sources are retained rather than discarded.
- PDF URLs are extracted through Wigolo's normal HTTP fetch (including the Infosys enterprise-AI PDF); browser-rendered retries must not replace successful HTTP extraction with an access-denied page.
