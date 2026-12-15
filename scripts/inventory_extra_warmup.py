"""Audit explicit fixed and extra-warmup snapshot indexes offline."""
import argparse
import json
from pathlib import Path
from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import verified_bytes
from stock_ai.data.warmup_inventory import inventory_extra_warmup

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('config','calendar','fixed-index','warmup-index','output'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('config-sha256','calendar-sha256','fixed-index-sha256','warmup-index-sha256','as-of'):
        p.add_argument('--'+name,required=True)
    a=p.parse_args()
    def inside(value):
        path=(ROOT/value).resolve()
        if not path.is_relative_to(ROOT):raise ValueError('path outside repository')
        return path
    output=inside(a.output)
    if output.exists():raise FileExistsError('choose a new output version')
    fixed=json.loads(verified_bytes(inside(a.fixed_index),a.fixed_index_sha256),object_pairs_hook=_object)
    warm=json.loads(verified_bytes(inside(a.warmup_index),a.warmup_index_sha256),object_pairs_hook=_object)
    result=inventory_extra_warmup(source_root=ROOT,config_path=inside(a.config),config_sha256=a.config_sha256,
        calendar_path=inside(a.calendar),calendar_sha256=a.calendar_sha256,fixed_snapshots=fixed,warmup_snapshots=warm,as_of=a.as_of)
    result['fixed_index_sha256']=a.fixed_index_sha256;result['warmup_index_sha256']=a.warmup_index_sha256
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(symbols=len(result['inventory']),qualified_for_real_data=False,pnl_runs=0)))


if __name__=='__main__':main()
