from __future__ import annotations

from app.url_pdf import markdown_to_html, render_pdf


def test_markdown_to_html_escapes_and_renders():
    html = markdown_to_html("# Title\n\n**bold** and [x](https://e.com)")
    assert "<h1>" in html and "Title" in html
    assert "<strong>" in html


def test_markdown_to_html_does_not_emit_raw_html():
    html = markdown_to_html("<script>alert(1)</script>")
    assert "<script>" not in html


def test_render_pdf_produces_pdf_bytes():
    pdf = render_pdf("My Title", "https://example.com", "# Hi\n\nWorld")
    assert pdf[:4] == b"%PDF"
    assert len(pdf) > 1000
