#!/usr/bin/env python3
"""Run the local-only small-start pilot web app."""
import argparse
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from stock_ai.app.small_start_web import make_server


def monitor_parent(server,expected_pid,*,parent_pid_fn=os.getppid,sleep_fn=time.sleep):
    while parent_pid_fn()==expected_pid:sleep_fn(1)
    server.shutdown()


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--parent-pid',type=int)
    parser.add_argument('--data-dir',default=str(ROOT/'data/small-start-manual-pilot'))
    args=parser.parse_args(argv)
    if not 1024<=args.port<=65535:raise SystemExit('port must be between 1024 and 65535')
    server=make_server(root=ROOT,data_dir=args.data_dir,
        policy_path=ROOT/'config/small-start-manual-pilot-v1.json',
        quantity_policy_path=ROOT/'config/market-quantity-action-policy-v1.json',port=args.port)
    if args.parent_pid is not None:
        if args.parent_pid<=1:raise SystemExit('parent pid must be greater than 1')
        threading.Thread(target=monitor_parent,args=(server,args.parent_pid),daemon=True).start()
    url=f'http://127.0.0.1:{server.server_port}/'
    print(f'ETF Pilot Console: {url}')
    print('Local only. Orders sent: 0. Press Ctrl-C to stop.')
    if not args.no_browser:threading.Timer(.4,lambda:webbrowser.open(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
    return 0


if __name__=='__main__':raise SystemExit(main())
