"""Save fixed comparison slots without registering or running any experiment."""
import argparse
import json
from pathlib import Path

from stock_ai.backtest.comparison_matrix import build_comparison_matrix

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    output=(ROOT/args.output).resolve()
    if not output.is_relative_to(ROOT):raise ValueError('output outside repository')
    if output.exists():raise FileExistsError('choose a new output version')
    matrix=build_comparison_matrix((ROOT/'config/swing.yaml').read_bytes())
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x') as f:
        json.dump(matrix,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(slot_count=matrix['slot_count'],authorized_runs=0,pnl_runs=0)))


if __name__=='__main__':main()
