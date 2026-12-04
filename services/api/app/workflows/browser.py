from __future__ import annotations

import json
from typing import Any

from app import db
from app.models import TaskSpec, new_id
from app.workflows.runtime import DBOSWorkflowRuntime, configure_stage_runner
from app.workflows.schemas import PAUSE_STATES, WorkflowRuntime, is_browser_task, task_payload


_RESUMABLE = {"waiting_input", "waiting_approval", "waiting_auth", "waiting_payment", "waiting_expired"}


class WorkflowManager:
    def __init__(self, runtime: WorkflowRuntime | None = None) -> None:
        self.runtime = runtime or DBOSWorkflowRuntime()

    def launch(self) -> None:
        self.runtime.launch()

    def close(self) -> None:
        self.runtime.close()

    def configure(self, stage_runner) -> None:
        configure_stage_runner(stage_runner)

    def start(self, task: TaskSpec, run_id: str | None = None) -> str:
        if not is_browser_task(task.task_type):
            raise ValueError("task is not a browser workflow")
        existing = db.get_browser_workflow(run_id) if run_id else None
        if existing:
            return existing["run_id"]
        run_id = run_id or new_id("run")
        if not db.get_run(run_id):
            db.create_run(run_id, task.question)
        db.create_browser_workflow(
            run_id=run_id,
            workflow_id=run_id,
            task_json=json.dumps(task_payload(task), allow_nan=False),
            idempotency_key=run_id,
        )
        workflow_id = self.runtime.start(run_id, task)
        db.update_browser_workflow(run_id, workflow_id=workflow_id)
        db.set_status(run_id, "running")
        db.append_event(run_id, "workflow.started", {"workflow_id": workflow_id, "task_type": task.task_type})
        return run_id

    def pause(self, run_id: str, reason: str) -> None:
        workflow = db.get_browser_workflow(run_id)
        if not workflow:
            raise KeyError(run_id)
        state = PAUSE_STATES.get(reason, "waiting_input")
        db.update_browser_workflow(run_id, state=state)
        db.set_status(run_id, state)
        self.runtime.pause(run_id)
        db.append_event(run_id, "workflow.paused", {"state": state, "reason": reason})

    def resume(self, run_id: str, event: dict[str, Any] | None = None) -> None:
        workflow = db.get_browser_workflow(run_id)
        if not workflow or workflow["state"] not in _RESUMABLE:
            raise ValueError("run is not resumable")
        task = json.loads(workflow["task_json"])
        inputs = task.setdefault("inputs", {})
        inputs.update((event or {}).get("inputs") or {})
        for key in ("execution_id", "live_state_hash", "booking_id", "reference"):
            if (event or {}).get(key) is not None:
                inputs[key] = event[key]
        if (event or {}).get("stage"):
            inputs["stage"] = event["stage"]
        db.update_browser_workflow(
            run_id,
            state="running",
            current_step=int(workflow["current_step"]) + 1,
            task_json=json.dumps(task, ensure_ascii=False),
        )
        db.set_status(run_id, "running")
        self.runtime.resume(run_id, event)
        db.append_event(run_id, "workflow.resumed", {"event": event or {}})

    def cancel(self, run_id: str) -> None:
        workflow = db.get_browser_workflow(run_id)
        if not workflow:
            raise KeyError(run_id)
        if workflow["dispatch_state"] in {"about_to_commit", "dispatched"}:
            db.update_browser_workflow(run_id, state="effect_unknown")
            db.set_status(run_id, "effect_unknown")
            db.append_event(run_id, "workflow.effect_unknown", {"dispatch_state": workflow["dispatch_state"]})
            return
        db.update_browser_workflow(run_id, state="cancelled")
        self.runtime.cancel(run_id)
        db.finish_run(run_id, "cancelled")
        db.append_event(run_id, "workflow.cancelled", {})

    def mark_dispatch(self, run_id: str, state: str) -> None:
        if state not in {"not_dispatched", "about_to_commit", "dispatched", "confirmed", "failed"}:
            raise ValueError("invalid dispatch state")
        db.update_browser_workflow(run_id, dispatch_state=state)
        db.append_event(run_id, "workflow.dispatch_state", {"dispatch_state": state})

    def status(self, run_id: str) -> dict[str, Any]:
        workflow = db.get_browser_workflow(run_id)
        if not workflow:
            raise KeyError(run_id)
        run = db.get_run(run_id) or {}
        return {**workflow, "run_status": run.get("status")}

    def recover_pending(self) -> list[str]:
        return [row["run_id"] for row in db.list_browser_workflows("running")]
