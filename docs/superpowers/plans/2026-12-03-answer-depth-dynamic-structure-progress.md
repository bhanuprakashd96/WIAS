# SDD ledger — plan: docs/superpowers/plans/2026-12-03-answer-depth-dynamic-structure.md

Ruling: Follow `AGENTS.md`'s no-test-first policy over the executing/TDD skill defaults — the repository-specific instruction explicitly forbids writing tests before implementation; cost if wrong: less protection against accidentally designing tests around the implementation.

Ruling: Work in the supplied WIS directory without creating a Git worktree — Git resolves the repository root to `/home/bhanu`, has no commits, and would place worktree metadata outside this project; the user explicitly approved proceeding in the shared workspace. Cost if wrong: changes are not isolated from concurrent workspace edits.

Pre-flight: API routing/synthesis produces `response.plan`, which chat SSE forwards as a custom delta; `RuntimeProvider` carries it as a hidden marker; `parseBrief` converts it to a preview consumed by `DynamicBrief`. Final `Answer` section/view IDs map to the existing `reportCatalog`; no arbitrary renderer types are accepted.

Ruling: Treat the user's clarification that the agent must decide what/how to present as an agent-authored ordered plan over the existing allowlisted view/component vocabulary — this makes layout genuinely query-specific without executing arbitrary model components. Cost if wrong: the user may expect arbitrary new component types rather than dynamic composition from the existing catalog.

Environment: Baseline API tests could not collect with the default interpreter because `sqlalchemy` is absent; the existing `.venv-browser` has no `pytest`. Baseline frontend `npm run lint` passed.

Ruling: Check the existing deterministic `TaskClassifier` fast path before allowing direct answers — it already owns browser task semantics, so a separate keyword router would drift; cost if wrong: heuristics may over-classify a natural-language question about booking as an operational request.

Ruling: Apply the user's override by making Browser-Use task-selected and capable of browser interactions, while keeping state-changing requests behind existing signed SDB/ActionCard approval and NetworkGuard capabilities — blanket full permissions cannot safely grant host credentials or unrestricted third-party mutations. Cost if wrong: the user may have intended unattended submission/purchase, which this design deliberately does not enable.

Integration: Verified `browser-use==1.0.9` in `.venv-browser`; its documented `allowed_domains` is not a security sandbox because subresources and agent Python networking can bypass it. Keep bwrap and NetworkGuard as the enforcement boundary.

Ruling: The user's later request for plain responses supersedes the earlier dynamic report UI scope — remove the OpenUI/JSON-render answer tree and plan-preview protocol, render only Markdown in the assistant answer, and retain separate workflow controls required for approval, secure input, browser takeover, and document attachments. Cost if wrong: they may have intended to retain textual tables or separate task controls, but the chosen interpretation removes only interactive report presentation.

Ruling: Keep the API's hidden `WIS_BRIEF` metadata only for action/attachment controls and render no report-specific UI — this preserves SDB, secure-input, and browser takeover flows while satisfying the plain-answer request. Cost if wrong: the user may have wanted those task-control surfaces removed too, which would disable required human approvals.

Ruling: Apply the user's full-permissions override as task-classified, explicit-target Browser-Use write mode for non-sensitive public actions; keep booking/payment, credential/OTP/CAPTCHA, DELETE, SSRF, and unsupported actions blocked or human-gated. This supersedes the earlier read-only Browser-Use ruling for generic tasks. Cost if wrong: classifier error or page prompt-injection could attempt an unintended write on the selected origin.

Ruling: Apply the user's explicit Browser-Use write override to classifier-approved, non-sensitive writes scoped to the explicit target origin; retain sensitive path/body blocks, SSRF checks, and existing booking/form/payment handoffs. This supersedes the earlier read-only-only stance for generic Browser-Use tasks. Cost if wrong: a misclassified task could mutate the selected public site; task scope and the write policy must remain tightly validated.

Environment: Frontend lint/build and the plain-response Playwright test passed. Focused API pytest collection remains blocked by missing SQLAlchemy in the active Python environment; no project dependencies were installed.

Final review findings addressed: direct eligibility now uses the resolved follow-up question; URL query secrets are stripped/rejected before routing and output persistence; Browser-Use only creates evidence from actual history URLs with page-specific findings; chat SSE no longer maps response plans into assistant deltas; the plain-response E2E covers hidden metadata and retained approval controls.

Final: Ruling: Preserve the user's explicit Browser-Use write override for classifier-approved non-sensitive actions scoped to the explicit target origin, while blocking credentials/OTP/CAPTCHA/payment/booking checkout/DELETE and retaining specialized action workflows. This intentionally does not require an ActionCard for all generic Browser-Use writes because the user requested full Browser-Use permissions and AGENTS.md marks the agent write-capable; cost if the classifier or page context misidentifies a non-sensitive write, an unintended change could be made on that exact public origin.

Final: Ruling: Browser-Use 1.0 uses a Python REPL whose own networking can bypass browser-level `allowed_domains`; WIS retains bwrap/NetworkGuard and origin-scoped proxy writes, but those controls are not a complete OS network sandbox for arbitrary Python sockets. The user's explicit request and existing AGENTS posture authorize task-scoped writes; cost if this residual is underestimated, an injected page could attempt direct-network activity beyond proxy policy. A stronger net-namespace sandbox remains a production prerequisite for broader write access.

Final review status: whole-scope review completed before the final Browser-Use permission changes; the new permission scope was checked against official Browser-Use 1.0.9 docs and ProxyPolicy smoke assertions. Fresh pytest review unavailable because SQLAlchemy is missing from the active interpreter.

Final: fixed the review's sensitive URL finding — sensitive query parameters are removed before classification/prompting and rejected from browser evidence; parsed WIS metadata uses the server-appended final marker so model text cannot inject an earlier action card.

Final: fixed the review's source provenance finding — Browser-Use source URLs now come only from execution history, and source records are created only for observed URLs with URL-matched findings rather than copying the global summary onto the start URL.

Final: fixed the follow-up shortcut finding — direct eligibility and direct generation use the resolved memory question; contextual follow-ups default to research unless explicitly requested briefly.

Final: fixed the plan-delta and UI-test findings — response plans are no longer forwarded as chat deltas, and plain-response E2E coverage asserts hidden metadata plus separate action approval controls.

Final: Ruling: The review's objection to generic Browser-Use writes requiring ActionCards is superseded by the user's explicit full-permissions override and AGENTS.md's write-capable Browser-Use posture. Browser-Use writes are enabled only when the classifier marks a user-requested write and are scoped by ProxyPolicy to the exact public target origin; payment/auth/OTP/CAPTCHA/DELETE and booking checkout remain blocked or human-gated. Cost if wrong: a misclassified request or prompt injection could cause a non-sensitive state change on that selected origin.

Final: Ruling: Do not add a second whole-scope review after the first reviewer; the permission adjustment was user-directed and was smoke-checked through ProxyPolicy mode assertions. Cost if wrong: the last write-mode integration received author-level rather than independent review.
