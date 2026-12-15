"""Fail-closed entry point for market research; currently no market execution."""
import hashlib
import inspect
import json
from pathlib import Path
import yaml

from stock_ai.backtest.blocked_parent_plan import build_blocked_parent_plan
from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.data.jquants_audit import _object
from stock_ai.data.preflight_summary import summarize_blocked_checks, execution_cost_diagnostics
from stock_ai.data.readiness_warmup import audit_readiness_with_warmup
from stock_ai.data.corporate_gaps import inventory_corporate_gaps
from stock_ai.data.tick_assignment_provenance import audit_partial_tick_assignment
from stock_ai.data.manual_price_provenance import audit_manual_price_provenance
from stock_ai.data.rakuten_readiness import audit_rakuten_readiness
from stock_ai.data.period_aggregate_audit import bind_period_aggregate_audit
from stock_ai.data.jpx_daily_price_pdf import bind_jpx_daily_price_period_audit
from stock_ai.data.jpx_volume_product_reconciliation import bind_volume_product_period_reconciliation
from stock_ai.data.jpx_daily_stock_report import bind_stock_report_audit
from stock_ai.backtest.execution_cost_check import audit_execution_cost_assumption,bind_registered_cost_profiles
from stock_ai.backtest.fill_assumption_binding import bind_registered_fill_assumption
from stock_ai.backtest.exit_policy_binding import bind_registered_exit_policy
from stock_ai.backtest.quantity_action_binding import (bind_registered_quantity_action_policy,
                                                        reconcile_quantity_action_audits)
from stock_ai.backtest.dated_rule_binding import (bind_registered_dated_rule_policy,
                                                   reconcile_dated_rule_audits)
from stock_ai.backtest.corporate_distribution_binding import (
    bind_registered_corporate_distribution_policy,build_market_forward_corporate_checkpoint,
    reconcile_corporate_distribution_history)


class _AuditInputError(ValueError):
    def __init__(self,stage,original):
        super().__init__(str(original));self.stage=stage;self.original_type=type(original).__name__


def _audit_input(stage,fn,**kwargs):
    try:return fn(**kwargs)
    except (ValueError,KeyError,TypeError,OSError,UnicodeError) as exc:
        raise _AuditInputError(stage,exc) from exc


def _bind_manual_price_references(*,root,index,manual_price_path,manual_price_sha256):
    """Bind range coverage's claimed price checks to the audited original.

    A provenance audit of an unrelated document cannot authenticate a price
    check used by coverage. Other index formats make no such binding claim.
    """
    root=Path(root).resolve()
    def inside(value):
        path=Path(value)
        path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('price evidence outside workspace')
        return path
    if not isinstance(index,list):raise ValueError('snapshot index must be a list')
    expected=inside(manual_price_path)
    references=[]
    for entry in index:
        if not isinstance(entry,dict):raise ValueError('snapshot entry must be a mapping')
        if entry.get('format')!='jquants_range_v1':continue
        path=entry.get('price_evidence');digest=entry.get('evidence_sha256')
        if path is None and digest is None:continue
        if not isinstance(path,str) or not isinstance(digest,str):
            raise ValueError('incomplete price evidence reference')
        if inside(path)!=expected or digest!=manual_price_sha256:
            raise ValueError('coverage price evidence does not match audited manual price')
        references.append(entry.get('directory'))
    return dict(status='BOUND' if references else 'NO_REFERENCES',reference_count=len(references),
                snapshot_directories=references,qualified_for_real_data=False)


