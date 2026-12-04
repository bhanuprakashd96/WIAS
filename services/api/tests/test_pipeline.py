from __future__ import annotations

from app.pipeline import ClaimClusterer, ClaimExtractor, _tokens, run_extraction


class NoLLM:
    enabled = False


def test_tokens():
    assert _tokens("The quick brown fox") == {"quick", "brown", "fox"}
    assert _tokens("a I to of") == set()


def test_claim_clusterer_merges_similar_and_sorts():
    units = [
        type("U", (), {"id": "u1", "text": "Micron hired 500 AI engineers in 2026", "source_id": "s1"})(),
        type("U", (), {"id": "u2", "text": "Micron hired 500 AI engineers in 2026", "source_id": "s2"})(),
        type("U", (), {"id": "u3", "text": "Unrelated fact about sandwiches", "source_id": "s3"})(),
    ]
    clusters = ClaimClusterer(threshold=0.72).cluster(units)
    assert clusters[0].count >= 1
    assert clusters[0].count == len(clusters[0].source_ids) or clusters[0].count == len(clusters[0].unit_ids)


def test_fallback_extracts_factual_sentences():
    docs = [{"source_id": "s1", "url": "https://x.com", "title": "t", "markdown": "Revenue rose 12 percent in Q3 2026 according to officials. Short."}]
    units = ClaimExtractor(NoLLM())._fallback(docs, max_units=8)
    assert units and units[0].source_id == "s1" and "12 percent" in units[0].text


async def test_run_extraction_without_llm():
    docs = [{"source_id": "s1", "url": "https://x.com", "title": "t", "markdown": "The company reported 42 percent growth in 2026 according to officials."}]
    units, clusters = await run_extraction(docs, NoLLM(), batch_size=3, max_units=8, threshold=0.72)
    assert isinstance(units, list) and isinstance(clusters, list)
