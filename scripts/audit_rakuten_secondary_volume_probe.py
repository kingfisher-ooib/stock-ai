from pathlib import Path
from zipfile import ZipFile
from datetime import date
from decimal import Decimal
import argparse,csv,io,json,re
from stock_ai.data.official_inventory import verified_bytes
R=Path('/Users/yuki/dev/stock-pj')
plan=json.loads(verified_bytes(R/'data/results/secondary-history-2024-inspection-plan-2026-12-03-v2.json','a73dbcf9273308ad09793abca7a5f0ea0a6806e4a96eacd28d0f3b24a878a029'))
arc=R/'data/raw/secondary-history-2024-20261203-v1/original.zip';verified_bytes(arc,plan['archive_sha256']); targets=('1306','1321'); rk={}
hashes={'1306':'c9e1c62020d28cad768a89b0606588254382962892614b2468c835bf9ecd972c','1321':'0f4cccb749d9413ffbc5f9ebbd7cfbb227c8cdc3f6f6bef7180b775d985c80bb'}
for s in targets:
 raw=verified_bytes(R/f'data/raw/manual-rakuten-{s}-20261203-v1/original.csv',hashes[s])
 with io.StringIO(raw.decode('utf-8-sig'),newline='') as f:
  for r in csv.DictReader(f):
   if r['日付'].startswith('2024/05/'):
    rk[(s,r['日付'].replace('/','-'))]=int(r['出来高'].replace(',',''))
found={}
with ZipFile(arc) as z:
 members=z.infolist()
 if len(members)>plan['max_archive_members'] or sum(m.file_size for m in members)>plan['max_total_uncompressed_bytes']:raise ValueError('bounds')
 selected=[m for m in members if re.fullmatch(plan['selection_regex'],m.filename,re.I)]
 if len(selected)>plan['max_selected_members'] or any(m.file_size>plan['max_selected_file_bytes'] for m in selected):raise ValueError('bounds')
 for m in selected:
  token=re.search(r'(24\d{4})\.txt$',m.filename,re.I).group(1); day=date.fromisoformat(f'20{token[:2]}-{token[2:4]}-{token[4:]}').isoformat()
  if not day.startswith('2024-05-'):continue
  lines=z.read(m).decode('cp932').splitlines()
  if lines[0].split()[0]!=day.replace('-',''):raise ValueError('date')
  for line in lines[1:]:
   row=line.split('\t')
   if row[0] in targets:
    key=(row[0],day)
    if key in found:raise ValueError('duplicate')
    found[key]=str(Decimal(row[6])*1000)
res=[]
for key,value in sorted(rk.items()):
 raw=found.get(key);res.append({'symbol':key[0],'date':key[1],'rakuten_display':value,'secondary_last_field_times_1000':raw,'equal':None if raw is None else Decimal(raw)==value})
out={'role':'secondary_hypothesis_not_primary_evidence','archive_sha256':plan['archive_sha256'],'rakuten_sha256':hashes,'description':'Last field unit and market scope unconfirmed; multiplied by 1000 only for exploratory comparison','rows':res,'eligible':False,'pnl_runs':0}
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);p=parser.parse_args().output
with p.open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2)
print('rows',len(res),'equal',sum(r['equal'] is True for r in res),'differ',sum(r['equal'] is False for r in res),'missing',sum(r['equal'] is None for r in res));print([r for r in res if r['equal'] is not True])
