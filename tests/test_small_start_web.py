import hashlib
import http.client
import importlib.util
import json
import stat
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from stock_ai.app.small_start_web import MAX_BODY, PilotServer, PilotStore, make_server


ROOT=Path(__file__).resolve().parents[1]
JST=ZoneInfo('Asia/Tokyo')


def intent(now=None):
    now=now or datetime(2026,12,15,10,5,tzinfo=JST)
    day=now.date().isoformat();exit_day=(now.date()+timedelta(days=3)).isoformat()
    observed=(now-timedelta(minutes=5)).isoformat(timespec='seconds')
    return {'intent_id':'web-20261215-001','trade_date':day,'symbol':'1475',
        'account_type':'cash','side':'BUY',
        'signal_source':'user_decision_not_system_recommendation',
        'limit_price':'401','stop_price':'396','exit_deadline':exit_day,
        'lot_size':10,'tick_size':'0.1','available_cash_yen':'69857',
        'entry_fee_yen':'0','exit_fee_yen':'0','spread_bps':'2','slippage_bps':'1',
        'round_trip_cost_reserve_yen':'50','open_positions':0,'orders_today':0,
        'unresolved_orders':0,'realized_pnl_today_yen':'0',
        'quote_evidence':{'source_id':'web-quote-1','observed_at':observed,
            'reference_price':'400'},
        'market_evidence':{'source_id':'web-market-1','observed_at':observed,
            'trading_state':'open','restriction_state':'none','acceptance_state':'accepting',
            'lower_price_limit':'300','upper_price_limit':'500'},
        'lot_evidence':{'source_id':'web-lot-1','certified':True},
        'tick_evidence':{'source_id':'web-tick-1','certified':True},
        'corporate_evidence':{'source_id':'web-corporate-1','certified':True,
            'action_state':'no_action','distribution_state':'no_event','clear_through':exit_day},
        'user_confirmations':{'symbol_selected_by_user':True,
            'gap_risk_acknowledged':True,'strategy_not_validated_acknowledged':True,
            'manual_order_entry_only':True}}


def store(tmp_path):
    return PilotStore(root=ROOT,data_dir=tmp_path/'ledger',
        policy_path=ROOT/'config/small-start-manual-pilot-v1.json',
        quantity_policy_path=ROOT/'config/market-quantity-action-policy-v1.json')


def test_store_creates_private_ready_ticket_and_never_overwrites(tmp_path):
    created=store(tmp_path);moment=datetime(2026,12,15,10,5,tzinfo=JST)
    first_name,first=created.create_ticket(intent(moment),as_of=moment.isoformat())
    second_name,second=created.create_ticket(intent(moment),as_of=moment.isoformat())
    assert first_name!=second_name
    assert first['manual_ticket']['quantity']==second['manual_ticket']['quantity']==10
    assert first['orders_sent']==first['broker_adapter_calls']==first['pnl_runs']==0
    mode=stat.S_IMODE((tmp_path/'ledger'/first_name).stat().st_mode)
    assert mode==0o600


def test_store_records_hashed_manual_result_without_order_adapter(tmp_path):
    created=store(tmp_path);moment=datetime(2026,12,15,10,5,tzinfo=JST)
    ticket_name,_=created.create_ticket(intent(moment),as_of=moment.isoformat())
    report={'reported_at':moment.isoformat(),'source_id':'broker-screen-report-1',
        'outcome':'filled','filled_quantity':10,'average_price':'400.5',
        'broker_order_id_sha256':hashlib.sha256(b'local-order-id').hexdigest(),
        'protective_exit_status':'entered_and_verified'}
    receipt_name,receipt=created.create_receipt(ticket_name,report,as_of=moment.isoformat())
    assert receipt_name.startswith('receipt-web-20261215-001-')
    assert receipt['status']=='MANUAL_FILL_RECORDED_EXIT_VERIFIED'
    assert receipt['orders_sent']==receipt['broker_adapter_calls']==receipt['pnl_runs']==0
    assert 'local-order-id' not in (tmp_path/'ledger'/receipt_name).read_text()


@pytest.mark.parametrize('ticket_name',['../ticket.json','ticket/other.json','not-a-ticket.json'])
def test_store_rejects_unsafe_or_non_ticket_paths(tmp_path,ticket_name):
    with pytest.raises(ValueError):store(tmp_path).create_receipt(ticket_name,{})


def test_intent_id_length_is_bounded_before_file_creation(tmp_path):
    moment=datetime(2026,12,15,10,5,tzinfo=JST);value=intent(moment)
    value['intent_id']='x'*97
    with pytest.raises(ValueError,match='1-96'):
        store(tmp_path).create_ticket(value,as_of=moment.isoformat())


def test_server_refuses_non_loopback_binding(tmp_path):
    created=store(tmp_path)
    with pytest.raises(ValueError,match='127.0.0.1'):
        PilotServer(('0.0.0.0',0),object,store=created,
            static_dir=ROOT/'src/stock_ai/app/static')


@pytest.fixture
def running_server(tmp_path):
    server=make_server(root=ROOT,data_dir=tmp_path/'ledger',
        policy_path=ROOT/'config/small-start-manual-pilot-v1.json',
        quantity_policy_path=ROOT/'config/market-quantity-action-policy-v1.json',port=0)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield server
    finally:server.shutdown();server.server_close();thread.join(timeout=3)


