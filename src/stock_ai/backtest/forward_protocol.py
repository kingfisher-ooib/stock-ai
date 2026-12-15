"""Conditional forward protocol registration; no market run or orders."""
from datetime import date, datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path

from stock_ai.backtest.comparison_matrix import CONFIG_SHA256, build_comparison_matrix
from stock_ai.backtest.experiment_v3 import _write_new
from stock_ai.backtest.forward_plan_synthetic import PLAN_V2_SHA256
from stock_ai.data.jquants_audit import _object
from stock_ai.data.official_inventory import CANDIDATES

JST=timezone(timedelta(hours=9))
_EXPECTED=dict(schema='stock-ai-conditional-forward-protocol-1',protocol_id='multi_etf_forward_20261201_v1',
    candidate_priority=list(CANDIDATES),methods=['cash','hold','A','B','C'],initial_cash_yen_per_method=100000,
    trade_risk_yen=100,scheduled_sessions=126,start_rule='first_session_after_eligibility_and_registration_jst',
    reconciliation_sessions_after_end=10,extension_rule='no_extension_for_results_or_trade_count',
    eligibility_rule='all_required_evidence_audited_before_start',input_source='timely_observed_data_required',
    execution='research_and_local_paper_only',qualifies_market_data=False,authorized_pnl_runs=0,authorized_orders=0)


def _digest(raw):return hashlib.sha256(raw).hexdigest()


def _parse_protocol(raw,sha256):
    if not isinstance(raw,bytes) or _digest(raw)!=sha256:raise ValueError('protocol SHA mismatch')
    protocol=json.loads(raw,object_pairs_hook=_object)
    if protocol!=_EXPECTED or any(type(protocol.get(k)) is not int for k in
            ('initial_cash_yen_per_method','trade_risk_yen','scheduled_sessions','reconciliation_sessions_after_end',
             'authorized_pnl_runs','authorized_orders')):
        raise ValueError('fixed protocol required')
    if protocol['qualifies_market_data'] is not False:raise ValueError('unqualified protocol required')
    return protocol


def register_conditional_forward_protocol(root,raw,*,sha256):
    """Persist an immutable protocol, without registering a run or validating data."""
    protocol=_parse_protocol(raw,sha256);root=Path(root).resolve()
    now=datetime.now(timezone.utc)
    files=(('config/swing.yaml',CONFIG_SHA256),('docs/multi-etf/plan-v2.md',PLAN_V2_SHA256),
           ('config/forward-protocol-v1.json',sha256))
    pins={}
    for name,digest in files:
        path=(root/name).resolve()
        if not path.is_relative_to(root) or _digest(path.read_bytes())!=digest:
            raise ValueError('fixed strategy or config changed')
        pins[name]=digest
    build_comparison_matrix((root/'config/swing.yaml').read_bytes())
    policy=(root/'docs/multi-etf/research-policy-v3-2026-12-01.md').resolve()
    if not policy.is_relative_to(root):raise ValueError('policy outside workspace')
    pins[str(policy.relative_to(root))]=_digest(policy.read_bytes())
    directory=(root/'data/forward-protocol-registry').resolve()
    if not directory.is_relative_to(root):raise ValueError('protocol registry outside workspace')
    directory.mkdir(parents=True,exist_ok=True)
    record=dict(schema='stock-ai-conditional-forward-protocol-record-1',registered_at=now.isoformat(),
        protocol=protocol,protocol_sha256=sha256,source_sha256=pins,status='CONDITIONAL_NOT_STARTED',
        registration_code_sha256=_digest(Path(__file__).read_bytes()),
        start_date=None,market_evidence_approved=False,qualified_for_real_data=False,
        authorized_pnl_runs=0,orders_sent=0)
    path=directory/(protocol['protocol_id']+'.json');_write_new(path,record)
    return dict(path=str(path.relative_to(root)),sha256=_digest(path.read_bytes()),status=record['status'],
                start_date=None,qualified_for_real_data=False,authorized_pnl_runs=0,orders_sent=0)


def preview_synthetic_forward_schedule(raw,*,sha256,calendar,registration_at,assumed_eligibility_at):
    """Preview deterministic scheduling on an explicitly synthetic calendar.

    The assumed eligibility timestamp is not evidence and never starts or
    registers a real forward run. Calendar dates are not authenticated.
    """
    protocol=_parse_protocol(raw,sha256)
    if (not isinstance(calendar,dict) or set(calendar)!={'synthetic','sessions'}
            or calendar['synthetic'] is not True or not isinstance(calendar['sessions'],list)):
        raise ValueError('synthetic calendar required')
    sessions=calendar['sessions']
    try:
        parsed=[date.fromisoformat(s) for s in sessions]
        registration=datetime.fromisoformat(registration_at.replace('Z','+00:00'))
        eligibility=datetime.fromisoformat(assumed_eligibility_at.replace('Z','+00:00'))
    except (ValueError,TypeError,AttributeError):raise ValueError('valid dates and timestamps required') from None
    if (not sessions or any(d.isoformat()!=s for d,s in zip(parsed,sessions)) or parsed!=sorted(set(parsed))
            or registration.tzinfo is None or eligibility.tzinfo is None):
        raise ValueError('ordered synthetic calendar and timezones required')
    boundary=max(registration.astimezone(JST).date(),eligibility.astimezone(JST).date())
    future=[d.isoformat() for d in parsed if d>boundary]
    required=protocol['scheduled_sessions']+protocol['reconciliation_sessions_after_end']
    if len(future)<required:raise ValueError('insufficient synthetic future sessions')
    scheduled=future[:protocol['scheduled_sessions']]
    return dict(status='SYNTHETIC_SCHEDULE_PREVIEW',sessions=scheduled,
        reconciliation_deadline=future[required-1],market_calendar_verified=False,
        eligibility_verified=False,registered_run=False,qualified_for_real_data=False,
        authorized_pnl_runs=0,orders_sent=0)
