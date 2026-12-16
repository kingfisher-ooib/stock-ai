"""Exact modeled accounting without market-data or execution assumptions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any


class AccountingValidationError(ValueError):
    """Raised when modeled accounting inputs are missing or ambiguous."""


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _nonnegative_decimal(name: str, value: Any) -> Decimal:
    if not isinstance(value, Decimal):
        raise AccountingValidationError(f"{name} must be a Decimal")
    if not value.is_finite() or value < 0:
        raise AccountingValidationError(f"{name} must be finite and nonnegative")
    return value


def _positive_price(name: str, value: Any) -> Decimal:
    decimal_value = _nonnegative_decimal(name, value)
    if decimal_value == 0:
        raise AccountingValidationError(f"{name} must be positive")
    return decimal_value


def _positive_quantity(value: Any) -> int:
    if type(value) is not int or value < 1:
        raise AccountingValidationError("quantity must be a positive integer")
    return value


@dataclass(frozen=True)
class CertifiedDistributions:
    amount_yen: Decimal
    evidence_id: str
    evidence_sha256: str

    def __post_init__(self) -> None:
        _nonnegative_decimal("distribution amount_yen", self.amount_yen)
        if type(self.evidence_id) is not str or not self.evidence_id.strip():
            raise AccountingValidationError("distribution evidence_id is required")
        if (
            type(self.evidence_sha256) is not str
            or _SHA256_RE.fullmatch(self.evidence_sha256) is None
        ):
            raise AccountingValidationError(
                "distribution evidence_sha256 must be lowercase SHA-256 hex"
            )


@dataclass(frozen=True)
class EntryAccounting:
    modeled_entry_price: Decimal
    quantity: int
    entry_fee_yen: Decimal
    gross_entry_value_yen: Decimal
    entry_cash_yen: Decimal

    def __post_init__(self) -> None:
        price = _positive_price("modeled_entry_price", self.modeled_entry_price)
        units = _positive_quantity(self.quantity)
        fee = _nonnegative_decimal("entry_fee_yen", self.entry_fee_yen)
        gross = _nonnegative_decimal(
            "gross_entry_value_yen", self.gross_entry_value_yen
        )
        cash = _nonnegative_decimal("entry_cash_yen", self.entry_cash_yen)
        if gross != price * units or cash != gross + fee:
            raise AccountingValidationError("entry accounting fields are inconsistent")


@dataclass(frozen=True)
class CloseAccounting:
    modeled_exit_price: Decimal
    quantity: int
    exit_fee_yen: Decimal
    gross_exit_value_yen: Decimal
    net_exit_cash_yen: Decimal
    entry_cash_yen: Decimal
    certified_distributions_yen: Decimal
    distribution_evidence_id: str
    distribution_evidence_sha256: str
    realized_modeled_pnl_yen: Decimal

    def __post_init__(self) -> None:
        price = _positive_price("modeled_exit_price", self.modeled_exit_price)
        units = _positive_quantity(self.quantity)
        fee = _nonnegative_decimal("exit_fee_yen", self.exit_fee_yen)
        gross = _nonnegative_decimal(
            "gross_exit_value_yen", self.gross_exit_value_yen
        )
        net = _nonnegative_decimal("net_exit_cash_yen", self.net_exit_cash_yen)
        entry_cash = _nonnegative_decimal("entry_cash_yen", self.entry_cash_yen)
        distributions = CertifiedDistributions(
            amount_yen=self.certified_distributions_yen,
            evidence_id=self.distribution_evidence_id,
            evidence_sha256=self.distribution_evidence_sha256,
        )
        if gross != price * units or net != gross - fee:
            raise AccountingValidationError("close accounting cash fields are inconsistent")
        expected_pnl = net - entry_cash + distributions.amount_yen
        if self.realized_modeled_pnl_yen != expected_pnl:
            raise AccountingValidationError("realized modeled PnL is inconsistent")


def calculate_entry(
    *,
    modeled_entry_price: Decimal,
    quantity: int,
    entry_fee_yen: Decimal,
) -> EntryAccounting:
    price = _positive_price("modeled_entry_price", modeled_entry_price)
    units = _positive_quantity(quantity)
    fee = _nonnegative_decimal("entry_fee_yen", entry_fee_yen)
    gross = price * units
    return EntryAccounting(
        modeled_entry_price=price,
        quantity=units,
        entry_fee_yen=fee,
        gross_entry_value_yen=gross,
        entry_cash_yen=gross + fee,
    )


def calculate_close(
    entry: EntryAccounting,
    *,
    modeled_exit_price: Decimal,
    quantity: int,
    exit_fee_yen: Decimal,
    certified_distributions: CertifiedDistributions,
) -> CloseAccounting:
    if not isinstance(entry, EntryAccounting):
        raise AccountingValidationError("entry must be EntryAccounting")
    price = _positive_price("modeled_exit_price", modeled_exit_price)
    units = _positive_quantity(quantity)
    if units != entry.quantity:
        raise AccountingValidationError("close quantity must equal entry quantity")
    fee = _nonnegative_decimal("exit_fee_yen", exit_fee_yen)
    if not isinstance(certified_distributions, CertifiedDistributions):
        raise AccountingValidationError(
            "certified distribution evidence is required, including for zero yen"
        )

    gross_exit = price * units
    net_exit = gross_exit - fee
    realized = (
        net_exit
        - entry.entry_cash_yen
        + certified_distributions.amount_yen
    )
    return CloseAccounting(
        modeled_exit_price=price,
        quantity=units,
        exit_fee_yen=fee,
        gross_exit_value_yen=gross_exit,
        net_exit_cash_yen=net_exit,
        entry_cash_yen=entry.entry_cash_yen,
        certified_distributions_yen=certified_distributions.amount_yen,
        distribution_evidence_id=certified_distributions.evidence_id,
        distribution_evidence_sha256=certified_distributions.evidence_sha256,
        realized_modeled_pnl_yen=realized,
    )
