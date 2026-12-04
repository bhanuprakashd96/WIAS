from __future__ import annotations

from fastapi.testclient import TestClient

from fixtures.browser_app.app import app


def test_fixture_login_otp_sets_session() -> None:
    client = TestClient(app)

    sent = client.post("/api/otp/send", json={"phone": "+91 99999 99999"})
    verified = client.post("/api/otp/verify", json={"otp": "123456"})

    assert sent.status_code == 200
    assert sent.json()["status"] == "otp_sent"
    assert verified.status_code == 200
    assert verified.json()["status"] == "authenticated"
    assert client.cookies.get("fixture_session") == "demo"


def test_fixture_booking_hold_payment_and_ticket() -> None:
    client = TestClient(app)
    client.post("/api/otp/verify", json={"otp": "123456"})

    held = client.post("/api/hold", json={"movie": "Example", "showtime": "18:00", "seats": ["A1", "A2"]})
    assert held.status_code == 200
    hold_id = held.json()["hold_id"]
    assert held.json()["expires_in_seconds"] > 0

    paid = client.post("/api/pay", json={"hold_id": hold_id})
    assert paid.status_code == 200
    booking_id = paid.json()["booking_id"]

    ticket = client.get(f"/api/ticket/{booking_id}")
    assert ticket.status_code == 200
    assert ticket.content.startswith(b"WIS-FIXTURE-TICKET")


def test_fixture_booking_requires_auth_and_seats() -> None:
    client = TestClient(app)

    assert client.post("/api/hold", json={"seats": ["A1"]}).status_code == 401
    client.post("/api/otp/verify", json={"otp": "123456"})
    assert client.post("/api/hold", json={"seats": []}).status_code == 422


def test_fixture_form_upload_and_receipt() -> None:
    client = TestClient(app)
    client.post("/api/otp/verify", json={"otp": "123456"})

    submitted = client.post(
        "/api/form/submit",
        data={"name": "Ada", "email": "ada@example.com"},
        files={"file": ("resume.txt", b"fixture resume", "text/plain")},
    )
    assert submitted.status_code == 200
    reference = submitted.json()["reference"]

    receipt = client.get(f"/api/receipt/{reference}")
    assert receipt.status_code == 200
    assert receipt.content.startswith(b"WIS-FIXTURE-RECEIPT")
