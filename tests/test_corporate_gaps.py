import hashlib,json
from pathlib import Path
import pytest
from stock_ai.data.corporate_gaps import inventory_corporate_gaps
from stock_ai.data.official_inventory import CANDIDATES


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def evidence(tmp_path):
    d=dict(role='partial_multiyear_distribution_evidence_not_trade_input',recorded_at='2026-11-01T00:00:00Z',qualified_for_backtest=False,
           rows=[dict(symbol='1475',period_label='2025-01',quoted_amount_yen='100',quoted_units='10',yen_per_unit_at_event='10',qualified_for_backtest=False)])
    a=dict(role='partial_corporate_action_evidence_not_backtest_input',created_at='2026-11-01T00:00:00Z',no_pnl=True,rows=[dict(symbol=s,actions_complete=False) for s in CANDIDATES])
    dp=tmp_path/'d.json';ap=tmp_path/'a.json';dp.write_text(json.dumps(d));ap.write_text(json.dumps(a))
    return dp,ap,tmp_path


def run(e):
    d,a,root=e
    return inventory_corporate_gaps(root=root,distribution_path=d,distribution_sha256=sha(d),action_path=a,action_sha256=sha(a),as_of='2026-11-25T00:00:00Z')


def test_unknown_is_not_zero_or_complete(evidence):
    r=run(evidence);row=r['inventory'][0]
    assert row['event_gaps']['historical_amount_availability_unconfirmed']==1
    assert row['event_gaps']['account_cash_available_at_unconfirmed']==1
    assert 'action_history_not_certified_complete' in row['corporate_missing']
    assert r['inventory'][1]['known_distribution_rows']==0 and not r['qualified_for_real_data']
    assert r==run(evidence)


def test_paper_reinvestment_does_not_require_actual_account_receipt(evidence):
    d,a,root=evidence
    result=inventory_corporate_gaps(root=root,distribution_path=d,distribution_sha256=sha(d),
        action_path=a,action_sha256=sha(a),as_of='2026-11-25T00:00:00Z',cash_basis='paper_reinvestment')
    gaps=result['inventory'][0]['event_gaps']
    assert 'account_cash_available_at_unconfirmed' not in gaps
    assert gaps['paper_reinvestment_assumption_unverified']==1
    assert gaps['payment_start_date_unconfirmed']==1
    assert not result['qualified_for_real_data'] and result['pnl_runs']==0


def test_unknown_cash_basis_rejected(evidence):
    d,a,root=evidence
    with pytest.raises(ValueError,match='cash basis'):
        inventory_corporate_gaps(root=root,distribution_path=d,distribution_sha256=sha(d),
            action_path=a,action_sha256=sha(a),as_of='2026-11-25T00:00:00Z',cash_basis='guessed')


@pytest.mark.parametrize('problem',['duplicate','incorrect_units','future','qualification','bad_sha','escape'])
def test_invalid_evidence_cannot_pass(evidence,problem):
    dp,ap,root=evidence;d=json.loads(dp.read_text())
    if problem=='duplicate':d['rows'].append(d['rows'][0])
    if problem=='incorrect_units':d['rows'][0]['yen_per_unit_at_event']='11'
    if problem=='future':d['recorded_at']='2026-11-26T00:00:00Z'
    if problem=='qualification':d['qualified_for_backtest']=True
    dp.write_text(json.dumps(d))
    if problem in ('bad_sha','escape'):
        with pytest.raises((ValueError,FileNotFoundError)):
            inventory_corporate_gaps(root=root,distribution_path='../escape' if problem=='escape' else dp,
               distribution_sha256='0'*64,action_path=ap,action_sha256=sha(ap),as_of='2026-11-25T00:00:00Z')
    else:
        with pytest.raises(ValueError):run(evidence)