def _runtime_hashes():
    """Fingerprint the executing preflight and its local audit dependencies."""
    package=Path(inspect.getfile(audit_readiness_with_warmup)).resolve().parents[1]
    names=('backtest/market_research_gate.py','backtest/blocked_parent_plan.py',
        'backtest/comparison_matrix.py','backtest/parent_registration.py','backtest/experiment_v3.py',
        'backtest/execution_cost_check.py','backtest/fill_assumption_binding.py','backtest/exit_policy_binding.py',
        'backtest/quantity_action_binding.py',
        'backtest/dated_rule_binding.py',
        'backtest/corporate_distribution_binding.py',
        'backtest/swing.py','data/readiness_warmup.py','data/readiness_audit.py',
        'data/warmup_inventory.py','data/coverage_inventory.py','data/corporate_gaps.py',
        'data/tick_assignment_provenance.py','data/preflight_summary.py','data/official_inventory.py',
        'data/market_calendar.py','data/jquants_range.py','data/jquants_audit.py','data/multi_etf.py',
        'data/market_preflight.py','data/swing_v3_schema.py','data/signal_history.py','data/manual_price_provenance.py',
        'data/period_aggregate_audit.py','data/multi_etf_monthly_audit.py','data/jpx_daily_price_pdf.py',
        'data/jpx_volume_product_reconciliation.py','data/jpx_daily_stock_report.py')
    names=names+('data/rakuten_readiness.py','data/rakuten_screen_audit.py')
    return {name:hashlib.sha256((package/name).read_bytes()).hexdigest() for name in names}


