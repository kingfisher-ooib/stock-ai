from __future__ import annotations

from pathlib import Path

import pytest

from stock_ai.paper_loop.experiment import (
    ExperimentRegistrationError,
    build_source_manifest,
    register_source_manifest,
    source_manifest_sha256,
)


ROOT = Path(__file__).resolve().parents[2]


def test_source_manifest_hashes_exact_required_bytes_and_registers_immutably(tmp_path):
    manifest = build_source_manifest(ROOT)
    first = register_source_manifest(tmp_path / "evidence", manifest)
    second = register_source_manifest(tmp_path / "evidence", manifest)
    assert first == second
    assert first.path.is_file()
    assert first.manifest_sha256 == source_manifest_sha256(manifest)
    assert {item["path"] for item in manifest["artifacts"]} >= {"config/after-close-paper-v1.json"}


def test_registered_source_manifest_rejects_invalid_schema(tmp_path):
    manifest = build_source_manifest(ROOT)
    registered = register_source_manifest(tmp_path / "evidence", manifest)
    assert registered.path.exists()
    with pytest.raises(ExperimentRegistrationError):
        register_source_manifest(tmp_path / "evidence", {"schema": "bad"})


def test_registration_script_has_no_market_broker_or_gui_adapter():
    script = (ROOT / "scripts/register_after_close_paper_experiment.py").read_text()
    for forbidden in ("MARKETSPEED", "osascript", "requests.", "selenium", "broker_adapter("):
        assert forbidden not in script
