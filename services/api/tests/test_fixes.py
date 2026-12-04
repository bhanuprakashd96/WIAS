from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.engine import RunEngine, _choose_deep_target, _is_spa_shell
from app.search.web import BrowserUseSearchProvider, _reconstruct_brave_url, _unwrap_yahoo_url
from app.site_crawler import SiteCrawler, SiteTree
from app.sources.base import SearchHit, canonical_url
from app.sources.final import FinalSearch
from app.wigolo_client import WigoloClient


def test_canonical_url_dedupes_mobile_wikipedia():
    assert canonical_url("https://en.m.wikipedia.org/wiki/Micron_Technology") == canonical_url(
        "https://en.wikipedia.org/wiki/Micron_Technology"
    )


def test_reconstruct_brave_url():
    href = "/go/v1#abc123"
    cite = "https:// careers.micron.com › careers  › job  › 44435906"
    assert _reconstruct_brave_url(href, cite) == "https://careers.micron.com/careers/job/44435906"
    assert _reconstruct_brave_url("https://example.com/jobs", "") == "https://example.com/jobs"
    cite_spaced = "https:// glassdoor.co.in › jobs  › micron technology jobs"
    assert _reconstruct_brave_url(href, cite_spaced) == "https://glassdoor.co.in/jobs"
    assert _unwrap_yahoo_url("https://r.search.yahoo.com/_ylt=abc/RU=https%3a%2f%2fcareers.micron.com%2fcareers%2fjob%2f44435900/RK=2/RS=xyz") == "https://careers.micron.com/careers/job/44435900"


def test_is_spa_shell_detects_eightfold_theme_json():
    assert _is_spa_shell('`{"themeOptions": {"name": "PCS Default"}}` ' + "x" * 200)
    assert not _is_spa_shell("## Sr/Staff AI Product Owner\nLocation: Boise, Idaho\nRequirements: 5+ years Python & ML." + "x" * 50)


def test_choose_deep_target_prefers_careers_subdomain():
    docs = {
        "https://www.micron.com/": {"markdown": "home"},
        "https://careers.micron.com/careers?query=AI": {"markdown": "jobs"},
    }
    assert _choose_deep_target("Micron AI job openings", "https://www.micron.com/", docs) == "https://careers.micron.com/careers?query=AI"


def test_site_tree_allows_sibling_subdomains_and_rejects_external():
    t = SiteTree("https://www.micron.com/about/careers", max_depth=10)
    assert t.add("https://careers.micron.com/careers/job/44435906", parent="https://www.micron.com/about/careers") is not None
    assert t.add("https://evil.com/phish", parent="https://www.micron.com/about/careers") is None


async def test_site_crawler_clamps_wigolo_depth_to_5():
    seen_depths = []

    class RecordingWigolo:
        enabled = True

        async def crawl(self, url, max_depth=None, **kwargs):
            seen_depths.append(max_depth)
            return [{"url": url, "title": "Careers", "markdown": "Job list", "depth": 0}]

        async def fetch(self, url):
            return {"url": url, "title": "x", "markdown": "content"}

    res = await SiteCrawler(RecordingWigolo()).crawl_best("https://careers.micron.com/", max_depth=10, max_pages=10)
    assert seen_depths == [5]
    assert res.tree.max_depth == 10


async def test_fetch_one_retries_with_render_js_always_on_spa_shell():
    calls = []

    class FakeWigolo(WigoloClient):
        def __init__(self):
            self.cfg = SimpleNamespace(wigolo_enabled=True, wis_fetch_max_chars=30000, wis_search_max_results=10, search_depth="balanced", search_country="in")
            self._client = None

        @property
        def enabled(self):
            return True

        async def fetch(self, url, max_chars=None, render_js=None, force_refresh=None):
            calls.append((url, render_js, force_refresh))
            if render_js == "always":
                return {"title": "Careers", "markdown": "## Sr AI Engineer\nBoise, ID\nRequirements: PhD/MS in ML, PyTorch, CUDA, 5+ years experience in distributed training."}
            return {"title": "Careers", "markdown": '`{"themeOptions": {"name": "PCS Default"}}`' + " " * 200}

    eng = RunEngine()
    eng.wigolo = FakeWigolo()
    doc = await eng._fetch_one({"url": "https://careers.micron.com/careers?query=AI", "title": "Careers"})
    assert calls == [
        ("https://careers.micron.com/careers?query=AI", None, None),
        ("https://careers.micron.com/careers?query=AI", "always", True),
    ]
    assert doc is not None and "Sr AI Engineer" in doc["markdown"]