def request(server,method,path,body=None,headers=None):
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
    connection.request(method,path,body=body,headers=headers or {})
    response=connection.getresponse();raw=response.read();connection.close()
    return response,raw


def test_http_get_has_security_headers_and_no_external_assets(running_server):
    response,raw=request(running_server,'GET','/')
    assert response.status==200
    assert response.getheader('Content-Security-Policy').startswith("default-src 'self'")
    assert response.getheader('X-Frame-Options')=='DENY'
    assert running_server.session_token.encode() in raw
    page=raw.decode()
    assert 'https://' not in page and 'http://' not in page
    assert 'id="quick-form"' in page
    assert '毎回入力する5項目' in page
    assert '日次設定・詳細モード' in page
    css_response,css=request(running_server,'GET','/quick.css')
    assert css_response.status==200 and b'.quick-grid' in css


def test_health_identifies_only_local_non_ordering_pilot(running_server):
    response,raw=request(running_server,'GET','/api/health')
    assert response.status==200
    assert response.getheader('Cache-Control')=='no-store'
    assert json.loads(raw)=={'service':'stock-pj-small-start-pilot','status':'ready',
        'orders_sent':0,'broker_adapter_calls':0}


def test_http_post_requires_origin_token_and_json(running_server):
    raw=json.dumps(intent(datetime.now(JST))).encode()
    response,_=request(running_server,'POST','/api/tickets',raw,
        {'Content-Type':'application/json'})
    assert response.status==403
    headers={'Content-Type':'application/json','X-Pilot-Token':running_server.session_token,
        'Origin':f'http://127.0.0.1:{running_server.server_port}'}
    response,body=request(running_server,'POST','/api/tickets',raw,headers)
    assert response.status==201
    value=json.loads(body);assert value['result']['orders_sent']==0


def test_http_rejects_duplicate_keys_and_oversize_body(running_server):
    headers={'Content-Type':'application/json','X-Pilot-Token':running_server.session_token,
        'Origin':f'http://127.0.0.1:{running_server.server_port}'}
    response,_=request(running_server,'POST','/api/tickets',b'{"a":1,"a":2}',headers)
    assert response.status==422
    headers['Content-Length']=str(MAX_BODY+1)
    response,_=request(running_server,'POST','/api/tickets',b'{}',headers)
    assert response.status==422


def test_web_sources_have_no_broker_or_gui_automation_adapter():
    paths=[ROOT/'src/stock_ai/app/small_start_web.py',ROOT/'src/stock_ai/app/static/app.js',
        ROOT/'scripts/run_small_start_pilot_web.py']
    combined='\n'.join(path.read_text() for path in paths)
    for forbidden in ('osascript','MARKETSPEED','requests.','selenium','broker_adapter('):
        assert forbidden not in combined


def test_macos_app_is_loopback_only_and_has_no_broker_automation():
    source=(ROOT/'automation/macos/StockPJSmallStartPilot/App.swift').read_text()
    plist=(ROOT/'automation/macos/StockPJSmallStartPilot.app/Contents/Info.plist').read_text()
    build=(ROOT/'scripts/build_small_start_pilot_app.sh').read_text()
    runner=(ROOT/'scripts/run_small_start_pilot_web.py').read_text()
    assert 'http://127.0.0.1:8765/' in source
    assert 'stock-pj-small-start-pilot' in source
    assert 'host == "127.0.0.1"' in source and 'port == 8765' in source
    assert 'start_new_session' not in source
    assert '--no-browser' in source
    assert '--parent-pid' in source
    assert 'applicationShouldTerminateAfterLastWindowClosed' in source
    assert 'applicationShouldHandleReopen' in source
    assert 'moveToActiveSpace' in source
    for forbidden in ('MARKETSPEED','osascript','broker_adapter(','/api/orders','注文送信'):
        assert forbidden not in source
    assert 'com.yuki.stock-pj.small-start-pilot' in plist
    assert 'NSAllowsLocalNetworking' in plist
    assert 'swiftc' in build and 'codesign' in build
    assert '-target arm64-apple-macos13.0' in build
    assert "parser.add_argument('--parent-pid',type=int)" in runner
    assert 'parent_pid_fn=os.getppid' in runner and 'server.shutdown()' in runner


def test_parent_monitor_stops_only_after_expected_parent_changes():
    path=ROOT/'scripts/run_small_start_pilot_web.py'
    spec=importlib.util.spec_from_file_location('run_small_start_pilot_web',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    class Server:
        stopped=False
        def shutdown(self):self.stopped=True
    server=Server();parents=iter((42,42,1));sleeps=[]
    module.monitor_parent(server,42,parent_pid_fn=lambda:next(parents),sleep_fn=sleeps.append)
    assert sleeps==[1,1] and server.stopped


def test_quick_mode_reuses_only_same_day_local_profile_and_keeps_server_authority():
    script=(ROOT/'src/stock_ai/app/static/app.js').read_text()
    assert "PROFILE_PREFIX='stock-pilot-daily-v1:'" in script
    assert "value.trade_date===todayString()" in script
    assert "post('/api/tickets',intentFromQuick())" in script
    assert "build_manual_order_ticket" not in script
    assert "removeProfile(value.result.symbol)" in script
