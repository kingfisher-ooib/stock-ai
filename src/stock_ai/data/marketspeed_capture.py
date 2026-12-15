"""Fail-closed helpers for the local MARKETSPEED forward-capture rehearsal."""
from __future__ import annotations

import hashlib
import csv
import io
import json
import re
import struct
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from stock_ai.data.jquants_audit import _object


JST = ZoneInfo('Asia/Tokyo')
CAPTURE_START_TOLERANCE_SECONDS = 30
EXPECTED = {
    'schema': 'stock-ai-marketspeed-forward-capture-policy-1',
    'policy_id': 'multi_etf_marketspeed_forward_capture_v1',
    'symbols': ['1475', '1306', '1321', '1346', '2558'],
    'application_bundle_id': 'jp.co.rakuten-sec.MarketSpeed',
    'bar_frequency': '日々',
    'price_basis': '原株価',
    'preflight_time_jst': '15:25:00',
    'capture_not_before_jst': '15:35:00',
    'capture_deadline_jst': '15:55:00',
    'decision_cutoff_jst': '16:00:00',
    'screen_recording_required': True,
    'orders_allowed': False,
    'demo_orders_allowed': False,
    'fund_transfers_allowed': False,
    'passkey_automation_allowed': False,
    'overwrite_allowed': False,
    'qualified_for_real_data': False,
}


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_policy(path: str | Path) -> tuple[dict, str]:
    raw = Path(path).read_bytes()
    value = json.loads(raw, object_pairs_hook=_object)
    if not isinstance(value, dict) or set(value) != set(EXPECTED):
        raise ValueError('exact MARKETSPEED capture policy required')
    for key, expected in EXPECTED.items():
        if value[key] != expected:
            raise ValueError('MARKETSPEED capture policy differs from fixed contract')
    return value, sha256_bytes(raw)


def parse_hms(value: str) -> time:
    return time.fromisoformat(value)


def in_capture_window(moment: datetime, policy: dict) -> bool:
    local = moment.astimezone(JST)
    return (local.weekday() < 5
            and parse_hms(policy['capture_not_before_jst']) <= local.time().replace(tzinfo=None)
            <= parse_hms(policy['capture_deadline_jst']))


def scheduled_times(moment: datetime, policy: dict) -> dict[str, datetime]:
    local = moment.astimezone(JST)
    return {key: datetime.combine(local.date(), parse_hms(policy[field]), JST)
        for key,field in {
            'preflight':'preflight_time_jst',
            'capture_start':'capture_not_before_jst',
            'capture_deadline':'capture_deadline_jst',
            'decision_cutoff':'decision_cutoff_jst',
        }.items()}


def scheduled_invocation_allowed(moment: datetime, policy: dict) -> bool:
    local = moment.astimezone(JST); times = scheduled_times(local, policy)
    return (local.weekday() < 5
        and times['preflight'] <= local <= times['capture_start'])


def scheduled_timing_reasons(*, started: datetime,
        recording_started: datetime | None, recording_completed: datetime | None,
        completed: datetime, policy: dict) -> list[str]:
    times=scheduled_times(started,policy); reasons=[]
    if not scheduled_invocation_allowed(started,policy):
        reasons.append('SCHEDULED_INVOCATION_OUTSIDE_PREFLIGHT_WINDOW')
    if recording_started is not None:
        latest=times['capture_start']+timedelta(seconds=CAPTURE_START_TOLERANCE_SECONDS)
        if recording_started<times['capture_start'] or recording_started>latest:
            reasons.append('SCREEN_RECORDING_START_OUTSIDE_TOLERANCE')
    if recording_completed is not None and recording_completed<times['capture_deadline']:
        reasons.append('SCREEN_RECORDING_ENDED_BEFORE_DEADLINE')
    if completed>times['decision_cutoff']:
        reasons.append('DECISION_CUTOFF_EXCEEDED')
    return reasons


def resolve_trade_date(*, mode: str, override: str | None, moment: datetime) -> str:
    local_date = moment.astimezone(JST).date()
    if override is None:
        return local_date.isoformat()
    if mode != 'rehearsal':
        raise ValueError('trade-date override is rehearsal-only')
    try:
        parsed = date.fromisoformat(override)
    except ValueError as exc:
        raise ValueError('trade-date override must use YYYY-MM-DD') from exc
    if parsed > local_date:
        raise ValueError('future trade-date override is forbidden')
    return parsed.isoformat()


def ensure_new_directory(path: str | Path) -> Path:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=False)
    return target


