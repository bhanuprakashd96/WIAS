from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class TaskSpec(BaseModel):
    question: str = Field(min_length=3)
    freshness_days: int = 90
    max_sources: int = 6
    domains: list[str] = Field(default_factory=list)
    session_id: str | None = None
    memory_context: str = ""
    prior_run_ids: list[str] = Field(default_factory=list)
    upload_ids: list[str] = Field(default_factory=list)
    task_type: str | None = None
    inputs: dict[str, object] = Field(default_factory=dict)
    profile_id: str | None = None
    secure_input_id: str | None = None


class Source(BaseModel):
    id: str
    url: str
    title: str = ""
    snippet: str = ""
    status: str = "ok"  # ok | blocked | mock | error
    origin: str = "web"
    kind: str = "web"
    provider: str = ""
    image: str | None = None
    media_type: str | None = None
    published: str | None = None
    age_days: float | None = None
    freshness: str = "unknown"  # fresh | aging | stale | unknown


class Anchor(BaseModel):
    source_id: str
    quote: str
    start: int = 0
    end: int = 0


class Claim(BaseModel):
    id: str
    text: str
    anchors: list[Anchor] = Field(default_factory=list)
    confidence: float = 0.0
    corroboration: int = 0
    verified: bool = False
    supporting_sources: list[str] = Field(default_factory=list)
    rationale: str = ""


class TimelineItem(BaseModel):
    date: str = ""
    event: str = ""
    source_ids: list[str] = Field(default_factory=list)


class InformationUnit(BaseModel):
    id: str
    text: str
    quote: str = ""
    source_id: str = ""
    url: str = ""
    entities: list[str] = Field(default_factory=list)
    time: str = ""
    place: str = ""
    numbers: list[str] = Field(default_factory=list)
    confidence: float = 0.5


class ClaimCluster(BaseModel):
    id: str
    text: str
    unit_ids: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    count: int = 0
    contradictions: list[str] = Field(default_factory=list)


class GeoPoint(BaseModel):
    label: str
    value: int = 0
    lat: float | None = None
    lon: float | None = None
    source_ids: list[str] = Field(default_factory=list)


class ViewSpec(BaseModel):
    type: str
    title: str = ""
    priority: int = 0
    config: dict = Field(default_factory=dict)
    data: dict = Field(default_factory=dict)


class ReportSection(BaseModel):
    id: str
    title: str
    body: str = ""
    bullets: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)


class DiagramSpec(BaseModel):
    title: str = ""
    kind: str = "architecture_diagram"
    mermaid: str = ""


class Coverage(BaseModel):
    searched: int = 0
    fetched: int = 0
    blocked: int = 0
    gaps: list[str] = Field(default_factory=list)
    origins: dict[str, int] = Field(default_factory=dict)
    independent_domains: int = 0
    corroborated_claims: int = 0
    rounds: int = 0
    fresh_sources: int = 0
    aging_sources: int = 0
    stale_sources: int = 0
    unknown_freshness: int = 0


class Answer(BaseModel):
    tldr: str = ""
    analysis: str = ""
    bullets: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    coverage: Coverage = Field(default_factory=Coverage)
    degraded: list[str] = Field(default_factory=list)
    severity: str = "routine"
    confidence: str = "low"
    implications: list[str] = Field(default_factory=list)
    timeline: list[TimelineItem] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    decisions: list[dict] = Field(default_factory=list)
    run_id: str = ""
    layout: str = "brief"
    views: list[ViewSpec] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    relations: list[dict] = Field(default_factory=list)
    geo: list[GeoPoint] = Field(default_factory=list)
    dossier: dict = Field(default_factory=dict)
    charts: list[dict] = Field(default_factory=list)
    tables: list[dict] = Field(default_factory=list)
    media: list[dict] = Field(default_factory=list)
    cards: list[dict] = Field(default_factory=list)
    title: str = ""
    query_type: str = "research"
    sections: list[ReportSection] = Field(default_factory=list)
    visualizations: list[str] = Field(default_factory=list)
    diagrams: list[DiagramSpec] = Field(default_factory=list)
    units: list[InformationUnit] = Field(default_factory=list)
    clusters: list[ClaimCluster] = Field(default_factory=list)
    collection: dict = Field(default_factory=dict)
    skill_used: str = ""
    exports: list[dict] = Field(default_factory=list)
    action_required: dict | None = None


class RunRecord(BaseModel):
    id: str
    status: str
    question: str
    answer: Answer | None = None
    error: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class RunEvent(BaseModel):
    run_id: str
    seq: int
    type: str
    payload: dict
    ts: datetime
    schema_version: int = 1
