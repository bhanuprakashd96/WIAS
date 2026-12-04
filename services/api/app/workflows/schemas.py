from __future__ import annotations

from typing import Any, Protocol

from app.models import TaskSpec


BROWSER_TASK_TYPES = frozenset(
    {
        "authenticated_browse",
        "form_fill_and_upload",
        "booking_transactional",
        "ecommerce_order",
        "download_artifact",
    }
)

PAUSE_STATES = {
    "clarification": "waiting_input",
    "approval": "waiting_approval",
    "auth": "waiting_auth",
    "takeover": "waiting_auth",
    "expired": "waiting_expired",
}


def is_browser_task(task_type: str | None) -> bool:
    return (task_type or "").strip().lower() in BROWSER_TASK_TYPES


class WorkflowRuntime(Protocol):
    def launch(self) -> None: ...

    def start(self, run_id: str, task: TaskSpec) -> str: ...

    def pause(self, run_id: str) -> None: ...

    def resume(self, run_id: str, event: dict[str, Any] | None = None) -> None: ...

    def cancel(self, run_id: str) -> None: ...

    def close(self) -> None: ...


def task_payload(task: TaskSpec) -> dict[str, Any]:
    return task.model_dump(mode="json")
