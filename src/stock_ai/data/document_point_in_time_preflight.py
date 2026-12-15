"""Blocked HTML/PDF location and decision-time evidence triage."""
import hashlib
import json
from stock_ai.data.html_preflight import audit_html_item
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import MarketEvidenceManifest
from stock_ai.data.pdf_preflight import audit_maxis_pdf_item
from stock_ai.data.swing_v3_schema import instant


def audit_registered_document_pit(raw_manifest,*,manifest_sha256,source_root,as_of,item_id,decision_at,
                                  format,location,code_column=None,expected_cells=None):
    """Re-run source extraction and compare its registered location and time.

    Source content and publication timing remain unauthenticated. This function
    only emits BLOCKED and never permits execution or market PnL.
    """
    if not isinstance(raw_manifest,bytes) or hashlib.sha256(raw_manifest).hexdigest()!=manifest_sha256:
        raise ValueError('manifest SHA-256 mismatch')
    if instant(decision_at)>instant(as_of):raise ValueError('decision after as-of')
    if type(location) is not int or location<0:raise ValueError('nonnegative location required')
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    selected=[item for item in manifest.items if item.item_id==item_id]
    if len(selected)!=1:raise ValueError('registered item required')
    item=selected[0];source=next((s for s in manifest.sources if s.source_id==item.source_id),None)
    if source is None:raise ValueError('unknown source')
    if format=='html':
        if type(code_column) is not int or code_column<0 or expected_cells is None:
            raise ValueError('explicit HTML column and cells required')
        extraction=audit_html_item(raw_manifest,manifest_sha256=manifest_sha256,source_root=source_root,
            as_of=as_of,item_id=item_id,code_column=code_column,expected_cells=expected_cells)
        locator=f'html-table:{location}:code-column:{code_column}'
        actual=extraction['match']['table_index'] if extraction['match'] is not None else None
        location_match=actual==location
    elif format=='maxis_pdf':
        if location<1 or code_column is not None or expected_cells is not None:
            raise ValueError('positive PDF page only')
        extraction=audit_maxis_pdf_item(raw_manifest,manifest_sha256=manifest_sha256,source_root=source_root,
                                       as_of=as_of,item_id=item_id,page=location)
        locator=f'pdf-page:{location}';location_match=extraction['field_match']
    else:raise ValueError('unsupported evidence format')
    reasons=[]
    if item.extraction_locator!=locator or (extraction['field_match'] and not location_match):
        reasons.append('registered_locator_mismatch')
    if not extraction['field_match']:reasons.append(extraction['reason_code'])
    if source.available_at is None:reasons.append('historical_availability_unconfirmed')
    elif instant(source.available_at)>instant(decision_at):reasons.append('information_after_decision')
    else:reasons.append('publication_time_and_semantics_not_independently_verified')
    result=dict(item_id=item.item_id,symbol=item.symbol,kind=item.kind,source_id=source.source_id,
        source_sha256=source.sha256,registered_locator=item.extraction_locator,checked_locator=locator,
        decision_at=instant(decision_at).isoformat(),declared_available_at=source.available_at,
        source_retrieved_after_decision=instant(source.retrieved_at)>instant(decision_at),
        declared_fields_match=extraction['field_match'],status='BLOCKED',reason_codes=reasons,
        qualified_for_real_data=False)
    return dict(schema_version='stock-ai-document-pit-triage-1',manifest_sha256=manifest_sha256,
                items=[result],status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)
