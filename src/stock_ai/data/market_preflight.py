"""Versioned market-evidence envelope, deliberately without execution permission.

This validates source identity and observation timing, not extracted market facts.
It must not be used as a real-market backtest input or a qualification certificate.
"""
import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant

Name = Annotated[str, Field(min_length=1, max_length=200)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Amount = Annotated[str, Field(pattern=r'^(0|[1-9][0-9]*)(\.[0-9]+)?$', max_length=64)]


class StrictRecord(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', frozen=True)


class MarketSource(StrictRecord):
    source_id: Name
    path: Name
    url: Annotated[str, Field(pattern=r'^https://[^\s]+$')]
    sha256: Digest
    retrieved_at: str
    document_date: str
    available_at: str | None
    availability_basis: Literal['observed', 'documented_publication', 'unconfirmed']

    @field_validator('document_date')
    @classmethod
    def canonical_day(cls, value):
        from datetime import date
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError('canonical document date required')
        return value

    @field_validator('retrieved_at', 'available_at')
    @classmethod
    def aware(cls, value):
        if value is not None:
            instant(value)
        return value


class EvidenceItem(StrictRecord):
    item_id: Name
    source_id: Name
    symbol: Literal['1475', '1306', '1321', '1346', '2558']
    kind: Literal['ohlcv', 'calendar', 'lot', 'split', 'distribution', 'cash', 'execution']
    extraction_locator: Name
    unit_basis: Name
    quoted_amount: Amount | None = None


class MarketEvidenceManifest(StrictRecord):
    schema_version: Literal['stock-ai-market-evidence-preflight-1']
    purpose: Literal['evidence_inventory_only']
    created_at: str
    sources: Annotated[list[MarketSource], Field(min_length=1)]
    items: Annotated[list[EvidenceItem], Field(min_length=1)]

    @field_validator('created_at')
    @classmethod
    def aware(cls, value):
        instant(value)
        return value


def preflight_market_evidence(raw, *, sha256, source_root, as_of):
    """Reject malformed manifests; return BLOCKED reasons for missing evidence.

    Neither a source's declared basis nor an extraction locator proves its truth.
    No supplied eligibility flag, arbitrary PASS, or synthetic-to-real conversion
    is accepted. Files are read only after repository boundary checks.
    """
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError('manifest SHA-256 mismatch')
    manifest = MarketEvidenceManifest.model_validate(json.loads(raw, object_pairs_hook=_object))
    boundary = instant(as_of)
    if instant(manifest.created_at) > boundary:
        raise ValueError('manifest observed after as-of')
    root = Path(source_root).resolve()
    sources = {}; paths = set(); findings = []
    for source in manifest.sources:
        if source.source_id in sources:
            raise ValueError('duplicate source ID')
        path = Path(source.path)
        if path.is_absolute():
            raise ValueError('relative original path required')
        path = (root / path).resolve()
        if not path.is_relative_to(root):
            raise ValueError('original outside source root')
        if path in paths:
            raise ValueError('duplicate original path alias')
        paths.add(path); sources[source.source_id] = source
        if instant(source.retrieved_at) > boundary:
            raise ValueError('original observed after as-of')
        if instant(source.retrieved_at) > instant(manifest.created_at):
            raise ValueError('original observed after manifest creation')
        if (source.availability_basis == 'unconfirmed') != (source.available_at is None):
            raise ValueError('availability basis and timestamp conflict')
        if source.available_at is not None and instant(source.available_at) > boundary:
            raise ValueError('publication after as-of')
        if source.available_at is not None:
            if instant(source.available_at) > instant(source.retrieved_at):
                raise ValueError('publication after original observation')
            if (source.availability_basis == 'observed'
                    and instant(source.available_at) != instant(source.retrieved_at)):
                raise ValueError('observed availability must match observation timestamp')
        if not path.is_file():
            reason = 'original_missing'
        elif hashlib.sha256(path.read_bytes()).hexdigest() != source.sha256:
            reason = 'original_hash_mismatch'
        else:
            reason = None
        if reason:
            findings.append(dict(scope=source.source_id, status='BLOCKED', reason_code=reason))
        if source.available_at is None:
            findings.append(dict(scope=source.source_id, status='BLOCKED',
                                 reason_code='historical_availability_unconfirmed'))
    ids = set()
    for item in manifest.items:
        if item.item_id in ids:
            raise ValueError('duplicate evidence item ID')
        ids.add(item.item_id)
        if item.source_id not in sources:
            raise ValueError('evidence references unknown source')
        findings.append(dict(scope=item.item_id, status='BLOCKED',
                             reason_code='market_semantics_and_effective_interval_not_audited'))
    findings.append(dict(scope='release', status='BLOCKED',
                         reason_code='real_market_execution_contract_not_implemented'))
    return dict(schema_version='stock-ai-market-preflight-report-1',
                manifest_sha256=sha256, as_of=boundary.isoformat(),
                sources_count=len(sources), items_count=len(ids), findings=findings,
                status='BLOCKED', qualified_for_real_data=False, pnl_runs=0)
