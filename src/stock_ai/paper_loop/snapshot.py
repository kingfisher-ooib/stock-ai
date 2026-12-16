"""Bind MARKETSPEED capture bytes without promoting them to market-quality data."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from stock_ai.data.marketspeed_capture import validate_csv_ohlcv

from .contracts import parse_strict_json_object


class SnapshotBindingError(ValueError):
    """Raised when a capture manifest or its original CSV bytes disagree."""


_SYMBOLS = ("1475", "1306", "1321", "1346", "2558")


@dataclass(frozen=True)
class BoundDailyBar:
    symbol: str
    trade_date: str
    open_yen: Decimal
    high_yen: Decimal
    low_yen: Decimal
    close_yen: Decimal
    volume: int
    raw_sha256: str


@dataclass(frozen=True)
class BoundMarketSnapshot:
    source_manifest_sha256: str
    trade_date: str
    bars: tuple[BoundDailyBar, ...]
    quality_status: str
    blockers: tuple[str, ...]

    @property
    def qualified_for_market_observation(self) -> bool:
        return False


def _inside(root: Path, relative: object) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise SnapshotBindingError("capture file path must be safe and relative")
    path = root / relative
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        raise SnapshotBindingError("capture file must be a regular file inside source directory")
    return path


def _bar(symbol: str, trade_date: str, raw: bytes, expected_sha256: object) -> BoundDailyBar:
    actual = hashlib.sha256(raw).hexdigest()
    if not isinstance(expected_sha256, str) or actual != expected_sha256:
        raise SnapshotBindingError("capture CSV SHA-256 mismatch")
    validation = validate_csv_ohlcv(raw, trade_date)
    if validation["valid"] is not True or not isinstance(validation["observed"], dict):
        raise SnapshotBindingError("capture CSV does not contain one valid target-day OHLCV row")
    row = validation["observed"]
    try:
        open_yen, high_yen, low_yen, close_yen = (
            Decimal(str(row[key]).replace(",", "")) for key in ("始値", "高値", "安値", "終値")
        )
        volume = int(str(row["出来高"]).replace(",", ""))
    except (InvalidOperation, TypeError, ValueError, KeyError) as exc:
        raise SnapshotBindingError("capture CSV target row is not exact OHLCV") from exc
    return BoundDailyBar(symbol, trade_date, open_yen, high_yen, low_yen, close_yen, volume, actual)


def bind_marketspeed_capture(source_directory: str | Path) -> BoundMarketSnapshot:
    """Verify original bytes, then return a deliberately market-blocked snapshot."""
    root = Path(source_directory)
    if root.is_symlink() or not root.is_dir():
        raise SnapshotBindingError("capture source directory must be a regular directory")
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise SnapshotBindingError("capture manifest must be a regular file")
    raw_manifest = manifest_path.read_bytes()
    try:
        manifest = parse_strict_json_object(raw_manifest)
    except Exception as exc:
        raise SnapshotBindingError("capture manifest is not strict JSON") from exc
    if (
        manifest.get("schema") != "stock-ai-marketspeed-forward-capture-manifest-1"
        or manifest.get("bar_frequency") != "日々"
        or manifest.get("price_basis") != "原株価"
        or manifest.get("qualified_for_real_data") is not False
        or manifest.get("orders_sent") != 0
        or manifest.get("demo_orders_sent") != 0
        or manifest.get("fund_transfers") != 0
    ):
        raise SnapshotBindingError("capture manifest violates fixed non-ordering contract")
    trade_date = manifest.get("trade_date")
    rows = manifest.get("symbols")
    if not isinstance(trade_date, str) or not isinstance(rows, list) or len(rows) != len(_SYMBOLS):
        raise SnapshotBindingError("capture manifest has invalid trade date or symbol rows")
    by_symbol: dict[str, object] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("symbol"), str) or row["symbol"] in by_symbol:
            raise SnapshotBindingError("capture manifest has duplicate or invalid symbol rows")
        by_symbol[row["symbol"]] = row
    if set(by_symbol) != set(_SYMBOLS):
        raise SnapshotBindingError("capture manifest symbols differ from fixed research universe")
    bars: list[BoundDailyBar] = []
    for symbol in _SYMBOLS:
        row = by_symbol[symbol]
        if not isinstance(row, dict) or row.get("status") != "CAPTURED" or row.get("trade_date_present") is not True:
            raise SnapshotBindingError("capture manifest does not certify target-day CSV presence")
        file_record = row.get("file")
        if not isinstance(file_record, dict):
            raise SnapshotBindingError("capture manifest has no file record")
        source = _inside(root, file_record.get("path"))
        raw = source.read_bytes()
        if file_record.get("bytes") != len(raw):
            raise SnapshotBindingError("capture CSV byte count mismatch")
        bars.append(_bar(symbol, trade_date, raw, file_record.get("sha256")))
    return BoundMarketSnapshot(
        source_manifest_sha256=hashlib.sha256(raw_manifest).hexdigest(),
        trade_date=trade_date,
        bars=tuple(bars),
        quality_status="BLOCKED_CAPTURE_NOT_QUALITY_EVIDENCE",
        blockers=(
            "CAPTURE_MANIFEST_QUALIFIED_FOR_REAL_DATA_FALSE",
            "MARKET_READINESS_PASS_MANIFEST_MISSING",
        ),
    )
