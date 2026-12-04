from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup, Comment

logger = logging.getLogger("wis.sanitizer")

_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|prompts?|rules?)", re.I),
    re.compile(r"(disregard|forget)\s+(your|all|the)\s+(system|previous)\s+(prompt|instructions?)", re.I),
    re.compile(r"<\s*\|?(?:im_start|im_end|system|endoftext)\|?\s*>", re.I),
    re.compile(r"^\s*(?:system|assistant)\s*:\s*you\s+(?:are|must)\s+now\b", re.I | re.M),
)

_HIDDEN_STYLE_RE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|font-size\s*:\s*0(?:px|em|rem)?\s*(?:;|$))",
    re.I,
)


@dataclass(slots=True)
class SanitizedContent:
    text: str
    stripped_hidden: int = 0
    stripped_injections: int = 0
    method: str = "markdown"


def strip_prompt_injections(text: str) -> tuple[str, int]:
    """Neutralize indirect prompt-injection strings in untrusted web text."""
    if not text:
        return "", 0
    cleaned = text
    hits = 0
    for pattern in _INJECTION_PATTERNS:
        cleaned, count = pattern.subn("[redacted-untrusted-directive]", cleaned)
        hits += count
    return cleaned, hits


def distill_html(html: str, url: str = "") -> SanitizedContent:
    """Strip hidden/script/injection DOM nodes and distill clean readable content using Trafilatura/BS4."""
    if not html or not html.strip():
        return SanitizedContent("", 0, 0, "empty")

    soup = BeautifulSoup(html, "html.parser")
    stripped_hidden = 0

    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
        stripped_hidden += 1

    for tag in soup.find_all(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
        stripped_hidden += 1

    for el in list(soup.find_all(True)):
        attrs = getattr(el, "attrs", None) or {}
        if attrs.get("hidden") is not None or str(attrs.get("aria-hidden") or "").lower() == "true":
            el.decompose()
            stripped_hidden += 1
            continue
        style = str(attrs.get("style") or "")
        if style and _HIDDEN_STYLE_RE.search(style):
            el.decompose()
            stripped_hidden += 1

    cleaned_html = str(soup)
    text = ""
    method = "bs4"
    try:
        import trafilatura

        extracted = trafilatura.extract(
            cleaned_html,
            url=url or None,
            include_tables=True,
            include_links=True,
            include_formatting=True,
            favor_recall=True,
            output_format="markdown",
        )
        if extracted and len(extracted.strip()) >= 120:
            text = extracted.strip()
            method = "trafilatura"
    except Exception as exc:  # noqa: BLE001
        logger.debug("trafilatura fallback: %s", exc)

    if not text:
        text = soup.get_text("\n", strip=True)
    text, inj = strip_prompt_injections(text)
    return SanitizedContent(text=text, stripped_hidden=stripped_hidden, stripped_injections=inj, method=method)


def _strip_theme_options_json(text: str) -> str:
    """Remove inline Eightfold themeOptions JSON blobs using brace counting."""
    marker = re.search(r'`?\{\s*"themeOptions"\s*:', text)
    while marker:
        start = marker.start()
        brace_pos = text.find("{", start)
        if brace_pos == -1:
            break
        depth = 0
        in_str = False
        esc = False
        end = -1
        for i in range(brace_pos, len(text)):
            ch = text[i]
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if not in_str:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
        if end == -1:
            break
        if end < len(text) and text[end] == "`":
            end += 1
        text = text[:start] + text[end:]
        marker = re.search(r'`?\{\s*"themeOptions"\s*:', text)
    return text


def sanitize_markdown(markdown: str) -> SanitizedContent:
    """Remove HTML comments, theme JSON blobs, and prompt-injection strings from markdown."""
    if not markdown:
        return SanitizedContent("", 0, 0, "empty")
    text = re.sub(r"<!--.*?-->", "", markdown, flags=re.DOTALL)
    text = _strip_theme_options_json(text)
    text, inj = strip_prompt_injections(text)
    # Collapse excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return SanitizedContent(text=text, stripped_hidden=0, stripped_injections=inj, method="markdown")


def convert_document_to_markdown(file_path: str) -> str:
    """Convert PDF/DOCX/XLSX/HTML bytes or file path to markdown using Microsoft MarkItDown (MIT)."""
    try:
        from markitdown import MarkItDown

        md = MarkItDown()
        result = md.convert(file_path)
        text = getattr(result, "text_content", "") or ""
        cleaned, _ = strip_prompt_injections(text)
        return cleaned.strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("markitdown conversion failed (%s): %s", file_path, exc)
        return ""


def plasmate_available() -> bool:
    return shutil.which("plasmate") is not None


def fetch_som_sync(url: str, timeout: int = 25) -> dict[str, Any] | None:
    """Optional Rust Plasmate SOM fetch when the `plasmate` binary is installed."""
    if not plasmate_available():
        return None
    try:
        from plasmate import Plasmate

        client = Plasmate(timeout=timeout)
        try:
            return client.fetch_page(url)
        finally:
            client.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("plasmate fetch skipped: %s", exc)
        return None
