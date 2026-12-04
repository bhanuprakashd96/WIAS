from __future__ import annotations

import io
import zipfile

from app.document_planner import DocumentPlan, DocumentPlanSection, default_plan
from app.documents import answer_to_markdown, render_docx, render_html, render_markdown, render_pdf


SAMPLE_ANSWER = {
    "title": "Example Report",
    "tldr": "Bottom line [s1].",
    "analysis": "Cross-source analysis [s1].",
    "confidence": "high",
    "sections": [
        {"id": "findings", "title": "Findings", "body": "Concrete body.", "bullets": ["Fact [s1]"]},
    ],
    "claims": [{"text": "Fact [s1]", "anchors": [{"source_id": "s1"}]}],
    "tables": [{"title": "Comparison", "columns": ["Column", "Value"], "rows": [["A", "1"]]}],
    "sources": [{"id": "s1", "title": "Primary", "url": "https://example.com"}],
    "coverage": {"gaps": ["missing detail"]},
    "next_steps": ["Do the next thing"],
}


def test_answer_to_markdown_preserves_plan_and_citations():
    md = answer_to_markdown(SAMPLE_ANSWER, default_plan(SAMPLE_ANSWER))

    assert "# Example Report" in md
    assert "[s1]" in md
    assert "| Column | Value |" in md
    assert "https://example.com" in md


def test_sources_are_always_preserved():
    plan = DocumentPlan(title="T", sections=[DocumentPlanSection(title="Lead", source="assessment")], include_sources=False)
    md = answer_to_markdown(SAMPLE_ANSWER, plan)

    assert "## Sources" in md
    assert "https://example.com" in md


def test_all_table_rows_are_preserved():
    answer = dict(SAMPLE_ANSWER)
    answer["tables"] = [{"title": "Big", "columns": ["N"], "rows": [[str(i)] for i in range(50)]}]
    md = answer_to_markdown(answer, default_plan(answer))

    assert "| 49 |" in md


def test_markdown_renderer_is_bytes():
    data = render_markdown(SAMPLE_ANSWER, default_plan(SAMPLE_ANSWER))

    assert data.startswith(b"# Example Report")


def test_html_and_pdf_render():
    plan = default_plan(SAMPLE_ANSWER)
    html = render_html(SAMPLE_ANSWER, plan)
    pdf = render_pdf(SAMPLE_ANSWER, plan)

    assert b"<html" in html.lower()
    assert b"<script" not in html.lower()
    assert pdf.startswith(b"%PDF")


def test_docx_is_valid_zip_with_document_xml():
    data = render_docx(SAMPLE_ANSWER, default_plan(SAMPLE_ANSWER))

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "word/document.xml" in archive.namelist()
        assert b"Example Report" in archive.read("word/document.xml")
