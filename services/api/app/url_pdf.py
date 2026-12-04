from __future__ import annotations

import html
import logging
from typing import Any

from .wigolo_client import WigoloClient

logger = logging.getLogger("wis.url_pdf")

_CSS = (
    "body{font-family:sans-serif;font-size:11pt;line-height:1.45;margin:2cm;color:#111}"
    "h1,h2,h3{line-height:1.2}img{max-width:100%}"
    "a{color:#0645ad}code,pre{font-family:monospace}"
    ".source{color:#555;font-size:9pt;margin-bottom:1em}"
)


def markdown_to_html(markdown: str) -> str:
    try:
        from markdown_it import MarkdownIt
        body = MarkdownIt("commonmark", {"html": False}).render(markdown)
    except ImportError:
        body = f"<pre>{html.escape(markdown)}</pre>"
    return body


def render_pdf(title: str, source_url: str, markdown: str) -> bytes:
    from weasyprint import HTML
    body = markdown_to_html(markdown)
    document = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
        f"<style>{_CSS}</style></head><body>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p class='source'>Source: <a href='{html.escape(source_url)}'>{html.escape(source_url)}</a></p>"
        f"{body}</body></html>"
    )
    return HTML(string=document, base_url=source_url).write_pdf()


async def url_to_pdf(wigolo: WigoloClient, url: str, title: str | None = None) -> bytes:
    if not wigolo.enabled:
        raise RuntimeError("wigolo_not_configured")
    fetched = await wigolo.fetch(url)
    markdown = str((fetched or {}).get("markdown") or "").strip()
    if not markdown:
        raise RuntimeError("no_content_fetched")
    page_title = title or str((fetched or {}).get("title") or url)
    return render_pdf(page_title, url, markdown)
