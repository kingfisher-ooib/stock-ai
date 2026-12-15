import json
import importlib.util
import plistlib
import struct
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from stock_ai.data.marketspeed_capture import (JST,build_manifest,csv_contains_trade_date,
    ensure_new_directory,in_capture_window,load_policy,quicktime_duration_seconds,
    resolve_trade_date,scheduled_invocation_allowed,scheduled_timing_reasons,
    validate_csv_ohlcv)


ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('run_marketspeed_capture',
    ROOT/'scripts/run_marketspeed_capture.py')
RUNNER=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(RUNNER)


def test_fixed_policy_and_capture_window():
    policy,sha=load_policy(ROOT/'config/marketspeed-forward-capture-v1.json')
    assert len(sha)==64 and policy['orders_allowed'] is False
    assert in_capture_window(datetime(2026,12,8,15,35,tzinfo=JST),policy)
    assert in_capture_window(datetime(2026,12,8,15,55,tzinfo=JST),policy)
    assert not in_capture_window(datetime(2026,12,8,15,56,tzinfo=JST),policy)
    assert not in_capture_window(datetime(2026,12,6,15,40,tzinfo=JST),policy)
    assert scheduled_invocation_allowed(datetime(2026,12,14,15,25,tzinfo=JST),policy)
    assert scheduled_invocation_allowed(datetime(2026,12,14,15,35,tzinfo=JST),policy)
    assert not scheduled_invocation_allowed(datetime(2026,12,14,15,36,tzinfo=JST),policy)


def test_policy_rejects_order_permission(tmp_path):
    value=json.loads((ROOT/'config/marketspeed-forward-capture-v1.json').read_text())
    value['orders_allowed']=True;p=tmp_path/'policy.json';p.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='fixed contract'):
        load_policy(p)


def test_csv_date_detection_supports_cp932():
    raw='日付,始値,高値,安値,終値,出来高\r\n2026/12/08,1,2,1,2,100\r\n'.encode('cp932')
    assert csv_contains_trade_date(raw,'2026-12-08')
    assert not csv_contains_trade_date(raw,'2026-12-09')


def test_csv_ohlcv_validation_rejects_bad_range_and_duplicate_date():
    header='日付,始値,高値,安値,終値,前日比,出来高\n'
    valid=(header+'2026/12/08,10,12,9,11,+1,100\n').encode()
    assert validate_csv_ohlcv(valid,'2026-12-08')['valid'] is True
    bad=(header+'2026/12/08,10,8,9,11,+1,100\n').encode()
    assert validate_csv_ohlcv(bad,'2026-12-08')['reasons']==['OHLC_PRICE_RANGE_INVALID']
    duplicate=(header+'2026/12/08,10,12,9,11,+1,100\n'
        +'2026/12/08,10,12,9,11,+1,100\n').encode()
    assert validate_csv_ohlcv(duplicate,'2026-12-08')['reasons']==['TRADE_DATE_ROW_COUNT_NOT_ONE']


def test_manifest_stays_unqualified_even_when_rehearsal_complete(tmp_path):
    policy,policy_sha=load_policy(ROOT/'config/marketspeed-forward-capture-v1.json')
    csv_paths={}
    for symbol in policy['symbols']:
        path=tmp_path/f'{symbol}.csv';path.write_text(
            '日付,始値,高値,安値,終値,前日比,出来高\n2026/12/08,1,2,1,2,+1,100\n')
        csv_paths[symbol]=path
    recording=tmp_path/'screen.mov';recording.write_bytes(b'movie')
    result=build_manifest(mode='rehearsal',policy=policy,policy_sha256=policy_sha,
        started_at='2026-12-08T20:00:00+09:00',completed_at='2026-12-08T20:01:00+09:00',
        trade_date='2026-12-08',output_root=tmp_path,csv_paths=csv_paths,
        recording_path=recording,stop_reasons=[])
    assert result['status']=='REHEARSAL_COMPLETE_NOT_QUALITY_EVIDENCE'
    assert result['qualified_for_real_data'] is False
    assert result['orders_sent']==result['demo_orders_sent']==result['fund_transfers']==0


def test_manifest_records_missing_and_stops(tmp_path):
    policy,policy_sha=load_policy(ROOT/'config/marketspeed-forward-capture-v1.json')
    result=build_manifest(mode='scheduled',policy=policy,policy_sha256=policy_sha,
        started_at='2026-12-08T15:35:00+09:00',completed_at='2026-12-08T15:36:00+09:00',
        trade_date='2026-12-08',output_root=tmp_path,csv_paths={},recording_path=None,
        stop_reasons=['SESSION_EXPIRED'])
    assert result['status']=='CAPTURE_STOPPED'
    assert all(row['status']=='MISSING' for row in result['symbols'])
    assert result['stop_reasons']==['SESSION_EXPIRED']


