"""One pre-registered Free-plan acquisition, with no retries or trading."""
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import ssl
import time
from urllib.parse import urlencode
import urllib.error
import urllib.request

import certifi
from dotenv import dotenv_values

from stock_ai.data.jquants_audit import _object, _prices, _number
from stock_ai.data.official_inventory import CANDIDATES

ROOT=Path(__file__).resolve().parents[1]
PLAN='data/results/jquants-free-increment-plan-2026-11-30-v1.json'
PLAN_SHA256='40b7618e572233c82da3cff4b908fc1c92d9c583d44e565b836bb060a7afff71'
ENDPOINT='https://api.jquants.com/v2/equities/bars/daily'
DAY='2026-09-07'
PRIOR_COVERAGE_PATH='data/results/swing-fixed-period-coverage-2026-11-27-v6.json'


def main():
    root=ROOT.resolve();plan_raw=(root/PLAN).read_bytes()
    if hashlib.sha256(plan_raw).hexdigest()!=PLAN_SHA256:raise ValueError('fixed plan SHA mismatch')
    plan=json.loads(plan_raw,object_pairs_hook=_object)
    if (plan.get('role')!='bounded_free_increment_acquisition_plan' or plan.get('period')!=[DAY,DAY]
            or plan.get('candidate_priority')!=list(CANDIDATES) or plan.get('endpoint')!=ENDPOINT
            or plan.get('max_requests')!=5 or plan.get('max_pages_per_symbol')!=1
            or plan.get('min_request_start_interval_seconds')!=13 or plan.get('retries')!=0
            or plan.get('stop_on_first_http_or_payload_failure') is not True
            or plan.get('expected_raw_records_per_symbol')!=1 or plan.get('acquisition_not_profitability') is not True):
        raise ValueError('fixed Free-plan acquisition required')
    earliest=datetime.fromisoformat(plan['not_before_utc']);registered=datetime.fromisoformat(plan['registered_at'])
    target=datetime.fromisoformat(DAY).replace(tzinfo=timezone.utc)
    if (earliest.utcoffset()!=timedelta(0) or registered.tzinfo is None or registered>=earliest
            or earliest<target+timedelta(weeks=12)):
        raise ValueError('invalid pre-registration or Free availability boundary')
    if datetime.now(timezone.utc)<earliest:raise SystemExit('Free availability boundary not reached; no API calls')
    fixed=[(PRIOR_COVERAGE_PATH,'prior_coverage_sha256'),
           ('config/swing.yaml','fixed_config_sha256'),
           ('data/results/multi-etf-full-calendar-audit-2026-11-21.json','calendar_sha256')]
    for path,key in fixed:
        if hashlib.sha256((root/path).read_bytes()).hexdigest()!=plan[key]:raise ValueError('fixed source SHA mismatch')
    coverage=json.loads((root/fixed[0][0]).read_bytes(),object_pairs_hook=_object)
    calendar=json.loads((root/fixed[2][0]).read_bytes(),object_pairs_hook=_object)
    if DAY not in calendar['sessions'] or any(DAY not in coverage['inventory'][s]['raw_missing_sessions'] for s in CANDIDATES):
        raise ValueError('target is not a missing fixed session for every candidate')
    key=dotenv_values(root/'.env').get('JQUANTS_API_KEY')
    if not key:raise SystemExit('Missing configured API key; no API calls')
    raw_root=(root/'data/raw').resolve()
    if not raw_root.is_relative_to(root):raise ValueError('raw data path outside workspace')
    claim_dir=(raw_root/'jquants-free-acquisition-claims').resolve()
    if not claim_dir.is_relative_to(raw_root):raise ValueError('claim path outside raw data')
    claim_dir.mkdir(parents=True,exist_ok=True)
    identifier=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    output=raw_root/('jquants-free-increment-'+identifier)
    claim=claim_dir/(PLAN_SHA256+'.json')
    with claim.open('x') as stream:
        json.dump(dict(plan_sha256=PLAN_SHA256,directory=str(output.relative_to(root)),status='CLAIMED_NO_AUTOMATIC_RETRY'),stream)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())
    output.mkdir(exist_ok=False);(output/'acquisition-plan.json').write_bytes(plan_raw)
    script=Path(__file__).read_bytes();(output/'collector.py').write_bytes(script)
    now=lambda:datetime.now(timezone.utc).isoformat()
    manifest=dict(role='jquants_range_snapshot_v1',period=[DAY,DAY],plan_sha256=PLAN_SHA256,
        requests=[],credentials_saved=False,credentials_source='local dotenv',retry_count=0,
        status='STARTED',collector_sha256=hashlib.sha256(script).hexdigest())
    previous=None
    for symbol in CANDIDATES:
        if previous is not None:time.sleep(max(0,13-(time.monotonic()-previous)))
        url=ENDPOINT+'?'+urlencode(dict(code=symbol+'0',**{'from':DAY,'to':DAY}))
        row=dict(symbol=symbol,page=1,url=url,requested_at=now());previous=time.monotonic()
        with (output/'request-events.jsonl').open('a') as events:
            events.write(json.dumps(dict(event='STARTED',symbol=symbol,requested_at=row['requested_at']))+'\n')
            events.flush();os.fsync(events.fileno())
        try:
            request=urllib.request.Request(url,headers={'x-api-key':key})
            with urllib.request.urlopen(request,timeout=25,context=ssl.create_default_context(cafile=certifi.where())) as response:
                row['http_status']=response.status;raw=response.read(1000001)
            row['observed_at']=now();name=symbol+'-page1.json';(output/name).write_bytes(raw)
            row.update(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            if len(raw)>1000000:raise ValueError('oversize response')
            payload=json.loads(raw,object_pairs_hook=_object)
            if payload.get('pagination_key') is not None or not isinstance(payload.get('data'),list) or len(payload['data'])!=1:
                raise ValueError('unexpected record count or pagination')
            bar=payload['data'][0]
            if bar['Date']!=DAY or bar['Code']!=symbol+'0':raise ValueError('unexpected symbol or date')
            _prices([bar[field] for field in ('O','H','L','C')])
            volume,turnover=_number(bar['Vo']),_number(bar['Va'])
            if volume<=0 or volume!=volume.to_integral_value() or turnover<=0:raise ValueError('invalid volume or turnover')
            row['payload_check']='EXPECTED_ONE_RAW_RECORD'
        except Exception as exc:
            row.setdefault('observed_at',now())
            if isinstance(exc,urllib.error.HTTPError):row['http_status']=exc.code
            row['failure_class']=type(exc).__name__;manifest['requests'].append(row);manifest['status']='STOPPED_NO_RETRY'
            print(json.dumps(dict(symbol=symbol,status=manifest['status'],failure_class=type(exc).__name__,http_status=row.get('http_status'))),flush=True)
            break
        manifest['requests'].append(row)
        print(json.dumps(dict(symbol=symbol,status='SAVED_ONE_RECORD')),flush=True)
    else:manifest['status']='COMPLETE_REQUESTS_REQUIRE_OFFLINE_AUDIT'
    manifest['completed_at']=now()
    with (output/'manifest.json').open('x') as stream:json.dump(manifest,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps(dict(directory=str(output.relative_to(root)),status=manifest['status'],requests=len(manifest['requests']),
                          manifest_sha256=hashlib.sha256((output/'manifest.json').read_bytes()).hexdigest())),flush=True)


if __name__=='__main__':main()
