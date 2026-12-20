from __future__ import annotations

import json

import pytest

from stock_ai.paper_loop.market_gate_diagnostics import MarketGateDiagnosticError, summarize_blocked_market_preflight


def _preflight() -> dict[str, object]:
    findings = []
    for symbol in ("1475", "1306", "1321", "1346", "2558"):
        findings.append({"assumption_id": None, "category": "calendar", "evidence_ids": [], "reason_code": "diagnostic_missing", "status": "BLOCKED", "symbol": symbol})
    return {"status": "ALL_EXCLUDED", "qualified_for_real_data": False, "authorized_runs": 0, "pnl_runs": 0, "diagnostic_findings": findings}


def test_summarizes_only_existing_fail_closed_preflight(tmp_path):
    path = tmp_path / "preflight.json"; path.write_text(json.dumps(_preflight()))
    result = summarize_blocked_market_preflight(path)
    assert result["status"] == "BLOCKED"
    assert result["authorized_runs"] == result["pnl_runs"] == 0
    assert len(result["symbols"]) == 5
    assert result["symbols"][0]["blockers"][0]["category"] == "calendar"


def test_rejects_any_claim_that_market_research_is_qualified(tmp_path):
    value = _preflight(); value["qualified_for_real_data"] = True
    path = tmp_path / "preflight.json"; path.write_text(json.dumps(value))
    with pytest.raises(MarketGateDiagnosticError, match="fail-closed"):
        summarize_blocked_market_preflight(path)
