from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import db
from .browser_hardening import install_write_interceptor
from .config import settings
from .models import new_id
from .sdb import SDBProposal, sdb_verifier
from .session_pool import session_pool

class ActuatorSubagent:
    """Supervised browser actuator glue; writes require signed SDB ActionCard approval."""

    async def set_input_files(self, page: Any, upload_id: str, selector: str, session_id: str | None = None) -> dict[str, Any]:
        record = db.get_upload(upload_id)
        if not record:
            raise ValueError("upload not found")
        if session_id and record["session_id"] != session_id:
            raise ValueError("upload does not belong to session")
        path = Path(str(record["file_path"] or "")).resolve()
        uploads_root = (Path(settings.data_dir) / "uploads").resolve()
        if uploads_root not in path.parents or not path.is_file():
            raise ValueError("upload path outside uploads root or missing")
        await page.set_input_files(selector, [str(path)])
        return {"upload_id": upload_id, "filename": record["filename"], "sha256": record["sha256"], "selector": selector}

    async def attach_write_guard(self, context: Any, session_id: str, blocked_log: list[dict[str, str]] | None = None) -> None:
        await install_write_interceptor(
            context,
            lambda method, url: session_pool.is_write_unlocked(session_id, method, url),
            blocked_log,
        )

    def ask_human(
        self,
        run_id: str,
        question: str,
        *,
        kind: str = "input",
        choices: list[str] | None = None,
        requires_file: bool = False,
        step_idx: int = 0,
        current_url: str = "",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "type": "clarification_request",
            "kind": kind,
            "question": question,
            "choices": list(choices or []),
            "requires_file": requires_file,
            "upload_endpoint": "/v1/uploads",
            "resume_endpoint": f"/v1/runs/{run_id}/resume",
            "session_id": session_id or run_id,
        }
        db.set_status(run_id, "waiting_input")
        db.append_event(run_id, "clarification.requested", payload)
        db.save_checkpoint(run_id, step_idx, "form_fill_and_upload", "ActuatorSubagent", {"pending": payload}, current_url=current_url)
        return payload

    def request_takeover(
        self,
        run_id: str,
        reason: str,
        *,
        current_url: str = "",
        session_id: str | None = None,
        step_idx: int = 0,
    ) -> dict[str, Any]:
        key = session_id or run_id
        info = session_pool.get(key)
        payload = {
            "type": "takeover_request",
            "reason": reason,
            "current_url": current_url,
            "session_id": key,
            "live_view_url": info.live_view_url if info else None,
            "resume_endpoint": f"/v1/runs/{run_id}/resume",
            "secrets_policy": "Passwords, passkeys, 2FA codes, CVVs, and CAPTCHA answers are entered directly by the user; never sent to LLMs.",
        }
        db.set_status(run_id, "waiting_auth")
        db.append_event(run_id, "takeover.requested", payload)
        db.save_checkpoint(run_id, step_idx, "booking_transactional", "ActuatorSubagent", {"pending": payload}, current_url=current_url)
        return payload

    def propose_write_action(
        self,
        run_id: str,
        *,
        verb: str,
        url: str,
        params: dict[str, Any] | None = None,
        summary: str = "",
        line_items: list[dict[str, Any]] | None = None,
        total_cost: str = "",
        provider: str | None = None,
        screenshot_path: str | None = None,
        screenshot: str | None = None,
        session_id: str | None = None,
        step_idx: int = 0,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        proposal = SDBProposal(
            verb=verb,
            url=url,
            params=dict(params or {}),
            autonomy="A3",
            idempotency_key=idempotency_key or f"{run_id}:{step_idx}:{verb}:{url}",
        )
        action_id = new_id("act")
        provider_name = provider or urlparse(url).hostname or url
        items = list(line_items or [])
        record = db.create_action_approval(
            action_id=action_id,
            run_id=run_id,
            verb=verb,
            url=url,
            provider=provider_name,
            summary=summary,
            line_items=items,
            total_cost=total_cost,
            params=proposal.params,
            params_hash=proposal.params_hash,
            screenshot_path=screenshot_path or "",
        )
        card = sdb_verifier.build_action_card(proposal, screenshot=screenshot or screenshot_path, summary=summary, items=items, total_cost=total_cost)
        payload = {
            "type": "action_card",
            "action_id": action_id,
            "approval_endpoint": f"/v1/runs/{run_id}/approve",
            "session_id": session_id or run_id,
            **record,
            **card,
            "status": "pending",
        }
        db.set_status(run_id, "waiting_approval")
        db.append_event(run_id, "action.pending", payload)
        db.save_checkpoint(
            run_id,
            step_idx,
            "booking_transactional",
            "ActuatorSubagent",
            {
                "pending": payload,
                "proposal": {
                    "verb": proposal.verb,
                    "url": proposal.url,
                    "params": proposal.params,
                    "autonomy": proposal.autonomy,
                    "idempotency_key": proposal.idempotency_key,
                },
            },
            current_url=url,
            screenshot_path=screenshot_path or "",
        )
        return payload

actuator = ActuatorSubagent()
