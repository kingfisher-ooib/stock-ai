"""Execute a pinned, single-day J-Quants Free acquisition plan once.

No requests before the UTC-conservative availability boundary; no retries.
The original day-specific collector performs payload checks and persistence.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re

import collect_free_20260907 as collector
from stock_ai.data.jquants_audit import _object

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--plan-sha256',required=True)
    args=parser.parse_args()
    root=ROOT.resolve()
    plan_path=(root/args.plan).resolve()
    if not plan_path.is_relative_to(root) or not re.fullmatch(r'[0-9a-f]{64}',args.plan_sha256):
        raise ValueError('workspace plan and SHA-256 required')
    raw=plan_path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=args.plan_sha256:raise ValueError('plan SHA mismatch')
    plan=json.loads(raw,object_pairs_hook=_object)
    period=plan.get('period')
    if not isinstance(period,list) or len(period)!=2 or period[0]!=period[1]:
        raise ValueError('one fixed session required')
    day=period[0]
    if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:raise ValueError('invalid session')
    cutoff=datetime.fromisoformat(plan['not_before_utc'])
    registered=datetime.fromisoformat(plan['registered_at'])
    target=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    if (cutoff.tzinfo is None or cutoff.utcoffset()!=timedelta(0) or registered.tzinfo is None
            or registered>=cutoff or cutoff<target+timedelta(weeks=12)):
        raise ValueError('invalid registration or Free availability boundary')
    if datetime.now(timezone.utc)<cutoff:
        raise SystemExit('Free availability boundary not reached; no API calls')
    prior=Path(plan['prior_coverage_path'])
    if prior.is_absolute() or not (root/prior).resolve().is_relative_to(root):
        raise ValueError('prior coverage outside workspace')
    if hashlib.sha256(Path(collector.__file__).read_bytes()).hexdigest()!=plan['collector_sha256']:
        raise ValueError('collector code SHA mismatch')
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest()!=plan['launcher_sha256']:
        raise ValueError('launcher code SHA mismatch')
    claims=(root/'data/raw/jquants-free-acquisition-claims').resolve()
    if not claims.is_relative_to(root/'data/raw'):raise ValueError('claim path outside raw data')
    claims.mkdir(parents=True,exist_ok=True)
    # Separate date-level claim prevents retrying the same session with a new plan hash.
    with (claims/('session-'+day+'.json')).open('x') as stream:
        json.dump(dict(session=day,plan_sha256=args.plan_sha256,status='CLAIMED_NO_AUTOMATIC_RETRY'),stream)
        stream.write('\n');stream.flush();os.fsync(stream.fileno())
    collector.ROOT=root
    collector.PLAN=str(plan_path.relative_to(root))
    collector.PLAN_SHA256=args.plan_sha256
    collector.DAY=day
    collector.PRIOR_COVERAGE_PATH=prior.as_posix()
    collector.main()


if __name__=='__main__':main()
