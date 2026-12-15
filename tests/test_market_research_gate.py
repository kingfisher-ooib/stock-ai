import hashlib
import json
from pathlib import Path

import pytest

from stock_ai.backtest import market_research_gate as module
from test_readiness_audit import bundle
from test_coverage_inventory import inputs
from test_corporate_gaps import evidence
from stock_ai.data.official_inventory import CANDIDATES


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def test_price_evidence_binding_rejects_unrelated_or_incomplete_sources(tmp_path):
    price=tmp_path/'price.json';price.write_text('{}')
    entry=dict(format='jquants_range_v1',directory='snapshot',price_evidence='price.json',evidence_sha256=sha(price))
    check=lambda index:module._bind_manual_price_references(root=tmp_path,index=index,
        manual_price_path=price,manual_price_sha256=sha(price))
    assert check([entry])['reference_count']==1
    assert check([dict(format='jquants_range_v1',directory='snapshot')])['status']=='NO_REFERENCES'
    for replacement in (dict(price_evidence='other.json'),dict(evidence_sha256='0'*64),
                        dict(evidence_sha256=None),dict(price_evidence='../outside')):
        with pytest.raises(ValueError):check([{**entry,**replacement}])


@pytest.fixture
def gate_args(bundle,evidence,monkeypatch):
    root=bundle['source_root'];warm=root/'warm.json';warm.write_text('[]')
    code=root/'gate.py';code.write_text('# synthetic test pin\n');monkeypatch.setattr(module,'__file__',str(code))
    legacy=root/'src/stock_ai/backtest/swing.py';legacy.parent.mkdir(parents=True);legacy.write_text('# synthetic legacy pin\n')
    tick_source=root/'tick-original';tick_source.write_bytes(b'synthetic evidence only')
    tick=root/'tick.json';tick.write_text(json.dumps(dict(role='partial_symbol_tick_assignment_not_complete_history',
        created_at='2026-11-20T00:00:00Z',sources=[dict(name='fixture',status=200,path='tick-original',
            sha256=sha(tick_source),bytes=tick_source.stat().st_size,retrieved_at='2026-11-19T00:00:00Z')],
        inventory=[dict(symbol=s,listed=False) for s in CANDIDATES])))
    manual=root/'manual';manual.mkdir();original=manual/'original.pdf';original.write_bytes(b'%PDF- synthetic fixture')
    manifest=manual/'manifest.json';manifest.write_text(json.dumps(dict(role='manual_source_registration_not_price_verification',
        acquisition_method='user_supplied_local_original',qualified_for_backtest=False,original='original.pdf',
        sha256=sha(original),bytes=original.stat().st_size,source_url='https://example.org/original.pdf',
        observed_at_utc='2025-01-01T00:00:00Z',registered_at_utc='2025-01-01T01:00:00Z')))
    prices=manual/'prices.json';prices.write_text(json.dumps(dict(role='partial_official_price_audit',
        qualified_for_backtest=False,source_sha256=sha(original),source_url='https://example.org/original.pdf',
        source_page_count=1,checked_at='2025-01-01T02:00:00Z',acquired_at=None,
        rows=[dict(symbol='1475',date='2024-03-29',pdf_page_one_based=1,visually_checked=True,volume=None,
                   daily_ohlc=dict(open=100,high=110,low=90,close=105))])))
    from stock_ai.backtest.fill_assumption_binding import EXPECTED
    fill=root/'fill.json';fill_value=dict(EXPECTED,registered_at='2026-11-21T00:00:00+00:00')
    fill.write_text(json.dumps(fill_value))
    from stock_ai.backtest.exit_policy_binding import EXPECTED as EXIT_EXPECTED
    exit_policy=root/'exit-policy.json';exit_policy.write_text(json.dumps(dict(
        EXIT_EXPECTED,registered_at='2026-11-21T00:00:00+00:00')))
    from stock_ai.backtest.quantity_action_binding import EXPECTED as QUANTITY_EXPECTED
    quantity_policy=root/'quantity-policy.json';quantity_policy.write_text(json.dumps(dict(
        QUANTITY_EXPECTED,registered_at='2026-11-21T00:00:00+00:00')))
    from stock_ai.backtest.dated_rule_binding import EXPECTED as DATED_RULE_EXPECTED
    dated_rule_policy=root/'dated-rule-policy.json';dated_rule_policy.write_text(json.dumps(dict(
        DATED_RULE_EXPECTED,registered_at='2026-11-21T00:00:00+00:00')))
    from stock_ai.backtest.corporate_distribution_binding import EXPECTED as CORPORATE_POLICY_EXPECTED
    corporate_policy=root/'corporate-policy.json';corporate_policy.write_text(json.dumps(dict(
        CORPORATE_POLICY_EXPECTED,registered_at='2026-11-21T00:00:00+00:00')))
    rakuten=root/'rakuten.json';rakuten.write_text('[]')
    screen_index=root/'rakuten-screen.json';screen_index.write_text('[]')
    aggregate=root/'aggregate.json';aggregate.write_text(json.dumps(dict(
        role='full_period_monthly_aggregate_diagnostic_not_daily_certification',
        fixed_period=['2024-01-04','2026-11-13'],as_of='2026-11-21T00:00:00Z',
        config_sha256=sha(bundle['config_path']),calendar_sha256=sha(bundle['calendar_path']),
        snapshot_index_sha256=sha(bundle['snapshot_index_path']),rakuten_index_sha256=sha(rakuten),
        inventory=[dict(symbol=s,aggregate_differences=0,qualified_for_real_data=False,
            daily_bar_values_independently_verified=False,exceptional_or_intraday_halts_verified=False)
            for s in CANDIDATES],secondary_daily_audit=dict(
            role='full_period_secondary_daily_diagnostic_not_independent_certification',
            inventory=[dict(symbol=s,period=p,daily_values_independently_certified=False)
                for s in CANDIDATES for p in ('development','validation','seen_reference')],
            qualified_for_real_data=False,authorized_runs=0,pnl_runs=0),
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)))
    official_daily_price=root/'official-daily-price.json';official_daily_price.write_text('{}')
    official_volume=root/'official-volume.json';official_volume.write_text('{}')
    official_daily_stock=root/'official-daily-stock.json';official_daily_stock.write_text('{}')
    monkeypatch.setattr(module,'audit_rakuten_readiness',lambda **kwargs:dict(
        role='rakuten_originals_connected_to_existing_audit_not_quality_certification',
        inventory=[dict(symbol=s,fixed_missing_sessions=[],warmup_missing_sessions=[]) for s in CANDIDATES],
        qualified_for_real_data=False,pnl_runs=0))
    monkeypatch.setattr(module,'bind_jpx_daily_price_period_audit',lambda **kwargs:dict(
        status='OFFICIAL_DAILY_PRICE_PERIOD_BOUND_VOLUME_AND_INTRADAY_HALTS_BLOCKED',
        matched_symbol_days=105,volume_certified=False,intraday_halts_certified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0))
    monkeypatch.setattr(module,'bind_volume_product_period_reconciliation',lambda **kwargs:dict(
        status='OFFICIAL_VOLUME_PERIOD_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED',
        daily_volume_independently_certified=False,exceptional_or_intraday_halts_verified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0))
    monkeypatch.setattr(module,'bind_stock_report_audit',lambda **kwargs:dict(
        status='OFFICIAL_DAILY_OHLCV_PARTIAL_PERIOD_BOUND_FULL_PERIOD_AND_HALTS_BLOCKED',
        full_fixed_period_certified=False,intraday_or_exceptional_halts_certified=False,
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0))
    monkeypatch.setattr(module,'build_blocked_parent_plan',lambda **kwargs:dict(
        decisions=[dict(status='EXCLUDED',case_id=str(i)) for i in range(450)],pins=kwargs['pins']))
    return dict(**bundle,readiness_sha256=sha(bundle['readiness_path']),warmup_index_path=warm,
                warmup_index_sha256=sha(warm),distribution_path=evidence[0],distribution_sha256=sha(evidence[0]),
                rakuten_index_path=rakuten,rakuten_index_sha256=sha(rakuten),
                screen_index_path=screen_index,screen_index_sha256=sha(screen_index),
                period_aggregate_path=aggregate,period_aggregate_sha256=sha(aggregate),
                official_daily_price_path=official_daily_price,
                official_daily_price_sha256=sha(official_daily_price),
                official_volume_reconciliation_path=official_volume,
                official_volume_reconciliation_sha256=sha(official_volume),
                official_daily_stock_report_path=official_daily_stock,
                official_daily_stock_report_sha256=sha(official_daily_stock),
                action_path=evidence[1],action_sha256=sha(evidence[1]),tick_path=tick,tick_sha256=sha(tick),
                manual_manifest_path=manifest,manual_manifest_sha256=sha(manifest),
                manual_price_path=prices,manual_price_sha256=sha(prices),
                fill_assumption_path=fill,fill_assumption_sha256=sha(fill),
                exit_policy_path=exit_policy,exit_policy_sha256=sha(exit_policy),
                quantity_action_policy_path=quantity_policy,quantity_action_policy_sha256=sha(quantity_policy),
                dated_rule_policy_path=dated_rule_policy,dated_rule_policy_sha256=sha(dated_rule_policy),
                corporate_distribution_policy_path=corporate_policy,
                corporate_distribution_policy_sha256=sha(corporate_policy),
                parent_id='fixture',output_path='out/report.json')


