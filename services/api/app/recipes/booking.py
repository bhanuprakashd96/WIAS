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


def _booking_state(context: RecipeContext, snapshot: str) -> str:
    return _state_hash(
        {
            "snapshot": snapshot,
            "city": context.inputs["city"],
            "movie": context.inputs["movie"],
            "showtime": context.inputs["showtime"],
            "seats": list(context.inputs["seats"]),
        }
    )


class BookingRecipe:
    def _base(self, context: RecipeContext) -> str:
        return str(context.inputs.get("fixture_origin") or settings.browser_fixture_origin).rstrip("/")

    def _snapshot(self, context: RecipeContext, observations: list[Any], target: str | None = None):
        observation = context.actor.execute(BrowserAction(kind="snapshot", target=target))
        observations.append(observation)
        if not observation.success:
            raise RuntimeError(observation.error or "booking snapshot failed")
        return observation

    def _agent_discover(self, context: RecipeContext) -> dict[str, Any] | None:
        """Use Browser-Use for task-specific discovery before the gated action step.

        The agent receives a scoped CDP URL and a NetworkGuard proxy. It may
        inspect booking options but never commits; the recipe's ActionCard
        remains the only path to a state-changing operation.
        """
        if not settings.browser_use_sandbox_enabled or not context.cdp_url:
            return None
        from app.browser_runner import run_browser_task

        target = (context.inputs.get("target_origin") or self._base(context)).rstrip("/")
        start_url = f"{target}/booking"
        verdict = sdb_verifier.verify(SDBProposal(verb="navigate", url=start_url))
        if not verdict.accepted:
            context.event_emitter("agent.discovery_blocked", {"run_id": context.run_id, "code": verdict.code})
            return None
        payload = {
            "session_id": context.session_id,
            "cdp_url": context.cdp_url,
            "base_url": settings.model_base_url,
            "api_key": settings.model_api_key,
            "model": settings.wis_default_model,
            "question": (
                f"Find available booking options for {context.inputs.get('movie')} "
                f"in {context.inputs.get('city')} at {target}."
            ),
            "start_url": start_url,
            "allowed_domains": [urlparse(target).hostname] if urlparse(target).hostname else [],
            "block_ip_addresses": urlparse(target).hostname not in {"127.0.0.1", "::1", "localhost"},
            "agent_timeout": 90,
            "max_steps": int(context.inputs.get("agent_max_steps", 10)),
        }
        try:
            result = asyncio.run(run_browser_task("navigate", payload, timeout=120))
        except Exception as exc:  # pragma: no cover - observability only
            context.event_emitter(
                "agent.discovery_failed", {"run_id": context.run_id, "error": str(exc)}
            )
            return None
        context.event_emitter("agent.discovery", {"run_id": context.run_id, "result": result})
        return result

    def run(self, context: RecipeContext) -> RecipeResult:
        stage = context.inputs.get("stage", "discover")
        observations: list[Any] = []
        base = self._base(context)
        if stage == "discover":
            self._agent_discover(context)
        if stage == "login":
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/login"))
            observation = self._snapshot(context, observations)
            if "Fixture login" in observation.snapshot:
                context.event_emitter("takeover.requested", {"run_id": context.run_id, "reason": "login"})
                return RecipeResult("waiting_auth", observations, next_event="takeover.requested")
            return RecipeResult("running", observations, next_event="recipe.resume")
        if stage == "discover":
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/booking"))
            context.actor.execute(BrowserAction(kind="fill", target="#city", value=str(context.inputs["city"])))
            context.actor.execute(BrowserAction(kind="select", target="#movie", value=str(context.inputs["movie"])))
            context.actor.execute(BrowserAction(kind="select", target="#showtime", value=str(context.inputs["showtime"])))
            for seat in context.inputs["seats"]:
                context.actor.execute(BrowserAction(kind="click", target=f'.seat[data-seat="{seat}"]'))
            observation = self._snapshot(context, observations)
            state_hash = _booking_state(context, observation.snapshot)
            request_payload = {"movie": context.inputs["movie"], "showtime": context.inputs["showtime"], "seats": list(context.inputs["seats"])}
            request_hash = hashlib.sha256(json.dumps(request_payload, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
            card = context.transaction_service.create_card(
                run_id=context.run_id,
                profile_id=context.profile_id,
                session_id=context.session_id,
                action_type="seat_hold",
                method="POST",
                target_url=f"{base}/api/hold",
                live_state_hash=state_hash,
                request_hash=request_hash,
                line_items=[{"description": f"{context.inputs['movie']} at {context.inputs['showtime']}", "seats": list(context.inputs["seats"])}],
                total="500",
                currency="INR",
                form_preview={"city": context.inputs["city"], "movie": context.inputs["movie"], "showtime": context.inputs["showtime"], "seats": list(context.inputs["seats"])},
            )
            context.event_emitter("action.card_created", {"run_id": context.run_id, "action_id": card.id})
            return RecipeResult("waiting_approval", observations, action_card_id=card.id, payload={"live_state_hash": state_hash})
        if stage == "commit":
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/booking"))
            context.actor.execute(BrowserAction(kind="fill", target="#city", value=str(context.inputs["city"])))
            context.actor.execute(BrowserAction(kind="select", target="#movie", value=str(context.inputs["movie"])))
            context.actor.execute(BrowserAction(kind="select", target="#showtime", value=str(context.inputs["showtime"])))
            for seat in context.inputs["seats"]:
                context.actor.execute(BrowserAction(kind="click", target=f'.seat[data-seat="{seat}"]'))
            fresh = self._snapshot(context, observations)
            fresh_hash = _booking_state(context, fresh.snapshot)

            def hold_ready() -> bool:
                waited = context.actor.execute(BrowserAction(kind="wait_url", value=f"{base}/booking/checkout*", timeout_ms=30_000))
                if not waited.success:
                    return False
                checkout = context.actor.execute(BrowserAction(kind="snapshot"))
                return "Hold:" in checkout.snapshot and bool(re.search(r"Hold:\s*([a-f0-9]+)", checkout.snapshot))

            execution = context.transaction_service.dispatch(
                context.inputs["execution_id"],
                context.actor,
                BrowserAction(kind="click", target="#hold"),
                current_state_hash=fresh_hash,
                postcondition=hold_ready,
            )
            if execution.state != "confirmed":
                return RecipeResult("effect_unknown", observations, execution_id=execution.id, next_event="reconcile.required")
            checkout = self._snapshot(context, observations)
            match = re.search(r"Hold:\s*([a-f0-9]+)", checkout.snapshot)
            context.event_emitter("payment.reminder_requested", {"run_id": context.run_id, "execution_id": execution.id})
            return RecipeResult(
                "waiting_payment",
                observations,
                execution_id=execution.id,
                next_event="payment.reminder_requested",
                payload={"hold_id": match.group(1) if match else None},
            )
        if stage == "confirm":
            booking_id = str(context.inputs["booking_id"])
            context.actor.execute(BrowserAction(kind="navigate", url=f"{base}/booking/confirmation?booking_id={booking_id}"))
            observation = self._snapshot(context, observations)
            if booking_id not in observation.snapshot:
                return RecipeResult("effect_unknown", observations, next_event="reconcile.required")
            destination = Path(settings.data_dir) / "browser_downloads" / context.run_id / "ticket.txt"
            downloaded = context.actor.execute(BrowserAction(kind="download", target=f'a[href="/api/ticket/{booking_id}"]', path=str(destination)))
            if not downloaded.success:
                raise RuntimeError(downloaded.error or "ticket download failed")
            artifact = context.artifacts.capture_download(
                owner_id=settings.local_owner_id,
                run_id=context.run_id,
                source=destination,
                filename="ticket.txt",
                content_type="text/plain",
            )
            if not context.malware_scanner:
                raise RuntimeError("malware scanner is required")
            scan = context.malware_scanner.scan(destination)
            if not scan.clean or scan.infected:
                raise RuntimeError("ticket artifact did not pass malware scanning")
            artifact = context.artifacts.release(artifact.id, scan)
            return RecipeResult("succeeded", observations, artifact_ids=[artifact.id], payload={"booking_id": booking_id})
        raise ValueError(f"unknown booking recipe stage: {stage}")
