import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

PATH = Path(__file__).parents[1]/'scripts/verify_marketspeed_visitor.py'
spec = importlib.util.spec_from_file_location('visitor_experiment',PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def raw(rows):
    return ('日付,始値,高値,安値,終値,前日比,出来高\n'+rows).encode()


def test_matching_numeric_values_and_partial_history():
    a = raw('2026/12/08,100,102,99,101,1,10\n')
    b = raw('2026/12/08,100.0,102,99,101,1,10\n2026/12/07,100,102,99,101,1,10\n')
    result = module.compare(a,b)
    assert result['ohlcv_match_on_overlap']
    assert result['reference_only'] == ['2026-12-07']
    assert not result['history_coverage_certified']


@pytest.mark.parametrize('rows',[
    '2026/12/08,NaN,102,99,101,1,10\n',
    '2026/12/08,100,102,99,101,1,10\n'*2,
    '2026/12/08,100,98,99,101,1,10\n',
])
def test_corrupt_rows_rejected(rows):
    with pytest.raises(ValueError):
        module.parse(raw(rows))


def test_volume_difference_and_no_overlap():
    a = raw('2026/12/08,100,102,99,101,1,10\n')
    b = raw('2026/12/08,100,102,99,101,1,11\n')
    assert module.compare(a,b)['differences'][0]['field'] == 'volume'
    assert not module.compare(a,raw('2026/12/07,100,102,99,101,1,10\n'))['ohlcv_match_on_overlap']


def test_locked_capture_stops_before_launch(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'locked',lambda:True)
    result = module.capture(tmp_path,'2026-12-18')
    assert result['stop_reason'] == 'SCREEN_LOCKED'
    assert result['symbols'] == []
    assert not result['all_captured']
    assert not result['qualified_for_real_data']


@pytest.mark.parametrize(('output','expected'), [
    ('"IOConsoleLocked" = Yes', True),
    ('"IOConsoleLocked" = No', False),
])
def test_console_lock_state(monkeypatch, output, expected):
    monkeypatch.setattr(module.subprocess, 'run', lambda *args, **kwargs:
                        subprocess.CompletedProcess([], 0, output, ''))
    assert module.locked() is expected


def test_unknown_console_lock_state_fails_closed(monkeypatch):
    monkeypatch.setattr(module.subprocess, 'run', lambda *args, **kwargs:
                        subprocess.CompletedProcess([], 0, '', ''))
    with pytest.raises(RuntimeError, match='SCREEN_LOCK_STATE_UNKNOWN'):
        module.locked()


def test_ax_rows_are_saved_with_provenance_and_never_certified(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'locked',lambda:False)
    monkeypatch.setattr(module.subprocess,'run',lambda *a,**kw:None)
    monkeypatch.setattr(module,'wait_for_marketspeed_window',lambda:None)
    def driver(target, mode, *args):
        if not args:
            return None
        payload = {'status':'VISITOR_AX_CAPTURED','symbol':args[0],
                   'rows':[['2026/12/08','100','102','99','101','1','10']]}
        return subprocess.CompletedProcess([],0,json.dumps(payload),'') if args else None
    monkeypatch.setattr(module,'driver',driver)
    result = module.capture(tmp_path,'2026-12-08')
    assert result['all_captured']
    assert len(list(tmp_path.glob('*.csv'))) == 5
    assert all(i['output_method']=='accessibility_table_normalized_csv' for i in result['symbols'])
    assert result['finality'] == 'UNVERIFIED'
    assert result['classification'] == 'D'


def test_one_symbol_missing_is_not_success(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'locked',lambda:False)
    monkeypatch.setattr(module.subprocess,'run',lambda *a,**kw:None)
    monkeypatch.setattr(module,'wait_for_marketspeed_window',lambda:None)
    def driver(target, mode, *args):
        if not args:
            return None
        if args[0] == '1321':
            raise RuntimeError('TEST_MISSING_DATA')
        payload = {'status':'VISITOR_AX_CAPTURED','symbol':args[0],
                   'rows':[['2026/12/08','100','102','99','101','1','10']]}
        return subprocess.CompletedProcess([],0,json.dumps(payload),'')
    monkeypatch.setattr(module,'driver',driver)
    result = module.capture(tmp_path,'2026-12-08')
    assert not result['all_captured']
    assert result['symbols'][2]['error'] == 'TEST_MISSING_DATA'


def test_mid_capture_lock_stops_remaining_symbols(tmp_path,monkeypatch):
    states = iter([False,False,True])
    monkeypatch.setattr(module,'locked',lambda:next(states))
    monkeypatch.setattr(module.subprocess,'run',lambda *a,**kw:None)
    monkeypatch.setattr(module,'wait_for_marketspeed_window',lambda:None)
    def driver(target,mode,*args):
        if not args:
            return None
        return subprocess.CompletedProcess([],0,json.dumps({
            'status':'VISITOR_AX_CAPTURED','symbol':args[0],
            'rows':[['2026/12/08','100','102','99','101','1','10']]}),'')
    monkeypatch.setattr(module,'driver',driver)
    result = module.capture(tmp_path,'2026-12-08')
    assert len(result['symbols']) == 1
    assert result['stop_reason'] == 'SCREEN_LOCKED_DURING_CAPTURE'
    assert not result['all_captured']


def test_observation_summary_keeps_finality_unverified(tmp_path):
    first = tmp_path/'000'
    second = tmp_path/'001'
    first.mkdir(); second.mkdir()
    def record(value, completed):
        return {'all_captured':True, 'completed_at':completed, 'symbols':[
            {'symbol':symbol, 'completed_at':completed, 'ohlcv':[value,'2','1','2','3']}
            for symbol in module.SYMBOLS]}
    (first/'observation.json').write_text(json.dumps(record('1','2026-12-18T15:40:00+09:00')))
    (second/'observation.json').write_text(json.dumps(record('2','2026-12-18T15:43:00+09:00')))
    summary = module.summarize_observation(tmp_path,trade_date='2026-12-18')
    assert summary['complete_sample_count'] == 2
    assert summary['per_symbol']['1475']['changed_after_first_complete']
    assert summary['finality'] == 'UNVERIFIED'
    assert not summary['qualified_for_real_data']


def test_wait_for_window_succeeds_and_times_out():
    states = iter([False,False,True])
    module.wait_for_marketspeed_window(probe=lambda:next(states),attempts=3,sleep_fn=lambda _:None)
    with pytest.raises(RuntimeError,match='MARKETSPEED_WINDOW_START_TIMEOUT'):
        module.wait_for_marketspeed_window(probe=lambda:False,attempts=2,sleep_fn=lambda _:None)
