from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from app import db
from app.artifacts import ArtifactStore
from app.browser_sessions.runtime_manager import browser_runtime_manager
from app.config import settings
from app.malware import MalwareScanner
from app.models import Answer, Coverage
from app.notifications import NotificationService, Reminder
from app.recipes import registry
from app.recipes.registry import RecipeContext, RecipeResult
from app.secure_inputs import SecureInputStore
from app.transactions import TransactionService


_artifacts = ArtifactStore()
_scanner = MalwareScanner()
_secure_inputs = SecureInputStore()
_transactions = TransactionService(owner_id=settings.local_owner_id)
_notifications = NotificationService()


def _state(status: str) -> str:
    return {
        "waiting_approval": "waiting_approval",
        "waiting_auth": "waiting_auth",
        "waiting_payment": "waiting_payment",
        "waiting_input": "waiting_input",
        "effect_unknown": "effect_unknown",
        "succeeded": "succeeded",
        "failed": "failed",
        "cancelled": "cancelled",
    }.get(status, "running")


def _answer(run_id: str, task: dict[str, Any], result: Any, context: Any) -> Answer:
    collection: dict[str, Any] = {
        "task_type": task.get("task_type"),
        "browser_session": {"session_id": context.lease.session_id, "headless": context.handle.headless},
        "recipe_status": result.status,
        "artifact_ids": list(result.artifact_ids),
    }
    if result.action_card_id:
        collection["action_card"] = db.get_action_card(result.action_card_id)
    if result.execution_id:
        collection["execution"] = db.get_execution(result.execution_id)
    if result.payload:
        collection["recipe_payload"] = result.payload
    if result.next_event:
        collection["next_event"] = result.next_event
    return Answer(
        title="Browser action in progress" if result.status not in {"succeeded", "failed"} else "Browser action finished",
        query_type=str(task.get("task_type") or "browser_action"),
        tldr=f"Browser workflow is {result.status}.",
        next_steps=[result.next_event] if result.next_event else [],
        degraded=[] if result.status == "succeeded" else [result.status],
        coverage=Coverage(),
        collection=collection,
        run_id=run_id,
        action_required=collection if result.status != "succeeded" else None,
    )


def run_stage(run_id: str, task: dict[str, Any]) -> dict[str, Any]:
    workflow = db.get_browser_workflow(run_id)
    if not workflow:
        raise KeyError(run_id)
    task_type = str(task.get("task_type") or "")
    inputs = task.setdefault("inputs", {})
    required = {
        "booking_transactional": ["city", "movie", "showtime", "seats"],
        "form_fill_and_upload": ["name", "email", "upload_artifact_id"],
    }.get(task_type, [])
    missing = [key for key in required if not inputs.get(key)]
    if missing:
        answer = Answer(
            title="Waiting for user input",
            query_type=task_type,
            tldr="More details are required before the browser action can continue.",
            next_steps=missing,
            degraded=["waiting_input"],
            coverage=Coverage(gaps=missing),
            collection={"task_type": task_type, "clarification": {"message": ", ".join(missing)}},
            run_id=run_id,
        )
        db.update_browser_workflow(run_id, state="waiting_input", task_json=json.dumps(task, ensure_ascii=False))
        db.set_status(run_id, "waiting_input")
        db.save_run_answer(run_id, answer.model_dump(mode="json"))
        result = RecipeResult("waiting_input", next_event="clarification.required")
        db.append_event(run_id, "clarification.required", {"missing": missing})
        return {"status": "waiting_input", "task": task, "result": asdict(result)}
    recipe = registry.get(task_type)
    profile_id = str(inputs.get("profile_id") or task.get("profile_id") or "")
    if not profile_id:
        domain = urlsplit(settings.browser_fixture_origin).hostname or "127.0.0.1"
        profile = browser_runtime_manager.create_profile(domain, "WIS managed profile", retain=True)
        profile_id = profile.id
        inputs["profile_id"] = profile_id
    session_id = inputs.get("session_id")
    if session_id:
        context = browser_runtime_manager.get(str(session_id))
    else:
        context = browser_runtime_manager.open(profile_id, run_id, headless=bool(inputs.get("headless", False)))
        inputs["session_id"] = context.lease.session_id
    secure_values: dict[str, str] = {}
    if task.get("secure_input_id"):
        secure_values = _secure_inputs.get(str(task["secure_input_id"]), settings.local_owner_id)
    recipe_context = RecipeContext(
        run_id=run_id,
        profile_id=profile_id,
        session_id=context.lease.session_id,
        lease=context.lease,
        actor=context.actor,
        guard=context.guard_handle,
        secure_inputs=secure_values,
        artifacts=_artifacts,
        transaction_service=_transactions,
        event_emitter=lambda event_type, payload: db.append_event(run_id, event_type, payload),
        inputs=inputs,
        malware_scanner=_scanner,
        cdp_url=context.handle.cdp_url,
    )
    result = recipe.run(recipe_context)
    state = _state(result.status)
    db.update_browser_workflow(
        run_id,
        state=state,
        current_step=int(workflow["current_step"]) + 1,
        task_json=json.dumps(task, ensure_ascii=False),
    )
    answer = _answer(run_id, task, result, context)
    if state in {"succeeded", "failed", "cancelled"}:
        db.finish_run(run_id, state, answer.model_dump(mode="json"))
        browser_runtime_manager.release(context.lease.session_id)
        if task.get("secure_input_id"):
            _secure_inputs.delete(str(task["secure_input_id"]), settings.local_owner_id)
    else:
        db.save_run_answer(run_id, answer.model_dump(mode="json"))
        db.set_status(run_id, state)
    if result.next_event == "payment.reminder_requested":
        due = datetime.now(timezone.utc) + timedelta(minutes=5)
        _notifications.schedule(
            Reminder(
                owner_id=settings.local_owner_id,
                run_id=run_id,
                kind="payment_due",
                due_at=due.isoformat(),
                dedupe_key=f"{run_id}:payment_due",
                payload={"message": "Complete payment for the held seats in the live browser."},
            )
        )
    db.append_event(run_id, "workflow.stage_completed", {"status": result.status, "next_event": result.next_event})
    return {"status": result.status, "task": task, "result": asdict(result)}
