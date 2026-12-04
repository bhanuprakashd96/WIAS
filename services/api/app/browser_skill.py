from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from .config import settings
from .sdb import SDBProposal, sdb_verifier

logger = logging.getLogger("wis.browserskill")

_ALLOWED_COMMANDS = {"status", "browsers", "session", "navigate", "snapshot"}


class BrowserSkillError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _parse_json_output(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed
    for line in reversed(text.splitlines()):
        try:
            parsed = json.loads(line.strip())
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {"text": text[:30000]}


def _snapshot_text(payload: dict[str, Any]) -> str:
    for key in ("text", "snapshot", "content", "vom"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:30000]
    nested = payload.get("result")
    if isinstance(nested, dict):
        return _snapshot_text(nested)
    return ""


class BrowserSkillClient:
    def __init__(self, cfg: Any = None) -> None:
        self.cfg = cfg or settings

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.cfg, "wis_browserskill_enabled", False))

    @property
    def executable(self) -> str | None:
        configured = str(getattr(self.cfg, "wis_browserskill_path", "") or "").strip()
        if configured:
            path = Path(configured).expanduser()
            return str(path) if path.is_file() and os.access(path, os.X_OK) else None
        found = shutil.which("bsk")
        if found:
            return found
        fallback = Path.home() / ".local" / "bin" / "bsk"
        return str(fallback) if fallback.is_file() and os.access(fallback, os.X_OK) else None

    @property
    def timeout(self) -> float:
        return max(5.0, float(getattr(self.cfg, "wis_browserskill_timeout", 60.0)))

    def _environment(self) -> dict[str, str]:
        env = dict(os.environ)
        home = str(getattr(self.cfg, "wis_browserskill_home", "") or "").strip()
        if home:
            env["BSK_HOME"] = home
        if not bool(getattr(self.cfg, "wis_browserskill_auto_start", False)):
            env["BSK_AUTO_START"] = "0"
        return env

    @staticmethod
    def _validate_command(args: tuple[str, ...]) -> None:
        if not args or args[0] not in _ALLOWED_COMMANDS:
            raise BrowserSkillError("command_not_allowed", "BrowserSkill command is not allowlisted.")
        if args[0] == "session":
            if len(args) < 2 or args[1] not in {"start", "stop"}:
                raise BrowserSkillError("command_not_allowed", "Only BrowserSkill session start/stop are allowed.")
            if args[1] == "stop" and "--all" in args:
                raise BrowserSkillError("command_not_allowed", "Stopping all BrowserSkill sessions is not allowed.")

    async def _run(self, args: tuple[str, ...], timeout: float | None = None) -> dict[str, Any]:
        self._validate_command(args)
        executable = self.executable
        if not executable:
            raise BrowserSkillError("browserskill_unavailable", "bsk CLI is not installed or not executable.")
        try:
            proc = await asyncio.create_subprocess_exec(
                executable,
                *args,
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._environment(),
            )
        except OSError:
            raise BrowserSkillError("browserskill_unavailable", "Unable to execute the bsk CLI.") from None
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout or self.timeout)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
            raise BrowserSkillError("browserskill_timeout", "BrowserSkill command timed out.") from None
        payload = _parse_json_output(stdout.decode("utf-8", "ignore"))
        if proc.returncode != 0:
            detail = stderr.decode("utf-8", "ignore").strip() or str(payload.get("error") or payload.get("message") or "")
            raise BrowserSkillError("browserskill_command_failed", detail[:500])
        if payload.get("ok") is False:
            raise BrowserSkillError(str(payload.get("error") or "browserskill_command_failed"))
        return payload

    async def status(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "enabled": self.enabled,
            "installed": self.executable is not None,
            "daemon_running": False,
            "browsers_connected": 0,
            "active_sessions": 0,
            "cli_version": None,
            "protocol_version": None,
            "ready": False,
        }
        if not self.enabled:
            result["reason"] = "disabled"
            return result
        if not result["installed"]:
            result["reason"] = "cli_unavailable"
            return result
        try:
            payload = await self._run(("status",), timeout=min(self.timeout, 10.0))
        except BrowserSkillError as exc:
            result["reason"] = exc.code
            return result
        compatibility = payload.get("compatibility") if isinstance(payload.get("compatibility"), dict) else {}
        browsers = payload.get("browsers") if isinstance(payload.get("browsers"), list) else []
        sessions = payload.get("sessions") if isinstance(payload.get("sessions"), list) else []
        result.update(
            {
                "daemon_running": bool(payload.get("pid")),
                "browsers_connected": len(browsers),
                "active_sessions": len(sessions),
                "cli_version": compatibility.get("cli_version") or payload.get("daemon_version"),
                "protocol_version": payload.get("protocol_version"),
            }
        )
        result["ready"] = bool(result["daemon_running"] and result["browsers_connected"])
        if not result["ready"]:
            result["reason"] = "browser_not_connected" if result["daemon_running"] else "daemon_not_running"
        return result

    async def navigate(self, question: str, start_url: str | None = None, max_steps: int = 6) -> dict[str, Any]:
        if not self.enabled:
            return {"error": "browserskill_disabled"}
        if not self.executable:
            return {"error": "browserskill_unavailable"}
        url = str(start_url or "").strip()
        if not url:
            return {"error": "browserskill_start_url_required"}
        verdict = sdb_verifier.verify(
            SDBProposal(verb="navigate", url=url, autonomy=str(getattr(self.cfg, "wis_autonomy_level", "A4")))
        )
        if not verdict.accepted:
            return {"error": f"sdb_rejected:{verdict.code}"}

        session_id = ""
        try:
            scope_prefix = str(getattr(self.cfg, "wis_browserskill_scope", "wis") or "wis")
            scope = f"{scope_prefix}-{uuid.uuid4().hex[:12]}"
            start_args = [
                "session",
                "start",
                "--agent-name",
                "WIS",
                "--project",
                "WIS",
                "--name",
                "WIS read-only navigation",
                "--no-focus",
                "--scope",
                scope,
            ]
            browser = str(getattr(self.cfg, "wis_browserskill_browser", "") or "").strip()
            if browser:
                start_args.extend(["--browser", browser])
            if bool(getattr(self.cfg, "wis_browserskill_incognito", False)):
                start_args.append("--incognito")
            started = await self._run(tuple(start_args))
            session_id = str(started.get("session_id") or "").strip()
            if not session_id:
                raise BrowserSkillError("browserskill_session_missing", "BrowserSkill did not return a session id.")

            navigated = await self._run(
                ("navigate", url, "--session", session_id, "--wait-until", "domcontentloaded", "--timeout", "30s")
            )
            final_url = str(navigated.get("final_url") or url).strip()
            final_verdict = sdb_verifier.verify(
                SDBProposal(verb="navigate", url=final_url, autonomy=str(getattr(self.cfg, "wis_autonomy_level", "A4")))
            )
            if not final_verdict.accepted:
                return {"error": f"sdb_rejected:{final_verdict.code}"}

            max_tokens = max(2000, min(int(max_steps or 6) * 2500, 16000))
            snapshot = await self._run(("snapshot", "--session", session_id, "--max-tokens", str(max_tokens)))
            text = _snapshot_text(snapshot)
            degraded = ["browserskill_snapshot_truncated"] if snapshot.get("truncated") else []
            if not text:
                return {"error": "browserskill_no_content", "degraded": degraded}
            return {
                "success": True,
                "text": text,
                "urls": [final_url],
                "source_url": final_url,
                "steps": 3,
                "degraded": degraded,
                "provider": "browserskill",
            }
        except BrowserSkillError as exc:
            return {"error": exc.code, "degraded": []}
        finally:
            if session_id:
                try:
                    await self._run(("session", "stop", session_id), timeout=10.0)
                except BrowserSkillError as exc:
                    logger.warning("BrowserSkill session cleanup failed (%s)", exc.code)


browser_skill = BrowserSkillClient()
