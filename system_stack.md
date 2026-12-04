# WIS — Finalized Stack

| | |
|---|---|
| **Status** | Final v1.0 (post 3 iterations + license audit) |
| **Date** | 2026-11-27 |
| **Rule** | Pin exact versions in production. Upgrade on purpose, with eval deltas. |
| **Companions** | `system_design.md` (architecture), `system_research.md` (evidence) |

Versions below were read from npm/PyPI registries and GitHub `LICENSE` files on 2026-11-27. Where a licence could not be confirmed from the repository file, it is marked **(verify)** and must be confirmed before shipping.

---

## 0. Prototype profile (P0) — the default for now

**Goal: one machine, one command, no platform engineering.**

**Integration-first (mandatory):** every capability below is an existing package, SDK, or tested repo. Do not rebuild search, fetch, crawl, research, model clients, SSE, ORM, config, chat primitives, retries, or parsers. Custom code is limited to orchestration glue, contracts, evidence/verification, policy/SDB, and (later) the observation compiler and skill governance.

| Concern | Prototype (P0) | Production target (later) |
|---|---|---|
| Deployment | `docker compose` or `make dev` | Kubernetes |
| State | **SQLite** + local `./data` | Postgres + S3 |
| Orchestration | **in-process FastAPI `RunEngine`** (asyncio + DB checkpoints) | Temporal |
| Search/fetch | **wigolo** (single Node process) | wigolo + SearXNG pool |
| Search backend | wigolo direct engines + DuckDuckGo | SearXNG hybrid |
| Model access | **direct OpenAI-compatible client** to `deeprelay/deepseek-v4.1-flash` | Bifrost gateway |
| Auth | single user + optional API key | Keycloak + RBAC |
| Secrets | `.env` / OS keychain | OpenBao |
| Object storage | local filesystem | SeaweedFS/S3 |
| Cache/locks | in-process + SQLite | Valkey |
| Observability | structured JSON logs + local trace files | Langfuse + Jaeger + Prometheus + Perses |
| Frontend | Next.js + assistant-ui + ReactMarkdown + SSE | Markdown answers; separate action controls |
| Media | PDF + text only (pdfplumber); ffmpeg optional | full image/video/audio |
| Proxy | **none** (direct egress) | Envoy + optional provider |
| Multi-tenancy | no | Postgres RLS |
| Eval | pytest + 50-task golden set | 200-task + WebArena/HUD |

**Footprint (measured on the current PC):**

| Resource | Available | Prototype budget |
|---|---|---|
| CPU | Ryzen 9 5900X, 12C/24T | 2–4 cores |
| RAM | 62 GB (55 GB available) | 3–5 GB total |
| Disk | **45 GB free (90% used) — the real constraint** | ≤ 8 GB; keep ≥ 10 GB free |
| GPU | RTX 3080, **driver inactive** | not used; no local weights |
| Docker | 29.7.2 + Compose v5.4.0 | available |
| Node / Python / uv | 22.23.2 / 3.12.13 / 0.12.1 | compatible |

**Services in compose:** `api`, `wigolo`. UI for P0 is the prebuilt **FastAPI Swagger UI** at `/docs`; the assistant-ui web app is a later integration, not custom code.

**Disk hygiene:** Docker images (~5 GB) + wigolo browser/models (~1.5 GB) + Chromium (~0.5 GB) + `./data` (capped TTL). Use `docker system prune` and a 7-day artifact TTL. If disk drops below 10 GB, run bare-metal (`make dev`) instead of compose to avoid duplicate images.

**Not on this machine:** local LLM weights, GPU inference, Kubernetes, Langfuse/Jaeger/Prometheus, SearXNG by default, video/audio processing.

```bash
cp .env.example .env        # DEEPRELAY_BASE_URL, DEEPRELAY_API_KEY, WIGOLO_TOKEN
docker compose up --build   # or: make dev
```

**Upgrade path (no rewrite):** SQLite→Postgres, in-process→Temporal, direct model→Bifrost, local files→S3, single-user→Keycloak. Each swap sits behind an existing port.

---

## 1. Stack at a glance

