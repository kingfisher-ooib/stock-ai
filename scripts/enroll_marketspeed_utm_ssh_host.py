#!/usr/bin/env python3
"""Enroll the UTM guest SSH host key only after an out-of-band fingerprint check.

This intentionally does not accept a previously unseen key automatically.  The
expected fingerprint must be read from the guest console, where it is obtained
with ``ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub``.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHA256 = re.compile(r"^SHA256:[A-Za-z0-9+/]+={0,2}$")


def load_endpoint(config_path: Path) -> tuple[dict, dict]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("schema") != "stock-ai-marketspeed-utm-host-control-1":
        raise ValueError("HOST_CONTROL_SCHEMA_INVALID")
    endpoint_path = Path(config["bridge_root"]) / config["guest_endpoint_file"]
    endpoint = json.loads(endpoint_path.read_text(encoding="utf-8"))
    if endpoint.get("schema") != "stock-ai-utm-guest-endpoint-1":
        raise ValueError("GUEST_ENDPOINT_SCHEMA_INVALID")
    if not endpoint.get("host") or endpoint.get("port") != 22:
        raise ValueError("GUEST_ENDPOINT_INCOMPLETE")
    return config, endpoint


def scan_and_verify(host: str, port: int, expected: str) -> bytes:
    if not SHA256.fullmatch(expected):
        raise ValueError("EXPECTED_FINGERPRINT_INVALID")
    result = subprocess.run(
        ["/usr/bin/ssh-keyscan", "-T", "5", "-t", "ed25519", "-p", str(port), host],
        text=False, capture_output=True, check=False,
    )
    if result.returncode != 0 or not result.stdout:
        raise RuntimeError("SSH_HOST_KEYSCAN_FAILED")
    with tempfile.NamedTemporaryFile() as key_file:
        key_file.write(result.stdout)
        key_file.flush()
        fingerprint = subprocess.run(
            ["/usr/bin/ssh-keygen", "-lf", key_file.name],
            text=True, capture_output=True, check=False,
        )
    if fingerprint.returncode != 0:
        raise RuntimeError("SSH_HOST_FINGERPRINT_FAILED")
    observed = next((part for part in fingerprint.stdout.split() if part.startswith("SHA256:")), "")
    if observed != expected:
        raise ValueError("SSH_HOST_FINGERPRINT_MISMATCH")
    return result.stdout


def enroll(config: dict, endpoint: dict, expected: str) -> Path:
    scanned = scan_and_verify(endpoint["host"], endpoint["port"], expected)
    known_hosts = Path(config["host_known_hosts_path"])
    known_hosts.parent.mkdir(parents=True, exist_ok=True)
    known_hosts.write_bytes(scanned)
    known_hosts.chmod(0o600)
    return known_hosts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path,
                        default=ROOT / "config/marketspeed-utm-host-control-v1.json")
    parser.add_argument("--expected-fingerprint", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config, endpoint = load_endpoint(args.config)
    if args.dry_run:
        print(json.dumps({"host": endpoint["host"], "port": endpoint["port"],
                          "expected_fingerprint": args.expected_fingerprint}, ensure_ascii=False))
        return 0
    path = enroll(config, endpoint, args.expected_fingerprint)
    print(json.dumps({"known_hosts": str(path), "orders": 0,
                      "qualified_for_real_data": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
