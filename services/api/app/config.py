from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration from environment / .env (pydantic-settings, not hand-rolled)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    deeprelay_base_url: str = ""
    deeprelay_api_key: str = ""
    wis_default_model: str = "deeprelay/deepseek-v4.1-flash"

    wigolo_url: str = ""
    wigolo_token: str = ""

    database_path: str = "./data/wis.db"
    data_dir: str = "./data"
    wis_autonomy_level: str = "A4"
    wis_max_sources: int = 10

    # Search routing (explicit country avoids Bing geo-poisoning).
    wis_search_country: str = "in"
    wis_search_depth: str = "balanced"
    wis_search_max_results: int = 12
    wis_fetch_max_chars: int = 30000
    wis_fetch_concurrency: int = 16

    # Synthesis depth.
    wis_synthesis_max_tokens: int = 6000
    wis_synthesis_evidence_chars: int = 35000
    wis_synthesis_graph_chars: int = 8000
    wis_max_judgments: int = 10
    wis_extract_batch_size: int = 3
    wis_extract_max_units: int = 12
    wis_cluster_threshold: float = 0.72

    # Self-evolving / recursive query loop bounds.
    wis_recursive_enabled: bool = True
    wis_max_rounds: int = 3
    wis_max_queries_per_round: int = 2
    wis_max_total_queries: int = 8
    wis_min_new_sources: int = 1

    # Resource selection: LLM source-filter keeps only sources that contain the answer.
    wis_resource_filter_enabled: bool = True
    wis_resource_filter_keep: int = 1
    wis_resource_min_relevance: float = 0.30
    wis_resource_filter_max_chars: int = 1600
    wis_resource_deepen_best: bool = True
    wis_resource_deep_max_chars: int = 12000
    wis_resource_deep_max_units: int = 16

    # Adaptive crawl: the agent chooses depth from evidence; URL budget is a hard cap.
    wis_crawl_enabled: bool = True
    wis_crawl_max_depth: int = 10  # compatibility ceiling only; not the agent's fixed depth
    wis_crawl_max_pages: int = 100
    wis_crawl_max_rounds: int = 8
    wis_crawl_concurrency: int = 16

    # Focus: less breadth, more depth on the single best resource.
    wis_focus_depth: bool = True
    wis_browser_nav_enabled: bool = True
    wis_browser_nav_provider: str = "auto"
    wis_browser_nav_timeout: float = 600.0
    wis_browserskill_enabled: bool = True
    wis_browserskill_path: str = ""
    wis_browserskill_home: str = ""
    wis_browserskill_browser: str = ""
    wis_browserskill_scope: str = "wis"
    wis_browserskill_incognito: bool = False
    wis_browserskill_auto_start: bool = False
    wis_browserskill_timeout: float = 600.0
    wis_browsertrace_enabled: bool = True
    wis_steel_url: str = ""
    wis_steel_api_key: str = ""
    wis_browser_kind: str = "chromium"
    wis_chrome_profile: str = ""
    wis_chrome_user_data_dir: str = ""
    wis_browser_profile_dir: str = "./data/browser_profiles"
    wis_browser_keep_alive: bool = False
    wis_auth_fernet_key: str = ""
    wis_sdb_signing_key: str = ""
    wis_strategy_agent_enabled: bool = True
    wis_deepagents_enabled: bool = True
    wis_deepagents_max_results: int = 12

    browser_automation_enabled: bool = True
    browser_max_concurrency: int = 2
    browser_profile_root: str = "./data/browser_profiles"
    browser_artifact_ttl_seconds: int = 7 * 24 * 60 * 60
    browser_min_free_disk_gb: int = 10
    browser_fixture_origin: str = "http://127.0.0.1:8765"
    browser_human_origins: str = ""
    browser_workflow_db_path: str = "./data/wis_workflows.db"
    browser_dashboard_host: str = "127.0.0.1"
    browser_playwright_cli_path: str = ""

    # Sandboxed Browser-Use. Task-specific writes stay scoped to the requested origin;
    # set browser_sandbox_readonly to disable all agent-originated mutations.
    browser_use_sandbox_enabled: bool = True
    browser_sandbox_bwrap_path: str = ""
    browser_sandbox_readonly: bool = False
    wis_document_export_enabled: bool = True
    wis_direct_answer_enabled: bool = True
    local_owner_id: str = "local"
    secure_inputs_key: str = ""
    malware_scanner_command: str = ""
    notification_destinations: str = ""

    # Dynamic knowledge graph (LightRAG).
    dkg_enabled: bool = False
    dkg_storage: str = "./data/lightrag"
    dkg_mode: str = "mix"
    dkg_top_k: int = 12
    dkg_embedding_model: str = "nomic-embed-text:latest"
    dkg_embedding_dim: int = 768
    dkg_chunk_token_size: int = 700
    dkg_max_doc_chars: int = 10000
    dkg_insert_timeout: float = 600.0
    dkg_query_timeout: float = 600.0

    # First-stage intent screening with the default model.
    wis_intent_enabled: bool = True

    # Content safety (Guardrails AI) + domain blocklist.
    guardrails_enabled: bool = True
    guardrails_validators: str = "nsfw_text"
    blocklist_path: str = "./data/blocklist.txt"
    blocklist_domains: str = ""

    # Final search = standard web search + specialised source adapters.
    wis_final_search_enabled: bool = True
    wis_specialized_search_enabled: bool = True
    wis_source_timeout: float = 600.0
    wis_source_days: int = 7
    wis_freshness_fresh_days: int = 7
    wis_freshness_stale_days: int = 90
    wis_source_user_agent: str = "WIS/0.1 (research; +https://github.com/)"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    wis_map_enabled: bool = True

    # Web search providers: parallel + fallback (wigolo, ddgs, crawl4ai, browser_use, searxng, brave, orion).
    wis_web_search_providers: str = "wigolo,ddgs,crawl4ai,searxng,brave,orion"
    wis_web_search_parallel: bool = True
    wis_web_search_timeout: float = 600.0
    wis_ddgs_region: str = ""
    wis_ddgs_safesearch: str = "moderate"
    wis_searxng_url: str = ""
    wis_brave_api_key: str = ""
    wis_orion_url: str = ""
    wis_orion_api_key: str = ""

    # Free/open specialised sources (all legally public APIs/feeds).
    wis_gdelt_enabled: bool = True
    wis_usgs_enabled: bool = True
    wis_emsc_enabled: bool = True
    wis_gdacs_enabled: bool = True
    wis_nws_enabled: bool = True
    wis_cisa_kev_enabled: bool = True
    wis_nvd_enabled: bool = True
    wis_nvd_api_key: str = ""
    wis_openalex_enabled: bool = True
    wis_gleif_enabled: bool = True
    wis_who_enabled: bool = True

    # Real-time web intelligence: scheduled polling of open feeds.
    wis_realtime_enabled: bool = True
    wis_realtime_gdelt_seconds: int = 900
    wis_realtime_usgs_seconds: int = 60
    wis_realtime_emsc_seconds: int = 60
    wis_realtime_gdacs_seconds: int = 300
    wis_realtime_nws_seconds: int = 120
    wis_realtime_rss_seconds: int = 300
    wis_realtime_max_age_minutes: int = 1440
    wis_rss_feeds: str = ""

    # Model gateway used for local embeddings (Ollama).
    ollama_base_url: str = "http://127.0.0.1:11434"

    # stable aliases used by the rest of the code
    @property
    def model_base_url(self) -> str:
        return self.deeprelay_base_url

    @property
    def model_api_key(self) -> str:
        return self.deeprelay_api_key

    @property
    def model_name(self) -> str:
        return self.wis_default_model

    @property
    def autonomy_level(self) -> str:
        return self.wis_autonomy_level

    @property
    def max_sources(self) -> int:
        return self.wis_max_sources

    @property
    def search_country(self) -> str:
        return self.wis_search_country

    @property
    def search_depth(self) -> str:
        return self.wis_search_depth

    @property
    def source_user_agent(self) -> str:
        return self.wis_source_user_agent

    @property
    def source_timeout(self) -> float:
        return self.wis_source_timeout

    @property
    def source_days(self) -> int:
        return self.wis_source_days

    @property
    def gdelt_enabled(self) -> bool:
        return self.wis_gdelt_enabled

    @property
    def usgs_enabled(self) -> bool:
        return self.wis_usgs_enabled

    @property
    def emsc_enabled(self) -> bool:
        return self.wis_emsc_enabled

    @property
    def gdacs_enabled(self) -> bool:
        return self.wis_gdacs_enabled

    @property
    def nws_enabled(self) -> bool:
        return self.wis_nws_enabled

    @property
    def cisa_kev_enabled(self) -> bool:
        return self.wis_cisa_kev_enabled

    @property
    def nvd_enabled(self) -> bool:
        return self.wis_nvd_enabled

    @property
    def nvd_api_key(self) -> str:
        return self.wis_nvd_api_key

    @property
    def openalex_enabled(self) -> bool:
        return self.wis_openalex_enabled

    @property
    def gleif_enabled(self) -> bool:
        return self.wis_gleif_enabled

    @property
    def who_enabled(self) -> bool:
        return self.wis_who_enabled

    @property
    def model_enabled(self) -> bool:
        return bool(self.deeprelay_base_url and self.deeprelay_api_key)

    @property
    def wigolo_enabled(self) -> bool:
        return bool(self.wigolo_url)

    @property
    def private_dir(self) -> Path:
        path = Path.home() / ".local" / "share" / "wis"
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
        return path

    def ensure_dirs(self) -> None:
        base = Path(self.data_dir)
        base.mkdir(parents=True, exist_ok=True)
        (base / "exports").mkdir(parents=True, exist_ok=True)
        (base / "uploads").mkdir(parents=True, exist_ok=True)
        (base / "auth_states").mkdir(parents=True, exist_ok=True)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.dkg_storage).mkdir(parents=True, exist_ok=True)


settings = Settings()
settings.ensure_dirs()
