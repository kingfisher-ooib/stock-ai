import hashlib
from io import BytesIO
import json
import pytest
from openpyxl import Workbook
from stock_ai.data.xlsx_point_in_time_preflight import audit_registered_xlsx_pit
from test_market_preflight import bundle


def run(bundle,*,value='282',formula=False,locator='xlsx-sheet:Data:row:2:code-column:1:amount-column:2:unit-column:3',decision='2025-01-01T07:00:00Z'):
    manifest,root=bundle;book=Workbook();sheet=book.active;sheet.title='Data'
    sheet.append(['code','amount','unit']);sheet.append([1346,'=1+1' if formula else value,'one_unit'])
    stream=BytesIO();book.save(stream);book.close();blob=stream.getvalue();(root/'original').write_bytes(blob)
    manifest['sources'][0].update(sha256=hashlib.sha256(blob).hexdigest(),available_at='2025-01-01T06:00:00Z',availability_basis='documented_publication')
    manifest['items'][0]['extraction_locator']=locator
    manifest['items'][0]['unit_basis']='one_unit'
    raw=json.dumps(manifest).encode()
    return audit_registered_xlsx_pit(raw,manifest_sha256=hashlib.sha256(raw).hexdigest(),source_root=root,
        as_of='2026-11-24T02:00:00Z',item_id='i1',decision_at=decision,sheet='Data',row=2,code_column=1,amount_column=2,unit_column=3,
        expected_cells={1:'1346',2:'282',3:'one_unit'})


def test_xlsx_exact_cells_and_location_remain_blocked(bundle):
    result=run(bundle);item=result['items'][0]
    assert item['declared_fields_match'] and item['reason_codes']==['publication_time_and_semantics_not_independently_verified']
    assert not result['qualified_for_real_data'] and result['pnl_runs']==0


def test_wrong_location_future_time_and_formula_do_not_promote(bundle):
    result=run(bundle,locator='xlsx-sheet:Other:row:2:code-column:1',decision='2024-12-31T07:00:00Z')
    assert result['items'][0]['reason_codes']==['registered_locator_mismatch','information_after_decision']
    assert 'xlsx_extraction_unresolved' in run(bundle,formula=True)['items'][0]['reason_codes']
    assert 'xlsx_extraction_unresolved' in run(bundle,value=282.5)['items'][0]['reason_codes']


def test_xlsx_blocked_evidence_enters_candidate_exclusion(bundle):
    from stock_ai.data.json_point_in_time_preflight import blocked_pit_diagnostics
    from stock_ai.data.preflight_summary import summarize_blocked_checks
    summary=summarize_blocked_checks(blocked_pit_diagnostics(run(bundle)))
    assert summary['status']=='ALL_EXCLUDED' and summary['authorized_runs']==0
