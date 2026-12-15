"""Connect pinned Rakuten originals to the existing raw-coverage audit."""
import argparse
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.rakuten_readiness import audit_rakuten_readiness

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('config','calendar','snapshot-index','rakuten-index','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    for name in ('config-sha256','calendar-sha256','snapshot-index-sha256','rakuten-index-sha256','as-of'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--screen-index',type=Path)
    parser.add_argument('--screen-index-sha256')
    args=parser.parse_args()
    out=(ROOT/args.output).resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside repository')
    result=audit_rakuten_readiness(source_root=ROOT,config_path=args.config,
        config_sha256=args.config_sha256,calendar_path=args.calendar,calendar_sha256=args.calendar_sha256,
        snapshot_index_path=args.snapshot_index,snapshot_index_sha256=args.snapshot_index_sha256,
        rakuten_index_path=args.rakuten_index,rakuten_index_sha256=args.rakuten_index_sha256,as_of=args.as_of,
        screen_index_path=args.screen_index,screen_index_sha256=args.screen_index_sha256)
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    print(json.dumps(dict(path=str(out.relative_to(ROOT)),symbols=len(result['inventory']),
        raw_complete=all(not row['fixed_missing_sessions'] and not row['warmup_missing_sessions'] for row in result['inventory']),
        qualified_for_real_data=False,pnl_runs=0),ensure_ascii=False))


if __name__=='__main__':main()
