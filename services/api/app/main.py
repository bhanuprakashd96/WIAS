from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .browser_sessions.runtime_manager import browser_runtime_manager
from .config import settings
from .engine import engine
from .notifications import notification_worker
from .realtime import hub
from .runtime_readiness import readiness_report
from .routes import router
from .workflows import workflow_manager
from .workflows.recipe_runner import run_stage
from .safety import safety

logging.basicConfig(level=logging.INFO)

db.init_db()


@asynccontextmanager
async def lifespan(_: FastAPI):
    readiness = readiness_report()
    if settings.browser_automation_enabled and not readiness["browser_automation_ready"]:
        raise RuntimeError(f"browser automation is not ready: {readiness['missing']}")
    warmup = asyncio.create_task(safety.warmup())
    workflow_manager.configure(run_stage)
    workflow_manager.launch()
    notification_worker.start()
    hub.start()
    try:
        yield
    finally:
        warmup.cancel()
        await notification_worker.stop()
        await hub.stop()
        await engine.aclose()
        browser_runtime_manager.close_all()
        workflow_manager.close()


app = FastAPI(title="WIS API", version="0.1.0-prototype", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
def root() -> dict:
    return {
        "service": "wis-api",
        "docs": "/docs",
        "health": "/v1/health",
        "chat": "/v1/chat/completions",
    }
