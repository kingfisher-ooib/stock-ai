from __future__ import annotations

import json
from pathlib import Path

import pytest

from stock_ai.data.marketspeed_capture import build_manifest, load_policy
from stock_ai.paper_loop.snapshot import SnapshotBindingError, bind_marketspeed_capture


ROOT = Path(__file__).resolve().parents[2]


def capture(tmp_path: Path) -> Path:
    policy, policy_sha = load_policy(ROOT / "config/marketspeed-forward-capture-v1.json")
    paths = {}
    for symbol in policy["symbols"]:
        path = tmp_path / f"{symbol}.csv"
        path.write_text("日付,始値,高値,安値,終値,前日比,出来高\n2026/12/08,10,12,9,11,+1,100\n")
        paths[symbol] = path
    recording = tmp_path / "screen.mov"; recording.write_bytes(b"fixture")
    manifest = build_manifest(
        mode="rehearsal", policy=policy, policy_sha256=policy_sha,
        started_at="2026-12-08T15:35:00+09:00", completed_at="2026-12-08T15:55:00+09:00",
        trade_date="2026-12-08", output_root=tmp_path, csv_paths=paths,
        recording_path=recording, stop_reasons=[],
    )
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path


def test_capture_binds_exact_csv_bytes_but_stays_blocked_for_market_observation(tmp_path):
    result = bind_marketspeed_capture(capture(tmp_path))
    assert [bar.symbol for bar in result.bars] == ["1475", "1306", "1321", "1346", "2558"]
    assert result.bars[0].close_yen == 11
    assert result.qualified_for_market_observation is False
    assert result.quality_status == "BLOCKED_CAPTURE_NOT_QUALITY_EVIDENCE"


def test_capture_binding_rejects_csv_byte_change(tmp_path):
    root = capture(tmp_path)
    (root / "1475.csv").write_text("changed")
    with pytest.raises(SnapshotBindingError, match="byte count mismatch|SHA-256 mismatch"):
        bind_marketspeed_capture(root)
