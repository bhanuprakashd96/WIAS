from __future__ import annotations

import asyncio
import hashlib
import html as html_lib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import db
from .config import settings
from .document_planner import DocumentPlan, DocumentPlannerAgent, default_plan
from .models import new_id


_CSS = (
    "body{font-family:-apple-system,Segoe UI,sans-serif;font-size:11pt;line-height:1.5;"
    "margin:2.2cm;color:#17202a}"
    "h1{font-size:22pt;margin:0 0 6pt}h2{font-size:14pt;margin:18pt 0 6pt;border-bottom:1px solid #d5d8dc;padding-bottom:3pt}"
    "h3{font-size:12pt;margin:12pt 0 4pt}p{margin:0 0 8pt}ul,ol{margin:0 0 8pt 18pt}"
    "table{border-collapse:collapse;width:100%;margin:8pt 0}th,td{border:1px solid #c9ced6;padding:5pt 6pt;text-align:left;vertical-align:top}"
    "th{background:#eef1f4}pre{background:#f5f6f7;padding:8pt;overflow-x:auto;font-size:9pt}"
    ".meta{color:#5d6d7e;font-size:9pt;margin-bottom:12pt}"
)


def _table_markdown(table: dict[str, Any]) -> list[str]:
    cols = [str(value) for value in table.get("columns") or []]
    rows = table.get("rows") or []
    if not cols or not rows:
        return []
    lines: list[str] = []
    if table.get("title"):
        lines += [f"### {table['title']}", ""]
    lines.append("| " + " | ".join(cols) + " |")
    lines.append("| " + " | ".join("---" for _ in cols) + " |")
    for row in rows:
        cells = [str(value).replace("\n", " ").replace("|", "/") for value in row]
        while len(cells) < len(cols):
            cells.append("")
        lines.append("| " + " | ".join(cells[: len(cols)]) + " |")
    lines.append("")
    return lines


def _section_markdown(section: dict[str, Any]) -> list[str]:
    title = str(section.get("title") or section.get("id") or "Section").strip()
    body = str(section.get("body") or "").strip()
    bullets = [str(item).strip() for item in section.get("bullets") or [] if str(item).strip()]
    if not body and not bullets:
        return []
    lines = [f"## {title}", ""]
    if body:
        lines += [body, ""]
    lines += [f"- {item}" for item in bullets]
    if bullets:
        lines.append("")
    return lines


