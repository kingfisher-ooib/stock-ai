"""Checkpoint-bound synthetic opening replay; never sends orders."""
from stock_ai.backtest.forward_checkpoint_synthetic import load_synthetic_checkpoint
from stock_ai.backtest.forward_open_synthetic import replay_synthetic_open


def replay_checkpointed_synthetic_open(root,*,run_id,plan_sha256,expected_tail,checkpoint_sha256,
                                       previous,current,previous_source_blobs,current_source_blobs,
                                       gate_raw,gate_source_id,calendar_raw=None,calendar_sha256=None):
    """Use only the frozen portfolio restored from the anchored previous journal tail."""
    restored=load_synthetic_checkpoint(root,run_id=run_id,plan_sha256=plan_sha256,expected_tail=expected_tail,
        snapshot=previous,source_blobs=previous_source_blobs,checkpoint_sha256=checkpoint_sha256)
    portfolio=restored['portfolio']
    if calendar_raw is not None or calendar_sha256 is not None:
        from stock_ai.backtest.forward_decision_synthetic import prepare_checkpointed_synthetic_decision
        decision=prepare_checkpointed_synthetic_decision(root,run_id=run_id,plan_sha256=plan_sha256,
            expected_tail=expected_tail,checkpoint_sha256=checkpoint_sha256,snapshot=previous,
            source_blobs=previous_source_blobs,calendar_raw=calendar_raw,calendar_sha256=calendar_sha256,
            gate_raw=gate_raw,gate_source_id=gate_source_id)
        portfolio=decision['portfolio']
    result=replay_synthetic_open(previous,current,portfolio,
        expected_previous_sha256=portfolio.cash.snapshot_sha256,
        previous_source_blobs=previous_source_blobs,current_source_blobs=current_source_blobs,
        gate_raw=gate_raw,gate_source_id=gate_source_id)
    return dict(status='SYNTHETIC_CHECKPOINTED_OPEN_REPLAYED',portfolio=result['portfolio'],
                qualified_for_real_data=False,actual_allocation='unconfirmed',orders_sent=0,real_pnl_runs=0)
