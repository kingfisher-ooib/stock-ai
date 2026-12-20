#!/usr/bin/env python3
"""Isolated visitor experiment. No production scheduling or authentication changes.

observe requires an explicit JSON array of exchange-session dates; it never
certifies finality or changes the production deadline. All outputs are new.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import plistlib
import subprocess
import time
import uuid
from datetime import date, datetime, time as walltime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get('STOCK_PJ_VISITOR_ROOT', Path(__file__).resolve().parents[1])).resolve()

JST = ZoneInfo('Asia/Tokyo')
SYMBOLS = ('1475', '1306', '1321', '1346', '2558')
OBSERVATION_MIN_CYCLE_SECONDS = 180


def decode_csv(raw):
    for encoding in ('utf-8-sig', 'cp932', 'shift_jis'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise ValueError('CSV_ENCODING_INVALID')


def validate_csv_ohlcv(raw, trade_date):
    required = ['日付','始値','高値','安値','終値','前日比','出来高']
    rows = list(csv.reader(io.StringIO(decode_csv(raw))))
    if not rows or rows[0][:7] != required:
        return {'valid':False, 'reasons':['INVALID_OHLCV_HEADER']}
    variants = {trade_date, trade_date.replace('-', '/'), trade_date.replace('-', '')}
    matches = [row for row in rows[1:] if row and row[0] in variants]
    reasons = []
    if len(matches) != 1:
        reasons.append('TRADE_DATE_ROW_COUNT_NOT_ONE')
    if len(matches) == 1:
        row = matches[0]
        if len(row) < 7:
            reasons.append('OHLCV_ROW_TOO_SHORT')
        else:
            try:
                o, h, l, c = [Decimal(row[i].replace(',', '')) for i in range(1, 5)]
                volume = Decimal(row[6].replace(',', ''))
            except Exception:
                reasons.append('OHLCV_NOT_NUMERIC')
            else:
                if not all(value.is_finite() for value in (o,h,l,c,volume)):
                    reasons.append('OHLCV_NOT_FINITE')
                elif min(o,h,l,c) <= 0 or not l <= min(o,c) <= max(o,c) <= h:
                    reasons.append('OHLC_PRICE_RANGE_INVALID')
                if volume < 0 or volume != volume.to_integral_value():
                    reasons.append('VOLUME_INVALID')
    return {'valid':not reasons, 'reasons':reasons}


def now():
    return datetime.now(JST)


def save(path, obj):
    with path.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse(raw):
    rows = list(csv.reader(io.StringIO(decode_csv(raw))))
    if not rows or rows[0][:7] != ['日付','始値','高値','安値','終値','前日比','出来高']:
        raise ValueError('INVALID_HEADER')
    result = {}
    for row in rows[1:]:
        if not row:
            continue
        day = date.fromisoformat(row[0].replace('/', '-')).isoformat()
        if day in result:
            raise ValueError('DUPLICATE_DATE')
        values = tuple(Decimal(row[i].replace(',', '')) for i in (1,2,3,4,6))
        if not all(v.is_finite() for v in values):
            raise ValueError('NONFINITE_NUMBER')
        if not validate_csv_ohlcv(raw, day)['valid']:
            raise ValueError('INVALID_OHLCV')
        result[day] = values
    if not result:
        raise ValueError('EMPTY_DATA')
    return result


def compare(visitor, reference):
    a, b = parse(visitor), parse(reference)
    common = sorted(a.keys() & b.keys())
    differences = [{'date': d, 'field': field, 'visitor': str(x), 'reference':str(y)}
        for d in common for field,x,y in zip(('open','high','low','close','volume'),a[d],b[d]) if x != y]
    return {'common_dates':common, 'differences':differences,
            'visitor_only':sorted(a.keys()-b.keys()), 'reference_only':sorted(b.keys()-a.keys()),
            'ohlcv_match_on_overlap':bool(common) and not differences,
            'history_coverage_certified':False, 'adjustment_certified':False,
            'visitor_sha256':digest(visitor), 'reference_sha256':digest(reference)}


def locked():
    result = subprocess.run(['/usr/sbin/ioreg','-n','Root','-d1'],capture_output=True,text=True,timeout=10,check=True)
    if '"IOConsoleLocked" = Yes' in result.stdout:
        return True
    if '"IOConsoleLocked" = No' in result.stdout:
        return False
    raise RuntimeError('SCREEN_LOCK_STATE_UNKNOWN')


def accessible_marketspeed_window() -> bool:
    probe = ('const p=Application("System Events").processes.byName("MARKETSPEED");'
             'p.exists() && p.windows().length > 0')
    result = subprocess.run(['/usr/bin/osascript','-l','JavaScript','-e',probe],
        check=False,capture_output=True,text=True,timeout=10)
    return result.returncode == 0 and result.stdout.strip() == 'true'


def wait_for_marketspeed_window(*, probe=accessible_marketspeed_window,
        attempts: int = 80, sleep_fn=time.sleep) -> None:
    for _ in range(attempts):
        if probe():
            return
        sleep_fn(0.25)
    raise RuntimeError('MARKETSPEED_WINDOW_START_TIMEOUT')


def driver(target, *args):
    # Reuse existing read/export helpers unchanged. The production login guard
    # is never edited; the visitor guard lives in this isolated entry point.
    source = (ROOT/'scripts/marketspeed_ui_export.jxa').read_text()
    prefix, marker, _ = source.partition('\nfunction run(argv) {')
    if not marker:
        raise RuntimeError('DRIVER_SOURCE_CHANGED')
    generated = target/'visitor-driver.jxa'
    if not generated.exists():
        with generated.open('x') as f:
            f.write(prefix + '\n' + (ROOT/'scripts/marketspeed_visitor_probe.jxa').read_text())
    return subprocess.run(['/usr/bin/osascript','-l','JavaScript',str(generated),*args],
                          capture_output=True,text=True,timeout=50,check=True)


def capture(target, day):
    record = {'started_at':now().isoformat(), 'trade_date':day, 'symbols':[],
              'qualified_for_real_data':False, 'finality':'UNVERIFIED', 'orders':0}
    record['experiment_sources'] = {name:digest((ROOT/'scripts'/name).read_bytes())
        for name in ('verify_marketspeed_visitor.py','marketspeed_visitor_probe.jxa','marketspeed_ui_export.jxa')}
    info = Path('/Applications/MARKETSPEED.app/Contents/Info.plist')
    if info.exists():
        metadata = plistlib.loads(info.read_bytes())
        record['application'] = {key:metadata.get(key) for key in
            ('CFBundleIdentifier','CFBundleShortVersionString','CFBundleVersion')}
    try:
        if locked():
            raise RuntimeError('SCREEN_LOCKED')
        subprocess.run(['/usr/bin/open','-a','MARKETSPEED'],check=True,timeout=15,capture_output=True)
        wait_for_marketspeed_window()
        driver(target, 'probe')
        for symbol in SYMBOLS:
            if locked():
                record['stop_reason'] = 'SCREEN_LOCKED_DURING_CAPTURE'
                break
            filename = f'visitor-{uuid.uuid4().hex}-{symbol}.csv'
            item = {'symbol':symbol, 'started_at':now().isoformat(), 'status':'FAILED'}
            try:
                response = driver(target, 'export', symbol, day.replace('-','/'), filename)
                payload = json.loads(response.stdout)
                if payload.get('symbol') != symbol:
                    raise ValueError('SYMBOL_MISMATCH')
                save(target/f'{symbol}-ui-capture.json', payload)
                if payload['status'] == 'VISITOR_AX_CAPTURED':
                    buffer = io.StringIO(newline='')
                    writer = csv.writer(buffer)
                    writer.writerow(['日付','始値','高値','安値','終値','前日比','出来高'])
                    writer.writerows(row[:7] for row in payload['rows'])
                    raw = buffer.getvalue().encode('utf-8')
                    item['output_method'] = 'accessibility_table_normalized_csv'
                elif payload['status'] == 'VISITOR_EXPORTED':
                    raw = (Path.home()/'Downloads'/filename).read_bytes()
                    item['output_method'] = 'native_share_csv'
                else:
                    raise ValueError('UNKNOWN_CAPTURE_STATUS')
                rows = parse(raw)
                if day not in rows:
                    raise ValueError('TODAY_NOT_PRESENT')
                # Preserve Downloads original as well as the experiment copy.
                with (target/filename).open('xb') as f:
                    f.write(raw)
                item.update(status='CAPTURED',file=filename,sha256=digest(raw),
                            ohlcv=[str(v) for v in rows[day]],completed_at=now().isoformat())
            except Exception as exc:
                item['error'] = str(exc)
                if isinstance(exc, subprocess.CalledProcessError):
                    item['error'] = exc.stderr.strip()
            record['symbols'].append(item)
            save(target/f'{symbol}-result.json', item)
    except Exception as exc:
        record['stop_reason'] = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) else str(exc)
    record['completed_at'] = now().isoformat()
    record['all_captured'] = len(record['symbols']) == 5 and all(i['status']=='CAPTURED' for i in record['symbols'])
    record['classification'] = 'D'
    save(target/'observation.json', record)
    return record


def summarize_observation(target: Path, *, trade_date: str) -> dict:
    """Summarize saved observations without claiming that any bar is final."""
    samples = []
    for path in sorted(target.glob('[0-9][0-9][0-9]/observation.json')):
        item = json.loads(path.read_text())
        samples.append({'sample': path.parent.name, 'record': item})
    complete = [sample for sample in samples if sample['record'].get('all_captured')]
    first_complete = complete[0]['record']['completed_at'] if complete else None
    values: dict[str, list[dict]] = {symbol: [] for symbol in SYMBOLS}
    for sample in complete:
        for item in sample['record']['symbols']:
            values[item['symbol']].append({'sample': sample['sample'],
                'completed_at': item['completed_at'], 'ohlcv': item['ohlcv']})
    changes = {}
    for symbol, observed in values.items():
        unique = {tuple(entry['ohlcv']) for entry in observed}
        changes[symbol] = {'sample_count': len(observed), 'distinct_ohlcv_count': len(unique),
            'changed_after_first_complete': len(unique) > 1}
    return {'trade_date': trade_date, 'sample_count': len(samples),
        'complete_sample_count': len(complete), 'first_complete_at': first_complete,
        'per_symbol': changes, 'qualified_for_real_data': False,
        'finality': 'UNVERIFIED', 'classification': 'D'}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode',required=True)
    shot = sub.add_parser('capture')
    shot.add_argument('--date',required=True)
    obs = sub.add_parser('observe')
    obs.add_argument('--sessions',type=Path,required=True,help='JSON array of official exchange-session dates')
    cmp = sub.add_parser('compare')
    cmp.add_argument('--visitor',type=Path,required=True)
    cmp.add_argument('--reference',type=Path,required=True)
    p.add_argument('--output-root',type=Path,default=ROOT/'data/visitor-experiment')
    args = p.parse_args(argv)
    target = args.output_root/(now().strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex)
    target.mkdir(parents=True,exist_ok=False)
    if args.mode == 'compare':
        result = compare(args.visitor.read_bytes(),args.reference.read_bytes())
        save(target/'comparison.json',result)
        print(target)
        return 0 if result['ohlcv_match_on_overlap'] else 2
    if args.mode == 'capture':
        day = date.fromisoformat(args.date)
        if day > now().date():
            p.error('future date forbidden')
        result = capture(target,day.isoformat())
        print(target)
        return 0 if result['all_captured'] else 2
    sessions = json.loads(args.sessions.read_text())
    today = now().date().isoformat()
    if not isinstance(sessions,list) or today not in sessions:
        save(target/'stopped.json',{'reason':'NO_CONFIRMED_SESSION','classification':'D'})
        return 2
    start = datetime.combine(now().date(),walltime(15,30),JST)
    end = datetime.combine(now().date(),walltime(16,30),JST)
    if not start <= now() <= end:
        save(target/'stopped.json',{'reason':'OUTSIDE_OBSERVATION_WINDOW','classification':'D'})
        return 2
    # A full five-symbol cycle takes over a minute on the observed UI. Cap it
    # at once every three minutes to avoid excessive service load.
    # Preserve post-15:55 samples for finality analysis, never promote them.
    index = 0
    while now() <= end:
        tick = time.monotonic()
        sample = target/f'{index:03d}'
        sample.mkdir()
        result = capture(sample,today)
        if result.get('stop_reason'):
            break
        index += 1
        remaining = (end-now()).total_seconds()
        if remaining <= 0:
            break
        time.sleep(min(remaining,max(0,OBSERVATION_MIN_CYCLE_SECONDS-(time.monotonic()-tick))))
    summary = summarize_observation(target,trade_date=today)
    save(target/'summary.json',summary)
    print(target)
    return 0 if summary['sample_count'] and not result.get('stop_reason') else 2


if __name__ == '__main__':
    raise SystemExit(main())
