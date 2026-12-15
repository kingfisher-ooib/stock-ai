import hashlib
import json
import pytest
from stock_ai.data.document_point_in_time_preflight import audit_registered_document_pit
from test_html_preflight import bundle,HTML,CELLS
from test_pdf_preflight import pdfbundle


def run(manifest,root,**kwargs):
    raw=json.dumps(manifest).encode()
    return audit_registered_document_pit(raw,manifest_sha256=hashlib.sha256(raw).hexdigest(),source_root=root,
        as_of='2026-11-24T02:00:00Z',item_id='i1',decision_at='2025-01-01T07:00:00Z',**kwargs)


def test_html_registered_table_and_timestamp_stay_blocked(bundle):
    manifest,root=bundle;blob=HTML.encode();(root/'original').write_bytes(blob)
    manifest['sources'][0].update(sha256=hashlib.sha256(blob).hexdigest(),available_at='2025-01-01T06:00:00Z',availability_basis='documented_publication')
    manifest['items'][0]['extraction_locator']='html-table:0:code-column:0'
    result=run(manifest,root,format='html',location=0,code_column=0,expected_cells=CELLS)
    assert result['items'][0]['declared_fields_match'] and result['status']=='BLOCKED'
    assert result['items'][0]['reason_codes']==['publication_time_and_semantics_not_independently_verified']
    assert not result['qualified_for_real_data'] and result['pnl_runs']==0
    manifest['items'][0]['extraction_locator']='html-table:1:code-column:0'
    assert 'registered_locator_mismatch' in run(manifest,root,format='html',location=0,code_column=0,expected_cells=CELLS)['items'][0]['reason_codes']


def test_pdf_page_and_missing_publication_time_are_not_certified(pdfbundle):
    manifest,root=pdfbundle;manifest['items'][0]['extraction_locator']='pdf-page:1'
    result=run(manifest,root,format='maxis_pdf',location=1)
    assert result['items'][0]['declared_fields_match']
    assert result['items'][0]['reason_codes']==['historical_availability_unconfirmed']
    assert not result['qualified_for_real_data']


def test_document_triage_maps_to_existing_exclusion_summary(bundle):
    from stock_ai.data.json_point_in_time_preflight import blocked_pit_diagnostics
    from stock_ai.data.preflight_summary import summarize_blocked_checks
    manifest,root=bundle;blob=HTML.encode();(root/'original').write_bytes(blob)
    manifest['sources'][0]['sha256']=hashlib.sha256(blob).hexdigest()
    manifest['items'][0]['extraction_locator']='html-table:0:code-column:0'
    result=run(manifest,root,format='html',location=0,code_column=0,expected_cells=CELLS)
    summary=summarize_blocked_checks(blocked_pit_diagnostics(result))
    assert summary['status']=='ALL_EXCLUDED' and summary['pnl_runs']==0
