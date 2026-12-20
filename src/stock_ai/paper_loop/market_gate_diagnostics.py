"""Read-only summary of an existing fail-closed market research preflight."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .contracts import ContractValidationError, parse_strict_json_object, sha256_hex


class MarketGateDiagnosticError(ValueError):
    """Raised when a preflight cannot safely be represented as blocked evidence."""


_SYMBOLS = ("1475", "1306", "1321", "1346", "2558")


def summarize_blocked_market_preflight(path: str | Path) -> dict[str, object]:
    target = Path(path)
    if target.is_symlink() or not target.is_file():
        raise MarketGateDiagnosticError("preflight must be a regular JSON file")
    try:
        raw = target.read_bytes()
        document = parse_strict_json_object(raw)
    except (OSError, ContractValidationError) as exc:
        raise MarketGateDiagnosticError(f"invalid preflight JSON: {exc}") from exc
    if (document.get("qualified_for_real_data") is not False or document.get("authorized_runs") != 0
            or document.get("pnl_runs") != 0):
        raise MarketGateDiagnosticError("diagnostic accepts only a fail-closed preflight")
    findings = document.get("diagnostic_findings")
    if not isinstance(findings, list):
        raise MarketGateDiagnosticError("preflight diagnostic_findings must be a list")
    grouped: dict[str, list[dict[str, object]]] = defaultdict(list)
    for finding in findings:
        if not isinstance(finding, dict) or set(finding) - {"assumption_id", "category", "evidence_ids", "reason_code", "status", "symbol"}:
            raise MarketGateDiagnosticError("preflight finding schema is unsupported")
        symbol, category, reason, status = (finding.get(key) for key in ("symbol", "category", "reason_code", "status"))
        evidence = finding.get("evidence_ids")
        if symbol not in _SYMBOLS or not all(isinstance(value, str) and value for value in (category, reason)):
            raise MarketGateDiagnosticError("preflight finding identity is invalid")
        if status != "BLOCKED" or not isinstance(evidence, list) or any(not isinstance(item, str) for item in evidence):
            raise MarketGateDiagnosticError("preflight finding is not a blocked evidence record")
        grouped[symbol].append({"category": category, "reason_code": reason, "evidence_ids": list(evidence)})
    return {
        "schema": "stock-ai-after-close-market-gate-diagnostic-1",
        "status": "BLOCKED",
        "preflight_sha256": sha256_hex(raw),
        "preflight_status": document.get("status"),
        "qualified_for_real_data": False,
        "authorized_runs": 0,
        "pnl_runs": 0,
        "symbols": [
            {"symbol": symbol, "blockers": sorted(grouped[symbol], key=lambda item: str(item["category"]))}
            for symbol in _SYMBOLS
        ],
    }
