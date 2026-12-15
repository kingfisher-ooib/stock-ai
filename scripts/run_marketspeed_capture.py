#!/usr/bin/env python3
"""Run a fail-closed rehearsal or scheduled MARKETSPEED export capture."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from stock_ai.data.marketspeed_capture import (CAPTURE_START_TOLERANCE_SECONDS,JST,
    build_manifest,ensure_new_directory,load_policy,resolve_trade_date,
    quicktime_duration_seconds,scheduled_invocation_allowed,scheduled_times,
    scheduled_timing_reasons)


DEFAULT_POLICY=ROOT/'config/marketspeed-forward-capture-v1.json'
JXA=ROOT/'scripts/marketspeed_ui_export.jxa'


def iso_now():return datetime.now(JST).isoformat(timespec='seconds')
MISSING_ROW_RETRY_INTERVAL_SECONDS=20


def run_jxa(*args,timeout=None):
    if timeout is None:timeout=300 if args and args[0]=='batch' else 90
    return subprocess.run(['/usr/bin/osascript','-l','JavaScript',str(JXA),*args],
        check=True,text=True,capture_output=True,timeout=timeout)


def write_json_new(path,value):
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL
    fd=os.open(path,flags,0o600)
    with os.fdopen(fd,'w') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2,sort_keys=True);handle.write('\n')


def wait_until_capture(policy,*,now_fn=lambda:datetime.now(JST),sleep_fn=time.sleep):
    deadline=scheduled_times(now_fn(),policy)['capture_start']
    while now_fn()<deadline:
        sleep_fn(min(10,(deadline-now_fn()).total_seconds()))


def _error_message(exc):
    return (exc.stderr or exc.stdout or str(exc)).strip()


def _missing_row_error(message,trade_date):
    slash=trade_date.replace('-','/')
    return (f'TRADE_DATE_ROW_NOT_FOUND_{slash}' in message
        or 'TIME_SERIES_TABLE_NOT_FOUND' in message)


def run_batch_until_deadline(batch_args,*,trade_date,deadline,runner=run_jxa,
        now_fn=lambda:datetime.now(JST),sleep_fn=time.sleep):
    while True:
        factory=callable(batch_args)
        current_args=batch_args() if factory else batch_args
        if factory and len(current_args)<=3:return None
        remaining=(deadline-now_fn()).total_seconds()
        if remaining<=0:
            raise RuntimeError(f'TRADE_DATE_ROW_NOT_AVAILABLE_BY_DEADLINE_{trade_date}')
        try:
            return runner(*current_args,timeout=max(1,min(300,math.ceil(remaining))))
        except subprocess.CalledProcessError as exc:
            message=_error_message(exc)
            if not _missing_row_error(message,trade_date):raise
            remaining=(deadline-now_fn()).total_seconds()
            if remaining<=0:
                raise RuntimeError(f'TRADE_DATE_ROW_NOT_AVAILABLE_BY_DEADLINE_{trade_date}') from exc
            sleep_fn(min(MISSING_ROW_RETRY_INTERVAL_SECONDS,remaining))


def notify_failure(message):
    script=('on run argv\n'
        'display notification (item 2 of argv) with title (item 1 of argv)\n'
        'end run')
    try:
        result=subprocess.run(['/usr/bin/osascript','-e',script,'--',
            'MARKETSPEED取得停止',message[:180]],check=False,capture_output=True,
            text=True,timeout=10)
    except (OSError,subprocess.SubprocessError):
        return False
    return result.returncode==0


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',choices=('rehearsal','scheduled','probe'),required=True)
    parser.add_argument('--policy',default=str(DEFAULT_POLICY))
    parser.add_argument('--output-root',default=str(ROOT/'data/raw'))
    parser.add_argument('--record-display',type=int,default=1)
    parser.add_argument('--rehearsal-record-seconds',type=int,default=120)
    parser.add_argument('--trade-date')
    args=parser.parse_args(argv)
    policy,policy_sha=load_policy(args.policy)
    if args.mode=='probe':
        try:
            result=run_jxa('probe')
        except subprocess.CalledProcessError as exc:
            message=(exc.stderr or exc.stdout or str(exc)).strip()
            print(message or 'UI_AUTOMATION_FAILED',file=sys.stderr)
            return 2
        print(result.stdout.strip());return 0
    started_at=datetime.now(JST);started=started_at.isoformat(timespec='seconds');now=started_at
    try:trade_date=resolve_trade_date(mode=args.mode,override=args.trade_date,moment=now)
    except ValueError as exc:raise SystemExit(str(exc)) from exc
    if args.mode=='scheduled':
        if not scheduled_invocation_allowed(now,policy):
            notify_failure('定刻の事前確認時間外だったため開始しませんでした。')
            raise SystemExit('scheduled capture invoked outside fixed weekday interval')
        record_seconds=0
    else:
        if not 30<=args.rehearsal_record_seconds<=300:
            raise SystemExit('rehearsal recording must be between 30 and 300 seconds')
        record_seconds=args.rehearsal_record_seconds
    run_id=now.strftime('%Y%m%dT%H%M%S%z')
    target=ensure_new_directory(Path(args.output_root)/f'marketspeed-forward-{args.mode}-{run_id}-v1')
    prefix=f'stock-pj-{run_id}-'
    recording=target/'screen-recording.mov'
    downloads=Path.home()/'Downloads';slash=trade_date.replace('-','/')
    expected_downloads={symbol:downloads/f'{prefix}{symbol}-{trade_date}.csv'
        for symbol in policy['symbols']}
    recorder=None;csv_paths={};stop_reasons=[]
    recording_started_at=None;recording_completed_at=None
    try:
        if args.mode=='scheduled':
            if os.environ.get('STOCK_PJ_SCREEN_CAPTURE_AUTHORIZED')=='0':
                raise RuntimeError('SCREEN_RECORDING_PERMISSION_MISSING')
            run_jxa('probe');wait_until_capture(policy);now=datetime.now(JST)
            times=scheduled_times(now,policy)
            latest_start=times['capture_start']+timedelta(
                seconds=CAPTURE_START_TOLERANCE_SECONDS)
            if now<times['capture_start'] or now>latest_start:
                raise RuntimeError('FIXED_CAPTURE_START_TOLERANCE_MISSED')
            record_end=times['capture_deadline']
            record_seconds=max(1,math.ceil((record_end-now).total_seconds()))
        for symbol,download in expected_downloads.items():
            if download.exists():raise FileExistsError(download)
        recorder=subprocess.Popen(['/usr/sbin/screencapture','-v',f'-V{record_seconds}',
            f'-D{args.record_display}','-x',str(recording)],stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,text=True)
        recording_started_at=datetime.now(JST)
        time.sleep(1)
        if recorder.poll() is not None:
            stop_reasons.append('SCREEN_RECORDING_START_FAILED')
            raise RuntimeError(recorder.stderr.read())
        def pending_batch_args():
            values=['batch',slash,prefix]
            for symbol,download in expected_downloads.items():
                if not download.exists() or not download.stat().st_size:
                    values.extend((symbol,download.name))
            return values
        if args.mode=='scheduled':
            run_batch_until_deadline(pending_batch_args,trade_date=trade_date,
                deadline=scheduled_times(datetime.now(JST),policy)['capture_deadline'])
        else:run_jxa(*pending_batch_args())
        for symbol,download in expected_downloads.items():
            for _ in range(40):
                if download.exists() and download.stat().st_size:break
                time.sleep(0.25)
            if not download.exists():raise RuntimeError(f'CSV_NOT_SAVED_{symbol}')
    except subprocess.CalledProcessError as exc:
        message=_error_message(exc)
        stop_reasons.append(message[:500] or 'UI_AUTOMATION_FAILED')
    except Exception as exc:
        stop_reasons.append(f'{type(exc).__name__}: {exc}'[:500])
    finally:
        for symbol,download in expected_downloads.items():
            if download.exists() and download.stat().st_size:
                destination=target/download.name
                if not destination.exists():
                    os.replace(download,destination);csv_paths[symbol]=destination
        if recorder is not None and recorder.poll() is None:
            try:recorder.wait(timeout=record_seconds+20)
            except subprocess.TimeoutExpired:
                recorder.terminate();recorder.wait(timeout=10)
        if recorder is not None:
            recording_completed_at=datetime.now(JST)
            if recorder.returncode not in (None,0):
                reason=f'SCREEN_RECORDING_EXIT_{recorder.returncode}'
                if reason not in stop_reasons:stop_reasons.append(reason)
    completed_at=datetime.now(JST);completed=completed_at.isoformat(timespec='seconds')
    if args.mode=='scheduled':
        for reason in scheduled_timing_reasons(started=started_at,
                recording_started=recording_started_at,
                recording_completed=recording_completed_at,completed=completed_at,
                policy=policy):
            if reason not in stop_reasons:stop_reasons.append(reason)
    if not recording.exists() or not recording.stat().st_size:
        recording_path=None
        if 'SCREEN_RECORDING_MISSING' not in stop_reasons:stop_reasons.append('SCREEN_RECORDING_MISSING')
    else:
        recording_path=recording
        if args.mode=='scheduled':
            try:duration=quicktime_duration_seconds(recording)
            except ValueError as exc:stop_reasons.append(f'SCREEN_RECORDING_INVALID: {exc}')
            else:
                required=(scheduled_times(started_at,policy)['capture_deadline']
                    -scheduled_times(started_at,policy)['capture_start']).total_seconds()
                if duration<required-2:
                    stop_reasons.append('SCREEN_RECORDING_DURATION_SHORT')
    notification={'attempted':False,'succeeded':None}
    if args.mode=='scheduled' and stop_reasons:
        notification={'attempted':True,
            'succeeded':notify_failure('取得を停止しました: '+stop_reasons[0])}
    manifest=build_manifest(mode=args.mode,policy=policy,policy_sha256=policy_sha,
        started_at=started,completed_at=completed,trade_date=trade_date,output_root=target,
        csv_paths=csv_paths,recording_path=recording_path,stop_reasons=stop_reasons)
    manifest['failure_notification']=notification
    write_json_new(target/'manifest.json',manifest)
    print(json.dumps({'path':str(target),'status':manifest['status'],
        'stop_reasons':manifest['stop_reasons']},ensure_ascii=False))
    return 0 if not stop_reasons else 2


if __name__=='__main__':sys.exit(main())
