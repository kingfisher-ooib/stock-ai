"""Read-only verification for saved after-close acceptance records."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .contracts import ContractValidationError, canonical_json_bytes, parse_strict_json_object, sha256_hex


_HEX64 = set("0123456789abcdef")


class AcceptanceRecordError(ValueError):
    """Raised when a stored acceptance record is structurally unsafe."""


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX64


def verify_acceptance_record(path: str | Path, *, repository_root: str | Path) -> dict[str, object]:
    """Verify one record without running tests or changing evidence."""
    record_path = Path(path)
    supplied_root = Path(repository_root)
    if record_path.is_symlink() or not record_path.is_file():
        raise AcceptanceRecordError("acceptance record must be a regular file")
    if supplied_root.is_symlink() or not supplied_root.is_dir():
        raise AcceptanceRecordError("repository root must be a regular directory")
    root = supplied_root.resolve()
    try:
        document: dict[str, Any] = parse_strict_json_object(record_path.read_bytes())
    except (OSError, ContractValidationError) as exc:
        raise AcceptanceRecordError(f"acceptance record is invalid JSON: {exc}") from exc
    if document.get("schema") != "stock-ai-after-close-acceptance-1" or document.get("status") != "PASS":
        raise AcceptanceRecordError("acceptance record schema or status is invalid")
    manifest = document.get("source_manifest")
    required = {"schema", "files", "python", "source_manifest_sha256"}
    if not isinstance(manifest, dict) or set(manifest) != required:
        raise AcceptanceRecordError("acceptance source manifest is invalid")
    if manifest.get("schema") != "stock-ai-after-close-acceptance-source-manifest-1":
        raise AcceptanceRecordError("acceptance source manifest schema is invalid")
    files, stored_hash = manifest.get("files"), manifest.get("source_manifest_sha256")
    if not isinstance(files, dict) or not files or not _is_sha256(stored_hash):
        raise AcceptanceRecordError("acceptance source manifest files or hash is invalid")
    unsigned = {key: value for key, value in manifest.items() if key != "source_manifest_sha256"}
    if sha256_hex(canonical_json_bytes(unsigned)) != stored_hash:
        raise AcceptanceRecordError("acceptance source manifest hash mismatch")
    audit, checks = document.get("audit"), document.get("checks")
    if not isinstance(audit, dict) or audit.get("orders_sent") != 0 or audit.get("broker_adapter_calls") != 0:
        raise AcceptanceRecordError("acceptance record has nonzero prohibited-operation counter")
    if not isinstance(checks, dict) or any(not isinstance(value, dict) or value.get("returncode") != 0 for value in checks.values()):
        raise AcceptanceRecordError("acceptance record has failed or invalid checks")
    stale: list[str] = []
    for relative, expected_hash in sorted(files.items()):
        if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise AcceptanceRecordError("acceptance source path is unsafe")
        if not _is_sha256(expected_hash):
            raise AcceptanceRecordError("acceptance source file hash is invalid")
        candidate = root / relative
        resolved = candidate.resolve()
        if root not in (resolved, *resolved.parents) or candidate.is_symlink() or not candidate.is_file() or _digest(candidate) != expected_hash:
            stale.append(relative)
    return {
        "schema": "stock-ai-after-close-acceptance-record-verification-1",
        "status": "STALE" if stale else "VERIFIED",
        "record": str(record_path.resolve()),
        "source_manifest_sha256": stored_hash,
        "stale_files": stale,
        "orders_sent": 0,
        "broker_adapter_calls": 0,
    }


def latest_acceptance_record(directory: str | Path, *, repository_root: str | Path) -> dict[str, object]:
    """Verify the lexically newest append-only record; never follow symlinks."""
    root = Path(directory)
    if not root.exists():
        return {"status": "NO_ACCEPTANCE_RECORD", "orders_sent": 0, "broker_adapter_calls": 0}
    if root.is_symlink() or not root.is_dir():
        raise AcceptanceRecordError("acceptance directory must be a regular directory")
    records = sorted(path for path in root.iterdir() if path.suffix == ".json")
    if not records:
        return {"status": "NO_ACCEPTANCE_RECORD", "orders_sent": 0, "broker_adapter_calls": 0}
    return verify_acceptance_record(records[-1], repository_root=repository_root)
