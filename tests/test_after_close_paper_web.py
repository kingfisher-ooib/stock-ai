from __future__ import annotations

import http.client
import json
import threading

import pytest

from stock_ai.app.after_close_paper_web import DashboardError, DashboardStore, AfterClosePaperServer, make_server
from stock_ai.paper_loop.checkpoints import publish_dashboard_checkpoint
from stock_ai.paper_loop.contracts import EventEnvelope, RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


SHA = "b" * 64


def ledger(root, mode=RunMode.SYNTHETIC_REHEARSAL):
    return EventLedger(root, experiment_id="after-close-paper-v1", mode=mode)


def append_no_trade(value):
    event = EventEnvelope(
        schema="stock-ai-after-close-event-1", event_id="web-no-trade", event_type="NO_TRADE",
        experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date="2026-12-16", sequence=1, stage="SELECTION", idempotency_key="web-no-trade-key",
        recorded_at="2026-12-16T16:00:00Z", parent_event_sha256=None,
        expected_parent_event_sha256=None, policy_sha256=SHA, source_manifest_sha256=SHA,
        input_sha256=SHA, payload={"synthetic": True},
    )
    value.append(event, run_id="web-test")


def write_blocked_preflight(path):
    findings = [
        {"assumption_id": None, "category": "calendar", "evidence_ids": [],
         "reason_code": "diagnostic_missing", "status": "BLOCKED", "symbol": symbol}
        for symbol in ("1475", "1306", "1321", "1346", "2558")
    ]
    path.write_text(json.dumps({
        "status": "ALL_EXCLUDED", "qualified_for_real_data": False,
        "authorized_runs": 0, "pnl_runs": 0, "diagnostic_findings": findings,
    }))


