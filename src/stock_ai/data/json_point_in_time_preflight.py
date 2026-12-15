"""Bind JSON extraction to registered locations and declared decision times.

This is evidence triage only; it cannot certify historical availability or
permit market-data execution, even if the declared values match.
"""
import hashlib
import json
from stock_ai.data.extraction_preflight import ExtractionPlan,audit_json_extractions
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import MarketEvidenceManifest
from stock_ai.data.swing_v3_schema import instant


def audit_registered_json_pit(raw_plan,*,plan_sha256,raw_manifest,source_root,as_of,decisions):
    """Recheck original bytes, exact registered JSON pointer, and declared timing."""
    if not isinstance(raw_plan,bytes) or hashlib.sha256(raw_plan).hexdigest()!=plan_sha256:
        raise ValueError('extraction plan SHA-256 mismatch')
    plan=ExtractionPlan.model_validate(json.loads(raw_plan,object_pairs_hook=_object))
    extraction=audit_json_extractions(raw_plan,plan_sha256=plan_sha256,raw_manifest=raw_manifest,
                                      source_root=source_root,as_of=as_of)
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    items={item.item_id:item for item in manifest.items};sources={source.source_id:source for source in manifest.sources}
    checks={c['item_id']:c for c in extraction['checks']};expected={c.item_id for c in plan.claims}
    if (not isinstance(decisions,dict) or set(decisions)!=expected
            or any(not isinstance(v,str) or instant(v)>instant(as_of) for v in decisions.values())):
        raise ValueError('one nonfuture decision time required per claim')
    out=[]
    for claim in plan.claims:
        item=items[claim.item_id];source=sources[item.source_id];check=checks[claim.item_id]
        reasons=[];declared=source.available_at
        if item.extraction_locator!='json-pointer:'+claim.record_pointer:
            reasons.append('registered_locator_mismatch')
        if not check['field_match']:reasons.append(check['reason_code'])
        if declared is None:reasons.append('historical_availability_unconfirmed')
        elif instant(declared)>instant(decisions[item.item_id]):reasons.append('information_after_decision')
        else:reasons.append('publication_time_and_semantics_not_independently_verified')
        out.append(dict(item_id=item.item_id,symbol=item.symbol,kind=item.kind,source_id=source.source_id,source_sha256=source.sha256,
            registered_locator=item.extraction_locator,checked_pointer=claim.record_pointer,
            decision_at=instant(decisions[item.item_id]).isoformat(),declared_available_at=declared,
            source_retrieved_after_decision=instant(source.retrieved_at)>instant(decisions[item.item_id]),
            declared_fields_match=check['field_match'],status='BLOCKED',reason_codes=reasons,
            qualified_for_real_data=False))
    return dict(schema_version='stock-ai-json-pit-triage-1',plan_sha256=plan_sha256,
        manifest_sha256=plan.manifest_sha256,items=out,unchecked_item_ids=extraction['unchecked_item_ids'],
        status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)


def blocked_pit_diagnostics(report):
    """Map blocked triage results into the existing candidate preflight summary."""
    from stock_ai.data.official_inventory import CANDIDATES
    if (not isinstance(report,dict) or report.get('schema_version') not in ('stock-ai-json-pit-triage-1',
                                                                           'stock-ai-document-pit-triage-1',
                                                                           'stock-ai-xlsx-pit-triage-1')
            or report.get('status')!='BLOCKED' or report.get('qualified_for_real_data') is not False
            or report.get('pnl_runs')!=0 or not isinstance(report.get('items'),list)):
        raise ValueError('blocked point-in-time triage required')
    groups={}
    for item in report['items']:
        if (not isinstance(item,dict) or item.get('symbol') not in CANDIDATES or item.get('status')!='BLOCKED'
                or item.get('qualified_for_real_data') is not False or not isinstance(item.get('reason_codes'),list)
                or not item['reason_codes'] or any(not isinstance(r,str) or not r for r in item['reason_codes'])):
            raise ValueError('invalid blocked point-in-time item')
        groups.setdefault(item['symbol'],set()).update(item['reason_codes'])
    return [dict(symbol=symbol,category='point_in_time',status='BLOCKED',reason_code=';'.join(sorted(reasons)))
            for symbol,reasons in sorted(groups.items())]