def decode_csv(raw: bytes) -> str:
    for encoding in ('utf-8-sig', 'cp932', 'shift_jis'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError('CSV encoding is neither UTF-8 nor Japanese Windows encoding')


def csv_contains_trade_date(raw: bytes, trade_date: str) -> bool:
    text = decode_csv(raw)
    variants = {trade_date, trade_date.replace('-', '/'), trade_date.replace('-', '')}
    return any(re.search(rf'(?<!\d){re.escape(value)}(?!\d)', text) for value in variants)


def validate_csv_ohlcv(raw: bytes, trade_date: str) -> dict:
    required=['日付','始値','高値','安値','終値','前日比','出来高']
    rows=list(csv.reader(io.StringIO(decode_csv(raw))))
    reasons=[]
    if not rows or rows[0][:len(required)]!=required:
        return {'valid':False,'reasons':['INVALID_OHLCV_HEADER'],'matching_rows':0,
            'observed':None}
    variants={trade_date,trade_date.replace('-','/'),trade_date.replace('-','')}
    matches=[row for row in rows[1:] if row and row[0] in variants]
    if len(matches)!=1:
        reasons.append('TRADE_DATE_ROW_COUNT_NOT_ONE')
    observed=None
    if len(matches)==1:
        row=matches[0]
        if len(row)<len(required):
            reasons.append('OHLCV_ROW_TOO_SHORT')
        else:
            observed=dict(zip(required,row[:len(required)],strict=True))
            try:
                prices=[Decimal(row[index].replace(',','')) for index in range(1,5)]
                volume=Decimal(row[6].replace(',',''))
            except (InvalidOperation,AttributeError):
                reasons.append('OHLCV_NOT_NUMERIC')
            else:
                open_price,high,low,close=prices
                if min(prices)<=0 or low>min(open_price,close) or high<max(open_price,close) or low>high:
                    reasons.append('OHLC_PRICE_RANGE_INVALID')
                if volume<0 or volume!=volume.to_integral_value():
                    reasons.append('VOLUME_INVALID')
    return {'valid':not reasons,'reasons':reasons,'matching_rows':len(matches),
        'observed':observed}


def capture_file_record(path: str | Path, *, root: str | Path) -> dict:
    file_path = Path(path).resolve(); root_path = Path(root).resolve()
    if not file_path.is_relative_to(root_path):
        raise ValueError('capture file outside output root')
    raw = file_path.read_bytes()
    if not raw:
        raise ValueError('empty capture file')
    return {'path': str(file_path.relative_to(root_path)), 'bytes': len(raw),
        'sha256': sha256_bytes(raw)}


def quicktime_duration_seconds(path: str | Path) -> float:
    file_path=Path(path)
    with file_path.open('rb') as handle:
        file_size=file_path.stat().st_size
        def atoms(start,end):
            position=start
            while position+8<=end:
                handle.seek(position); header=handle.read(8)
                size32,kind=struct.unpack('>I4s',header); header_size=8
                if size32==1:
                    extended=handle.read(8)
                    if len(extended)!=8:break
                    size=struct.unpack('>Q',extended)[0];header_size=16
                elif size32==0:size=end-position
                else:size=size32
                if size<header_size or position+size>end:break
                yield kind,position+header_size,position+size
                position+=size
        moov=next(((data,end) for kind,data,end in atoms(0,file_size)
            if kind==b'moov'),None)
        if moov is None:raise ValueError('QuickTime moov atom missing')
        mvhd=next(((data,end) for kind,data,end in atoms(*moov)
            if kind==b'mvhd'),None)
        if mvhd is None:raise ValueError('QuickTime mvhd atom missing')
        handle.seek(mvhd[0]);version_raw=handle.read(1)
        if len(version_raw)!=1:raise ValueError('QuickTime mvhd atom truncated')
        version=version_raw[0];handle.seek(3,1)
        if version==0:
            handle.seek(8,1);raw=handle.read(8)
            if len(raw)!=8:raise ValueError('QuickTime mvhd timing truncated')
            timescale,duration=struct.unpack('>II',raw)
        elif version==1:
            handle.seek(16,1);raw=handle.read(12)
            if len(raw)!=12:raise ValueError('QuickTime mvhd timing truncated')
            timescale,duration=struct.unpack('>IQ',raw)
        else:raise ValueError('unsupported QuickTime mvhd version')
    if timescale<=0:raise ValueError('QuickTime timescale invalid')
    return duration/timescale


def build_manifest(*, mode: str, policy: dict, policy_sha256: str, started_at: str,
        completed_at: str, trade_date: str, output_root: str | Path,
        csv_paths: dict[str, str | Path], recording_path: str | Path | None,
        stop_reasons: list[str]) -> dict:
    if mode not in {'rehearsal', 'scheduled'}:
        raise ValueError('capture mode must be rehearsal or scheduled')
    root = Path(output_root).resolve()
    unknown = set(csv_paths) - set(policy['symbols'])
    if unknown:
        raise ValueError('unexpected captured symbol')
    rows=[]
    for symbol in policy['symbols']:
        path=csv_paths.get(symbol)
        if path is None:
            rows.append({'symbol':symbol,'status':'MISSING','file':None,
                'trade_date_present':False})
            continue
        raw=Path(path).read_bytes()
        validation=validate_csv_ohlcv(raw,trade_date)
        rows.append({'symbol':symbol,'status':'CAPTURED',
            'file':capture_file_record(path,root=root),
            'trade_date_present':csv_contains_trade_date(raw,trade_date),
            'csv_validation':validation})
    recording=None if recording_path is None else capture_file_record(recording_path,root=root)
    complete=(not stop_reasons and recording is not None and len(csv_paths)==len(policy['symbols'])
        and all(row['trade_date_present'] and row['csv_validation']['valid'] for row in rows))
    if mode == 'rehearsal':
        status='REHEARSAL_COMPLETE_NOT_QUALITY_EVIDENCE' if complete else 'REHEARSAL_STOPPED'
    else:
        status='CAPTURED_PENDING_INDEPENDENT_AUDIT' if complete else 'CAPTURE_STOPPED'
    return {'schema':'stock-ai-marketspeed-forward-capture-manifest-1','status':status,
        'mode':mode,'policy_id':policy['policy_id'],'policy_sha256':policy_sha256,
        'started_at':started_at,'completed_at':completed_at,'trade_date':trade_date,
        'bar_frequency':policy['bar_frequency'],'price_basis':policy['price_basis'],
        'symbols':rows,'screen_recording':recording,'stop_reasons':list(stop_reasons),
        'observation_loads':0,'state_initializations':0,'adapter_calls':0,
        'orders_sent':0,'demo_orders_sent':0,'fund_transfers':0,'authorized_runs':0,
        'pnl_runs':0,'metrics':None,'qualified_for_real_data':False}
