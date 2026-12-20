#!/usr/bin/env python3
"""Submit allow-listed MARKETSPEED capture requests to the UTM guest.

This script never handles a broker credential and cannot issue an order.  The
SSH key is restricted on the guest to a single request-writing command; the
guest GUI LaunchAgent performs the later UI work in its own logged-in session.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATE = re.compile(r"^20\d{2}-\d{2}-\d{2}$")


def load_config(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != "stock-ai-marketspeed-utm-host-control-1":
        raise ValueError("HOST_CONTROL_SCHEMA_INVALID")
    if value.get("orders_allowed") is not False:
        raise ValueError("ORDERS_MUST_BE_DISABLED")
    return value


def endpoint(config: dict) -> dict:
    bridge = Path(config["bridge_root"])
    path = bridge / config["guest_endpoint_file"]
    value = json.loads(path.read_text(encoding="utf-8"))
    required = ("schema", "host", "port", "user", "public_key_fingerprint")
    if any(not value.get(key) for key in required):
        raise ValueError("GUEST_ENDPOINT_INCOMPLETE")
    if value["schema"] != "stock-ai-utm-guest-endpoint-1":
        raise ValueError("GUEST_ENDPOINT_SCHEMA_INVALID")
    if not isinstance(value["port"], int) or not 1 <= value["port"] <= 65535:
        raise ValueError("GUEST_ENDPOINT_PORT_INVALID")
    return value


def require_ready_agent(config: dict) -> None:
    """Fail closed before scheduling GUI work without an AX-ready guest."""
    bridge = Path(config["bridge_root"])
    relative = config.get("agent_health_file")
    if not isinstance(relative, str) or not relative:
        raise ValueError("AGENT_HEALTH_PATH_MISSING")
    path = bridge / relative
    if not path.is_file():
        raise ValueError("AGENT_HEALTH_MISSING")
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != "stock-ai-utm-agent-health-1":
        raise ValueError("AGENT_HEALTH_SCHEMA_INVALID")
    if value.get("orders") != 0 or value.get("qualified_for_real_data") is not False:
        raise ValueError("AGENT_HEALTH_SAFETY_INVALID")
    if value.get("status") != "ACCESSIBILITY_READY":
        raise ValueError(f"GUEST_AGENT_NOT_READY_{value.get('status', 'UNKNOWN')}")


def ssh_command(config: dict, guest: dict, trade_date: str) -> list[str]:
    if not DATE.fullmatch(trade_date):
        raise ValueError("TRADE_DATE_INVALID")
    key = Path(config["host_key_path"])
    if not key.is_file():
        raise FileNotFoundError("HOST_SSH_PRIVATE_KEY_NOT_FOUND")
    return [
        "/usr/bin/ssh", "-i", str(key),
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "ChallengeResponseAuthentication=no",
        "-o", "StrictHostKeyChecking=yes",
        "-o", f"UserKnownHostsFile={config['host_known_hosts_path']}",
        "-p", str(guest["port"]),
        f"{guest['user']}@{guest['host']}",
        config["guest_command"], "capture", "--date", trade_date,
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path,
                        default=ROOT / "config/marketspeed-utm-host-control-v1.json")
    parser.add_argument("--date", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    command = ssh_command(config, endpoint(config), args.date)
    if args.dry_run:
        print(json.dumps({"command": command, "orders": 0,
                          "qualified_for_real_data": False}, ensure_ascii=False))
        return 0
    require_ready_agent(config)
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=__import__("sys").stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
