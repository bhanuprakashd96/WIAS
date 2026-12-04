from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

_DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"
_COMMENT_PREFIX_RE = re.compile(r"^\s*<!--.*?-->\s*", re.DOTALL)
_CACHE: dict[Path, tuple[int, str]] = {}


def prompts_dir() -> Path:
    override = os.environ.get("WIS_PROMPTS_DIR", "").strip()
    return Path(override) if override else _DEFAULT_PROMPTS_DIR


def load_prompt(name: str, fallback: str = "") -> str:
    """Load a markdown prompt from prompts/<name>.md with mtime-based hot reload."""
    filename = name if name.endswith(".md") else f"{name}.md"
    path = prompts_dir() / filename
    try:
        stat = path.stat()
    except OSError:
        return fallback
    cached = _CACHE.get(path)
    if cached and cached[0] == stat.st_mtime_ns:
        return cached[1]
    raw = path.read_text(encoding="utf-8", errors="ignore")
    cleaned = _COMMENT_PREFIX_RE.sub("", raw, count=1).strip()
    text = cleaned or fallback
    _CACHE[path] = (stat.st_mtime_ns, text)
    return text


def render_prompt(name: str, fallback: str = "", **variables: Any) -> str:
    """Render `{var}` placeholders safely without breaking literal JSON `{}` braces."""
    text = load_prompt(name, fallback=fallback)
    for key, value in variables.items():
        text = text.replace(f"{{{key}}}", str(value))
    return text
