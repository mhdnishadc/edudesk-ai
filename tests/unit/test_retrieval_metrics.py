import pytest

from edudesk.modules.evals.retrieval import aggregate, score_case


def test_score_case_hit_recall_and_rank() -> None:
    s = score_case("T1", ["a.md", "b.md"], ["x.md", "b.md", "a.md", "c.md"], k=2)
    assert s.hit is True
    assert s.recall == 0.5  # only b.md within top-2
    assert s.reciprocal_rank == 0.5


def test_score_case_miss() -> None:
    s = score_case("T1", ["a.md"], ["x.md", "y.md"], k=5)
    assert (s.hit, s.recall, s.reciprocal_rank) == (False, 0.0, 0.0)


def test_aggregate() -> None:
    r = aggregate(
        "hybrid",
        5,
        [
            score_case("T1", ["a"], ["a"], 5),
            score_case("T2", ["a"], ["b", "a"], 5),
            score_case("T3", ["a"], ["b"], 5),
        ],
    )
    assert r.hit_at_k == pytest.approx(0.6667, abs=1e-4)
    assert r.mrr == pytest.approx((1 + 0.5 + 0) / 3, abs=1e-4)
    assert r.summary()["misses"] == ["T3"]
