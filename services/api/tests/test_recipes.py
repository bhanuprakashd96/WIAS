from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.browser_sessions.playwright_actor import BrowserAction, Observation
from app.malware import ScanResult
from app.recipes.booking import BookingRecipe
from app.recipes.form_upload import FormUploadRecipe
from app.recipes import registry as default_registry
from app.recipes.registry import RecipeContext, RecipeRegistry


class FakeActor:
    def __init__(self) -> None:
        self.actions = []
        self.url = "about:blank"
        self.snapshot_text = ""

    def execute(self, action: BrowserAction) -> Observation:
        self.actions.append(action)
        if action.kind == "navigate":
            self.url = action.url or "about:blank"
        if action.kind == "snapshot":
            return Observation(True, self.url, self.snapshot_text, None, None, True)
        return Observation(True, self.url, "", None, None, True)


class FakeTransactions:
    def __init__(self) -> None:
        self.cards = []
        self.dispatches = []

    def create_card(self, **kwargs):
        self.cards.append(kwargs)
        return SimpleNamespace(id="card_1", idempotency_key="idem_1")

    def dispatch(self, execution_id, actor, action, current_state_hash, postcondition=None):
        self.dispatches.append((execution_id, action, current_state_hash))
        return SimpleNamespace(id=execution_id, state="confirmed")


class FakeArtifacts:
    def __init__(self) -> None:
        self.created = []
        self.upload = SimpleNamespace(id="upl_1", filename="resume.txt", file_path="/tmp/resume.txt", status="released")

    def get_for_owner(self, artifact_id, owner_id):
        if artifact_id != self.upload.id:
            raise KeyError(artifact_id)
        return self.upload

    def release(self, artifact_id, scan_result):
        return SimpleNamespace(id=artifact_id, filename="receipt.txt", status="released")

    def capture_download(self, **kwargs):
        artifact = SimpleNamespace(id="art_1", filename=kwargs.get("filename", "ticket.txt"), status="released")
        self.created.append(artifact)
        return artifact


class FakeEvents:
    def __init__(self) -> None:
        self.events = []

    def __call__(self, event_type, payload):
        self.events.append((event_type, payload))


@pytest.fixture
def context():
    actor = FakeActor()
    transactions = FakeTransactions()
    artifacts = FakeArtifacts()
    events = FakeEvents()
    return RecipeContext(
        run_id="run_1",
        profile_id="bprof_1",
        session_id="bsess_1",
        lease=SimpleNamespace(session_id="bsess_1"),
        actor=actor,
        guard=SimpleNamespace(),
        secure_inputs={},
        artifacts=artifacts,
        transaction_service=transactions,
        event_emitter=events,
            inputs={"stage": "discover", "city": "Hyderabad", "movie": "Example Movie", "showtime": "18:00", "seats": ["A1", "A2"]},
            malware_scanner=SimpleNamespace(scan=lambda _path: ScanResult(True, False, None, 0)),
        )


def test_booking_proposes_seats_before_any_hold(context) -> None:
    result = BookingRecipe().run(context)

    assert result.status == "waiting_approval"
    assert result.action_card_id == "card_1"
    assert context.transaction_service.cards[0]["line_items"][0]["seats"] == ["A1", "A2"]
    assert not any(action.kind == "click" and action.target == "#hold" for action in context.actor.actions)


def test_booking_commit_dispatches_approved_hold_and_stops_before_payment(context) -> None:
    context.inputs.update({"stage": "commit", "card_id": "card_1", "execution_id": "exec_1", "live_state_hash": "state_1"})

    result = BookingRecipe().run(context)

    assert result.status == "waiting_payment"
    assert result.execution_id == "exec_1"
    assert context.transaction_service.dispatches[0][1].target == "#hold"
    assert not any(action.kind == "click" and action.target == "#pay" for action in context.actor.actions)


def test_booking_login_page_requests_takeover(context) -> None:
    context.inputs["stage"] = "login"
    context.actor.url = "http://127.0.0.1:8765/login"
    context.actor.snapshot_text = "Fixture login Send OTP Verify OTP"

    result = BookingRecipe().run(context)

    assert result.status == "waiting_auth"
    assert result.next_event == "takeover.requested"


def test_form_upload_is_verified_before_submission_card(context, tmp_path) -> None:
    upload = tmp_path / "resume.txt"
    upload.write_text("fixture resume")
    context.inputs.update({"stage": "discover", "name": "Ada", "email": "ada@example.com", "upload_artifact_id": "upl_1"})

    result = FormUploadRecipe().run(context)

    assert result.status == "waiting_approval"
    assert any(action.kind == "upload" and action.target == "#resume" for action in context.actor.actions)
    assert not any(action.kind == "click" and action.target == "#submit-form" for action in context.actor.actions)
    assert context.transaction_service.cards[0]["form_preview"]["attachment"] == "resume.txt"


def test_form_commit_dispatches_and_captures_receipt(context, tmp_path) -> None:
    upload = tmp_path / "resume.txt"
    upload.write_text("fixture resume")
    context.inputs.update({"stage": "commit", "execution_id": "exec_1", "live_state_hash": "state_form", "reference": "ref_1", "name": "Ada", "email": "ada@example.com", "upload_artifact_id": "upl_1"})
    context.actor.url = "http://127.0.0.1:8765/form/confirmation?reference=ref_1"
    context.actor.snapshot_text = "Form submitted ref_1 Download receipt"

    result = FormUploadRecipe().run(context)

    assert result.status == "succeeded"
    assert result.artifact_ids == ["art_1"]
    assert context.transaction_service.dispatches[0][1].target == "#submit-form"


def test_registry_routes_known_task_types() -> None:
    assert isinstance(default_registry.get("booking_transactional"), BookingRecipe)
    assert isinstance(default_registry.get("form_fill_and_upload"), FormUploadRecipe)
    with pytest.raises(KeyError):
        default_registry.get("research_qa")
