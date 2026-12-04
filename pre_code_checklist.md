# Pre-Code Checklist (mandatory)

**Applies to every project. Use before writing any line of code.**

> If a maintained package, SDK, or tested repo already does it, wiring it is the task — writing it is the bug.

---

## 0. Define the capability in one sentence

Write what you need (e.g. "persist run events", "stream tokens to a browser", "solve a PDF layout"). If you cannot name it, you are not ready to search.

---

## 1. Search first (5–10 minutes, required)

| Source | How |
|---|---|
| GitHub | `https://api.github.com/search/repositories?q=<capability>&sort=stars&order=desc` |
| PyPI | `https://pypi.org/pypi/<package>/json` (version + licence) |
| npm | `https://registry.npmjs.org/<package>/latest` |
| Official SDKs | vendor docs: OpenAI, Anthropic, Google, AWS, Microsoft |
| Curated lists | awesome-<domain> repos |
| Existing project | `grep` the repo; check `package.json` / `pyproject.toml` / `requirements.txt` |
| **PyPI full-text** | `pipseek "<capability>" --json -n 8` (or the `pip_search` tool) |

Search at least: the exact capability, a synonym, and the platform + capability.

**Python gate:** before a `.py` write, the `precode_check` record must contain a **successful** pipseek result (`pip_search.ok === true`). The opencode plugin runs pipseek automatically in `precode_check`; you can also call `pip_search` directly. Failed searches do not authorize Python writes.

---

## 1b. Pre-fetch authoritative implementation context (required)

Before implementing, fetch the chosen candidate's authoritative material:

- Official documentation and API reference.
- Repository README and configuration reference.
- Relevant changelog/release notes for the installed or pinned version.
- Source files only when the public docs omit required behavior.

Record the URLs as `docs_urls` and the verified version plus non-obvious constraints as `docs_notes` in `precode_check`. If no external docs apply, state why. Do not implement an API from memory.

---

## 2. Shortlist and evaluate

For each candidate record:

| Field | Requirement |
|---|---|
| Licence | OSS preferred; note AGPL/GPL/SSPL/BUSL/PolyForm |
| Maintenance | commit within 6 months; issue activity |
| Adoption | stars, downloads, used-by |
| Security | open advisories, dependency count |
| Fit | API shape, language, runtime, size |
| Exit cost | can it be wrapped behind an interface? |

Reject: abandoned, unlicensed, typosquatted, unmaintained, or single-maintainer critical-path without a fallback.

---

## 3. Decide (in this order)

1. **Adopt** the official SDK or library as-is.
2. **Compose** existing packages behind one interface.
3. **Adapt** with a thin adapter/glue module.
4. **Build** only if (a) it is the product differentiator, (b) glue is genuinely required, or (c) nothing suitable exists.

If you choose (4), write one line: *why existing options were rejected*.

---

## 4. Integrate, don't fork

- Pin the exact version (`==`, lockfile).
- Wrap third-party APIs behind your own port/interface.
- Never copy-paste a library into `src/`.
- Never reimplement its internals "to simplify".
- Keep upgrades possible.

---

## 4b. Drive the tool at full potential (mandatory)

**A default install is a floor, not a solution.**

- Read the entire capability surface: docs, config reference, advanced flags, hooks/plugins, source.
- Enable the strongest supported mode, not the degraded/keyless/default fallback.
- Tune concurrency, timeouts, retries, caching, depth, budgets, providers, pooling, indexes.
- Verify quality/latency/cost at full capability, then record non-default settings in `.env.example` / ADR.
- Do not reimplement a capability the tool already provides (synthesis, reranking, caching, crawling).

---

## 5. Record the decision

```markdown
## DECISION: <capability>
- Candidates searched: <links>
- Chosen: <package@version> (licence)
- Rejected: <names> — <reason>
- Custom code: none | <file> — <why>
```

Add an ADR for anything irreversible or custom.

---

## 6. Commodity list — never build

HTTP clients · ORM/migrations · auth/SSO · SSE/WebSockets · retries/backoff · queues/schedulers · parsers · chat UI primitives · model clients/gateways · search/crawl/fetch/extract · observability/tracing · notification · billing/metering · secret management · policy engines · feature flags · file uploads · PDF/video/audio processing.

---

## 7. Custom code that is allowed

Only when it is the differentiator or glue:

- Orchestration mapping one library's output to your contract.
- Domain contracts (schemas/types).
- Evidence/verification gates that are the product.
- Policy / SDB / standing authority.
- Observation compiler.
- Skill registry governance.

Each custom module needs a one-line justification.

---

## 8. Red flags

- "It's only 200 lines" → 200 lines you now own forever.
- "The library is too heavy" → measure before rejecting.
- "I'll rewrite it cleaner" → you won't; you'll fork maintenance.
- "No package exists" → did you search GitHub + PyPI + npm + official SDKs?
- Copying code without a licence check.

---

## 9. Enforcement

- PR template asks: **what package was used, or why custom code was necessary?**
- CI fails if a new dependency is unpinned.
- ADR required for any custom commodity module.
- Reviewer can reject a PR that reimplements an available package.

---

## 10. Copy-paste block for every task

```text
Capability:
Searched: GitHub / PyPI / npm / official SDK / repo
Candidates + licences:
Chosen + version:
Rejected + reason:
Custom code needed? none | file + why
Pre-fetched docs: URLs | version + constraints | why none
```

---

## 11. opencode enforcement (active)

- Global plugin: `~/.config/opencode/plugins/integration-first.ts`
- Injects this rule into **every** system prompt.
- Blocks `write` / `edit` of code files until `precode_check` is called.
- `precode_check` runs **pipseek** (`pip_search`) against PyPI and records the evidence.
- A `.py` write additionally requires a **successful** pipseek search in `.opencode/precode/<session>.pip.json` or embedded `pip_search` in the main record.
- `precode_check` records pre-fetched official documentation URLs and version/configuration constraints.
- Record written to `.opencode/precode/<session>.json`.
- Plugin and pipseek are user-global: `~/.config/opencode/plugins/integration-first.ts` and `~/.local/bin/pipseek`.
- Syntax validated; **restart opencode** to load plugin changes.
- Limitation: shell redirection (`cat > file.py`, `tee`) is not intercepted — follow the rule manually.

