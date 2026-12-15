"""Audit provenance bindings for a user-supplied price reference, not its contents."""
import hashlib
import json
from pathlib import Path

from stock_ai.data.coverage_inventory import _inside
from stock_ai.data.jquants_audit import _object, _prices
from stock_ai.data.official_inventory import CANDIDATES, verified_bytes
from stock_ai.data.multi_etf import timestamp


def audit_manual_price_provenance(*,root,manifest_path,manifest_sha256,price_audit_path,
                                  price_audit_sha256,as_of):
    """Verify pinned originals and declarations without accepting a manual PASS."""
    root=Path(root).resolve();boundary=timestamp(as_of)
    manifest_file=_inside(root,manifest_path);audit_file=_inside(root,price_audit_path)
    manifest=json.loads(verified_bytes(manifest_file,manifest_sha256),object_pairs_hook=_object)
    evidence=json.loads(verified_bytes(audit_file,price_audit_sha256),object_pairs_hook=_object)
    if (manifest.get('role')!='manual_source_registration_not_price_verification'
            or manifest.get('acquisition_method')!='user_supplied_local_original'
            or manifest.get('qualified_for_backtest') is not False
            or evidence.get('role')!='partial_official_price_audit'
            or evidence.get('qualified_for_backtest') is not False):
        raise ValueError('unqualified manual provenance records required')
    original_name=manifest.get('original')
    if not isinstance(original_name,str) or Path(original_name).name!=original_name:
        raise ValueError('original filename required')
    original=_inside(root,manifest_file.parent/original_name)
    if original.resolve().parent!=manifest_file.parent.resolve():raise ValueError('original path escaped')
    raw=verified_bytes(original,manifest['sha256'])
    if not raw.startswith(b'%PDF-') or type(manifest.get('bytes')) is not int or len(raw)!=manifest['bytes']:
        raise ValueError('original PDF signature or size mismatch')
    if (evidence.get('source_sha256')!=manifest['sha256']
            or evidence.get('source_url')!=manifest.get('source_url')):
        raise ValueError('manual audit and original identity mismatch')
    observed=timestamp(manifest['observed_at_utc']);registered=timestamp(manifest['registered_at_utc'])
    checked=timestamp(evidence['checked_at'])
    if not observed<=registered<=boundary or not observed<=checked<=boundary:
        raise ValueError('manual source or audit timing invalid')
    acquired=evidence.get('acquired_at')
    if acquired is not None and timestamp(acquired)>checked:raise ValueError('acquisition after audit')
    pages=evidence.get('source_page_count')
    if type(pages) is not int or pages<1:raise ValueError('declared page count required')
    if not isinstance(evidence.get('rows'),list) or not evidence['rows']:raise ValueError('audit rows required')
    seen=set();rows=[]
    for row in evidence['rows']:
        if not isinstance(row,dict):raise ValueError('audit row required')
        key=(row.get('symbol'),row.get('date'))
        if key[0] not in CANDIDATES or key in seen:raise ValueError('duplicate or unknown audit row')
        from datetime import date
        if not isinstance(key[1],str) or date.fromisoformat(key[1]).isoformat()!=key[1]:
            raise ValueError('canonical audit date required')
        seen.add(key);page=row.get('pdf_page_one_based')
        if type(page) is not int or not 1<=page<=pages or row.get('visually_checked') is not True:
            raise ValueError('declared manual page and check required')
        prices=row.get('daily_ohlc')
        if not isinstance(prices,dict) or set(prices)!={'open','high','low','close'}:
            raise ValueError('declared daily OHLC required')
        _prices([prices[k] for k in ('open','high','low','close')])
        rows.append(dict(symbol=key[0],date=key[1],declared_page=page,
                         volume_status='unconfirmed' if row.get('volume') is None else 'declared_not_independently_verified',
                         status='BLOCKED'))
    return dict(role='manual_price_provenance_not_price_or_market_certification',
        original_sha256=hashlib.sha256(raw).hexdigest(),manifest_sha256=manifest_sha256,
        audit_sha256=price_audit_sha256,observed_at=observed.isoformat(),checked_at=checked.isoformat(),
        acquisition_time_confirmed=acquired is not None,declared_page_count=pages,rows=rows,
        status='BLOCKED',qualified_for_real_data=False,pnl_runs=0,
        limitations=['PDF contents, page count, source authenticity and visual declarations not independently verified',
                     'OHLC does not establish volume or historical publication time'])
