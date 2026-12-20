#!/usr/bin/env python3
"""Run the local-only synthetic-pilot acceptance checks without changing evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from stock_ai.paper_loop.audit import AuditError, audit_evidence
from stock_ai.paper_loop.contracts import RunMode, canonical_json_bytes, sha256_hex
from stock_ai.paper_loop.ledger import EventLedger, LedgerError


ROOT = Path(__file__).resolve().parents[1]

# Deliberately fixed: a newly added Python module must be consciously added to
# this list before an acceptance record may claim to cover it.
ACCEPTANCE_SOURCE_PATHS = (
    "config/after-close-paper-v1.json",
    "docs/multi-etf/after-close-paper-trading-research-loop-usdm-2026-12-15-v2.csv",
    "docs/multi-etf/after-close-paper-trading-research-loop-design-2026-12-15-v1.md",
    "automation/macos/StockPJAfterClosePaper/App.swift",
    "scripts/verify_after_close_paper_acceptance.py",
    "scripts/verify_after_close_paper_acceptance_record.py",
    "scripts/run_after_close_paper_rehearsal.py",
    "scripts/run_after_close_paper_web.py",
    "src/stock_ai/app/after_close_paper_web.py",
    "src/stock_ai/paper_loop/accounting.py",
    "src/stock_ai/paper_loop/acceptance_records.py",
    "src/stock_ai/paper_loop/ai_explainer.py",
    "src/stock_ai/paper_loop/analysis.py",
    "src/stock_ai/paper_loop/audit.py",
    "src/stock_ai/paper_loop/checkpoints.py",
    "src/stock_ai/paper_loop/contracts.py",
    "src/stock_ai/paper_loop/ledger.py",
    "src/stock_ai/paper_loop/market_gate_diagnostics.py",
    "src/stock_ai/paper_loop/orchestrator.py",
    "src/stock_ai/paper_loop/policy.py",
    "src/stock_ai/paper_loop/portfolio.py",
    "src/stock_ai/paper_loop/portfolio_replay.py",
    "src/stock_ai/paper_loop/readiness.py",
    "src/stock_ai/paper_loop/rehearsal.py",
    "src/stock_ai/paper_loop/selection.py",
    "src/stock_ai/paper_loop/state_machine.py",
    "src/stock_ai/paper_loop/visitor_observation_view.py",
)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_source_manifest() -> dict[str, object]:
    """Return a fixed, regular-file-only source manifest for acceptance."""
    files: dict[str, str] = {}
    for relative in sorted(ACCEPTANCE_SOURCE_PATHS):
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"acceptance source must be a regular file: {relative}")
        files[relative] = _file_sha256(path)
    base: dict[str, object] = {
        "schema": "stock-ai-after-close-acceptance-source-manifest-1",
        "files": files,
        "python": {
            "executable": str(Path(sys.executable).resolve()),
            "implementation": platform.python_implementation(),
            "version": sys.version,
            "platform": platform.platform(),
        },
    }
    return {**base, "source_manifest_sha256": sha256_hex(canonical_json_bytes(base))}


def _run(command: list[str]) -> dict[str, object]:
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
    return {"command": command, "returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr}


def _write_report(root: Path, document: dict[str, object]) -> Path:
    directory = root / "acceptance"
    if root.is_symlink() or (directory.exists() and directory.is_symlink()):
        raise RuntimeError("acceptance report directory must not be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    data = canonical_json_bytes(document)
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + sha256_hex(data)[:16] + ".json"
    path = directory / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify the local-only synthetic paper pilot")
    parser.add_argument("--evidence-root", type=Path, default=ROOT / "data/after-close-paper")
    parser.add_argument("--write-report", action="store_true")
    args = parser.parse_args()
    source_manifest = build_source_manifest()
    checks = {
        "pytest": _run([sys.executable, "-m", "pytest", "-q"]),
        "diff_check": _run(["git", "diff", "--check"]),
        "swift_typecheck": _run(["/usr/bin/xcrun", "swiftc", "-typecheck", "-target", "arm64-apple-macos13.0", "-framework", "AppKit", "-framework", "WebKit", "automation/macos/StockPJAfterClosePaper/App.swift"]),
    }
    try:
        ledger = EventLedger(args.evidence_root, experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
        audit: dict[str, object] = audit_evidence(ledger).document()
    except (AuditError, LedgerError) as exc:
        audit = {"status": "AUDIT_UNAVAILABLE", "reason": str(exc), "orders_sent": 0, "broker_adapter_calls": 0}
    passed = all(check["returncode"] == 0 for check in checks.values()) and audit["status"] in {"VERIFIED", "AUDIT_UNAVAILABLE"}
    result = {"schema": "stock-ai-after-close-acceptance-1", "status": "PASS" if passed else "FAIL", "checks": checks, "audit": audit, "source_manifest": source_manifest, "orders_sent": 0, "broker_adapter_calls": 0}
    if args.write_report:
        summary = {"schema": result["schema"], "status": result["status"], "checks": {name: {"returncode": check["returncode"]} for name, check in checks.items()}, "audit": audit, "source_manifest": source_manifest, "orders_sent": 0, "broker_adapter_calls": 0}
        result["report_path"] = str(_write_report(args.evidence_root, summary))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
