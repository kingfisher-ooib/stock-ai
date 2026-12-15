"""Reconcile May 2024 JPX volume products with the pinned daily union; no PnL."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from audit_full_period_monthly_aggregate import _daily_union
from stock_ai.data.jpx_volume_product_reconciliation import (
    read_etf_quote_volume_product, reconcile_volume_products)
from stock_ai.data.official_inventory import read_monthly_evidence, verified_bytes

ROOT=Path(__file__).resolve().parents[1]
QUOTE=ROOT/'data/raw/jpx-etf-quotes/202405.xlsx'
MONTHLY=ROOT/'data/raw/jpx-monthly/ivt_202405.xlsx'
QUOTE_SHA='7c9036bfe57482f027719ee29e6db5b9c1d493cc30c5a120bba0a76f89e17152'
MONTHLY_SHA='0977313b6933f49b813638d94c477872a9fc8a448294f4a13100373f1530174c'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=(ROOT/args.output).resolve() if not args.output.is_absolute() else args.output.resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside workspace')
    if out.exists():raise FileExistsError(out)
    as_of=datetime.now(timezone.utc).isoformat();_,daily,_,_=_daily_union(as_of)
    verified_bytes(QUOTE,QUOTE_SHA);verified_bytes(MONTHLY,MONTHLY_SHA)
    quotes=read_etf_quote_volume_product(QUOTE,year_month='202405')
    result=reconcile_volume_products(daily_rows=daily,monthly_segments=read_monthly_evidence(MONTHLY),
                                     quote_rows=quotes)
    result.update(as_of=as_of,source_files=[
        dict(product='ETF銘柄別取引状況_立会内1日平均売買高',path=str(QUOTE.relative_to(ROOT)),sha256=QUOTE_SHA),
        dict(product='月間相場表_売買高からToSTNeTを控除',path=str(MONTHLY.relative_to(ROOT)),sha256=MONTHLY_SHA)])
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as handle:json.dump(result,handle,ensure_ascii=False,indent=2);handle.write('\n')
    print(json.dumps(dict(path=str(out.relative_to(ROOT)),sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        quote_matches=result['etf_quote_matches'],market_table_matches=result['monthly_market_table_matches'],
        differences=result['unresolved_official_product_differences'],authorized_runs=0,pnl_runs=0),ensure_ascii=False))


if __name__=='__main__':main()