def test_cli_refuses_overwrite_and_reproduces_inventory(tmp_path):
    import os
    import subprocess
    import sys
    import tempfile

    root = Path(__file__).resolve().parents[1]
    original = root / 'data/results/corporate-gap-inventory-2026-11-26-v1.json'
    data = json.loads(original.read_text())
    with tempfile.TemporaryDirectory(dir=root) as directory:
        output = Path(directory) / 'inventory.json'
        cmd = [sys.executable, str(root / 'scripts/inventory_corporate_gaps.py'),
               '--distribution', 'data/results/multiyear-distribution-evidence-2026-11-24-v6.json',
               '--distribution-sha256', data['distribution_sha256'],
               '--action', 'data/results/corporate-action-evidence-2026-11-23-v1.json',
               '--action-sha256', data['action_sha256'], '--as-of', data['as_of'],
               '--output', str(output)]
        env = dict(os.environ, PYTHONPATH=str(root / 'src'))
        subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
        current=json.loads(output.read_text())
        assert current['distribution_sha256']==data['distribution_sha256']
        assert current['action_sha256']==data['action_sha256']
        assert subprocess.run(cmd, cwd=root, env=env, capture_output=True).returncode != 0
        assert json.loads(output.read_text()) == current
        cmd[-1]=str(Path(directory)/'second.json')
        subprocess.run(cmd, cwd=root, env=env, check=True, capture_output=True)
        assert json.loads(Path(cmd[-1]).read_text()) == current


def test_scheduled_ex_date_does_not_certify_actual_event(evidence):
    dp,_,_=evidence;data=json.loads(dp.read_text())
    data['rows'][0].update(ex_date='2025-01-08',ex_date_status='issuer_schedule_subject_to_change')
    dp.write_text(json.dumps(data))
    gaps=run(evidence)['inventory'][0]['event_gaps']
    assert gaps['ex_date_actual_not_independently_confirmed']==1
    assert 'ex_date_unconfirmed' not in gaps


def test_caller_flag_alone_cannot_certify_ex_date(evidence):
    dp,_,_=evidence;data=json.loads(dp.read_text())
    data['rows'][0].update(ex_date='2025-01-08',ex_date_status='verified',ex_date_actual_verified=True)
    dp.write_text(json.dumps(data))
    assert run(evidence)['inventory'][0]['event_gaps']['ex_date_actual_not_independently_confirmed']==1


def test_declared_dates_and_complete_flag_do_not_prove_evidence(evidence):
    dp,ap,_=evidence;d=json.loads(dp.read_text());a=json.loads(ap.read_text())
    d['rows'][0].update(known_at='2025-01-01T01:00:00Z',cash_available_at='2025-01-15T01:00:00Z',
                        record_date='2025-01-10',record_date_directly_reported=True,
                        payment_start_date='2025-01-15')
    a['rows'][0].update(actions_complete=True,lot_before=1,lot_after=10,market_price_switch_date='2025-01-01')
    dp.write_text(json.dumps(d));ap.write_text(json.dumps(a))
    result=run(evidence)['inventory'][0];gaps=result['event_gaps']
    for reason in ('historical_amount_availability_not_independently_verified',
                   'account_cash_available_at_not_independently_verified',
                   'record_date_not_independently_verified','payment_start_date_not_independently_verified'):
        assert gaps[reason]==1
    assert 'action_history_not_certified_complete' in result['corporate_missing']
    assert 'market_switch_date_not_independently_verified' in result['corporate_missing']


@pytest.mark.parametrize('field,value',[('known_at','2026-11-26T00:00:00Z'),
    ('cash_available_at','2026-11-26T00:00:00Z'),('known_at','not a date'),
    ('cash_available_at','2025-01-01T00:00:00'),('known_at',True)])
def test_invalid_or_future_timestamp_rejected(evidence,field,value):
    dp,_,_=evidence;d=json.loads(dp.read_text());d['rows'][0][field]=value;dp.write_text(json.dumps(d))
    with pytest.raises(ValueError):run(evidence)


@pytest.mark.parametrize('field,value',[('quoted_amount_yen',True),('quoted_units',10),
    ('quoted_units','0.5'),('yen_per_unit_at_event','1e1'),('quoted_amount_yen','01'),
    ('ex_date','2025-02-30'),('record_date',''),('payment_start_date','2025/01/01'),
    ('period_label','2025-13')])
def test_reject_malformed_event_values(evidence,field,value):
    dp,_,_=evidence;data=json.loads(dp.read_text());data['rows'][0][field]=value
    dp.write_text(json.dumps(data))
    with pytest.raises(ValueError):run(evidence)


def test_unit_arithmetic_is_exact_beyond_decimal_context(evidence):
    dp,_,_=evidence;data=json.loads(dp.read_text())
    data['rows'][0].update(quoted_amount_yen='30000000000000000000000000000',quoted_units='3',
                           yen_per_unit_at_event='10000000000000000000000000001')
    dp.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='do not reconcile'):run(evidence)
