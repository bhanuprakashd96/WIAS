from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

_INDIA_MARKERS = (
    "india", "indian", "nifty", "sensex", "nse", "bse", "sebi", "rbi", "rupee",
    "inr", "bengaluru", "bangalore", "hyderabad", "mumbai", "delhi", "pune", "chennai",
)

_JOB_WORDS = ("job", "jobs", "opening", "openings", "career", "careers", "hiring", "vacancy", "vacancies", "position", "positions")
_REQ_MARKERS = ("requirement", "requirements", "qualification", "qualifications", "experience", "degree", "skills", "responsibilities", "bachelor", "master", "phd")
_LOC_MARKERS = ("location", "locations", "boise", "san jose", "taiwan", "taoyuan", "taichung", "hyderabad", "bengaluru", "india", "remote", "hybrid", "united states", "singapore", "japan", "israel")
_JOB_URL_MARKERS = ("careers.", "jobs.", "eightfold.ai", "myworkdayjobs.com", "greenhouse.io", "lever.co", "/careers/job", "/jobs/view")


@dataclass(slots=True)
class LedgerReport:
    required: list[str]
    satisfied: list[str]
    missing: list[str]
    score: float
    zoom_urls: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "required": self.required,
            "satisfied": self.satisfied,
            "missing": self.missing,
            "score": round(self.score, 3),
            "zoom_urls": self.zoom_urls,
        }


def query_country(question: str, default_country: str = "in") -> str:
    """Use configured local country only for explicitly local queries; default global English to 'us'."""
    lowered = (question or "").lower()
    if any(re.search(rf"\b{re.escape(w)}\b", lowered) for w in _INDIA_MARKERS):
        return default_country or "in"
    return "us"


def extract_required_facets(question: str) -> list[str]:
    q = (question or "").lower()
    facets: list[str] = []
    if any(w in q for w in _JOB_WORDS):
        facets.append("job_listings")
    if any(w in q for w in ("location", "locations", "where", "city", "country")):
        facets.append("locations")
    if any(w in q for w in ("requirement", "requirements", "qualification", "qualifications", "skills", "experience")):
        facets.append("requirements")
    if any(w in q for w in ("compare", "comparison", " vs ", "versus", "alternatives")):
        facets.append("comparison")
    if any(w in q for w in ("timeline", "history", "when", "date")):
        facets.append("timeline")
    return facets or ["direct_answer"]


def evaluate_coverage(question: str, docs: list[dict[str, Any]], units: list[Any] | None = None) -> LedgerReport:
    required = extract_required_facets(question)
    combined = "\n".join(str(d.get("markdown") or "")[:12000] for d in docs).lower()
    urls = [str(d.get("url") or "") for d in docs]

    satisfied: list[str] = []
    for facet in required:
        if facet == "job_listings":
            has_job_url = any(any(m in u.lower() for m in _JOB_URL_MARKERS) for u in urls)
            has_job_id = bool(re.search(r"\b(jr\d{4,}|req(?:uisition)?\s*id|apply now|job id)\b", combined))
            if has_job_url or has_job_id:
                satisfied.append(facet)
        elif facet == "locations":
            hits = sum(1 for m in _LOC_MARKERS if re.search(rf"\b{re.escape(m)}\b", combined))
            if hits >= 2:
                satisfied.append(facet)
        elif facet == "requirements":
            hits = sum(1 for m in _REQ_MARKERS if re.search(rf"\b{re.escape(m)}\b", combined))
            if hits >= 3:
                satisfied.append(facet)
        elif facet == "comparison":
            if len({urlparse(u).hostname for u in urls if urlparse(u).hostname}) >= 2 and len(combined) > 500:
                satisfied.append(facet)
        elif facet == "timeline":
            if len(re.findall(r"\b20\d{2}\b", combined)) >= 2:
                satisfied.append(facet)
        elif facet == "direct_answer":
            if len(combined.strip()) >= 300 or bool(units):
                satisfied.append(facet)

    missing = [f for f in required if f not in satisfied]
    score = len(satisfied) / len(required) if required else 1.0

    zoom_urls: list[str] = []
    for u in urls:
        lu = u.lower()
        if any(m in lu for m in _JOB_URL_MARKERS) and u not in zoom_urls:
            zoom_urls.append(u)
    return LedgerReport(required=required, satisfied=satisfied, missing=missing, score=score, zoom_urls=zoom_urls[:6])
