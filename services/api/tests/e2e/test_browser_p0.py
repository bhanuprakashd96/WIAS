from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import db
from app.artifacts import ArtifactStore
from app.browser_sessions.local_runtime import LocalBrowserRuntime
from app.browser_sessions.network_guard import NetworkGuard
from app.recipes import registry
from app.browser_sessions.runtime_manager import BrowserRuntimeManager
from app.config import settings
from app.malware import ScanResult
from app.notifications import NotificationService, Reminder
from app.recipes.registry import RecipeContext
from app.runtime_readiness import readiness_report
from app.transactions import TransactionService


@pytest.mark.skipif(
    not readiness_report()["components"]["chrome"]["available"] or not readiness_report()["components"]["playwright"]["available"],
    reason="local Chrome or Playwright unavailable",
)
def test_fixture_booking_and_form_complete_through_human_payment(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "wis.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    engine = create_engine(f"sqlite:///{database_path}")
    db.Base.metadata.create_all(engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setenv("DATABASE_PATH", str(database_path))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setattr(settings, "data_dir", str(data_dir))
    monkeypatch.setattr(settings, "browser_profile_root", str(tmp_path / "profiles"))
    monkeypatch.setattr(settings, "browser_fixture_origin", "http://127.0.0.1:8765")
    monkeypatch.setattr(settings, "notification_destinations", "")

    fixture = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "fixtures.browser_app.app:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=Path(__file__).resolve().parents[4],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[4])},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    manager = BrowserRuntimeManager(
        runtime=LocalBrowserRuntime(profile_root=tmp_path / "profiles"),
        guard=NetworkGuard(conf_root=tmp_path / "guard"),
    )
    artifacts = ArtifactStore(root=tmp_path / "artifacts")
    transactions = TransactionService(owner_id="local")
    scanner = SimpleNamespace(scan=lambda _path: ScanResult(True, False, None, 0))
    notifications = NotificationService(notifier=SimpleNamespace(notify=lambda _title, _body: None))
    try:
        for _ in range(50):
            try:
                if httpx.get("http://127.0.0.1:8765/login", timeout=0.2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("fixture did not start")

        run_id = "run_e2e_booking"
        db.create_run(run_id, "Book two movie tickets")
        profile = manager.create_profile("127.0.0.1", "Fixture", "fixture", retain=True)
        context = manager.open(profile.id, run_id, headless=True)
        context.actor._context.add_cookies(
            [{"name": "fixture_session", "value": "demo", "domain": "127.0.0.1", "path": "/"}]
        )
        recipe_context = RecipeContext(
            run_id=run_id,
            profile_id=profile.id,
            session_id=context.lease.session_id,
            lease=context.lease,
            actor=context.actor,
            guard=SimpleNamespace(),
            secure_inputs={},
            artifacts=artifacts,
            transaction_service=transactions,
            event_emitter=lambda event_type, payload: db.append_event(run_id, event_type, payload),
            inputs={"stage": "discover", "city": "Hyderabad", "movie": "Example Movie", "showtime": "18:00", "seats": ["A1", "A2"]},
            malware_scanner=scanner,
        )

        booking = registry.get("booking_transactional")
        proposed = booking.run(recipe_context)
        assert proposed.status == "waiting_approval"
        card = db.get_action_card(proposed.action_card_id)
        execution = transactions.approve(card["id"], "local")
        recipe_context.inputs.update({"stage": "commit", "execution_id": execution.id, "live_state_hash": proposed.payload["live_state_hash"]})
        held = booking.run(recipe_context)
        assert held.status == "waiting_payment"
        assert held.payload["hold_id"], held.observations[-1].snapshot

        reminder_id = notifications.schedule(
            Reminder(
                owner_id="local",
                run_id=run_id,
                kind="payment_due",
                due_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
                dedupe_key=f"{run_id}:payment_due",
                payload={"message": "Complete payment for the held seats"},
            )
        )
        assert notifications.send_due()[0].status == "sent"
        assert db.get_notification(reminder_id)["status"] == "sent"

        paid = httpx.post(
            "http://127.0.0.1:8765/api/pay",
            json={"hold_id": held.payload["hold_id"]},
            cookies={"fixture_session": "demo"},
            timeout=10,
        )
        assert paid.status_code == 200
        booking_id = paid.json()["booking_id"]
        recipe_context.inputs.update({"stage": "confirm", "booking_id": booking_id})
        confirmed = booking.run(recipe_context)
        assert confirmed.status == "succeeded"
        assert confirmed.artifact_ids
        assert artifacts.get_for_owner(confirmed.artifact_ids[0], "local").status == "released"

        form_run_id = "run_e2e_form"
        db.create_run(form_run_id, "Submit the fixture form")
        upload = tmp_path / "resume.txt"
        upload.write_text("fixture resume")
        upload_artifact = artifacts.create_quarantined("local", form_run_id, upload, "resume.txt", "text/plain")
        upload_artifact = artifacts.release(upload_artifact.id, scanner.scan(upload))
        recipe_context.run_id = form_run_id
        recipe_context.inputs = {"stage": "discover", "name": "Ada", "email": "ada@example.com", "upload_artifact_id": upload_artifact.id}
        form = registry.get("form_fill_and_upload")
        staged = form.run(recipe_context)
        assert staged.status == "waiting_approval"
        assert context.actor._page.locator("#resume").evaluate("element => element.files.length") == 1
        form_card = db.get_action_card(staged.action_card_id)
        form_execution = transactions.approve(form_card["id"], "local")
        recipe_context.inputs.update({"stage": "commit", "execution_id": form_execution.id, "live_state_hash": staged.payload["live_state_hash"]})
        submitted = form.run(recipe_context)
        assert submitted.status == "succeeded", (submitted.observations[-1].snapshot, db.get_execution(submitted.execution_id)["evidence"])
        assert submitted.payload["reference"]
        assert submitted.artifact_ids
        assert artifacts.get_for_owner(submitted.artifact_ids[0], "local").status == "released"

        blocked = httpx.post(
            "http://127.0.0.1:8765/api/hold",
            json={"seats": ["B1"]},
            proxy=context.guard_handle.http_url,
            timeout=10,
        )
        assert blocked.status_code == 403

        events = json.dumps(db.list_events(run_id))
        assert "cdp_url" not in events
        assert "fixture_session" not in events
        with pytest.raises(ValueError):
            transactions.approve(card["id"], "local")
    finally:
        if "context" in locals():
            manager.release(context.lease.session_id)
        fixture.terminate()
        fixture.wait(timeout=10)
