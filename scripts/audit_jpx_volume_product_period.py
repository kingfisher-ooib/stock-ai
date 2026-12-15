"""Reconcile all 33 pinned JPX volume-product months; no PnL."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path

from audit_full_period_monthly_aggregate import _daily_union
from stock_ai.data.jpx_volume_product_reconciliation import (
    PERIOD_ROLE,read_etf_quote_volume_product,reconcile_volume_products)
from stock_ai.data.official_inventory import read_monthly_evidence,verified_bytes

ROOT=Path(__file__).resolve().parents[1]
INVENTORY=ROOT/'data/results/multi-etf-official-inventory-2026-11-21.json'
INVENTORY_SHA='b7574312f844f3d503994956128308388bf6f22ba2fe9935c7bdaaddd25cc1d9'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=(ROOT/args.output).resolve() if not args.output.is_absolute() else args.output.resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside workspace')
    if out.exists():raise FileExistsError(out)
    inventory=json.loads(verified_bytes(INVENTORY,INVENTORY_SHA))
    quote={row['year_month']:row for row in inventory['sources'] if row['kind']=='quote'}
    monthly={row['year_month']:row for row in inventory['sources'] if row['kind']=='monthly'}
    months=sorted(quote)
    if months!=[f'{year}{month:02d}' for year in range(2024,2027) for month in range(1,13)
               if '202401'<=f'{year}{month:02d}'<='202609']:
        raise ValueError('complete ordered quote months required')
    as_of=datetime.now(timezone.utc).isoformat();_,daily,_,_=_daily_union(as_of)
    results=[];sources=[];differences=[]
    for ym in months:
        qspec=quote[ym];mspec=monthly[ym]
        qpath=ROOT/qspec['path'];mpath=ROOT/mspec['path']
        verified_bytes(qpath,qspec['sha256']);verified_bytes(mpath,mspec['sha256'])
        result=reconcile_volume_products(daily_rows=daily,monthly_segments=read_monthly_evidence(mpath),
            quote_rows=read_etf_quote_volume_product(qpath,year_month=ym),year_month=ym)
        results.append(result)
        sources.extend([dict(year_month=ym,product='ETF銘柄別取引状況',path=qspec['path'],sha256=qspec['sha256']),
                        dict(year_month=ym,product='月間相場表',path=mspec['path'],sha256=mspec['sha256'])])
        differences.extend(dict(year_month=ym,symbol=row['symbol'],difference=row['difference'])
            for row in result['unresolved_official_product_differences'])
    value=dict(role=PERIOD_ROLE,period=[months[0],months[-1]],month_count=len(months),
        symbol_month_count=len(months)*5,etf_quote_matches=sum(r['etf_quote_matches'] for r in results),
        monthly_market_table_matches=sum(r['monthly_market_table_matches'] for r in results),
        unresolved_official_product_differences=differences,months=results,source_files=sources,
        inventory_path=str(INVENTORY.relative_to(ROOT)),inventory_sha256=INVENTORY_SHA,as_of=as_of,
        limitations=['Monthly agreement does not independently certify individual daily volumes',
            'Official product differences are preserved without inferred cause or correction',
            'Exceptional and intraday halts remain unverified'],
        qualified_for_real_data=False,authorized_runs=0,pnl_runs=0)
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x') as handle:json.dump(value,handle,ensure_ascii=False,indent=2);handle.write('\n')
    print(json.dumps(dict(path=str(out.relative_to(ROOT)),sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        month_count=value['month_count'],quote_matches=value['etf_quote_matches'],
        market_table_matches=value['monthly_market_table_matches'],differences=differences,
        authorized_runs=0,pnl_runs=0),ensure_ascii=False))


if __name__=='__main__':main()