def test_verified_originals_lead_only_to_persisted_exclusion(gate_args):
    result=module.run_market_research_preflight(**gate_args)
    saved=json.loads((gate_args['source_root']/result['path']).read_text())
    assert result['status']=='ALL_EXCLUDED' and result['excluded_cases']==450
    assert result['pnl_runs']==result['authorized_runs']==0 and not result['qualified_for_real_data']
    assert saved['metrics'] is None and all(r['status']=='EXCLUDED' for r in saved['summary']['inventory'])
    assert all(r['status']=='BLOCKED' for r in saved['diagnostic_findings'])
    assert all(r['assumption_id'] is None for r in saved['diagnostic_findings']
               if r['category'] not in ('execution_cost','execution_fill','execution_exit','capital_quantity',
                                        'execution_rules','corporate_actions','distribution','cash_availability'))
    assert all(r['assumption_id']=='multi_etf_daily_auction_full_fill_v1'
               for r in saved['diagnostic_findings'] if r['category']=='execution_fill')
    assert all(r['assumption_id']=='multi_etf_unresolved_exit_stop_v1'
               for r in saved['diagnostic_findings'] if r['category']=='execution_exit')
    assert all(r['assumption_id']=='multi_etf_frozen_quantity_dated_lot_action_v1'
               for r in saved['diagnostic_findings'] if r['category']=='capital_quantity')
    assert all(r['assumption_id']=='multi_etf_dated_rule_band_state_v1'
               for r in saved['diagnostic_findings'] if r['category']=='execution_rules')
    assert all(r['assumption_id']=='multi_etf_dated_corporate_distribution_forward_v1'
               for r in saved['diagnostic_findings']
               if r['category'] in ('corporate_actions','distribution','cash_availability'))
    assert saved['cost_audit']['reasons']==['fixed_cost_configuration_missing']
    assert saved['registered_cost_binding']['status']=='BLOCKED_MISSING_COST_CONFIG'
    assert saved['registered_fill_binding']['status']=='REGISTERED_FILL_ASSUMPTION_BOUND_NOT_MARKET_CERTIFIED'
    assert saved['registered_exit_binding']['status']=='REGISTERED_UNRESOLVED_EXIT_POLICY_BOUND_NOT_EXECUTION_EVIDENCE'
    assert saved['quantity_action_reconciliation']['status']=='ALL_BLOCKED'
    assert saved['dated_rule_reconciliation']['status']=='ALL_BLOCKED'
    assert saved['registered_dated_rule_binding']['status']=='REGISTERED_DATED_RULE_POLICY_BOUND_NOT_MARKET_CERTIFIED'
    assert saved['period_aggregate_binding']['status']=='PERIOD_AGGREGATE_AUDIT_BOUND_BLOCKED'
    assert (saved['official_volume_reconciliation_binding']['status']
            =='OFFICIAL_VOLUME_PERIOD_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED')
    assert (saved['official_daily_stock_report_binding']['status']
            =='OFFICIAL_DAILY_OHLCV_PARTIAL_PERIOD_BOUND_FULL_PERIOD_AND_HALTS_BLOCKED')
    assert saved['corporate_distribution_reconciliation']['status']=='ALL_BLOCKED'
    assert saved['corporate_distribution_forward_checkpoint']['status']=='FORWARD_START_BLOCKED'
    assert all(r['evidence_ids']==['dated_rule_policy','tick_assignment','rakuten_index']
               for r in saved['diagnostic_findings'] if r['category']=='execution_rules')
    assert saved['rakuten_audit']['inventory'][0]['fixed_missing_sessions']==[]
    assert all(r['evidence_ids']==['readiness','warmup_index','period_aggregate','official_daily_price',
                                   'official_volume_reconciliation','official_daily_stock_report'] for r in saved['diagnostic_findings']
               if r['category']=='ohlcv_warmup')
    assert saved['corporate_audit']['inventory'][0]['known_distribution_rows']==1
    assert saved['corporate_audit']['cash_basis']=='paper_reinvestment'
    assert all('account_cash_available_at_unconfirmed' not in row['event_gaps']
               for row in saved['corporate_audit']['inventory'])
    assert saved['corporate_audit']['inventory'][0]['event_gaps']['paper_reinvestment_assumption_unverified']==1
    assert 'data/tick_assignment_provenance.py' in saved['runtime_code_sha256']
    assert all(not row['qualified_for_real_data'] for row in saved['tick_audit']['rows'])
    assert any(r['category']=='cash_availability'
               and r['evidence_ids']==['corporate_distribution_policy','distribution']
               for r in saved['diagnostic_findings'])
    cash=[r for r in saved['diagnostic_findings'] if r['category']=='cash_availability']
    assert len(cash)==5
    assert all(r['reason_code']=='distribution_dates_or_paper_reinvestment_assumption_unverified' for r in cash)
    with pytest.raises(FileExistsError):module.run_market_research_preflight(**gate_args)


