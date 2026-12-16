from __future__ import annotations

import json

from stock_ai.paper_loop.ai_explainer import (
    AIExplanation,
    CandidateForExplanation,
    DecisionSnapshot,
    NoDecisionExplanation,
    request_local_explanation,
)


SHA = "c" * 64


def snapshot() -> DecisionSnapshot:
    return DecisionSnapshot(
        SHA,
        (CandidateForExplanation("1475", ("A", "C"), "2.1", "1200000"),),
    )


def outer(document: dict) -> bytes:
    return json.dumps({"model": "qwen3-coder:30b", "created_at": "2026-12-16T00:00:00Z", "response": json.dumps(document), "done": True}).encode()


def test_local_ai_can_explain_but_cannot_change_python_decision():
    value = request_local_explanation(snapshot(), model_digest=SHA, transport=lambda body: outer({
        "summary": "固定条件を説明する。",
        "candidate_notes": [{"symbol": "1475", "explanation": "出来高条件を通過。", "risks": ["人工fixture"]}],
        "counterexamples": ["サンプル不足"],
        "next_version_hypotheses": ["別コホートで検証"],
    }))
    assert isinstance(value, AIExplanation)
    assert value.decision_sha256 == SHA
    assert value.candidate_notes[0].symbol == "1475"


def test_unknown_candidate_is_tamper_attempt_not_a_new_decision():
    value = request_local_explanation(snapshot(), model_digest=SHA, transport=lambda body: outer({
        "summary": "x", "candidate_notes": [{"symbol": "9999", "explanation": "x", "risks": ["x"]}],
        "counterexamples": ["x"], "next_version_hypotheses": ["x"],
    }))
    assert isinstance(value, NoDecisionExplanation)
    assert value.reason_code == "AI_DECISION_TAMPER_ATTEMPT"


def test_local_ai_unavailable_or_invalid_output_is_non_decision():
    value = request_local_explanation(snapshot(), model_digest=SHA, transport=lambda body: (_ for _ in ()).throw(OSError("offline")))
    assert isinstance(value, NoDecisionExplanation)
    assert value.reason_code == "NO_DECISION_EXPLANATION"
    invalid = request_local_explanation(snapshot(), model_digest=SHA, transport=lambda body: b"{}")
    assert isinstance(invalid, NoDecisionExplanation)
