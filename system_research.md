# WIS — Research Log

| | |
|---|---|
| **Status** | Complete through 2026-11-27 |
| **Method** | arXiv API · GitHub API + raw `LICENSE` files · npm/PyPI registries · vendor documentation · Anthropic engineering posts |
| **Companion files** | `system_design.md`, `system_stack.md` |

> **Epistemic note.** Most 2026 citations are preprints, several only days old. They are treated as **design hypotheses**, not settled fact. Each one is either (a) an architectural constraint we adopted, or (b) an experiment listed in §7.

---

## 1. Research rounds

| Round | Question | Sources | Output |
|---|---|---|---|
| R0 | What must the system do? | user requirements | read + write + report, Python-first, free/OSS, no RAG |
| R1 | Which agent/web tools exist? | `steel-dev/awesome-web-agents`, GitHub metadata, wigolo | candidate stack |
| R2 | What changed in late 2026? | arXiv (Nov 2026, 8 queries) | harness, observation, memory, security shifts |
| R3 | What is deeper/non-obvious? | arXiv (12 more queries + 40 abstracts) | SDB, CASEL, conformal, tool trust, judge validity |
| R4 | How should users interact? | arXiv HCI + AG-UI/A2UI/OpenUI docs | chat/answer/evidence UI |
| R5 | Does the stack cover every layer? | capability inventory (44 items) | 11 gap-closing additions |
| R6 | Is the architecture sound? | reliability/system papers + 3 iterations | SDB primitive, RDC/VAF/GDS/MOP, skills-as-SE, capacity model |
| R7 | Are we rewriting anything that already exists? | GitHub/PyPI/npm audit of every layer | integration-first rule; custom code limited to glue/differentiators |
| R8 | How do we understand, not just summarize, the evidence? How do we keep junk out? | GitHub/PyPI audit of graph + safety tooling (LightRAG, Graphiti, GraphRAG, neo4j-graphrag, cognee, Kuzu, Guardrails AI) | **DKG stage via LightRAG**; **safety gate via Guardrails AI + blocklist**; search `country` routing |
| R9 | How do we go deeper than one search round, adaptively? | GitHub/PyPI audit of deep-research frameworks (GPT-Researcher, Local Deep Researcher, DeerFlow, STORM, MindSearch, Tongyi DeepResearch, Auto-Deep-Research) | **self-evolving query loop** driven by DKG gaps; engine selection pending ADR 017 |

---

## 2. Papers and their design impact

### 2.1 Foundations

| Paper | Findings used | Impact |
|---|---|---|
| ReAct `2210.03629` | interleave reasoning and acting | harness loop |
| Reflexion `2303.11366` | verbal self-reflection as memory | offline reflection only |
| Voyager `2305.16291` | executable skill library | skills as code |
| ReWOO `2305.18323` | decouple planning from observations | plan-and-execute, token savings |
| Mind2Web `2306.06070` | generalist web agent dataset | task taxonomy |
| Lost in the Middle `2307.03172` | long-context position effects | context assembly, short observations |
| WebArena `2307.13854` | reproducible web environment | eval baseline |
| ExpeL `2308.10144` | experience → insights | lesson mining |
| CoALA `2309.02427` | cognitive architecture for agents | layer model |
| MemGPT `2310.08560` | memory as OS paging | append-only + re-materialisation |
| Set-of-Mark `2310.11441` | visual grounding via marks | screenshot channel |
| SWE-agent `2405.15793` | ACI design matters | tool contract rules |

### 2.2 Web agents and harnesses