| Plane | Core |
|---|---|
| **Interface** | Next.js 16 · React 19 · assistant-ui · ReactMarkdown |
| **API** | FastAPI · Pydantic · sse-starlette |
| **Orchestration** | Temporal (durable workflows) · pure Python domain |
| **Acquisition** | wigolo 0.3.4 · SearXNG · DuckDuckGo |
| **Actuation** | Browser-Use 1.0.9 · Skyvern · Agent-S/CUGA (bake-off) · Steel |
| **Media** | ffmpeg · faster-whisper · pdfplumber/pypdf · Tesseract · Docling |
| **Models** | Ollama · vLLM/SGLang · Bifrost gateway · open-weight models |
| **Data** | Postgres 16 · S3-compatible object store · Valkey |
| **Security** | Keycloak · OpenBao · gVisor/nsjail · llm-guard · Presidio |
| **Hardened access** | Camoufox · patchright · curl_cffi · Steel · botasaurus · SeleniumBase UC · Envoy egress |
| **Ops** | Langfuse · OpenTelemetry · Prometheus · Perses |
| **Eval** | HUD · WebArena-Pro · Bananalyzer · own golden set |

---

## 2. Frontend

| Component | Pick | Version | License |
|---|---|---|---|
| Framework | Next.js | 16.4.6 | MIT |
| UI runtime | React | 19.3.1 | MIT |
| Language | TypeScript | current | Apache-2.0 |
| Styling | Tailwind CSS | 4.3.5 | MIT |
| Primitives | Radix UI / shadcn | current | MIT |
| Chat primitives | assistant-ui (`@assistant-ui/react`) | 0.15.38 | MIT |
| Event protocol | AG-UI (`@ag-ui/core`) | 1.0.5 | MIT |
| Answer rendering | ReactMarkdown + remark-gfm | current | MIT |
| Workflow controls | WIS action cards and secure-input components | in repo | internal |
| Sanitisation | rehype-sanitize | 6.0.0 | MIT |
| Code rendering | shiki | 4.6.0 | MIT |
| Server state | TanStack Query | 5.108.4 | MIT |
| Client state | Zustand | 5.1.0 | MIT |
| Validation | Zod | 4.6.7 | MIT |
| Images | next/image · blurhash · yet-another-react-lightbox | 2.0.5 / 3.33.1 | MIT |
| Video | hls.js (or shaka-player) | 1.7.4 / 5.3.6 | Apache-2.0 |
| Audio | wavesurfer.js | 8.1.1 | BSD-3 |
| PDF | pdfjs-dist | 6.5.438 | Apache-2.0 |
| Motion / command / toasts | motion · cmdk · sonner | 14.14.0 / 1.1.1 / 2.0.8 | MIT |
| Forms | react-hook-form · @hookform/resolvers | 7.92.0 / 7.0.9 | MIT |
| Accessibility tests | @axe-core/playwright | 4.14.1 | MPL-2.0 |
| i18n (optional) | next-intl | 4.16.2 | MIT |
| E2E | Playwright | 1.65.2 | Apache-2.0 |

**Rules**
- Assistant answers render as plain Markdown text.
- Workflow action approval, secure input, and browser takeover remain separate task controls.
- The UI does not render model-selected component trees, charts, maps, or report tabs.

---

## 3. Backend

| Component | Pick | Version | License |
|---|---|---|---|
| Runtime | Python | 3.12/3.13 | PSF |
| API | FastAPI | 0.165.0 | MIT |
| Contracts | Pydantic | 2.14.4 | MIT |
| Streaming | sse-starlette | 3.7.1 | BSD-3 |
| HTTP client | httpx (internal / transitive) | 0.29.0 | BSD-3 |
| Durable workflows | Temporal Python SDK | current | MIT |
| ORM / migrations | SQLAlchemy · Alembic | 2.1.9 / 1.20.1 | MIT |
| Acquisition | **wigolo** | 0.3.4 | **AGPL-3.0-only** |
| Search | **SearXNG** | current | **AGPL-3.0** |
| Search fallback | DuckDuckGo adapter (inside wigolo) | — | — |
| Exploration agent | Browser-Use | 1.0.9 | MIT |
| Write / RPA | **Skyvern** | 1.0.32+ | **AGPL-3.0** |
| Actuation alternates | Agent-S · CUGA | current | Apache-2.0 |
| Session substrate | Steel Browser | current | Apache-2.0 |
| Fallback crawler | Crawl4AI | current | Apache-2.0 |
| Stealth | invisible-playwright · curl_cffi | current | (verify) / MIT |
| Model gateway | **Bifrost** (default) · LiteLLM core (alternative) | current / 1.111.0 | Apache-2.0 / MIT core |
| Local models | Ollama | current | MIT |
| GPU serving | vLLM · SGLang | current | Apache-2.0 |
| Document parsing | Docling (or MarkItDown) | 2.154.0 / 0.1.9 | MIT |
| ASR | faster-whisper | 1.2.1 | MIT |
| PDF text/layout | **pdfplumber · pypdf** (default) · PyMuPDF (optional) | 0.11.11 / 7.2.0 / 2.2 | MIT / BSD-3 / AGPL-3.0 |
| OCR | Tesseract | 0.3.13 (wrapper) | Apache-2.0 |
| Media | ffmpeg | current | LGPL/GPL (build-dependent) |
| Video download | yt-dlp | 2026.11.23 | Unlicense |
| Images | Pillow | 13.0.0 | HPND |
| Report render | WeasyPrint · python-docx · python-pptx | 70.0 / 1.2.0 / 1.0.2 | BSD-3 / MIT / MIT |

