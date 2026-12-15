#!/usr/bin/env python3
"""Create a new manual-entry pilot ticket; never connect to a broker."""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from stock_ai.backtest.small_start_manual_pilot import (
    build_manual_order_ticket,load_manual_pilot_policy)
from stock_ai.data.jquants_audit import _object


def write_new(path,value):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2,sort_keys=True);handle.write('\n')


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--intent',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--as-of')
    parser.add_argument('--policy',default=str(ROOT/'config/small-start-manual-pilot-v1.json'))
    parser.add_argument('--quantity-policy',default=str(ROOT/'config/market-quantity-action-policy-v1.json'))
    args=parser.parse_args(argv)
    raw=Path(args.intent).read_bytes();intent=json.loads(raw,object_pairs_hook=_object)
    policy,sha=load_manual_pilot_policy(args.policy)
    as_of=args.as_of or datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')
    result=build_manual_order_ticket(intent=intent,as_of=as_of,policy=policy,
        policy_sha256=sha,quantity_policy_path=args.quantity_policy)
    result['intent_sha256']=__import__('hashlib').sha256(raw).hexdigest()
    write_new(args.output,result)
    print(json.dumps({'output':args.output,'status':result['status'],
        'orders_sent':0},ensure_ascii=False))
    return 0 if result['manual_ticket'] is not None else 2


if __name__=='__main__':raise SystemExit(main())