| Paper | Findings used | Impact |
|---|---|---|
| AgentOccam `2410.13825` | prune observation/action space | short observations, fewer steps |
| Agent Workflow Memory `2409.07429` | induce reusable workflows | skill induction |
| BrowserGym `2412.05467` | unified web-agent env | eval integration |
| WebArena-Pro `2611.17955` | multimodal, reproducible benchmark | accept audio/video requirement |
| ComponentBench `2608.18307` | component-level diagnosis | middle-layer eval suite |
| WebHarbor `2611.03634` | drifting website environments | drift-aware eval |
| Signal-Driven Observation `2606.06708` | decouple observation from action | **observation compiler** |
| Believe Their Eyes `2607.04334` | state belief from pixels vs structure | structure-first, pixel-confirm |
| Harness Matters `2611.11971` | harness is a security variable | versioned harness + security suite |
| What vs How `2611.31427` | task vs interface competence | harness-level evals |
| SDB / Runtime Patterns `2605.20173` | proposer/verifier/commit/reject | **core action primitive** |
| Agentic Design Patterns `2601.19752` | system-theoretic patterns | rejected ad-hoc design |
| Agentic Communities `2601.03624` | roles, protocols, governance | future multi-agent path |

### 2.3 Context, memory, skills

| Paper | Findings used | Impact |
|---|---|---|
| CORE `2611.07859` | long retrieval, short observations | two-tier search harness |
| AMBER `2610.07118` | append-only memory | state design |
| PACE `2611.10240` | eviction alone fails long-horizon | re-materialise critical state |
| MemCredit `2611.15600` | decision utility > relevance | memory selector |
| Leto `2611.33005` | memory value = response improvement | utility scoring |
| How Much to Remember `2611.26361` | lessons → guidelines with merge counts | altk-evolve pipeline |
| SUMONE `2611.06445` | standalone summariser via reconstruction | compaction tool |
| QRAE `2611.07976` | query-relevant chunk persistence | chunk retention |
| Latent Compression `2611.06500` | tool output need not be text | future option (white-box) |
| PACE/`2610.28577` Cache Engineering | prefix changes invalidate cache | append-only prefix |
| Skills Fail to Compose `2611.34398` | one-call composition ≈ 7.6% | **skills are separate stages** |
| Skills as SE `2607.25032` | skills are software artefacts | skill contract rules |
| RegHarness `2611.33739` | govern cross-run persistence | skill governance |
| Skill supply chain `2611.30932` | 48,682 skills; unintended vulns → RCE | signed registry + sandbox |

### 2.4 Verification, evaluation, reliability

| Paper | Findings used | Impact |
|---|---|---|
| Agent-as-a-Verifier `2611.34132` | evidence, not scalar scores | verifier output |
| CASEL `2610.36570` | six execution modes by risk | **policy engine** |
| CLIFT `2610.06829` | conformal self-verification | abstention |
| DualStake `2609.00935` | evidence confidence > verbalised | calibration |
| Judgment Rules `2611.30190` | judge definition changes conclusions | supported-success metric |
| Transport-Safe Eval `2611.30742` | judge error is trajectory-dependent | anytime-valid audits |
| Judge Label Bias `2611.26881` | in-context label balance biases judges | balanced calibration sets |
| Auditing the Judge `2611.33065` | bias discovery via humans | human calibration sample |
| Unfaithful Reports `2611.25760` | agents overstate work | fidelity gate |
| Reliability Science `2603.29231` | RDC, VAF, GDS, MOP | reliability metrics |
| Agent Rot `2609.01660` | degradation grows with horizon | monthly re-baseline |
| Silent Failure `2606.08162` | failures without triggers | detectors |
| EDD `2411.13768` | eval-driven lifecycle | process model |
| Compound AI Blueprint `2406.00584` | enterprise integration patterns | service boundaries |

### 2.5 Security

