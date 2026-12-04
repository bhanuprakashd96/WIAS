from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from .llm import LLM, llm as default_llm
from .prompts_loader import load_prompt


PLAN_SOURCES = {
    "assessment",
    "analysis",
    "section",
    "claims",
    "tables",
    "charts",
    "diagrams",
    "sources",
    "gaps",
    "next_steps",
}


class DocumentPlanSection(BaseModel):
    title: str
    source: str
    ids: list[str] = Field(default_factory=list)


class DocumentPlan(BaseModel):
    title: str = ""
    subtitle: str = ""
    document_type: str = "report"
    sections: list[DocumentPlanSection] = Field(default_factory=list)
    include_toc: bool = False
    include_sources: bool = True
    include_tables: bool = True
    include_charts: bool = True
    include_diagrams: bool = True
    appendix: list[str] = Field(default_factory=list)
    fallback: bool = False


def _answer_digest(answer: dict[str, Any]) -> dict[str, Any]:
    sections = [
        {"id": str(item.get("id") or ""), "title": str(item.get("title") or "")}
        for item in answer.get("sections") or []
        if isinstance(item, dict)
    ]
    return {
        "title": str(answer.get("title") or ""),
        "tldr": str(answer.get("tldr") or "")[:600],
        "analysis": str(answer.get("analysis") or "")[:600],
        "query_type": str(answer.get("query_type") or ""),
        "sections": sections,
        "claims": len(answer.get("claims") or []),
        "bullets": len(answer.get("bullets") or []),
        "tables": [str(item.get("title") or "") for item in answer.get("tables") or [] if isinstance(item, dict)],
        "charts": [str(item.get("title") or "") for item in answer.get("charts") or [] if isinstance(item, dict)],
        "diagrams": [str(item.get("title") or "") for item in answer.get("diagrams") or [] if isinstance(item, dict)],
        "sources": [
            {"id": str(item.get("id") or ""), "title": str(item.get("title") or "")}
            for item in answer.get("sources") or []
            if isinstance(item, dict)
        ],
        "gaps": [str(item) for item in (answer.get("coverage") or {}).get("gaps") or []],
        "next_steps": [str(item) for item in answer.get("next_steps") or []],
    }


def default_plan(answer: dict[str, Any]) -> DocumentPlan:
    sections: list[DocumentPlanSection] = []
    if str(answer.get("tldr") or "").strip():
        sections.append(DocumentPlanSection(title="Executive summary", source="assessment"))
    if str(answer.get("analysis") or "").strip():
        sections.append(DocumentPlanSection(title="Analysis", source="analysis"))
    for item in answer.get("sections") or []:
        if isinstance(item, dict) and str(item.get("id") or "").strip():
            sections.append(
                DocumentPlanSection(
                    title=str(item.get("title") or item.get("id") or "Section"),
                    source="section",
                    ids=[str(item.get("id"))],
                )
            )
    if (answer.get("claims") or answer.get("bullets")) and not any(section.source == "section" for section in sections):
        sections.append(DocumentPlanSection(title="Findings", source="claims"))
    if answer.get("tables"):
        sections.append(DocumentPlanSection(title="Structured data", source="tables"))
    if answer.get("charts"):
        sections.append(DocumentPlanSection(title="Key metrics", source="charts"))
    if answer.get("diagrams"):
        sections.append(DocumentPlanSection(title="Diagrams", source="diagrams"))
    gaps = [str(item) for item in (answer.get("coverage") or {}).get("gaps") or []]
    if gaps:
        sections.append(DocumentPlanSection(title="Limitations and gaps", source="gaps"))
    if answer.get("sources"):
        sections.append(DocumentPlanSection(title="Sources", source="sources"))
    return DocumentPlan(
        title=str(answer.get("title") or "Intelligence Brief"),
        document_type="report",
        sections=sections,
        include_sources=True,
        include_tables=bool(answer.get("tables")),
        include_charts=bool(answer.get("charts")),
        include_diagrams=bool(answer.get("diagrams")),
        appendix=["sources"],
        fallback=True,
    )


def _sanitize_plan(raw: dict[str, Any], answer: dict[str, Any]) -> DocumentPlan | None:
    raw_sections = raw.get("sections")
    if not isinstance(raw_sections, list) or not raw_sections:
        return None
    section_ids = {str(item.get("id")) for item in answer.get("sections") or [] if isinstance(item, dict) and item.get("id")}
    sections: list[DocumentPlanSection] = []
    for item in raw_sections:
        if not isinstance(item, dict):
            return None
        source = str(item.get("source") or "").strip()
        if source not in PLAN_SOURCES:
            return None
        ids = [str(value) for value in item.get("ids") or [] if str(value).strip()]
        if source == "section" and (not ids or any(value not in section_ids for value in ids)):
            return None
        sections.append(
            DocumentPlanSection(
                title=str(item.get("title") or "Section")[:120],
                source=source,
                ids=ids,
            )
        )
    appendix = [str(value) for value in raw.get("appendix") or [] if str(value) in {"sources", "gaps", "next_steps"}]
    return DocumentPlan(
        title=str(raw.get("title") or answer.get("title") or "Intelligence Brief")[:160],
        subtitle=str(raw.get("subtitle") or "")[:200],
        document_type=str(raw.get("document_type") or "report")[:40],
        sections=sections,
        include_toc=bool(raw.get("include_toc", False)),
        include_sources=bool(raw.get("include_sources", True)),
        include_tables=bool(raw.get("include_tables", True)),
        include_charts=bool(raw.get("include_charts", True)),
        include_diagrams=bool(raw.get("include_diagrams", True)),
        appendix=appendix,
        fallback=False,
    )


class DocumentPlannerAgent:
    def __init__(self, model: LLM | None = None) -> None:
        self.model = model or default_llm

    async def plan(self, answer: dict[str, Any], instruction: str = "") -> DocumentPlan:
        fallback = default_plan(answer)
        if not getattr(self.model, "enabled", False):
            return fallback
        digest = json.dumps(_answer_digest(answer), ensure_ascii=False)
        messages = [
            {"role": "system", "content": load_prompt("document_planner")},
            {
                "role": "user",
                "content": f"<answer_digest>\n{digest[:6000]}\n</answer_digest>\n\n<instruction>\n{instruction[:500]}\n</instruction>",
            },
        ]
        try:
            raw = await self.model.complete_json(messages, temperature=0.0, max_tokens=900)
        except Exception:  # noqa: BLE001 - planner degradation is expected
            return fallback
        if not isinstance(raw, dict):
            return fallback
        return _sanitize_plan(raw, answer) or fallback
