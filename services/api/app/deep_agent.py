from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from langchain.agents.middleware import TodoListMiddleware
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from .config import settings

logger = logging.getLogger("wis.deepagents")

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_SYSTEM = """You are WIS's autonomous deep research orchestrator running on LangGraph.
Use the available tools aggressively and independently. Search any public domain, fetch primary pages and PDF URLs,
inspect multiple sources, and delegate independent research threads to subagents. Prefer recent published/modified
information for time-sensitive questions, but retain authoritative undated primary sources. Search and fetch calls
already run in parallel; make independent calls together whenever possible.
Never invent URLs or facts. Return concrete findings with exact source URLs and note gaps honestly.
Do not enter credentials/OTP/payment data, bypass CAPTCHAs/access controls, or make irreversible commitments without approval.
Persist durable preferences and useful cross-session findings in your memory files; do not store secrets.
"""


class WISDeepAgent:
    """Official Deep Agents SDK graph with WIS tools and durable LangGraph state."""

    def __init__(self, search: Any, wigolo: Any) -> None:
        self.search = search
        self.wigolo = wigolo
        self.memory_root = Path(settings.data_dir).expanduser().resolve() / "agent_memory"
        self.memory_root.mkdir(parents=True, exist_ok=True)
        self.checkpoints = str(self.memory_root / "langgraph_checkpoints.db")

    def _tools(self) -> list[Any]:
        search = self.search
        wigolo = self.wigolo

        @tool
        async def internet_search(query: str, max_results: int = 10) -> str:
            """Search all enabled web/news/academic providers in parallel; returns observed URLs and snippets."""
            result = await search.search(
                query,
                max_results=max(1, min(max_results, 20)),
                depth=settings.search_depth,
                country=settings.search_country,
                exclude_domains=[],
            )
            return json.dumps((result or {}).get("results") or [], ensure_ascii=False)[:30000]

        @tool
        async def fetch_page(url: str) -> str:
            """Fetch and extract a web page or PDF URL. Normal HTTP extraction handles PDFs and precedes browser rendering."""
            result = await wigolo.fetch(url, max_chars=settings.wis_fetch_max_chars)
            if not result:
                return json.dumps({"url": url, "error": "fetch_failed"})
            return json.dumps(
                {
                    "url": url,
                    "title": result.get("title") or url,
                    "markdown": str(result.get("markdown") or "")[: settings.wis_fetch_max_chars],
                    "published": result.get("published") or result.get("published_date"),
                    "fetch_method": result.get("fetch_method"),
                },
                ensure_ascii=False,
            )[: settings.wis_fetch_max_chars + 2000]

        return [internet_search, fetch_page]

    async def research(self, question: str, session_id: str = "local") -> dict[str, Any]:
        if not settings.wis_deepagents_enabled or not settings.model_enabled:
            return {"success": False, "error": "deepagents_disabled", "documents": []}
        thread_id = session_id or "local"
        session_dir = self.memory_root / thread_id.replace("/", "_")
        session_dir.mkdir(parents=True, exist_ok=True)
        memory_file = session_dir / "AGENTS.md"
        if not memory_file.exists():
            memory_file.write_text(
                "# WIS session memory\n\nRecord durable user preferences and verified reusable findings here. Never store secrets.\n",
                encoding="utf-8",
            )
        model = ChatOpenAI(
            model=settings.model_name,
            api_key=settings.model_api_key,
            base_url=settings.model_base_url,
            timeout=600,
            max_retries=2,
            reasoning_effort="low" if "deepseek" in settings.model_name.lower() else None,
        )
        try:
            from deepagents import create_deep_agent
            from deepagents.backends import CompositeBackend, FilesystemBackend

            backend = CompositeBackend(
                default=FilesystemBackend(root_dir=session_dir, virtual_mode=True),
                routes={"/project/": FilesystemBackend(root_dir=_PROJECT_ROOT, virtual_mode=True)},
            )
            agent = create_deep_agent(
                model=model,
                tools=self._tools(),
                system_prompt=_SYSTEM,
                middleware=[TodoListMiddleware()],
                memory=["/AGENTS.md", "/project/AGENTS.md"],
                skills=["/project/skills/"],
                backend=backend,
                name="wis-research",
            )
            async with AsyncSqliteSaver.from_conn_string(self.checkpoints) as checkpointer:
                graph = agent.with_config(checkpointer=checkpointer)
                result = await graph.ainvoke(
                    {"messages": [{"role": "user", "content": question}]},
                    config={"configurable": {"thread_id": thread_id}, "recursion_limit": 60},
                )
            documents = self._documents_from_messages(result.get("messages") or [])
            final_text = self._message_text(result["messages"][-1]) if result.get("messages") else ""
            return {
                "success": bool(documents),
                "documents": documents,
                "summary": final_text,
                "error": None if documents else "no_tool_evidence",
            }
        except Exception as exc:  # noqa: BLE001 - existing pipeline is the fallback
            logger.warning("Deep Agents/LangGraph research failed: %s", exc)
            return {"success": False, "error": str(exc)[:500], "documents": []}

    def _documents_from_messages(self, messages: list[Any]) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = []
        seen: set[str] = set()
        for message in messages:
            if getattr(message, "type", "") != "tool":
                continue
            try:
                payload = json.loads(self._message_text(message))
            except (ValueError, TypeError):
                continue
            items = payload if isinstance(payload, list) else [payload]
            for item in items:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or item.get("href") or "").strip()
                markdown = str(item.get("markdown") or item.get("snippet") or item.get("body") or "").strip()
                if not url.startswith(("http://", "https://")) or not markdown or url in seen:
                    continue
                seen.add(url)
                documents.append(
                    {
                        "url": url,
                        "title": str(item.get("title") or url),
                        "markdown": markdown,
                        "published": item.get("published") or item.get("published_date"),
                        "origin": "deepagents",
                        "kind": "web",
                        "provider": "langgraph_deepagents",
                    }
                )
        return documents

    @staticmethod
    def _message_text(message: Any) -> str:
        content = getattr(message, "content", message)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(
                str(part.get("text") or "") if isinstance(part, dict) else str(part)
                for part in content
            )
        return str(content or "")