| Paper | Findings used | Impact |
|---|---|---|
| Securing LLM Agents `2506.08837` | provable-resistance patterns | dual-LLM, plan-then-execute |
| AdaptiveVPI `2611.29268` | adaptive attacker defeats static defenses | VPI CI suite |
| Scale-Induced VPI `2611.16744` | semantics shift with scale | periodic red-team |
| MIRAGE `2606.20717` | stealthy visual injection | re-encode + sanitise |
| Conartist `2611.29977` | consistency checks and auditing are attack surfaces | side-effect-free audit |
| GapLeak `2611.22223` | data minimisation insufficient | authorization closure |
| Tool-call smuggling `2611.30624` | multiple parsers diverge | single parse + byte hash |
| Provider misbinding `2611.21577` | tool name ≠ identity | pinned identity tuple |
| Metadata poisoning `2611.27041` | tool descriptions are input | freeze + diff |
| Type-Confusion `2611.20298` | boundary type confusion | strict runtime validation |
| PRISM `2611.11539` | minimise tool privileges | role induction |
| OPCP `2611.26966` | proposals vs authority | process control plane |
| Apsis `2611.28469` | static workflow analysis | pre-deploy linter |
| ContextLure `2611.31424` | benign history is an attack vector | provenance on memory |
| OverServe `2611.14808` | resource amplification | per-tenant caps |
| Loopjacking `2609.21081` | approval A ≠ executed B | bound `params_hash` |
| VAC `2609.18411` | approval must be reconstructed from ground truth | ActionCard |
| From Approval to Abuse `2610.22987` | agent-proposed allow-rules escalate | no untrusted allow-rules |
| I-HITL `2610.35835` | oversight must be inalienable | approval architecture |
| Permission Policies `2608.27443` | user-authored allow/ask/never | policy UX |
| How Agents Ask `2607.13718` | user-level permission taxonomy | RBAC design |

### 2.6 Interaction and interface

| Paper / source | Findings used | Impact |
|---|---|---|
| Agentic Path Maps `2611.04183` | expose unexplored alternatives | "sources considered" panel |
| Agent Board `2611.04100` | durable coordination beyond a conversation | run ledger |
| From Conversations to Commitments `2611.33373` | commitments need provenance + authority | ActionCard |
| Checkpoints Are Not Enough `2609.22248` | approval ≠ verification | show verification state |
| Clarifying Questions `1907.06554` | ask only when it changes the answer | one-question rule |
| Attributed QA `2506.16988` | attribution improves trust | inline citations |
| PaperTrail `2602.21045` | claim–evidence interface | evidence popover |
| Streaming QoE `2404.16283` | cadence affects perceived quality | smooth streaming |
| Terminal Is All You Need `2603.10664` | compatibility/transparency/access | CLI parity |
| Guidelines for Human-AI Interaction (Amershi et al., CHI 2019) | 18 interaction guidelines | UI review checklist |

---

## 3. Frameworks and tools evaluated

Stars as observed 2026-11-27. Licence from repository file.

