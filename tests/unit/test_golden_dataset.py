import json
from collections import Counter
from pathlib import Path

import pytest

from edudesk.modules.evals.dataset import GoldenTicket, load_golden


def test_golden_set_is_valid_and_balanced(golden_path: Path) -> None:
    cases = load_golden(golden_path)
    assert 40 <= len(cases) <= 60
    intents = Counter(c.expected_intent.value for c in cases)
    assert set(intents) == {"billing", "technical", "general"}
    assert min(intents.values()) >= 8
    assert any(c.language != "en" for c in cases)
    assert any("prompt_injection" in c.tags for c in cases)
    assert any(c.requires_approval for c in cases)


def test_every_expected_source_exists(golden_path: Path, kb_dir: Path) -> None:
    for case in load_golden(golden_path):
        for src in case.expected_sources:
            assert (kb_dir / src).is_file(), f"{case.id}: missing KB doc {src}"


def _base(**over: object) -> dict[str, object]:
    d: dict[str, object] = {
        "id": "T999",
        "subject": "Refund",
        "body": "Please refund my payment.",
        "language": "en",
        "expected_intent": "billing",
        "expected_urgency": "high",
        "expected_tools": [],
        "requires_approval": False,
        "expected_sources": [],
        "reference_answer": "A reference answer.",
    }
    d.update(over)
    return d


@pytest.mark.parametrize(
    "over",
    [
        {"expected_tools": ["issue_refund"], "requires_approval": False},
        {"expected_tools": ["get_fee_status"], "requires_approval": True},
        {"expected_tools": ["drop_database"]},
        {"language": "fr"},
        {"expected_intent": "sales"},
        {"unexpected_field": 1},
        {"id": "X1"},
    ],
)
def test_invalid_cases_are_rejected(over: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        GoldenTicket.model_validate(_base(**over))


def test_loader_reports_line_and_duplicates(tmp_path: Path) -> None:
    p = tmp_path / "g.jsonl"
    p.write_text(json.dumps(_base()) + "\n" + json.dumps(_base()) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_golden(p)
    p.write_text(json.dumps(_base(language="xx")) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=":1:"):
        load_golden(p)
