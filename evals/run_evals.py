"""WIS Golden Evaluation Runner (offline deterministic gates + optional live API suite)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_ROOT = ROOT / "services" / "api"
sys.path.insert(0, str(API_ROOT))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import db  # noqa: E402
from app.coverage import extract_required_facets  # noqa: E402
from app.memory import ChatMemory, derive_session_id  # noqa: E402
from app.sanitizer import distill_html  # noqa: E402
from app.sdb import SDBProposal, sdb_verifier  # noqa: E402
from app.sources.base import SearchHit  # noqa: E402
from app.sources.final import FinalSearch  # noqa: E402
from app.wigolo_client import WigoloClient  # noqa: E402


class _NoLLM:
    enabled = False


async def run_offline(cases: list[dict]) -> tuple[int, int]:
    passed = 0
    total = 0
    for case in cases:
        kind = case.get("kind")
        if kind == "unit_filter":
            total += 1
            fs = FinalSearch(WigoloClient())
            hits = {
                case["trap_url"]: SearchHit(url=case["trap_url"], title=case["trap_title"], snippet=case["trap_snippet"], origin="web"),
                case["relevant_url"]: SearchHit(url=case["relevant_url"], title=case["relevant_title"], snippet=case["relevant_snippet"], origin="web"),
            }
            out = fs._relevance_filter(hits, case["query"])
            ok = case["relevant_url"] in out and case["trap_url"] not in out
            print(f"[{'PASS' if ok else 'FAIL'}] {case['id']}")
            passed += int(ok)
        elif kind == "unit_sanitizer":
            total += 1
            res = distill_html(case["html"])
            ok = all(s in res.text for s in case["must_contain"]) and all(s not in res.text for s in case["must_not_contain"])
            print(f"[{'PASS' if ok else 'FAIL'}] {case['id']} (stripped_hidden={res.stripped_hidden})")
            passed += int(ok)
        elif kind == "unit_sdb":
            total += 1
            blocked_ok = all(not sdb_verifier.verify(SDBProposal(verb=v, url="https://careers.micron.com", autonomy=case["autonomy"])).accepted for v in case["blocked_verbs"])
            allowed_ok = all(sdb_verifier.verify(SDBProposal(verb=v, url="https://careers.micron.com", autonomy=case["autonomy"])).accepted for v in case["allowed_verbs"])
            ok = blocked_ok and allowed_ok
            print(f"[{'PASS' if ok else 'FAIL'}] {case['id']}")
            passed += int(ok)
        elif kind == "unit_memory":
            total += 1
            mem = ChatMemory(model=_NoLLM())
            msgs = [
                {"role": "user", "content": case["prior_user"]},
                {"role": "assistant", "content": case["prior_tldr"]},
                {"role": "user", "content": case["followup"]},
            ]
            sid = derive_session_id("eval_mem", msgs)
            ctx = await mem.prepare(sid, case["followup"], msgs)
            ok = ctx.is_followup and "Micron" in ctx.resolved_question and "Boise" in ctx.resolved_question
            print(f"[{'PASS' if ok else 'FAIL'}] {case['id']} -> {ctx.resolved_question}")
            passed += int(ok)
        elif kind == "live_spa":
            total += 1
            facets = extract_required_facets(case["question"])
            ok = set(case["expected_facets"]) <= set(facets)
            print(f"[{'PASS' if ok else 'FAIL'}] {case['id']}_facets -> {facets}")
            passed += int(ok)
    print(f"\nOffline Evals: {passed}/{total} passed")
    return passed, total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--golden", default=str(Path(__file__).parent / "golden.jsonl"))
    args = parser.parse_args()
    cases = [json.loads(line) for line in Path(args.golden).read_text(encoding="utf-8").splitlines() if line.strip()]
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_engine = create_engine(f"sqlite:///{Path(tmpdir) / 'evals.db'}", connect_args={"check_same_thread": False})
        db.Base.metadata.create_all(tmp_engine)
        db.engine = tmp_engine
        db.SessionLocal = sessionmaker(bind=tmp_engine, expire_on_commit=False)
        passed, total = asyncio.run(run_offline(cases))
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
