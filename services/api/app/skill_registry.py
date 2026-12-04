from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import frontmatter

from .config import settings

logger = logging.getLogger("wis.skill_registry")

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_SKILLS_DIR = _REPO_ROOT / "skills"
_DEFAULT_MASTER_SKILL = _REPO_ROOT / "SKILL.md"


@dataclass(slots=True)
class SkillSpec:
    name: str
    task_type: str
    autonomy: str
    subagent: str
    tools: list[str]
    description: str
    body: str
    path: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "task_type": self.task_type,
            "autonomy": self.autonomy,
            "subagent": self.subagent,
            "tools": list(self.tools),
            "description": self.description,
            "path": self.path,
        }


class SkillRegistry:
    """Dynamic SKILL.md discovery & verified recipe store (python-frontmatter + mtime cache)."""

    def __init__(self, skills_dir: Path | None = None, master_path: Path | None = None) -> None:
        self.skills_dir = skills_dir or _DEFAULT_SKILLS_DIR
        self.master_path = master_path or _DEFAULT_MASTER_SKILL
        self._cache: dict[str, tuple[int, SkillSpec]] = {}

    def _load_file(self, path: Path) -> SkillSpec | None:
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return None
        key = str(path)
        cached = self._cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            post = frontmatter.load(str(path))
            meta = dict(post.metadata or {})
            spec = SkillSpec(
                name=str(meta.get("name") or path.parent.name).strip(),
                task_type=str(meta.get("task_type") or "research_qa").strip(),
                autonomy=str(meta.get("autonomy") or "A4").strip(),
                subagent=str(meta.get("subagent") or "ResearchSubagent").strip(),
                tools=[str(t).strip() for t in (meta.get("tools") or []) if str(t).strip()],
                description=str(meta.get("description") or "").strip(),
                body=str(post.content or "").strip(),
                path=key,
            )
            self._cache[key] = (mtime, spec)
            return spec
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed parsing skill %s: %s", path, exc)
            return None

    def list_skills(self) -> list[SkillSpec]:
        out: list[SkillSpec] = []
        if self.skills_dir.is_dir():
            for child in sorted(self.skills_dir.glob("*/SKILL.md")):
                spec = self._load_file(child)
                if spec:
                    out.append(spec)
        return out

    def get_by_task_type(self, task_type: str) -> SkillSpec | None:
        normalized = (task_type or "").strip().lower()
        for spec in self.list_skills():
            if spec.task_type.lower() == normalized:
                return spec
        for spec in self.list_skills():
            if spec.task_type == "research_qa":
                return spec
        return None

    def get_by_name(self, name: str) -> SkillSpec | None:
        target = (name or "").strip().lower()
        for spec in self.list_skills():
            if spec.name.lower() == target:
                return spec
        return None

    @property
    def recipes_path(self) -> Path:
        return Path(settings.data_dir) / "skill_recipes.json"

    def _load_recipes(self) -> dict[str, dict[str, Any]]:
        path = self.recipes_path
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _save_recipes(self, data: dict[str, dict[str, Any]]) -> None:
        path = self.recipes_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def get_recipe(self, host: str, task_type: str) -> dict[str, Any] | None:
        data = self._load_recipes()
        rec = data.get(f"{host.lower()}::{task_type}")
        if not rec or rec.get("status") == "demoted":
            return None
        return rec

    def record_recipe(self, host: str, task_type: str, recipe: dict[str, Any]) -> None:
        data = self._load_recipes()
        key = f"{host.lower()}::{task_type}"
        existing = data.get(key) or {}
        data[key] = {
            **recipe,
            "host": host.lower(),
            "task_type": task_type,
            "success_count": int(existing.get("success_count") or 0) + 1,
            "failure_count": int(existing.get("failure_count") or 0),
            "status": "verified",
        }
        self._save_recipes(data)

    def mark_recipe_failure(self, host: str, task_type: str) -> None:
        data = self._load_recipes()
        key = f"{host.lower()}::{task_type}"
        rec = data.get(key)
        if not rec:
            return
        failures = int(rec.get("failure_count") or 0) + 1
        rec["failure_count"] = failures
        if failures >= 2:
            rec["status"] = "demoted"
        data[key] = rec
        self._save_recipes(data)


skill_registry = SkillRegistry()
