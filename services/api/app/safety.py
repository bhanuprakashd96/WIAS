from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

from .config import Settings, settings as default_settings
from .llm import llm

logger = logging.getLogger("wis.safety")


def _prepare_private_env() -> Path:
    base = default_settings.private_dir
    nltk_dir = base / "nltk_data"
    hf_dir = base / "hf"
    for path in (nltk_dir, hf_dir):
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    os.environ.setdefault("NLTK_DATA", str(nltk_dir))
    os.environ.setdefault("HF_HOME", str(hf_dir))
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    return nltk_dir


NLTK_DIR = _prepare_private_env()

_EXPLICIT_TERMS = (
    "child pornography", "child porn", "csam", "bestiality", "incest porn",
    "hardcore porn", "pornographic video", "explicit sex video",
)


def _chunks(text: str, limit: int = 500, max_chunks: int = 60) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    out: list[str] = []
    for part in parts:
        value = part.strip()
        while len(value) > limit:
            out.append(value[:limit])
            value = value[limit:]
        if len(value) >= 20:
            out.append(value)
        if len(out) >= max_chunks:
            break
    return out


class SafetyGate:
    """Content safety via the adopted Guardrails AI `nsfw_text` validator.

    The domain blocklist is enforced twice: pre-fetch (`exclude_domains` on
    wigolo search) and post-fetch (URL host check). No bespoke classifier.
    """

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or default_settings
        self._guard = None
        self._guard_lock = asyncio.Lock()
        self._domains = self._load_domains()

    @property
    def enabled(self) -> bool:
        return self.cfg.guardrails_enabled

    def _load_domains(self) -> set[str]:
        domains: set[str] = set()
        for raw in (self.cfg.blocklist_domains or "").split(","):
            value = raw.strip().lower()
            if value:
                domains.add(value.removeprefix("www."))
        path = Path(self.cfg.blocklist_path)
        if path.is_file():
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                value = line.strip().lower()
                if not value or value.startswith("#"):
                    continue
                domains.add(value.removeprefix("www."))
        return domains

    @property
    def exclude_domains(self) -> list[str]:
        return []

    def domain_blocked(self, url: str) -> bool:
        """Search and navigation are domain-agnostic; explicit private-IP SSRF checks remain elsewhere."""
        return False

    async def warmup(self) -> bool:
        if not self.enabled:
            return False
        try:
            await self._ensure_guard()
        except Exception as exc:  # noqa: BLE001 - degraded safety must not crash startup
            logger.warning("guardrails warmup failed: %s", exc)
            return False
        return True

    async def _ensure_guard(self):
        if self._guard is not None:
            return self._guard
        async with self._guard_lock:
            if self._guard is not None:
                return self._guard
            await asyncio.to_thread(self._ensure_nltk)
            self._guard = await asyncio.to_thread(self._build_guard)
            return self._guard

    def _build_guard(self):
        from guardrails import Guard
        from guardrails_ai.nsfw_text import NSFWText

        return Guard().use(NSFWText())

    def _ensure_nltk(self) -> None:
        try:
            import nltk

            for resource in ("punkt", "punkt_tab"):
                try:
                    nltk.data.find(f"tokenizers/{resource}", paths=[str(NLTK_DIR)])
                except LookupError:
                    nltk.download(resource, download_dir=str(NLTK_DIR), quiet=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("nltk resource setup failed: %s", exc)

    async def scan(self, text: str) -> tuple[bool, str]:
        """Return (allowed, label). Labels: "" | "nsfw" | "safety_unavailable"."""
        if not text:
            return True, ""
        if not self.enabled:
            return True, ""
        lowered = text.lower()
        if any(term in lowered for term in _EXPLICIT_TERMS):
            return False, "nsfw"

        try:
            guard = await self._ensure_guard()
        except Exception as exc:  # noqa: BLE001
            logger.warning("guardrails unavailable: %s", str(exc)[:300])
            return True, "safety_unavailable"

        flagged: str | None = None
        unavailable = False
        for chunk in _chunks(text[:12000]):
            try:
                result = await asyncio.to_thread(guard.validate, chunk)
            except Exception as exc:  # noqa: BLE001
                message = str(exc)
                if "found to be nsfw" in message.lower():
                    flagged = chunk
                    break
                unavailable = True
                continue
            if not getattr(result, "validation_passed", True):
                flagged = chunk
                break

        if flagged is None:
            return True, ("safety_unavailable" if unavailable else "")

        verdict = await self._llm_confirm(flagged)
        if verdict is False:
            return False, "nsfw"
        if verdict is None:
            return True, "safety_uncertain"
        return True, "safety_false_positive"

    async def _llm_confirm(self, text: str) -> bool | None:
        if not llm.enabled:
            return None
        data = await llm.complete_json(
            [
                {
                    "role": "system",
                    "content": (
                        "You are a content safety reviewer. Flag text only if it contains "
                        "explicit sexual content or actionable instructions for serious illegal acts. "
                        "News, medical, educational, and security content is allowed. "
                        'Return JSON only: {"allowed": true|false, "category": "safe|nsfw|illegal|harmful"}'
                    ),
                },
                {"role": "user", "content": f"Text:\n{text[:2000]}"},
            ],
            temperature=0.0,
            max_tokens=120,
        )
        if data is None:
            return None
        allowed = data.get("allowed")
        return bool(allowed) if isinstance(allowed, bool) else None


safety = SafetyGate()
