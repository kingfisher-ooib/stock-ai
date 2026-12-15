"""Time-bound synthetic order-gate declarations; never certifies real evidence."""
from stock_ai.backtest.corporate_rehearsal import run_corporate_rehearsal
from stock_ai.data.market_rules import positive_decimal
from stock_ai.data.swing_v3_schema import Snapshot, instant, validate_snapshot


def audit_timed_synthetic_gate(snapshot, *, as_of, source_blobs, actions, bands):
    """Require each declaration to be available by the preceding 16:00 JST.

    Values are fixture assumptions, not market observations. This conservative
    gate validates even unused sessions; missing data is never treated as no event.
    """
    if not isinstance(snapshot,Snapshot) or snapshot.synthetic is not True:
        raise ValueError('synthetic snapshot required')
    snapshot=Snapshot.model_validate_json(snapshot.model_dump_json())
    validate_snapshot(snapshot,as_of=as_of,source_blobs=source_blobs)
    first=snapshot.sessions.index(snapshot.evaluation_start_session)
    last=snapshot.sessions.index(snapshot.evaluation_end_session)
    targets=snapshot.sessions[first:last+1]
    required={(symbol,day) for symbol in snapshot.symbols for day in targets}
    sources={s.source_id:s for s in snapshot.sources}
    def collect(rows, fields):
        if not isinstance(rows,list):raise ValueError('explicit declaration list required')
        out={}
        for row in rows:
            if not isinstance(row,dict) or set(row)!=fields:raise ValueError('invalid timed declaration')
            key=(row['symbol'],row['session'])
            if key not in required or key in out:raise ValueError('duplicate or unexpected timed declaration')
            sid=row['source_id']
            if sid not in sources:raise ValueError('unknown synthetic source')
            available=instant(row['available_at'])
            prev=snapshot.sessions[snapshot.sessions.index(row['session'])-1]
            cutoff=instant(prev+'T07:00:00Z')
            if available>cutoff or available<instant(sources[sid].available_at):
                raise ValueError('declaration unavailable before order cutoff')
            out[key]=row
        if set(out)!=required:raise ValueError('missing timed declaration')
        return out
    am=collect(actions,{'symbol','session','source_id','available_at','known_action'})
    bm=collect(bands,{'symbol','session','source_id','available_at','lower','upper'})
    if any(type(v['known_action']) is not bool for v in am.values()):
        raise ValueError('explicit action state required')
    for row in bm.values():
        if positive_decimal(row['lower'])>positive_decimal(row['upper']):raise ValueError('invalid band')
    return dict(action_states={k:v['known_action'] for k,v in am.items()},
                daily_bands={k:(v['lower'],v['upper']) for k,v in bm.items()},
                status='SYNTHETIC_DECLARATIONS_ONLY',qualified_for_real_data=False,
                source_semantics_verified=False)


def run_timed_gate_rehearsal(snapshot, *, scenario, as_of, source_blobs, strategy, priority,
                             gate_rules, actions, bands, config=None):
    checked=audit_timed_synthetic_gate(snapshot,as_of=as_of,source_blobs=source_blobs,actions=actions,bands=bands)
    result=run_corporate_rehearsal(snapshot,scenario=scenario,as_of=as_of,source_blobs=source_blobs,
        strategy=strategy,priority=priority,gate_rules=gate_rules,daily_bands=checked['daily_bands'],
        action_states=checked['action_states'],config=config)
    return dict(status='SYNTHETIC_ONLY',rehearsal=result,qualified_for_real_data=False)
