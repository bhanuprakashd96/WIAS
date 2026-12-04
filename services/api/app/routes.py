from __future__ import annotations

import asyncio
import base64
import json
import re
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict
from sse_starlette.sse import EventSourceResponse

from . import db
from .artifacts import ArtifactStore
from .malware import MalwareScanner
from .browser_sessions.runtime_manager import browser_runtime_manager
from .browser_skill import browser_skill
from .config import settings
from .dkg import dkg
from .documents import DocumentRenderError, DocumentService, detect_document_intent, merge_attachment
from .engine import engine, format_answer
from .intent import intent
from .llm import llm
from .memory import chat_memory, derive_session_id
from .models import TaskSpec, new_id
from .realtime import hub
from .runtime_readiness import readiness_report
from .safety import safety
from .secure_inputs import SecureInputStore, redact_text
from .transactions import ReconciliationEvidence, transaction_service
from .task_classifier import task_classifier
from .url_pdf import url_to_pdf
from .url_safety import redact_sensitive_urls
from .workflows import workflow_manager
from .sources.base import QueryContext
from .skill_registry import skill_registry

router = APIRouter()
artifact_store = ArtifactStore()
malware_scanner = MalwareScanner()
secure_input_store = SecureInputStore()
document_service = DocumentService()


@router.get("/v1/health")
def health() -> dict:
    return {
        "status": "ok",
        "model": settings.model_name,
        "model_configured": settings.model_enabled,
        "wigolo_configured": settings.wigolo_enabled,
        "autonomy": settings.autonomy_level,
        "dkg_enabled": dkg.enabled,
        "intent_enabled": intent.enabled,
        "safety_enabled": safety.enabled,
        "search_country": settings.search_country,
        "web_providers": [p.id for p in engine.final_search.web.enabled_providers()],
        "realtime": hub.status(),
        "browser_runtime": readiness_report(),
    }


class BrowserProfileRequest(BaseModel):
    domain: str
    account_label: str
    account_hash: str = ""
    retain: bool = False


class BrowserSessionOpenRequest(BaseModel):
    profile_id: str
    run_id: str
    headless: bool = False
    expected_account_hash: str | None = None


class BrowserShowRequest(BaseModel):
    reason: str = "login"
    human_origins: list[str] = []


class BrowserEvidenceRequest(BaseModel):
    type: str
    value: str


@router.get("/v1/browser/readiness")
def browser_readiness() -> dict:
    return readiness_report()


@router.post("/v1/browser/profiles")
def create_browser_profile(body: BrowserProfileRequest) -> dict:
    profile = browser_runtime_manager.create_profile(
        domain=body.domain,
        account_label=body.account_label,
        account_hash=body.account_hash,
        retain=body.retain,
    )
    return {"profile": asdict(profile)}


@router.get("/v1/browser/profiles")
def list_browser_profiles() -> dict:
    return {"profiles": [asdict(profile) for profile in browser_runtime_manager.list_profiles()]}