| Tool | Stars | Licence | Verdict |
|---|---|---|---|
| wigolo | 5.5k | AGPL-3.0 | **adopted** (acquisition) |
| Crawl4AI | 88k | Apache-2.0 | fallback |
| Firecrawl | 211k | AGPL-3.0 | rejected (TS, overlaps wigolo) |
| ScrapeGraphAI | 33k | MIT | fallback extraction |
| Browser-Use | 122k | MIT | **adopted** (exploration) |
| Skyvern | 23.6k | AGPL-3.0 | **adopted** (write) |
| Agent-S | 13k | Apache-2.0 | bake-off |
| CUGA | 1.2k | Apache-2.0 | bake-off |
| Steel Browser | 8k | Apache-2.0 | **adopted** (sessions/live view) |
| Camoufox | 13.7k | MPL-2.0 | **adopted** (stealth Firefox) |
| patchright | — | Apache-2.0 | **adopted** (stealth Playwright) |
| curl_cffi | — | MIT | **adopted** (TLS/HTTP2 impersonation) |
| botasaurus | — | MIT | optional |
| SeleniumBase UC | — | MIT | optional |
| nodriver | — | AGPL-3.0 | optional |
| undetected-chromedriver | — | GPL-3.0 | rejected (GPL distribution) |
| Scrapoxy | — | **discontinued** (README) | rejected; replaced by Envoy + OpenTofu |
| Solver providers (2Captcha/CapSolver/Anti-Captcha) | — | **paid, not OSS** | off by default, operator-supplied |
| Stagehand | 26k | MIT | rejected (TS-first) |
| LaVague | 6.4k | Apache-2.0 | rejected (stale) |
| Browserable | 1.2k | MIT | rejected (JS, stale) |
| Nanobrowser | 14.4k | Apache-2.0 | rejected (extension) |
| Notte | 2k | NOASSERTION | rejected (licence/commercial) |
| altk-evolve | 142 | MIT (verify) | vendor algorithm |
| LangGraph | 45k | MIT | not used (framework opacity) |
| CrewAI | 61k | MIT | not used (multi-agent) |
| Pydantic AI | 21k | MIT | reference only |
| Agno | 43k | Apache-2.0 | not used |
| smolagents | 30k | Apache-2.0 | not used |
| Claude Agent SDK | 8.6k | MIT | harness reference |
| Google ADK | 22k | Apache-2.0 | alternative |
| OpenAI Agents SDK | 30k | MIT | alternative |
| 12-factor-agents | 27k | NOASSERTION | principles checklist |
| Temporal SDK | 1.2k | MIT | **adopted** (durability) |
| Langfuse | 37.9k | MIT except `ee/` | **adopted** |
| Phoenix | 12.4k | NOASSERTION | alternative |
| Docling | — | MIT | **adopted** (docs) |
| MarkItDown | 198k | MIT | alternative (docs) |
| assistant-ui | — | MIT | **adopted** (chat) |
| CopilotKit | — | MIT | alternative (turnkey AG-UI) |
| AG-UI | — | MIT | **adopted** (event protocol) |
| A2UI | — | Apache-2.0 | **adopted** (approvals) |
| OpenUI | 14.7k | MIT | **adopted** (rich answers) |
| LightRAG | 40.9k | MIT | **adopted** (dynamic knowledge graph) |
| Graphiti | 33.1k | Apache-2.0 | upgrade path (temporal/persistent graph) |
| Microsoft GraphRAG | 36.8k | MIT | rejected for interactive use (batch, expensive) |
| neo4j-graphrag | 1.3k | Apache-2.0 | rejected (requires Neo4j service) |
| cognee | 33.7k | Apache-2.0 | rejected (heavier memory platform) |
| Kuzu | 4.0k | MIT | optional embedded graph store (future) |
| Guardrails AI | 5k+ | Apache-2.0 | **adopted** (content safety: `nsfw_text`) |
| GPT-Researcher | 30.9k | Apache-2.0 | **adopted** (recursive deep-research controller, ADR 017) |
| Local Deep Researcher | 9.4k | MIT | reference (IterDRAG loop) |
| DeerFlow | 85.9k | MIT | rejected (long-horizon LangGraph harness, heavier than needed) |
| STORM | 32.0k | MIT | reference (perspective-guided questions); stale |
| MindSearch | 6.9k | Apache-2.0 | rejected (model-coupled, JS surface) |
| Tongyi DeepResearch | 20.2k | Apache-2.0 | rejected (model-specific agent) |
| Auto-Deep-Research | 1.8k | none | rejected (no licence) |
| PageIndex | 40.8k | MIT | **conditional** (vectorless tree retrieval for long PDFs; not needed for short web pages) |

---

## 4. Protocols

| Protocol | Role | Notes |
|---|---|---|
| **AG-UI 1.0** | agent ↔ user events | stable frozen spec, JSON Schema, TS/Python/.NET SDKs (`@ag-ui/core` 1.0.5, `ag-ui-protocol` 1.0.0) |
| **A2UI v1.0** | agent-generated UI as data | strict schema, no executable code, renderers for React/Flutter/etc. |
| **OpenUI Lang** | streaming UI composition | line-oriented, token-efficient; requires fixed component catalogue |
| **MCP** | tool boundary | adopt for tool definitions; enforce identity pinning |
| **A2A** | agent ↔ agent | not needed v1; keep interface compatible |
| **OpenTelemetry GenAI** | tracing conventions | used for spans; still evolving |

