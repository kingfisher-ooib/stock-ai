from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from stock_ai.paper_loop.accounting import (
    AccountingValidationError,
    CertifiedDistributions,
    CloseAccounting,
    EntryAccounting,
    calculate_close,
    calculate_entry,
)


EVIDENCE_SHA = "a" * 64


def _distributions(amount: str = "0") -> CertifiedDistributions:
    return CertifiedDistributions(
        amount_yen=Decimal(amount),
        evidence_id="distribution-audit-1",
        evidence_sha256=EVIDENCE_SHA,
    )


def test_entry_cash_is_exact_price_times_quantity_plus_fee() -> None:
    result = calculate_entry(
        modeled_entry_price=Decimal("100.125"),
        quantity=10,
        entry_fee_yen=Decimal("1.25"),
    )

    assert result.gross_entry_value_yen == Decimal("1001.250")
    assert result.entry_cash_yen == Decimal("1002.500")


@pytest.mark.parametrize(
    ("exit_price", "distribution", "expected"),
    [
        ("110", "0", "98"),
        ("90", "0", "-102"),
        ("100.2", "0", "0.0"),
        ("100", "25", "23"),
    ],
)
def test_realized_modeled_pnl_profit_loss_break_even_and_distribution(
    exit_price: str, distribution: str, expected: str
) -> None:
    entry = calculate_entry(
        modeled_entry_price=Decimal("100"),
        quantity=10,
        entry_fee_yen=Decimal("1"),
    )
    result = calculate_close(
        entry,
        modeled_exit_price=Decimal(exit_price),
        quantity=10,
        exit_fee_yen=Decimal("1"),
        certified_distributions=_distributions(distribution),
    )

    assert result.net_exit_cash_yen == Decimal(exit_price) * 10 - Decimal("1")
    assert result.realized_modeled_pnl_yen == Decimal(expected)
    assert result.distribution_evidence_sha256 == EVIDENCE_SHA


def test_zero_distribution_still_requires_and_preserves_evidence() -> None:
    entry = calculate_entry(
        modeled_entry_price=Decimal("100"), quantity=1, entry_fee_yen=Decimal("0")
    )
    result = calculate_close(
        entry,
        modeled_exit_price=Decimal("100"),
        quantity=1,
        exit_fee_yen=Decimal("0"),
        certified_distributions=_distributions("0"),
    )

    assert result.certified_distributions_yen == Decimal("0")
    assert result.distribution_evidence_id == "distribution-audit-1"


def test_unknown_distribution_cannot_default_to_zero() -> None:
    entry = calculate_entry(
        modeled_entry_price=Decimal("100"), quantity=1, entry_fee_yen=Decimal("0")
    )

    with pytest.raises(AccountingValidationError, match="evidence is required"):
        calculate_close(
            entry,
            modeled_exit_price=Decimal("100"),
            quantity=1,
            exit_fee_yen=Decimal("0"),
            certified_distributions=None,  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("value", [100, 100.0, "100", None, True])
def test_entry_rejects_non_decimal_price_types(value: object) -> None:
    with pytest.raises(AccountingValidationError, match="must be a Decimal"):
        calculate_entry(
            modeled_entry_price=value,  # type: ignore[arg-type]
            quantity=1,
            entry_fee_yen=Decimal("0"),
        )


@pytest.mark.parametrize(
    "value", [Decimal("NaN"), Decimal("Infinity"), Decimal("-1"), Decimal("0")]
)
def test_entry_rejects_invalid_prices(value: Decimal) -> None:
    with pytest.raises(AccountingValidationError):
        calculate_entry(
            modeled_entry_price=value,
            quantity=1,
            entry_fee_yen=Decimal("0"),
        )


@pytest.mark.parametrize("quantity", [0, -1, True, 1.0, "1", None])
def test_entry_rejects_invalid_quantity_types(quantity: object) -> None:
    with pytest.raises(AccountingValidationError, match="positive integer"):
        calculate_entry(
            modeled_entry_price=Decimal("100"),
            quantity=quantity,  # type: ignore[arg-type]
            entry_fee_yen=Decimal("0"),
        )


@pytest.mark.parametrize(
    "fee", [Decimal("NaN"), Decimal("Infinity"), Decimal("-0.01"), 0, "0"]
)
def test_entry_rejects_invalid_fee(fee: object) -> None:
    with pytest.raises(AccountingValidationError):
        calculate_entry(
            modeled_entry_price=Decimal("100"),
            quantity=1,
            entry_fee_yen=fee,  # type: ignore[arg-type]
        )


def test_close_rejects_quantity_different_from_entry() -> None:
    entry = calculate_entry(
        modeled_entry_price=Decimal("100"), quantity=10, entry_fee_yen=Decimal("0")
    )

    with pytest.raises(AccountingValidationError, match="must equal entry quantity"):
        calculate_close(
            entry,
            modeled_exit_price=Decimal("101"),
            quantity=9,
            exit_fee_yen=Decimal("0"),
            certified_distributions=_distributions(),
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"amount_yen": Decimal("-1")},
        {"amount_yen": Decimal("NaN")},
        {"amount_yen": "0"},
        {"evidence_id": ""},
        {"evidence_sha256": "A" * 64},
        {"evidence_sha256": "short"},
    ],
)
def test_distribution_evidence_rejects_unknown_or_invalid_values(
    changes: dict[str, object],
) -> None:
    values = {
        "amount_yen": Decimal("0"),
        "evidence_id": "distribution-audit-1",
        "evidence_sha256": EVIDENCE_SHA,
    }
    values.update(changes)

    with pytest.raises(AccountingValidationError):
        CertifiedDistributions(**values)  # type: ignore[arg-type]


def test_accounting_results_are_immutable() -> None:
    entry = calculate_entry(
        modeled_entry_price=Decimal("100"), quantity=1, entry_fee_yen=Decimal("0")
    )

    with pytest.raises(FrozenInstanceError):
        entry.quantity = 2  # type: ignore[misc]


def test_direct_entry_construction_cannot_forge_inconsistent_cash() -> None:
    with pytest.raises(AccountingValidationError, match="inconsistent"):
        EntryAccounting(
            modeled_entry_price=Decimal("100"),
            quantity=1,
            entry_fee_yen=Decimal("1"),
            gross_entry_value_yen=Decimal("100"),
            entry_cash_yen=Decimal("100"),
        )


def test_direct_close_construction_cannot_forge_realized_pnl() -> None:
    with pytest.raises(AccountingValidationError, match="PnL is inconsistent"):
        CloseAccounting(
            modeled_exit_price=Decimal("101"),
            quantity=1,
            exit_fee_yen=Decimal("1"),
            gross_exit_value_yen=Decimal("101"),
            net_exit_cash_yen=Decimal("100"),
            entry_cash_yen=Decimal("100"),
            certified_distributions_yen=Decimal("0"),
            distribution_evidence_id="distribution-audit-1",
            distribution_evidence_sha256=EVIDENCE_SHA,
            realized_modeled_pnl_yen=Decimal("999"),
        )
