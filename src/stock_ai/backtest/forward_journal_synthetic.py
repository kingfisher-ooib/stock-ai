"""Append-only, fail-closed synthetic observation journal; no orders or PnL."""
import fcntl
import hashlib
import json
import re
from datetime import datetime, time
from pathlib import Path

from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.backtest.paper_forward import hash_record
from stock_ai.backtest.forward_plan_synthetic import JST
from stock_ai.data.jquants_audit import _object
from stock_ai.data.swing_v3_schema import instant


def _synthetic_runtime_hashes():
    """Fingerprint source bytes used by the synthetic replay, not process memory."""
    root=Path(__file__).resolve().parents[3]
    names=('backtest/forward_journal_synthetic.py','backtest/forward_checkpoint_synthetic.py',
           'backtest/forward_decision_synthetic.py','backtest/forward_open_synthetic.py',
           'backtest/forward_terminal_synthetic.py','backtest/terminal_v3.py',
           'backtest/forward_report_synthetic.py','backtest/evaluation_v3.py',
           'backtest/fill_scenario.py',
           'backtest/forward_portfolio_synthetic.py','backtest/forward_snapshot_synthetic.py',
           'backtest/forward_rights_checkpoint_synthetic.py',
           'backtest/forward_rights_continuation_synthetic.py',
           'backtest/forward_rights_report_synthetic.py',
           'backtest/forward_plan_synthetic.py','backtest/cash_v3.py','backtest/positions_v3.py',
           'backtest/entitlement_v3.py','backtest/experiment_v3.py','backtest/experiment_v4.py','backtest/paper_forward.py',
           'backtest/swing.py','backtest/comparison_matrix.py','data/swing_v3_schema.py',
           'data/jquants_audit.py','data/market_rules.py','data/order_shape_preflight.py','data/signal_history.py',
           'data/dated_rules.py','data/official_inventory.py','features/technical.py')
    return {name:hashlib.sha256((root/'src/stock_ai'/name).read_bytes()).hexdigest() for name in names}


