from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .llm import llm
from .prompts_loader import load_prompt
from .skill_registry import SkillSpec, skill_registry
from .url_safety import has_sensitive_url_data, redact_sensitive_urls

logger = logging.getLogger("wis.task_classifier")

_URL_RE = re.compile(r"https?://[^\s\)\]>\"'\`]+", re.IGNORECASE)

_SCRAPE_VERBS = re.compile(
    r"\b(scrape|extract\s+(?:the\s+)?(?:page|content|text|info|information|article)|save\s+(?:it\s+)?(?:to|as)\s*(?:\.?md|markdown)|export\s+(?:to\s+)?(?:\.?md|markdown)|markdown\s+file)\b",
    re.IGNORECASE,
)
_RECURSIVE_VERBS = re.compile(
    r"\b(crawl|recursively|recursive|all\s+pages|whole\s+site|entire\s+site|every\s+page|spider|paginate\s+through)\b",
    re.IGNORECASE,
)
_BOOKING_VERBS = re.compile(
    r"\b(book|booking|reserve|reservation|buy\s+tickets?|flight\s+tickets?|train\s+tickets?|bus\s+tickets?|movie\s+tickets?|checkout|appointment|book\s+a\s+(?:flight|hotel|table|slot|seat|ticket))\b",
    re.IGNORECASE,
)
_FORM_VERBS = re.compile(
    r"\b(apply\s+(?:for|to|on)|application|upload\s+(?:my\s+|the\s+|a\s+)?(?:resume|cv|pdf|file|document|attachment)|sign\s+up\s+on|register\s+on)\b",
    re.IGNORECASE,
)
_BROWSER_VERBS = re.compile(
    r"\b(browse|navigate|click|interact|fill|submit|select|update|save|post|delete|publish|favorite|"
    r"open\s+(?:the\s+)?(?:site|page|website)|inspect\s+(?:the\s+)?(?:site|page|website)|use\s+(?:the\s+)?browser)\b",
    re.IGNORECASE,
)
_BROWSER_WRITE_VERBS = re.compile(
    r"\b(submit|post|publish|update|change|save|delete|remove|send|add|follow|like|subscribe)\b",
    re.IGNORECASE,
)

_TASK_TO_SKILL = {
    "research_qa": "deep-research",
    "browser_automation": "browser-skill",
    "scrape_to_md": "url-scrape-markdown",
    "recursive_crawl": "recursive-crawl",
    "form_fill_and_upload": "browser-form-upload",
    "booking_transactional": "booking-checkout-hitl",
}


@dataclass(slots=True)
class TaskClassification:
    task_type: str
    skill_name: str
    confidence: float
    target_urls: list[str] = field(default_factory=list)
    output_format: str = "brief"
    requires_write: bool = False
    target_item_count: int = 0
    missing_user_inputs: list[str] = field(default_factory=list)
    rationale: str = ""
    skill: SkillSpec | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_type": self.task_type,
            "skill_name": self.skill_name,
            "confidence": round(self.confidence, 3),
            "target_urls": list(self.target_urls),
            "output_format": self.output_format,
            "requires_write": self.requires_write,
            "target_item_count": self.target_item_count,
            "missing_user_inputs": list(self.missing_user_inputs),
            "rationale": self.rationale,
            "subagent": self.skill.subagent if self.skill else "ResearchSubagent",
            "autonomy": self.skill.autonomy if self.skill else "A4",
        }


