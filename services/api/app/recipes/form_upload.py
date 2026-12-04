from __future__ import annotations

import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.browser_sessions.playwright_actor import BrowserAction
from app.config import settings
from app.recipes.registry import RecipeContext, RecipeResult
from app.sdb import SDBProposal, sdb_verifier


def _state_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _form_state(context: RecipeContext, snapshot: str) -> str:
    return _state_hash(
        {
            "snapshot": snapshot,
            "name": context.inputs["name"],
            "email": context.inputs["email"],
            "attachment": context.artifacts.get_for_owner(str(context.inputs["upload_artifact_id"]), settings.local_owner_id).filename,
        }
    )


class FormUploadRecipe:
    def _base(self, context: RecipeContext) -> str:
        return str(context.inputs.get("fixture_origin") or settings.browser_fixture_origin).rstrip("/")

    def _snapshot(self, context: RecipeContext, observations: list[Any], target: str | None = None):
        observation = context.actor.execute(BrowserAction(kind="snapshot", target=target))
        observations.append(observation)
        if not observation.success:
            raise RuntimeError(observation.error or "form snapshot failed")
        return observation

    def _upload_artifact(self, context: RecipeContext):
        artifact = context.artifacts.get_for_owner(str(context.inputs["upload_artifact_id"]), settings.local_owner_id)
        if artifact.status != "released":
            raise RuntimeError("upload artifact is not released")
        return artifact

    def _agent_inspect(self, context: RecipeContext) -> None:
        if not settings.browser_use_sandbox_enabled or not context.cdp_url:
            return
        from app.browser_runner import run_browser_task

        start_url = f"{self._base(context)}/form"
        verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=start_url))
        if not verdict.accepted:
            context.event_emitter("agent.discovery_blocked", {"run_id": context.run_id, "code": verdict.code})
            return
        payload = {
            "session_id": context.session_id,
            "cdp_url": context.cdp_url,
            "base_url": settings.model_base_url,
            "api_key": settings.model_api_key,
            "model": settings.wis_default_model,
            "question": "Inspect this form and report its visible fields, required values, and submit action. Do not enter values or submit.",
            "start_url": start_url,
            "allowed_domains": [urlparse(start_url).hostname] if urlparse(start_url).hostname else [],
            "block_ip_addresses": urlparse(start_url).hostname not in {"127.0.0.1", "::1", "localhost"},
            "max_steps": 8,
            "agent_timeout": 45,
        }
        try:
            result = asyncio.run(run_browser_task("navigate", payload, timeout=70))
        except Exception as exc:  # noqa: BLE001 - optional discovery must not block the gated workflow
            context.event_emitter("agent.discovery_failed", {"run_id": context.run_id, "error": str(exc)[:240]})
            return
        context.event_emitter(
            "agent.form_inspection",
            {"run_id": context.run_id, "completed": bool(result.get("success")), "urls": (result.get("urls") or [])[:8]},
        )

    def _fill_and_upload(self, context: RecipeContext) -> None:
        context.actor.execute(BrowserAction(kind="fill", target="#name", value=str(context.inputs["name"])))
        context.actor.execute(BrowserAction(kind="fill", target="#email", value=str(context.inputs["email"])))
        artifact = self._upload_artifact(context)
        uploaded = context.actor.execute(BrowserAction(kind="upload", target="#resume", files=[artifact.file_path]))
        if not uploaded.success:
            raise RuntimeError(uploaded.error or "form upload failed")

    def run(self, context: RecipeContext) -> RecipeResult:
        stage = context.inputs.get("stage", "discover")
        observations: list[Any] = []
        base = self._base(context)
        if stage == "login":
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/login"))
            observation = self._snapshot(context, observations)
            if "Fixture login" in observation.snapshot:
                context.event_emitter("takeover.requested", {"run_id": context.run_id, "reason": "login"})
                return RecipeResult("waiting_auth", observations, next_event="takeover.requested")
            return RecipeResult("running", observations, next_event="recipe.resume")
        if stage == "discover":
            self._agent_inspect(context)
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/form"))
            self._fill_and_upload(context)
            observation = self._snapshot(context, observations)
            state_hash = _form_state(context, observation.snapshot)
            filename = self._upload_artifact(context).filename
            card = context.transaction_service.create_card(
                run_id=context.run_id,
                profile_id=context.profile_id,
                session_id=context.session_id,
                action_type="form_submit",
                method="POST",
                target_url=f"{base}/api/form/submit",
                live_state_hash=state_hash,
                request_hash="*",
                line_items=[{"description": "Form submission", "attachment": filename}],
                total="",
                currency="",
                form_preview={"name": context.inputs["name"], "email": context.inputs["email"], "attachment": filename},
            )
            context.event_emitter("action.card_created", {"run_id": context.run_id, "action_id": card.id})
            return RecipeResult("waiting_approval", observations, action_card_id=card.id, payload={"live_state_hash": state_hash})
        if stage == "commit":
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/form"))
            self._fill_and_upload(context)
            fresh = self._snapshot(context, observations)
            fresh_hash = _form_state(context, fresh.snapshot)

            def submitted() -> bool:
                waited = context.actor.execute(BrowserAction(kind="wait_url", value=f"{base}/form/confirmation*", timeout_ms=30_000))
                if not waited.success:
                    return False
                return "Form submitted" in context.actor.execute(BrowserAction(kind="snapshot")).snapshot

            execution = context.transaction_service.dispatch(
                context.inputs["execution_id"],
                context.actor,
                BrowserAction(kind="click", target="#submit-form"),
                current_state_hash=fresh_hash,
                postcondition=submitted,
            )
            if execution.state != "confirmed":
                return RecipeResult("effect_unknown", observations, execution_id=execution.id, next_event="reconcile.required")
            observation = self._snapshot(context, observations)
            if "Form submitted" not in observation.snapshot:
                return RecipeResult("effect_unknown", observations, execution_id=execution.id, next_event="reconcile.required")
            match = re.search(r"\b([a-f0-9]{16})\b", observation.snapshot)
            reference = match.group(1) if match else str(context.inputs.get("reference") or "")
            if not reference:
                return RecipeResult("effect_unknown", observations, execution_id=execution.id, next_event="reconcile.required")
            destination = Path(settings.data_dir) / "browser_downloads" / context.run_id / "receipt.txt"
            downloaded = context.actor.execute(BrowserAction(kind="download", target=f'a[href="/api/receipt/{reference}"]', path=str(destination)))
            if not downloaded.success:
                raise RuntimeError(downloaded.error or "receipt download failed")
            artifact = context.artifacts.capture_download(
                owner_id=settings.local_owner_id,
                run_id=context.run_id,
                source=destination,
                filename="receipt.txt",
                content_type="text/plain",
            )
            if not context.malware_scanner:
                raise RuntimeError("malware scanner is required")
            scan = context.malware_scanner.scan(destination)
            if not scan.clean or scan.infected:
                raise RuntimeError("receipt artifact did not pass malware scanning")
            artifact = context.artifacts.release(artifact.id, scan)
            return RecipeResult("succeeded", observations, execution_id=execution.id, artifact_ids=[artifact.id], payload={"reference": reference})
        raise ValueError(f"unknown form recipe stage: {stage}")