async def test_filter_resources_assigns_non_none_source_ids(monkeypatch):
    eng = RunEngine()
    captured = {}

    async def fake_select(question, docs, keep, min_relevance, max_chars):
        captured["ids"] = [d.get("source_id") for d in docs]
        from app.resource_selector import ResourceSelection, SourceScore
        scores = [SourceScore(docs[0]["source_id"], docs[0]["url"], docs[0]["title"], 0.9, True, "ok")]
        return ResourceSelection([docs[0]], scores, docs[1:], docs[0]["source_id"], "ok", [], 0.9, 0.9, 0.9)

    monkeypatch.setattr(eng.resource_selector, "select", fake_select)
    docs = [
        {"url": "https://careers.micron.com/1", "title": "AI Engineer", "markdown": "AI job in Boise"},
        {"url": "https://en.wikipedia.org/wiki/Micrometre", "title": "Micrometre", "markdown": "unit of length"},
    ]
    selected, best, has_answer, best_rel = await eng._filter_resources("run_test", "Micron AI jobs", docs, [], keep := 1)
    assert captured["ids"] == ["cand_1", "cand_2"]
    assert best == "https://careers.micron.com/1"
    assert has_answer is True
    assert best_rel == 0.9
    assert len(selected) == 1


def test_relevance_filter_rejects_single_token_false_positive():
    fs = FinalSearch(WigoloClient())
    hits = {
        "https://en.wikipedia.org/wiki/Micrometre": SearchHit(
            url="https://en.wikipedia.org/wiki/Micrometre",
            title="Micrometre - Wikipedia",
            snippet="A micron is a unit of length.",
            origin="web",
        ),
        "https://careers.micron.com/careers/job/44435906": SearchHit(
            url="https://careers.micron.com/careers/job/44435906",
            title="AI Engineer, SMAI | Micron Technology",
            snippet="Micron Technology AI job opening in Boise, ID.",
            origin="web",
        ),
    }
    filtered = fs._relevance_filter(hits, "Micron AI jobs")
    assert "https://careers.micron.com/careers/job/44435906" in filtered
    assert "https://en.wikipedia.org/wiki/Micrometre" not in filtered


async def test_browser_use_search_provider_is_disabled(monkeypatch):
    monkeypatch.setattr("app.search.web._configured_providers", lambda: {"browser_use"})
    monkeypatch.setattr("app.search.web.browser_use_python", lambda: "/usr/bin/python3")
    monkeypatch.setattr("app.search.web.settings.deeprelay_base_url", "https://api.deeprelay.ai/v1")
    monkeypatch.setattr("app.search.web.settings.deeprelay_api_key", "test-key")

    provider = BrowserUseSearchProvider()

    assert provider.enabled is False
    assert await provider.search("Micron AI jobs", max_results=5, country="us", exclude_domains=[]) == []


def test_direct_answer_handles_simple_conversational_prompts_without_forcing_research():
    from app.routes import _should_direct_answer

    assert _should_direct_answer("Say hello in one word.", [], {}) is True
    assert _should_direct_answer("Tell me a joke", [], {}) is True
    assert _should_direct_answer("Bring me Micron AI jobs", [], {}) is False
    assert _should_direct_answer("What are the latest trends in India today?", [], {}) is False
    assert _should_direct_answer("Explain how a vector database indexes records", [], {}) is False
    assert _should_direct_answer("How does cache invalidation work?", [], {}) is False
    assert _should_direct_answer("Compare these two deployment strategies", [], {}) is False
    assert _should_direct_answer("Define a cache briefly", [], {}) is True
    assert _should_direct_answer("Tell me how to inspect a website", [], {}) is False
    assert _should_direct_answer("Explain https://example.com/spec", [], {}) is False


