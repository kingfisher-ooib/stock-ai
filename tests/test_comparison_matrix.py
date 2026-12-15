from collections import Counter
from dataclasses import asdict,replace
from pathlib import Path

import pytest

from stock_ai.backtest.comparison_matrix import build_comparison_matrix
from stock_ai.backtest.swing import SwingConfig

RAW=(Path(__file__).resolve().parents[1]/'config/swing.yaml').read_bytes()


def test_complete_fixed_cross_product_and_reproducibility():
    r=build_comparison_matrix(RAW);slots=r['slots']
    assert len(slots)==450 and len({s['case_id'] for s in slots})==450
    assert Counter(s['period'] for s in slots)==dict.fromkeys(['development','validation','seen_reference'],150)
    assert len({(s['period'],s['universe'],s['profile'],s['method']) for s in slots})==450
    assert all(n==90 for n in Counter(s['method'] for s in slots).values())
    assert all(n==75 for n in Counter(s['universe'] for s in slots).values())
    assert r==build_comparison_matrix(RAW)
    assert r['authorized_runs']==r['pnl_runs']==0 and not r['qualified_for_real_data']
    assert all(s['eligibility']=='NOT_AUDITED' and s['excluded_symbols'] is None for s in slots)


def test_one_factor_profiles_and_baseline_conditions():
    slots=build_comparison_matrix(RAW)['slots'];base=SwingConfig()
    expected=dict(primary=base,cost_zero=replace(base,spread_bps=0,slippage_bps=0),
                  cost_high=replace(base,spread_bps=16,slippage_bps=2),
                  risk_50=replace(base,trade_risk_yen=50),risk_200=replace(base,trade_risk_yen=200))
    for slot in slots:
        assert slot['config']==asdict(expected[slot['profile']])
        assert slot['config']['initial_cash']==100000 and slot['config']['max_position_ratio']==.05
        assert slot['config']['max_positions']==3 and slot['config']['max_holding_days']==5
        assert slot['config']['fee_per_side']==0
        if slot['universe']=='portfolio':
            assert slot['priority']==['1475','1306','1321','1346','2558']
        else:assert slot['priority']==[slot['universe']]


@pytest.mark.parametrize('old,new',[(b'100000',b'200000'),(b'0.05',b'0.5'),
    (b'2024-01-04',b'2024-08-29'),(b'1475',b'9999'),(b'100\n',b'200\n')])
def test_modified_fixed_conditions_refused(old,new):
    modified=RAW.replace(old,new)
    assert modified!=RAW
    with pytest.raises(ValueError,match='SHA'):build_comparison_matrix(modified)


def test_changed_runtime_defaults_refused(monkeypatch):
    import stock_ai.backtest.comparison_matrix as module
    monkeypatch.setattr(module,'SwingConfig',lambda:SwingConfig(trade_risk_yen=200))
    with pytest.raises(ValueError,match='defaults differ'):build_comparison_matrix(RAW)


def test_profiles_agree_with_existing_synthetic_registry():
    from stock_ai.backtest.experiment_v3 import _fixed_profiles
    profiles={s['profile']:s['config'] for s in build_comparison_matrix(RAW)['slots']}
    assert list(profiles.values())==[asdict(c) for c in _fixed_profiles()]


def test_cli_exclusive_and_confined(tmp_path,monkeypatch):
    import importlib.util
    import sys
    script=Path(__file__).resolve().parents[1]/'scripts/build_comparison_matrix.py'
    spec=importlib.util.spec_from_file_location('matrix_cli',script)
    cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
    cli.ROOT=tmp_path
    (tmp_path/'config').mkdir();(tmp_path/'config/swing.yaml').write_bytes(RAW)
    monkeypatch.setattr(sys,'argv',[str(script),'--output','matrix.json'])
    cli.main();saved=(tmp_path/'matrix.json').read_bytes()
    with pytest.raises(FileExistsError):cli.main()
    assert saved==(tmp_path/'matrix.json').read_bytes()
    monkeypatch.setattr(sys,'argv',[str(script),'--output','../escape.json'])
    with pytest.raises(ValueError,match='outside'):cli.main()
