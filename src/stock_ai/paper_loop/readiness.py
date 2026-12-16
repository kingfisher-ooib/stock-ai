"""Fail-closed mode separation for after-close paper-loop inputs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import RunMode, canonical_json_bytes, sha256_hex


class ReadinessError(ValueError):
    """Raised when no certified input contract permits a run."""


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MARKET_CATEGORIES = frozenset(
    {
        "ohlcv_calendar", "trading_halt", "lot_history", "tick_and_price_limit",
        "corporate_actions", "distributions", "execution_cost", "model_fill_assumption",
        "period_classification",
    }
)


def _required_id(name: str, value: Any) -> str:
    if type(value) is not str or not value.strip():
        raise ReadinessError(f"{name} must be a nonempty string")
    return value


def _required_sha(name: str, value: Any) -> str:
    if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
        raise ReadinessError(f"{name} must be lowercase SHA-256 hex")
    return value


@dataclass(frozen=True)
class SyntheticSource:
    source_id: str
    sha256: str
    synthetic: bool

    def __post_init__(self) -> None:
        _required_id("source_id", self.source_id)
        _required_sha("source sha256", self.sha256)
        if self.synthetic is not True:
            raise ReadinessError("every synthetic rehearsal source must declare synthetic=true")


@dataclass(frozen=True)
class SyntheticReadiness:
    fixture_id: str
    fixture_sha256: str
    sources: tuple[SyntheticSource, ...]
    schema: str = "stock-ai-after-close-synthetic-readiness-1"

    def __post_init__(self) -> None:
        if self.schema != "stock-ai-after-close-synthetic-readiness-1":
            raise ReadinessError("invalid synthetic readiness schema")
        _required_id("fixture_id", self.fixture_id)
        _required_sha("fixture_sha256", self.fixture_sha256)
        if not isinstance(self.sources, tuple) or not self.sources:
            raise ReadinessError("synthetic readiness requires a nonempty source tuple")
        if not all(isinstance(source, SyntheticSource) for source in self.sources):
            raise ReadinessError("sources must contain SyntheticSource only")
        source_ids = [source.source_id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ReadinessError("synthetic source IDs must be unique")

    @property
    def qualified_for_market_observation(self) -> bool:
        return False

    def document(self) -> Mapping[str, object]:
        return MappingProxyType(
            {
                "schema": self.schema,
                "fixture_id": self.fixture_id,
                "fixture_sha256": self.fixture_sha256,
                "sources": tuple(
                    MappingProxyType(
                        {
                            "source_id": source.source_id,
                            "sha256": source.sha256,
                            "synthetic": True,
                        }
                    )
                    for source in sorted(self.sources, key=lambda item: item.source_id)
                ),
                "qualified_for_market_observation": False,
            }
        )

    @property
    def readiness_sha256(self) -> str:
        document = self.document()
        normal = {
            **document,
            "sources": [dict(source) for source in document["sources"]],  # type: ignore[arg-type]
        }
        return sha256_hex(canonical_json_bytes(normal))


def require_run_readiness(
    mode: RunMode,
    readiness: SyntheticReadiness,
) -> SyntheticReadiness:
    """Permit only validated synthetic runs until a future PASS manifest exists."""
    if not isinstance(mode, RunMode):
        raise ReadinessError("mode must be a RunMode")
    if not isinstance(readiness, SyntheticReadiness):
        raise ReadinessError("synthetic readiness contract is required")
    if mode is RunMode.SYNTHETIC_REHEARSAL:
        return readiness
    raise ReadinessError(
        "MARKET_OBSERVATION is blocked: no stock-ai-after-close-readiness-1 PASS manifest is implemented"
    )


def _utc(value: object, name: str) -> datetime:
    if type(value) is not str or not value.endswith("Z"):
        raise ReadinessError(f"{name} must be UTC RFC3339 ending in Z")
    try:
        parsed = datetime.fromisoformat(value.removesuffix("Z") + "+00:00")
    except ValueError as exc:
        raise ReadinessError(f"{name} must be UTC RFC3339 ending in Z") from exc
    if parsed.tzinfo != timezone.utc:
        raise ReadinessError(f"{name} must be UTC RFC3339 ending in Z")
    return parsed


@dataclass(frozen=True)
class MarketEvidence:
    category: str
    status: str
    evidence_id: str
    evidence_sha256: str
    known_at: str

    def __post_init__(self) -> None:
        if self.category not in _MARKET_CATEGORIES:
            raise ReadinessError("unknown market evidence category")
        if self.status != "PASS":
            raise ReadinessError("market evidence status must be PASS")
        _required_id("evidence_id", self.evidence_id)
        _required_sha("evidence_sha256", self.evidence_sha256)
        _utc(self.known_at, "known_at")


@dataclass(frozen=True)
class MarketReadiness:
    symbol: str
    trade_date: str
    policy_sha256: str
    decision_at: str
    evidence: tuple[MarketEvidence, ...]
    schema: str = "stock-ai-after-close-readiness-1"

    def __post_init__(self) -> None:
        if self.schema != "stock-ai-after-close-readiness-1":
            raise ReadinessError("invalid market readiness schema")
        if self.symbol not in {"1475", "1306", "1321", "1346", "2558"}:
            raise ReadinessError("market readiness symbol is outside fixed universe")
        if type(self.trade_date) is not str or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", self.trade_date):
            raise ReadinessError("trade_date must be ISO date")
        _required_sha("policy_sha256", self.policy_sha256)
        decision = _utc(self.decision_at, "decision_at")
        if not isinstance(self.evidence, tuple) or len(self.evidence) != len(_MARKET_CATEGORIES):
            raise ReadinessError("market readiness needs every evidence category exactly once")
        categories = [item.category for item in self.evidence]
        if set(categories) != _MARKET_CATEGORIES or len(categories) != len(set(categories)):
            raise ReadinessError("market readiness evidence categories must be complete and unique")
        if any(_utc(item.known_at, "known_at") > decision for item in self.evidence):
            raise ReadinessError("market evidence became known after decision time")


def require_market_readiness(
    readiness: MarketReadiness, *, symbol: str, trade_date: str, policy_sha256: str
) -> MarketReadiness:
    """The only future admission path for market observation; no bool bypass exists."""
    if not isinstance(readiness, MarketReadiness):
        raise ReadinessError("stock-ai-after-close-readiness-1 manifest is required")
    if (readiness.symbol, readiness.trade_date, readiness.policy_sha256) != (symbol, trade_date, policy_sha256):
        raise ReadinessError("market readiness identity does not match requested observation")
    return readiness