> `PyMuPDF` is AGPL-3.0 and is **not** in the default path. `pdfplumber` (MIT) / `pypdf` (BSD-3) handle text and layout; `pdfjs-dist` renders pages server-side. PyMuPDF is opt-in only for teams that have cleared AGPL.

---

## 4. Data

| Component | Pick | Version | License |
|---|---|---|---|
| Primary DB | PostgreSQL | 16 | PostgreSQL |
| Object store | **SeaweedFS** (recommended) or MinIO | current | Apache-2.0 / **MinIO = AGPL-3.0** |
| Cache / rate limits | **Valkey** (recommended) or Redis | current | BSD-3 / **Redis = source-available, version-dependent** |
| Full-text search | Postgres FTS + `pg_trgm` | built-in | PostgreSQL |
| Optional vectors | pgvector (not used as source of truth) | 0.5.1 | PostgreSQL |
| Analytics (Langfuse backing) | ClickHouse | current | Apache-2.0 |

**Ownership:** Postgres = system of record · object store = blobs · Valkey = ephemeral · wigolo SQLite = rebuildable per-node cache only.

---

## 5. Security and identity

| Component | Pick | License |
|---|---|---|
| Identity / SSO / RBAC | Keycloak | Apache-2.0 (verify file) |
| Secrets | OpenBao (or SOPS + age + KMS) | MPL-2.0 (verify file) |
| Sandbox for code skills | gVisor or nsjail | Apache-2.0 |
| Content sanitisation | **llm-guard** (MIT) + **Presidio** (MIT) + own sanitizer | MIT |
| Removed | ~~Agent Browser Shield~~ | PolyForm Shield — **not open source** |
| Media hardening | ffmpeg re-encode, EXIF strip, SVG sanitise | — |
| Supply chain | SBOM (Syft) + signing (cosign) + dependency lock | Apache-2.0 |

---

## 5b. Hardened access and challenge handling

The access ladder is an **authorized-access** layer, not a circumvention toolkit. It attempts stealth and session strategies on permitted domains, then escalates to a solver interface (off by default) or a human. Denied domains are never retried.

| Component | Role | Version | License |
|---|---|---|---|
| **Camoufox** | stealth Firefox build | current | MPL-2.0 |
| **patchright** | stealth Playwright patch | 1.64.4 | Apache-2.0 |
| **curl_cffi** | TLS/HTTP2 fingerprint impersonation | current | MIT |
| **Steel** | session/profile management + live view | current | Apache-2.0 |
| **botasaurus** | browser automation framework | 4.0.97 | MIT |
| **SeleniumBase UC** | undetected mode (optional) | 4.59.1 | MIT |
| nodriver (optional) | CDP automation | 0.50.99 | AGPL-3.0 |
| proxy abstraction | **Envoy** egress gateway + **OpenTofu**-managed cloud IP pool | current | Apache-2.0 / MPL-2.0 |
| solver interface | pluggable provider **off by default**; not OSS | — | operator-supplied |
| human takeover | live session + replay | — | in-house |

