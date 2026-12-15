"""Extract official JPX daily prices and compare them with pinned Rakuten CSVs."""
import argparse
import csv
from datetime import date
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.data.coverage_inventory import _inside
from stock_ai.data.jpx_daily_price_pdf import (compare_jpx_daily_prices,
                                                parse_jpx_daily_price_pages)
from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from audit_full_period_monthly_aggregate import (_daily_union,CONFIG_SHA,CALENDAR_SHA,
                                                  SNAPSHOT_SHA,RAKUTEN_SHA)


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-directory',type=Path,required=True)
    parser.add_argument('--manifest-sha256',required=True)
    parser.add_argument('--rakuten-index',type=Path,required=True)
    parser.add_argument('--rakuten-index-sha256',required=True)
    parser.add_argument('--calendar',type=Path,required=True)
    parser.add_argument('--calendar-sha256',required=True)
    parser.add_argument('--as-of',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    source = _inside(ROOT,args.source_directory)
    manifest_raw = verified_bytes(source/'manifest.json',args.manifest_sha256)
    manifest = json.loads(manifest_raw,object_pairs_hook=_object)
    if manifest.get('role')!='manual_official_jpx_monthly_daily_price_pdf':
        raise ValueError('unexpected JPX PDF role')
    if manifest.get('qualified_for_real_data') is not False:
        raise ValueError('source manifest must remain unqualified')
    if timestamp(manifest['acquired_at']) > timestamp(args.as_of):
        raise ValueError('JPX PDF acquired after as-of')
    raw = verified_bytes(source/'original.pdf',manifest['sha256'])
    if len(raw)!=manifest['bytes']:
        raise ValueError('JPX PDF size mismatch')
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError('install the audit extra: pypdf>=7,<8') from exc
    reader=PdfReader(io.BytesIO(raw))
    if len(reader.pages)!=manifest['page_count']:
        raise ValueError('JPX PDF page count mismatch')
    page_texts=[page.extract_text() or '' for page in reader.pages]
    official_rows=parse_jpx_daily_price_pages(page_texts,symbols=CANDIDATES,
                                               year_month=manifest['year_month'])
    calendar=json.loads(verified_bytes(_inside(ROOT,args.calendar),args.calendar_sha256),
                        object_pairs_hook=_object)
    sessions=[day for day in calendar['sessions'] if day.startswith(manifest['year_month']+'-')]
    index=json.loads(verified_bytes(_inside(ROOT,args.rakuten_index),args.rakuten_index_sha256),
                     object_pairs_hook=_object)
    if args.rakuten_index_sha256!=RAKUTEN_SHA:
        raise ValueError('pinned daily-union Rakuten index required')
    fixed_sessions,daily_union,origin_counts,_=_daily_union(args.as_of)
    if any(day not in fixed_sessions for day in sessions):
        raise ValueError('official month outside pinned fixed daily union')
    union={(row['symbol'],row['date']):{name:str(row['ohlc'][name])
           for name in ('open','high','low','close')} for row in daily_union}
    csv_rows={};sources=[]
    for symbol in CANDIDATES:
        covered=set()
        for spec in index:
            if spec.get('symbol')!=symbol:continue
            directory=_inside(ROOT,spec['directory'])
            mraw=verified_bytes(directory/'manifest.json',spec['manifest_sha256'])
            meta=json.loads(mraw,object_pairs_hook=_object)
            csv_raw=verified_bytes(directory/'original.csv',meta['sha256'])
            reader_csv=csv.DictReader(io.StringIO(csv_raw.decode('utf-8-sig'),newline=''))
            used=[]
            for item in reader_csv:
                day=date.fromisoformat(item['日付'].replace('/','-')).isoformat()
                if day not in sessions:continue
                key=(symbol,day)
                values={name:str(Decimal(item[column].replace(',','')))
                        for name,column in {'open':'始値','high':'高値','low':'安値','close':'終値'}.items()}
                if key in csv_rows and csv_rows[key]!=values:
                    raise ValueError('overlapping Rakuten comparison rows differ')
                csv_rows[key]=values;covered.add(day);used.append(day)
            if used:
                sources.append({'symbol':symbol,'directory':spec['directory'],
                    'manifest_sha256':spec['manifest_sha256'],'raw_sha256':meta['sha256'],
                    'comparison_period':[min(used),max(used)],'comparison_rows':len(set(used))})
        missing=set(sessions)-covered
        for day in missing:
            key=(symbol,day)
            if key not in union:raise ValueError('complete pinned daily union required')
            csv_rows[key]=union[key]
        if missing:
            sources.append({'symbol':symbol,'source':'pinned_fixed_daily_union',
                'comparison_period':[min(missing),max(missing)],'comparison_rows':len(missing),
                'config_sha256':CONFIG_SHA,'calendar_sha256':CALENDAR_SHA,
                'snapshot_index_sha256':SNAPSHOT_SHA,'rakuten_index_sha256':RAKUTEN_SHA,
                'origin_counts':origin_counts[symbol]})
    comparison=compare_jpx_daily_prices(official_rows=official_rows,csv_rows=csv_rows,
        symbols=CANDIDATES,expected_sessions=sessions)
    result={
        'as_of':timestamp(args.as_of).isoformat(),
        'role':'official_jpx_daily_price_certification_without_volume_or_intraday_halt_certification',
        'source':{'directory':str(source.relative_to(ROOT)),'manifest_sha256':args.manifest_sha256,
                  'raw_sha256':hashlib.sha256(raw).hexdigest(),'source_url':manifest['source_url'],
                  'acquired_at':manifest['acquired_at'],'pages':len(reader.pages)},
        'year_month':manifest['year_month'],'sessions':sessions,'official_rows':official_rows,
        'rakuten_sources':sources,'comparison':comparison,
        'qualified_for_real_data':False,'authorized_runs':0,'pnl_runs':0,
        'limitations':['The JPX PDF contains session prices but not daily volume',
                       'Price presence excludes a full-day absence but does not exclude an intraday halt',
                       'The PDF was acquired after the historical trading month',
                       'JPX daily prices and J-Quants rows may share upstream exchange data'],
    }
    out=(ROOT/args.output).resolve()
    if not out.is_relative_to(ROOT):raise ValueError('output outside repository')
    out.parent.mkdir(parents=True,exist_ok=True);_write_new(out,result)
    print(json.dumps({'path':str(out.relative_to(ROOT)),
        'official_symbol_days':comparison['official_symbol_days'],
        'matched_symbol_days':comparison['matched_symbol_days'],
        'differing_symbol_days':comparison['differing_symbol_days'],
        'qualified_for_real_data':False,'pnl_runs':0},ensure_ascii=False))


if __name__=='__main__':main()
