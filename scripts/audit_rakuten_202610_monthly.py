import argparse,csv,json
from pathlib import Path
from collections import Counter
from stock_ai.data.official_inventory import verified_bytes,read_monthly_evidence
from stock_ai.data.multi_etf_monthly_audit import compare_segment
R=Path('/Users/yuki/dev/stock-pj');hashes={'1475':'fa8a843ba2fbc562c1eb3b5e63b882643e3a382c33db86845b96ba1428c8b876','1306':'3a0be977d32c8e46b9c029af2632b27d918b71f27ac63d9e177cc6290678cb90','1321':'23c1fe5299c096944e73d7ac04aa0d7d0202ba14abbd8848fc303ed2cf78d4a0','1346':'d935644cc099ee3fcfc721e94cae9de29ffa0a2a14e2fff29ca9b2ad85a3bd59','2558':'c19aee618dbc6ed9d944d79fa4d942ec6e2f63bf65c6c643a76bd70d27948a07'}
calendar=json.loads(verified_bytes(R/'data/results/multi-etf-full-calendar-audit-2026-11-21.json','709da30dc5203d587975a55ffd10561b03ff60b63da48467dd8ed9641e006396'))['sessions'];rows=[]
for s,sha in hashes.items():
 raw=verified_bytes(R/f'data/raw/manual-rakuten-{s}-20261203-v2/original.csv',sha)
 for r in csv.DictReader(raw.decode('utf-8-sig').splitlines()):
  rows.append({'symbol':s,'date':r['日付'].replace('/','-'),'status':'raw_ohlcv_available','ohlc':{en:r[jp].replace(',','') for en,jp in [('open','始値'),('high','高値'),('low','安値'),('close','終値')]},'volume':int(r['出来高'].replace(',',''))})
path=R/'data/raw/jpx-monthly/ivt_202610.xlsx';sha='c790c3c445969faa43d64eb9862a9f51eb2a1e308c315bd4dee9be0b77eb0f13';verified_bytes(path,sha); results=[]
for seg in read_monthly_evidence(path):
 results.append({'symbol':seg['symbol'],'first_date':seg['first_date'],'last_date':seg['last_date'],**compare_segment(seg,calendar,rows)})
out={'role':'retrospective_monthly_diagnostic_not_approval','rakuten_sha256':hashes,'jpx_monthly_sha256':sha,'results':results,'qualified_for_real_data':False,'pnl_runs':0}
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);p=parser.parse_args().output
with p.open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2)
print(Counter(r['status'] for r in results));print(json.dumps(results,ensure_ascii=False))
