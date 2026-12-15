"""Source-linked partial split declarations, never a complete action history."""
from datetime import date
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path

from stock_ai.data.jquants_audit import _object
from stock_ai.data.multi_etf import timestamp
from stock_ai.data.observed_signal_bridge import DeclaredSplit
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes


def load_partial_split_declarations(*, source_root, action_path, action_sha256, as_of, decision_at):
    """Recheck pinned action references and expose only observations known at decision.

    The prior research record supplies candidate fields. Hashing originals does
    not re-extract or certify the meaning of the fields; missing events are not
    proof of no splits, and the output cannot authorize market execution.
    """
    root=Path(source_root).resolve();audit=timestamp(as_of);decision=timestamp(decision_at)
    if decision>audit:raise ValueError('decision after audit boundary')
    def inside(value):
        path=Path(value);path=(root/path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):raise ValueError('source path outside workspace')
        return path
    record=json.loads(verified_bytes(inside(action_path),action_sha256),object_pairs_hook=_object)
    if (record.get('role')!='partial_corporate_action_evidence_not_backtest_input'
            or record.get('no_pnl') is not True or timestamp(record['created_at'])>audit):
        raise ValueError('pinned partial action report required')
    sources={}
    for src in record['sources']:
        if src['name'] in sources:raise ValueError('duplicate action source')
        sources[src['name']]=src
    rows=record['rows']
    if (not isinstance(rows,list) or len(rows)!=len(CANDIDATES)
            or {r['symbol'] for r in rows}!=set(CANDIDATES)):
        raise ValueError('five unique action candidates required')
    by_symbol={r['symbol']:r for r in rows};output=[]
    def original(src):
        if src.get('status')!=200 or timestamp(src['retrieved_at'])>audit:
            raise ValueError('original action source unavailable')
        path=src.get('path') or src.get('raw_path') or str(Path(record['raw_directory'])/src['file'])
        raw=verified_bytes(inside(path),src['sha256'])
        if len(raw)!=src['bytes']:raise ValueError('action source size mismatch')
        return timestamp(src['retrieved_at'])
    for symbol in CANDIDATES:
        row=by_symbol[symbol];declared=None;refs=[]
        if row.get('actions_complete') is not False or row.get('qualified_for_backtest') is not False:
            raise ValueError('unqualified partial action row required')
        day=row.get('market_price_switch_date');source_name=row.get('source')
        if day is None or source_name is None:
            reason='market_switch_or_split_source_unconfirmed'
        else:
            if not isinstance(day,str) or date.fromisoformat(day).isoformat()!=day:
                raise ValueError('canonical split market-switch date required')
            if source_name not in sources:raise ValueError('split source missing')
            src=sources[source_name]
            if row.get('source_sha256')!=src['sha256'] or row.get('observed_at')!=src['retrieved_at']:
                raise ValueError('action record and original identity mismatch')
            observed=original(src);refs.append(src['sha256'])
            extra=row.get('market_date_source')
            if extra is not None:
                if extra not in sources:raise ValueError('market-switch source missing')
                observed=max(observed,original(sources[extra]));refs.append(sources[extra]['sha256'])
            try:ratio=Decimal(str(row['ratio_new_per_old']))
            except (InvalidOperation,TypeError,KeyError):raise ValueError('invalid split ratio') from None
            if not ratio.is_finite() or ratio<=0:raise ValueError('invalid split ratio')
            if observed>decision:reason='source_not_observed_by_decision'
            else:
                declared=DeclaredSplit(symbol,day,str(ratio),observed.isoformat(),src['sha256'])
                reason='partial_split_record_not_complete_history'
        output.append(dict(symbol=symbol,declaration=declared,source_hashes=tuple(refs) if declared else (),
                           reason=reason,history_complete=False,qualified_for_real_data=False))
    return dict(role='partial_split_declarations_not_market_certification',decision_at=decision.isoformat(),
                action_sha256=action_sha256,inventory=output,qualified_for_real_data=False,pnl_runs=0)