**Rules**
- Strategy order: official API → plain HTTP → stealth HTTP (TLS impersonation) → browser → new profile/session → solver (if enabled) → human → labelled failure.
- Every attempt records `access_outcome`, `challenge_type`, `strategy_used`, `domain_policy`.
- `domain_policy ∈ {allowed, api_only, rate_limited, denied}`; `denied` is a hard stop.
- Solver providers and residential proxies are **not open source** and are excluded from the OSS claim. Default configuration uses none.
- No CAPTCHA farms, no credential sharing, no paywall circumvention.

**Fully open-source footprint:** Camoufox, patchright, curl_cffi, Steel, botasaurus, SeleniumBase are all OSS. The only non-OSS pieces are the optional solver/proxy providers, which ship disabled.

---

## 5c. Proxy and egress stack (researched)

Scrapoxy is **discontinued** (verified in its README), so it is not used. The replacement is a tiered egress design.

| Tier | Mechanism | OSS | Default |
|---|---|---|---|
| 0 | Direct egress | — | **on** |
| 1 | Self-hosted egress pool: **Envoy** (Apache-2.0) + **OpenTofu** (MPL-2.0) provisioning cloud VMs/NAT + health checks | yes | optional |
| 2 | Residential gateway: Bright Data / Oxylabs / Decodo / IPRoyal / Webshare (HTTP proxy endpoint) | **no (paid)** | off |
| 3 | Mobile gateway: Bright Data / Oxylabs | **no (paid)** | off, rare |
| — | Human takeover for unresolved challenges | in-house | on |

**IP reputation ordering:** datacenter < ISP < residential < mobile. Datacenter IPs are cheap but widely flagged; residential is the only reliable tier for hostile sites and is therefore optional and operator-supplied.

**Rules**
- Rotate at the **session** level, sticky per domain, and keep the browser profile's geo/timezone coherent with the proxy.
- Health-check every egress; quarantine failing IPs automatically.
- Per-domain rate limits apply before rotation; rotation is not a licence to hammer a site.
- Free proxy lists are never used (untrusted, often malicious).
- Tor is not used for evasion. It is only permitted for legal-approved `.onion` research, separately scoped.
- Terraform is BUSL, so **OpenTofu** is the IaC choice.

---

## 6. Observability and evaluation

| Component | Pick | License |
|---|---|---|
| Tracing | OpenTelemetry SDK + Collector | Apache-2.0 |
| Trace backend | **Jaeger** | Apache-2.0 |
| LLM observability | Langfuse (OSS features only; no `ee/`) | MIT |
| Metrics | Prometheus | Apache-2.0 |
| Dashboards | **Perses** | Apache-2.0 |
| Logs | Loki (optional; AGPL is OSI-open-source) | AGPL-3.0 |
| Evals | HUD (MIT) · WebArena (Apache-2.0) · Bananalyzer (MIT) · own harness | OSS |
| Self-improvement | altk-evolve algorithm (vendored) | Apache-2.0 |

---

## 7. Interfaces and contracts

| Interface | Direction | Contract |
|---|---|---|
| `POST /v1/query` | web → api | `TaskSpec` |
| `GET /v1/runs/{id}/events` | web ← api | AG-UI 1.0 SSE |
| `POST /v1/approvals/{id}` | web → api | `ActionCard` + `params_hash` |
| Search / fetch / crawl | orchestrator → wigolo | REST `/v1/{tool}` |
| CDP sessions | actuation → Steel/Browser-Use | CDP |
| Model calls | orchestrator → Bifrost | OpenAI-compatible |
| Tool definitions | any MCP client | MCP |

Single source of truth: `packages/contracts/*.schema.json` generated from Pydantic, then TypeScript + Zod. CI blocks drift.

---

## 8. Deployment topology

| Env | Shape |
|---|---|
| dev | one `docker compose`: web, api, worker, wigolo, searxng, ollama, postgres, seaweedfs, valkey, langfuse, keycloak, openbao |
| staging | k8s, 1 replica each, synthetic traffic, full eval suite |
| prod | k8s node pools — **api** (HPA on RPS), **browser** (memory, NetworkPolicy, no cloud creds), **media** (no egress), **gpu** (vLLM); Temporal workers scale on queue depth; PDB; Velero; egress gateway |

Runtime split: Node ≥ 22 for web + wigolo sidecar; Python 3.12+ for api/orchestrator. Separate containers, separate base images.

---

## 9. License matrix (the one to read twice)