@pytest.fixture
def running_server(tmp_path):
    evidence = tmp_path / "evidence"
    ledger(evidence)
    server = make_server(evidence_root=evidence, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def request(server, method, path):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    connection.request(method, path)
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response, raw


def test_dashboard_is_loopback_only_and_market_mode_is_refused(tmp_path):
    with pytest.raises(DashboardError, match="127.0.0.1"):
        AfterClosePaperServer(("0.0.0.0", 0), object, store=DashboardStore(ledger(tmp_path / "s")))
    with pytest.raises(DashboardError, match="SYNTHETIC"):
        DashboardStore(ledger(tmp_path / "market", RunMode.MARKET_OBSERVATION))
    fresh_root = tmp_path / "absent"
    server = make_server(evidence_root=fresh_root, port=0)
    try:
        assert server.store.summary()["status"] == "NO_VERIFIED_CHECKPOINT"
        assert not fresh_root.exists()
        run_synthetic_rehearsal(
            evidence_root=fresh_root,
            trade_date="2026-12-16",
            policy_path="config/after-close-paper-v1.json",
            recorded_at="2026-12-16T07:05:00Z",
        )
        assert server.store.summary()["status"] == "VERIFIED"
    finally:
        server.server_close()


def test_dashboard_displays_only_a_fail_closed_market_preflight_summary(tmp_path):
    preflight = tmp_path / "preflight.json"
    write_blocked_preflight(preflight)
    store = DashboardStore(ledger(tmp_path / "evidence"), market_preflight=preflight)
    summary = store.summary()
    gate = summary["market_gate"]
    assert gate["status"] == "BLOCKED"
    assert gate["authorized_runs"] == gate["pnl_runs"] == 0
    assert [item["symbol"] for item in gate["symbols"]] == ["1475", "1306", "1321", "1346", "2558"]
    assert all(len(item["blockers"]) == 1 for item in gate["symbols"])
    from stock_ai.app.after_close_paper_web import _render_page
    page = _render_page(summary).decode()
    assert "calendar（取引日カレンダー）" in page
    assert "diagnostic_missing" in page
    assert "ここから市場観測や注文を開始することはできません。" in page


def test_dashboard_health_and_empty_summary_are_read_only(running_server):
    response, page = request(running_server, "GET", "/")
    assert response.status == 200
    assert response.getheader("Content-Security-Policy").startswith("default-src 'none'")
    assert b"Paper" in page and b"Ledger" in page and b"Verification trace" in page
    assert "LOCAL（ローカル）" in page.decode()
    assert "Verified events（検証済みイベント）" in page.decode()
    assert "NO_VERIFIED_CHECKPOINT（検証済みチェックポイントなし）" in page.decode()
    assert "Market gate status（市場ゲート状態）" in page.decode()
    assert "NOT_CONFIGURED（未設定）" in page.decode()
    assert "Acceptance record（受入記録）" in page.decode()
    assert "NO_ACCEPTANCE_RECORD（受入記録なし）" in page.decode()
    assert "画面を再読み込み（Reload）" in page.decode()
    assert "画面を再起動（Restart view）" in page.decode()
    assert "12月の5銘柄観測（訪問実験）" in page.decode()
    assert b'http-equiv="refresh" content="30"' in page
    assert b"https://" not in page and b"http://" not in page
    response, raw = request(running_server, "GET", "/api/health")
    assert response.status == 200
    assert response.getheader("Cache-Control") == "no-store"
    assert json.loads(raw)["orders_sent"] == 0
    response, raw = request(running_server, "GET", "/api/summary")
    assert response.status == 200
    summary = json.loads(raw)
    assert summary["status"] == "NO_VERIFIED_CHECKPOINT"
    assert len(summary["market_observation_gates"]) == 9
    assert {gate["status"] for gate in summary["market_observation_gates"]} == {"MISSING_EVIDENCE"}
    response, raw = request(running_server, "GET", "/api/audit")
    assert response.status == 409
    assert json.loads(raw)["error"] == "audit_unavailable"
    response, raw = request(running_server, "GET", "/api/market-gate")
    assert response.status == 200
    assert json.loads(raw)["status"] == "NOT_CONFIGURED"
    response, raw = request(running_server, "GET", "/api/acceptance")
    assert response.status == 200
    assert json.loads(raw)["status"] == "NO_ACCEPTANCE_RECORD"
    response, raw = request(running_server, "POST", "/api/summary")
    assert response.status == 405
    assert json.loads(raw) == {"error": "read_only"}


def test_dashboard_renders_unverified_observations_as_sparse_charts_only():
    from stock_ai.app.after_close_paper_web import _render_page
    page = _render_page({
        "status": "NO_VERIFIED_CHECKPOINT",
        "visitor_observations": {
            "status": "UNVERIFIED_EXPERIMENTAL", "month": "2026-12", "point_count": 2,
            "source_runs_verified": 1, "rejected_runs_or_conflicts": 0,
            "series": [{"symbol": "1475", "points": [
                {"date": "2026-12-08", "close": "403.0"},
                {"date": "2026-12-18", "close": "398.1"},
            ]}],
        },
    }).decode()
    assert "UNVERIFIED_EXPERIMENTAL（未検証の実験観測）" in page
    assert "品質認証・市場損益評価・銘柄選定には使用しません。" in page
    assert "補完しません" in page
    assert "stroke-dasharray" in page


def test_dashboard_shows_only_a_checkpoint_matching_the_current_ledger(tmp_path):
    evidence = tmp_path / "evidence"
    value = ledger(evidence)
    append_no_trade(value)
    publish_dashboard_checkpoint(value, trade_date="2026-12-16", run_id="web-test")
    server = make_server(evidence_root=evidence, port=0)
    try:
        summary = server.store.summary()
        assert summary["status"] == "VERIFIED"
        assert summary["checkpoint"]["event_count"] == 1
        append_no_trade(value)  # idempotent retry leaves the same chain intact
        assert server.store.summary()["status"] == "VERIFIED"
    finally:
        server.server_close()


def test_dashboard_rejects_stale_checkpoint_after_chain_advances(tmp_path):
    evidence = tmp_path / "evidence"
    value = ledger(evidence)
    append_no_trade(value)
    publish_dashboard_checkpoint(value, trade_date="2026-12-16", run_id="web-test")
    second = EventEnvelope(
        schema="stock-ai-after-close-event-1", event_id="web-second", event_type="NO_TRADE",
        experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL,
        trade_date="2026-12-17", sequence=2, stage="SELECTION", idempotency_key="web-second-key",
        recorded_at="2026-12-17T16:00:00Z", parent_event_sha256=value.scan().tail_hash,
        expected_parent_event_sha256=value.scan().tail_hash, policy_sha256=SHA, source_manifest_sha256=SHA,
        input_sha256=SHA, payload={"synthetic": True},
    )
    value.append(second, run_id="web-test")
    assert DashboardStore(value).summary()["status"] == "STALE_CHECKPOINT"


def test_analysis_api_exposes_only_fixed_exploratory_synthetic_analysis(tmp_path):
    evidence = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=evidence, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    server = make_server(evidence_root=evidence, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        response, raw = request(server, "GET", "/api/analysis")
        result = json.loads(raw)
        assert response.status == 200
        assert result["status"] == "INSUFFICIENT_SAMPLE"
        assert result["research_state"] == "EXPLORATORY"
        assert result["modeled_closed_positions"] == 1
        response, raw = request(server, "GET", "/api/audit")
        audit = json.loads(raw)
        assert response.status == 200
        assert audit["status"] == "VERIFIED"
        assert audit["symbol_states"] == {"1475": "CLOSED"}
        assert len(audit["policy_sha256"]) == 64
        assert len(audit["source_manifest_sha256"]) == 64
        response, raw = request(server, "GET", "/api/day/2026-12-16")
        day = json.loads(raw)
        assert response.status == 200
        assert day["status"] == "VERIFIED"
        assert len(day["events"]) == 1
        assert day["events"][0]["event_type"] == "ORDER_INTENT"
        event_id = day["events"][0]["event_id"]
        response, raw = request(server, "GET", f"/api/evidence/{event_id}")
        evidence = json.loads(raw)
        assert response.status == 200
        assert evidence["event"]["event_id"] == event_id
        assert evidence["event"]["payload"]["synthetic"] is True
        response, raw = request(server, "GET", "/api/positions")
        positions = json.loads(raw)
        assert response.status == 200
        assert positions["symbol_states"] == {"1475": "CLOSED"}
        assert positions["portfolio"]["unsettled_proceeds_yen"] == "4197.9000"
        response, raw = request(server, "GET", "/api/day/not-a-date")
        assert response.status == 400
        assert json.loads(raw)["error"] == "day_unavailable"
        response, raw = request(server, "GET", "/api/evidence/../escape")
        assert response.status == 404
        assert json.loads(raw)["error"] == "not_found"
        response, page = request(server, "GET", "/")
        assert response.status == 200
        assert "パターン別集計" in page.decode()
        assert "資金と建玉" in page.decode()
        assert "検証済みスナップショット" in page.decode()
        assert "台帳再生 SHA-256" in page.decode()
        assert "固定ポリシー SHA-256" in page.decode()
        assert "状態機械の再生" in page.decode()
        assert "CLOSED（決済済み）" in page.decode()
        assert "ORDER_INTENT（買付意図）" in page.decode()
        assert "未決済売却代金" in page.decode()
        assert "市場観測の開始条件" in page.decode()
        assert "日足と取引日カレンダー" in page.decode()
        assert page.decode().count("証拠待ち") == 9
        assert "A+C" in page.decode()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_dashboard_source_has_no_broker_network_or_gui_adapter():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    combined = "\n".join(
        (root / path).read_text()
        for path in ("src/stock_ai/app/after_close_paper_web.py", "scripts/run_after_close_paper_web.py")
    )
    for forbidden in ("osascript", "MARKETSPEED", "requests.", "selenium", "broker_adapter(", "/api/orders"):
        assert forbidden not in combined


def test_dashboard_runner_handles_keyboard_interrupt_without_signal_shutdown_handler():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    runner = (root / "scripts/run_after_close_paper_web.py").read_text()
    assert "except KeyboardInterrupt:" in runner
    assert "signal.signal" not in runner


def test_macos_dashboard_app_is_loopback_only_and_has_no_order_or_market_adapter():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    source = (root / "automation/macos/StockPJAfterClosePaper/App.swift").read_text()
    plist = (root / "automation/macos/StockPJAfterClosePaper.app/Contents/Info.plist").read_text()
    build = (root / "scripts/build_after_close_paper_app.sh").read_text()
    runner = (root / "scripts/run_after_close_paper_web.py").read_text()
    assert "http://127.0.0.1:8766/" in source
    assert "After-close Paper Ledger（引け後仮想台帳）" in source
    assert 'service == "stock-pj-after-close-paper"' in source
    assert 'mode == "SYNTHETIC_REHEARSAL"' in source
    assert 'market_observation == "BLOCKED"' in source
    assert 'url.host == "127.0.0.1" && url.port == 8766' in source
    assert "--no-browser" in source and "--parent-pid" in source
    assert "--market-preflight" in source
    assert "market-research-preflight-2026-12-02-v2.json" in source
    assert "guard error == nil, let http = response as? HTTPURLResponse else { result = .closed; return }" in source
    assert "#selector(NSApplication.terminate(_:))" in source
    assert "keyEquivalent: \"q\"" in source
    assert "com.yuki.stock-pj.after-close-paper" in plist
    assert "NSAllowsLocalNetworking" in plist
    assert "swiftc" in build and "codesign" in build
    assert "parser.add_argument(\"--parent-pid\"" in runner
    for forbidden in ("MARKETSPEED", "osascript", "broker_adapter(", "/api/orders", "注文送信"):
        assert forbidden not in source
