#!/usr/bin/env python3
"""Run the loopback-only read dashboard; it never creates decisions or orders."""

from __future__ import annotations

import argparse
import os
import threading
import time
import webbrowser
from pathlib import Path

from stock_ai.app.after_close_paper_web import PORT, make_server


def monitor_parent(server, expected_pid, *, parent_pid_fn=os.getppid, sleep_fn=time.sleep):
    while parent_pid_fn() == expected_pid:
        sleep_fn(1)
    server.shutdown()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run after-close paper dashboard (read-only)")
    parser.add_argument("--evidence-root", type=Path, default=Path("data/after-close-paper"))
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--parent-pid", type=int)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("port must be between 1024 and 65535")
    if args.parent_pid is not None:
        if args.parent_pid <= 1:
            raise SystemExit("parent pid must be greater than 1")
    server = make_server(evidence_root=args.evidence_root, port=args.port)
    if args.parent_pid is not None:
        threading.Thread(target=monitor_parent, args=(server, args.parent_pid), daemon=True).start()
    print(f"{server.store.summary()['service']} listening at http://127.0.0.1:{server.server_port}/")
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(f"http://127.0.0.1:{server.server_port}/")).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        # ``shutdown`` cannot be called by a signal handler running in the
        # same thread as serve_forever: it waits for that thread and deadlocks.
        # Let Ctrl+C leave the loop directly instead.
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