def run_market_research_preflight(*,source_root,readiness_path,readiness_sha256,coverage_path,
        config_path,calendar_path,snapshot_index_path,warmup_index_path,warmup_index_sha256,
        rakuten_index_path,rakuten_index_sha256,
        period_aggregate_path,period_aggregate_sha256,
        distribution_path,distribution_sha256,action_path,action_sha256,tick_path,tick_sha256,
        manual_manifest_path,manual_manifest_sha256,manual_price_path,manual_price_sha256,
        fill_assumption_path,fill_assumption_sha256,exit_policy_path,exit_policy_sha256,
        quantity_action_policy_path,quantity_action_policy_sha256,
        dated_rule_policy_path,dated_rule_policy_sha256,
        corporate_distribution_policy_path,corporate_distribution_policy_sha256,
        as_of,parent_id,output_path,screen_index_path=None,screen_index_sha256=None,
        official_daily_price_path=None,official_daily_price_sha256=None,
        official_volume_reconciliation_path=None,official_volume_reconciliation_sha256=None,
        official_daily_stock_report_path=None,official_daily_stock_report_sha256=None):
    """Re-audit original inputs and save all exclusions without invoking an engine.

    This API is exclusively a blocked preflight, not a positive market release
    path. A future market runner must explicitly adopt an authenticated gate.
    Existing synthetic and legacy APIs are unchanged.
    """
    root=Path(source_root).resolve();runtime_before=_runtime_hashes()
    def inside(value):
        path=Path(value);path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('path outside workspace')
        return path
    out=inside(output_path)
    if out.exists():raise FileExistsError('select a new output version')
    audited=_audit_input('daily_and_warmup',audit_readiness_with_warmup,source_root=root,readiness_path=readiness_path,
        readiness_sha256=readiness_sha256,coverage_path=coverage_path,config_path=config_path,
        calendar_path=calendar_path,snapshot_index_path=snapshot_index_path,
        warmup_index_path=warmup_index_path,warmup_index_sha256=warmup_index_sha256,as_of=as_of)
    if (audited.get('qualified_for_real_data') is not False or audited.get('pnl_runs_this_audit')!=0
            or [r['symbol'] for r in audited['inventory']]!=list(CANDIDATES)):
        raise ValueError('blocked original-source audit required')
    coverage_record=json.loads(verified_bytes(inside(coverage_path),audited['coverage_sha256']),object_pairs_hook=_object)
    rakuten=_audit_input('rakuten_daily_and_warmup',audit_rakuten_readiness,source_root=root,
        config_path=config_path,config_sha256=coverage_record['config_sha256'],calendar_path=calendar_path,
        calendar_sha256=coverage_record['calendar_sha256'],snapshot_index_path=snapshot_index_path,
        snapshot_index_sha256=coverage_record['snapshot_index_sha256'],rakuten_index_path=rakuten_index_path,
        rakuten_index_sha256=rakuten_index_sha256,as_of=as_of,
        screen_index_path=screen_index_path,screen_index_sha256=screen_index_sha256)
    if (rakuten.get('qualified_for_real_data') is not False or rakuten.get('pnl_runs')!=0
            or [row.get('symbol') for row in rakuten.get('inventory',[])]!=list(CANDIDATES)):
        raise ValueError('blocked Rakuten source audit required')
    aggregate_raw=verified_bytes(inside(period_aggregate_path),period_aggregate_sha256)
    aggregate_binding=_audit_input('period_aggregate_binding',bind_period_aggregate_audit,
        raw=aggregate_raw,sha256=period_aggregate_sha256,as_of=as_of,
        expected_hashes=dict(config_sha256=coverage_record['config_sha256'],
            calendar_sha256=coverage_record['calendar_sha256'],
            snapshot_index_sha256=coverage_record['snapshot_index_sha256'],
            rakuten_index_sha256=rakuten_index_sha256))
    if (aggregate_binding.get('status')!='PERIOD_AGGREGATE_AUDIT_BOUND_BLOCKED'
            or aggregate_binding.get('qualified_for_real_data') is not False
            or aggregate_binding.get('authorized_runs')!=0 or aggregate_binding.get('pnl_runs')!=0):
        raise ValueError('blocked period aggregate audit binding required')
    if (official_daily_price_path is None) != (official_daily_price_sha256 is None):
        raise ValueError('official daily price path and hash must be supplied together')
    official_daily_price = None
    if official_daily_price_path is not None:
        official_daily_price = _audit_input('official_daily_price_binding',bind_jpx_daily_price_period_audit,
            source_root=root,audit_path=official_daily_price_path,
            audit_sha256=official_daily_price_sha256,as_of=as_of)
        if (official_daily_price.get('status')!='OFFICIAL_DAILY_PRICE_PERIOD_BOUND_VOLUME_AND_INTRADAY_HALTS_BLOCKED'
                or official_daily_price.get('qualified_for_real_data') is not False
                or official_daily_price.get('authorized_runs')!=0
                or official_daily_price.get('pnl_runs')!=0):
            raise ValueError('blocked official daily price binding required')
    if ((official_volume_reconciliation_path is None)
            != (official_volume_reconciliation_sha256 is None)):
        raise ValueError('official volume reconciliation path and hash must be supplied together')
    official_volume_reconciliation = None
    if official_volume_reconciliation_path is not None:
        official_volume_reconciliation = _audit_input('official_volume_reconciliation_binding',
            bind_volume_product_period_reconciliation,source_root=root,
            audit_path=official_volume_reconciliation_path,
            audit_sha256=official_volume_reconciliation_sha256,as_of=as_of)
        if (official_volume_reconciliation.get('status')
                != 'OFFICIAL_VOLUME_PERIOD_PRODUCTS_BOUND_DAILY_VOLUME_BLOCKED'
                or official_volume_reconciliation.get('qualified_for_real_data') is not False
                or official_volume_reconciliation.get('authorized_runs')!=0
                or official_volume_reconciliation.get('pnl_runs')!=0):
            raise ValueError('blocked official volume reconciliation binding required')
    if ((official_daily_stock_report_path is None)
            != (official_daily_stock_report_sha256 is None)):
        raise ValueError('official daily stock report path and hash must be supplied together')
    official_daily_stock_report = None
    if official_daily_stock_report_path is not None:
        official_daily_stock_report = _audit_input('official_daily_stock_report_binding',
            bind_stock_report_audit,source_root=root,audit_path=official_daily_stock_report_path,
            audit_sha256=official_daily_stock_report_sha256,as_of=as_of)
        if (official_daily_stock_report.get('status')
                != 'OFFICIAL_DAILY_OHLCV_PARTIAL_PERIOD_BOUND_FULL_PERIOD_AND_HALTS_BLOCKED'
                or official_daily_stock_report.get('qualified_for_real_data') is not False
                or official_daily_stock_report.get('authorized_runs') != 0
                or official_daily_stock_report.get('pnl_runs') != 0):
            raise ValueError('blocked official daily stock report binding required')
    corporate=_audit_input('corporate_and_distributions',inventory_corporate_gaps,root=root,distribution_path=distribution_path,
        distribution_sha256=distribution_sha256,action_path=action_path,action_sha256=action_sha256,as_of=as_of,
        cash_basis='paper_reinvestment')
    if (corporate.get('qualified_for_real_data') is not False or corporate.get('pnl_runs')!=0
            or [r['symbol'] for r in corporate['inventory']]!=list(CANDIDATES)):
        raise ValueError('blocked corporate evidence audit required')
    corporate_policy_raw=verified_bytes(inside(corporate_distribution_policy_path),
                                        corporate_distribution_policy_sha256)
    corporate_binding=_audit_input('registered_corporate_distribution_binding',
        bind_registered_corporate_distribution_policy,raw=corporate_policy_raw,
        sha256=corporate_distribution_policy_sha256,as_of=as_of)
    corporate_reconciliation=_audit_input('corporate_distribution_reconciliation',
        reconcile_corporate_distribution_history,binding=corporate_binding,corporate_audit=corporate)
    corporate_forward_checkpoint=_audit_input('corporate_distribution_forward_checkpoint',
        build_market_forward_corporate_checkpoint,binding=corporate_binding,
        reconciliation=corporate_reconciliation)
    if (corporate_reconciliation.get('status')!='ALL_BLOCKED'
            or corporate_forward_checkpoint.get('status')!='FORWARD_START_BLOCKED'
            or corporate_forward_checkpoint.get('state_mutations')!=0
            or corporate_forward_checkpoint.get('pnl_runs')!=0):
        raise ValueError('blocked corporate/distribution forward checkpoint required')
    tick=_audit_input('tick_and_lot',audit_partial_tick_assignment,root=root,path=tick_path,sha256=tick_sha256,as_of=as_of)
    if tick.get('qualified_for_real_data') is not False or tick.get('pnl_runs')!=0:
        raise ValueError('blocked tick assignment audit required')
    manual=_audit_input('manual_price_provenance',audit_manual_price_provenance,root=root,
        manifest_path=manual_manifest_path,manifest_sha256=manual_manifest_sha256,
        price_audit_path=manual_price_path,price_audit_sha256=manual_price_sha256,as_of=as_of)
    if manual.get('qualified_for_real_data') is not False or manual.get('pnl_runs')!=0:
        raise ValueError('blocked manual price provenance audit required')
    coverage=json.loads(verified_bytes(inside(coverage_path),audited['coverage_sha256']),object_pairs_hook=_object)
    index=json.loads(verified_bytes(inside(snapshot_index_path),coverage['snapshot_index_sha256']),object_pairs_hook=_object)
    manual_binding=_audit_input('manual_price_binding',_bind_manual_price_references,root=root,index=index,
        manual_price_path=manual_price_path,manual_price_sha256=manual_price_sha256)
    fill_raw=verified_bytes(inside(fill_assumption_path),fill_assumption_sha256)
    fill_binding=_audit_input('registered_fill_binding',bind_registered_fill_assumption,
                              raw=fill_raw,sha256=fill_assumption_sha256,as_of=as_of)
    if (fill_binding.get('qualified_for_real_data') is not False or fill_binding.get('authorized_runs')!=0
            or fill_binding.get('pnl_runs')!=0 or fill_binding.get('unsupported_action')!='stop_without_metrics'):
        raise ValueError('blocked registered fill binding required')
    exit_raw=verified_bytes(inside(exit_policy_path),exit_policy_sha256)
    exit_binding=_audit_input('registered_exit_binding',bind_registered_exit_policy,
                              raw=exit_raw,sha256=exit_policy_sha256,as_of=as_of)
    if (exit_binding.get('qualified_for_real_data') is not False or exit_binding.get('authorized_runs')!=0
            or exit_binding.get('pnl_runs')!=0 or exit_binding.get('retain_pre_event_state') is not True
            or exit_binding.get('metrics_on_unresolved') is not None):
        raise ValueError('blocked registered exit policy required')
    quantity_raw=verified_bytes(inside(quantity_action_policy_path),quantity_action_policy_sha256)
    quantity_binding=_audit_input('registered_quantity_action_binding',bind_registered_quantity_action_policy,
        raw=quantity_raw,sha256=quantity_action_policy_sha256,as_of=as_of)
    quantity_reconciliation=_audit_input('quantity_action_reconciliation',reconcile_quantity_action_audits,
        binding=quantity_binding,tick_audit=tick,corporate_audit=corporate)
    if (quantity_binding.get('qualified_for_real_data') is not False
            or quantity_reconciliation.get('status')!='ALL_BLOCKED'
            or quantity_reconciliation.get('authorized_runs')!=0 or quantity_reconciliation.get('pnl_runs')!=0):
        raise ValueError('blocked quantity/action reconciliation required')
    dated_rule_raw=verified_bytes(inside(dated_rule_policy_path),dated_rule_policy_sha256)
    dated_rule_binding=_audit_input('registered_dated_rule_binding',bind_registered_dated_rule_policy,
        raw=dated_rule_raw,sha256=dated_rule_policy_sha256,as_of=as_of)
    dated_rule_reconciliation=_audit_input('dated_rule_reconciliation',reconcile_dated_rule_audits,
        binding=dated_rule_binding,tick_audit=tick,rakuten_audit=rakuten)
    if (dated_rule_binding.get('qualified_for_real_data') is not False
            or dated_rule_reconciliation.get('status')!='ALL_BLOCKED'
            or dated_rule_reconciliation.get('authorized_runs')!=0
            or dated_rule_reconciliation.get('pnl_runs')!=0):
        raise ValueError('blocked dated-rule reconciliation required')
    config_raw=verified_bytes(inside(config_path),coverage['config_sha256'])
    settings=yaml.safe_load(config_raw)
    if not isinstance(settings,dict):raise ValueError('research configuration mapping required')
    cost_fields=('spread_bps','slippage_bps','fee_per_side')
    if all(field in settings for field in cost_fields):
        cost_audit=audit_execution_cost_assumption(assumption_id='registered_primary_cost_assumption',
            spread_bps=settings['spread_bps'],slippage_bps=settings['slippage_bps'],fee_yen=settings['fee_per_side'],
            evidence_ids=[],fee_status='unconfirmed',execution_evidence_status='unconfirmed')
        cost_binding=_audit_input('registered_cost_binding',bind_registered_cost_profiles,
                                  config_raw=config_raw,cost_audit=cost_audit)
        if (cost_binding.get('qualified_for_real_data') is not False or cost_binding.get('authorized_runs')!=0
                or cost_binding.get('pnl_runs')!=0):
            raise ValueError('blocked cost registration binding required')
    else:
        cost_audit=dict(assumption_id='registered_primary_cost_assumption',status='BLOCKED',
            reasons=['fixed_cost_configuration_missing'],realized_cost_verified=False,
            actual_allocation='unconfirmed',qualified_for_real_data=False)
        cost_binding=dict(status='BLOCKED_MISSING_COST_CONFIG',qualified_for_real_data=False,
                          realized_cost_verified=False,authorized_runs=0,pnl_runs=0)
    checks=[]
    for row in rakuten['inventory']:
        raw_complete=not row['fixed_missing_sessions'] and not row['warmup_missing_sessions']
        checks.append(dict(symbol=row['symbol'],category='ohlcv_warmup',status='BLOCKED',
            reason_code=('raw_present_but_identity_adjustment_volume_calendar_halts_unverified' if raw_complete
                         else 'raw_fixed_or_warmup_sessions_missing')))
    corporate_by_symbol={row['symbol']:row for row in corporate_reconciliation['inventory']}
    for row in corporate['inventory']:
        reconciled=corporate_by_symbol[row['symbol']]
        if reconciled['status']!='BLOCKED':raise ValueError('blocked corporate history required')
        for category,reason in (('corporate_actions','complete_dated_action_and_lot_history_not_certified'),
                                ('distribution','complete_dated_distribution_terms_not_certified'),
                                # A paper study needs dated distributions and a
                                # registered reinvestment assumption, not a real
                                # brokerage account's cash receipt.
                                ('cash_availability','distribution_dates_or_paper_reinvestment_assumption_unverified')):
            checks.append(dict(symbol=row['symbol'],category=category,status='BLOCKED',reason_code=reason))
        checks.append(execution_cost_diagnostics(row['symbol'],cost_audit))
        checks.append(dict(symbol=row['symbol'],category='execution_fill',status='BLOCKED',
            reason_code='actual_allocation_and_order_acceptance_unverified'))
        checks.append(dict(symbol=row['symbol'],category='execution_exit',status='BLOCKED',
            reason_code='actual_exit_outcome_and_reexecution_unverified'))
    for row in quantity_reconciliation['inventory']:
        checks.append(dict(symbol=row['symbol'],category='capital_quantity',status='BLOCKED',
                           reason_code=';'.join(row['reason_codes'])))
    for row in tick['rows']:
        checks.append(dict(symbol=row['symbol'],category='lot_history',status='BLOCKED',reason_code=row['reason_code']))
    for row in dated_rule_reconciliation['inventory']:
        checks.append(dict(symbol=row['symbol'],category='execution_rules',status='BLOCKED',
                           reason_code='dated_tick_band_and_operational_states_not_certified'))
    summary=summarize_blocked_checks(checks)
    files=[('config','input',inside(config_path)),('readiness','evidence',inside(readiness_path)),
           ('coverage','evidence',inside(coverage_path)),('snapshot_index','evidence',inside(snapshot_index_path)),
           ('warmup_index','evidence',inside(warmup_index_path)),('gate','code',Path(__file__).resolve()),
           ('rakuten_index','evidence',inside(rakuten_index_path)),
           ('period_aggregate','evidence',inside(period_aggregate_path)),
           ('legacy_swing','code',inside('src/stock_ai/backtest/swing.py')),
           ('distribution','evidence',inside(distribution_path)),('corporate_actions','evidence',inside(action_path)),
           ('tick_assignment','evidence',inside(tick_path)),('manual_manifest','evidence',inside(manual_manifest_path)),
           ('manual_price','evidence',inside(manual_price_path)),
           ('fill_assumption','input',inside(fill_assumption_path)),
           ('exit_policy','input',inside(exit_policy_path)),
           ('quantity_action_policy','input',inside(quantity_action_policy_path)),
           ('dated_rule_policy','input',inside(dated_rule_policy_path)),
           ('corporate_distribution_policy','input',inside(corporate_distribution_policy_path))]
    if screen_index_path is not None:
        if screen_index_sha256 is None:
            raise ValueError('screen index hash required')
        files.append(('rakuten_screen_index','evidence',inside(screen_index_path)))
    if official_daily_price_path is not None:
        files.append(('official_daily_price','evidence',inside(official_daily_price_path)))
    if official_volume_reconciliation_path is not None:
        files.append(('official_volume_reconciliation','evidence',inside(official_volume_reconciliation_path)))
    if official_daily_stock_report_path is not None:
        files.append(('official_daily_stock_report','evidence',inside(official_daily_stock_report_path)))
    pins=[]
    for pin_id,role,path in files:
        if not path.is_relative_to(root):
            raise ValueError('gate code must reside in workspace')
        pins.append(dict(pin_id=pin_id,role=role,path=str(path.relative_to(root)),
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    by_id={p['pin_id']:p['sha256'] for p in pins}
    expected=dict(config=coverage['config_sha256'],readiness=readiness_sha256,
                  coverage=audited['coverage_sha256'],snapshot_index=coverage['snapshot_index_sha256'],
                  warmup_index=warmup_index_sha256,
                  rakuten_index=rakuten_index_sha256,
                  period_aggregate=period_aggregate_sha256,
                  distribution=distribution_sha256,corporate_actions=action_sha256,tick_assignment=tick_sha256,
                  manual_manifest=manual_manifest_sha256,manual_price=manual_price_sha256,
                  fill_assumption=fill_assumption_sha256,exit_policy=exit_policy_sha256,
                  quantity_action_policy=quantity_action_policy_sha256,
                  dated_rule_policy=dated_rule_policy_sha256,
                  corporate_distribution_policy=corporate_distribution_policy_sha256)
    if screen_index_path is not None:
        expected['rakuten_screen_index']=screen_index_sha256
    if official_daily_price_path is not None:
        expected['official_daily_price']=official_daily_price_sha256
    if official_volume_reconciliation_path is not None:
        expected['official_volume_reconciliation']=official_volume_reconciliation_sha256
    if official_daily_stock_report_path is not None:
        expected['official_daily_stock_report']=official_daily_stock_report_sha256
    if any(by_id[k]!=v for k,v in expected.items()):
        raise ValueError('preflight inputs changed during audit')
    plan=build_blocked_parent_plan(config_raw=config_raw,parent_id=parent_id,
                                   pins=pins,checks=checks)
    if (summary['status']!='ALL_EXCLUDED' or any(d['status']!='EXCLUDED' for d in plan['decisions'])):
        raise ValueError('market research release unavailable')
    # The plan must describe the same coverage and source index that were
    # audited, including if either is replaced during plan construction.
    verified_bytes(inside(coverage_path),audited['coverage_sha256'])
    verified_bytes(inside(snapshot_index_path),coverage['snapshot_index_sha256'])
    if _runtime_hashes()!=runtime_before:raise ValueError('preflight runtime code changed during audit')
    detailed=[]
    # A separately audited manual document is relevant only when the audited
    # source index actually references it and it includes this candidate.
    manual_symbols={row['symbol'] for row in manual.get('rows',[])}
    for row in summary['inventory']:
        for finding in row['findings']:
            evidence=({'ohlcv_warmup':['readiness','warmup_index','period_aggregate']
                                       +(['official_daily_price'] if official_daily_price is not None else []),
                       'corporate_actions':['corporate_distribution_policy','corporate_actions'],
                       'distribution':['corporate_distribution_policy','distribution'],
                       'cash_availability':['corporate_distribution_policy','distribution'],
                       'execution_cost':['config'], 'lot_history':['tick_assignment'],
                       'execution_rules':['dated_rule_policy','tick_assignment','rakuten_index'],
                       'execution_fill':['fill_assumption'],
                       'execution_exit':['exit_policy'],
                       'capital_quantity':['quantity_action_policy','tick_assignment','corporate_actions']}
                      .get(finding['category'],[]))
            if finding['category']=='ohlcv_warmup' and official_volume_reconciliation is not None:
                evidence+=['official_volume_reconciliation']
            if finding['category']=='ohlcv_warmup' and official_daily_stock_report is not None:
                evidence+=['official_daily_stock_report']
            if (finding['category']=='ohlcv_warmup' and manual_binding['status']=='BOUND'
                    and row['symbol'] in manual_symbols):
                evidence+=['manual_manifest','manual_price']
            detailed.append(dict(symbol=row['symbol'],category=finding['category'],status='BLOCKED',
                                 reason_code=finding['reason_code'],evidence_ids=evidence,
                                 assumption_id=(cost_audit['assumption_id'] if finding['category']=='execution_cost'
                                     else fill_binding['assumption_id'] if finding['category']=='execution_fill'
                                     else exit_binding['policy_id'] if finding['category']=='execution_exit'
                                     else quantity_binding['policy_id'] if finding['category']=='capital_quantity'
                                     else dated_rule_binding['policy_id'] if finding['category']=='execution_rules'
                                     else corporate_binding['policy_id'] if finding['category'] in
                                         ('corporate_actions','distribution','cash_availability') else None)))
    result=dict(schema='stock-ai-market-research-preflight-1',status='ALL_EXCLUDED',as_of=audited['as_of'],
        original_audit=audited,rakuten_audit=rakuten,corporate_audit=corporate,tick_audit=tick,manual_price_audit=manual,
        period_aggregate_binding=aggregate_binding,
        official_daily_price_binding=official_daily_price,
        official_volume_reconciliation_binding=official_volume_reconciliation,
        official_daily_stock_report_binding=official_daily_stock_report,
        manual_price_binding=manual_binding,
        cost_audit=cost_audit,registered_cost_binding=cost_binding,registered_fill_binding=fill_binding,
        registered_exit_binding=exit_binding,
        registered_quantity_action_binding=quantity_binding,quantity_action_reconciliation=quantity_reconciliation,
        registered_dated_rule_binding=dated_rule_binding,dated_rule_reconciliation=dated_rule_reconciliation,
        registered_corporate_distribution_binding=corporate_binding,
        corporate_distribution_reconciliation=corporate_reconciliation,
        corporate_distribution_forward_checkpoint=corporate_forward_checkpoint,
        summary=summary,parent_plan=plan,
        runtime_code_sha256=runtime_before,
        diagnostic_findings=detailed,
        exclusion_reason='market_release_contract_and_evidence_unverified',
        metrics=None,authorized_runs=0,pnl_runs=0,qualified_for_real_data=False,
        limitations=['This entry point cannot execute real-market backtests',
                     'Legacy and synthetic APIs are not converted into market execution paths'])
    out.parent.mkdir(parents=True,exist_ok=True)
    _write_new(out,result)
    return dict(status=result['status'],path=str(out.relative_to(root)),
                sha256=hashlib.sha256(out.read_bytes()).hexdigest(),excluded_cases=len(plan['decisions']),
                authorized_runs=0,pnl_runs=0,qualified_for_real_data=False)


def preflight_or_record_failure(**kwargs):
    """Persist an explicit blocked result if input validation cannot finish.

    An invalid audit never grants a PASS. No comparison slots are invented when
    the fixed plan itself was not revalidated. The underlying implementation
    remains available to callers who prefer an exception and no output.
    """
    root=Path(kwargs['source_root']).resolve();value=Path(kwargs['output_path'])
    out=(root/value).resolve() if not value.is_absolute() else value.resolve()
    if not out.is_relative_to(root):raise ValueError('path outside workspace')
    if out.exists():raise FileExistsError('select a new output version')
    try:
        return run_market_research_preflight(**kwargs)
    except (ValueError,KeyError,TypeError,FileNotFoundError,UnicodeError) as exc:
        message=str(exc)
        if 'SHA' in message or 'hash' in message.lower():reason='input_integrity_or_hash_failed'
        elif 'outside' in message:reason='input_path_outside_workspace'
        elif 'not available' in message or 'after' in message or 'timing' in message:
            reason='input_time_or_availability_failed'
        else:reason='input_audit_or_contract_failed'
        stage=exc.stage if isinstance(exc,_AuditInputError) else 'preflight_contract'
        error_type=exc.original_type if isinstance(exc,_AuditInputError) else type(exc).__name__
        result=dict(schema='stock-ai-market-research-failure-1',status='BLOCKED_INPUT',
            reason_code=reason,failed_stage=stage,error_type=error_type,
            candidates=[dict(symbol=s,status='EXCLUDED',reason_code=reason,metrics=None) for s in CANDIDATES],
            parent_plan=None,parent_plan_reason='fixed_comparison_not_fully_validated',metrics=None,
            authorized_runs=0,pnl_runs=0,qualified_for_real_data=False)
        out.parent.mkdir(parents=True,exist_ok=True)
        _write_new(out,result)
        return dict(status='BLOCKED_INPUT',reason_code=reason,failed_stage=stage,path=str(out.relative_to(root)),
            sha256=hashlib.sha256(out.read_bytes()).hexdigest(),excluded_candidates=len(CANDIDATES),
            excluded_cases=None,authorized_runs=0,pnl_runs=0,qualified_for_real_data=False)
