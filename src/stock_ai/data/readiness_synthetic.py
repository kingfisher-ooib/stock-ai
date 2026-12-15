"""Synthetic readiness aggregation; no market evidence or order authorization."""
from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.preflight_summary import REQUIRED

OPTIONAL=('independent_price_crosscheck',)
_FIELDS={'symbol','category','status','reason_code','evidence_ids','assumption_id'}


def summarize_synthetic_readiness(*, checks, synthetic):
    """Aggregate fixed synthetic diagnostics, treating missing required checks as blocked.

    The caller supplies fixture claims, so a synthetic PASS is never a real-market
    certificate or permission to start a simulation. Required checks cannot be
    marked out of scope. Optional checks never replace a required check.
    """
    if synthetic is not True or not isinstance(checks,list):
        raise ValueError('explicit synthetic diagnostics required')
    indexed={}
    for row in checks:
        if not isinstance(row,dict) or set(row)!=_FIELDS:
            raise ValueError('exact diagnostic fields required')
        symbol,category,status=row['symbol'],row['category'],row['status']
        if symbol not in CANDIDATES or category not in REQUIRED+OPTIONAL:
            raise ValueError('unknown candidate or category')
        if status not in ('PASS','BLOCKED','OUT_OF_SCOPE'):
            raise ValueError('invalid diagnostic status')
        if status=='OUT_OF_SCOPE' and category in REQUIRED:
            raise ValueError('required category cannot be out of scope')
        if not isinstance(row['reason_code'],str) or not row['reason_code'].strip():
            raise ValueError('reason code required')
        evidence=row['evidence_ids'];assumption=row['assumption_id']
        if (not isinstance(evidence,list) or any(not isinstance(x,str) or not x.strip() for x in evidence)
                or len(set(evidence))!=len(evidence)):
            raise ValueError('unique evidence references required')
        if assumption is not None and (not isinstance(assumption,str) or not assumption.strip()):
            raise ValueError('invalid assumption identifier')
        if status=='PASS' and not evidence:
            raise ValueError('synthetic PASS requires fixture evidence')
        key=(symbol,category)
        if key in indexed:raise ValueError('duplicate diagnostic')
        indexed[key]=dict(row,evidence_ids=list(evidence))
    inventory=[]
    for symbol in CANDIDATES:
        findings=[]
        for category in REQUIRED+OPTIONAL:
            if (symbol,category) in indexed:findings.append(indexed[symbol,category])
            else:
                findings.append(dict(symbol=symbol,category=category,
                    status='BLOCKED' if category in REQUIRED else 'OUT_OF_SCOPE',
                    reason_code='diagnostic_missing' if category in REQUIRED else 'optional_not_supplied',
                    evidence_ids=[],assumption_id=None))
        blocked=[f['reason_code'] for f in findings if f['category'] in REQUIRED and f['status']!='PASS']
        inventory.append(dict(symbol=symbol,status='EXCLUDED' if blocked else 'SYNTHETIC_READY',
            findings=findings,exclusion_reasons=blocked,metrics=None,qualified_for_real_data=False))
    eligible=sum(r['status']=='SYNTHETIC_READY' for r in inventory)
    return dict(role='synthetic_readiness_aggregation_not_market_authorization',inventory=inventory,
        status='ALL_EXCLUDED' if not eligible else 'SYNTHETIC_DIAGNOSTICS_ONLY',
        synthetic_ready_count=eligible,authorized_runs=0,pnl_runs=0,metrics=None,
        qualified_for_real_data=False)
