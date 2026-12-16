"""Immutable registration of the source bytes used by a paper-loop run."""

from __future__ import annotations

import os
import platform
import secrets
import sys
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .contracts import canonical_json_bytes, parse_strict_json_object, sha256_hex


class ExperimentRegistrationError(ValueError):
    """Raised when a registered source identity is unsafe or has changed."""


_REQUIRED_RELATIVE_PATHS = (
    "config/after-close-paper-v1.json",
    "docs/multi-etf/after-close-paper-trading-research-loop-usdm-2026-12-15-v2.csv",
    "docs/multi-etf/after-close-paper-trading-research-loop-design-2026-12-15-v1.md",
    "src/stock_ai/paper_loop/contracts.py",
    "src/stock_ai/paper_loop/policy.py",
    "src/stock_ai/paper_loop/selection.py",
    "src/stock_ai/paper_loop/portfolio.py",
    "src/stock_ai/paper_loop/orchestrator.py",
    "src/stock_ai/paper_loop/rehearsal.py",
)


@dataclass(frozen=True)
class RegisteredExperiment:
    manifest_sha256: str
    path: Path


def _safe_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or relative.startswith("/") or ".." in Path(relative).parts:
        raise ExperimentRegistrationError("manifest path must be safe and relative")
    path = root / relative
    if path.is_symlink() or not path.is_file() or path.resolve().parent != (root / relative).resolve().parent:
        raise ExperimentRegistrationError(f"manifest source must be a regular file: {relative}")
    return path


def build_source_manifest(repository_root: str | Path) -> dict[str, object]:
    """Hash exact source bytes; no Git state or mutable 'latest' pointer is trusted."""
    root = Path(repository_root).resolve()
    if root.is_symlink() or not root.is_dir():
        raise ExperimentRegistrationError("repository root must be a regular directory")
    artifacts = []
    for relative in _REQUIRED_RELATIVE_PATHS:
        path = _safe_file(root, relative)
        artifacts.append({"path": relative, "sha256": sha256_hex(path.read_bytes())})
    runtime = Path(sys.executable).resolve()
    if not runtime.is_file():
        raise ExperimentRegistrationError("Python executable must be a regular file")
    dependencies = []
    for name in ("pydantic", "numpy"):
        try:
            installed: str | None = version(name)
        except PackageNotFoundError:
            installed = None
        dependencies.append({"name": name, "installed_version": installed})
    return {
        "schema": "stock-ai-after-close-source-manifest-1",
        "experiment_id": "after-close-paper-v1",
        "artifacts": artifacts,
        "python": {
            "executable": str(runtime),
            "executable_sha256": sha256_hex(runtime.read_bytes()),
            "version": sys.version,
            "platform": platform.platform(),
        },
        "direct_runtime_dependencies": dependencies,
    }


def source_manifest_sha256(manifest: dict[str, object]) -> str:
    if not isinstance(manifest, dict) or manifest.get("schema") != "stock-ai-after-close-source-manifest-1":
        raise ExperimentRegistrationError("invalid source manifest schema")
    return sha256_hex(canonical_json_bytes(manifest))


def _publish_no_replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise ExperimentRegistrationError("registry directory must not be a symlink")
    temporary = path.parent / f".tmp-{secrets.token_hex(16)}.json"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path, follow_symlinks=False)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if temporary.exists():
            temporary.unlink()
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)


def register_source_manifest(evidence_root: str | Path, manifest: dict[str, object]) -> RegisteredExperiment:
    """Store a source identity once; retry is accepted only byte-for-byte."""
    root = Path(evidence_root)
    if root.is_symlink():
        raise ExperimentRegistrationError("evidence root must not be a symlink")
    digest = source_manifest_sha256(manifest)
    path = root / "registry" / f"after-close-paper-v1-{digest[:16]}.json"
    data = canonical_json_bytes(manifest)
    try:
        _publish_no_replace(path, data)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != data:
            raise ExperimentRegistrationError("registered manifest path conflicts with different evidence") from None
    return RegisteredExperiment(digest, path)
