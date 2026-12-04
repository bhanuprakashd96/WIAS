# Answer Depth and Plain Response Design

## Intent

Improve shallow answers and make the chat surface render the response as plain Markdown text rather than a structured report UI.

## Goals

- Route complex explanatory, comparative, and analytical requests through evidence collection and research synthesis.
- Run task classification before direct answers and let the agent choose research/search, Browser-Use automation, or an approval-gated action workflow.
- Preserve a simple direct-answer path for greetings and genuinely small transformations or calculations.
- Do not manufacture charts, diagrams, tables, or KPI cards just to satisfy a fixed report shape.
- Expose degraded synthesis clearly and avoid presenting raw extracted sentences as verified analysis.
- Render the generated Markdown as the only normal answer presentation.
- Preserve workflow-specific approval, secure-input, browser takeover, and generated-file controls when the answer metadata requires them.
- Remove the OpenUI/JSON-render report tree, charts, maps, custom tabs, and response-plan preview from the active chat UI.

## Non-goals

- Any report component renderer or model-authored UI tree in the assistant answer.
- Unrestricted browser egress, access to host credentials, or unconfirmed external mutations.
- Replacing the current model client, research providers, or assistant-ui runtime.

## Approaches

- **Keep assistant-ui and render Markdown only (chosen):** retain the current API answer and hidden metadata contract for task controls, strip metadata from visible text, and render the Markdown with the existing ReactMarkdown integration. Remove OpenUI-only components and packages.
- Replace the assistant runtime: rejected because the existing chat transport and Markdown renderer already work.
- Keep the OpenUI report behind a setting: rejected because the requested behavior is plain response only, not a configurable report mode.

## Design

Task classification runs before the direct-answer shortcut and chooses among research/search, Browser-Use navigation/interaction, and an action workflow. Browser-Use 1.0.9 remains inside the existing bwrap/NetworkGuard boundary. A classified, explicitly requested non-sensitive write may run only against its explicit target origin; credential, OTP, CAPTCHA, payment, and booking checkout remain blocked or human-gated. Complex research requests take the research path unless they explicitly ask for a brief direct answer. Synthesis emits only evidence-supported facts and optional data; a model/JSON failure is explicitly marked degraded instead of presenting raw snippets as a normal answer.

The API continues returning Markdown plus hidden WIS metadata. The assistant message removes hidden metadata before rendering text and uses ReactMarkdown for the visible response. Action cards, secure-input prompts, browser takeover controls, and generated-document links remain separate, conditional task controls. The chat UI does not render response sections/views as components or expose the response-plan event.

## Constraints and Verification

- Keep the existing OpenAI-compatible SDK/FastAPI and assistant-ui transport.
- Remove unused `@json-render/*`, map, chart, and diagram frontend dependencies with their unused components.
- Follow `AGENTS.md`: implement before adding/updating regression tests; verify afterward with focused API tests, frontend lint/build, and available live/browser checks.
- Do not expose secrets or depend on a model-generated component outside the allowlist.
