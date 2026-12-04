from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from dbos import DBOS, SetWorkflowID

from app import db
from app.config import settings
from app.models import Answer, Coverage, TaskSpec


_TOPIC_PREFIX = "wis:browser-workflow"
_stage_runner: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None


def configure_stage_runner(runner: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
    global _stage_runner
    _stage_runner = runner


@DBOS.step()
def _execute_stage(run_id: str, task: dict[str, Any]) -> dict[str, Any]:
    if _stage_runner is None:
        raise RuntimeError("browser recipe stage runner is not configured")
    return _stage_runner(run_id, task)


@DBOS.workflow()
def _browser_workflow(run_id: str, task: dict[str, Any]) -> dict[str, Any]:
    current_task = task
    while True:
        try:
            result = _execute_stage(run_id, current_task)
        except Exception as exc:
            error_msg = str(exc) or type(exc).__name__
            if error_msg == "xvfb_unavailable":
                error_msg = "Headed browser display (Xvfb) is unavailable on this host."
            task_type = str(current_task.get("task_type") or "browser_workflow")
            answer = Answer(
                title="Browser workflow could not run",
                query_type=task_type,
                tldr=f"The browser workflow failed before completing: {error_msg}",
                next_steps=[
                    "Check runtime readiness via /v1/health (chrome, xvfb, playwright, mitmproxy, malware_scanner).",
                    "If you want showtimes, theatres, or ticket pricing information instead of live checkout, ask WIS to research options on the web.",
                ],
                degraded=["workflow_failed", error_msg],
                coverage=Coverage(gaps=[error_msg]),
                run_id=run_id,
            )
            answer_dict = answer.model_dump(mode="json")
            db.update_browser_workflow(run_id, state="failed")
            db.finish_run(run_id, "failed", answer_dict, error=error_msg)
            db.append_event(run_id, "run.failed", {"error": error_msg, "task_type": task_type})
            db.append_event(run_id, "answer.ready", answer_dict)
            db.append_event(run_id, "run.finished", {"status": "failed", "error": error_msg, "task_type": task_type})
            return {"status": "failed", "error": error_msg, "task": current_task}
        current_task = result.get("task") or current_task
        if result.get("status") in {"succeeded", "failed", "cancelled"}:
            return result
        while True:
            time.sleep(0.25)
            workflow = db.get_browser_workflow(run_id)
            if not workflow:
                return {"status": "failed"}
            if workflow["state"] == "cancelled":
                return {"status": "cancelled"}
            if workflow["state"] == "running":
                current_task = json.loads(workflow["task_json"])
                break


class DBOSWorkflowRuntime:
    def __init__(self, database_path: str | None = None) -> None:
        self.database_path = database_path or settings.browser_workflow_db_path
        self._launched = False

    def launch(self) -> None:
        if self._launched:
            return
        path = Path(self.database_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        DBOS(
            config={
                "name": "wis-browser-workflows",
                "application_version": "0.1.0",
                "system_database_url": f"sqlite:///{path}",
            }
        )
        DBOS.launch()
        self._launched = True

    def start(self, run_id: str, task: TaskSpec) -> str:
        self.launch()
        with SetWorkflowID(run_id):
            handle = DBOS.start_workflow(_browser_workflow, run_id, task.model_dump(mode="json"))
        return handle.workflow_id

    def _send(self, run_id: str, event: dict[str, Any]) -> None:
        self.launch()
        DBOS.send(run_id, event, topic=f"{_TOPIC_PREFIX}:{run_id}")

    def pause(self, run_id: str) -> None:
        self._send(run_id, {"type": "pause"})

    def resume(self, run_id: str, event: dict[str, Any] | None = None) -> None:
        self._send(run_id, {"type": "resume", "inputs": (event or {}).get("inputs") or {}, "stage": (event or {}).get("stage")})

    def cancel(self, run_id: str) -> None:
        self._send(run_id, {"type": "cancel"})

    def close(self) -> None:
        if self._launched:
            DBOS.destroy()
            self._launched = False
