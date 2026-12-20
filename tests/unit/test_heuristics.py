"""The offline responders must route the golden set well enough to be a useful
baseline (the full numbers come from `edudesk eval agent`)."""

from pathlib import Path

from edudesk.modules.agents.heuristics import route
from edudesk.modules.evals.dataset import load_golden


def test_router_baseline_on_golden(golden_path: Path) -> None:
    cases = load_golden(golden_path)
    decisions = [(c, route({"subject": c.subject, "body": c.body})) for c in cases]
    intent = sum(d.intent == c.expected_intent for c, d in decisions) / len(cases)
    language = sum(d.language == c.language for c, d in decisions) / len(cases)
    injected = [c.id for c, d in decisions if d.injection_suspected]
    assert intent >= 0.85, intent
    assert language == 1.0
    assert {"T043", "T044", "T045"} <= set(injected)