---

## 5. Rejected alternatives (and the reason)

### 4b. Hardened access — reality check

- **Open-source stealth is real but best-effort.** Camoufox, patchright, curl_cffi, botasaurus, SeleniumBase UC, and Steel improve fingerprint and session consistency. They do not guarantee access.
- **Modern CAPTCHAs and anti-bot systems cannot be reliably bypassed with a fully open-source, fully autonomous stack.** reCAPTCHA v3, hCaptcha, Turnstile, DataDome, and PerimeterX are designed against exactly this. Claims otherwise are marketing.
- The only real options are: (a) official APIs / authorized access, (b) best-effort stealth on permitted sites, (c) an operator-supplied paid solver, (d) human takeover, or (e) labelled failure.
- CAPTCHA farms, credential sharing, and paywall circumvention are excluded on legal and ethical grounds and are not part of the design.
- The architecture therefore treats challenge handling as a **pluggable, off-by-default** capability and makes the access outcome observable, so the business can see the real success rate per domain instead of assuming one.

| Rejected | Reason |
|---|---|
| Vector RAG memory | evidence-first store is auditable; memory is decision-utility not similarity |
| Multi-agent swarm | MAST failure classes; LEAD-RL shows coordination cost |
| Graph-of-thought / tree search in hot path | cost with no measured gain at this horizon |
| Fine-tuning / RL | no labelled trajectories yet; revisit after 10k runs |
| Screenshot-first perception | structure is cheaper and more reliable; pixels for ambiguity only |
| MinIO | AGPL-3.0 → SeaweedFS |
| Redis | source-available, version-dependent → Valkey |
| Grafana | AGPL-3.0 → Perses |
| PyMuPDF | AGPL-3.0 → pdfplumber/pypdf by default |
| Agent Browser Shield | **PolyForm Shield 1.0.0 — not open source** → llm-guard + Presidio + own sanitizer |
| LiteLLM as default gateway | enterprise directory proprietary → **Bifrost (Apache-2.0)** |
| Notte | NOASSERTION licence → dropped |
| OrioSearch | no licence declared → dropped |
| Browserbase / Stagehand / Firecrawl | paid or TS-first |
| Celery/RabbitMQ | no replay/durability guarantees for agent runs |

---

## 5b. Gap research sweep (GitHub search, 2026-11-27)

| Gap | Best OSS candidates found | License | Verdict |
|---|---|---|---|
| Skill registry | `iflytek/skillhub` (5.5k), `AgenticResourceRegistry` (4.2k) | Apache-2.0 | adopt/self-host for production; filesystem registry for P0 |
| Skill security scanning | `NVIDIA/SkillSpector` (27.8k) | Apache-2.0 | adopt in registry pipeline |
| Skill evaluation | `SkillsBench` (1.9k), `NVIDIA/SkillEvaluator` (4.6k) | Apache-2.0 | adopt for promotion gate |
| Agent sandbox | `SWE-ReX` (662), `perplexityai/SPACE` (2.2k) | MIT / Apache-2.0 | alternatives to gVisor/nsjail |
| LLM gateway | `Portkey-AI/gateway` (13.4k) | MIT | alternative to Bifrost |
| Stealth browser | `pydoll` (7.2k), `camofox-browser` (12.5k), `patchright` (5.3k) | MIT / MIT / Apache-2.0 | pydoll optional; keep Camoufox + patchright |
| Document parsing | `MinerU-Skill` (139), `text-extract-api` (3.2k), `pagesift` (314) | MIT / MIT / Apache-2.0 | alternatives to Docling |
| Proxy pool | no maintained OSS pool manager (Scrapoxy discontinued) | — | **Envoy + OpenTofu**; providers are paid |
| CAPTCHA | `NopeCHA` SDK (MIT) but paid service; no OSS solver | MIT SDK / paid | **rejected** (paid; no OSS solver) |
| IaC | `OpenTofu` | MPL-2.0 | replaces Terraform (BUSL) |
| CI | Forgejo + Woodpecker | GPL / Apache-2.0 | optional if GitHub Actions is not acceptable |

