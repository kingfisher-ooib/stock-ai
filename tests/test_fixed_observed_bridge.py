from datetime import date, timedelta
import hashlib
import json

import pytest
import yaml

from stock_ai.data.fixed_observed_bridge import (registered_history_sessions, prepare_registered_observed_history,
                                                 prepare_registered_from_partial_actions)
from stock_ai.data.coverage_inventory import inventory_coverage
from stock_ai.data.market_calendar import spot_sessions
from stock_ai.data.official_inventory import CANDIDATES


def test_registered_window_preserves_full_period_and_warmup():
    days=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(90)]
    periods={'validation':[days[60],days[-1]]}
    result=registered_history_sessions(periods=periods,period='validation',sessions=days,decision_day=days[75])
    assert result==days[:76]
    with pytest.raises(ValueError,match='outside registered'):
        registered_history_sessions(periods=periods,period='validation',sessions=days,decision_day=days[59])
    with pytest.raises(ValueError,match='warmup'):
        registered_history_sessions(periods=periods,period='validation',sessions=days[1:],decision_day=days[75])


def test_fixed_bridge_combines_separately_pinned_warmup_and_fixed_originals(tmp_path):
    def write(path, value):path.write_text(json.dumps(value,ensure_ascii=False))
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    holidays=tmp_path/'holidays.csv'
    holidays.write_bytes(('国民の祝日・休日月日,国民の祝日・休日名称\n'+
        ''.join(f'{year}/1/{day},fixture\n' for year in (2024,2025) for day in range(1,17))).encode('cp932'))
    rules=tmp_path/'rules.html';rules.write_text('年始3日間及び12月31日 土曜日 日曜日')
    fixed=['2025-10-20','2025-10-21','2025-10-22']
    all_days=spot_sessions(holidays.read_bytes(),start='2024-01-01',end=fixed[-1])
    warm=[d for d in all_days if d<fixed[0]][-60:]
    sources=[dict(name=name,path=path.name,sha256=sha(path),bytes=path.stat().st_size,status=200,
                  retrieved_at_utc='2025-01-20T00:00:00Z')
             for name,path in [('cabinet-holidays',holidays),('jpx-session-rules',rules)]]
    calendar=tmp_path/'calendar.json';write(calendar,dict(role='full_period_calendar_audit_no_price_verification_no_pnl',
        sources=sources,period=[fixed[0],fixed[-1]],sessions=fixed,expected_count=len(fixed)))
    config=tmp_path/'config.yaml';config.write_text(yaml.safe_dump(dict(priority=list(CANDIDATES),
        periods={'validation':[fixed[0],fixed[-1]]})))
    def source(directory,days,observed):
        directory.mkdir();requests=[]
        for symbol in CANDIDATES:
            path=directory/(symbol+'.json')
            write(path,{'data':[dict(Code=symbol+'0',Date=d,O=100,H=110,L=90,C=105,Vo=1000,Va=100000) for d in days]})
            requests.append(dict(symbol=symbol,file=path.name,sha256=sha(path),bytes=path.stat().st_size,
                url='https://api.jquants.com/v2/equities/bars/daily?code='+symbol+'0&from='+days[0]+'&to='+days[-1],
                requested_at=observed,observed_at=observed,http_status=200))
        manifest=directory/'manifest.json';write(manifest,dict(role='jquants_range_snapshot_v1',period=[days[0],days[-1]],requests=requests))
        return dict(format='jquants_range_v1',directory=directory.name,manifest_sha256=sha(manifest))
    fixed_spec=source(tmp_path/'fixed',fixed,fixed[-1]+'T07:00:00Z')
    warm_spec=source(tmp_path/'warm',warm,warm[-1]+'T07:00:00Z')
    index=tmp_path/'index.json';write(index,[fixed_spec])
    warm_index=tmp_path/'warm-index.json';write(warm_index,[warm_spec])
    as_of='2025-10-22T07:00:01Z'
    coverage=inventory_coverage(source_root=tmp_path,config_path=config,config_sha256=sha(config),
        calendar_path=calendar,calendar_sha256=sha(calendar),snapshots=[fixed_spec],as_of=as_of)
    coverage['snapshot_index_sha256']=sha(index)
    coverage_path=tmp_path/'coverage.json';write(coverage_path,coverage)
    args=dict(source_root=tmp_path,coverage_path=coverage_path,coverage_sha256=sha(coverage_path),
        config_path=config,calendar_path=calendar,snapshot_index_path=index,warmup_index_path=warm_index,
        warmup_index_sha256=sha(warm_index),audit_as_of=as_of,period='validation',symbol='1475',split_declarations=[])
    result=prepare_registered_observed_history(decision_day=fixed[-1],**args)
    assert len(result['history'].rows)==63 and result['history'].rows[0]['bar_date']==warm[0]
    assert result['pnl_runs']==0 and not result['qualified_for_real_data']
    action_source=tmp_path/'action-original.bin';action_source.write_bytes(b'synthetic split document')
    action_time='2025-01-20T00:00:00Z'
    action_rows=[dict(symbol=s,actions_complete=False,qualified_for_backtest=False) for s in CANDIDATES]
    action_rows[0].update(source='split',source_sha256=sha(action_source),observed_at=action_time,
                          ratio_new_per_old=2,market_price_switch_date=fixed[0])
    action=tmp_path/'action.json';write(action,dict(role='partial_corporate_action_evidence_not_backtest_input',
        no_pnl=True,created_at='2025-01-21T00:00:00Z',raw_directory='.',rows=action_rows,
        sources=[dict(name='split',file=action_source.name,sha256=sha(action_source),
                      bytes=action_source.stat().st_size,status=200,retrieved_at=action_time)]))
    action_args={k:v for k,v in args.items() if k!='split_declarations'}
    joined=prepare_registered_from_partial_actions(action_path=action,action_sha256=sha(action),
                                                    decision_day=fixed[-1],**action_args)
    assert joined['status']=='PROVISIONAL_NOT_EXECUTABLE' and joined['pnl_runs']==0
    assert joined['history']['history'].rows[0]['close']==52.5 and not joined['qualified_for_real_data']
    blocked=prepare_registered_from_partial_actions(action_path=action,action_sha256=sha(action),
                                                     decision_day=fixed[0],**action_args)
    assert blocked['status']=='BLOCKED' and blocked['reason']=='incomplete_observed_price_history'
    assert blocked['history'] is None and not blocked['corporate_history_complete']
    with pytest.raises(ValueError,match='incomplete observed'):
        prepare_registered_observed_history(decision_day=fixed[0],**args)
    warm_index.write_text('[]')
    with pytest.raises(ValueError,match='SHA'):
        prepare_registered_observed_history(decision_day=fixed[-1],**args)