| Tier | Components | Consequence |
|---|---|---|
| Permissive | Next, React, assistant-ui, ReactMarkdown, Browser-Use, Agent-S, CUGA, Steel, Crawl4AI, FastAPI, Temporal, Bifrost, llm-guard, Presidio, pdfplumber, pypdf, Langfuse (non-ee), Docling, WeasyPrint, HUD, Bananalyzer, WebArena, invisible-playwright | ship freely |
| **AGPL-3.0** | **wigolo, Skyvern, SearXNG** (optional: PyMuPDF, Loki) | network-use obligations; internal OK; product needs legal review or commercial licence |
| Source-available | Redis (version-dependent), Vault (BUSL → OpenBao), **Agent Browser Shield (PolyForm Shield)** | **not open source — removed** |
| Canonical OSS (confirm file) | Keycloak Apache-2.0, OpenBao MPL-2.0 | confirm before shipping |

**Non-OSS items eliminated from the stack:** Agent Browser Shield (PolyForm Shield) → llm-guard + Presidio; LiteLLM enterprise directory → Bifrost; MinIO (AGPL swap for convenience) → SeaweedFS; Redis (source-available) → Valkey; Grafana/Loki → Perses (+ optional Loki); PyMuPDF → pdfplumber/pypdf; OpenUI Gateway, Browser Use Cloud, Skyvern Cloud anti-bot → not used.

**Remaining AGPL surface: exactly three** — **wigolo, Skyvern, SearXNG** — all OSI-approved open source, all with a legal decision required for customer-facing distribution.

---

## 9b. Open-source compliance audit

| Requirement | Status |
|---|---|
| Every runtime dependency OSI-approved | ✅ after swaps above |
| No proprietary SDK required to run | ✅ (Bifrost replaces LiteLLM enterprise; Langfuse `ee/` unused) |
| No paid cloud service in default path | ✅ (no OpenUI Gateway, Browser Use Cloud, Firecrawl Cloud) |
| Open-weight models by default | ✅ (Qwen / Llama / DeepSeek / Mistral via vLLM/Ollama) — proprietary APIs are opt-in |
| Models included in the definition of "stack" | ⚠️ **decision D2** — open-weight only vs allow proprietary APIs |
| Proxy / CAPTCHA infrastructure | ⚠️ **decision D3** — no OSS residential proxy or CAPTCHA solver exists; default is labeled failure + human escalation |
| Trademark | ⚠️ wigolo name/mark is the maintainer's; do not rebrand |
| AGPL distribution posture | ⚠️ **decision D1** — accept, replace, or buy commercial licences |

---

## 10. Gap-closing additions (from the coverage audit)

| # | Gap | Pick | Status |
|---|---|---|---|
| 1 | Identity / RBAC | Keycloak | add |
| 2 | Secrets | OpenBao | add |
| 3 | Model gateway | Bifrost (Apache-2.0) | add |
| 4 | Structured documents | Docling | add |
| 5 | Report rendering | WeasyPrint + python-docx/pptx | add |
| 6 | Cross-tenant artifact search | Postgres FTS + pg_trgm | build |
| 7 | Code-skill sandbox | gVisor/nsjail | add |
| 8 | Scheduling | Temporal Schedules + UI | build |
| 9 | Delivery | outbox → SMTP/SES, Slack, signed webhooks | build |
| 10 | Accessibility CI | @axe-core/playwright | add |
| 11 | Ops | GitHub Actions + OpenTofu + pgBackRest | add |

---

## 11. Bake-off plan (the only unresolved empirical choice)

**Actuation:** Browser-Use vs Agent-S vs CUGA. 50 tasks × 3 seeds, same model, same hardware. Measure supported success, $/task, p95, block rate, security pass. Route per page class, not one global winner.

**AGPL posture:** commercial licences vs replacements. Decide before public launch; it changes one row in every legal review.

---

## 12. SLO and budget targets

| Metric | Target |
|---|---|
| Answer p50 / p95 (8 sources) | ≤ 8 s / ≤ 25 s |
| Supported success (golden set) | ≥ 85% |
| Evidence precision | ≥ 95% |
| Unsupported claims | 0 |
| Availability | 99.5% monthly |
| Cost / task median / p95 | ≤ $0.05 / ≤ $0.15 |
| Security suite | 100% or documented exception |
| Pages served without browser | 70–85% |

---

## 13. Upgrade and deprecation policy

