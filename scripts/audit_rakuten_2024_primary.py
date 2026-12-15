import argparse,csv,json,hashlib
from collections import Counter
from decimal import Decimal
from datetime import date
from pathlib import Path
from stock_ai.data.official_inventory import read_monthly_evidence, verified_bytes
from stock_ai.data.multi_etf_monthly_audit import compare_segment
R=Path('/Users/yuki/dev/stock-pj')
syms=['1306','1321','1346','1475','2558']
expected_hashes={'1306':'c9e1c62020d28cad768a89b0606588254382962892614b2468c835bf9ecd972c','1321':'0f4cccb749d9413ffbc5f9ebbd7cfbb227c8cdc3f6f6bef7180b775d985c80bb','1346':'e7ceda979130f82cd2ef1b99fbce052fad1bcf21f2b90199bab2e86cadd918c1','1475':'ec48bbba0c2a56ccfc2023fa0adb28bbc8e51ca4c6b921cc9185de69caf6c370','2558':'4a07cb6cb78d63af338e075bafe2713d8e2525f911d575723712094a129f42f8'}
rows=[]; bykey={}
for symbol in syms:
 p=R/f'data/raw/manual-rakuten-{symbol}-20261203-v1/original.csv'; raw=verified_bytes(p,expected_hashes[symbol]);
 for row in csv.DictReader(raw.decode('utf-8-sig').splitlines()):
  day=date.fromisoformat(row['日付'].replace('/','-')).isoformat(); key=(symbol,day)
  if key in bykey:raise ValueError('duplicate')
  ohlc={en:row[jp].replace(',','') for en,jp in [('open','始値'),('high','高値'),('low','安値'),('close','終値')]}
  volume=int(row['出来高'].replace(',','')); values=list(map(Decimal,ohlc.values()))
  if min(values)<=0 or not values[2]<=min(values[0],values[3])<=max(values[0],values[3])<=values[1] or volume<0:raise ValueError('invalid row')
  bar=dict(symbol=symbol,date=day,ohlc=ohlc,volume=volume,status='raw_ohlcv_available');rows.append(bar);bykey[key]=bar
calendar=json.loads(verified_bytes(R/'data/results/multi-etf-full-calendar-audit-2026-11-21.json','709da30dc5203d587975a55ffd10561b03ff60b63da48467dd8ed9641e006396'))['sessions']
index=json.loads(verified_bytes(R/'data/results/jpx-monthly-audit-2026-11-15.json','f4a4313573e647a3342079afd75f7e1e7f7e6129365d1a298ee9caf86587a5fe'))
results=[]
for spec in index['source_files']:
 ym=spec['year_month']
 if ym<'202401' or ym>'202408':continue
 path=R/f'data/raw/jpx-monthly/ivt_{ym}.xlsx'; verified_bytes(path,spec['sha256'])
 for seg in read_monthly_evidence(path):
  if seg['symbol'] in syms:results.append(dict(symbol=seg['symbol'],year_month=ym,first_date=seg['first_date'],last_date=seg['last_date'],**compare_segment(seg,calendar,rows)))
manifest=json.loads(verified_bytes(R/'data/raw/manual-jpx-202403-extraction-v1/manifest.json','8e8381ea0ac6119167cba30ed53abf8df997eb2727ddd245e3a5594ebad0c175'))
verified_bytes(R/manifest['source'],manifest['source_sha256'])
reference=json.loads(verified_bytes(R/'data/raw/manual-jpx-202403-extraction-v1/candidate-rows.json',manifest['candidate_rows_sha256']))['rows']
march=[]
for item in reference:
 day=date.fromisoformat(item['date'][:4]+'-'+item['date'][4:6]+'-'+item['date'][6:]).isoformat(); symbol=item['code'][:4]; vals=list(map(Decimal,item['session_values'])); bar=bykey[(symbol,day)]
 expected=dict(zip(('open','high','low','close'),(vals[0],max(vals[1],vals[5]),min(vals[2],vals[6]),vals[7])))
 diff={k:{'jpx':str(v),'rakuten':bar['ohlc'][k]} for k,v in expected.items() if v!=Decimal(bar['ohlc'][k])}
 march.append(dict(symbol=symbol,date=day,differences=diff))
out=dict(role='retrospective_diagnostic_not_approval',raw_sha256=expected_hashes,monthly=results,march=march,qualified_for_real_data=False,pnl_runs=0)
parser=argparse.ArgumentParser(); parser.add_argument('--output',type=Path,required=True); p=parser.parse_args().output
with p.open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2)
print('monthly',Counter((r['symbol'],r['status']) for r in results));print('monthly differences',[(r['symbol'],r['year_month'],r['differences']) for r in results if r['status']=='DIFFERENCES']);print('march',Counter((r['symbol'],'DIFF' if r['differences'] else 'MATCH') for r in march));print('march differences',[r for r in march if r['differences']])