def test_market_preflight_requires_registered_cost_binding(gate_args,monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(module,'yaml',SimpleNamespace(safe_load=lambda raw:{
        'spread_bps':6,'slippage_bps':2,'fee_per_side':0}))
    seen=[]
    def bind(*,config_raw,cost_audit):
        seen.append((config_raw,cost_audit))
        return dict(status='REGISTERED_SCENARIOS_BOUND_NOT_MARKET_CERTIFIED',qualified_for_real_data=False,
                    realized_cost_verified=False,authorized_runs=0,pnl_runs=0)
    monkeypatch.setattr(module,'bind_registered_cost_profiles',bind)
    result=module.run_market_research_preflight(**gate_args)
    saved=json.loads((gate_args['source_root']/result['path']).read_text())
    assert len(seen)==1 and seen[0][1]['status']=='BLOCKED'
    assert saved['registered_cost_binding']['status']=='REGISTERED_SCENARIOS_BOUND_NOT_MARKET_CERTIFIED'
    assert saved['status']=='ALL_EXCLUDED' and saved['authorized_runs']==saved['pnl_runs']==0
    gate_args['output_path']='out/forged.json'
    monkeypatch.setattr(module,'bind_registered_cost_profiles',lambda **kwargs:dict(
        qualified_for_real_data=True,authorized_runs=1,pnl_runs=0))
    with pytest.raises(ValueError,match='blocked cost registration'):
        module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/forged.json').exists()


def test_manual_evidence_only_attributed_to_referenced_candidate(gate_args,monkeypatch):
    monkeypatch.setattr(module,'_bind_manual_price_references',lambda **kwargs:dict(
        status='BOUND',reference_count=1,snapshot_directories=['fixture'],qualified_for_real_data=False))
    result=module.run_market_research_preflight(**gate_args)
    saved=json.loads((gate_args['source_root']/result['path']).read_text())
    rows={r['symbol']:r['evidence_ids'] for r in saved['diagnostic_findings'] if r['category']=='ohlcv_warmup'}
    assert rows['1475']==['readiness','warmup_index','period_aggregate','official_daily_price',
                          'official_volume_reconciliation',
                          'official_daily_stock_report',
                          'manual_manifest','manual_price']
    assert all(ids==['readiness','warmup_index','period_aggregate','official_daily_price',
                     'official_volume_reconciliation','official_daily_stock_report']
               for symbol,ids in rows.items() if symbol!='1475')


def test_bad_or_changed_inputs_cannot_create_release_or_overwrite(gate_args):
    root=gate_args['source_root'];warm=gate_args['warmup_index_path'];warm.write_text('[1]')
    with pytest.raises(ValueError,match='SHA'):module.run_market_research_preflight(**gate_args)
    assert not (root/'out/report.json').exists()
    gate_args['output_path']='../outside.json'
    with pytest.raises(ValueError,match='outside'):module.run_market_research_preflight(**gate_args)


def test_changed_corporate_evidence_blocks_before_report(gate_args):
    gate_args['distribution_path'].write_text('{}')
    with pytest.raises(ValueError,match='SHA'):module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


def test_changed_tick_original_blocks_before_report(gate_args):
    (gate_args['source_root']/'tick-original').write_bytes(b'changed')
    with pytest.raises(ValueError,match='SHA'):module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


def test_changed_manual_original_records_its_failure_stage(gate_args):
    (gate_args['manual_manifest_path'].parent/'original.pdf').write_bytes(b'%PDF- changed')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='manual_price_provenance'
    assert result['pnl_runs']==0 and result['excluded_candidates']==5


def test_changed_fill_assumption_is_recorded_before_any_plan(gate_args):
    gate_args['fill_assumption_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_changed_exit_policy_is_recorded_before_any_plan(gate_args):
    gate_args['exit_policy_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_changed_quantity_action_policy_is_recorded_before_any_plan(gate_args):
    gate_args['quantity_action_policy_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_changed_dated_rule_policy_is_recorded_before_any_plan(gate_args):
    gate_args['dated_rule_policy_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_changed_period_aggregate_is_recorded_before_any_plan(gate_args):
    gate_args['period_aggregate_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_changed_corporate_distribution_policy_is_recorded_before_any_plan(gate_args):
    gate_args['corporate_distribution_policy_path'].write_text('{}')
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT' and result['failed_stage']=='preflight_contract'
    assert result['reason_code']=='input_integrity_or_hash_failed' and result['pnl_runs']==0


def test_rakuten_audit_cannot_self_qualify_or_authorize(gate_args,monkeypatch):
    monkeypatch.setattr(module,'audit_rakuten_readiness',lambda **kwargs:dict(
        inventory=[dict(symbol=s,fixed_missing_sessions=[],warmup_missing_sessions=[]) for s in CANDIDATES],
        qualified_for_real_data=True,pnl_runs=0))
    with pytest.raises(ValueError,match='blocked Rakuten'):module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


@pytest.mark.parametrize('changed_path', ['coverage_path','snapshot_index_path'])
def test_sources_changed_during_plan_are_blocked(gate_args,monkeypatch,changed_path):
    original=module.build_blocked_parent_plan
    def change_during_plan(**kwargs):
        result=original(**kwargs)
        gate_args[changed_path].write_text('{}')
        return result
    monkeypatch.setattr(module,'build_blocked_parent_plan',change_during_plan)
    result=module.preflight_or_record_failure(**gate_args)
    assert result['status']=='BLOCKED_INPUT'
    assert result['reason_code']=='input_integrity_or_hash_failed'
    assert result['excluded_candidates']==5 and result['pnl_runs']==0


def test_failed_source_audit_is_saved_as_exclusion_without_fabricating_slots(gate_args):
    (gate_args['source_root']/'tick-original').write_bytes(b'changed')
    result=module.preflight_or_record_failure(**gate_args)
    saved=json.loads((gate_args['source_root']/result['path']).read_text())
    assert result['status']=='BLOCKED_INPUT' and result['reason_code']=='input_integrity_or_hash_failed'
    assert result['failed_stage']=='tick_and_lot' and saved['failed_stage']=='tick_and_lot'
    assert result['excluded_candidates']==5 and result['excluded_cases'] is None
    assert saved['parent_plan'] is None and saved['metrics'] is None
    assert all(r['status']=='EXCLUDED' and r['metrics'] is None for r in saved['candidates'])
    assert result['authorized_runs']==result['pnl_runs']==0 and not result['qualified_for_real_data']
    with pytest.raises(FileExistsError):module.preflight_or_record_failure(**gate_args)


def test_failed_preflight_cannot_write_outside_workspace(gate_args):
    gate_args['output_path']='../outside.json'
    with pytest.raises(ValueError,match='outside'):module.preflight_or_record_failure(**gate_args)


def test_unreadable_source_records_blocked_stage_without_metrics(gate_args,monkeypatch):
    def unreadable(**kwargs):raise PermissionError('synthetic access denied')
    monkeypatch.setattr(module,'audit_partial_tick_assignment',unreadable)
    result=module.preflight_or_record_failure(**gate_args)
    saved=json.loads((gate_args['source_root']/result['path']).read_text())
    assert saved['failed_stage']=='tick_and_lot' and saved['error_type']=='PermissionError'
    assert saved['metrics'] is None and saved['pnl_runs']==0


def test_changed_auditor_runtime_cannot_create_report(gate_args,monkeypatch):
    calls=iter([{'fixture':'before'},{'fixture':'after'}])
    monkeypatch.setattr(module,'_runtime_hashes',lambda:next(calls))
    with pytest.raises(ValueError,match='runtime code changed'):
        module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


def test_primary_cost_is_audited_as_unconfirmed_not_actual_fill(gate_args,monkeypatch):
    original=module.yaml.safe_load;config_bytes=gate_args['config_path'].read_bytes()
    def add_fixture_costs(raw):
        result=original(raw)
        if raw==config_bytes:result.update(spread_bps=6,slippage_bps=2,fee_per_side=0)
        return result
    monkeypatch.setattr(module.yaml,'safe_load',add_fixture_costs)
    with pytest.raises(ValueError,match='fixed configuration SHA'):
        module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


def test_planned_slot_cannot_bypass_blocked_gate(gate_args,monkeypatch):
    monkeypatch.setattr(module,'build_blocked_parent_plan',lambda **kwargs:dict(decisions=[dict(status='PLANNED')]))
    with pytest.raises(ValueError,match='release unavailable'):module.run_market_research_preflight(**gate_args)
    assert not (gate_args['source_root']/'out/report.json').exists()


def test_cli_executes_verified_blocked_preflight(gate_args,monkeypatch,capsys):
    import importlib.util,sys
    script=Path(__file__).resolve().parents[1]/'scripts/run_market_research_preflight.py'
    spec=importlib.util.spec_from_file_location('market_preflight_cli',script)
    cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    monkeypatch.setattr(cli,'ROOT',gate_args['source_root'])
    argv=[str(script)]
    for name,key in [('readiness','readiness_path'),('readiness-sha256','readiness_sha256'),
            ('coverage','coverage_path'),('config','config_path'),('calendar','calendar_path'),
            ('snapshot-index','snapshot_index_path'),('warmup-index','warmup_index_path'),
            ('warmup-index-sha256','warmup_index_sha256'),('as-of','as_of'),
            ('rakuten-index','rakuten_index_path'),('rakuten-index-sha256','rakuten_index_sha256'),
            ('screen-index','screen_index_path'),('screen-index-sha256','screen_index_sha256'),
            ('period-aggregate','period_aggregate_path'),('period-aggregate-sha256','period_aggregate_sha256'),
            ('official-daily-price','official_daily_price_path'),
            ('official-daily-price-sha256','official_daily_price_sha256'),
            ('official-volume-reconciliation','official_volume_reconciliation_path'),
            ('official-volume-reconciliation-sha256','official_volume_reconciliation_sha256'),
                ('official-daily-stock-report','official_daily_stock_report_path'),
                ('official-daily-stock-report-sha256','official_daily_stock_report_sha256'),
            ('distribution','distribution_path'),('distribution-sha256','distribution_sha256'),
            ('action','action_path'),('action-sha256','action_sha256'),
            ('tick','tick_path'),('tick-sha256','tick_sha256'),
            ('manual-manifest','manual_manifest_path'),('manual-manifest-sha256','manual_manifest_sha256'),
            ('manual-price','manual_price_path'),('manual-price-sha256','manual_price_sha256'),
            ('fill-assumption','fill_assumption_path'),('fill-assumption-sha256','fill_assumption_sha256'),
            ('exit-policy','exit_policy_path'),('exit-policy-sha256','exit_policy_sha256'),
            ('quantity-action-policy','quantity_action_policy_path'),
            ('quantity-action-policy-sha256','quantity_action_policy_sha256'),
            ('dated-rule-policy','dated_rule_policy_path'),
            ('dated-rule-policy-sha256','dated_rule_policy_sha256'),
            ('corporate-distribution-policy','corporate_distribution_policy_path'),
            ('corporate-distribution-policy-sha256','corporate_distribution_policy_sha256'),
            ('parent-id','parent_id'),('output','output_path')]:
        argv.extend(['--'+name,str(gate_args[key])])
    monkeypatch.setattr(sys,'argv',argv);cli.main()
    result=json.loads(capsys.readouterr().out)
    assert result['excluded_cases']==450 and result['pnl_runs']==0
