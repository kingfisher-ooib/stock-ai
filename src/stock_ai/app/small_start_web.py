"""Local-only HTTP interface for the manual small-start pilot."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from stock_ai.backtest.small_start_manual_pilot import (
    build_manual_order_ticket,load_manual_pilot_policy,record_manual_execution_report)
from stock_ai.data.jquants_audit import _object


JST=ZoneInfo('Asia/Tokyo');MAX_BODY=256*1024
SAFE_NAME=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,219}$')
SAFE_INTENT_ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$')


def _write_new(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(descriptor,'w',encoding='utf-8') as handle:
        json.dump(value,handle,ensure_ascii=False,indent=2,sort_keys=True);handle.write('\n')


def _safe_id(value):
    if not isinstance(value,str) or not SAFE_NAME.fullmatch(value):
        raise ValueError('intent_id must use letters, numbers, dot, underscore or hyphen')
    return value


def _intent_id(value):
    if not isinstance(value,str) or not SAFE_INTENT_ID.fullmatch(value):
        raise ValueError('intent_id must be 1-96 safe filename characters')
    return value


class PilotStore:
    def __init__(self,*,root,data_dir,policy_path,quantity_policy_path):
        self.root=Path(root).resolve();self.data_dir=Path(data_dir).resolve()
        self.policy_path=Path(policy_path).resolve()
        self.quantity_policy_path=Path(quantity_policy_path).resolve()
        self.policy,self.policy_sha=load_manual_pilot_policy(self.policy_path)
        self.template=json.loads((self.root/'config/small-start-manual-intent-template-v1.json').read_bytes(),
            object_pairs_hook=_object)

    def create_ticket(self,intent,*,as_of=None):
        moment=as_of or datetime.now(JST).isoformat(timespec='seconds')
        result=build_manual_order_ticket(intent=intent,as_of=moment,policy=self.policy,
            policy_sha256=self.policy_sha,quantity_policy_path=self.quantity_policy_path)
        result['app_created_at']=moment
        canonical=(json.dumps(intent,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n').encode()
        result['intent_sha256']=hashlib.sha256(canonical).hexdigest()
        intent_id=_intent_id(intent['intent_id']);suffix=secrets.token_hex(4)
        path=self.data_dir/f'ticket-{intent_id}-{suffix}.json';_write_new(path,result)
        return path.name,result

    def create_receipt(self,ticket_name,report,*,as_of=None):
        ticket_name=_safe_id(ticket_name)
        if not ticket_name.startswith('ticket-') or not ticket_name.endswith('.json'):
            raise ValueError('safe ticket file required')
        ticket_path=(self.data_dir/ticket_name).resolve()
        if ticket_path.parent!=self.data_dir or not ticket_path.is_file():
            raise ValueError('ticket file not found')
        raw=ticket_path.read_bytes();report=dict(report)
        report['ticket_sha256']=hashlib.sha256(raw).hexdigest()
        moment=as_of or datetime.now(JST).isoformat(timespec='seconds')
        result=record_manual_execution_report(ticket_raw=raw,report=report,as_of=moment)
        result['app_created_at']=moment
        suffix=secrets.token_hex(4);intent_id=_intent_id(result['intent_id'])
        path=self.data_dir/f'receipt-{intent_id}-{suffix}.json';_write_new(path,result)
        return path.name,result

    def history(self):
        if not self.data_dir.exists():return []
        rows=[]
        for path in sorted(self.data_dir.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:100]:
            if not SAFE_NAME.fullmatch(path.name):continue
            try:value=json.loads(path.read_bytes(),object_pairs_hook=_object)
            except (OSError,ValueError,json.JSONDecodeError):continue
            rows.append({'file':path.name,'kind':'receipt' if path.name.startswith('receipt-') else 'ticket',
                'status':value.get('status','UNKNOWN'),'symbol':value.get('symbol'),
                'intent_id':value.get('intent_id'),'created_at':value.get('app_created_at'),
                'manual_ticket':value.get('manual_ticket')})
        return rows


class PilotServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,handler,*,store,static_dir):
        if address[0]!='127.0.0.1':raise ValueError('small-start app must bind to 127.0.0.1')
        super().__init__(address,handler);self.store=store
        self.static_dir=Path(static_dir).resolve();self.session_token=secrets.token_urlsafe(32)


class PilotHandler(BaseHTTPRequestHandler):
    server_version='StockPilot/1';sys_version=''
    def log_message(self,format,*args):
        print(f'{self.log_date_time_string()} {self.client_address[0]} {format%args}')

    def _headers(self,status,content_type,length):
        self.send_response(status);self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(length));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()

    def _send(self,status,value):
        raw=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
        self._headers(status,'application/json; charset=utf-8',len(raw));self.wfile.write(raw)

    def _asset(self,name,content_type):
        if name not in ('index.html','app.css','quick.css','app.js'):
            self._send(HTTPStatus.NOT_FOUND,{'error':'not_found'});return
        raw=(self.server.static_dir/name).read_bytes()
        if name=='index.html':raw=raw.replace(b'__SESSION_TOKEN__',self.server.session_token.encode())
        self._headers(HTTPStatus.OK,content_type,len(raw));self.wfile.write(raw)

    def do_GET(self):
        path=urlparse(self.path).path
        if path=='/':self._asset('index.html','text/html; charset=utf-8')
        elif path=='/api/health':self._send(HTTPStatus.OK,{
            'service':'stock-pj-small-start-pilot','status':'ready',
            'orders_sent':0,'broker_adapter_calls':0})
        elif path=='/app.css':self._asset('app.css','text/css; charset=utf-8')
        elif path=='/quick.css':self._asset('quick.css','text/css; charset=utf-8')
        elif path=='/app.js':self._asset('app.js','text/javascript; charset=utf-8')
        elif path=='/api/state':self._send(HTTPStatus.OK,{'policy':self.server.store.policy,
            'template':self.server.store.template,'history':self.server.store.history()})
        else:self._send(HTTPStatus.NOT_FOUND,{'error':'not_found'})

    def _authorized(self):
        expected=f'http://127.0.0.1:{self.server.server_port}'
        return (self.headers.get('Origin')==expected
            and secrets.compare_digest(self.headers.get('X-Pilot-Token',''),
                self.server.session_token)
            and self.headers.get_content_type()=='application/json')

    def _body(self):
        try:length=int(self.headers.get('Content-Length',''))
        except ValueError:raise ValueError('valid Content-Length required') from None
        if not 0<length<=MAX_BODY:raise ValueError('JSON body size outside limit')
        return json.loads(self.rfile.read(length),object_pairs_hook=_object)

    def do_POST(self):
        if not self._authorized():self._send(HTTPStatus.FORBIDDEN,{'error':'forbidden'});return
        try:
            body=self._body();path=urlparse(self.path).path
            if path=='/api/tickets':file_name,result=self.server.store.create_ticket(body)
            elif path=='/api/receipts':
                if not isinstance(body,dict) or set(body)!={'ticket_file','report'}:
                    raise ValueError('ticket_file and report required')
                file_name,result=self.server.store.create_receipt(body['ticket_file'],body['report'])
            else:self._send(HTTPStatus.NOT_FOUND,{'error':'not_found'});return
            self._send(HTTPStatus.CREATED,{'file':file_name,'result':result})
        except (ValueError,KeyError,json.JSONDecodeError) as exc:
            self._send(HTTPStatus.UNPROCESSABLE_ENTITY,{'error':type(exc).__name__,'message':str(exc)})
        except FileExistsError:
            self._send(HTTPStatus.CONFLICT,{'error':'exclusive_output_collision'})


def make_server(*,root,data_dir,policy_path,quantity_policy_path,port=8765):
    root=Path(root).resolve();store=PilotStore(root=root,data_dir=data_dir,
        policy_path=policy_path,quantity_policy_path=quantity_policy_path)
    return PilotServer(('127.0.0.1',port),PilotHandler,store=store,
        static_dir=root/'src/stock_ai/app/static')
