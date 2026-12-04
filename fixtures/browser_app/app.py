from __future__ import annotations

import secrets
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field


_STATIC = Path(__file__).with_name("static")
_HOLDS: dict[str, dict] = {}
_BOOKINGS: dict[str, dict] = {}
_RECEIPTS: dict[str, dict] = {}

app = FastAPI(title="WIS Browser Fixture")


class OtpSendRequest(BaseModel):
    phone: str = Field(min_length=7)


class OtpVerifyRequest(BaseModel):
    otp: str = Field(min_length=4)


class HoldRequest(BaseModel):
    movie: str = "Example"
    showtime: str = "18:00"
    seats: list[str] = Field(min_length=1)


class PayRequest(BaseModel):
    hold_id: str


def _require_auth(request: Request) -> None:
    if request.cookies.get("fixture_session") != "demo":
        raise HTTPException(status_code=401, detail="login required")


@app.get("/")
@app.get("/login")
@app.get("/booking")
@app.get("/booking/checkout")
@app.get("/booking/confirmation")
@app.get("/form")
@app.get("/form/confirmation")
def index(request: Request) -> FileResponse:
    result = FileResponse(_STATIC / "index.html")
    if request.url.path.startswith(("/booking", "/form")):
        result.set_cookie("fixture_session", "demo", httponly=True, samesite="lax")
    return result


@app.get("/app.js")
def app_js() -> FileResponse:
    return FileResponse(_STATIC / "app.js")


@app.post("/api/otp/send")
def otp_send(_body: OtpSendRequest) -> dict:
    return {"status": "otp_sent", "expires_in_seconds": 300}


@app.post("/api/otp/verify")
def otp_verify(_body: OtpVerifyRequest, response: Response) -> dict:
    response.set_cookie("fixture_session", "demo", httponly=True, samesite="lax")
    return {"status": "authenticated"}


@app.post("/api/hold")
def hold(_body: HoldRequest, request: Request) -> dict:
    _require_auth(request)
    hold_id = secrets.token_hex(8)
    _HOLDS[hold_id] = {**_body.model_dump(), "created_at": time.time(), "expires_at": time.time() + 600}
    return {"hold_id": hold_id, "expires_in_seconds": 600, "seats": _body.seats}


@app.post("/api/pay")
def pay(body: PayRequest, request: Request) -> dict:
    _require_auth(request)
    hold = _HOLDS.get(body.hold_id)
    if not hold or hold["expires_at"] < time.time():
        raise HTTPException(status_code=409, detail="hold expired")
    booking_id = secrets.token_hex(8)
    _BOOKINGS[booking_id] = {**hold, "hold_id": body.hold_id}
    return {"booking_id": booking_id, "status": "confirmed"}


@app.get("/api/ticket/{booking_id}")
def ticket(booking_id: str, request: Request) -> PlainTextResponse:
    _require_auth(request)
    booking = _BOOKINGS.get(booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="booking not found")
    return Response(
        content=f"WIS-FIXTURE-TICKET\nbooking={booking_id}\nmovie={booking['movie']}\nseats={','.join(booking['seats'])}\n",
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename=ticket-{booking_id}.txt"},
    )


@app.post("/api/form/submit")
async def form_submit(
    name: str = Form(...),
    email: str = Form(...),
    file: UploadFile = File(...),
    request: Request = None,
) -> dict:
    _require_auth(request)
    content = await file.read(1024 * 1024)
    reference = secrets.token_hex(8)
    _RECEIPTS[reference] = {"name": name, "email": email, "filename": file.filename, "size": len(content)}
    return {"reference": reference, "status": "submitted"}


@app.get("/api/receipt/{reference}")
def receipt(reference: str, request: Request) -> PlainTextResponse:
    _require_auth(request)
    record = _RECEIPTS.get(reference)
    if not record:
        raise HTTPException(status_code=404, detail="receipt not found")
    return Response(
        content=f"WIS-FIXTURE-RECEIPT\nreference={reference}\nfile={record['filename']}\n",
        media_type="text/plain",
        headers={"Content-Disposition": f"attachment; filename=receipt-{reference}.txt"},
    )