@router.post("/v1/browser/sessions")
def open_browser_session(body: BrowserSessionOpenRequest) -> dict:
    try:
        context = browser_runtime_manager.open(
            body.profile_id,
            body.run_id,
            headless=body.headless,
            expected_account_hash=body.expected_account_hash,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser profile not found") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"session_id": context.lease.session_id, "lease": asdict(context.lease), "headless": context.handle.headless}


@router.get("/v1/browser/sessions/{session_id}")
def browser_session_status(session_id: str) -> dict:
    try:
        return browser_runtime_manager.status(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser session not found") from exc


@router.delete("/v1/browser/sessions/{session_id}")
def release_browser_session(session_id: str) -> dict:
    try:
        browser_runtime_manager.release(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser session not found") from exc
    return {"released": True}


@router.post("/v1/browser/sessions/{session_id}/show")
def show_browser(session_id: str, body: BrowserShowRequest) -> dict:
    try:
        return browser_runtime_manager.show(session_id, body.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser session not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/v1/browser/sessions/{session_id}/takeover/complete")
def complete_browser_takeover(session_id: str, body: BrowserEvidenceRequest) -> dict:
    try:
        return browser_runtime_manager.complete(session_id, body.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser session not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/v1/browser/sessions/{session_id}/resume")
def resume_browser_session(session_id: str) -> dict:
    try:
        return browser_runtime_manager.resume(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="browser session not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/v1/evidence/{run_id}")
def evidence(run_id: str) -> dict:
    documents = db.list_evidence(run_id)
    return {"run_id": run_id, "count": len(documents), "documents": documents}


@router.get("/v1/sources")
def sources() -> dict:
    adapters = [
        {
            "id": adapter.meta.id,
            "name": adapter.meta.name,
            "homepage": adapter.meta.homepage,
            "license": adapter.meta.license,
            "terms": adapter.meta.terms,
            "attribution": adapter.meta.attribution,
            "enabled": adapter.enabled,
            "kind": "specialized",
        }
        for adapter in engine.final_search.adapters
    ]
    providers = [
        {"id": provider.id, "name": provider.id, "enabled": True, "kind": "web"}
        for provider in engine.final_search.web.enabled_providers()
    ]
    return {"web": providers, "specialized": adapters, "realtime": hub.status()}


@router.get("/v1/skills")
def skills() -> dict:
    return {"skills": [s.as_dict() for s in skill_registry.list_skills()]}


@router.get("/v1/browserskill/status")
async def browserskill_status() -> dict:
    return await browser_skill.status()


@router.get("/v1/exports/{export_id}")
def get_export_file(export_id: str) -> FileResponse:
    rec = db.get_export(export_id)
    if not rec:
        raise HTTPException(status_code=404, detail="export not found")
    path = Path(str(rec.get("file_path") or "")).resolve()
    exports_root = (Path(settings.data_dir) / "exports").resolve()
    if exports_root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="export file not found")
    return FileResponse(
        str(path),
        media_type="text/markdown; charset=utf-8",
        filename=str(rec.get("filename") or f"{export_id}.md"),
    )


class DocumentCreateRequest(BaseModel):
    format: str
    instruction: str = ""


_DOCUMENT_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}


def _public_document(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": record.get("id"),
        "run_id": record.get("run_id"),
        "format": record.get("format"),
        "filename": record.get("filename"),
        "size_bytes": record.get("size_bytes"),
        "sha256": record.get("sha256"),
        "status": record.get("status"),
        "created_at": record.get("created_at"),
        "download_url": record.get("download_url") or f"/v1/documents/{record.get('id')}",
    }


@router.post("/v1/runs/{run_id}/documents")
def create_document(run_id: str, body: DocumentCreateRequest) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        record = document_service.create(run_id, body.format, body.instruction)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run has no answer") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DocumentRenderError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"document": _public_document(record)}


@router.get("/v1/runs/{run_id}/documents")
def list_documents(run_id: str) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    return {"documents": [_public_document(record) for record in document_service.list(run_id)]}


@router.get("/v1/documents/{document_id}")
def get_document_file(document_id: str) -> FileResponse:
    record = db.get_generated_document(document_id)
    if not record or record.get("status") != "ready":
        raise HTTPException(status_code=404, detail="document not found")
    path = Path(str(record.get("file_path") or "")).resolve()
    root = (Path(settings.data_dir) / "exports").resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="document file not found")
    filename = str(record.get("filename") or f"{document_id}.{record.get('format')}")
    return FileResponse(
        str(path),
        media_type=_DOCUMENT_MIME.get(str(record.get("format")), "application/octet-stream"),
        filename=filename,
    )


@router.get("/v1/artifacts/{artifact_id}")
def get_artifact_file(artifact_id: str) -> FileResponse:
    try:
        artifact = artifact_store.get_for_owner(artifact_id, settings.local_owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    if artifact.status != "released":
        raise HTTPException(status_code=409, detail="artifact is not released")
    path = Path(artifact.file_path).resolve()
    root = artifact_store.root.resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="artifact file not found")
    return FileResponse(str(path), media_type=artifact.content_type, filename=artifact.filename)


_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _safe_scope(scope: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", (scope or "default").strip())[:80] or "default"


def _safe_upload_name(name: str | None) -> str:
    base = Path(name or "upload").name
    return re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._") or "upload"


@router.post("/v1/uploads")
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form("default"),
) -> dict:
    safe_session = _safe_scope(session_id)
    safe_name = _safe_upload_name(file.filename)
    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="file exceeds 10 MB limit")
    existing = db.list_artifacts(settings.local_owner_id, safe_session)
    if len(existing) >= 5:
        raise HTTPException(status_code=409, detail="five-file upload limit reached")
    if sum(int(item["size_bytes"]) for item in existing) + len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=409, detail="50 MB per-run upload limit reached")
    staging_id = new_id("upl")
    root = Path(settings.data_dir) / "uploads" / safe_session
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{staging_id}_{safe_name}"
    path.write_bytes(content)
    try:
        artifact = artifact_store.create_quarantined(
            settings.local_owner_id,
            safe_session,
            path,
            safe_name,
            file.content_type or "application/octet-stream",
        )
    except ValueError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    finally:
        path.unlink(missing_ok=True)
    scan = malware_scanner.scan(Path(artifact.file_path))
    if scan.clean or scan.infected:
        artifact = artifact_store.release(artifact.id, scan)
    return {
        "upload_id": artifact.id,
        "id": artifact.id,
        "session_id": safe_session,
        "artifact": artifact.as_dict(),
        "scan_error": scan.error,
    }


class SecureInputRequest(BaseModel):
    values: dict[str, str]


