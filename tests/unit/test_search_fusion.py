import pytest

from edudesk.modules.knowledge.search import build_or_tsquery, reciprocal_rank_fusion


def test_rrf_rewards_agreement_between_retrievers() -> None:
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "d"]], k=60)
    ids = [i for i, _ in fused]
    assert ids[0] == "b"  # ranked by both
    assert set(ids) == {"a", "b", "c", "d"}
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_rrf_single_ranking_preserves_order() -> None:
    assert [i for i, _ in reciprocal_rank_fusion([["x", "y", "z"]])] == ["x", "y", "z"]


def test_rrf_ties_are_deterministic() -> None:
    # "a" and "c" both appear at rank 1 in one list: first appearance wins.
    assert [i for i, _ in reciprocal_rank_fusion([["a"], ["c"]])] == ["a", "c"]


def test_rrf_empty() -> None:
    assert reciprocal_rank_fusion([]) == []


def test_tsquery_is_or_of_sanitised_terms() -> None:
    assert build_or_tsquery("Fee NOT showing, ERR-402!") == "fee | not | showing | err | 402"


def test_tsquery_strips_operators_and_dedupes() -> None:
    q = build_or_tsquery("a & b | !c :* fee fee ' or 1=1 --")
    assert q is not None
    assert all(ch not in q.replace(" | ", "") for ch in "&|!:*'()=-")
    assert q.count("fee") == 1


def test_tsquery_unicode_and_empty() -> None:
    assert build_or_tsquery("कट गई फीस") == "कट | गई | फीस"
    assert build_or_tsquery("கட்டணம் செலுத்தினேன்") == "கட்டணம் | செலுத்தினேன்"
    assert build_or_tsquery("?? !! a") is None
