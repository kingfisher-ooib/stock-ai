#!/usr/bin/env python3
"""Create the dedicated host SSH key and publish only its public half.

The private key stays under ~/.ssh with mode 0600. It is never copied to the
VirtioFS bridge, git worktree, UTM guest, logs, or reports.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(config_path: Path) -> Path:
    config = json.loads(config_path.read_text(encoding='utf-8'))
    if config.get('schema') != 'stock-ai-marketspeed-utm-host-control-1':
        raise ValueError('HOST_CONTROL_SCHEMA_INVALID')
    if config.get('orders_allowed') is not False:
        raise ValueError('ORDERS_MUST_BE_DISABLED')
    key = Path(config['host_key_path']).expanduser()
    public = key.with_suffix(key.suffix + '.pub')
    bridge = Path(config['bridge_root'])
    destination = bridge/'control'/'host_capture_ed25519.pub'
    if key.exists() or public.exists():
        raise FileExistsError('HOST_SSH_KEY_ALREADY_EXISTS')
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(key.parent, 0o700)
    subprocess.run(['/usr/bin/ssh-keygen', '-q', '-t', 'ed25519', '-N', '',
                    '-C', 'stock-pj-utm-capture-v1', '-f', str(key)], check=True)
    os.chmod(key, 0o600)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.write_bytes(public.read_bytes())
    os.chmod(destination, 0o644)
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path,
                        default=ROOT/'config/marketspeed-utm-host-control-v1.json')
    args = parser.parse_args()
    print(prepare(args.config))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
