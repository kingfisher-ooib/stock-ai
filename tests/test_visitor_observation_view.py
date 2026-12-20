from __future__ import annotations

import hashlib
import json

from stock_ai.paper_loop.visitor_observation_view import summarize_visitor_observations


SYMBOLS = ("1475", "1306", "1321", "1346", "2558")


def _write_run(root, name: str, *, close: str = "101.0"):
    run = root / name
    run.mkdir()
    symbols = []
    for index, symbol in enumerate(SYMBOLS):
        filename = f"visitor-{symbol}.csv"
        content = "日付,始値,高値,安値,終値,前日比,出来高\n2026/12/08,100.0,102.0,99.0," + close + ",+1.0,1000\n"
        source = run / filename
        source.write_text(content, encoding="utf-8")
        symbols.append({
            "symbol": symbol, "status": "CAPTURED", "output_method": "accessibility_table_normalized_csv",
            "file": filename, "sha256": hashlib.sha256(content.encode()).hexdigest(),
        })
    (run / "observation.json").write_text(json.dumps({
        "trade_date": "2026-12-08", "symbols": symbols, "all_captured": True,
        "qualified_for_real_data": False, "finality": "UNVERIFIED", "orders": 0,
    }), encoding="utf-8")


def test_visitor_view_deduplicates_only_hash_matched_experimental_observations(tmp_path):
    _write_run(tmp_path, "first")
    _write_run(tmp_path, "duplicate")
    result = summarize_visitor_observations(tmp_path)
    assert result["status"] == "UNVERIFIED_EXPERIMENTAL"
    assert result["qualified_for_real_data"] is False
    assert result["point_count"] == 5
    assert all(len(item["points"]) == 1 for item in result["series"])
    assert result["series"][0]["points"][0]["matching_observation_runs"] == ["duplicate", "first"]


def test_visitor_view_excludes_run_when_csv_hash_does_not_match(tmp_path):
    _write_run(tmp_path, "tampered")
    (tmp_path / "tampered" / "visitor-1475.csv").write_text("changed", encoding="utf-8")
    result = summarize_visitor_observations(tmp_path)
    assert result["status"] == "NO_MONTHLY_OBSERVATIONS"
    assert result["point_count"] == 0
    assert result["source_runs_verified"] == 0
    assert result["rejected_runs_or_conflicts"] == 1