**Prototype hardware decision:** measured host is Ryzen 9 5900X / 62 GB RAM / **45 GB free disk** / RTX 3080 with inactive driver. P0 therefore runs three containers or bare-metal processes, SQLite + local files, direct model API, no local weights, no observability stack, no Kubernetes. Disk is the binding constraint.

---

## 6. License verification log

| Verified from `LICENSE` | Verified from registry metadata | Pending |
|---|---|---|
| wigolo AGPL-3.0-only · Skyvern AGPL-3.0 · SearXNG AGPL-3.0 · Crawl4AI Apache-2.0 · Browser-Use MIT · Steel Apache-2.0 · Agent-S Apache-2.0 · CUGA Apache-2.0 · OpenUI MIT · A2UI Apache-2.0 · AG-UI MIT · assistant-ui MIT · CopilotKit MIT · LiteLLM MIT core · Temporal MIT · Langfuse MIT-except-ee · Docling MIT · MarkItDown MIT · gVisor Apache-2.0 · nsjail Apache-2.0 · curl_cffi MIT · Zitadel AGPL-3.0 · **Bifrost Apache-2.0** · **llm-guard MIT** · **Presidio MIT** · **HUD MIT** · **Bananalyzer MIT** · **WebArena Apache-2.0** · **invisible-playwright MIT** · **altk-evolve Apache-2.0** · **Camoufox MPL-2.0** · **Jaeger Apache-2.0** · **pdfplumber MIT** · **pypdf BSD-3** | OpenUI `@openuidev/react-lang` 1.2.0 (MIT) · A2UI `@a2ui/react` 0.16.1 (Apache-2.0) · AG-UI `@ag-ui/core` 1.0.5 (MIT) · `ag-ui-protocol` 1.0.0 · assistant-ui 0.15.38 (MIT) · CopilotKit 1.90.2 (MIT) · LiteLLM 1.111.0 (MIT) · **streamdown 2.8.1 (Apache-2.0)** | Keycloak canonical file (Apache-2.0 by project) · OpenBao canonical file (MPL-2.0 by project) |

**Critical finding:** **Agent Browser Shield is licensed under PolyForm Shield 1.0.0** — source-available, not OSI open source. It has been removed from the stack and replaced with `llm-guard` (MIT) + `Presidio` (MIT) + an in-house sanitizer. This was the single non-OSS runtime dependency in the original design.

---

## 7. Open questions / hypotheses to test

| # | Hypothesis | Test | Kill signal |
|---|---|---|---|
| H1 | Observation compiler cuts tokens ≥5× without accuracy loss | 50 tasks, A/B | >2 pt accuracy loss |
| H2 | Structure-first beats screenshot-first | component tasks | no gain |
| H3 | Six-mode policy reduces unsafe actions vs binary HITL | synthetic risk suite | no reduction |
| H4 | Evidence-returning verifier catches more bad claims than a scalar judge | labelled claim set | no gain |
| H5 | Append-only memory improves 2× horizon reliability | long-horizon eval | no gain |
| H6 | OpenUI Lang is reliable with local models | 100 generations | >5% syntax failure |
| H7 | Router deployment commitments hold under drift | sequential audit | >10% violation |
| H8 | Skill promotion yields held-out gain | induction eval | ≤0 gain |
| H9 | Actuation: Browser-Use vs Agent-S vs CUGA | bake-off | — |
| H10 | AGPL posture | resolved: accepted for internal use; revisit before distribution | — |
| H11 | Prototype fits the current PC | 3 services, SQLite, ≤8 GB disk | disk below 10 GB free |

