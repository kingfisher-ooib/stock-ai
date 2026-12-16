from __future__ import annotations

from stock_ai.app.after_close_paper_web import DashboardStore
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


def test_synthetic_rehearsal_creates_only_synthetic_evidence_and_dashboard_checkpoint(tmp_path):
    root = tmp_path / "evidence"
    result = run_synthetic_rehearsal(
        evidence_root=root,
        trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json",
        recorded_at="2026-12-16T07:05:00Z",
        run_id="rehearsal-test",
    )
    assert [event.event_type for event in result.published.events] == ["ORDER_INTENT"]
    assert [event.event_type for event in result.lifecycle_events] == [
        "MODEL_FILLED", "EXIT_INTENT", "MODEL_CLOSED"
    ]
    assert result.checkpoint.event_count == 4
    assert result.checkpoint_path.is_file()
    event = result.published.events[0]
    assert event.payload["synthetic"] is True
    assert event.mode is RunMode.SYNTHETIC_REHEARSAL
    dashboard = DashboardStore(
        EventLedger(root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    )
    summary = dashboard.summary()
    assert summary["status"] == "VERIFIED"
    assert summary["analysis_status"] == "INSUFFICIENT_SAMPLE"
    assert summary["synthetic_modeled_pnl_yen"] == "195.9000"
    assert summary["synthetic_closed_positions"] == 1
    assert summary["portfolio"]["available_cash_yen"] == "95998.000000"
    assert summary["portfolio"]["unsettled_proceeds_yen"] == "4197.9000"
    retry = run_synthetic_rehearsal(
        evidence_root=root,
        trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json",
        recorded_at="2026-12-16T07:05:00Z",
        run_id="rehearsal-retry",
    )
    assert retry.published.events == result.published.events
    assert retry.checkpoint_path == result.checkpoint_path


def test_rehearsal_source_has_no_market_network_broker_or_gui_adapter():
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    combined = "\n".join(
        (root / path).read_text()
        for path in (
            "src/stock_ai/paper_loop/rehearsal.py",
            "scripts/run_after_close_paper_rehearsal.py",
        )
    )
    for forbidden in ("osascript", "MARKETSPEED", "requests.", "selenium", "broker_adapter("):
        assert forbidden not in combined
    assert "audit_status" in (root / "scripts/run_after_close_paper_rehearsal.py").read_text()