def test_sensitive_url_query_values_are_removed_before_browser_routing():
    from app.url_safety import has_sensitive_url_data, redact_sensitive_urls

    url = "https://example.com/results?access_token=secret&view=monthly"
    assert has_sensitive_url_data(url) is True
    assert redact_sensitive_urls(f"Open {url}") == "Open https://example.com/results?view=monthly"


def test_failed_browser_navigation_does_not_claim_the_start_url_was_visited():
    from app.browser_runner import _extract_urls

    class FailedHistory:
        def urls(self):
            return []

    assert _extract_urls(FailedHistory()) == []


@pytest.mark.asyncio
async def test_task_classifier_routes_explicit_browser_navigation_to_browser_use():
    from app.task_classifier import TaskClassifier

    classifier = TaskClassifier()
    classification = classifier._heuristic("Navigate https://example.com and inspect the pricing filters.")

    assert classification is not None and classification.task_type == "browser_automation"
    assert classification.skill_name == "browser-skill"
    assert classification.target_urls == ["https://example.com"]
    assert classification.requires_write is False

    write = classifier._heuristic("Submit the feedback form at https://example.com/feedback")
    assert write is not None and write.task_type == "browser_automation"
    assert write.requires_write is True

    booking = await classifier.classify("Tell me how to book tickets for a concert")
    assert booking.task_type == "booking_transactional"
    assert booking.requires_write is True


@pytest.mark.asyncio
async def test_synthesize_recovers_bullets_from_sections_and_handles_null_geo(monkeypatch):
    from unittest.mock import AsyncMock

    eng = RunEngine()
    docs = {
        "https://example.com/news": {
            "source_id": "s1",
            "url": "https://example.com/news",
            "title": "Example News",
            "markdown": "India recorded strong industrial growth in Q3 2026 across Maharashtra and Tamil Nadu.",
            "origin": "web",
            "kind": "web",
            "provider": "wigolo",
        }
    }
    payload = {
        "title": "India Regional Updates",
        "sections": [
            {"id": "direct_answer", "title": "Summary", "body": "Industrial growth rose in Q3 2026 [s1].", "bullets": ["Maharashtra and Tamil Nadu led growth [s1]."]},
        ],
        "geo": [{"label": "Mumbai", "value": None, "lat": None, "lon": None, "source_ids": None}],
        "timeline": [{"date": None, "event": "Q3 growth reported", "source_ids": None}],
    }
    monkeypatch.setattr("app.engine.llm.complete_json", AsyncMock(return_value=payload))
    ans = await eng._synthesize("India trends", docs, None, [])
    assert ans.tldr
    assert ans.bullets
    assert ans.claims
    assert ans.geo[0].label == "Mumbai" and ans.geo[0].value == 0


@pytest.mark.asyncio
async def test_finalize_chat_run_persists_assistant_turn_even_without_stream_reader(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import db, routes

    eng = create_engine(f"sqlite:///{tmp_path / 'finalize.db'}")
    db.Base.metadata.create_all(eng)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=eng, expire_on_commit=False))

    db.create_run("run_fin_1", "India trends")
    db.finish_run("run_fin_1", "succeeded", {"run_id": "run_fin_1", "tldr": "Summary of trends.", "sources": [], "claims": []})
    routes.chat_memory.record_user_turn("sess_fin_1", "India trends")

    run, answer = await routes._finalize_chat_run("run_fin_1", "sess_fin_1", None)
    assert run["status"] == "succeeded"
    assert answer["tldr"] == "Summary of trends."
    session = db.get_chat_session("sess_fin_1")
    assert any(t["role"] == "assistant" and t["run_id"] == "run_fin_1" for t in session["turns"])


