import hashlib
import json
import pytest
from stock_ai.data.json_point_in_time_preflight import audit_registered_json_pit,blocked_pit_diagnostics
from test_extraction_preflight import extraction
from test_market_preflight import bundle


def run(extraction,*,available='2025-01-01T06:00:00Z',locator='json-pointer:/rows/0',decision='2025-01-01T07:00:00Z'):
    raw,plan,root=extraction;manifest=json.loads(raw)
    manifest['sources'][0].update(available_at=available,availability_basis='documented_publication' if available else 'unconfirmed')
    manifest['items'][0]['extraction_locator']=locator
    raw=json.dumps(manifest).encode();plan['manifest_sha256']=hashlib.sha256(raw).hexdigest()
    raw_plan=json.dumps(plan).encode()
    return audit_registered_json_pit(raw_plan,plan_sha256=hashlib.sha256(raw_plan).hexdigest(),raw_manifest=raw,
        source_root=root,as_of='2026-11-24T02:00:00Z',decisions={'i1':decision})


def test_matching_historical_declaration_is_never_market_certification(extraction):
    result=run(extraction);item=result['items'][0]
    assert item['declared_fields_match'] and item['source_retrieved_after_decision']
    assert item['reason_codes']==['publication_time_and_semantics_not_independently_verified']
    assert result['status']=='BLOCKED' and not result['qualified_for_real_data'] and result['pnl_runs']==0


def test_wrong_locator_and_future_or_unknown_information_are_blocked(extraction):
    result=run(extraction,available='2025-01-02T06:00:00Z',locator='json-pointer:/rows/1')
    assert result['items'][0]['reason_codes']==['registered_locator_mismatch','information_after_decision']
    result=run(extraction,available=None)
    assert result['items'][0]['reason_codes']==['historical_availability_unconfirmed']


def test_future_decision_and_missing_original_never_pass(extraction):
    with pytest.raises(ValueError,match='nonfuture decision'):
        run(extraction,decision='2099-01-01T00:00:00Z')
    (extraction[2]/'original').unlink()
    assert 'original_missing' in run(extraction)['items'][0]['reason_codes']


def test_triage_connects_to_existing_exclusion_summary_without_promoting_candidates(extraction):
    from stock_ai.data.preflight_summary import summarize_blocked_checks
    result=summarize_blocked_checks(blocked_pit_diagnostics(run(extraction)))
    row=next(r for r in result['inventory'] if r['symbol']=='1346')
    pit=next(f for f in row['findings'] if f['category']=='point_in_time')
    assert pit['reason_code']=='publication_time_and_semantics_not_independently_verified'
    assert result['status']=='ALL_EXCLUDED' and result['authorized_runs']==result['pnl_runs']==0