def _load_plan(root, run_id, expected_sha256):
    if not isinstance(run_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',run_id):
        raise ValueError('invalid run id')
    path=(root/'data/synthetic-forward-registry'/(run_id+'.json')).resolve()
    if not path.is_relative_to(root):raise ValueError('plan outside workspace')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise ValueError('plan hash mismatch')
    record=json.loads(raw,object_pairs_hook=_object)
    if (record.get('schema_version')!='stock-ai-synthetic-forward-plan-1'
            or record.get('status')!='PLANNED_SYNTHETIC_ONLY'
            or record.get('qualified_for_real_data') is not False
            or record.get('plan',{}).get('synthetic') is not True
            or record['plan'].get('run_id')!=run_id):raise ValueError('synthetic plan required')
    return record['plan']


def _verified_records(store, *, run_id, plan_sha256, sessions, expected_tail):
    entries=sorted(store.glob('*.json'));previous=None;records=[]
    if len(entries)>len(sessions):raise ValueError('journal exceeds plan')
    for i,path in enumerate(entries):
        if path.name!=f'{i:06}.json' or path.is_symlink():raise ValueError('invalid journal sequence')
        item=json.loads(path.read_bytes(),object_pairs_hook=_object)
        if (item.get('sequence')!=i or item.get('previous_hash')!=previous
                or item.get('record_hash')!=hash_record(item)
                or item.get('plan_sha256')!=plan_sha256 or item.get('run_id')!=run_id
                or item.get('session')!=sessions[i] or item.get('qualified_for_real_data') is not False
                or item.get('pnl_runs')!=0 or item.get('orders_sent')!=0):
            raise ValueError('journal integrity mismatch')
        if item.get('status') not in ('STOPPED','OBSERVED_SYNTHETIC'):
            raise ValueError('invalid prior status')
        if item['status']=='STOPPED' and i!=len(entries)-1:
            raise ValueError('records after stop')
        records.append(item);previous=item['record_hash']
    if expected_tail!=previous:raise ValueError('journal tail differs from caller receipt')
    return records


def append_synthetic_observation(root, *, run_id, plan_sha256, expected_tail, observation, source_blobs=None,
                                 snapshot_transition=None, checkpoint_mode=False,previous_checkpoint_sha256=None,
                                 replay_mode=False,replay_gate=None,replay_scenario_raw=None,rights_replay=None):
    """Store one session diagnostic; malformed session data irreversibly stops this run.

    The caller must keep expected_tail independently of the journal. Timestamps
    and source hashes are synthetic declarations, not evidence of availability.
    If supplied, source_blobs are checked in memory but are not retained.
    """
    root=Path(root).resolve()
    plan=_load_plan(root,run_id,plan_sha256)
    prepared_decision=None;decision_error=False;decision_binding=None;decision_error_reason=None
    if (replay_mode is True and isinstance(replay_gate,dict)
            and set(replay_gate)=={'gate_raw','gate_source_id','calendar_raw','calendar_sha256'}):
        try:
            from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
            prepared_decision=prepare_checkpointed_synthetic_decision(root,run_id=run_id,plan_sha256=plan_sha256,
                expected_tail=expected_tail,checkpoint_sha256=previous_checkpoint_sha256,
                snapshot=snapshot_transition['previous'],source_blobs=snapshot_transition['previous_source_blobs'],
                **replay_gate)['portfolio']
            from stock_ai.backtest.entitlement_v3 import _snapshot_hash
            decision_binding=(_snapshot_hash(snapshot_transition['previous']),expected_tail,previous_checkpoint_sha256,
                hashlib.sha256(replay_gate['gate_raw']).hexdigest(),replay_gate['gate_source_id'],
                hashlib.sha256(replay_gate['calendar_raw']).hexdigest(),replay_gate['calendar_sha256'])
        except (ValueError,TypeError,AttributeError,KeyError,StopIteration,OSError) as exc:
            decision_error=True
            if str(exc) in ('corporate rights unsupported','unsupported checkpoint state',
                            'corporate rights checkpoint unsupported','distribution valuation unsupported'):
                decision_error_reason='synthetic_corporate_event_blocked'
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root):raise ValueError('journal outside workspace')
    store.mkdir(parents=True,exist_ok=True)
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _load_plan(root,run_id,plan_sha256)
        records=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,
                                  sessions=plan['sessions'],expected_tail=expected_tail)
        if records and records[-1]['status']=='STOPPED':raise ValueError('stopped run cannot resume')
        previous=records[-1]['record_hash'] if records else None
        index=len(records)
        if index>=len(plan['sessions']):raise ValueError('planned sessions already recorded')
        session=plan['sessions'][index];reason=None;snapshot_hash=None;embedded_portfolio=None;runtime_hashes=None
        verified_timing=None;rights_state=None;rights_initial_hash=None;rights_runtime=None
        scenario_definition=None;scenario_sha256=None
        try:
            if type(checkpoint_mode) is not bool or type(replay_mode) is not bool:
                raise ValueError('invalid_checkpoint_mode')
            rights_mode=rights_replay is not None
            if ('distribution_policy_sha256' in plan or 'first_rights_gate_sha256' in plan) and not rights_mode:
                raise ValueError('rights_mode_mismatch')
            if ((rights_mode and (checkpoint_mode or replay_mode or snapshot_transition is None))
                    or (records and bool(records[-1].get('rights_mode',False))!=rights_mode)):
                raise ValueError('rights_mode_mismatch')
            if ((records and records[-1].get('checkpoint_mode',False)!=checkpoint_mode)
                    or (records and records[-1].get('replay_mode',False)!=replay_mode)
                    or (checkpoint_mode and snapshot_transition is None)
                    or (replay_mode and not checkpoint_mode)
                    or (replay_gate is not None and (not replay_mode or not records))
                    or (replay_mode and records and replay_gate is None)
                    or (not checkpoint_mode and previous_checkpoint_sha256 is not None)
                    or (replay_scenario_raw is not None and (not replay_mode or bool(records)))
                    or (not records and previous_checkpoint_sha256 is not None)):
                raise ValueError('checkpoint_mode_mismatch')
            if replay_mode:
                runtime_hashes=_synthetic_runtime_hashes()
                if records and records[0].get('replay_runtime_sha256')!=runtime_hashes:
                    raise ValueError('runtime_code_changed')
                if records:
                    from stock_ai.backtest.fill_scenario import audit_fill_scenario
                    prior_scenario=records[0].get('scenario_definition')
                    try:
                        scenario_audit=audit_fill_scenario(prior_scenario,first_decision_at=plan['sessions'][0]+'T07:00:00Z')
                        if (prior_scenario['scenario_id']!=plan['scenario_id']
                                or scenario_audit['scenario_sha256']!=records[0].get('scenario_sha256')
                                or records[0].get('scenario_fill_model')!='synthetic_full_if_shape_and_limit'):
                            raise ValueError('scenario binding mismatch')
                    except (ValueError,TypeError,KeyError):
                        raise ValueError('scenario_declaration_invalid') from None
            if not isinstance(observation,dict) or set(observation)!={'session','decision_at','sources'}:
                raise ValueError('invalid_observation')
            if observation['session']!=session:raise ValueError('missing_or_out_of_order_session')
            decision=instant(observation['decision_at'])
            close=datetime.combine(datetime.fromisoformat(session).date(),time(15,30),JST)
            cutoff=datetime.combine(close.date(),time(16),JST)
            if not close<=decision<=cutoff:raise ValueError('decision_outside_window')
            rows=observation['sources']
            if not isinstance(rows,list) or [r.get('symbol') for r in rows]!=plan['symbols']:
                raise ValueError('missing_or_out_of_order_symbols')
            for row in rows:
                if set(row)!={'symbol','observed_at','source_sha256'}:raise ValueError('invalid_source')
                if not isinstance(row['source_sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',row['source_sha256']):
                    raise ValueError('invalid_source_hash')
                observed=instant(row['observed_at'])
                if not close<=observed<=decision:raise ValueError('source_outside_window')
            if source_blobs is not None:
                if (not isinstance(source_blobs,dict) or set(source_blobs)!=set(plan['symbols'])
                        or any(not isinstance(source_blobs[s],bytes) for s in plan['symbols'])):
                    raise ValueError('source_blobs_missing_or_invalid')
                if any(hashlib.sha256(source_blobs[r['symbol']]).hexdigest()!=r['source_sha256'] for r in rows):
                    raise ValueError('source_blob_hash_mismatch')
            prior_snapshot=records[-1].get('snapshot_sha256') if records else None
            if records and (prior_snapshot is None)!=(snapshot_transition is None):
                raise ValueError('snapshot_mode_mismatch')
            if snapshot_transition is not None:
                try:
                    from stock_ai.backtest.entitlement_v3 import _snapshot_hash
                    from stock_ai.backtest.forward_snapshot_synthetic import audit_synthetic_snapshot_step
                    if (not isinstance(snapshot_transition,dict) or set(snapshot_transition)!={
                            'previous','current','previous_sha256','previous_source_blobs','current_source_blobs'}):
                        raise ValueError('snapshot transition fields')
                    previous_snapshot=snapshot_transition['previous'];current=snapshot_transition['current']
                    old_hash=_snapshot_hash(previous_snapshot)
                    if old_hash!=snapshot_transition['previous_sha256'] or (records and old_hash!=prior_snapshot):
                        raise ValueError('previous snapshot hash mismatch')
                    if list(current.symbols)!=plan['symbols'] or current.sessions[-1]!=session:
                        raise ValueError('snapshot universe or session mismatch')
                    audit_synthetic_snapshot_step(previous_snapshot,current,previous_at=previous_snapshot.sessions[-1]+'T07:00:00Z',
                        current_at=session+'T07:00:00Z',previous_source_blobs=snapshot_transition['previous_source_blobs'],
                        current_source_blobs=snapshot_transition['current_source_blobs'])
                    if replay_mode and not records:
                        from stock_ai.backtest.fill_scenario import audit_fill_scenario
                        if not isinstance(replay_scenario_raw,bytes):raise ValueError('scenario declaration required')
                        scenario=json.loads(replay_scenario_raw,object_pairs_hook=_object)
                        if not isinstance(scenario,dict) or scenario.pop('fill_model',None)!='synthetic_full_if_shape_and_limit':
                            raise ValueError('explicit synthetic fill model required')
                        checked=audit_fill_scenario(scenario,first_decision_at=session+'T07:00:00Z')
                        sources_by_id={s.source_id:s for s in current.sources}
                        if (scenario['scenario_id']!=plan['scenario_id']
                                or not {'actual_allocation_unconfirmed','intraday_order_unobserved'}.issubset(scenario['limitations'])
                                or any(sid not in sources_by_id for sid in scenario['evidence_ids'])
                                or any(instant(sources_by_id[sid].retrieved_at)>instant(scenario['registered_at'])
                                       or instant(sources_by_id[sid].available_at)>instant(scenario['registered_at'])
                                       for sid in scenario['evidence_ids'])):
                            raise ValueError('scenario evidence not available at registration')
                        scenario_definition=scenario;scenario_sha256=checked['scenario_sha256']
                    sources={s.source_id:s for s in current.sources}
                    timing=[]
                    for row in rows:
                        bar=next(b for b in current.bars if b.symbol==row['symbol'] and b.session_date==session)
                        source=sources[bar.source_id]
                        if (source.sha256!=row['source_sha256'] or instant(bar.available_at)>instant(row['observed_at'])
                                or instant(source.retrieved_at)>instant(row['observed_at'])
                                or instant(source.available_at)>instant(row['observed_at'])):
                            raise ValueError('observation does not match snapshot source')
                        timing.append(dict(symbol=row['symbol'],source_id=source.source_id,
                            source_sha256=source.sha256,retrieved_at=source.retrieved_at,
                            source_available_at=source.available_at,bar_available_at=bar.available_at,
                            observed_at=row['observed_at']))
                    if rights_mode:
                        from stock_ai.backtest.forward_portfolio_synthetic import (replay_synthetic_forward_rights,
                            replay_first_rights_and_orders_preview)
                        from stock_ai.backtest.experiment_v3 import _jsonable
                        fields={'snapshots','source_blobs','initial_state','expected_before_sha256'}
                        policy_sha=plan.get('distribution_policy_sha256')
                        gate_sha=plan.get('first_rights_gate_sha256')
                        if gate_sha is not None:fields=fields|{'gate_raw'}
                        if (not isinstance(rights_replay,dict) or set(rights_replay)!=
                                (fields|{'distribution_policy_raw'} if policy_sha is not None else fields)):
                            raise ValueError('rights replay fields invalid')
                        policy_args=({'distribution_policy_raw':rights_replay['distribution_policy_raw'],
                                      'distribution_policy_sha256':policy_sha} if policy_sha is not None else {})
                        replay=replay_synthetic_forward_rights
                        if gate_sha is not None:
                            gate_raw=rights_replay['gate_raw']
                            if not isinstance(gate_raw,bytes) or hashlib.sha256(gate_raw).hexdigest()!=gate_sha:
                                raise ValueError('registered first-rights gate mismatch')
                            policy_args.update(gate_raw=gate_raw,gate_source_id=plan['first_rights_gate_source_id'])
                            replay=replay_first_rights_and_orders_preview
                        snapshots=rights_replay['snapshots'];blobs=rights_replay['source_blobs']
                        if (not isinstance(snapshots,list) or not isinstance(blobs,list)
                                or len(snapshots)!=index+2 or len(blobs)!=len(snapshots)
                                or _snapshot_hash(snapshots[-2])!=old_hash or _snapshot_hash(snapshots[-1])!=_snapshot_hash(current)
                                or blobs[-2]!=snapshot_transition['previous_source_blobs']
                                or blobs[-1]!=snapshot_transition['current_source_blobs']
                                or any(_snapshot_hash(snap)!=row.get('snapshot_sha256')
                                       for snap,row in zip(snapshots[1:-1],records))):
                            raise ValueError('rights replay snapshot mismatch')
                        initial_raw=json.dumps(_jsonable(rights_replay['initial_state']),sort_keys=True,
                                               separators=(',',':'),allow_nan=False).encode()
                        rights_initial_hash=hashlib.sha256(initial_raw).hexdigest()
                        rights_runtime=_synthetic_runtime_hashes()
                        if records:
                            if (records[0].get('rights_initial_sha256')!=rights_initial_hash
                                    or records[0].get('rights_runtime_sha256')!=rights_runtime
                                    or records[0].get('rights_before_sha256')!=rights_replay['expected_before_sha256']):
                                raise ValueError('rights replay anchor changed')
                            prior_rights=replay(snapshots[:-1],rights_replay['initial_state'],
                                expected_before_sha256=rights_replay['expected_before_sha256'],source_blobs=blobs[:-1],
                                **policy_args)
                            if records[-1].get('rights_state')!=_jsonable(prior_rights):
                                raise ValueError('rights replay prior state mismatch')
                        rights_state=_jsonable(replay(snapshots,rights_replay['initial_state'],
                            expected_before_sha256=rights_replay['expected_before_sha256'],source_blobs=blobs,
                            **policy_args))
                    if checkpoint_mode and records:
                        from stock_ai.backtest.forward_checkpoint_synthetic import _restore_locked
                        prior_state=_restore_locked(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=previous,
                                        snapshot=previous_snapshot,checkpoint_sha256=previous_checkpoint_sha256,
                                        require_initial_empty=records[-1].get('replay_mode') is True and records[-1]['sequence']==0)
                        if replay_mode:
                            from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open
                            from stock_ai.backtest.positions_v3 import mark_close
                            from stock_ai.backtest.experiment_v3 import _jsonable
                            if (not isinstance(replay_gate,dict) or set(replay_gate)!=
                                    {'gate_raw','gate_source_id','calendar_raw','calendar_sha256'}):
                                raise ValueError('registered strategy decision required')
                            if decision_error or prepared_decision is None:
                                raise ValueError(decision_error_reason or 'strategy decision failed')
                            binding=(old_hash,expected_tail,previous_checkpoint_sha256,
                                hashlib.sha256(replay_gate['gate_raw']).hexdigest(),replay_gate['gate_source_id'],
                                hashlib.sha256(replay_gate['calendar_raw']).hexdigest(),replay_gate['calendar_sha256'])
                            if binding!=decision_binding:raise ValueError('strategy decision inputs changed')
                            prior_state=prepared_decision
                            replay=replay_synthetic_open(previous_snapshot,current,prior_state,
                                expected_previous_sha256=old_hash,
                                previous_source_blobs=snapshot_transition['previous_source_blobs'],
                                current_source_blobs=snapshot_transition['current_source_blobs'],
                                gate_raw=replay_gate['gate_raw'],gate_source_id=replay_gate['gate_source_id'])
                            if session==plan['sessions'][-1]:
                                from stock_ai.backtest.forward_terminal_synthetic import liquidate_synthetic_forward_terminal
                                registration_raw=(root/'data/synthetic-forward-registry'/(run_id+'.json')).read_bytes()
                                if hashlib.sha256(registration_raw).hexdigest()!=plan_sha256:
                                    raise ValueError('terminal registration changed')
                                registration=json.loads(registration_raw,object_pairs_hook=_object)
                                final=liquidate_synthetic_forward_terminal(previous_snapshot,current,replay['portfolio'],
                                    registered_at=registration['registered_at'],planned_start=plan['sessions'][0],
                                    planned_end=plan['sessions'][-1],
                                    gate_raw=replay_gate['gate_raw'],gate_source_id=replay_gate['gate_source_id'],
                                    previous_source_blobs=snapshot_transition['previous_source_blobs'])
                                embedded_portfolio=_jsonable(final['portfolio'])
                            else:
                                embedded_portfolio=_jsonable(mark_close(current,replay['portfolio'],session=session))
                    snapshot_hash=_snapshot_hash(current)
                    verified_timing=dict(session=session,decision_at=observation['decision_at'],
                        target_session=plan['sessions'][index+1] if index+1<len(plan['sessions']) else None,
                        sources=timing,independently_verified=False)
                except (ValueError,TypeError,AttributeError,KeyError,StopIteration,OSError) as exc:
                    categories={
                        'synthetic daily loss requires exits and no new buys':'synthetic_risk_condition',
                        'synthetic risk or allocation budget exceeded':'synthetic_risk_condition',
                        'unhandled corporate event or pending instruction':'synthetic_corporate_event_blocked',
                        'synthetic split action not declared':'synthetic_corporate_event_blocked',
                        'synthetic_corporate_event_blocked':'synthetic_corporate_event_blocked',
                        'rights replay fields invalid':'synthetic_corporate_event_blocked',
                        'rights replay snapshot mismatch':'synthetic_corporate_event_blocked',
                        'rights replay anchor changed':'synthetic_corporate_event_blocked',
                        'rights replay prior state mismatch':'synthetic_corporate_event_blocked',
                        'synthetic buy gate blocked':'synthetic_execution_gate_blocked',
                        'synthetic sell gate blocked':'synthetic_execution_gate_blocked',
                        'synthetic opening price gate blocked':'synthetic_execution_gate_blocked',
                        'synthetic terminal gate blocked':'synthetic_execution_gate_blocked',
                    }
                    raise ValueError(categories.get(str(exc),'snapshot_continuity_failed')) from None
        except (ValueError,TypeError,AttributeError,KeyError) as exc:
            supported={'invalid_observation','missing_or_out_of_order_session',
                       'decision_outside_window','missing_or_out_of_order_symbols',
                       'invalid_source','invalid_source_hash','source_outside_window',
                       'source_blobs_missing_or_invalid','source_blob_hash_mismatch',
                       'snapshot_mode_mismatch','snapshot_continuity_failed','synthetic_risk_condition',
                       'synthetic_corporate_event_blocked','synthetic_execution_gate_blocked',
                       'invalid_checkpoint_mode','checkpoint_mode_mismatch','rights_mode_mismatch','runtime_code_changed','scenario_declaration_invalid'}
            reason=str(exc) if str(exc) in supported else 'invalid_observation_format'
        record=dict(sequence=index,run_id=run_id,plan_sha256=plan_sha256,session=session,
                    previous_hash=previous,status='STOPPED' if reason else 'OBSERVED_SYNTHETIC',
                    reason_code=reason,observation=None if reason else observation,
                    source_hashes_verified=bool(source_blobs is not None and reason is None),
                    qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
        if snapshot_hash is not None:record['snapshot_sha256']=snapshot_hash
        if verified_timing is not None and reason is None:record['synthetic_timing']=verified_timing
        if rights_replay is not None:
            record['rights_mode']=True
            if reason is None:
                record['rights_state']=rights_state
                if not records:
                    record['rights_initial_sha256']=rights_initial_hash
                    record['rights_before_sha256']=rights_replay['expected_before_sha256']
                    record['rights_runtime_sha256']=rights_runtime
        if checkpoint_mode is True:record['checkpoint_mode']=True
        if replay_mode is True:record['replay_mode']=True
        if replay_mode is True and not records and scenario_definition is not None and reason is None:
            record['scenario_definition']=scenario_definition;record['scenario_sha256']=scenario_sha256
            record['scenario_fill_model']='synthetic_full_if_shape_and_limit'
        if replay_mode is True and not records and runtime_hashes is not None:
            record['replay_runtime_sha256']=runtime_hashes
        if embedded_portfolio is not None and reason is None:record['portfolio_state']=embedded_portfolio
        record['record_hash']=hash_record(record)
        _write_new(store/f'{index:06}.json',record)
        return record


def summarize_synthetic_journal(root, *, run_id, plan_sha256, expected_tail,
                                checkpoint_sha256=None,snapshot=None,source_blobs=None):
    """Report planned versus synthetic observed sessions, with no return metrics."""
    root=Path(root).resolve();plan=_load_plan(root,run_id,plan_sha256)
    store=(root/'data/synthetic-forward-journal'/run_id).resolve()
    if not store.is_relative_to(root) or not store.is_dir():
        raise ValueError('journal must already exist')
    with (store/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        _load_plan(root,run_id,plan_sha256)
        rows=_verified_records(store,run_id=run_id,plan_sha256=plan_sha256,
                               sessions=plan['sessions'],expected_tail=expected_tail)
        replay_final=bool(rows and rows[-1].get('replay_mode') is True
                          and rows[-1]['status']=='OBSERVED_SYNTHETIC' and len(rows)==len(plan['sessions']))
        if replay_final and checkpoint_sha256 is not None:
            from stock_ai.backtest.forward_checkpoint_synthetic import _context,_restore_locked
            from stock_ai.backtest.experiment_v3 import _jsonable
            _,_,session,_=_context(root,run_id,plan_sha256,expected_tail,snapshot,source_blobs)
            if session!=rows[-1]['session']:raise ValueError('summary snapshot mismatch')
            portfolio=_restore_locked(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
                snapshot=snapshot,checkpoint_sha256=checkpoint_sha256,require_initial_empty=rows[-1]['sequence']==0)
            if ('portfolio_state' in rows[-1] and rows[-1]['portfolio_state']!=_jsonable(portfolio)):
                raise ValueError('summary checkpoint differs from journal')
            if portfolio.positions or portfolio.exits or any(r.status=='pending' for r in portfolio.cash.reservations):
                raise ValueError('terminal synthetic positions or orders remain')
    observed=sum(r['status']=='OBSERVED_SYNTHETIC' for r in rows)
    stopped=bool(rows and rows[-1]['status']=='STOPPED')
    status=('STOPPED' if stopped else 'COMPLETED_SYNTHETIC' if observed==len(plan['sessions'])
            else 'IN_PROGRESS_SYNTHETIC')
    if replay_final and checkpoint_sha256 is None:status='AWAITING_SYNTHETIC_CHECKPOINT'
    return dict(status=status,planned_sessions=len(plan['sessions']),observed_sessions=observed,
                unobserved_sessions=len(plan['sessions'])-observed,
                stop_reason=rows[-1]['reason_code'] if stopped else None,
                cost_assumption=plan['cost_assumption'],symbols=list(plan['symbols']),
                metrics=None,metrics_reason='no_synthetic_trades_or_valuation',
                source_hashes_verified=False,qualified_for_real_data=False,orders_sent=0,pnl_runs=0)
