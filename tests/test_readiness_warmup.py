import hashlib,json
import pytest
from test_readiness_audit import bundle
from test_coverage_inventory import inputs
from stock_ai.data.readiness_warmup import audit_readiness_with_warmup
import stock_ai.data.warmup_inventory as warmup


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def run(b,index):
    return audit_readiness_with_warmup(**b,readiness_sha256=sha(b['readiness_path']),
        warmup_index_path=index,warmup_index_sha256=sha(index))


def test_empty_index_preserves_baseline(bundle):
    p=bundle['source_root']/'warm.json';p.write_text('[]')
    r=run(bundle,p)
    assert all(x['warmup_extra_missing']==60 and x['combined_missing_sessions']==64 for x in r['inventory'])
    assert not r['qualified_for_real_data'] and r['pnl_runs_this_audit']==0
    assert r==run(bundle,p)


def test_new_raw_source_changes_only_target(bundle,monkeypatch):
    p=bundle['source_root']/'warm.json';p.write_text('[]')
    before=run(bundle,p);day=before['inventory'][0]['warmup_extra_missing_sessions'][0]
    monkeypatch.setattr(warmup,'audit_jquants_range',lambda *a,**k:dict(period=[day,day],rows=[dict(symbol='1475',date=day,status='raw_ohlcv_available')]))
    p.write_text(json.dumps([dict(format='jquants_range_v1',directory='raw',manifest_sha256='fixture')]))
    after=run(bundle,p)
    assert after['inventory'][0]['warmup_extra_raw_available']==1
    assert after['inventory'][0]['combined_missing_sessions']==63
    assert day not in after['inventory'][0]['warmup_periods']['development']['missing_sessions']
    assert after['inventory'][0]['warmup_periods']['development']['raw_available']==1
    assert after['inventory'][1]['combined_missing_sessions']==64
    assert before['inventory'][0]['combined_missing_sessions']==64


def test_no_trade_record_is_unpriced_even_when_not_missing(bundle,monkeypatch):
    p=bundle['source_root']/'warm.json';p.write_text('[]')
    before=run(bundle,p);day=before['inventory'][0]['warmup_extra_missing_sessions'][0]
    monkeypatch.setattr(warmup,'audit_jquants_range',lambda *a,**k:dict(
        period=[day,day],rows=[dict(symbol='1475',date=day,status='provider_reported_no_trade')]))
    p.write_text(json.dumps([dict(format='jquants_range_v1',directory='raw',manifest_sha256='fixture')]))
    row=run(bundle,p)['inventory'][0]
    assert row['combined_missing_sessions']==63
    assert row['combined_unpriced_count']==64
    assert day in row['warmup_periods']['development']['provider_no_trade_sessions']
    assert day in row['warmup_periods']['development']['unpriced_sessions']
    assert day not in row['warmup_periods']['development']['missing_sessions']
    assert not row['eligible_for_real_pnl']


def test_index_tampering_and_escape_rejected(bundle):
    p=bundle['source_root']/'warm.json';p.write_text('[]');expected=sha(p);p.write_text('[1]')
    with pytest.raises(ValueError,match='SHA'):
        audit_readiness_with_warmup(**bundle,readiness_sha256=sha(bundle['readiness_path']),
            warmup_index_path=p,warmup_index_sha256=expected)
    with pytest.raises(ValueError,match='outside'):
        audit_readiness_with_warmup(**bundle,readiness_sha256=sha(bundle['readiness_path']),
            warmup_index_path='../outside',warmup_index_sha256=expected)


def test_cli_exclusive_and_scoped(bundle,monkeypatch):
    import importlib.util,sys
    from pathlib import Path
    script=Path(__file__).resolve().parents[1]/'scripts/audit_readiness_warmup.py'
    spec=importlib.util.spec_from_file_location('readiness_warm_cli',script);cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    cli.ROOT=bundle['source_root'];warm=cli.ROOT/'warm.json';warm.write_text('[]')
    argv=[str(script),'--readiness-sha256',sha(bundle['readiness_path']),'--warmup-index',str(warm),
          '--warmup-index-sha256',sha(warm),'--as-of',bundle['as_of'],'--output','output.json']
    for key in ('readiness','coverage','config','calendar','snapshot-index'):
        argv.extend(['--'+key,str(bundle[key.replace('-','_')+'_path'])])
    monkeypatch.setattr(sys,'argv',argv);cli.main();output=cli.ROOT/'output.json';original=output.read_bytes()
    with pytest.raises(FileExistsError):cli.main()
    assert output.read_bytes()==original
    argv[argv.index('--output')+1]='../escape.json'
    with pytest.raises(ValueError,match='outside'):cli.main()


def test_real_raw_auditor_rejects_changed_warmup_original(bundle):
    from stock_ai.data.official_inventory import CANDIDATES
    index=bundle['source_root']/'warm.json';index.write_text('[]')
    day=run(bundle,index)['inventory'][0]['warmup_extra_missing_sessions'][0]
    directory=bundle['source_root']/'warmraw';directory.mkdir();requests=[]
    for symbol in CANDIDATES:
        raw=json.dumps({'data':[dict(Code=symbol+'0',Date=day,O=100,H=110,L=90,C=105,Vo=1000,Va=100000)]}).encode()
        f=directory/(symbol+'.json');f.write_bytes(raw)
        requests.append(dict(symbol=symbol,file=f.name,sha256=sha(f),bytes=len(raw),
            url=f'https://api.jquants.com/v2/equities/bars/daily?code={symbol}0&from={day}&to={day}',
            requested_at='2026-11-21T10:00:00Z',observed_at='2026-11-21T10:00:01Z',http_status=200))
    manifest=directory/'manifest.json'
    manifest.write_text(json.dumps(dict(role='jquants_range_snapshot_v1',period=[day,day],requests=requests)))
    index.write_text(json.dumps([dict(format='jquants_range_v1',directory='warmraw',manifest_sha256=sha(manifest))]))
    result=run(bundle,index)
    assert all(r['warmup_extra_raw_available']==1 and r['combined_missing_sessions']==63 for r in result['inventory'])
    (directory/'1475.json').write_text('{}')
    with pytest.raises(ValueError,match='SHA'):run(bundle,index)