def test_parse_json_repairs_truncated_llm_output():
    from app.llm import _parse_json

    truncated = '{"units":[{"text":"M4.8 earthquake near Japan","quote":"M4.8","source_id":"s1"},{"text":"incomplete'
    parsed = _parse_json(truncated)
    assert isinstance(parsed, dict)
    assert isinstance(parsed.get("units"), list) and len(parsed["units"]) >= 1
    assert parsed["units"][0]["source_id"] == "s1"


def test_browser_workflow_marks_failed_instead_of_hanging_on_stage_exception(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import db
    from app.workflows import runtime as wf_runtime

    eng = create_engine(f"sqlite:///{tmp_path / 'wf_fail.db'}")
    db.Base.metadata.create_all(eng)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=eng, expire_on_commit=False))

    run_id = "run_wf_fail"
    db.create_run(run_id, "book a movie ticket on bookmyshow")
    db.create_browser_workflow(run_id, run_id, '{"question":"book a movie ticket on bookmyshow","task_type":"booking_transactional","inputs":{}}', run_id)
    db.set_status(run_id, "running")

    def boom(_run_id, _task):
        raise RuntimeError("xvfb_unavailable")

    monkeypatch.setattr(wf_runtime, "_execute_stage", boom)
    wf_fn = getattr(wf_runtime._browser_workflow, "__wrapped__", wf_runtime._browser_workflow)
    res = wf_fn(run_id, {"task_type": "booking_transactional", "inputs": {}})

    assert res["status"] == "failed"
    run = db.get_run(run_id)
    assert run["status"] == "failed"
    assert "Xvfb" in (run["answer"] or {}).get("tldr", "")
    assert db.get_browser_workflow(run_id)["state"] == "failed"
    event_types = [e["type"] for e in db.list_events(run_id)]
    assert "run.failed" in event_types
    assert "run.finished" in event_types


@pytest.mark.asyncio
async def test_engine_bookmyshow_returns_clear_answer_instead_of_hanging(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import db
    from app import engine as engine_module
    from app.config import settings
    from app.models import TaskSpec
    from app.task_classifier import TaskClassification

    eng_db = create_engine(f"sqlite:///{tmp_path / 'bookmyshow.db'}")
    db.Base.metadata.create_all(eng_db)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=eng_db, expire_on_commit=False))
    monkeypatch.setattr(settings, "browser_automation_enabled", False)
    monkeypatch.setattr(engine_module.intent, "classify", AsyncMock(return_value={"allowed": True}))
    monkeypatch.setattr(
        engine_module.task_classifier,
        "classify",
        AsyncMock(
            return_value=TaskClassification(
                task_type="booking_transactional",
                skill_name="booking-checkout-hitl",
                confidence=0.92,
                requires_write=True,
            )
        ),
    )

    run_id = "run_bms_1"
    task = TaskSpec(question="book a movie ticket on bookmyshow")
    db.create_run(run_id, task.question)
    await engine_module.engine._run(run_id, task)

    run = db.get_run(run_id)
    assert run["status"] == "abstained"
    assert db.get_browser_workflow(run_id) is None
    tldr = (run["answer"] or {}).get("tldr", "")
    assert "BookMyShow" in tldr
    assert "BROWSER_AUTOMATION_ENABLED=false" in tldr


def test_run_stage_validates_missing_inputs_before_opening_browser(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app import db
    from app.workflows import recipe_runner

    eng_db = create_engine(f"sqlite:///{tmp_path / 'stage_inputs.db'}")
    db.Base.metadata.create_all(eng_db)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=eng_db, expire_on_commit=False))
    monkeypatch.setattr(
        recipe_runner.browser_runtime_manager,
        "open",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("browser_runtime_manager.open should not run before input validation")),
    )

    run_id = "run_stage_inputs"
    db.create_run(run_id, "Book a movie ticket")
    db.create_browser_workflow(run_id, run_id, '{"task_type":"booking_transactional","inputs":{}}', run_id)

    out = recipe_runner.run_stage(run_id, {"task_type": "booking_transactional", "inputs": {}})
    assert out["status"] == "waiting_input"
    assert db.get_run(run_id)["status"] == "waiting_input"
    assert db.get_browser_workflow(run_id)["state"] == "waiting_input"


