from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from .llm import LLM
from .models import ClaimCluster, InformationUnit
from .prompts_loader import render_prompt

logger = logging.getLogger("wis.pipeline")

_STOP = {
    "the", "and", "for", "are", "was", "were", "with", "that", "this", "from",
    "have", "has", "had", "not", "but", "you", "your", "its", "their", "they",
    "can", "will", "would", "should", "could", "about", "into", "than", "then",
    "there", "these", "those", "when", "what", "which", "who", "how", "why",
    "said", "says", "also", "more", "most", "some", "such", "only",
}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if w not in _STOP}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def _unit_id(text: str) -> str:
    return "u_" + hashlib.sha1(_normalize(text).encode()).hexdigest()[:10]


_EXTRACT_PROMPT = """Extract atomic, factual information units and concrete list records from the documents.
Each unit must:
- be a single verifiable fact, number, date, place, action, relationship, or concrete listing (such as a job opening with title, location, job/req ID, URL, and key requirements)
- include an exact quote from the document
- name the source_id it came from
- not infer or speculate
Skip navigation boilerplate, cookie notices, theme JSON, and pure markdown image tags (![...](...)).
Prefer specific numbers, names, locations, dates, requirements, job IDs, URLs, and official statements.
Return JSON only: {"units":[{"text":"...","quote":"...","source_id":"s1",
"entities":["..."],"time":"","place":"","numbers":["..."]}]}"""


class ClaimExtractor:
    def __init__(self, model: LLM) -> None:
        self.model = model

    async def extract(
        self,
        docs: list[dict],
        batch_size: int = 3,
        max_units: int = 12,
        max_chars: int = 15000,
    ) -> list[InformationUnit]:
        if not docs:
            return []
        batches = [docs[start : start + max(1, batch_size)] for start in range(0, len(docs), max(1, batch_size))]
        semaphore = asyncio.Semaphore(8)

        async def run(batch: list[dict]) -> list[InformationUnit]:
            async with semaphore:
                return await self._extract_batch(batch, max_units, max_chars)

        results = await asyncio.gather(*(run(batch) for batch in batches))
        units: list[InformationUnit] = [unit for batch in results for unit in batch]
        return self._dedupe(units)

    async def _extract_batch(self, docs: list[dict], max_units: int, max_chars: int = 5000) -> list[InformationUnit]:
        if not self.model.enabled:
            return self._fallback(docs, max_units)
        blocks = []
        for doc in docs:
            blocks.append(
                f"[{doc.get('source_id')}] {doc.get('title')} ({doc.get('url')})\n"
                f"{str(doc.get('markdown') or '')[:max_chars]}"
            )
        sys_prompt = render_prompt(
            "claim_extractor",
            _EXTRACT_PROMPT + f"\nReturn at most {min(max_units, 12)} units.",
            max_units=min(max_units, 12),
        )
        data = await self.model.complete_json(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": "<documents>\n" + "\n\n".join(blocks)[:24000] + "\n</documents>"},
            ],
            temperature=0.0,
            max_tokens=4096,
        )
        if not data:
            return self._fallback(docs, max_units)
        by_id = {str(doc.get("source_id")): doc for doc in docs}
        units: list[InformationUnit] = []
        for item in data.get("units") or []:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            source_id = str(item.get("source_id") or "").strip()
            if len(text) < 12 or source_id not in by_id:
                continue
            units.append(
                InformationUnit(
                    id=_unit_id(text),
                    text=text[:600],
                    quote=str(item.get("quote") or text)[:600],
                    source_id=source_id,
                    url=str(by_id[source_id].get("url") or ""),
                    entities=[str(x) for x in (item.get("entities") or [])][:10],
                    time=str(item.get("time") or "")[:80],
                    place=str(item.get("place") or "")[:120],
                    numbers=[str(x) for x in (item.get("numbers") or [])][:10],
                    confidence=0.65,
                )
            )
            if len(units) >= max_units * 3:
                break
        return units or self._fallback(docs, max_units)

    def _fallback(self, docs: list[dict], max_units: int) -> list[InformationUnit]:
        units: list[InformationUnit] = []
        for doc in docs:
            text = str(doc.get("markdown") or "")
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
                sentence = sentence.strip()
                if len(sentence) < 40:
                    continue
                if not re.search(r"\d|said|report|official|according|announced", sentence, re.I):
                    continue
                units.append(
                    InformationUnit(
                        id=_unit_id(sentence),
                        text=sentence[:600],
                        quote=sentence[:600],
                        source_id=str(doc.get("source_id") or ""),
                        url=str(doc.get("url") or ""),
                        numbers=re.findall(r"\b\d[\d.,]*\b", sentence)[:10],
                        confidence=0.45,
                    )
                )
                if len(units) >= max_units * len(docs):
                    break
        return units

    def _dedupe(self, units: list[InformationUnit]) -> list[InformationUnit]:
        seen: dict[str, InformationUnit] = {}
        for unit in units:
            key = _normalize(unit.text)[:160]
            seen.setdefault(key, unit)
        return list(seen.values())


class ClaimClusterer:
    def __init__(self, threshold: float = 0.8) -> None:
        self.threshold = threshold

    def cluster(self, units: list[InformationUnit]) -> list[ClaimCluster]:
        clusters: list[ClaimCluster] = []
        representatives: list[set[str]] = []
        for unit in units:
            tokens = _tokens(unit.text)
            if not tokens:
                continue
            best_index = -1
            best_score = 0.0
            for index, rep in enumerate(representatives):
                score = len(tokens & rep) / len(tokens | rep)
                if score > best_score:
                    best_score, best_index = score, index
            if best_index >= 0 and best_score >= self.threshold:
                cluster = clusters[best_index]
                cluster.unit_ids.append(unit.id)
                if unit.source_id and unit.source_id not in cluster.source_ids:
                    cluster.source_ids.append(unit.source_id)
                cluster.count = len(cluster.source_ids) or len(cluster.unit_ids)
            else:
                clusters.append(
                    ClaimCluster(
                        id=f"cl_{len(clusters) + 1}",
                        text=unit.text,
                        unit_ids=[unit.id],
                        source_ids=[unit.source_id] if unit.source_id else [],
                        count=1 if unit.source_id else 0,
                    )
                )
                representatives.append(tokens)
        clusters.sort(key=lambda item: (len(item.source_ids), len(item.unit_ids)), reverse=True)
        return clusters


@dataclass
class CollectionStats:
    candidates: int = 0
    fetched: int = 0
    units: int = 0
    clusters: int = 0
    unique_clusters: int = 0
    depth_rounds: int = 0
    origins: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "candidates": self.candidates,
            "fetched": self.fetched,
            "units": self.units,
            "clusters": self.clusters,
            "unique_clusters": self.unique_clusters,
            "depth_rounds": self.depth_rounds,
            "origins": self.origins,
        }


async def run_extraction(
    docs: list[dict],
    model: LLM,
    batch_size: int,
    max_units: int,
    threshold: float,
    max_chars: int = 15000,
) -> tuple[list[InformationUnit], list[ClaimCluster]]:
    extractor = ClaimExtractor(model)
    units = await extractor.extract(docs, batch_size=batch_size, max_units=max_units, max_chars=max_chars)
    clusters = ClaimClusterer(threshold=threshold).cluster(units)
    return units, clusters
