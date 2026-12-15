"""Diagnostic inventory of registered synthetic comparison slots; never adoption."""
from collections import Counter
from pathlib import Path
import hashlib
import json

from stock_ai.data.jquants_audit import _object
from stock_ai.backtest.trial_ledger import _read

from stock_ai.backtest.trial_ledger import _parent, rehearsal_inventory


def comparison_inventory(source_root, *, parent_id):
    """Enumerate every fixed slot with explicit exclusions and attempt status.

    Only synthetic child results whose file digest is bound to the shared ledger
    are displayed. This report never certifies market performance or adoption.
    """
    root=Path(source_root).resolve()
    parent=_parent(root,parent_id)
    ledger=rehearsal_inventory(root)
    attempts={row['case_id']:row for row in ledger['rows']}
    decisions={d['case_id']:d for d in parent['body']['decisions']}
    rows=[]
    for slot in parent['body']['matrix']['slots']:
        cid=slot['case_id'];decision=decisions[cid];attempt=attempts.get(cid)
        if attempt and attempt['parent_id']!=parent_id:
            status='CONSUMED_BY_OTHER_PARENT';reason='shared_slot_already_consumed'
        elif decision['status']=='EXCLUDED':
            if attempt:raise ValueError('excluded slot unexpectedly has an attempt')
            status='EXCLUDED';reason='predeclared_exclusion'
        elif attempt:
            status=attempt['status'];reason='metric_artifact_not_bound_to_shared_ledger'
        else:status='NOT_RUN';reason='not_attempted'
        metrics=None;metric_reason=reason;unavailable_reasons=None;reconciliation=None;bootstrap=None;assessment='NOT_EVALUATED'
        if attempt and attempt['parent_id']==parent_id and status=='COMPLETED':
            record=_read(root/'data/parent-research-rehearsals/outcomes'/(cid+'.json'))
            artifact=record.get('artifact')
            if artifact:
                path=(root/artifact['path']).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    metric_reason='artifact_missing_or_outside_workspace'
                else:
                    raw=path.read_bytes()
                    if hashlib.sha256(raw).hexdigest()!=artifact['sha256']:
                        metric_reason='artifact_sha_mismatch'
                    else:
                        child=json.loads(raw,object_pairs_hook=_object)
                        if (child.get('case_id')!=cid or child.get('status')!='COMPLETED'
                                or child.get('synthetic') is not True
                                or child.get('qualified_for_real_data') is not False
                                or child.get('evaluation',{}).get('status')!='EVALUATED_SYNTHETIC'):
                            metric_reason='artifact_identity_or_evaluation_invalid'
                        else:
                            evaluation=child['evaluation']
                            if evaluation.get('reconciliation')!='passed':
                                raise ValueError('synthetic accounting reconciliation missing')
                            metrics=evaluation.get('metrics')
                            unavailable_reasons=evaluation.get('unavailable_reasons')
                            reconciliation=evaluation.get('reconciliation')
                            bootstrap=evaluation.get('bootstrap')
                            metric_reason=None if metrics is not None else 'metrics_unavailable'
                            if metrics is not None:reason='synthetic_metrics_available'
                            if metrics is not None:
                                from decimal import Decimal, InvalidOperation
                                try:
                                    net=Decimal(str(metrics['net_pnl_yen']))
                                    if not net.is_finite():raise ValueError('nonfinite net PnL')
                                except (KeyError, InvalidOperation):
                                    raise ValueError('invalid net PnL') from None
                                assessment='REJECTED_NONPOSITIVE' if net<=0 else 'NOT_ADOPTED_SYNTHETIC_ONLY'
        rows.append(dict(case_id=cid,period=slot['period'],universe=slot['universe'],
                         profile=slot['profile'],method=slot['method'],status=status,reason=reason,
                         excluded_symbols=decision['excluded_symbols'],exclusion_reasons=decision['reasons'],
                         metrics=metrics,metric_reason=metric_reason,unavailable_reasons=unavailable_reasons,
                         reconciliation=reconciliation,bootstrap=bootstrap,assessment=assessment,adopted=False))
    if len(rows)!=450 or len({r['case_id'] for r in rows})!=450:
        raise ValueError('invalid fixed comparison coverage')
    return dict(role='synthetic_comparison_inventory_not_performance_report',parent_id=parent_id,
                parent_sha256=parent['integrity_sha256'],rows=rows,counts=dict(Counter(r['status'] for r in rows)),
                consumed_shared_slots=ledger['consumed'],qualified_for_real_data=False,
                adopted_strategies=[],metrics_available=any(r['metrics'] is not None for r in rows))
