from __future__ import annotations

import asyncio
import logging
from functools import partial
from pathlib import Path

from .config import Settings, settings as default_settings

logger = logging.getLogger("wis.dkg")


async def _llm_complete(prompt: str, system_prompt: str | None = None, *, cfg: Settings, **kwargs):
    """Module-level LLM function so LightRAG's asdict()/deepcopy stays picklable."""
    from lightrag.llm.openai import openai_complete_if_cache

    return await openai_complete_if_cache(
        cfg.model_name,
        prompt,
        system_prompt=system_prompt,
        base_url=cfg.model_base_url,
        api_key=cfg.model_api_key,
        timeout=120,
        **kwargs,
    )


def _patch_lightrag_addon_params() -> None:
    """Guard an upstream LightRAG 1.5.8 deepcopy bug.

    `ObservableAddonParams.__deepcopy__` invokes the change callback on the
    copy before `_addon_params` is restored, raising AttributeError during
    entity extraction. The guard is a no-op on the original instance.
    """
    from lightrag import LightRAG

    original = LightRAG._on_addon_params_changed
    if getattr(original, "_wis_guarded", False):
        return

    def guarded(self):
        if not hasattr(self, "_addon_params"):
            return
        return original(self)

    guarded._wis_guarded = True  # type: ignore[attr-defined]
    LightRAG._on_addon_params_changed = guarded  # type: ignore[method-assign]


class DKG:
    """Dynamic knowledge graph via the adopted LightRAG engine.

    Only wiring lives here: the model/embedding functions and storage are the
    library's own, configured at full capability (JSON extraction, hybrid mix
    retrieval, incremental insert with file paths for provenance).
    """

    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or default_settings
        self._rag = None
        self._init_lock = asyncio.Lock()
        self._insert_lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.dkg_enabled and self.cfg.model_enabled)

    async def _llm(self, prompt: str, system_prompt: str | None = None, **kwargs):
        return await _llm_complete(prompt, system_prompt, cfg=self.cfg, **kwargs)

    async def _ensure_rag(self):
        if not self.enabled:
            return None
        if self._rag is not None:
            return self._rag
        async with self._init_lock:
            if self._rag is not None:
                return self._rag
            _patch_lightrag_addon_params()
            from lightrag import LightRAG
            from lightrag.kg.shared_storage import initialize_pipeline_status
            from lightrag.llm.ollama import ollama_embed
            from lightrag.utils import EmbeddingFunc

            Path(self.cfg.dkg_storage).mkdir(parents=True, exist_ok=True)
            embedding = EmbeddingFunc(
                embedding_dim=self.cfg.dkg_embedding_dim,
                max_token_size=8192,
                func=partial(
                    ollama_embed.func,
                    embed_model=self.cfg.dkg_embedding_model,
                    host=self.cfg.ollama_base_url,
                ),
            )
            rag = LightRAG(
                working_dir=self.cfg.dkg_storage,
                workspace="wis",
                llm_model_func=partial(_llm_complete, cfg=self.cfg),
                embedding_func=embedding,
                top_k=self.cfg.dkg_top_k,
                chunk_top_k=max(self.cfg.dkg_top_k // 2, 5),
                chunk_token_size=self.cfg.dkg_chunk_token_size,
                entity_extraction_use_json=True,
                llm_model_max_async=2,
                embedding_func_max_async=2,
                max_parallel_insert=2,
            )
            await rag.initialize_storages()
            await initialize_pipeline_status()
            self._rag = rag
            logger.info("LightRAG initialized at %s", self.cfg.dkg_storage)
            return rag

    async def insert(self, documents: list[dict]) -> int:
        """Insert fetched documents (dicts with url/title/markdown). Returns count."""
        if not documents or not self.enabled:
            return 0
        rag = await self._ensure_rag()
        if rag is None:
            return 0
        texts: list[str] = []
        paths: list[str] = []
        for doc in documents:
            url = str(doc.get("url") or "")
            title = str(doc.get("title") or "")
            markdown = str(doc.get("markdown") or "")[: self.cfg.dkg_max_doc_chars]
            if not markdown.strip():
                continue
            texts.append(f"TITLE: {title}\nSOURCE: {url}\n\n{markdown}")
            paths.append(url)
        if not texts:
            return 0
        try:
            async with self._insert_lock:
                await asyncio.wait_for(
                    rag.ainsert(texts, file_paths=paths),
                    timeout=self.cfg.dkg_insert_timeout,
                )
        except Exception as exc:  # noqa: BLE001 - graph failure degrades the run
            logger.warning("LightRAG insert failed: %s", exc)
            return 0
        return len(texts)

    async def query(self, question: str) -> str | None:
        if not self.enabled:
            return None
        rag = await self._ensure_rag()
        if rag is None:
            return None
        from lightrag import QueryParam

        try:
            result = await asyncio.wait_for(
                rag.aquery(
                    question,
                    param=QueryParam(
                        mode=self.cfg.dkg_mode,
                        top_k=self.cfg.dkg_top_k,
                        include_references=True,
                        enable_rerank=False,
                    ),
                ),
                timeout=self.cfg.dkg_query_timeout,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("LightRAG query failed: %s", exc)
            return None
        return str(result).strip() if result else None

    async def aclose(self) -> None:
        if self._rag is not None:
            try:
                await self._rag.finalize_storages()
            except Exception as exc:  # noqa: BLE001
                logger.warning("LightRAG finalize failed: %s", exc)
            self._rag = None


dkg = DKG()