@router.post("/v1/runs/{run_id}/secure-inputs")
def create_secure_input(run_id: str, body: SecureInputRequest) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    try:
        input_id = secure_input_store.put(settings.local_owner_id, run_id, body.values, ttl_seconds=3600)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"input_id": input_id}


@router.delete("/v1/secure-inputs/{input_id}")
def delete_secure_input(input_id: str) -> dict:
    try:
        secure_input_store.delete(input_id, settings.local_owner_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"deleted": True}


@router.get("/v1/auth/domains")
def list_auth_domains(scope: str = "default") -> dict:
    raise HTTPException(status_code=410, detail="legacy storage-state auth is disabled")


@router.delete("/v1/auth/{domain}")
def clear_auth_domain(domain: str, scope: str = "default") -> dict:
    raise HTTPException(status_code=410, detail="legacy storage-state auth is disabled")


class GoogleAuthStartRequest(BaseModel):
    session_id: str = "default"
    scope: str = "default"
    profile: str | None = None
    profile_name: str = "Default"
    user_data_dir: str | None = None
    current_url: str = "https://accounts.google.com/"


class GoogleAuthFinishRequest(BaseModel):
    session_id: str = "default"
    scope: str = "default"
    profile: str | None = None
    profile_name: str = "Default"
    user_data_dir: str | None = None
    storage_state: dict[str, Any] | None = None


@router.post("/v1/auth/google/start")
async def start_google_browser_auth(body: GoogleAuthStartRequest) -> dict[str, Any]:
    raise HTTPException(status_code=410, detail="legacy Google storage-state auth is disabled; use browser profiles and takeover")


@router.post("/v1/auth/google/finish")
def finish_google_browser_auth(body: GoogleAuthFinishRequest) -> dict[str, Any]:
    raise HTTPException(status_code=410, detail="legacy Google storage-state auth is disabled; use browser profiles and takeover")


@router.get("/v1/auth/google/status")
def google_browser_auth_status(session_id: str = "default", scope: str = "default") -> dict:
    raise HTTPException(status_code=410, detail="legacy Google storage-state auth is disabled; use browser profiles and takeover")


@router.get("/v1/auth/google/browser-use-config")
def google_browser_use_config(session_id: str = "default", scope: str = "default", profile: str | None = None, profile_name: str = "Default", user_data_dir: str | None = None) -> dict:
    raise HTTPException(status_code=410, detail="legacy Google storage-state auth is disabled; use browser profiles and takeover")


