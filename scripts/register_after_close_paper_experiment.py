#!/usr/bin/env python3
"""Record the exact local source bytes for an after-close paper experiment."""

from __future__ import annotations

import argparse
from pathlib import Path

from stock_ai.paper_loop.experiment import build_source_manifest, register_source_manifest


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Register after-close paper source manifest")
    parser.add_argument("--evidence-root", type=Path, default=ROOT / "data/after-close-paper")
    args = parser.parse_args()
    manifest = build_source_manifest(ROOT)
    result = register_source_manifest(args.evidence_root, manifest)
    print(f"source_manifest_sha256: {result.manifest_sha256}")
    print(f"registry_path: {result.path}")
    print("orders_sent: 0")
    print("broker_adapter_calls: 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
