from decimal import Decimal

import pytest

from stock_ai.paper_loop.ledger import EventLedger
from stock_ai.paper_loop.orchestrator import (
    OrchestrationError,
    plan_synthetic_day,
    publish_synthetic_plan,
)
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.policy import load_policy_config
from stock_ai.paper_loop.portfolio import EntryTerms
from stock_ai.paper_loop.readiness import SyntheticReadiness, SyntheticSource
from stock_ai.paper_loop.selection import ConfirmedBar, SymbolHistory


POLICY = load_policy_config("config/after-close-paper-v1.json")
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


def _readiness() -> SyntheticReadiness:
    return SyntheticReadiness(
        fixture_id="fixture-1", fixture_sha256=SHA_A,
        sources=(SyntheticSource("bars", SHA_B, True),),
    )


def _history(symbol: str = "1475", volume: int = 300) -> SymbolHistory:
    bars = []
    for index in range(61):
        close = Decimal(100 + index)
        bars.append(ConfirmedBar(close + 1, close - 1, close, 100))
    bars[-1] = ConfirmedBar(Decimal("201"), Decimal("199"), Decimal("200"), volume)
    return SymbolHistory(symbol, tuple(bars), True, True)


def _terms(symbol: str = "1475") -> EntryTerms:
    return EntryTerms(symbol, Decimal("200"), Decimal("2"), 10, "basis-1", True)


def test_plan_creates_deterministic_frozen_order_intent() -> None:
    kwargs = dict(
        trade_date="2026-12-15", readiness=_readiness(), histories=[_history()],
        entry_terms_by_symbol={"1475": _terms()}, policy=POLICY,
        policy_sha256=SHA_A, source_manifest_sha256=SHA_B,
        available_cash_yen=Decimal("100000"), open_positions=0, pending_open_count=0,
    )
    first = plan_synthetic_day(**kwargs)
    second = plan_synthetic_day(**kwargs)

    assert first.plan_sha256 == second.plan_sha256
    assert len(first.decisions) == 1
    decision = first.decisions[0]
    assert decision.event_type == "ORDER_INTENT"
    assert decision.payload["synthetic"] is True
    assert decision.payload["quantity"] == 20
    assert decision.payload["buy_limit_yen"] == "202.00"
    assert decision.payload["policy_sha256"] == SHA_A
    assert decision.payload["source_manifest_sha256"] == SHA_B


def test_no_candidates_creates_no_trade_event() -> None:
    history = _history(volume=149)
    plan = plan_synthetic_day(
        trade_date="2026-12-15", readiness=_readiness(), histories=[history],
        entry_terms_by_symbol={}, policy=POLICY, available_cash_yen=Decimal("100000"),
        policy_sha256=SHA_A, source_manifest_sha256=SHA_B, open_positions=0, pending_open_count=0,
    )
    assert plan.selection == ()
    assert plan.decisions[0].event_type == "NO_TRADE"


def test_order_intent_reserves_cash_in_fixed_candidate_order() -> None:
    plan = plan_synthetic_day(
        trade_date="2026-12-15", readiness=_readiness(),
        histories=[_history("1306"), _history("1475")],
        entry_terms_by_symbol={"1475": _terms("1475"), "1306": _terms("1306")},
        policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B, available_cash_yen=Decimal("100000"), open_positions=1,
        pending_open_count=0,
    )
    assert [item.subject_id for item in plan.decisions] == ["1475", "1306"]


def test_selected_symbol_without_matching_terms_fails_closed() -> None:
    with pytest.raises(OrchestrationError, match="matching certified entry terms"):
        plan_synthetic_day(
            trade_date="2026-12-15", readiness=_readiness(), histories=[_history()],
            entry_terms_by_symbol={}, policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B, available_cash_yen=Decimal("100000"),
            open_positions=0, pending_open_count=0,
        )


def test_capacity_zero_becomes_no_trade_without_terms() -> None:
    plan = plan_synthetic_day(
        trade_date="2026-12-15", readiness=_readiness(), histories=[_history()],
        entry_terms_by_symbol={}, policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B, available_cash_yen=Decimal("100000"),
        open_positions=3, pending_open_count=0,
    )
    assert plan.decisions[0].event_type == "NO_TRADE"


def test_cancelled_size_has_chain_required_hashes_and_publishes(tmp_path) -> None:
    plan = plan_synthetic_day(
        trade_date="2026-12-15", readiness=_readiness(), histories=[_history()],
        entry_terms_by_symbol={"1475": _terms()}, policy=POLICY,
        policy_sha256=SHA_A, source_manifest_sha256=SHA_B,
        available_cash_yen=Decimal("0"), open_positions=0, pending_open_count=0,
    )
    assert plan.decisions[0].event_type == "CANCELLED_SIZE"
    assert plan.decisions[0].payload["policy_sha256"] == SHA_A
    ledger = EventLedger(tmp_path / "ledger", experiment_id="after-close-paper-v1", mode=RunMode.SYNTHETIC_REHEARSAL)
    published = publish_synthetic_plan(plan, ledger=ledger, recorded_at="2026-12-15T07:05:00Z", run_id="run-1")
    assert published.events[0].event_type == "CANCELLED_SIZE"


@pytest.mark.parametrize("trade_date", ["", "2026-1-1", 20261215])
def test_invalid_trade_date_fails_closed(trade_date: object) -> None:
    with pytest.raises(OrchestrationError, match="trade_date"):
        plan_synthetic_day(
            trade_date=trade_date, readiness=_readiness(), histories=[], entry_terms_by_symbol={},
            policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B, available_cash_yen=Decimal("100000"), open_positions=0,
            pending_open_count=0,
        )  # type: ignore[arg-type]


@pytest.mark.parametrize("field", ["policy_sha256", "source_manifest_sha256"])
def test_policy_and_source_manifest_sha_are_required(field: str) -> None:
    kwargs = dict(
        trade_date="2026-12-15", readiness=_readiness(), histories=[], entry_terms_by_symbol={},
        policy=POLICY, policy_sha256=SHA_A, source_manifest_sha256=SHA_B,
        available_cash_yen=Decimal("100000"), open_positions=0, pending_open_count=0,
    )
    kwargs[field] = "invalid"
    with pytest.raises(OrchestrationError, match=field):
        plan_synthetic_day(**kwargs)  # type: ignore[arg-type]


def test_publish_is_chain_linked_and_idempotent(tmp_path) -> None:
    plan = plan_synthetic_day(
        trade_date="2026-12-15", readiness=_readiness(), histories=[_history()],
        entry_terms_by_symbol={"1475": _terms()}, policy=POLICY,
        policy_sha256=SHA_A, source_manifest_sha256=SHA_B,
        available_cash_yen=Decimal("100000"), open_positions=0, pending_open_count=0,
    )
    ledger = EventLedger(
        tmp_path / "ledger",
        experiment_id="after-close-paper-v1",
        mode=RunMode.SYNTHETIC_REHEARSAL,
    )
    first = publish_synthetic_plan(plan, ledger=ledger, recorded_at="2026-12-15T07:05:00Z", run_id="run-1")
    second = publish_synthetic_plan(plan, ledger=ledger, recorded_at="2026-12-15T07:05:00Z", run_id="run-2")

    assert len(first.events) == 1
    assert first.events == second.events
    assert ledger.scan().events == first.events
