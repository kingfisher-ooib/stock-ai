from __future__ import annotations

import http.client
import json
import threading

from stock_ai.app.after_close_paper_web import make_server
from stock_ai.paper_loop.audit import audit_evidence
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.rehearsal import run_synthetic_rehearsal


def test_fresh_synthetic_rehearsal_replays_audits_and_serves_verified_read_only_dashboard(tmp_path):
    evidence = tmp_path / "evidence"
    run_synthetic_rehearsal(
        evidence_root=evidence, trade_date="2026-12-16",
        policy_path="config/after-close-paper-v1.json", recorded_at="2026-12-16T07:05:00Z",
    )
    ledger = EventLedger(evidence, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    audit = audit_evidence(ledger)
    assert audit.status == "VERIFIED"
    assert audit.event_count == 4
    server = make_server(evidence_root=evidence, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        connection.request("GET", "/api/summary")
        response = connection.getresponse()
        summary = json.loads(response.read())
        connection.close()
        assert response.status == 200
        assert summary["status"] == "VERIFIED"
        assert summary["orders_sent"] == summary["broker_adapter_calls"] == 0
        assert summary["portfolio"]["unsettled_proceeds_yen"] == "4197.9000"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
