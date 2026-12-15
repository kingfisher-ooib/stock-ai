"""Exact JSON field extraction checks; never certify market semantics or PIT."""
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import (
    Amount, Digest, MarketEvidenceManifest, Name, StrictRecord, preflight_market_evidence,
)


class JsonExtraction(StrictRecord):
    item_id: Name
    record_pointer: str
    symbol_field: Name
    amount_field: Name
    unit_field: Name
    expected_symbol: Name
    expected_amount: Amount
    expected_unit: Name


class ExtractionPlan(StrictRecord):
    schema_version: Literal['stock-ai-json-extraction-check-1']
    manifest_sha256: Digest
    claims: Annotated[list[JsonExtraction], Field(min_length=1)]


def _pointer(document, pointer):
    if pointer == '':
        return document
    if not pointer.startswith('/'):
        raise ValueError('absolute JSON pointer required')
    for token in pointer[1:].split('/'):
        # Reject invalid escapes rather than quietly interpreting another key.
        import re
        if re.search(r'~(?![01])', token):
            raise ValueError('invalid JSON pointer escape')
        token = token.replace('~1', '/').replace('~0', '~')
        if isinstance(document, list):
            if not token.isascii() or not token.isdigit() or (len(token)>1 and token[0]=='0'):
                raise ValueError('canonical array index required')
            document = document[int(token)]
        elif isinstance(document, dict):
            document = document[token]
        else:
            raise ValueError('JSON pointer traverses scalar')
    return document


def audit_json_extractions(raw_plan, *, plan_sha256, raw_manifest, source_root, as_of):
    """Cross-check declared fields in pinned JSON originals, with blocked release.

    The caller declares which fields mean symbol, amount and unit; checking their
    bytes does not independently authenticate those meanings or publication time.
    Unsupported files and missing fields produce explicit diagnostic reasons.
    """
    if hashlib.sha256(raw_plan).hexdigest()!=plan_sha256:
        raise ValueError('extraction plan SHA-256 mismatch')
    plan=ExtractionPlan.model_validate(json.loads(raw_plan,object_pairs_hook=_object))
    base=preflight_market_evidence(raw_manifest,sha256=plan.manifest_sha256,
                                  source_root=source_root,as_of=as_of)
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    items={i.item_id:i for i in manifest.items};sources={s.source_id:s for s in manifest.sources}
    root=Path(source_root).resolve();seen=set();checks=[]
    for claim in plan.claims:
        if claim.item_id in seen or claim.item_id not in items:
            raise ValueError('duplicate or unknown extraction item')
        seen.add(claim.item_id);item=items[claim.item_id];source=sources[item.source_id]
        if (claim.expected_symbol != item.symbol or item.quoted_amount is None
                or Decimal(claim.expected_amount)!=Decimal(item.quoted_amount)
                or claim.expected_unit!=item.unit_basis):
            raise ValueError('claim conflicts with manifest item')
        path=(root/source.path).resolve()
        if not path.is_relative_to(root):
            raise ValueError('original outside source root')
        reason=None
        if not path.is_file():
            reason='original_missing'
        else:
            blob=path.read_bytes()
            if hashlib.sha256(blob).hexdigest()!=source.sha256:
                reason='original_hash_mismatch'
            else:
                try:
                    document=json.loads(blob,parse_float=Decimal,object_pairs_hook=_object)
                    record=_pointer(document,claim.record_pointer)
                    if not isinstance(record,dict):raise ValueError('record object required')
                    values=[record[k] for k in (claim.symbol_field,claim.amount_field,claim.unit_field)]
                    # Require the explicit quoted representation, not loose string conversion.
                    if any(not isinstance(v,str) for v in values):
                        reason='quoted_fields_must_be_strings'
                    elif values != [claim.expected_symbol,claim.expected_amount,claim.expected_unit]:
                        reason='quoted_field_mismatch'
                except (ValueError,KeyError,IndexError,TypeError,UnicodeError):
                    reason='json_extraction_unresolved'
        checks.append(dict(item_id=claim.item_id,source_id=source.source_id,
                           source_sha256=source.sha256,record_pointer=claim.record_pointer,
                           field_match=reason is None,reason_code=reason or 'exact_declared_fields_match',
                           semantic_certification=False,publication_time_certification=False))
    return dict(schema_version='stock-ai-json-extraction-report-1',plan_sha256=plan_sha256,
                manifest_sha256=plan.manifest_sha256,checks=checks,
                unchecked_item_ids=sorted(set(items)-seen),base_preflight=base,
                status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)