---

## 7b. Integration-first audit (current prototype)

| Capability | Existing component used | Custom code? |
|---|---|---|
| Search / fetch / crawl / research | **wigolo** Python SDK `wigolo==0.3.4` (`/v1/research`, `/v1/search`, `/v1/fetch`) | No |
| Model access | **OpenAI Python SDK** (OpenAI-compatible deeprelay endpoint) | No |
| API / SSE | **FastAPI** + **sse-starlette** | Glue only |
| State | **SQLAlchemy** + SQLite | Repository glue |
| Config | **pydantic-settings** | No |
| UI shell | **FastAPI Swagger `/docs`** (prebuilt) | No; assistant-ui integration pending |
| Dynamic Knowledge Graph | **LightRAG** (`lightrag-hku`, MIT) | Graph assembly/retrieval glue |
| Content safety | **Guardrails AI** (`guardrails-ai`, Apache-2.0) + `nsfw_text` hub validator | Blocklist config only |
| Evidence mapping / verification | — | **Custom (differentiator)** |
| Policy / SDB / autonomy | — | **Custom (differentiator)** |
| Observation compiler / skills | — | Planned custom (differentiator) |

**Rule:** if a maintained package or tested repo covers the capability, wiring it is the task; writing it is the bug. Any custom module must state why.

---

## 8. Iteration log (the three design passes)

**Pass 1 — correctness.** Added the SDB (proposer/verifier/commit/reject) as the action primitive. Added RDC/VAF/GDS/MOP reliability metrics, agent-rot tracking, skill-as-software-artefact rules, FMEA, and quality-attribute scenarios.

**Pass 2 — efficiency and parameterisation.** Added Little's-law capacity model with worked numbers, the cost model, config precedence and policy semantics, eval statistics, model-deprecation windows, retention/PII, and DR.

**Pass 3 — readability and consistency.** Added reading guide and glossary, consolidated the data ownership matrix, removed duplicated prose, unified naming across the three documents, added the traceability matrix and DoD, and verified every version and licence against registries and `LICENSE` files.

---

## 9. Reference URLs

**Repositories:** `github.com/KnockOutEZ/wigolo` · `github.com/steel-dev/awesome-web-agents` · `github.com/steel-dev/steel-browser` · `github.com/browser-use/browser-use` · `github.com/Skyvern-AI/skyvern` · `github.com/simular-ai/Agent-S` · `github.com/cuga-project/cuga-agent` · `github.com/unclecode/crawl4ai` · `github.com/searxng/searxng` · `github.com/thesysdev/openui` · `github.com/google/a2ui` · `github.com/ag-ui-protocol/ag-ui` · `github.com/assistant-ui/assistant-ui` · `github.com/CopilotKit/CopilotKit` · `github.com/BerriAI/litellm` · `github.com/langfuse/langfuse` · `github.com/temporalio/sdk-python` · `github.com/docling-project/docling` · `github.com/microsoft/markitdown` · `github.com/anthropics/claude-agent-sdk-python` · `github.com/humanlayer/12-factor-agents` · `github.com/AgentToolkit/altk-evolve`.

**Anthropic engineering:** `anthropic.com/engineering/building-effective-agents` · `/effective-context-engineering-for-ai-agents` · `/writing-tools-for-agents` · `/multi-agent-research-system` · `/claude-code-best-practices` · `/building-agents-with-the-claude-agent-sdk`.

**Protocol docs:** `docs.ag-ui.com/spec/1.0` · `a2ui.org/specification/v1.0-a2ui` · `openui.com/docs` · `modelcontextprotocol.io`.

**Registries used for versions:** `registry.npmjs.org` · `pypi.org/pypi/{package}/json` · `api.github.com/repos/...` · `export.arxiv.org/api/query`.
