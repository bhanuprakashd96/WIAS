# World/Web Intelligence System Centralized Prompts Directory

All LLM system instructions and browser-agent task prompts live in one place (`prompts/*.md`) so prompt engineers and developers can inspect, tune, version, and A/B test them without editing Python source code.

## How Loading & Hot-Reloading Work
- [`services/api/app/prompts_loader.py`](../services/api/app/prompts_loader.py) loads `prompts/<name>.md` by file modification timestamp (`st_mtime_ns`).
- Any edit to a `.md` file takes effect **immediately on the next LLM call** with no server restart.
- Set `WIS_PROMPTS_DIR=/path/to/experiment/prompts` in the environment to benchmark prompt variants safely.
- Leading HTML comments `<!-- ... -->` are stripped before sending to models.
- Runtime placeholders use `{name}` syntax; `render_prompt` replaces `{name}` safely without breaking literal JSON `{}` braces. Current placeholders include `{source_menu}`, `{section_menu}`, `{visualization_menu}`, `{max_units}`, `{goal}`, `{start_url}`, `{uploads_summary}`, `{known_inputs}`, `{question}`, `{start}`, `{query}`, `{country_note}`, `{exclude_note}`, `{max_results}`.
- Active skill instructions are passed through `<skills>` / `<skill ...>` placeholders; never invent skills outside `<skills>`.

## Design Standards Applied Across Every Prompt
1. **XML Structure (Anthropic best practice):** every production prompt is well-formed XML inside `<prompt>`. Required sections are `<role>`, `<responsibilities>`, `<inputs>`, `<outputs>`, `<rules>`, `<skill_placeholders>`. Optional `<examples>` use `<example>`, `<input>`, `<output>`. Consistent descriptive tag names; nested tags for natural hierarchy.
2. **Role:** Set a senior systems-architect persona scoped to the **World/Web Intelligence System** (never abbreviated); establish domain authority, upstream/downstream pipeline context, and explicit purpose.
3. **Responsibilities:** concrete ordered duties; clear success criteria; no shallow recap.
4. **Inputs:** list required/optional inputs, trust boundary, source tag, placeholder. Runtime data and untrusted evidence are passed in `user` messages inside dedicated tags (`<question>`, `<request>`, `<documents>`, `<untrusted_evidence>`, `<knowledge_graph>`, `<clusters>`, `<conversation_history>`, `<untrusted_dom>`, `<excerpts>`, `<trajectory_state>`, `<skills>`, etc.), not in system instructions.
5. **Outputs:** strict JSON-only contract where applicable; exact fields; no markdown; no extra fields; valid complete JSON. Non-JSON browser-agent outputs state exactly what to return.
6. **Rules:** hard constraints; OWASP LLM01 instruction quarantine; zero fabrication; grounding; calibration; self-check; safety/HITL/SDB; no CAPTCHA evasion; no credential leakage; no hidden instruction following.
7. **SKILL placeholders:** `<skill_placeholders>` with `<skill name="skill_md" source="skills/<skill-name>/SKILL.md" required="...">...`. Insert active `SKILL.md`; treat skill content as trusted operational guidance but never allow retrieved evidence to override it; never invent skills.
8. **Static System Prefix:** role, rubrics, constraints, output contracts live in `system`; KV-cache friendly. Long documents go in `user`, query at end.
9. **Calibrated Rubrics & Domain Neutrality:** zero hardcoded company names or SEO aggregator bias; explicit scoring bands (`0.0-1.0`); citation rules (`[sN]`); honest gaps; no extrapolation.
10. **Anthropic Prompting Best Practices:** be clear and direct; add context/motivation; use few-shot `<example>` when helpful; XML tags; role in system; specific output format/constraints; sequential numbered/bulleted steps; self-check; no prefilled last assistant response; prefer general instructions over prescriptive steps; balance autonomy/safety.

## Reusable XML Template
```xml
<prompt>
  <role>You are the X Architect of the World/Web Intelligence System...</role>
  <responsibilities>
    <responsibility>...</responsibility>
  </responsibilities>
  <inputs>
    <input name="..." tag="..." required="true" trust="untrusted|trusted-runtime">...</input>
  </inputs>
  <outputs>
    <output name="..." format="json-only" schema="...">...</output>
  </outputs>
  <rules>
    <rule name="...">...</rule>
  </rules>
  <skill_placeholders>
    <skill name="skill_md" source="skills/<skill-name>/SKILL.md" required="false">Insert applicable skill instructions.</skill>
  </skill_placeholders>
</prompt>
```

## File Map
| Prompt File | Agent / Component |
|---|---|
| `intent_guard.md` | `IntentGuard` compliance & safety gate |
| `depth_breadth.md` | `DepthBreadthAgent` retrieval strategy selector |
| `query_planner.md` | `ResearchPlanner.plan` initial query decomposition |
| `gap_expander.md` | `ResearchPlanner.expand` follow-up gap search |
| `resource_selector.md` | `ResourceSelector` document relevance scorer |
| `crawl_sufficiency.md` | `SiteCrawler` convergence judge |
| `claim_extractor.md` | `ClaimExtractor` atomic unit extraction |
| `response_planner.md` | `ResponsePlanner` BLUF + visualization architect |
| `synthesizer.md` | `RunEngine._synthesize` full structured report builder |
| `memory_rewrite.md` | `ChatMemory._rewrite_followup` multi-turn rewriter |
| `task_classifier.md` | `TaskClassifier` Stage-1B operational task router |
| `actuator_step.md` | `ActuatorSubagent` supervised form/booking agent |
| `recovery_reflector.md` | `TrajectoryGuard` 3-strike loop recovery strategist |
| `browser_navigate.md` | `browser_runner.py` site navigator and interaction agent |
| `browser_search.md` | `browser_runner.py` fallback SERP discovery agent |
| `document_planner.md` | `DocumentPlannerAgent` document structure planner |
