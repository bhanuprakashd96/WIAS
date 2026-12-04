from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from . import db
from .llm import LLM, llm as default_llm
from .prompts_loader import load_prompt

logger = logging.getLogger("wis.memory")

_WIS_BRIEF_RE = re.compile(r"<!--WIS_BRIEF:([A-Za-z0-9+/=]+)-->")
_FOLLOWUP_RE = re.compile(
    r"\b(it|its|they|them|their|those|these|that|this|above|previous|prior|same|first|second|third|last|more|filter|only|narrow|expand|compare|instead|also|what about)\b",
    re.I,
)


@dataclass(slots=True)
class MemoryContext:
    session_id: str
    resolved_question: str
    context_text: str
    entities: list[str] = field(default_factory=list)
    active_urls: list[str] = field(default_factory=list)
    prior_run_ids: list[str] = field(default_factory=list)
    is_followup: bool = False


def derive_session_id(explicit_id: str | None, messages: list[dict[str, str]]) -> str:
    if explicit_id and explicit_id.strip():
        return explicit_id.strip()[:120]
    first_user = next((m["content"] for m in messages if m.get("role") == "user" and m.get("content")), "")
    digest = hashlib.sha1(first_user[:240].encode("utf-8", "ignore")).hexdigest()[:16]
    return f"chat_{digest}"


def _compact_assistant_message(content: str) -> tuple[str, dict[str, Any]]:
    meta: dict[str, Any] = {}
    matches = list(_WIS_BRIEF_RE.finditer(content or ""))
    match = matches[-1] if matches else None
    if match:
        try:
            brief = json.loads(base64.b64decode(match.group(1)).decode("utf-8", "ignore"))
            if isinstance(brief, dict):
                meta = {
                    "run_id": brief.get("run_id", ""),
                    "tldr": str(brief.get("tldr") or "")[:400],
                    "entities": [str(e) for e in (brief.get("entities") or [])[:12]],
                    "urls": [str(s.get("url")) for s in (brief.get("sources") or [])[:8] if isinstance(s, dict) and s.get("url")],
                }
        except Exception:  # noqa: BLE001
            pass
    cleaned = _WIS_BRIEF_RE.sub("", content or "").strip()
    if meta.get("tldr"):
        return meta["tldr"], meta
    return cleaned[:500], meta


class ChatMemory:
    """Multi-turn conversational memory persisted in SQLite + OpenAI message history."""

    def __init__(self, model: LLM | None = None) -> None:
        self.model = model or default_llm

    def record_user_turn(self, session_id: str, question: str) -> int:
        return db.append_chat_turn(session_id, "user", question)

    def record_assistant_turn(self, session_id: str, answer: dict[str, Any] | None, run_id: str = "") -> int:
        if not answer:
            return db.append_chat_turn(session_id, "assistant", "No verifiable answer.", run_id=run_id)
        tldr = str(answer.get("tldr") or "")[:600]
        entities = [str(e) for e in (answer.get("entities") or [])[:20]]
        urls = [str(s.get("url")) for s in (answer.get("sources") or [])[:10] if isinstance(s, dict) and s.get("url")]
        tables = answer.get("tables") or []
        compact_meta = {
            "run_id": run_id or answer.get("run_id", ""),
            "entities": entities,
            "urls": urls,
            "table_rows": sum(len(t.get("rows") or []) for t in tables if isinstance(t, dict)),
        }
        existing = db.get_chat_session(session_id) or {}
        merged_entities = list(dict.fromkeys((existing.get("entities") or []) + entities))[:40]
        merged_urls = list(dict.fromkeys((existing.get("active_urls") or []) + urls))[:20]
        summary_lines = [tldr] if tldr else []
        if existing.get("summary"):
            summary_lines.insert(0, str(existing["summary"])[:600])
        db.upsert_chat_session(
            session_id,
            summary=" | ".join(summary_lines)[-1200:],
            entities=merged_entities,
            active_urls=merged_urls,
        )
        return db.append_chat_turn(session_id, "assistant", tldr or "Completed research run.", run_id=run_id, metadata=compact_meta)

    async def prepare(
        self,
        session_id: str,
        current_question: str,
        raw_messages: list[dict[str, str]],
    ) -> MemoryContext:
        session = db.get_chat_session(session_id)
        turns: list[dict[str, Any]] = (session or {}).get("turns") or []

        # Backfill prior turns from stateless OpenAI messages[] when DB has none yet.
        if not turns and len(raw_messages) > 1:
            for msg in raw_messages[:-1][-8:]:
                role = msg.get("role") or "user"
                text, meta = _compact_assistant_message(msg.get("content") or "") if role == "assistant" else (msg.get("content") or "", {})
                if text:
                    turns.append({"role": role, "content": text, "run_id": meta.get("run_id"), "metadata": meta})

        if not turns:
            return MemoryContext(session_id=session_id, resolved_question=current_question, context_text="")

        entities: list[str] = list((session or {}).get("entities") or [])
        active_urls: list[str] = list((session or {}).get("active_urls") or [])
        prior_run_ids: list[str] = []
        transcript_lines: list[str] = []
        for turn in turns[-8:]:
            role = turn.get("role", "user")
            content = str(turn.get("content") or "")[:450]
            if content:
                transcript_lines.append(f"{role.upper()}: {content}")
            rid = turn.get("run_id")
            if rid and rid not in prior_run_ids:
                prior_run_ids.append(rid)
            meta = turn.get("metadata") or {}
            for e in meta.get("entities") or []:
                if e not in entities:
                    entities.append(e)
            for u in meta.get("urls") or []:
                if u not in active_urls:
                    active_urls.append(u)

        context_text = "\n".join(transcript_lines)
        if entities:
            context_text += f"\nActive entities: {', '.join(entities[:15])}"
        if active_urls:
            context_text += f"\nPrior authoritative URLs: {', '.join(active_urls[:8])}"

        is_followup = bool(_FOLLOWUP_RE.search(current_question)) or len(current_question.split()) <= 8
        resolved = current_question
        if is_followup:
            resolved = await self._rewrite_followup(current_question, context_text)

        return MemoryContext(
            session_id=session_id,
            resolved_question=resolved,
            context_text=context_text[:3000],
            entities=entities[:25],
            active_urls=active_urls[:12],
            prior_run_ids=prior_run_ids[-3:],
            is_followup=is_followup,
        )

    async def _rewrite_followup(self, question: str, context_text: str) -> str:
        if not getattr(self.model, "enabled", False):
            last_user = next((line[6:] for line in reversed(context_text.splitlines()) if line.startswith("USER: ")), "")
            return f"{last_user} — Follow-up: {question}" if last_user else question
        sys_prompt = load_prompt(
            "memory_rewrite",
            (
                "Rewrite the user's follow-up message into a self-contained search/research question "
                "using the conversation history. Preserve all constraints (company, locations, filters, roles). "
                'Return JSON only: {"resolved_question": "..."}'
            ),
        )
        data = await self.model.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"<conversation_history>\n{context_text[:2000]}\n</conversation_history>\n\n"
                        f"<follow_up>\n{question}\n</follow_up>"
                    ),
                },
            ],
            temperature=0.0,
            max_tokens=400,
        )
        rewritten = str((data or {}).get("resolved_question") or "").strip()
        return rewritten if len(rewritten) >= 4 else question


chat_memory = ChatMemory()