def test_external_booking_message_reflects_enabled_browser_use(monkeypatch):
    from app import engine as engine_module
    from app.models import TaskSpec

    monkeypatch.setattr(engine_module.settings, "browser_automation_enabled", True)
    monkeypatch.setattr(engine_module.settings, "browser_use_sandbox_enabled", True)
    monkeypatch.setattr(
        engine_module,
        "readiness_report",
        lambda: {
            "browser_automation_enabled": True,
            "browser_automation_ready": True,
            "headless_ready": True,
            "headed_ready": True,
            "headless_missing": [],
            "missing": [],
            "browser_use_agent": {"enabled": True},
        },
    )

    task = TaskSpec(question="book a movie ticket on bookmyshow")
    answer = engine_module.engine._browser_workflow_block_answer(
        task, "booking_transactional", []
    )

    assert answer is not None
    text = f"{answer.tldr} {' '.join(answer.bullets)}"
    assert "disabled pending sandboxing" not in text
    assert "read-only discovery" in text
    assert "external_transactional_site_unsupported" in answer.coverage.gaps


def test_external_booking_message_reflects_disabled_browser_use(monkeypatch):
    from app import engine as engine_module
    from app.models import TaskSpec

    monkeypatch.setattr(engine_module.settings, "browser_automation_enabled", True)
    monkeypatch.setattr(engine_module.settings, "browser_use_sandbox_enabled", False)
    monkeypatch.setattr(
        engine_module,
        "readiness_report",
        lambda: {
            "browser_automation_enabled": True,
            "browser_automation_ready": True,
            "headless_ready": True,
            "headed_ready": True,
            "headless_missing": [],
            "missing": [],
            "browser_use_agent": {"enabled": False},
        },
    )

    task = TaskSpec(question="book a movie ticket on bookmyshow")
    answer = engine_module.engine._browser_workflow_block_answer(
        task, "booking_transactional", []
    )

    assert answer is not None
    text = f"{answer.tldr} {' '.join(answer.bullets)}"
    assert "disabled pending sandboxing" in text
    assert "external_transactional_site_unsupported" in answer.coverage.gaps


def test_external_site_name_detects_named_booking_site():
    from app import engine as engine_module
    from app.models import TaskSpec

    site = engine_module.engine._external_site_name(
        TaskSpec(question="book two movie tickets on BookMyShow tonight"),
        "booking_transactional",
        [],
    )

    assert site == "bookmyshow"


def test_external_site_name_ignores_fixture_urls():
    from app import engine as engine_module
    from app.models import TaskSpec

    site = engine_module.engine._external_site_name(
        TaskSpec(question="book a movie ticket"),
        "booking_transactional",
        ["http://127.0.0.1:8765/booking"],
    )

    assert site is None


def test_readonly_booking_discovery_requires_browser_use(monkeypatch):
    from app import engine as engine_module
    from app.models import TaskSpec

    task = TaskSpec(question="book two movie tickets on BookMyShow tonight")
    monkeypatch.setattr(engine_module.settings, "browser_use_sandbox_enabled", True)
    monkeypatch.setattr(
        engine_module, "readiness_report", lambda: {"browser_use_agent": {"enabled": True}}
    )
    allowed, site = engine_module.engine._readonly_booking_discovery_allowed(
        task, "booking_transactional", []
    )
    assert allowed is True and site == "bookmyshow"

    monkeypatch.setattr(engine_module.settings, "browser_use_sandbox_enabled", False)
    allowed, site = engine_module.engine._readonly_booking_discovery_allowed(
        task, "booking_transactional", []
    )
    assert allowed is False and site == "bookmyshow"
