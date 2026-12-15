"""All originals here are synthetic JSON fixtures."""
import hashlib
import json
from copy import deepcopy

import pytest

from stock_ai.data.extraction_preflight import audit_json_extractions
from test_market_preflight import bundle  # shared synthetic manifest fixture


def sha(raw):return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def extraction(bundle):
    manifest,root=bundle
    blob=json.dumps({'rows':[{'code':'1346','amount':'282','unit':'one_old_unit'}]}).encode()
    (root/'original').write_bytes(blob)
    manifest['sources'][0]['sha256']=sha(blob)
    manifest['items'][0]['unit_basis']='one_old_unit'
    raw=json.dumps(manifest).encode()
    plan=dict(schema_version='stock-ai-json-extraction-check-1',manifest_sha256=sha(raw),
              claims=[dict(item_id='i1',record_pointer='/rows/0',symbol_field='code',
                           amount_field='amount',unit_field='unit',expected_symbol='1346',
                           expected_amount='282',expected_unit='one_old_unit')])
    return raw,plan,root


def run(extraction):
    raw,plan,root=extraction;p=json.dumps(plan).encode()
    return audit_json_extractions(p,plan_sha256=sha(p),raw_manifest=raw,
                                  source_root=root,as_of='2026-11-24T02:00:00Z')


def test_exact_match_is_not_market_or_publication_certification(extraction):
    before=deepcopy(extraction[1]);r=run(extraction)
    assert r['checks'][0]['field_match'] is True
    assert r['checks'][0]['semantic_certification'] is False
    assert r['checks'][0]['publication_time_certification'] is False
    assert r['qualified_for_real_data'] is False and r['pnl_runs']==0
    assert r['base_preflight']['status']=='BLOCKED'
    assert r==run(extraction) and extraction[1]==before


@pytest.mark.parametrize('key,value', [('expected_symbol','1306'),('expected_amount','283'),
                                     ('expected_unit','ten_units'),('item_id','missing')])
def test_conflicting_claim_refused(extraction,key,value):
    extraction[1]['claims'][0][key]=value
    with pytest.raises(ValueError):run(extraction)


@pytest.mark.parametrize('pointer', ['/rows/01','/rows/-','/rows/9','/missing','/rows/~2','rows/0','/rows/0/amount'])
def test_unresolved_pointer_blocks(extraction,pointer):
    extraction[1]['claims'][0]['record_pointer']=pointer
    r=run(extraction)
    assert r['checks'][0]['reason_code']=='json_extraction_unresolved'


def test_wrong_field_does_not_match_another_row(extraction):
    extraction[1]['claims'][0]['amount_field']='code'
    assert run(extraction)['checks'][0]['reason_code']=='quoted_field_mismatch'


@pytest.mark.parametrize('blob,reason', [(b'not JSON','json_extraction_unresolved'),
    (b'{"code":"1346","code":"1346"}','json_extraction_unresolved'),
    (b'{"code":"1346","amount":282,"unit":"one_old_unit"}','quoted_fields_must_be_strings')])
def test_invalid_original_content_blocks(extraction,blob,reason):
    raw,plan,root=extraction;manifest=json.loads(raw)
    (root/'original').write_bytes(blob);manifest['sources'][0]['sha256']=sha(blob)
    raw=json.dumps(manifest).encode();plan['manifest_sha256']=sha(raw)
    plan['claims'][0]['record_pointer']=''
    assert run((raw,plan,root))['checks'][0]['reason_code']==reason


def test_changed_original_blocks(extraction):
    (extraction[2]/'original').write_bytes(b'changed')
    assert run(extraction)['checks'][0]['reason_code']=='original_hash_mismatch'


def test_duplicate_claim_refused(extraction):
    extraction[1]['claims'].append(deepcopy(extraction[1]['claims'][0]))
    with pytest.raises(ValueError):run(extraction)


def test_plan_hash_refused(extraction):
    raw,plan,root=extraction;p=json.dumps(plan).encode()
    with pytest.raises(ValueError,match='SHA'):
        audit_json_extractions(p,plan_sha256='0'*64,raw_manifest=raw,source_root=root,
                               as_of='2026-11-24T02:00:00Z')
