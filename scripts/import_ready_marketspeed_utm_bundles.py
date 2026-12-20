#!/usr/bin/env python3
"""Import every complete, previously unseen bundle from the UTM bridge."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPORTER_PATH = ROOT/'scripts/import_marketspeed_utm_bundle.py'


def load_importer():
    spec = importlib.util.spec_from_file_location('marketspeed_utm_importer', IMPORTER_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def already_imported(importer, run: Path, destination: Path) -> bool:
    receipt_path = destination/'IMPORT_RECEIPT.json'
    if not receipt_path.is_file() or receipt_path.is_symlink():
        return False
    receipt = json.loads(receipt_path.read_text())
    return (
        receipt.get('schema') == 'stock-ai-marketspeed-utm-import-receipt-1'
        and receipt.get('ready_sha256') == importer.digest(run/'READY.json')
        and (destination/'READY.json').is_file()
        and importer.digest(destination/'READY.json') == receipt.get('ready_sha256')
        and receipt.get('qualified_for_real_data') is False
    )


def import_ready(bridge_root: Path, archive_root: Path) -> dict:
    importer = load_importer()
    bridge_root = bridge_root.resolve()
    archive_root = archive_root.resolve()
    result = {'imported': [], 'already_imported': [], 'rejected': []}
    out = bridge_root/'out'
    if not out.is_dir():
        raise FileNotFoundError('UTM_BRIDGE_OUT_MISSING')
    for ready_path in sorted(out.glob('*/READY.json')):
        run = ready_path.parent
        destination = archive_root/run.name
        try:
            importer.validate_bundle(run)
            if destination.exists():
                if not already_imported(importer, run, destination):
                    raise ValueError('EXISTING_IMPORT_DOES_NOT_MATCH')
                result['already_imported'].append(run.name)
                continue
            imported = importer.import_bundle(run, archive_root)
            result['imported'].append(str(imported))
        except (ValueError, FileNotFoundError, FileExistsError, json.JSONDecodeError) as exc:
            result['rejected'].append({'run_id': run.name, 'reason': str(exc)})
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--bridge-root', type=Path, default=ROOT/'data/utm-visitor-bridge')
    parser.add_argument(
        '--archive-root', type=Path,
        default=ROOT/'data/visitor-experiment/utm-imported')
    args = parser.parse_args()
    result = import_ready(args.bridge_root, args.archive_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result['rejected'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
