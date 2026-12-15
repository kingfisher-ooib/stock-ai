import hashlib,json
from copy import deepcopy
import pytest
from test_readiness_audit import bundle
from test_coverage_inventory import inputs
from stock_ai.data.warmup_inventory import inventory_extra_warmup
import stock_ai.data.warmup_inventory as mod


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def run(b,**kw):
    args=dict(source_root=b['source_root'],config_path=b['config_path'],config_sha256=sha(b['config_path']),
              calendar_path=b['calendar_path'],calendar_sha256=sha(b['calendar_path']),fixed_snapshots=[],
              warmup_snapshots=[],as_of=b['as_of'])
    args.update(kw);return inventory_extra_warmup(**args)


def test_no_registered_warmup_is_missing_not_inferred(bundle):
    r=run(bundle)
    assert not r['qualified_for_real_data'] and r['pnl_runs']==0
    assert all(x['extra_required']==60 and len(x['extra_missing_sessions'])==60 for x in r['inventory'])


def test_new_original_reduces_only_its_symbol_and_day(bundle,monkeypatch):
    first=run(bundle)['inventory'][0]['extra_missing_sessions'][0]
    monkeypatch.setattr(mod,'audit_jquants_range',lambda *a,**k:dict(period=[first,first],rows=[dict(symbol='1475',date=first,status='raw_ohlcv_available')]))
    spec=dict(format='jquants_range_v1',directory='raw',manifest_sha256='fixture')
    r=run(bundle,warmup_snapshots=[spec])
    assert r['inventory'][0]['extra_raw_available']==1 and len(r['inventory'][0]['extra_missing_sessions'])==59
    assert r['inventory'][1]['extra_raw_available']==0


def test_no_trade_separate_and_not_fabricated_price(bundle,monkeypatch):
    first=run(bundle)['inventory'][0]['extra_missing_sessions'][0]
    monkeypatch.setattr(mod,'audit_jquants_range',lambda *a,**k:dict(period=[first,first],rows=[dict(symbol='1475',date=first,status='provider_reported_no_trade')]))
    spec=dict(format='jquants_range_v1',directory='raw',manifest_sha256='fixture')
    row=run(bundle,warmup_snapshots=[spec])['inventory'][0]
    assert row['extra_raw_available']==0 and row['extra_provider_no_trade_sessions']==[first]
    assert row['combined_unpriced']==row['combined_missing']+1


def test_fixed_period_no_trade_remains_unpriced(bundle,monkeypatch):
    original=mod.inventory_coverage
    def inventory(**kwargs):
        result=original(**kwargs)
        item=result['inventory']['1475']
        day=item['raw_missing_sessions'].pop()
        item['provider_no_trade_sessions'].append(day)
        return result
    monkeypatch.setattr(mod,'inventory_coverage',inventory)
    row=run(bundle)['inventory'][0]
    assert len(row['fixed_provider_no_trade_sessions'])==1
    assert row['combined_unpriced']==row['combined_missing']+1


def test_duplicate_and_outside_sources_rejected(bundle,monkeypatch):
    first=run(bundle)['inventory'][0]['extra_missing_sessions'][0]
    monkeypatch.setattr(mod,'audit_jquants_range',lambda *a,**k:dict(period=[first,first],rows=[dict(symbol='1475',date=first,status='raw_ohlcv_available')]))
    spec=dict(format='jquants_range_v1',directory='raw',manifest_sha256='fixture')
    with pytest.raises(ValueError,match='duplicate'):run(bundle,warmup_snapshots=[spec,spec])
    with pytest.raises(ValueError,match='outside repository'):run(bundle,warmup_snapshots=[dict(spec,directory='../outside')])


def test_rehashed_or_changed_calendar_not_accepted(bundle):
    bundle['calendar_path'].write_text('{}')
    with pytest.raises((ValueError,KeyError)):run(bundle)


def test_cli_prevents_rewriting_and_unpinned_indexes(bundle,monkeypatch):
    import importlib.util,sys
    from pathlib import Path
    script=Path(__file__).resolve().parents[1]/'scripts/inventory_extra_warmup.py'
    spec=importlib.util.spec_from_file_location('warm_cli',script);cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    cli.ROOT=bundle['source_root'];empty=bundle['source_root']/'empty.json';empty.write_text('[]')
    args=[str(script),'--config',str(bundle['config_path']),'--config-sha256',sha(bundle['config_path']),
          '--calendar',str(bundle['calendar_path']),'--calendar-sha256',sha(bundle['calendar_path']),
          '--fixed-index',str(empty),'--fixed-index-sha256',sha(empty),
          '--warmup-index',str(empty),'--warmup-index-sha256',sha(empty),
          '--as-of',bundle['as_of'],'--output','out.json']
    monkeypatch.setattr(sys,'argv',args);cli.main()
    output=bundle['source_root']/'out.json';before=output.read_bytes()
    with pytest.raises(FileExistsError):cli.main()
    assert output.read_bytes()==before
    args[args.index('--output')+1]='../escape.json'
    with pytest.raises(ValueError,match='outside'):cli.main()
