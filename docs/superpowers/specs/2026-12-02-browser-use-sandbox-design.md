# Sandboxed Browser-Use Agent on the WIS Control Plane

**Date:** 2026-12-02
**Status:** Draft for approval
**Builds on:** `docs/superpowers/specs/2026-11-29-browser-automation-control-plane-design.md`

## Intent and why
The browser-use agent (`browser_use` 1.0.9, model-written Python) is currently
hard-disabled in `app/browser_runner.py:run_browser_task` because it is not
OS/network sandboxed. The design doc permits it back **only inside a real
OS/network sandbox with no host credentials, read-only filesystem, isolated
network, and a fail-closed proxy**. This design wires that in *without a rewrite*,
reusing the existing browser control plane:

- `BrowserRuntimeManager` (scoped CDP leases + `NetworkGuard`)
- `TakeoverManager` (login/OTP/CAPTCHA/payment pause + resume)
- `ProxyPolicy` / `NetworkGuard` (already read-only in `agent` mode)
- `recipes/booking.py` staged lifecycle (clarify → discover → auth → approval → payment)
- UI `Show Browser`, `Resume`, ActionCard approve/reject (already coded + e2e tested)

Constraint resolved: `Xvfb` is now installed (`/usr/bin/Xvfb`), so the headed
live view / human takeover path works as the design doc specifies. `bwrap` and
`docker` are present on host. No sudo is available for further installs.

## Goals
- Real implementation of `run_browser_task` executed inside a `bwrap` sandbox.
- All agent egress forced through `NetworkGuard` in `agent` (read-only) mode.
- Agent process cannot reach host secrets (`services/api/.env`, `wis.db`,
  `~/.ssh`) or on-disk Chrome profile files.
- Plugs into the existing clarify → discover → auth(takeover) → approval(ActionCard)
  → payment(takeover) lifecycle.
- Gated behind an explicit opt-in so the P0 fixture suite stays clean.

## Non-goals / anti-goals
- **Not** replacing the deterministic Playwright actor for holds/submit/payment.
  Those remain HITL. The agent is read-only discovery only.
- **No** capability-token system for the agent: it never commits, so the proxy's
  existing read-only `agent` mode (public GET/HEAD/OPTIONS allowed; POST/PUT/
  PATCH/DELETE require an unissued capability) is sufficient.
- **Not** enabling arbitrary autonomous browsing. The agent runs only for the
  discover stage on an explicitly approved task.

## Constraints
- No sudo; Xvfb present; bwrap/docker present; ~28 GB free disk.
- Agent runs headless under bwrap; human takeover still uses a headed Chrome
  under Xvfb (unchanged).

## Approaches considered
1. **(Chosen)** `bwrap`-wrapped subprocess of the existing `browser_runner`
   module, with egress routed through `NetworkGuard` in `agent` mode.
   Reuses all existing code; minimal new surface; unprivileged.
2. Per-agent `docker` container with its own Xvfb. Heavier, adds container
   networking to the guard, overkill for a read-only discovery step.
3. In-process agent with no isolation. Rejected outright — arbitrary Python with
   host credentials is the exact risk the design doc forbids.

## Design / how

### New: `app/browser_sandbox.py`
- `build_bwrap_args(python: str, guard_port: int, payload_file: Path) -> list[str]`
  builds a `bwrap` command that:
  - mounts a **minimal read-only filesystem** (python venv, repo code, prompts,
    `/tmp` as empty tmpfs, `/dev` minimal) and **masks** sensitive files
    (`.env`, `wis.db`, `~/.ssh`, on-disk profile dirs) via `--mask`;
  - does **not** grant host network isolation at the namespace level that would
    block the loopback guard; instead relies on proxy env;
  - exports only `HTTPS_PROXY`/`HTTP_PROXY=http://127.0.0.1:<guard_port>` and a
    scoped `cdp_url` — **never** credentials, cookies, or host fs paths;
  - runs `.venv-browser/bin/python -m app.browser_runner --mode navigate|search`
    with the payload on stdin.
- `run_sandboxed(mode, payload, guard_port, timeout) -> dict` spawns the command,
  enforces timeout/kill, parses JSON stdout, returns the result dict.

### Changed: `app/browser_runner.py:run_browser_task`
- If `settings.browser_use_sandbox_enabled` is False → keep returning
  `{"error": "browser_use_agent_disabled"}`.
- Else: obtain a short-lived `NetworkGuard` in `agent` mode
  (`GuardStore().put_policy(ProxyPolicy(session_id=..., mode="agent"))`,
  `guard.start(...)` → `guard_port`), call `run_sandboxed(...)`, then stop guard.
  `cdp_url` comes from the caller's payload (a scoped lease from the runtime
  manager), so the agent shares the guarded browser session.

### Changed: `app/config.py`
- `browser_use_sandbox_enabled: bool = False` (opt-in)
- `browser_sandbox_bwrap_path: str = "bwrap"` (auto-detect via `shutil.which`)
- `browser_sandbox_readonly: bool = True` (always enforced; fail-closed)

### Changed: `app/runtime_readiness.py`
- Detect `bwrap` via `shutil.which`.
- Report `components["bwrap"]` + `browser_use_sandbox_enabled`.
- `browser_use_agent.enabled` becomes
  `bool(browser_use_sandbox_enabled and bwrap_present)` (currently hard-false
  with `disabled_pending_sandbox`). Keep `reason` string for the disabled case.

### Changed: `app/recipes/booking.py` + `app/recipes/form_upload.py`
- Add an opt-in `discover_agent` step: when `browser_use_sandbox_enabled` **and**
  the task is not a fixture (`fixture_origin` not in target), call
  `run_browser_task("navigate"/"search")` with a scoped CDP obtained from
  `BrowserRuntimeManager`, and feed the discovered options into the existing
  ActionCard path. Fixture path is unchanged → P0 e2e stays green.

### Unchanged / reused
- `ProxyPolicy` already allows public reads and blocks mutations in non-human
  mode; no capability system needed.
- `TakeoverManager.begin/complete`, `Show Browser`, `Resume`, ActionCard UI.
- DBOS pause/resume via the existing workflow/event layer.

### Tests
- New `tests/test_browser_sandbox.py`: (a) disabled path returns
  `browser_use_agent_disabled`; (b) `build_bwrap_args` produces a command that
  masks secrets and sets the proxy; (c) happy-path spawn against the fixture
  origin when opt-in is enabled (mock the subprocess or run a tiny echo payload).
- Existing 199 pytest + 6 Playwright e2e must remain green (opt-in off by default).

## Open decisions (my picks, override if wrong)
- **Scope:** P0 = booking + form_upload discovery only (matches design doc P0).
- **Browser sharing:** agent uses the existing session's scoped CDP lease
  (same guarded browser), not a separate instance.
- **Proxy enforcement:** read-only `agent` mode only; no capability token, since
  the agent never commits.

## Verification
- `uv run pytest -q` → 199 + new sandbox tests pass.
- `npx playwright test` → 6 pass.
- Manual: enable opt-in, run a booking discover against the fixture; confirm a
  `POST` from the agent is blocked by the guard (proven by a deliberate mutation
  attempt in the test), and headed takeover via Xvfb works.
