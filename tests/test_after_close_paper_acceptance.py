from __future__ import annotations

import importlib.util
from pathlib import Path


def _module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "verify_after_close_paper_acceptance.py"
    spec = importlib.util.spec_from_file_location("after_close_acceptance", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_acceptance_source_manifest_is_fixed_and_hash_bound():
    module = _module()
    manifest = module.build_source_manifest()
    assert manifest["schema"] == "stock-ai-after-close-acceptance-source-manifest-1"
    assert len(manifest["source_manifest_sha256"]) == 64
    assert manifest["files"]["src/stock_ai/app/after_close_paper_web.py"]
    assert manifest["files"]["automation/macos/StockPJAfterClosePaper/App.swift"]
    assert manifest == module.build_source_manifest()
