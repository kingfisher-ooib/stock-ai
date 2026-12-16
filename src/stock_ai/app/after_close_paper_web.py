"""Loopback-only, read-only dashboard for verified paper-loop evidence."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from stock_ai.paper_loop.audit import AuditError, audit_evidence
from stock_ai.paper_loop.analysis import AnalysisError, analyze_synthetic_ledger
from stock_ai.paper_loop.checkpoints import (
    CheckpointError,
    DashboardCheckpoint,
    build_dashboard_checkpoint,
    load_dashboard_checkpoint,
)
from stock_ai.paper_loop.contracts import RunMode
from stock_ai.paper_loop.ledger import EventLedger, LedgerCorruption
from stock_ai.paper_loop.portfolio_replay import PortfolioReplayError, replay_synthetic_portfolio


SERVICE = "stock-pj-after-close-paper"
PORT = 8766
_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")

# A successful synthetic ledger is not market-readiness evidence.  Keep this
# explicit and fixed, so a dashboard can never imply permission by omission.
MARKET_OBSERVATION_GATES: tuple[tuple[str, str], ...] = (
    ("ohlcv_calendar", "日足と取引日カレンダー"),
    ("trading_halt", "売買停止"),
    ("lot_history", "売買単位の履歴"),
    ("tick_and_price_limit", "呼値・値幅制限"),
    ("corporate_actions", "企業行動"),
    ("distributions", "分配金"),
    ("execution_cost", "費用"),
    ("model_fill_assumption", "約定仮定"),
    ("period_classification", "期間区分"),
)


class DashboardError(ValueError):
    """Raised when a dashboard is configured outside its safe boundary."""


def _public_checkpoint(checkpoint: DashboardCheckpoint) -> dict[str, object]:
    return {
        "trade_date": checkpoint.trade_date,
        "event_count": checkpoint.event_count,
        "next_sequence": checkpoint.next_sequence,
        "event_type_counts": dict(checkpoint.event_type_counts),
        "replay_sha256": checkpoint.replay_sha256,
        "checkpoint_sha256": checkpoint.checkpoint_sha256,
    }


def _market_observation_gate_summary() -> list[dict[str, str]]:
    return [
        {
            "category": category,
            "label": label,
            "status": "MISSING_EVIDENCE",
            "reason": "合成リハーサルの証拠は市場観測の品質証拠に転用できません。",
        }
        for category, label in MARKET_OBSERVATION_GATES
    ]


class DashboardStore:
    """Read model which accepts a checkpoint only if the chain still matches it."""

    def __init__(self, ledger: EventLedger | None, *, evidence_root: Path | None = None) -> None:
        if ledger is not None and not isinstance(ledger, EventLedger):
            raise DashboardError("ledger must be an EventLedger or None")
        if ledger is not None and ledger.mode is not RunMode.SYNTHETIC_REHEARSAL:
            raise DashboardError("dashboard starts only in SYNTHETIC_REHEARSAL")
        self.ledger = ledger
        self.evidence_root = evidence_root.resolve() if evidence_root is not None else (
            ledger.root if ledger is not None else None
        )

    def _open_ledger_if_ready(self) -> EventLedger | None:
        if self.ledger is not None:
            return self.ledger
        if self.evidence_root is None:
            return None
        required = (
            self.evidence_root,
            self.evidence_root / "events" / "synthetic",
            self.evidence_root / "checkpoints" / "synthetic",
            self.evidence_root / "locks",
        )
        if not all(path.is_dir() and not path.is_symlink() for path in required):
            return None
        self.ledger = EventLedger(
            self.evidence_root,
            experiment_id="after-close-paper-v1",
            mode=RunMode.SYNTHETIC_REHEARSAL,
        )
        return self.ledger

    def _checkpoint_paths(self) -> list[Path]:
        ledger = self._open_ledger_if_ready()
        if ledger is None:
            return []
        paths: list[Path] = []
        for path in ledger.checkpoints_root.rglob("*"):
            if path.is_symlink():
                raise DashboardError("checkpoint symlink is forbidden")
            if path.is_dir() or path.name.startswith(".tmp-"):
                continue
            if path.suffix != ".json":
                raise DashboardError("unexpected checkpoint artifact")
            if path.parent.parent != ledger.checkpoints_root:
                raise DashboardError("invalid checkpoint directory layout")
            paths.append(path)
        return sorted(paths)

    def summary(self) -> dict[str, object]:
        base: dict[str, object] = {
            "service": SERVICE,
            "mode": RunMode.SYNTHETIC_REHEARSAL.value,
            "market_observation": "BLOCKED",
            "orders_sent": 0,
            "broker_adapter_calls": 0,
            "pnl_label": "synthetic_modeled_pnl_only",
            "market_observation_gates": _market_observation_gate_summary(),
        }
        paths = self._checkpoint_paths()
        if not paths:
            return dict(base, status="NO_VERIFIED_CHECKPOINT", checkpoint=None, timeline=[])
        ledger = self._open_ledger_if_ready()
        if ledger is None:
            return dict(base, status="NO_VERIFIED_CHECKPOINT", checkpoint=None, timeline=[])
        try:
            checkpoint = load_dashboard_checkpoint(paths[-1])
            current = build_dashboard_checkpoint(
                ledger, trade_date=checkpoint.trade_date
            )
        except (CheckpointError, LedgerCorruption) as exc:
            return dict(base, status="CHECKPOINT_INVALID", checkpoint=None, reason=str(exc), timeline=[])
        if checkpoint != current:
            return dict(base, status="STALE_CHECKPOINT", checkpoint=None, timeline=[])
        try:
            audit = audit_evidence(ledger).document()
        except AuditError as exc:
            return dict(
                base,
                status="AUDIT_INVALID",
                checkpoint=None,
                timeline=[],
                reason=str(exc),
            )
        if audit["status"] != "VERIFIED":
            return dict(
                base,
                status="AUDIT_INVALID",
                checkpoint=None,
                timeline=[],
                reason=f"evidence audit status is {audit['status']}",
            )
        timeline = self._timeline(ledger)
        try:
            analysis = analyze_synthetic_ledger(ledger).document()
        except AnalysisError as exc:
            return dict(
                base,
                status="VERIFIED",
                checkpoint=_public_checkpoint(checkpoint),
                analysis_status="UNAVAILABLE_INVALID_SYNTHETIC_CLOSE_EVIDENCE",
                synthetic_modeled_pnl_yen=None,
                synthetic_closed_positions=0,
                timeline=timeline,
                analysis=None,
                analysis_reason=str(exc),
                audit=audit,
            )
        try:
            portfolio = replay_synthetic_portfolio(ledger)
            portfolio_document: dict[str, object] = {
                "available_cash_yen": str(portfolio.available_cash_yen),
                "reserved_cash_yen": str(portfolio.reserved_cash_yen),
                "unsettled_proceeds_yen": str(portfolio.unsettled_proceeds_yen),
                "open_positions": len(portfolio.positions),
                "pending_orders": len(portfolio.pending_orders),
            }
        except PortfolioReplayError as exc:
            portfolio_document = {"status": "UNAVAILABLE", "reason": str(exc)}
        return dict(
            base,
            status="VERIFIED",
            checkpoint=_public_checkpoint(checkpoint),
            analysis_status=analysis["status"],
            synthetic_modeled_pnl_yen=analysis["total_modeled_pnl_yen"],
            synthetic_closed_positions=analysis["modeled_closed_positions"],
            timeline=timeline,
            analysis=analysis,
            portfolio=portfolio_document,
            audit=audit,
        )

    def _verified_events(self) -> tuple[dict[str, object], tuple[object, ...]]:
        """Read events only when the current chain still matches its checkpoint."""
        summary = self.summary()
        if summary["status"] != "VERIFIED":
            raise DashboardError(f"verified evidence is unavailable: {summary['status']}")
        ledger = self._open_ledger_if_ready()
        checkpoint = summary["checkpoint"]
        if ledger is None or not isinstance(checkpoint, dict):
            raise DashboardError("verified evidence disappeared")
        try:
            current = build_dashboard_checkpoint(ledger, trade_date=str(checkpoint["trade_date"]))
        except (CheckpointError, LedgerCorruption) as exc:
            raise DashboardError(f"verified evidence changed: {exc}") from exc
        if _public_checkpoint(current) != checkpoint:
            raise DashboardError("verified evidence changed during read")
        return summary, ledger.scan().events

    @staticmethod
    def _public_json_value(value: object) -> object:
        """Copy immutable contract values into JSON-native read-only output."""
        if isinstance(value, Mapping):
            return {str(key): DashboardStore._public_json_value(item) for key, item in value.items()}
        if isinstance(value, tuple):
            return [DashboardStore._public_json_value(item) for item in value]
        return value

    @staticmethod
    def _public_event(event: object) -> dict[str, object]:
        # EventEnvelope is intentionally kept behind a narrow JSON view.  The
        # synthetic contract contains no credentials and has no raw-file paths.
        required = (
            "event_id", "event_type", "trade_date", "sequence", "stage",
            "recorded_at", "record_hash", "parent_event_sha256", "payload",
        )
        if any(not hasattr(event, field) for field in required):
            raise DashboardError("unexpected event object")
        return {
            field: DashboardStore._public_json_value(getattr(event, field))
            for field in required
        }

    def day(self, trade_date: str) -> dict[str, object]:
        try:
            date.fromisoformat(trade_date)
        except (TypeError, ValueError) as exc:
            raise DashboardError("trade_date must be ISO date") from exc
        summary, events = self._verified_events()
        return {
            "service": SERVICE,
            "mode": RunMode.SYNTHETIC_REHEARSAL.value,
            "status": "VERIFIED",
            "trade_date": trade_date,
            "checkpoint": summary["checkpoint"],
            "events": [self._public_event(event) for event in events if event.trade_date == trade_date],
            "orders_sent": 0,
            "broker_adapter_calls": 0,
        }

    def positions(self) -> dict[str, object]:
        summary, _ = self._verified_events()
        portfolio = summary.get("portfolio")
        audit = summary.get("audit")
        if not isinstance(portfolio, dict) or not isinstance(audit, dict):
            raise DashboardError("verified portfolio is unavailable")
        return {
            "service": SERVICE,
            "mode": RunMode.SYNTHETIC_REHEARSAL.value,
            "status": "VERIFIED",
            "portfolio": portfolio,
            "symbol_states": audit["symbol_states"],
            "orders_sent": 0,
            "broker_adapter_calls": 0,
        }

    def evidence(self, event_id: str) -> dict[str, object]:
        if _EVENT_ID_RE.fullmatch(event_id) is None:
            raise DashboardError("event_id is invalid")
        summary, events = self._verified_events()
        event = next((item for item in events if item.event_id == event_id), None)
        if event is None:
            raise DashboardError("event_id was not found")
        return {
            "service": SERVICE,
            "mode": RunMode.SYNTHETIC_REHEARSAL.value,
            "status": "VERIFIED",
            "checkpoint": summary["checkpoint"],
            "event": self._public_event(event),
            "orders_sent": 0,
            "broker_adapter_calls": 0,
        }

    @staticmethod
    def _timeline(ledger: EventLedger) -> list[dict[str, object]]:
        result: list[dict[str, object]] = []
        for event in ledger.scan().events[-20:]:
            symbol = event.payload.get("symbol")
            result.append(
                {
                    "sequence": event.sequence,
                    "trade_date": event.trade_date,
                    "event_type": event.event_type,
                    "symbol": symbol if isinstance(symbol, str) else "portfolio",
                }
            )
        return result


def _render_page(summary: dict[str, object]) -> bytes:
    status = html.escape(str(summary["status"]))
    checkpoint = summary.get("checkpoint")
    event_count = checkpoint.get("event_count", "—") if isinstance(checkpoint, dict) else "—"
    checkpoint_trade_date = checkpoint.get("trade_date", "—") if isinstance(checkpoint, dict) else "—"
    replay_sha = checkpoint.get("replay_sha256", "—") if isinstance(checkpoint, dict) else "—"
    checkpoint_sha = checkpoint.get("checkpoint_sha256", "—") if isinstance(checkpoint, dict) else "—"
    pnl = summary.get("synthetic_modeled_pnl_yen")
    pnl_text = html.escape(str(pnl)) + " 円" if pnl is not None else "—"
    analysis = html.escape(str(summary.get("analysis_status", "WAITING_FOR_EVIDENCE")))
    portfolio = summary.get("portfolio")
    available_cash = portfolio.get("available_cash_yen", "—") if isinstance(portfolio, dict) else "—"
    reserved_cash = portfolio.get("reserved_cash_yen", "—") if isinstance(portfolio, dict) else "—"
    unsettled = portfolio.get("unsettled_proceeds_yen", "—") if isinstance(portfolio, dict) else "—"
    open_positions = portfolio.get("open_positions", "—") if isinstance(portfolio, dict) else "—"
    pending_orders = portfolio.get("pending_orders", "—") if isinstance(portfolio, dict) else "—"
    audit = summary.get("audit")
    symbol_states = audit.get("symbol_states", {}) if isinstance(audit, dict) else {}
    policy_sha = audit.get("policy_sha256", "—") if isinstance(audit, dict) else "—"
    source_manifest_sha = audit.get("source_manifest_sha256", "—") if isinstance(audit, dict) else "—"
    symbol_state_rows = "".join(
        "<tr><th>{symbol}</th><td><code>{state}</code></td></tr>".format(
            symbol=html.escape(str(symbol)), state=html.escape(str(state)),
        )
        for symbol, state in sorted(symbol_states.items())
    ) or "<tr><td colspan=\"2\">検証済みの銘柄状態はありません。</td></tr>"
    gates = summary.get("market_observation_gates", [])
    gate_rows = "".join(
        "<tr><th>{label}</th><td><span class=\"blocked\">証拠待ち</span></td></tr>".format(
            label=html.escape(str(item.get("label", "—"))),
        )
        for item in gates if isinstance(item, dict)
    ) or "<tr><td colspan=\"2\">市場観測の要件を確認できません。</td></tr>"
    timeline_items = summary.get("timeline", [])
    timeline = "".join(
        "<li><span class=\"step\">{sequence:02d}</span><div><strong>{event}</strong><small>{date} · {symbol}</small></div></li>".format(
            sequence=int(item["sequence"]), event=html.escape(str(item["event_type"])),
            date=html.escape(str(item["trade_date"])), symbol=html.escape(str(item["symbol"])),
        )
        for item in timeline_items if isinstance(item, dict)
    )
    if not timeline:
        timeline = "<li class=\"empty\">まだ検証済みのリハーサルはありません。<code>run_after_close_paper_rehearsal.py</code> を実行してください。</li>"
    analysis_document = summary.get("analysis")
    cohort_names = {
        "signals": "シグナル組合せ",
        "prior20_volume_ratio": "出来高比帯",
        "turnover_yen": "売買代金帯",
        "exit_reason": "退出理由",
    }
    cohort_blocks: list[str] = []
    if isinstance(analysis_document, dict) and isinstance(analysis_document.get("cohorts"), dict):
        for key, title in cohort_names.items():
            rows = analysis_document["cohorts"].get(key)
            if not isinstance(rows, list):
                continue
            rendered_rows = "".join(
                "<tr><th>{label}</th><td>{count}件</td><td>{pnl} 円</td></tr>".format(
                    label=html.escape(str(row.get("label", "—"))),
                    count=html.escape(str(row.get("closed_positions", "—"))),
                    pnl=html.escape(str(row.get("total_modeled_pnl_yen", "—"))),
                )
                for row in rows if isinstance(row, dict)
            ) or "<tr><td colspan=\"3\">該当する決済はありません。</td></tr>"
            cohort_blocks.append(
                f"<article class=\"cohort\"><h3>{title}</h3><table><thead><tr><th>区分</th><th>件数</th><th>合成損益</th></tr></thead><tbody>{rendered_rows}</tbody></table></article>"
            )
    cohorts = "".join(cohort_blocks) or "<p class=\"empty\">決済済みの合成記録が揃うと、固定分類の集計を表示します。</p>"
    sample_note = "件数が30未満のため、戦略の有効性は判断しません。" if summary.get("analysis_status") == "INSUFFICIENT_SAMPLE" else "この表示は固定分類の記録であり、自動調整には使いません。"
    document = f"""<!doctype html>
