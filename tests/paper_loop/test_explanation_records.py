from __future__ import annotations

import json

from stock_ai.paper_loop.explanation_records import append_local_explanation, frozen_decision
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.recovery import replay_state_machine
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal
from stock_ai.paper_loop.state_machine import PaperState


SHA = "d" * 64


def _response(document: dict[str, object]) -> bytes:
    return json.dumps({"model": "qwen3-coder:30b", "response": json.dumps(document), "done": True}).encode()


def test_optional_local_ai_appends_explanation_without_changing_frozen_decision(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(evidence_root=root, trade_date="2026-12-16", policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z")
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    before = frozen_decision(ledger).snapshot.decision_sha256
    event = append_local_explanation(
        ledger, model_digest=SHA, recorded_at="2026-12-16T08:00:00Z", run_id="ai-test",
        transport=lambda _: _response({"summary": "固定済み決定の説明。", "candidate_notes": [{"symbol": "1475", "explanation": "A+C。", "risks": ["合成fixture"]}], "counterexamples": ["標本不足"], "next_version_hypotheses": ["将来検証"]}),
    )
    assert event.event_type == "AI_EXPLANATION"
    assert event.payload["decision_sha256"] == before
    assert frozen_decision(ledger).snapshot.decision_sha256 == before
    assert replay_state_machine(ledger.scan()).symbol_states == {"1475": PaperState.CLOSED}


def test_local_ai_failure_is_recorded_as_non_decision(tmp_path):
    root = tmp_path / "evidence"
    run_synthetic_rehearsal(evidence_root=root, trade_date="2026-12-16", policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z")
    ledger = EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    event = append_local_explanation(ledger, model_digest=SHA, recorded_at="2026-12-16T08:00:00Z", run_id="ai-test", transport=lambda _: (_ for _ in ()).throw(OSError("offline")))
    assert event.event_type == "NO_DECISION_EXPLANATION"
    assert event.payload["reason_code"] == "NO_DECISION_EXPLANATION"


def test_local_ai_runner_has_no_broker_or_market_adapter():
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    source = (root / "scripts/explain_after_close_paper.py").read_text()
    for forbidden in ("MARKETSPEED", "osascript", "broker_adapter(", "注文"):
        assert forbidden not in source
    assert "--model-digest" in source
