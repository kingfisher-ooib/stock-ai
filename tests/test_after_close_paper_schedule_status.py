from __future__ import annotations

import importlib.util
from pathlib import Path


def test_schedule_status_extracts_compact_launchd_fields():
    path = Path(__file__).resolve().parents[1] / "scripts/status_after_close_paper_schedule.py"
    spec = importlib.util.spec_from_file_location("after_close_schedule_status", path)
    module = importlib.util.module_from_spec(spec); assert spec.loader is not None; spec.loader.exec_module(module)
    output = "\n\tstate = not running\n\truns = 4\n\tlast exit code = 0\n"
    assert module._field(output, "state") == "not running"
    assert module._field(output, "runs") == "4"
    assert module._field(output, "last exit code") == "0"