- Exact pins in lockfiles; renovate-style PRs but **no auto-merge on core paths**.
- Model roles, never literal model names, in code.
- 30-day deprecation window for model/role changes.
- Harness, policy, and prompt changes are versioned artefacts; a version bump requires an eval delta.
- Every dependency upgrade runs the security suite and the golden set before merge.

---

## 14. Excluded, and why

| Excluded | Reason |
|---|---|
| Vector RAG as source of truth | evidence-first store is more accurate and auditable |
| Multi-agent swarm | fragility evidence; single agent + bounded fan-out |
| Fine-tuning / world models | no measured benefit for this scope |
| Own proxy network / CAPTCHA solving | paid or legally fraught; use budget + human escalation |
| Firecrawl / Stagehand / Browserbase | AGPL/TS or paid when wigolo + Browser-Use cover it |
| Chroma/Weaviate/pgvector-as-memory | memory is decision-utility, not similarity |
| Celery/RabbitMQ for orchestration | Temporal gives durability + replay |

---

## 15. Decision log

| # | Decision | Date | Reversible? |
|---|---|---|---|
| S1 | wigolo as acquisition layer | 2026-11-27 | yes (Crawl4AI fallback) |
| S2 | OpenUI for presentation, A2UI for approvals | 2026-11-27 | superseded |
| S3 | assistant-ui + custom AG-UI runtime | 2026-11-27 | yes (CopilotKit) |
| S4 | Postgres as system of record | 2026-11-27 | no (cheap) |
| S5 | Temporal for durability | 2026-11-27 | yes |
| S6 | SeaweedFS + Valkey + Perses + Jaeger to cut AGPL | 2026-11-27 | yes |
| S7 | Actuation winner pending bake-off | 2026-11-27 | yes |
| S8 | Plain Markdown answers; action controls remain separate | 2026-12-03 | yes (replaces S2 in the prototype) |
| S8 | Internal-first; product later | 2026-11-27 | yes |
| S9 | AGPL accepted for internal use; revisit before commercial distribution | 2026-11-27 | yes |
| S10 | Default model `deeprelay/deepseek-v4.1-flash` via OpenAI-compatible endpoint | 2026-11-27 | yes |
| S11 | **All LLM roles use `deeprelay/deepseek-v4.1-flash` by default**; local models are optional, not default | 2026-11-27 | yes |
| S12 | Software OSS only; external model APIs allowed | 2026-11-27 | yes |
| S13 | v1 effective A4; roadmap target A5 | 2026-11-27 | yes |
| S14 | v1 = read/research + cited report | 2026-11-27 | yes |
| S15 | Compliance deferred; design for configurability | 2026-11-27 | yes |
| S16 | Authorized access ladder; stealth OSS by default; solver providers off by default; human takeover for unresolved challenges | 2026-11-27 | yes |
| S17 | Denied domains are a hard stop; official APIs preferred | 2026-11-27 | yes |
| S18 | Proxy: Envoy + OpenTofu egress pool; optional paid provider off by default; Scrapoxy rejected (discontinued) | 2026-11-27 | yes |
| S19 | Lawful-use boundary: no dark-web unrestricted access, no anonymity evasion, no CAPTCHA farms | 2026-11-27 | no |
| S20 | Prototype profile: SQLite + in-process runner + wigolo + direct model client; heavy infra deferred | 2026-11-27 | yes |
| S21 | Integration-first: prefer existing SDKs/packages/repos; custom code only for differentiators and glue | 2026-11-27 | no |
| S22 | Full-potential configuration: every adopted tool runs at its strongest supported mode, not defaults | 2026-11-27 | no |
| S23 | DKG via **LightRAG** (`lightrag-hku`, MIT) for entity/relation/claim graphs with graph-guided retrieval | 2026-11-27 | yes (Graphiti/Kuzu) |
| S24 | Safety via **Guardrails AI** (`nsfw_text`) + domain blocklist passed to wigolo `exclude_domains` | 2026-11-27 | yes |
| S25 | Search always sends explicit `country`; DKG path orchestrates `search → fetch` instead of `/v1/research` | 2026-11-27 | yes |
| S26 | Self-evolving query loop via **GPT-Researcher Deep Research** (Apache-2.0), wigolo as retriever, LightRAG as graph | 2026-11-27 | yes (custom loop) |
