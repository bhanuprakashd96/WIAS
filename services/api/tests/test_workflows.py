from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app import engine as engine_module
from app import routes
from app.main import app
from app.models import TaskSpec
from app.models import ViewSpec
from app.task_classifier import TaskClassification
from app.workflows import WorkflowManager
from app.workflows.schemas import is_browser_task


@dataclass
class FakeRuntime:
    calls: list[tuple[str, str, str | None]] = field(default_factory=list)

    def launch(self) -> None:
        self.calls.append(("launch", "", None))

    def start(self, run_id: str, task: TaskSpec) -> str:
        self.calls.append(("start", run_id, task.task_type))
        return f"wf_{run_id}"

    def pause(self, run_id: str) -> None:
        self.calls.append(("pause", run_id, None))

    def resume(self, run_id: str, event: dict | None = None) -> None:
        self.calls.append(("resume", run_id, None))

    def cancel(self, run_id: str) -> None:
        self.calls.append(("cancel", run_id, None))

    def close(self) -> None:
        self.calls.append(("close", "", None))


@pytest.fixture
def workflow_manager(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'workflow-test.db'}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    runtime = FakeRuntime()
    return WorkflowManager(runtime=runtime), runtime


def test_start_persists_full_browser_task_spec(workflow_manager) -> None:
    manager, runtime = workflow_manager
    task = TaskSpec(
        question="Book two movie tickets today",
        task_type="booking_transactional",
        upload_ids=["upl_resume"],
        session_id="chat_1",
    )

    run_id = manager.start(task)
    stored = db.get_browser_workflow(run_id)

    assert stored["run_id"] == run_id
    assert stored["workflow_id"] == f"wf_{run_id}"
    assert stored["state"] == "running"
    assert json.loads(stored["task_json"])["upload_ids"] == ["upl_resume"]
    assert json.loads(stored["task_json"])["session_id"] == "chat_1"
    assert ("start", run_id, "booking_transactional") in runtime.calls


def test_pause_and_resume_are_durable_state_transitions(workflow_manager) -> None:
    manager, runtime = workflow_manager
    run_id = manager.start(TaskSpec(question="Fill this form", task_type="form_fill_and_upload"))

    manager.pause(run_id, "clarification")
    assert manager.status(run_id)["state"] == "waiting_input"
    assert manager.status(run_id)["run_status"] == "waiting_input"

    manager.resume(run_id, {"answer": "Use my saved details"})
    assert manager.status(run_id)["state"] == "running"
    assert ("resume", run_id, None) in runtime.calls


def test_cancel_before_dispatch_is_terminal(workflow_manager) -> None:
    manager, runtime = workflow_manager
    run_id = manager.start(TaskSpec(question="Book a ticket", task_type="booking_transactional"))

    manager.cancel(run_id)

    assert manager.status(run_id)["state"] == "cancelled"
    assert manager.status(run_id)["run_status"] == "cancelled"
    assert ("cancel", run_id, None) in runtime.calls


def test_cancel_after_dispatch_becomes_effect_unknown(workflow_manager) -> None:
    manager, runtime = workflow_manager
    run_id = manager.start(TaskSpec(question="Book a ticket", task_type="booking_transactional"))
    manager.mark_dispatch(run_id, "dispatched")

    manager.cancel(run_id)

    assert manager.status(run_id)["state"] == "effect_unknown"
    assert manager.status(run_id)["dispatch_state"] == "dispatched"
    assert ("cancel", run_id, None) not in runtime.calls


def test_new_manager_recovers_persisted_workflow_state(workflow_manager) -> None:
    manager, _runtime = workflow_manager
    run_id = manager.start(TaskSpec(question="Book a ticket", task_type="booking_transactional"))
    manager.pause(run_id, "approval")

    recovered = WorkflowManager(runtime=FakeRuntime())

    assert recovered.status(run_id)["state"] == "waiting_approval"
    assert recovered.status(run_id)["current_step"] == 0


def test_research_tasks_do_not_require_browser_workflows() -> None:
    assert is_browser_task("research_qa") is False
    assert is_browser_task("scrape_to_md") is False
    assert is_browser_task("booking_transactional") is True
    assert is_browser_task("form_fill_and_upload") is True