def test_output_directory_is_exclusive(tmp_path):
    path=ensure_new_directory(tmp_path/'run')
    assert path.is_dir()
    with pytest.raises(FileExistsError):ensure_new_directory(path)


def test_trade_date_override_is_rehearsal_only_and_not_future():
    now=datetime(2026,12,9,7,0,tzinfo=JST)
    assert resolve_trade_date(mode='rehearsal',override='2026-12-08',moment=now)=='2026-12-08'
    with pytest.raises(ValueError,match='rehearsal-only'):
        resolve_trade_date(mode='scheduled',override='2026-12-08',moment=now)
    with pytest.raises(ValueError,match='future'):
        resolve_trade_date(mode='rehearsal',override='2026-12-10',moment=now)


def test_launch_helper_restores_marketspeed_before_runner():
    helper=(ROOT/'automation/macos/StockPJMarketspeedCapture.c').read_text()
    caffeinate=helper.index('"/usr/bin/caffeinate", "-dimsu", "-w"')
    marketspeed=helper.index('"/usr/bin/open", "-a", "MARKETSPEED"')
    runner=helper.index('"/Users/yuki/dev/stock-pj/.venv/bin/python"')
    assert caffeinate < marketspeed < runner
    assert '"System Events"' not in helper
    assert 'パスキー' not in helper and 'Order' not in helper


def test_launchd_wrapper_preserves_launchservices_and_exit_status():
    plist=(ROOT/'automation/launchd/'
        'com.yuki.stock-pj.marketspeed-forward-capture.plist.template').read_text()
    assert '<string>/bin/zsh</string>' in plist
    assert '<string>/Users/yuki/dev/stock-pj/scripts/run_marketspeed_launchd.sh</string>' in plist
    wrapper=(ROOT/'scripts/run_marketspeed_launchd.sh').read_text()
    assert '/usr/bin/open -W -n' in wrapper
    assert 'marketspeed-forward.last-exit' in wrapper
    assert 'observed_token' in wrapper and 'exit ${app_status}' in wrapper


def test_launchd_calendar_is_monday_through_friday_only():
    path=(ROOT/'automation/launchd/'
        'com.yuki.stock-pj.marketspeed-forward-capture.plist.template')
    schedule=plistlib.loads(path.read_bytes())['StartCalendarInterval']
    assert [entry['Weekday'] for entry in schedule]==[1,2,3,4,5]
    assert {(entry['Hour'],entry['Minute']) for entry in schedule}=={(15,25)}


def test_helper_declares_apple_events_usage_without_order_permission():
    plist=(ROOT/'automation/macos/StockPJMarketspeedCapture.app/Contents/'
        'Info.plist').read_text()
    assert '<key>NSAppleEventsUsageDescription</key>' in plist
    assert 'System Events' in plist
    assert '注文操作は行いません' in plist
    helper=(ROOT/'automation/macos/StockPJMarketspeedCapture.c').read_text()
    assert 'CGPreflightScreenCaptureAccess()' in helper
    assert 'CGRequestScreenCaptureAccess()' in helper
    assert 'request-screen-permission' in helper
    assert 'write_exit_status(run_token, result)' in helper


def test_permission_request_mode_does_not_start_marketspeed_or_runner():
    helper=(ROOT/'automation/macos/StockPJMarketspeedCapture.c').read_text()
    request_branch=helper.index('if (strcmp(mode, "request-screen-permission") == 0)')
    request_call=helper.index('CGRequestScreenCaptureAccess()',request_branch)
    request_return=helper.index('return result;',request_call)
    marketspeed=helper.index('char *marketspeed_argv[]')
    assert request_branch < request_call < request_return < marketspeed
    wrapper=(ROOT/'scripts/run_marketspeed_launchd.sh').read_text()
    assert 'request-screen-permission' in wrapper


def test_scheduled_timing_rejects_short_recording_and_late_completion():
    policy,_=load_policy(ROOT/'config/marketspeed-forward-capture-v1.json')
    started=datetime(2026,12,14,15,25,tzinfo=JST)
    reasons=scheduled_timing_reasons(started=started,
        recording_started=datetime(2026,12,14,15,35,tzinfo=JST),
        recording_completed=datetime(2026,12,14,15,54,59,tzinfo=JST),
        completed=datetime(2026,12,14,16,0,1,tzinfo=JST),policy=policy)
    assert reasons==['SCREEN_RECORDING_ENDED_BEFORE_DEADLINE','DECISION_CUTOFF_EXCEEDED']


