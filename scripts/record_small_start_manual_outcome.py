#!/usr/bin/env python3
"""Record an explicit manual broker outcome without inferring fills or PnL."""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from stock_ai.backtest.small_start_manual_pilot import record_manual_execution_report
from stock_ai.data.jquants_audit import _object


def write_new(path,value):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2,sort_keys=True);handle.write('\n')


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--ticket',required=True);parser.add_argument('--report',required=True)
    parser.add_argument('--output',required=True);parser.add_argument('--as-of')
    args=parser.parse_args(argv)
    ticket_raw=Path(args.ticket).read_bytes()
    report=json.loads(Path(args.report).read_bytes(),object_pairs_hook=_object)
    as_of=args.as_of or datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')
    result=record_manual_execution_report(ticket_raw=ticket_raw,report=report,as_of=as_of)
    write_new(args.output,result)
    print(json.dumps({'output':args.output,'status':result['status'],
        'orders_sent':0},ensure_ascii=False));return 0


if __name__=='__main__':raise SystemExit(main())
