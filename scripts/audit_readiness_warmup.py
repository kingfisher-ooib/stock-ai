"""Re-audit pinned baseline and separately registered extra warmup sources."""
import argparse,json
from pathlib import Path
from stock_ai.data.readiness_warmup import audit_readiness_with_warmup

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('readiness','coverage','config','calendar','snapshot-index','warmup-index','output'):
        p.add_argument('--'+name,type=Path,required=True)
    for name in ('readiness-sha256','warmup-index-sha256','as-of'):p.add_argument('--'+name,required=True)
    a=p.parse_args();out=(ROOT/a.output).resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside repository')
    if out.exists():raise FileExistsError('choose a new output version')
    result=audit_readiness_with_warmup(source_root=ROOT,readiness_path=a.readiness,
        readiness_sha256=a.readiness_sha256,coverage_path=a.coverage,config_path=a.config,
        calendar_path=a.calendar,snapshot_index_path=a.snapshot_index,warmup_index_path=a.warmup_index,
        warmup_index_sha256=a.warmup_index_sha256,as_of=a.as_of)
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(symbols=len(result['inventory']),qualified_for_real_data=False,pnl_runs=0)))


if __name__=='__main__':main()
