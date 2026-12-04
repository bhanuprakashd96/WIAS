from __future__ import annotations

import json
import logging
import re
from typing import Any

from openai import AsyncOpenAI

from .config import Settings, settings as default_settings

logger = logging.getLogger("wis.llm")


class LLM:
    """Thin wrapper over the official OpenAI SDK against the DeepRelay endpoint."""

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or default_settings
        self._client: AsyncOpenAI | None = None

    @property
    def enabled(self) -> bool:
        return self.cfg.model_enabled

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                base_url=self.cfg.model_base_url,
                api_key=self.cfg.model_api_key,
                timeout=600,
                max_retries=1,
            )
        return self._client

    def _reasoning_kwargs(self, max_tokens: int) -> dict[str, Any]:
        # DeepSeek reasoning models consume max_tokens on thinking tokens first;
        # setting low reasoning effort prevents empty content on JSON calls.
        if "deepseek" in (self.cfg.model_name or "").lower():
            return {"reasoning_effort": "low"}
        return {}

    async def complete(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1600,
    ) -> str | None:
        if not self.enabled:
            return None
        try:
            response = await self._get_client().chat.completions.create(
                model=self.cfg.model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                **self._reasoning_kwargs(max_tokens),
            )
        except Exception as exc:  # noqa: BLE001 - model failure degrades the run
            logger.warning("LLM completion failed: %s", exc)
            return None
        content = response.choices[0].message.content if response.choices else None
        return content.strip() if content else None

    async def complete_json(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 1400,
    ) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        client = self._get_client()
        budget_tokens = max(max_tokens, 4096)
        extra = self._reasoning_kwargs(budget_tokens)
        response = None
        try:
            response = await client.chat.completions.create(
                model=self.cfg.model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=budget_tokens,
                response_format={"type": "json_object"},
                **extra,
            )
        except Exception:
            try:
                response = await client.chat.completions.create(
                    model=self.cfg.model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=budget_tokens,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("LLM JSON completion failed: %s", exc)
                return None

        parsed = _extract_json_from_response(response)
        if parsed is not None:
            return parsed

        msg = response.choices[0].message if response and response.choices else None
        preview = (msg.content or "")[:200] if msg else ""
        logger.warning("LLM JSON parse failed, retrying: %s", preview)
        try:
            retry = await client.chat.completions.create(
                model=self.cfg.model_name,
                messages=messages
                + [{"role": "system", "content": "Return ONLY a valid JSON object. No markdown fences, no commentary."}],
                temperature=0.0,
                max_tokens=min(max(budget_tokens * 2, 4096), 12000),
                **extra,
            )
            return _extract_json_from_response(retry)
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM JSON retry failed: %s", exc)
        return None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None


def _extract_json_from_response(response: Any) -> dict[str, Any] | None:
    if response is None or not getattr(response, "choices", None):
        return None
    msg = response.choices[0].message
    content = getattr(msg, "content", None) or ""
    parsed = _parse_json(content)
    if parsed is not None:
        return parsed
    model_extra = getattr(msg, "model_extra", None) or {}
    reasoning = getattr(msg, "reasoning_content", None) or model_extra.get("reasoning_content") or ""
    if reasoning:
        return _parse_json(str(reasoning))
    return None


def _parse_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            try:
                value = json.loads(text[start : end + 1])
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                pass
        if start != -1:
            try:
                import json_repair

                repaired = json_repair.loads(text[start:])
                return repaired if isinstance(repaired, dict) and repaired else None
            except Exception:  # noqa: BLE001
                pass
        return None


llm = LLM()
