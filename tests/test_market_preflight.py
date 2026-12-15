"""Synthetic evidence bytes only; no assertion of actual market facts."""
from copy import deepcopy
import hashlib
import json

import pytest

from stock_ai.data.market_preflight import preflight_market_evidence


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@pytest.fixture
def bundle(tmp_path):
    raw = b'synthetic test evidence, not market data'
    (tmp_path/'original').write_bytes(raw)
    manifest = dict(schema_version='stock-ai-market-evidence-preflight-1',
                    purpose='evidence_inventory_only', created_at='2026-11-24T01:00:00+00:00',
                    sources=[dict(source_id='s1',path='original',url='https://example.test/source',
                                  sha256=digest(raw),retrieved_at='2026-11-24T00:00:00+00:00',
                                  document_date='2025-01-01',available_at=None,
                                  availability_basis='unconfirmed')],
                    items=[dict(item_id='i1',source_id='s1',symbol='1346',kind='distribution',
                                extraction_locator='page 1 row 1',unit_basis='unverified test units',
                                quoted_amount='282')])
    return manifest, tmp_path


def run(bundle):
    manifest, root = bundle
    raw=json.dumps(manifest).encode()
    return preflight_market_evidence(raw,sha256=digest(raw),source_root=root,
                                     as_of='2026-11-24T02:00:00+00:00')


def test_intact_sources_never_grant_permission(bundle):
    before=deepcopy(bundle[0]);r=run(bundle)
    assert r['qualified_for_real_data'] is False and r['pnl_runs']==0
    assert r['status']=='BLOCKED' and r['sources_count']==1
    assert any(f['reason_code']=='historical_availability_unconfirmed' for f in r['findings'])
    assert before==bundle[0] and r==run(bundle)


def test_declared_publication_does_not_certify_semantics(bundle):
    bundle[0]['sources'][0].update(available_at='2025-01-01T06:00:00+00:00',
                                   availability_basis='documented_publication')
    r=run(bundle)
    assert r['status']=='BLOCKED'
    assert any('semantics' in f['reason_code'] for f in r['findings'])


@pytest.mark.parametrize('operation,reason', [('delete','original_missing'),('change','original_hash_mismatch')])
def test_bad_originals_have_block_reasons(bundle, operation, reason):
    p=bundle[1]/'original'
    if operation=='delete':p.unlink()
    else:p.write_bytes(b'changed')
    assert any(f['reason_code']==reason for f in run(bundle)['findings'])


@pytest.mark.parametrize('amount', [282, True, '-1', 'NaN', 'Infinity', '1e2', '01', '9'*65])
def test_noncanonical_amounts_refused(bundle,amount):
    bundle[0]['items'][0]['quoted_amount']=amount
    with pytest.raises(ValueError):run(bundle)


@pytest.mark.parametrize('section,key,value', [
    ('root','schema_version','stock-ai-swing-v3-synthetic-1'),
    ('root','qualified_for_real_data',True),('root','purpose','backtest'),
    ('source','retrieved_at','2026-11-25T00:00:00+00:00'),
    ('source','available_at','2026-11-25T00:00:00+00:00'),
    ('source','retrieved_at','2026-11-24T00:00:00'),
    ('source','path','../outside'),('source','path','/tmp/original'),
    ('source','document_date','20250101'),('source','status','PASS'),
    ('item','source_id','unknown'),('item','unit_basis',''),
    ('item','kind','nav'),('item','symbol','FX'),
])
def test_invalid_contract_refused(bundle,section,key,value):
    target=bundle[0] if section=='root' else bundle[0]['sources' if section=='source' else 'items'][0]
    target[key]=value
    with pytest.raises(ValueError):run(bundle)


@pytest.mark.parametrize('part', ['sources','items'])
def test_duplicate_ids_refused(bundle,part):
    bundle[0][part].append(deepcopy(bundle[0][part][0]))
    with pytest.raises(ValueError):run(bundle)


def test_path_alias_refused(bundle):
    s=deepcopy(bundle[0]['sources'][0]);s.update(source_id='s2',path='./original')
    bundle[0]['sources'].append(s)
    with pytest.raises(ValueError,match='alias'):run(bundle)


def test_symlink_escape_refused(bundle,tmp_path):
    outside=tmp_path.parent/(tmp_path.name+'-outside');outside.write_bytes(b'outside')
    (tmp_path/'escape').symlink_to(outside)
    bundle[0]['sources'][0]['path']='escape'
    with pytest.raises(ValueError,match='outside'):run(bundle)


def test_manifest_digest_and_duplicate_json_keys_refused(bundle):
    raw=json.dumps(bundle[0]).encode()
    with pytest.raises(ValueError,match='SHA'):
        preflight_market_evidence(raw,sha256='0'*64,source_root=bundle[1],as_of='2026-11-24T02:00:00Z')
    raw=raw[:-1]+b',"purpose":"evidence_inventory_only"}'
    with pytest.raises(ValueError):
        preflight_market_evidence(raw,sha256=digest(raw),source_root=bundle[1],as_of='2026-11-24T02:00:00Z')


@pytest.mark.parametrize('update', [
    dict(availability_basis='observed',available_at='2025-01-01T00:00:00Z'),
    dict(availability_basis='documented_publication',available_at=None),
    dict(availability_basis='documented_publication',available_at='2026-11-24T00:30:00Z'),
    dict(availability_basis='unconfirmed',available_at='2025-01-01T00:00:00Z'),
    dict(retrieved_at='2026-11-24T01:30:00Z'),
])
def test_inconsistent_evidence_times_refused(bundle,update):
    bundle[0]['sources'][0].update(update)
    with pytest.raises(ValueError):run(bundle)


def test_future_manifest_refused(bundle):
    bundle[0]['created_at']='2026-11-25T00:00:00Z'
    with pytest.raises(ValueError):run(bundle)


def test_explicit_observation_still_blocked(bundle):
    source=bundle[0]['sources'][0]
    source.update(availability_basis='observed',available_at=source['retrieved_at'])
    assert run(bundle)['qualified_for_real_data'] is False