def test_batch_retries_missing_row_until_success():
    current=[datetime(2026,12,14,15,35,tzinfo=JST)];calls=[]
    def fake_runner(*args,timeout):
        calls.append(timeout)
        if len(calls)==1:
            raise subprocess.CalledProcessError(1,args,
                stderr='TRADE_DATE_ROW_NOT_FOUND_2026/12/14')
        return object()
    def fake_sleep(seconds):current[0]+=timedelta(seconds=seconds)
    result=RUNNER.run_batch_until_deadline(['batch'],trade_date='2026-12-14',
        deadline=datetime(2026,12,14,15,55,tzinfo=JST),runner=fake_runner,
        now_fn=lambda:current[0],sleep_fn=fake_sleep)
    assert result is not None and len(calls)==2


def test_batch_retry_skips_files_already_exported(tmp_path):
    current=[datetime(2026,12,14,15,35,tzinfo=JST)];calls=[]
    first=tmp_path/'first.csv';second=tmp_path/'second.csv'
    def pending():
        args=['batch','2026/12/14','prefix-']
        if not first.exists():args.extend(('1475',first.name))
        if not second.exists():args.extend(('1306',second.name))
        return args
    def fake_runner(*args,timeout):
        calls.append(args)
        if len(calls)==1:
            first.write_text('saved')
            raise subprocess.CalledProcessError(1,args,
                stderr='TRADE_DATE_ROW_NOT_FOUND_2026/12/14')
        second.write_text('saved');return object()
    RUNNER.run_batch_until_deadline(pending,trade_date='2026-12-14',
        deadline=datetime(2026,12,14,15,55,tzinfo=JST),runner=fake_runner,
        now_fn=lambda:current[0],sleep_fn=lambda seconds:current.__setitem__(
            0,current[0]+timedelta(seconds=seconds)))
    assert '1475' in calls[0] and '1475' not in calls[1]


def test_batch_stops_at_deadline_when_row_stays_missing():
    current=[datetime(2026,12,14,15,54,50,tzinfo=JST)]
    def fake_runner(*args,timeout):
        raise subprocess.CalledProcessError(1,args,stderr='TIME_SERIES_TABLE_NOT_FOUND')
    def fake_sleep(seconds):current[0]+=timedelta(seconds=seconds)
    with pytest.raises(RuntimeError,match='TRADE_DATE_ROW_NOT_AVAILABLE_BY_DEADLINE'):
        RUNNER.run_batch_until_deadline(['batch'],trade_date='2026-12-14',
            deadline=datetime(2026,12,14,15,55,tzinfo=JST),runner=fake_runner,
            now_fn=lambda:current[0],sleep_fn=fake_sleep)


def test_quicktime_duration_is_read_from_mvhd(tmp_path):
    mvhd_payload=b'\x00\x00\x00\x00'+b'\x00'*8+struct.pack('>II',1000,1_200_000)
    mvhd=struct.pack('>I4s',8+len(mvhd_payload),b'mvhd')+mvhd_payload
    moov=struct.pack('>I4s',8+len(mvhd),b'moov')+mvhd
    movie=tmp_path/'recording.mov';movie.write_bytes(moov)
    assert quicktime_duration_seconds(movie)==1200


def test_failure_notification_is_attempted(monkeypatch):
    observed=[]
    class Result:returncode=0
    def fake_run(*args,**kwargs):observed.append(args);return Result()
    monkeypatch.setattr(RUNNER.subprocess,'run',fake_run)
    assert RUNNER.notify_failure('SESSION_EXPIRED') is True
    assert observed and 'SESSION_EXPIRED' in observed[0][0][-1]


def test_probe_logs_underlying_ui_error_instead_of_traceback():
    runner=(ROOT/'scripts/run_marketspeed_capture.py').read_text()
    assert "except subprocess.CalledProcessError as exc:" in runner
    assert "message=(exc.stderr or exc.stdout or str(exc)).strip()" in runner
    assert "print(message or 'UI_AUTOMATION_FAILED',file=sys.stderr)" in runner


def test_ui_driver_dismisses_no_information_dialog_as_missing_date():
    driver=(ROOT/'scripts/marketspeed_ui_export.jxa').read_text()
    assert "text === '該当する情報はありません。';" in driver
    assert "fail('TRADE_DATE_ROW_NOT_FOUND_' + tradeDateSlash);" in driver
    assert driver.index('dismissNoInformationDialog(tradeDateSlash);') < driver.index(
        "const table = firstItem(items, item => {")
