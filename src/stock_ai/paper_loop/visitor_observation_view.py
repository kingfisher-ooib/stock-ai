"""Read-only view of experimentally captured MARKETSPEED visitor observations.

This module deliberately provides a *display* dataset, not a research-quality
market dataset.  It verifies the per-run file hashes recorded by the capture
experiment, removes exact duplicate observations, and refuses to invent dates
between individual captures.
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


SYMBOLS = ("1475", "1306", "1321", "1346", "2558")
_HEADER = ["日付", "始値", "高値", "安値", "終値", "前日比", "出来高"]


class VisitorObservationError(ValueError):
    """Raised for an unsafe or malformed experimental observation."""


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _regular(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _decimal(value: str, field: str) -> Decimal:
    try:
        result = Decimal(value.replace(",", ""))
    except (AttributeError, InvalidOperation) as exc:
        raise VisitorObservationError(f"invalid {field}") from exc
    if not result.is_finite():
        raise VisitorObservationError(f"invalid {field}")
    return result


def _read_row(path: Path, trade_date: str) -> tuple[str, tuple[Decimal, Decimal, Decimal, Decimal, Decimal]]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as exc:
        raise VisitorObservationError("cannot read observation CSV") from exc
    expected_date = date.fromisoformat(trade_date).strftime("%Y/%m/%d")
    if len(rows) != 2 or rows[0] != _HEADER or len(rows[1]) != 7 or rows[1][0] != expected_date:
        raise VisitorObservationError("CSV contract is invalid")
    ohlcv = tuple(_decimal(value, "OHLCV") for value in (*rows[1][1:5], rows[1][6]))
    opening, high, low, close, volume = ohlcv
    if min(opening, high, low, close) <= 0 or not low <= min(opening, close) <= max(opening, close) <= high:
        raise VisitorObservationError("CSV price bounds are invalid")
    if volume < 0 or volume != volume.to_integral_value():
        raise VisitorObservationError("CSV volume is invalid")
    return trade_date, ohlcv


def _load_run(path: Path) -> list[dict[str, object]]:
    observation_path = path / "observation.json"
    if not _regular(observation_path):
        raise VisitorObservationError("observation is missing")
    try:
        observation = json.loads(observation_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VisitorObservationError("observation is invalid JSON") from exc
    trade_date = observation.get("trade_date")
    items = observation.get("symbols")
    if (
        not isinstance(trade_date, str)
        or not isinstance(items, list)
        or observation.get("all_captured") is not True
        or observation.get("qualified_for_real_data") is not False
        or observation.get("finality") != "UNVERIFIED"
        or observation.get("orders") != 0
        or [item.get("symbol") for item in items if isinstance(item, dict)] != list(SYMBOLS)
        or len(items) != len(SYMBOLS)
    ):
        raise VisitorObservationError("observation contract is invalid")
    date.fromisoformat(trade_date)
    rows: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            raise VisitorObservationError("symbol observation is invalid")
        symbol = item["symbol"]
        filename = item.get("file")
        if (
            item.get("status") != "CAPTURED"
            or item.get("output_method") != "accessibility_table_normalized_csv"
            or not isinstance(filename, str)
            or Path(filename).name != filename
        ):
            raise VisitorObservationError("symbol capture contract is invalid")
        source = path / filename
        if not _regular(source) or _digest(source) != item.get("sha256"):
            raise VisitorObservationError("CSV hash does not match observation")
        row_date, (opening, high, low, close, volume) = _read_row(source, trade_date)
        rows.append({
            "symbol": symbol,
            "date": row_date,
            "open": str(opening),
            "high": str(high),
            "low": str(low),
            "close": str(close),
            "volume": str(volume),
            "source_run": path.name,
        })
    return rows


def summarize_visitor_observations(root: Path | None, *, month: str = "2026-12") -> dict[str, object]:
    """Return only hash-matching, unverified experimental points for one month."""
    if root is None:
        return {"status": "NOT_CONFIGURED", "series": [], "qualified_for_real_data": False}
    if root.is_symlink() or not root.is_dir():
        return {"status": "NOT_AVAILABLE", "series": [], "qualified_for_real_data": False}
    points: dict[tuple[str, str], dict[str, object]] = {}
    run_count = 0
    rejected = 0
    for observation in sorted(root.rglob("observation.json")):
        run = observation.parent
        if run.is_symlink() or not run.is_dir():
            rejected += 1
            continue
        try:
            rows = _load_run(run)
        except VisitorObservationError:
            rejected += 1
            continue
        run_count += 1
        for row in rows:
            if not str(row["date"]).startswith(month + "-"):
                continue
            key = (str(row["symbol"]), str(row["date"]))
            comparable = {name: row[name] for name in ("open", "high", "low", "close", "volume")}
            existing = points.get(key)
            if existing is None:
                points[key] = {**row, "matching_observation_runs": [row["source_run"]]}
            elif {name: existing[name] for name in comparable} == comparable:
                existing["matching_observation_runs"].append(row["source_run"])
            else:
                # A conflict never becomes a price point.  A future importer
                # may investigate it, but the dashboard must fail closed here.
                points.pop(key, None)
                rejected += 1
    series = []
    for symbol in SYMBOLS:
        values = [point for (point_symbol, _), point in points.items() if point_symbol == symbol]
        values.sort(key=lambda value: str(value["date"]))
        series.append({"symbol": symbol, "points": values})
    visible = sum(len(item["points"]) for item in series)
    return {
        "status": "UNVERIFIED_EXPERIMENTAL" if visible else "NO_MONTHLY_OBSERVATIONS",
        "qualified_for_real_data": False,
        "finality": "UNVERIFIED",
        "month": month,
        "price_basis": "原株価",
        "frequency": "日々",
        "source_runs_verified": run_count,
        "rejected_runs_or_conflicts": rejected,
        "point_count": visible,
        "series": series,
    }
