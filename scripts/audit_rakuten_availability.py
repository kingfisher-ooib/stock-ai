import argparse,csv,io,json
from pathlib import Path
from stock_ai.data.official_inventory import verified_bytes
R=Path('/Users/yuki/dev/stock-pj')
refs={'coverage':('data/results/swing-fixed-period-coverage-2026-12-03-v2.json','804113142501985849dd012be9ed8a7ddb609efcd30be724b2350bbac97f815e'),'corporate':('data/results/corporate-gap-inventory-2026-12-03-v5.json','d972ab0bb8eac812808c22c4b84e8f92f073a7a30adc74ddd55fe1761edc3c52'),'warmup':('data/results/extra-warmup-source-inventory-2026-11-26-v1.json','a6c935d8b32ac205695bc2f89e8def5261adb78e5440939950be3d152455892b'),'gate':('data/results/market-research-15-visual-rows-2026-12-03-v1.json','e8a6f31ec133e5d3501ef165b66966e1295808d349af2cf6a3abca59b1022fdc')}
x={name:json.loads(verified_bytes(R/path,sha)) for name,(path,sha) in refs.items()}
hashes={'1306':'c9e1c62020d28cad768a89b0606588254382962892614b2468c835bf9ecd972c','1321':'0f4cccb749d9413ffbc5f9ebbd7cfbb227c8cdc3f6f6bef7180b775d985c80bb','1346':'e7ceda979130f82cd2ef1b99fbce052fad1bcf21f2b90199bab2e86cadd918c1','1475':'ec48bbba0c2a56ccfc2023fa0adb28bbc8e51ca4c6b921cc9185de69caf6c370','2558':'4a07cb6cb78d63af338e075bafe2713d8e2525f911d575723712094a129f42f8'}
out=[]
for s in ('1475','1306','1321','1346','2558'):
 raw=verified_bytes(R/f'data/raw/manual-rakuten-{s}-20261203-v1/original.csv',hashes[s]); ds=[r['日付'].replace('/','-') for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))]
 if len(ds)!=len(set(ds)):raise ValueError('duplicate')
 info=x['coverage']['inventory'][s]; missing=set(info['raw_missing_sessions']); added=set(ds)&missing; remainder=sorted(missing-set(ds)); warm=next(a for a in x['warmup']['inventory'] if a['symbol']==s); corp=next(a for a in x['corporate']['inventory'] if a['symbol']==s); gate=next(a for a in x['gate']['summary']['inventory'] if a['symbol']==s)
 out.append({'symbol':s,'fixed_expected_days':info['expected'],'old_available':info['raw_available'],'new_source_rows':len(ds),'new_source_dates_filling_old_missing':len(added),'new_source_overlaps':len(set(ds)-missing),'potential_union_available':info['raw_available']+len(added),'remaining_fixed_dates':remainder,'historical_warmup_missing_dates':warm['extra_missing_sessions'],'corporate_known_distributions':corp['known_distribution_rows'],'corporate_gaps':corp['corporate_missing'],'distribution_event_gaps':corp['event_gaps'],'previous_gate_findings':gate['findings'],'current_qualification':'excluded_pending_full_quality_gate','qualified_for_real_data':False})
result={'role':'candidate_availability_diagnostic_not_qualification','input_hashes':{k:v[1] for k,v in refs.items()},'rakuten_hashes':hashes,'limits':['Potential union is source availability only; overlaps have not been resolved into authoritative daily data','Warmup inventory is dated 2026-11-26 and has not been positively reaudited against newer sources','Existing gate predates Rakuten data and its authorization remains zero','All dates require quality, point in time and corporate-action checks'],'pnl_runs':0,'inventory':out}
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);path=parser.parse_args().output
with path.open('x') as f:json.dump(result,f,ensure_ascii=False,indent=2)
for a in out:print(a['symbol'],a['potential_union_available'],len(a['remaining_fixed_dates']),len(a['historical_warmup_missing_dates']),a['corporate_known_distributions'])
