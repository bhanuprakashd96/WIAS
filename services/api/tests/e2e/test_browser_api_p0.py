from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from cryptography.fernet import Fernet


ROOT = Path(__file__).resolve().parents[4]
API_ROOT = ROOT / "services" / "api"


def _wait(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=0.5).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError(f"service did not start: {url}")


def _wait_run(client: httpx.Client, run_id: str, status: str) -> dict:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        run = client.get(f"/v1/runs/{run_id}").json()
        if run["status"] == status:
            return run
        if run["status"] in {"failed", "cancelled"}:
            raise AssertionError(run)
        time.sleep(0.2)
    raise AssertionError(f"run did not reach {status}")


def test_public_api_dbos_recipe_approval_and_confirmation(tmp_path) -> None:
    scanner = tmp_path / "clamscan"
    scanner.write_text("#!/bin/sh\nexit 0\n")
    scanner.chmod(0o700)
    database = tmp_path / "wis.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = {
        **os.environ,
        "DATABASE_PATH": str(database),
        "DATA_DIR": str(data_dir),
        "BROWSER_AUTOMATION_ENABLED": "true",
        "BROWSER_PROFILE_ROOT": str(tmp_path / "profiles"),
        "BROWSER_WORKFLOW_DB_PATH": str(tmp_path / "workflows.db"),
        "BROWSER_FIXTURE_ORIGIN": "http://127.0.0.1:8765",
        "MALWARE_SCANNER_COMMAND": str(scanner),
        "SECURE_INPUTS_KEY": Fernet.generate_key().decode(),
        "NOTIFICATION_DESTINATIONS": "",
        "PYTHONPATH": str(ROOT),
    }
    fixture = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "fixtures.browser_app.app:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    api_log_path = tmp_path / "api.log"
    api_log = api_log_path.open("wb")
    api = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
        cwd=API_ROOT,
        env=env,
        stdout=api_log,
        stderr=api_log,
    )
    try:
        _wait("http://127.0.0.1:8765/login")
        try:
            _wait("http://127.0.0.1:8001/v1/health")
        except RuntimeError as exc:
            api_log.flush()
            raise RuntimeError(f"{exc}\n{api_log_path.read_text(errors='replace')[-8000:]}") from exc
        with httpx.Client(base_url="http://127.0.0.1:8001", timeout=20) as client:
            started = client.post(
                "/v1/query",
                json={
                    "question": "Book two movie tickets today",
                    "task_type": "booking_transactional",
                    "inputs": {
                        "stage": "discover",
                        "headless": True,
                        "city": "Hyderabad",
                        "movie": "Example Movie",
                        "showtime": "18:00",
                        "seats": ["A1", "A2"],
                    },
                },
            )
            assert started.status_code == 200
            run_id = started.json()["run_id"]
            waiting = _wait_run(client, run_id, "waiting_approval")
            card = waiting["answer"]["collection"]["action_card"]
            approved = client.post(f"/v1/runs/{run_id}/approve", json={"action_id": card["id"], "approved": True})
            assert approved.status_code == 200
            payment = _wait_run(client, run_id, "waiting_payment")
            hold_id = payment["answer"]["collection"]["recipe_payload"]["hold_id"]
            paid = httpx.post(
                "http://127.0.0.1:8765/api/pay",
                json={"hold_id": hold_id},
                cookies={"fixture_session": "demo"},
                timeout=10,
            )
            assert paid.status_code == 200
            booking_id = paid.json()["booking_id"]
            resumed = client.post(
                f"/v1/runs/{run_id}/resume",
                json={"inputs": {"stage": "confirm", "booking_id": booking_id}},
            )
            assert resumed.status_code == 200
            finished = _wait_run(client, run_id, "succeeded")
            assert finished["answer"]["collection"]["artifact_ids"]
            assert finished["answer"]["collection"]["browser_session"]["headless"] is True
    finally:
        api.terminate()
        fixture.terminate()
        api.wait(timeout=15)
        fixture.wait(timeout=15)
        api_log.close()
