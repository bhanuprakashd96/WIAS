from __future__ import annotations

import pytest

from app.coverage import LedgerReport
from app.recursive_crawler import RecursiveCrawlerSubagent
from app.sdb import SDBProposal, SDBVerifier
from app.session_pool import session_pool
from app.site_crawler import SiteCrawler
from app.wigolo_client import WigoloClient

def test_sdb_write_requires_signed_action_card() -> None:
    verifier = SDBVerifier()
    proposal = SDBProposal(verb="submit_form", url="https://example.com/apply", params={"field": "value"}, autonomy="A3")
    assert not verifier.verify(proposal).accepted
    assert verifier.verify(proposal, approved=True, approval_signature=verifier.sign(proposal)).accepted
    assert not verifier.verify(proposal, approved=True, approval_signature="invalid").accepted
    card = verifier.build_action_card(proposal, summary="submit application", items=[{"name": "resume"}], total_cost="0")
    assert card["params_hash"] == proposal.params_hash
    assert card["signature"] == verifier.sign(proposal)

def test_sdb_read_only_actions_do_not_require_approval() -> None:
    verifier = SDBVerifier()
    proposal = SDBProposal(verb="navigate", url="https://example.com", autonomy="A4")
    assert verifier.verify(proposal).accepted

def test_recursive_crawler_sufficiency() -> None:
    crawler = SiteCrawler(WigoloClient(), model=None)
    subagent = RecursiveCrawlerSubagent(crawler)
    ledger = LedgerReport(required=["direct_answer"], satisfied=["direct_answer"], missing=[], score=1.0)
    assert subagent._sufficient(ledger, [{"url": "https://example.com"}], 0)
    assert not subagent._sufficient(ledger, [{"url": "https://example.com"}], 2)
    missing = LedgerReport(required=["direct_answer"], satisfied=[], missing=["direct_answer"], score=0.0)
    assert not subagent._sufficient(missing, [{"url": "https://example.com"}], 0)

@pytest.mark.asyncio
async def test_session_pool_local_and_write_unlock() -> None:
    key = "test-session-pool"
    info = await session_pool.acquire(key)
    assert info.cdp_url is None
    assert not session_pool.is_write_unlocked(key, "POST", "https://example.com")
    session_pool.unlock_write(key, "POST:https://example.com")
    assert session_pool.is_write_unlocked(key, "POST", "https://example.com")
    session_pool.lock_write(key, "POST:https://example.com")
    assert not session_pool.is_write_unlocked(key, "POST", "https://example.com")
    await session_pool.release(key)