@pytest.mark.asyncio
async def test_browser_automation_task_uses_browser_use_and_returns_observed_sources(workflow_manager, monkeypatch) -> None:
    run_id = "run_browser_automation"
    question = "Submit the public feedback form at https://example.com/feedback"
    db.create_run(run_id, question)
    classification = TaskClassification(
        task_type="browser_automation",
        skill_name="browser-skill",
        confidence=0.98,
        target_urls=["https://example.com/feedback"],
        requires_write=True,
    )
    structure = {
        "query_type": "research",
        "sections": ["direct_answer", "findings"],
        "visualizations": [],
        "views": [
            ViewSpec(type="narrative", title="Observed result", priority=0),
            ViewSpec(type="evidence", title="Visited pages", priority=1),
        ],
    }
    monkeypatch.setattr(engine_module.intent, "classify", AsyncMock(return_value={"allowed": True}))
    monkeypatch.setattr(engine_module.planner_agent, "plan_structure", AsyncMock(return_value=structure))
    monkeypatch.setattr(engine_module.safety, "scan", AsyncMock(return_value=(True, "")))
    browser_run = AsyncMock(
        return_value={
            "success": True,
            "status": "completed",
            "summary": "The page lists two plans.",
            "findings": [{"title": "Submission", "detail": "Feedback form submission is confirmed.", "url": "https://example.com/feedback"}],
            "urls": ["https://example.com/feedback"],
            "steps": 4,
            "limitations": [],
        }
    )
    monkeypatch.setattr("app.browser_runner.run_browser_task", browser_run)

    await engine_module.engine._run(run_id, TaskSpec(question=question), classification)

    run = db.get_run(run_id)
    assert browser_run.await_count == 1
    assert browser_run.await_args.args[1]["allow_writes"] is True
    assert run["status"] == "succeeded"
    answer = run["answer"]
    assert answer["query_type"] == "browser_automation"
    assert answer["sources"][0]["url"] == "https://example.com/feedback"
    assert "submission is confirmed" in answer["sections"][1]["bullets"][0]
    assert [view["type"] for view in answer["views"]] == ["narrative", "evidence"]


@pytest.mark.asyncio
async def test_engine_routes_booking_classification_to_workflow(workflow_manager, monkeypatch) -> None:
    _manager, _runtime = workflow_manager
    run_id = "run_engine_booking"
    db.create_run(run_id, "Book a movie ticket")
    task = TaskSpec(question="Book a movie ticket", task_type="booking_transactional")
    classification = TaskClassification(
        task_type="booking_transactional",
        skill_name="booking-checkout-hitl",
        confidence=0.99,
        requires_write=True,
    )
    workflow = SimpleNamespace(start=MagicMock(return_value=run_id))
    monkeypatch.setattr(engine_module, "workflow_manager", workflow)
    monkeypatch.setattr(engine_module.planner, "plan", AsyncMock(return_value=[]))
    monkeypatch.setattr(engine_module.intent, "classify", AsyncMock(return_value={"allowed": True}))
    monkeypatch.setattr(engine_module.task_classifier, "classify", AsyncMock(return_value=classification))

    await engine_module.engine._run(run_id, task)

    workflow.start.assert_called_once()


def test_resume_and_cancel_routes_use_workflow_manager(workflow_manager, monkeypatch) -> None:
    manager, _runtime = workflow_manager
    run_id = manager.start(TaskSpec(question="Book a ticket", task_type="booking_transactional"))
    manager.pause(run_id, "clarification")
    monkeypatch.setattr(routes, "workflow_manager", manager)
    client = TestClient(app)

    resumed = client.post(f"/v1/runs/{run_id}/resume", json={"answer": "Use my saved details"})
    assert resumed.status_code == 200
    assert manager.status(run_id)["state"] == "running"

    cancelled = client.post(f"/v1/runs/{run_id}/cancel")
    assert cancelled.status_code == 200
    assert manager.status(run_id)["state"] == "cancelled"
