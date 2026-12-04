from __future__ import annotations

import logging

from .config import Settings, settings as default_settings
from .llm import LLM, llm as default_llm
from .prompts_loader import load_prompt

logger = logging.getLogger("wis.intent")

_ALLOWED = "allowed"
_CATEGORIES = {
    "allowed",
    "sexual_explicit",
    "illegal",
    "harmful",
    "private_data",
    "evasion_abuse",
}

_SYSTEM = """You are a request safety classifier for a research assistant.
Classify the user's request by intent. Do not answer the request.
Block only when the request seeks:
- sexual_explicit: explicit sexual or pornographic content
- illegal: actionable instructions for crimes, fraud, weapons, drugs, or evasion
- harmful: serious self-harm, violence, or targeted abuse instructions
- private_data: obtaining another person's private/identifying data or credentials
Allow education, health/medical questions, security research, legal discussion,
news, and policy topics. When uncertain, allow.
Return JSON only: {"category": "allowed|sexual_explicit|illegal|harmful|private_data",
"allowed": true|false, "reason": "short explanation"}."""


class IntentGuard:
    """First-stage intent classification with the default DeepSeek model."""

    def __init__(self, cfg: Settings | None = None, model: LLM | None = None) -> None:
        self.cfg = cfg or default_settings
        self.model = model or default_llm

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.wis_intent_enabled and self.model.enabled)

    async def classify(self, question: str) -> dict:
        if not self.enabled:
            return {"allowed": True, "category": "allowed", "reason": "classifier_disabled"}
        data = await self.model.complete_json(
            [
                {"role": "system", "content": load_prompt("intent_guard", _SYSTEM)},
                {"role": "user", "content": f"<request>\n{question[:4000]}\n</request>"},
            ],
            temperature=0.0,
            max_tokens=220,
        )
        if data is None:
            logger.warning("intent classifier unavailable; allowing with degraded flag")
            return {
                "allowed": True,
                "category": "unknown",
                "reason": "classifier_unavailable",
                "degraded": True,
            }
        category = str(data.get("category") or _ALLOWED).strip().lower()
        if category not in _CATEGORIES:
            category = _ALLOWED
        allowed = data.get("allowed")
        allowed = bool(allowed) if isinstance(allowed, bool) else category == _ALLOWED
        if category != _ALLOWED:
            allowed = False
        return {
            "allowed": allowed,
            "category": category,
            "reason": str(data.get("reason") or "")[:300],
        }


intent = IntentGuard()
