#!/usr/bin/env python3
"""Read-only status for the synthetic rehearsal LaunchAgent."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path


LABEL = "com.yuki.stock-pj.after-close-paper-rehearsal"
ROOT = Path(__file__).resolve().parents[1]


def _field(output: str, name: str) -> str | None:
    match = re.search(rf"^\s*{re.escape(name)}\s*=\s*(.+)$", output, re.MULTILINE)
    return match.group(1).strip() if match else None


def main() -> int:
    uid = os.getuid()
    command = ["/bin/launchctl", "print", f"gui/{uid}/{LABEL}"]
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    logs = {
        "stdout": str(ROOT / "data/automation/after-close-paper-rehearsal.out.log"),
        "stderr": str(ROOT / "data/automation/after-close-paper-rehearsal.err.log"),
    }
    output = completed.stdout if completed.returncode == 0 else completed.stderr
    print(json.dumps({"schema": "stock-ai-after-close-schedule-status-1", "label": LABEL,
                      "registered": completed.returncode == 0, "launchctl_returncode": completed.returncode,
                      "state": _field(output, "state"), "runs": _field(output, "runs"),
                      "last_exit_code": _field(output, "last exit code"),
                      "logs": logs, "market_data_used": False, "orders_sent": 0,
                      "broker_adapter_calls": 0}, ensure_ascii=False))
    return 0 if completed.returncode == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
