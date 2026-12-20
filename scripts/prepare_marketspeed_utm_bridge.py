#!/usr/bin/env python3
"""Prepare a dedicated host directory for a UTM macOS VirtioFS share."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FILES = (
    'scripts/verify_marketspeed_visitor.py',
    'scripts/marketspeed_ui_export.jxa',
    'scripts/marketspeed_visitor_probe.jxa',
    'automation/utm/guest/run_capture.py',
    'automation/utm/guest/run_capture.rb',
    'automation/utm/guest/backfill_december_2026.rb',
    'automation/utm/guest/stock-pj-capture-request',
    'automation/utm/guest/host_capture_request_agent.rb',
    'automation/utm/guest/install_host_control.sh',
    'automation/utm/guest/com.yuki.stock-pj.utm-host-capture-agent.plist',
    'automation/utm/guest/scheduled_capture.rb',
    'automation/utm/guest/com.yuki.stock-pj.utm-experiment.plist',
    'automation/utm/guest/once_20261220.rb',
    'automation/utm/guest/com.yuki.stock-pj.utm-once-20261220.plist',
    'automation/utm/guest/once_20261220_0945.rb',
    'automation/utm/guest/com.yuki.stock-pj.utm-once-0945.plist',
)
DEPLOY_ALIASES = {
    'tools/run.rb': 'automation/utm/guest/run_capture.rb',
    'tools/backfill.rb': 'automation/utm/guest/backfill_december_2026.rb',
    'tools/scheduled_capture.rb': 'automation/utm/guest/scheduled_capture.rb',
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(config_path: Path) -> Path:
    config = json.loads(config_path.read_text())
    bridge = Path(config['host_bridge_root']).resolve()
    if bridge != (ROOT/'data/utm-visitor-bridge').resolve():
        raise ValueError('UNEXPECTED_BRIDGE_ROOT')
    for name in ('tools', 'out'):
        (bridge/name).mkdir(parents=True, exist_ok=True)
    deployed = {}
    for relative in SOURCE_FILES:
        source = ROOT/relative
        target = bridge/'tools'/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        deployed[relative] = digest(target)
    for deployed_name, relative in DEPLOY_ALIASES.items():
        source = ROOT/relative
        target = bridge/deployed_name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        deployed[deployed_name] = digest(target)
    manifest = {
        'schema':'stock-ai-marketspeed-utm-tools-1',
        'config':config,
        'files':deployed,
        'qualified_for_real_data':False,
        'orders_allowed':False,
    }
    target = bridge/'tools-manifest.json'
    temporary = bridge/'.tools-manifest.json.tmp'
    temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
    temporary.replace(target)
    return bridge


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path,
        default=ROOT/'config/marketspeed-utm-bridge-v1.json')
    args = parser.parse_args()
    print(prepare(args.config))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