@router.get("/v1/intel/recent")
def intel_recent(q: str = "", hours: int = 24, limit: int = 50) -> dict:
    ctx = QueryContext(query=q or "news", days=max(hours // 24, 1))
    if q:
        ctx.tokens = {token for token in q.lower().split() if len(token) >= 3}
    hits = hub.recent(ctx, min(max(limit, 1), 200))
    return {
        "count": len(hits),
        "events": [
            {
                "source": hit.source,
                "origin": (hit.raw or {}).get("realtime_origin") or hit.origin,
                "kind": hit.kind,
                "title": hit.title,
                "url": hit.url,
                "summary": hit.snippet,
                "published": hit.published,
                "country": hit.country,
                "score": round(hit.score, 3),
            }
            for hit in hits
        ],
    }


@router.post("/v1/query")
async def query(task: TaskSpec) -> dict:
    return {"run_id": engine.start(task)}


@router.get("/v1/runs/{run_id}")
def get_run(run_id: str) -> dict:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    workflow = db.get_browser_workflow(run_id)
    if workflow:
        run["workflow"] = workflow
    return run


@router.post("/v1/runs/{run_id}/cancel")
def cancel(run_id: str) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    if db.get_browser_workflow(run_id):
        workflow_manager.cancel(run_id)
        return {"cancelled": True, "run_id": run_id, "status": workflow_manager.status(run_id)["state"]}
    return {"cancelled": engine.cancel(run_id)}


class ResumeRequest(BaseModel):
    answer: str | None = None
    choice: str | None = None
    inputs: dict[str, Any] = {}
    upload_ids: list[str] = []
    payload: dict[str, Any] = {}


class ApproveRequest(BaseModel):
    action_id: str | None = None
    approved: bool = True


@router.post("/v1/runs/{run_id}/resume")
def resume_run(run_id: str, body: ResumeRequest) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    payload = json.loads(redact_text(json.dumps(body.model_dump(), ensure_ascii=False)))
    if db.get_browser_workflow(run_id):
        try:
            workflow_manager.resume(run_id, payload)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"resumed": True, "run_id": run_id, "status": workflow_manager.status(run_id)["state"]}
    resumed = engine.resume(run_id, payload)
    if not resumed:
        raise HTTPException(status_code=409, detail="run is not paused or already running")
    return {"resumed": True, "run_id": run_id, "status": "running"}


class ReconcileRequest(BaseModel):
    execution_id: str
    type: str
    value: str
    confirmed_success: bool


@router.post("/v1/runs/{run_id}/approve")
def approve_action(run_id: str, body: ApproveRequest) -> dict:
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")
    action_id = body.action_id
    if not action_id:
        raise HTTPException(status_code=404, detail="action card id required")
    card = db.get_action_card(action_id)
    if not card or card["run_id"] != run_id:
        raise HTTPException(status_code=404, detail="action card not found")
    try:
        if body.approved:
            execution = transaction_service.approve(action_id, settings.local_owner_id)
            if db.get_browser_workflow(run_id):
                workflow_manager.resume(
                    run_id,
                    {
                        "stage": "commit",
                        "execution_id": execution.id,
                        "live_state_hash": card["live_state_hash"],
                    },
                )
            else:
                db.set_status(run_id, "running")
            db.append_event(run_id, "action.approved", {"action_id": action_id, "execution_id": execution.id})
            return {"approved": True, "action": card, "execution": execution.as_dict()}
        transaction_service.reject(action_id, settings.local_owner_id)
        db.set_status(run_id, "waiting_input")
        db.append_event(run_id, "action.rejected", {"action_id": action_id})
        return {"approved": False, "action": db.get_action_card(action_id)}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/v1/runs/{run_id}/reconcile")
def reconcile_action(run_id: str, body: ReconcileRequest) -> dict:
    execution = db.get_execution(body.execution_id)
    if not execution or execution["run_id"] != run_id:
        raise HTTPException(status_code=404, detail="execution not found")
    evidence = ReconciliationEvidence(
        type=body.type,
        value=body.value,
        confirmed_success=body.confirmed_success,
    )
    try:
        resolved = transaction_service.reconcile(body.execution_id, evidence)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    db.append_event(run_id, "action.reconciled", {"execution_id": resolved.id, "state": resolved.state})
    return {"execution": resolved.as_dict()}


@router.get("/v1/runs/{run_id}/events")
async def events(run_id: str, request: Request, after: int = 0):
    if not db.get_run(run_id):
        raise HTTPException(status_code=404, detail="run not found")

    async def gen():
        sent = after
        while True:
            batch = db.list_events(run_id, sent)
            for e in batch:
                sent = e["seq"]
                yield {
                    "id": str(sent),
                    "data": json.dumps(
                        {"type": e["type"], "payload": e["payload"], "seq": sent},
                        default=str,
                    ),
                }
            run = db.get_run(run_id)
            if run and run["status"] in db.RETURNABLE and not batch:
                break
            if await request.is_disconnected():
                break
            await asyncio.sleep(0.3)

    return EventSourceResponse(gen())


@router.get("/v1/runs/{run_id}/export.md")
def export_markdown(run_id: str) -> PlainTextResponse:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    answer = run.get("answer")
    if not answer:
        raise HTTPException(status_code=409, detail="run has no answer yet")

    lines: list[str] = [f"# {run['question']}", "", answer.get("tldr", ""), "", "## Findings", ""]
    claims = {c["text"]: c for c in answer.get("claims", [])}
    for i, bullet in enumerate(answer.get("bullets", []), 1):
        claim = claims.get(bullet, {})
        refs = sorted({a["source_id"] for a in claim.get("anchors", [])})
        suffix = f" [{', '.join(refs)}]" if refs else " [unverified]"
        lines.append(f"{i}. {bullet}{suffix}")

    coverage = answer.get("coverage", {})
    lines += [
        "",
        "## Coverage",
        "",
        f"- searched: {coverage.get('searched', 0)}",
        f"- fetched: {coverage.get('fetched', 0)}",
        f"- blocked: {coverage.get('blocked', 0)}",
    ]
    for gap in coverage.get("gaps", []):
        lines.append(f"- gap: {gap}")

    lines += ["", "## Sources", ""]
    for s in answer.get("sources", []):
        lines.append(f"- [{s['id']}] {s['title']} — {s['url']} ({s['status']})")

    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/markdown")


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: str
    content: str | list[dict[str, Any]] | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    messages: list[ChatMessage]
    session_id: str | None = None
    upload_ids: list[str] = []
    inputs: dict[str, Any] = {}
    profile_id: str | None = None
    secure_input_id: str | None = None
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None


def _message_text(message: ChatMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    if isinstance(message.content, list):
        parts: list[str] = []
        for part in message.content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") in {"text", "input_text"}:
                parts.append(str(part.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return ""


def _completion_id() -> str:
    return f"chatcmpl-{uuid.uuid4().hex[:24]}"


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _chunk(model: str, delta: dict[str, Any], finish_reason: str | None = None, completion_id: str | None = None) -> dict[str, Any]:
    return {
        "id": completion_id or _completion_id(),
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def _progress_line(event: dict[str, Any]) -> str:
    kind = event.get("type")
    payload = event.get("payload") or {}
    if kind == "run.started":
        return "Starting research."
    if kind == "plan.ready":
        return "Planning the research."
    if kind == "intent.classified":
        return "Checked request intent."
    if kind == "query.blocked":
        return "Request blocked by intent screening."
    if kind == "loop.round":
        return f"Round {payload.get('round')}: {payload.get('query')}"
    if kind == "search.started":
        return f"Searching: {payload.get('query')}"
    if kind == "search.results":
        return f"Found {payload.get('count', 0)} results."
    if kind == "search.empty":
        return "No results for this query."
    if kind == "fetch.done":
        return f"Fetched {payload.get('count', 0)} pages."
    if kind == "source.blocked":
        return "Blocked an unsafe source."
    if kind == "source.found":
        return f"Source added: {payload.get('title') or payload.get('url')}"
    if kind == "graph.updated":
        return f"Knowledge graph updated ({payload.get('sources', 0)} sources)."
    if kind == "plan.expand":
        queries = payload.get("queries") or []
        return "Expanding with follow-up questions." + (f" ({len(queries)})" if queries else "")
    if kind == "loop.saturated":
        return "Evidence saturated; stopping the loop."
    if kind == "verification.summary":
        return (
            f"Verified {payload.get('verified', 0)} of {payload.get('claims', 0)} claims "
            f"across {payload.get('independent_domains', 0)} domains."
        )
    if kind == "browser.task.started":
        target = str(payload.get("url") or "").strip()
        return f"Using Browser-Use to complete the page task on {target}." if target else "Using Browser-Use to complete the page task."
    if kind == "browser.task.finished":
        return f"Browser task {'completed' if payload.get('completed') else 'stopped'}; observed {payload.get('sources', 0)} source pages."
    if kind == "extract.started":
        return "Extracting atomic information units."
    if kind == "extract.done":
        return (
            f"Extracted {payload.get('units', 0)} units into "
            f"{payload.get('clusters', 0)} clusters ({payload.get('unique', 0)} multi-source)."
        )
    if kind == "cluster.done":
        return "Clustering unique information."
    if kind == "graph.updated":
        return f"Knowledge graph updated ({payload.get('documents', 0)} docs)."
    if kind == "graph.skipped":
        return "Knowledge graph deferred for speed."
    if kind == "status.update":
        return str(payload.get("message") or "")
    if kind == "run.failed":
        return f"Run failed: {payload.get('error')}"
    return ""


def _answer_text(answer: dict[str, Any] | None) -> str:
    if not answer:
        return "The run finished without a verifiable answer."
    text = format_answer(answer)
    payload = base64.b64encode(json.dumps(answer, default=str).encode()).decode()
    return f"{text}\n\n<!--WIS_BRIEF:{payload}-->"


_SMALLTALK = re.compile(
    r"^(hi|hii+|hello|hey|yo|hiya|good\s+(morning|afternoon|evening)|"
    r"how\s+are\s+you|how's\s+it\s+going|thanks|thank\s+you|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|help)[!. ]*$",
    re.IGNORECASE,
)


def _smalltalk_reply(question: str) -> str | None:
    text = question.strip()
    if len(text) > 48 or not _SMALLTALK.match(text):
        return None
    lowered = text.lower()
    if "who are you" in lowered:
        return (
            "I am WIS — a web intelligence workspace. I collect from web search, "
            "specialised datasets, sensors, realtime feeds, and a knowledge graph, "
            "then return an evidence-linked brief rather than a generic answer."
        )
    if "what can you" in lowered or lowered.startswith("help"):
        return (
            "Ask about a live event, company, CVE, place, market move, outbreak, or trend. "
            "I will collect multi-source evidence, verify it, and return a structured brief "
            "with raw evidence, source network, timeline, and gaps."
        )
    if "thanks" in lowered or "thank you" in lowered:
        return "You're welcome. Ask me for another brief whenever you're ready."
    return (
        "Hi — I'm WIS. Ask me about a live event, company, CVE, place, market move, or trend, "
        "and I'll return an evidence-linked intelligence brief."
    )


_CURRENT_DATA_RE = re.compile(
    r"\b(latest|today|tonight|this\s+week|this\s+month|current|currently|right\s+now|live|news|breaking|"
    r"price|stock|market|weather|forecast|earthquake|wildfire|cve|vulnerab\w*|jobs?|hiring|release[sd]?|"
    r"election|who\s+won|trending|score|outage|trip|travel|hotel|flight|itinerary)\b",
    re.IGNORECASE,
)
_DIRECT_ANSWER_RE = re.compile(
    r"\b(explain|what\s+is|what\s+are|how\s+(?:to|do|does)|why\b|design|architecture|provide|write|draft|"
    r"create|generate|compare|difference|best\s+practice|guide|template|strategy|system\s+design|"
    r"summarize|summarise|outline|recommend|define|translate|calculate|compute|convert)\b",
    re.IGNORECASE,
)
_SIMPLE_CONVERSATIONAL_RE = re.compile(
    r"^\s*(say|tell\s+me|reply|respond|answer\s+in|count)\b",
    re.IGNORECASE,
)
_RESEARCH_FORCE_RE = re.compile(
    r"\b(research|sources?|citations?|evidence|verify|corroborate|scrape|crawl|search|find\s+me|bring\s+me|look\s+up|jobs?|careers?|openings?|cve|who\s+is|who\s+owns)\b",
    re.IGNORECASE,
)
_COMPLEX_REQUEST_RE = re.compile(
    r"\b(explain|analy[sz]e|compare|contrast|how\s+(?:does|do|is|are)|why|architecture|system\s+design|trade[- ]?offs?|"
    r"pros\s+and\s+cons|step[- ]by[- ]step|in\s+depth|detailed|thorough|comprehensive|"
    r"deep\s+dive|with\s+examples|mechanism|workflow|pipeline|internals)\b",
    re.IGNORECASE,
)
_EXPLICIT_BRIEF_RE = re.compile(
    r"\b(briefly|in\s+one\s+sentence|one[- ]line|quick\s+answer|short\s+answer)\b",
    re.IGNORECASE,
)
_BROWSER_TASK_RE = re.compile(
    r"\b(use\s+(?:the\s+)?browser|browser\s+task|browser|browse|navigate|click|interact|inspect|"
    r"open\s+(?:the\s+)?(?:site|page|website|url))\b",
    re.IGNORECASE,
)


def _should_direct_answer(question: str, upload_ids: list[str], inputs: dict[str, Any]) -> bool:
    if upload_ids or inputs:
        return False
    if "http://" in question or "https://" in question:
        return False
    if _CURRENT_DATA_RE.search(question):
        return False
    if _RESEARCH_FORCE_RE.search(question):
        return False
    if _BROWSER_TASK_RE.search(question):
        return False
    if _COMPLEX_REQUEST_RE.search(question) and not _EXPLICIT_BRIEF_RE.search(question):
        return False
    if len(question.split()) > 20:
        return False
    return bool(_DIRECT_ANSWER_RE.search(question) or _SIMPLE_CONVERSATIONAL_RE.search(question))


async def _direct_answer(question: str) -> str | None:
    return await llm.complete(
        [
            {
                "role": "system",
                "content": (
                    "You are WIS, an enterprise AI and research assistant. Answer simple requests directly using "
                    "general knowledge and match the requested level of detail. Do not fabricate citations, sources, "
                    "URLs, or live facts. If the question needs current evidence, say what should be researched "
                    "instead of guessing."
                ),
            },
            {"role": "user", "content": question[:4000]},
        ],
        temperature=0.3,
        max_tokens=2400,
    )


_DOC_FOLLOWUP_RE = re.compile(
    r"\b(this|that|it|the\s+(?:report|brief|answer|response)|previous|above)\b", re.IGNORECASE
)


def _is_document_followup(question: str) -> bool:
    if _DOC_FOLLOWUP_RE.search(question):
        return True
    return bool(re.match(r"^\s*(export|download|convert|save|send)\b", question, re.IGNORECASE))


def _document_ready_answer(run_id: str, record: dict[str, Any]) -> dict[str, Any]:
    answer: dict[str, Any] = {
        "title": "Document ready",
        "tldr": f"Created {record.get('filename')} and attached it for download.",
        "confidence": "high",
        "query_type": "document_export",
        "run_id": run_id,
        "sections": [],
        "sources": [],
        "coverage": {},
        "collection": {},
    }
    return merge_attachment(answer, record)


async def _try_attach_document(run_id: str, answer: dict[str, Any] | None, intent) -> dict[str, Any] | None:
    if not answer or not intent:
        return answer
    try:
        record = await asyncio.to_thread(document_service.create, run_id, intent.format, intent.instruction)
    except Exception:  # noqa: BLE001 - keep the research answer on export failure
        answer.setdefault("degraded", []).append("document_export_failed")
        return answer
    return merge_attachment(answer, record)


_BACKGROUND_PERSIST_TASKS: set[asyncio.Task[Any]] = set()


async def _finalize_chat_run(
    run_id: str,
    session_id: str,
    document_intent: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    run = await _wait_for_run(run_id, timeout=600)
    answer = (run or {}).get("answer")
    answer = await _try_attach_document(run_id, answer, document_intent)
    status = str((run or {}).get("status") or "")
    if answer is not None or status != "cancelled":
        chat_memory.record_assistant_turn(session_id, answer, run_id=run_id)
    return run, answer


@router.post("/v1/chat/completions")
async def chat_completions(request: Request, body: ChatRequest):
    user_messages = [m for m in body.messages if m.role == "user"]
    question = _message_text(user_messages[-1]).strip() if user_messages else ""
    if len(question) < 2:
        raise HTTPException(status_code=400, detail="last user message is empty")

    raw_messages = [{"role": m.role, "content": _message_text(m)} for m in body.messages]
    explicit_sid = body.session_id or request.headers.get("X-Session-Id")
    session_id = derive_session_id(explicit_sid, raw_messages)

    model = body.model or settings.model_name
    greeting = _smalltalk_reply(question)
    if greeting:
        chat_memory.record_user_turn(session_id, question)
        db.append_chat_turn(session_id, "assistant", greeting)
        if not body.stream:
            return {
                "id": _completion_id(),
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "session_id": session_id,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": greeting}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            }

        async def greet():
            yield _sse(_chunk(model, {"role": "assistant"}))
            for start in range(0, len(greeting), 64):
                yield _sse(_chunk(model, {"content": greeting[start : start + 64]}))
            yield _sse(_chunk(model, {}, finish_reason="stop"))
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            greet(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    question = redact_sensitive_urls(redact_text(question))
    raw_messages = [
        {**message, "content": redact_sensitive_urls(redact_text(message.get("content") or ""))}
        for message in raw_messages
    ]
    mem_ctx = await chat_memory.prepare(session_id, question, raw_messages)
    chat_memory.record_user_turn(session_id, question)
    document_intent = detect_document_intent(question) if settings.wis_document_export_enabled else None
    if document_intent and mem_ctx.prior_run_ids and _is_document_followup(question):
        prior_run_id = mem_ctx.prior_run_ids[-1]
        try:
            record = await asyncio.to_thread(
                document_service.create, prior_run_id, document_intent.format, document_intent.instruction
            )
            followup = _document_ready_answer(prior_run_id, record)
        except Exception:  # noqa: BLE001 - keep the grounded answer on export failure
            prior = db.get_run(prior_run_id) or {}
            followup = prior.get("answer") or {
                "title": "Document export failed",
                "tldr": "The document could not be created.",
                "run_id": prior_run_id,
                "collection": {},
            }
            followup.setdefault("degraded", []).append("document_export_failed")
        chat_memory.record_assistant_turn(session_id, followup, run_id=prior_run_id)
        followup_text = _answer_text(followup)
        if not body.stream:
            return {
                "id": _completion_id(),
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "session_id": session_id,
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": followup_text}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "wis_run_id": prior_run_id,
            }

        async def document_stream():
            for start in range(0, len(followup_text), 4096):
                yield _sse(_chunk(model, {"content": followup_text[start : start + 4096]}))
            yield _sse(_chunk(model, {}, finish_reason="stop"))
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            document_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-WIS-Run-Id": prior_run_id},
        )

    task_classification = await task_classifier.classify(
        mem_ctx.resolved_question,
        has_uploads=bool(body.upload_ids),
    )
    direct_question = str(mem_ctx.resolved_question or question).strip()
    direct_eligible = _should_direct_answer(direct_question, list(body.upload_ids), body.inputs)
    if (getattr(mem_ctx, "is_followup", False) or bool(mem_ctx.prior_run_ids)) and not _EXPLICIT_BRIEF_RE.search(question):
        direct_eligible = False
    if (
        not document_intent
        and task_classification.task_type == "research_qa"
        and settings.wis_direct_answer_enabled
        and direct_eligible
    ):
        verdict = await intent.classify(direct_question)
        if verdict.get("allowed"):
            direct_text = await _direct_answer(direct_question)
            if direct_text:
                direct_run_id = new_id("run")
                db.create_run(direct_run_id, direct_question)
                direct_answer: dict[str, Any] = {
                    "title": direct_question[:120] or "Direct answer",
                    "tldr": direct_text,
                    "analysis": "",
                    "confidence": "moderate",
                    "query_type": "direct",
                    "run_id": direct_run_id,
                    "sections": [],
                    "sources": [],
                    "coverage": {"gaps": ["no_live_sources"]},
                    "degraded": ["direct_answer_no_live_evidence"],
                    "collection": {"direct_answer": True},
                }
                db.finish_run(direct_run_id, "succeeded", direct_answer)
                chat_memory.record_assistant_turn(session_id, direct_answer, run_id=direct_run_id)
                direct_content = _answer_text(direct_answer)
                if not body.stream:
                    return {
                        "id": _completion_id(),
                        "object": "chat.completion",
                        "created": int(time.time()),
                        "model": model,
                        "session_id": session_id,
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": direct_content},
                                "finish_reason": "stop",
                            }
                        ],
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                        "wis_run_id": direct_run_id,
                    }

                async def direct_stream():
                    for start in range(0, len(direct_content), 4096):
                        yield _sse(_chunk(model, {"content": direct_content[start : start + 4096]}))
                    yield _sse(_chunk(model, {}, finish_reason="stop"))
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    direct_stream(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",
                        "X-WIS-Run-Id": direct_run_id,
                    },
                )

    run_id = engine.start(
        TaskSpec(
            question=mem_ctx.resolved_question,
            max_sources=settings.max_sources,
            session_id=session_id,
            upload_ids=list(body.upload_ids),
            inputs=body.inputs,
            profile_id=body.profile_id,
            secure_input_id=body.secure_input_id,
            memory_context=mem_ctx.context_text,
            prior_run_ids=mem_ctx.prior_run_ids,
            task_classification=task_classification,
        )
    )

    if not body.stream:
        run, answer = await _finalize_chat_run(run_id, session_id, document_intent)
        content = _answer_text(answer)
        if not answer:
            content = "The research run failed or was cancelled. Check /v1/runs/" + run_id
        return {
            "id": _completion_id(),
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "session_id": session_id,
            "choices": [
                {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "wis_run_id": run_id,
        }

    completion_id = _completion_id()
    persist_task = asyncio.create_task(_finalize_chat_run(run_id, session_id, document_intent))
    _BACKGROUND_PERSIST_TASKS.add(persist_task)
    persist_task.add_done_callback(_BACKGROUND_PERSIST_TASKS.discard)

    async def gen():
        sent = 0
        last_progress = ""
        last_ping = time.time()
        run = None
        while True:
            batch = db.list_events(run_id, sent)
            for event in batch:
                sent = event["seq"]
                line = _progress_line(event)
                if line and line != last_progress:
                    last_progress = line
                    yield _sse(_chunk(model, {"reasoning_content": line + "\n"}, completion_id=completion_id))
            run = db.get_run(run_id)
            if run and run["status"] in db.RETURNABLE:
                break
            if await request.is_disconnected():
                return
            if time.time() - last_ping > 10:
                last_ping = time.time()
                yield ": ping\n\n"
            await asyncio.sleep(0.4)

        _, answer = await persist_task
        text = _answer_text(answer)
        for start in range(0, len(text), 4096):
            piece = text[start : start + 4096]
            yield _sse(_chunk(model, {"content": piece}, completion_id=completion_id))
        yield _sse(_chunk(model, {}, finish_reason="stop", completion_id=completion_id))
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "X-WIS-Run-Id": run_id},
    )


@router.get("/v1/chat/sessions")
def chat_sessions(limit: int = 30) -> dict:
    return {"sessions": db.list_chat_sessions(limit=min(max(limit, 1), 100))}


class ChatSessionRenameRequest(BaseModel):
    title: str


@router.get("/v1/chat/sessions/{session_id}")
def get_chat_session(session_id: str) -> dict:
    session = db.get_chat_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="session not found")
    for turn in session.get("turns") or []:
        if turn.get("role") == "assistant" and turn.get("run_id"):
            run = db.get_run(str(turn["run_id"]))
            if run and run.get("answer"):
                turn["ui_content"] = _answer_text(run["answer"])
    return session


@router.patch("/v1/chat/sessions/{session_id}")
def rename_chat_session(session_id: str, body: ChatSessionRenameRequest) -> dict:
    clean = body.title.strip()[:200]
    if not clean:
        raise HTTPException(status_code=400, detail="title must not be empty")
    if not db.rename_chat_session(session_id, clean):
        raise HTTPException(status_code=404, detail="session not found")
    return {"updated": True, "session_id": session_id, "title": clean}


@router.delete("/v1/chat/sessions/{session_id}")
def delete_chat_session(session_id: str) -> dict:
    if not db.delete_chat_session(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    return {"deleted": True, "session_id": session_id}


@router.get("/v1/traces/{run_id}")
def get_browser_traces(run_id: str) -> dict:
    event_types = {
        "browser.navigated",
        "sdb.verified",
        "sdb.rejected",
        "coverage.ledger",
        "safety.sanitized",
        "action.pending",
        "action.approved",
        "action.rejected",
        "clarification.requested",
        "clarification.received",
        "takeover.requested",
        "checkpoint.saved",
        "crawl.round",
        "crawl.done",
        "crawl.tree",
        "crawl.failed",
    }
    events = [e for e in db.list_events(run_id) if e.get("type") in event_types]
    return {"run_id": run_id, "events": events, "pending_approvals": db.list_pending_approvals(run_id)}


async def _wait_for_run(run_id: str, timeout: float) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = db.get_run(run_id)
        if run and run["status"] in db.RETURNABLE:
            return run
        await asyncio.sleep(0.5)
    return db.get_run(run_id)



class UrlPdfRequest(BaseModel):
    url: str
    title: str | None = None


@router.post("/v1/url-to-pdf")
async def url_to_pdf_endpoint(request: UrlPdfRequest) -> Response:
    try:
        pdf_bytes = await url_to_pdf(engine.wigolo, request.url, request.title)
    except RuntimeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    filename = "wis-url.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