def answer_to_markdown(answer: dict[str, Any], plan: DocumentPlan) -> str:
    data = answer or {}
    title = plan.title or str(data.get("title") or "Intelligence Brief")
    lines: list[str] = [f"# {title}", ""]
    if plan.subtitle:
        lines += [f"_{plan.subtitle}_", ""]
    confidence = str(data.get("confidence") or "low").title()
    sources = data.get("sources") or []
    lines += [f"**Confidence:** {confidence}  ·  **Sources:** {len(sources)}", ""]

    sections_by_id = {
        str(item.get("id")): item
        for item in data.get("sections") or []
        if isinstance(item, dict) and item.get("id")
    }
    tables = [item for item in data.get("tables") or [] if isinstance(item, dict)]
    charts = [item for item in data.get("charts") or [] if isinstance(item, dict)]
    diagrams = [item for item in data.get("diagrams") or [] if isinstance(item, dict)]
    coverage = data.get("coverage") or {}

    include_sources = False
    for section in plan.sections:
        source = section.source
        if source == "assessment":
            if str(data.get("tldr") or "").strip():
                lines += ["## Executive summary", "", str(data["tldr"]).strip(), ""]
        elif source == "analysis":
            if str(data.get("analysis") or "").strip():
                lines += ["## Analysis", "", str(data["analysis"]).strip(), ""]
        elif source == "section":
            for section_id in section.ids:
                item = sections_by_id.get(section_id)
                if item:
                    lines += _section_markdown(item)
        elif source == "claims":
            claims = [item for item in data.get("claims") or [] if isinstance(item, dict)]
            bullets = [str(item).strip() for item in data.get("bullets") or [] if str(item).strip()]
            if claims or bullets:
                lines += [f"## {section.title or 'Findings'}", ""]
                claims_by_text = {str(item.get("text") or ""): item for item in claims}
                for index, bullet in enumerate(bullets or [str(item.get("text") or "") for item in claims], 1):
                    claim = claims_by_text.get(bullet) or {}
                    refs = sorted(
                        {
                            str(anchor.get("source_id"))
                            for anchor in claim.get("anchors") or []
                            if isinstance(anchor, dict) and anchor.get("source_id")
                        }
                    )
                    suffix = f" [{', '.join(refs)}]" if refs else ""
                    lines.append(f"{index}. {bullet}{suffix}")
                lines.append("")
        elif source == "tables" and plan.include_tables:
            for table in tables:
                lines += _table_markdown(table)
        elif source == "charts" and plan.include_charts:
            for chart in charts:
                series = [item for item in chart.get("series") or [] if isinstance(item, dict)]
                if not series:
                    continue
                lines += [f"### {chart.get('title') or 'Metrics'}", ""]
                lines += _table_markdown({"columns": ["Label", "Value"], "rows": [[item.get("label"), item.get("value")] for item in series]})
        elif source == "diagrams" and plan.include_diagrams:
            for diagram in diagrams:
                if not diagram.get("mermaid"):
                    continue
                lines += [f"### {diagram.get('title') or 'Diagram'}", "", "```mermaid", str(diagram["mermaid"]), "```", ""]
        elif source == "gaps":
            gaps = [str(item) for item in coverage.get("gaps") or []]
            if gaps:
                lines += [f"## {section.title or 'Limitations and gaps'}", ""]
                lines += [f"- {item}" for item in gaps]
                lines.append("")
        elif source == "next_steps":
            steps = [str(item) for item in data.get("next_steps") or []]
            if steps:
                lines += [f"## {section.title or 'Next steps'}", ""]
                lines += [f"- {item}" for item in steps]
                lines.append("")
        elif source == "sources":
            include_sources = True

    for appendix in plan.appendix:
        if appendix == "sources":
            include_sources = True
        elif appendix == "gaps":
            gaps = [str(item) for item in coverage.get("gaps") or []]
            if gaps and not any(section.source == "gaps" for section in plan.sections):
                lines += ["## Limitations and gaps", ""] + [f"- {item}" for item in gaps] + [""]
        elif appendix == "next_steps":
            steps = [str(item) for item in data.get("next_steps") or []]
            if steps and not any(section.source == "next_steps" for section in plan.sections):
                lines += ["## Next steps", ""] + [f"- {item}" for item in steps] + [""]

    if sources:
        lines += ["## Sources", ""]
        for item in sources:
            if not isinstance(item, dict):
                continue
            lines.append(f"- [{item.get('id') or '?'}] {item.get('title') or item.get('url') or ''} — {item.get('url') or ''}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_markdown(answer: dict[str, Any], plan: DocumentPlan) -> bytes:
    return answer_to_markdown(answer, plan).encode("utf-8")


def render_html(answer: dict[str, Any], plan: DocumentPlan) -> bytes:
    from markdown_it import MarkdownIt

    body = MarkdownIt("commonmark", {"html": False}).render(answer_to_markdown(answer, plan))
    title = html_lib.escape(plan.title or str(answer.get("title") or "Intelligence Brief"))
    document = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{title}</title><style>{_CSS}</style></head><body>{body}</body></html>"
    )
    return document.encode("utf-8")


def render_pdf(answer: dict[str, Any], plan: DocumentPlan) -> bytes:
    from weasyprint import HTML

    document = render_html(answer, plan).decode("utf-8")
    return HTML(string=document, base_url=None).write_pdf()


def render_docx(answer: dict[str, Any], plan: DocumentPlan) -> bytes:
    from docx import Document

    document = Document()
    markdown = answer_to_markdown(answer, plan)
    table_buffer: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_buffer
        if len(table_buffer) >= 2:
            columns = table_buffer[0]
            rows = [row for row in table_buffer[2:] if row]
            table = document.add_table(rows=1, cols=len(columns))
            table.style = "Table Grid"
            for index, value in enumerate(columns):
                table.rows[0].cells[index].text = value
            for row in rows:
                cells = table.add_row().cells
                for index in range(min(len(cells), len(row))):
                    cells[index].text = row[index]
        table_buffer = []

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            table_buffer.append(cells)
            continue
        flush_table()
        if not line.strip():
            continue
        if line.startswith("# "):
            document.add_heading(line[2:].strip(), level=0)
        elif line.startswith("## "):
            document.add_heading(line[3:].strip(), level=1)
        elif line.startswith("### "):
            document.add_heading(line[4:].strip(), level=2)
        elif line.startswith("- "):
            document.add_paragraph(line[2:].strip(), style="List Bullet")
        elif re.match(r"^\d+\.\s+", line):
            document.add_paragraph(re.sub(r"^\d+\.\s+", "", line), style="List Number")
        elif line.startswith("```"):
            continue
        else:
            document.add_paragraph(re.sub(r"[*_`]", "", line))
    flush_table()

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


_FORMATS = {"pdf": "pdf", "docx": "docx", "html": "html", "md": "md", "markdown": "md"}
_FORMAT_RE = (
    ("pdf", re.compile(r"\bpdf\b", re.IGNORECASE)),
    ("docx", re.compile(r"\b(docx|word\s*(?:doc|document|file)?)\b", re.IGNORECASE)),
    ("html", re.compile(r"\bhtml\b", re.IGNORECASE)),
    ("md", re.compile(r"\b(markdown|md)\b", re.IGNORECASE)),
)
_DOCUMENT_WORD_RE = re.compile(r"\bdocument\b", re.IGNORECASE)
_DOC_VERB_RE = re.compile(r"\b(export|download|convert|save|generate|make|write|as\s+a|as\s+an)\b", re.IGNORECASE)
_MAX_BYTES = 25 * 1024 * 1024
_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "html": "text/html; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
}
_SUFFIX = {"pdf": ".pdf", "docx": ".docx", "html": ".html", "md": ".md"}