def extract_urls(text: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for match in _URL_RE.findall(text or ""):
        cleaned = match.rstrip(".,;:!?")
        if cleaned and not has_sensitive_url_data(cleaned) and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


class TaskClassifier:
    """Stage-1B operational task router pairing deterministic fast-paths with LLM classification."""

    def _heuristic(self, question: str, has_uploads: bool = False) -> TaskClassification | None:
        q = (question or "").strip()
        urls = extract_urls(q)
        booking = bool(_BOOKING_VERBS.search(q))
        form_upload = bool(_FORM_VERBS.search(q)) or (has_uploads and any(w in q.lower() for w in ("apply", "form", "upload", "fill", "submit")))
        recursive = bool(_RECURSIVE_VERBS.search(q))
        scrape = bool(_SCRAPE_VERBS.search(q))

        if booking:
            missing: list[str] = []
            if not urls and len(q.split()) < 6:
                missing.append("Booking site URL or exact destination/event and dates")
            return self._build(
                "booking_transactional",
                confidence=0.92,
                target_urls=urls,
                output_format="interactive_action",
                requires_write=True,
                missing_user_inputs=missing,
                rationale="Booking/reservation action requested.",
            )
        if form_upload:
            missing = []
            if not urls and "http" not in q.lower():
                missing.append("Target form or application URL")
            return self._build(
                "form_fill_and_upload",
                confidence=0.91,
                target_urls=urls,
                output_format="interactive_action",
                requires_write=True,
                missing_user_inputs=missing,
                rationale="Interactive form filling or document upload requested.",
            )
        if recursive and (urls or "site" in q.lower() or "website" in q.lower() or "domain" in q.lower()):
            return self._build(
                "recursive_crawl",
                confidence=0.90,
                target_urls=urls,
                output_format="structured_table",
                requires_write=False,
                rationale="Recursive goal-driven site traversal requested.",
            )
        if scrape and urls:
            return self._build(
                "scrape_to_md",
                confidence=0.95,
                target_urls=urls,
                output_format="markdown_file",
                requires_write=False,
                rationale="Explicit URL scrape to Markdown export requested.",
            )
        if urls and _BROWSER_VERBS.search(q):
            requires_write = bool(_BROWSER_WRITE_VERBS.search(q))
            return self._build(
                "browser_automation",
                confidence=0.93,
                target_urls=urls,
                output_format="interactive_action" if requires_write else "brief",
                requires_write=requires_write,
                rationale="Explicit Browser-Use navigation or interaction requested for a provided URL.",
            )
        if not urls and not has_uploads:
            return None
        if len(urls) == 1 and len(q.split()) <= 16 and not any(w in q.lower() for w in ("compare", "benchmark", "why", "explain", "research")):
            return self._build(
                "scrape_to_md",
                confidence=0.80,
                target_urls=urls,
                output_format="markdown_file",
                requires_write=False,
                rationale="Single URL extraction target detected.",
            )
        return None

    def _build(
        self,
        task_type: str,
        *,
        confidence: float = 0.85,
        target_urls: list[str] | None = None,
        output_format: str = "brief",
        requires_write: bool = False,
        target_item_count: int = 0,
        missing_user_inputs: list[str] | None = None,
        rationale: str = "",
    ) -> TaskClassification:
        tt = task_type if task_type in _TASK_TO_SKILL else "research_qa"
        skill = skill_registry.get_by_task_type(tt)
        skill_name = skill.name if skill else _TASK_TO_SKILL[tt]
        return TaskClassification(
            task_type=tt,
            skill_name=skill_name,
            confidence=max(0.0, min(1.0, float(confidence))),
            target_urls=list(target_urls or []),
            output_format=output_format,
            requires_write=requires_write or tt in {"form_fill_and_upload", "booking_transactional"},
            target_item_count=max(0, int(target_item_count or 0)),
            missing_user_inputs=[str(m).strip() for m in (missing_user_inputs or []) if str(m).strip()],
            rationale=rationale,
            skill=skill,
        )

    async def classify(self, question: str, has_uploads: bool = False) -> TaskClassification:
        question = redact_sensitive_urls(question or "")
        fast = self._heuristic(question, has_uploads=has_uploads)
        if fast is not None and (fast.task_type != "browser_automation" or not llm.enabled):
            return fast

        urls = extract_urls(question)
        sys_prompt = load_prompt(
            "task_classifier",
                "Classify the request into one of: research_qa, browser_automation, scrape_to_md, recursive_crawl, form_fill_and_upload, booking_transactional. Output JSON.",
        )
        skills_catalog = "\n".join(
            f"- {s.task_type} ({s.name}): {s.description}" for s in skill_registry.list_skills()
        )
        data = await llm.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"<skills>\n{skills_catalog}\n</skills>\n\n"
                        f"<has_uploaded_files>{has_uploads}</has_uploaded_files>\n"
                        f"<request>\n{question[:1500]}\n</request>"
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=450,
        )
        if isinstance(data, dict) and data.get("task_type"):
            return self._build(
                str(data.get("task_type") or "research_qa"),
                confidence=float(data.get("confidence") or 0.8),
                target_urls=urls,
                output_format=str(data.get("output_format") or "brief"),
                requires_write=bool(data.get("requires_write")),
                target_item_count=int(data.get("target_item_count") or 0),
                missing_user_inputs=data.get("missing_user_inputs") if isinstance(data.get("missing_user_inputs"), list) else [],
                rationale=str(data.get("rationale") or "")[:200],
            )
        if fast is not None:
            return fast
        return self._build(
            "research_qa",
            confidence=0.85,
            target_urls=urls,
            output_format="brief",
            rationale="Default deep-research skill selected.",
        )


task_classifier = TaskClassifier()
