"""The real-data audit CLI must not create future-dated evidence."""
from pathlib import Path
import subprocess
import sys


def test_future_audit_boundary_is_rejected_before_output(tmp_path):
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / 'audit.json'
    result = subprocess.run(
        [sys.executable, str(root / 'scripts/audit_jquants_range.py'),
         '--directory', str(tmp_path / 'missing-source'),
         '--calendar', str(tmp_path / 'missing-calendar'),
         '--output', str(output), '--manifest-sha256', '0' * 64,
         '--calendar-sha256', '0' * 64, '--as-of', '2999-01-01T00:00:00Z'],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert 'audit as-of cannot be in the future' in result.stderr
    assert not output.exists()