class DocumentRenderError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class DocumentIntent:
    format: str
    instruction: str = ""


def detect_document_intent(question: str) -> DocumentIntent | None:
    text = (question or "").strip()
    if not text or not _DOC_VERB_RE.search(text):
        return None
    matches = [(match.start(), fmt) for fmt, pattern in _FORMAT_RE if (match := pattern.search(text))]
    if matches:
        _, fmt = min(matches)
    elif _DOCUMENT_WORD_RE.search(text):
        fmt = "pdf"
    else:
        return None
    return DocumentIntent(format=fmt, instruction=text[:500])


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return slug[:72] or "document"


def merge_attachment(answer: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    collection = answer.setdefault("collection", {})
    attachments = collection.setdefault("attachments", [])
    entry = {
        "document_id": record["id"],
        "format": record["format"],
        "filename": record["filename"],
        "size_bytes": record["size_bytes"],
        "download_url": f"/v1/documents/{record['id']}",
        "created_at": record.get("created_at"),
        "run_id": record["run_id"],
    }
    attachments[:] = [item for item in attachments if item.get("document_id") != record["id"]]
    attachments.append(entry)
    return answer


class DocumentService:
    def __init__(
        self,
        root: str | Path | None = None,
        planner: DocumentPlannerAgent | None = None,
        renderers: dict[str, Callable[[dict[str, Any], DocumentPlan], bytes]] | None = None,
    ) -> None:
        self.root = Path(root or Path(settings.data_dir) / "exports")
        self.planner = planner or DocumentPlannerAgent()
        self.renderers = {
            "md": render_markdown,
            "html": render_html,
            "pdf": render_pdf,
            "docx": render_docx,
            **(renderers or {}),
        }
        self._plans: dict[tuple[str, str, str], DocumentPlan] = {}

    def list(self, run_id: str) -> list[dict[str, Any]]:
        return db.list_generated_documents(run_id)

    def _plan(self, run_id: str, answer: dict[str, Any], instruction: str) -> tuple[DocumentPlan, str, str]:
        stable = json.loads(json.dumps(answer, default=str, ensure_ascii=False))
        if isinstance(stable.get("collection"), dict):
            stable["collection"].pop("attachments", None)
        if not stable.get("collection"):
            stable.pop("collection", None)
        answer_hash = hashlib.sha256(
            json.dumps(stable, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        instruction_hash = hashlib.sha256(instruction.strip().lower().encode("utf-8")).hexdigest()
        key = (run_id, answer_hash, instruction_hash)
        plan = self._plans.get(key)
        if plan is None:
            try:
                plan = asyncio.run(self.planner.plan(answer, instruction))
            except Exception:  # noqa: BLE001 - planner fallback is intentional
                plan = default_plan(answer)
            self._plans[key] = plan
            if plan.fallback:
                db.append_event(run_id, "document_plan_fallback", {"reason": "planner_unavailable_or_invalid"})
        return plan, answer_hash, instruction_hash

    def create(self, run_id: str, fmt: str, instruction: str = "") -> dict[str, Any]:
        run = db.get_run(run_id)
        if not run or not isinstance(run.get("answer"), dict):
            raise KeyError(run_id)
        normalized = _FORMATS.get((fmt or "").strip().lower())
        if not normalized:
            raise ValueError("unsupported document format")
        answer = run["answer"]
        plan, answer_hash, instruction_hash = self._plan(run_id, answer, instruction)
        renderer = self.renderers[normalized]
        try:
            data = renderer(answer, plan)
        except Exception as exc:  # noqa: BLE001 - surfaced as a controlled error
            raise DocumentRenderError(str(exc)) from exc
        if not data or len(data) > _MAX_BYTES:
            raise DocumentRenderError("document exceeds the 25 MB limit")
        document_id = new_id("doc")
        directory = self.root / run_id / "documents"
        directory.mkdir(parents=True, exist_ok=True)
        filename = f"{_slugify(plan.title or str(answer.get('title') or 'document'))}{_SUFFIX[normalized]}"
        path = directory / f"{document_id}_{filename}"
        path.write_bytes(data)
        record = db.save_generated_document(
            document_id,
            run_id,
            settings.local_owner_id,
            normalized,
            filename,
            str(path.resolve()),
            hashlib.sha256(data).hexdigest(),
            len(data),
            plan.model_dump_json(),
            answer_hash,
            instruction_hash,
            "ready",
        )
        updated = merge_attachment(answer, record)
        db.save_run_answer(run_id, updated)
        record["download_url"] = f"/v1/documents/{document_id}"
        record["content_type"] = _MIME[normalized]
        return record