<html lang=\"ja\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><meta http-equiv=\"refresh\" content=\"30\">
<title>After-close paper dashboard</title>
<style>
:root{{--ink:#1f2933;--muted:#61717d;--paper:#f5f2e9;--rule:#cfcdc4;--navy:#173c4c;--teal:#25766a;--amber:#b36e20;--wash:#e4eee9;--blocked:#8b3a1b}}
*{{box-sizing:border-box}}body{{margin:0;background:linear-gradient(105deg,#e7e4dc,#f5f2e9 46%,#e2ece8);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Hiragino Sans",sans-serif}}
main{{max-width:980px;margin:0 auto;padding:42px 22px 64px}}header{{display:flex;justify-content:space-between;gap:24px;align-items:flex-start;border-bottom:2px solid var(--ink);padding-bottom:22px}}h1{{font:700 clamp(2rem,6vw,4.7rem)/.92 ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:-.09em;margin:0;text-transform:uppercase}}.eyebrow,small,code{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}}.eyebrow{{font-size:.74rem;letter-spacing:.12em;color:var(--teal);font-weight:700;margin:0 0 12px}}.status{{background:var(--navy);color:white;font:700 .7rem ui-monospace,monospace;letter-spacing:.09em;padding:8px 10px;white-space:nowrap}}.status::before{{content:"●";color:#8fe0b2;margin-right:6px}}.note{{max-width:38rem;color:var(--muted);line-height:1.7;margin:22px 0 30px}}.ledger{{display:grid;grid-template-columns:repeat(4,1fr);border:1px solid var(--rule);background:var(--paper)}}.card{{padding:18px;border-right:1px solid var(--rule)}}.card:last-child{{border:0}}.label{{display:block;color:var(--muted);font-size:.72rem;letter-spacing:.06em;text-transform:uppercase}}.metric{{font:700 clamp(1.25rem,2.7vw,2.1rem)/1.2 ui-monospace,monospace;margin-top:7px;letter-spacing:-.06em}}.analysis{{color:var(--teal);font-size:.72rem;margin-top:8px;overflow-wrap:anywhere}}section{{margin-top:38px}}h2{{font:700 1rem ui-monospace,monospace;letter-spacing:.03em;margin:0 0 13px}}h3{{font:700 .78rem ui-monospace,monospace;margin:0;padding:12px 14px;border-bottom:1px solid var(--rule)}}.cohorts{{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}}.cohort{{background:var(--paper);border:1px solid var(--rule)}}table{{border-collapse:collapse;width:100%;font-size:.76rem}}th,td{{padding:9px 13px;text-align:left;border-bottom:1px solid #e0ded7}}th{{font-weight:600}}thead{{color:var(--muted)}}tbody tr:last-child th,tbody tr:last-child td{{border-bottom:0}}.blocked{{color:var(--blocked);font:700 .7rem ui-monospace,monospace;letter-spacing:.05em}}ol{{list-style:none;padding:0;margin:0;border-top:1px solid var(--rule)}}li{{display:grid;grid-template-columns:64px 1fr;gap:12px;align-items:start;padding:13px 0;border-bottom:1px solid var(--rule)}}.step{{font:700 1.1rem ui-monospace,monospace;color:var(--amber)}}strong{{display:block;font:700 .92rem ui-monospace,monospace}}small{{display:block;color:var(--muted);margin-top:4px;font-size:.72rem}}.empty{{display:block;color:var(--muted);line-height:1.8}}code{{font-size:.75rem;background:#e5e3dc;padding:2px 4px}}footer{{margin-top:38px;color:var(--muted);font-size:.78rem;line-height:1.7;border-top:1px solid var(--rule);padding-top:15px}}@media(max-width:620px){{main{{padding:28px 16px}}header{{display:block}}.status{{display:inline-block;margin-top:16px}}.ledger,.cohorts{{grid-template-columns:1fr}}.card{{border-right:0;border-bottom:1px solid var(--rule)}}.card:last-child{{border-bottom:0}}}}
</style></head><body><main><header><div><p class=\"eyebrow\">LOCAL · READ ONLY · SYNTHETIC</p><h1>Paper<br>Ledger</h1></div><span class=\"status\">{status}</span></header>
<p class=\"note\">引け後研究ループの検証済み記録です。実注文・デモ注文・証券会社API・外部ネットワーク接続は使用しません。市場観測は停止中です。表示は30秒ごとにローカルの検証済み記録を再読込します。</p>
<div class=\"ledger\"><div class=\"card\"><span class=\"label\">Verified events</span><div class=\"metric\">{html.escape(str(event_count))}</div></div><div class=\"card\"><span class=\"label\">Synthetic modeled P&L</span><div class=\"metric\">{pnl_text}</div></div><div class=\"card\"><span class=\"label\">Available cash</span><div class=\"metric\">{html.escape(str(available_cash))} 円</div></div><div class=\"card\"><span class=\"label\">Analysis state</span><div class=\"analysis\">{analysis}</div></div></div>
<section><h2>検証済みスナップショット</h2><article class=\"cohort\"><table><tbody><tr><th>対象日</th><td>{html.escape(str(checkpoint_trade_date))}</td></tr><tr><th>台帳再生 SHA-256</th><td><code>{html.escape(str(replay_sha))}</code></td></tr><tr><th>チェックポイント SHA-256</th><td><code>{html.escape(str(checkpoint_sha))}</code></td></tr><tr><th>固定ポリシー SHA-256</th><td><code>{html.escape(str(policy_sha))}</code></td></tr><tr><th>合成入力 manifest SHA-256</th><td><code>{html.escape(str(source_manifest_sha))}</code></td></tr></tbody></table></article><p class=\"note\">この値は台帳を再生して一致した場合だけ表示します。値が「—」なら、検証済みの記録はまだありません。</p></section>
<section><h2>状態機械の再生</h2><article class=\"cohort\"><table><tbody>{symbol_state_rows}</tbody></table></article><p class=\"note\">この状態はイベントを先頭から再生して得ます。表示だけで状態を変更することはできません。</p></section>
<section><h2>資金と建玉</h2><div class=\"cohorts\"><article class=\"cohort\"><h3>利用可能性</h3><table><tbody><tr><th>予約中現金</th><td>{html.escape(str(reserved_cash))} 円</td></tr><tr><th>未決済売却代金</th><td>{html.escape(str(unsettled))} 円</td></tr></tbody></table></article><article class=\"cohort\"><h3>現在の状態</h3><table><tbody><tr><th>建玉</th><td>{html.escape(str(open_positions))} 件</td></tr><tr><th>未解決注文</th><td>{html.escape(str(pending_orders))} 件</td></tr></tbody></table></article></div><p class=\"note\">未決済売却代金は、営業日根拠付きの現金決済イベントが記録されるまで新規買付に利用しません。</p></section>
<section><h2>市場観測の開始条件</h2><p class=\"note\">この画面の合成記録だけでは市場観測を開始できません。下記9項目すべてについて、銘柄・日付・方針に紐づく事前取得済みの品質証拠が必要です。</p><article class=\"cohort\"><table><tbody>{gate_rows}</tbody></table></article></section>
<section><h2>パターン別集計</h2><p class=\"note\">{sample_note}</p><div class=\"cohorts\">{cohorts}</div></section>
<section><h2>Verification trace</h2><ol>{timeline}</ol></section><footer>すべての数値は追記専用台帳を再生して一致したチェックポイントから表示しています。実市場の成績ではありません。</footer></main></body></html>"""
    return document.encode("utf-8")


class AfterClosePaperServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler], *, store: DashboardStore) -> None:
        if address[0] != "127.0.0.1":
            raise DashboardError("after-close dashboard must bind to 127.0.0.1")
        super().__init__(address, handler)
        self.store = store


class AfterClosePaperHandler(BaseHTTPRequestHandler):
    server_version = "AfterClosePaperDashboard/1"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.log_date_time_string()} {self.client_address[0]} {format % args}")

    def _headers(self, status: HTTPStatus, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()

    def _send_json(self, status: HTTPStatus, value: dict[str, object]) -> None:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(raw))
        self.wfile.write(raw)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            raw = _render_page(self.server.store.summary())
            self._headers(HTTPStatus.OK, "text/html; charset=utf-8", len(raw))
            self.wfile.write(raw)
        elif path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "service": SERVICE,
                    "status": "ready",
                    "mode": RunMode.SYNTHETIC_REHEARSAL.value,
                    "market_observation": "BLOCKED",
                    "orders_sent": 0,
                    "broker_adapter_calls": 0,
                },
            )
        elif path == "/api/summary":
            self._send_json(HTTPStatus.OK, self.server.store.summary())
        elif path == "/api/analysis":
            summary = self.server.store.summary()
            analysis = summary.get("analysis")
            if analysis is None:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "analysis_unavailable", "status": summary["status"], "reason": summary.get("analysis_reason")},
                )
            else:
                self._send_json(HTTPStatus.OK, analysis)
        elif path == "/api/audit":
            summary = self.server.store.summary()
            audit = summary.get("audit")
            if not isinstance(audit, dict):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "audit_unavailable", "status": summary["status"], "reason": summary.get("reason")},
                )
            else:
                self._send_json(HTTPStatus.OK, audit)
        elif path == "/api/positions":
            try:
                self._send_json(HTTPStatus.OK, self.server.store.positions())
            except DashboardError as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": "positions_unavailable", "reason": str(exc)})
        elif path.startswith("/api/day/"):
            trade_date = path.removeprefix("/api/day/")
            if "/" in trade_date:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            try:
                self._send_json(HTTPStatus.OK, self.server.store.day(trade_date))
            except DashboardError as exc:
                status = HTTPStatus.BAD_REQUEST if str(exc) == "trade_date must be ISO date" else HTTPStatus.CONFLICT
                self._send_json(status, {"error": "day_unavailable", "reason": str(exc)})
        elif path.startswith("/api/evidence/"):
            event_id = path.removeprefix("/api/evidence/")
            if "/" in event_id:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            try:
                self._send_json(HTTPStatus.OK, self.server.store.evidence(event_id))
            except DashboardError as exc:
                status = HTTPStatus.BAD_REQUEST if str(exc) == "event_id is invalid" else HTTPStatus.CONFLICT
                self._send_json(status, {"error": "evidence_unavailable", "reason": str(exc)})
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _method_not_allowed(self) -> None:
        self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "read_only"})

    do_POST = _method_not_allowed
    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed


def make_server(*, evidence_root: str | Path, port: int = PORT) -> AfterClosePaperServer:
    root = Path(evidence_root)
    required_directories = (
        root,
        root / "events" / "synthetic",
        root / "checkpoints" / "synthetic",
        root / "locks",
    )
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise DashboardError("evidence root must be a regular directory")
    if all(path.is_dir() and not path.is_symlink() for path in required_directories):
        ledger: EventLedger | None = EventLedger(
            root,
            experiment_id="after-close-paper-v1",
            mode=RunMode.SYNTHETIC_REHEARSAL,
        )
    else:
        # The dashboard never initializes evidence storage.  It remains usable
        # on a fresh checkout, but exposes no data until a rehearsal publishes
        # a verified checkpoint.
        ledger = None
    return AfterClosePaperServer(
        ("127.0.0.1", port),
        AfterClosePaperHandler,
        store=DashboardStore(ledger, evidence_root=root),
    )
