from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from stock_ai.paper_loop.contracts import canonical_json_bytes, sha256_hex
from stock_ai.paper_loop.acceptance_records import AcceptanceRecordError, verify_acceptance_record


def _record(root: Path, target: Path) -> Path:
    relative = target.relative_to(root).as_posix()
    base = {
        "schema": "stock-ai-after-close-acceptance-source-manifest-1",
        "files": {relative: hashlib.sha256(target.read_bytes()).hexdigest()},
        "python": {"implementation": "CPython"},
    }
    manifest = {**base, "source_manifest_sha256": sha256_hex(canonical_json_bytes(base))}
    document = {
        "schema": "stock-ai-after-close-acceptance-1", "status": "PASS",
        "checks": {"pytest": {"returncode": 0}},
        "audit": {"orders_sent": 0, "broker_adapter_calls": 0},
        "source_manifest": manifest,
    }
    path = root / "record.json"
    path.write_bytes(canonical_json_bytes(document))
    return path


def test_acceptance_record_verifier_rejects_tamper_and_detects_source_drift(tmp_path):
    source = tmp_path / "src" / "app.py"; source.parent.mkdir(); source.write_text("version = 1\n")
    record = _record(tmp_path, source)
    verified = verify_acceptance_record(record, repository_root=tmp_path)
    assert verified["status"] == "VERIFIED"
    source.write_text("version = 2\n")
    stale = verify_acceptance_record(record, repository_root=tmp_path)
    assert stale["status"] == "STALE"
    assert stale["stale_files"] == ["src/app.py"]
    record.write_text("{}")
    with pytest.raises(AcceptanceRecordError, match="schema"):
        verify_acceptance_record(record, repository_root=tmp_path)
