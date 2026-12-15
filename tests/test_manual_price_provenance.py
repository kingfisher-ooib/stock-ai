import hashlib
import json
import pytest

from stock_ai.data.manual_price_provenance import audit_manual_price_provenance


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def evidence(tmp_path):
    original=tmp_path/'original.pdf';original.write_bytes(b'%PDF- synthetic marker only')
    manifest=tmp_path/'manifest.json';audit=tmp_path/'audit.json'
    manifest.write_text(json.dumps(dict(role='manual_source_registration_not_price_verification',
        acquisition_method='user_supplied_local_original',qualified_for_backtest=False,original='original.pdf',
        sha256=sha(original),bytes=original.stat().st_size,source_url='https://example.org/original.pdf',
        observed_at_utc='2025-01-01T00:00:00Z',registered_at_utc='2025-01-01T01:00:00Z')))
    audit.write_text(json.dumps(dict(role='partial_official_price_audit',qualified_for_backtest=False,
        source_sha256=sha(original),source_url='https://example.org/original.pdf',source_page_count=10,
        checked_at='2025-01-01T02:00:00Z',acquired_at=None,rows=[dict(symbol='1475',date='2024-03-29',
        pdf_page_one_based=2,visually_checked=True,volume=None,daily_ohlc=dict(open=100,high=110,low=90,close=105))])))
    return tmp_path,manifest,audit,original


def run(e):
    root,manifest,audit,_=e
    return audit_manual_price_provenance(root=root,manifest_path=manifest,manifest_sha256=sha(manifest),
        price_audit_path=audit,price_audit_sha256=sha(audit),as_of='2025-01-02T00:00:00Z')


def test_pinned_bytes_never_certify_page_or_volume(evidence):
    result=run(evidence)
    assert result==run(evidence) and result['status']=='BLOCKED' and result['pnl_runs']==0
    assert not result['qualified_for_real_data'] and not result['acquisition_time_confirmed']
    assert result['rows'][0]['volume_status']=='unconfirmed'


@pytest.mark.parametrize('kind',['original','source','page','timing','duplicate','path'])
def test_changed_or_inconsistent_provenance_rejected(evidence,kind):
    root,manifest,audit,original=evidence
    if kind=='original':original.write_bytes(b'%PDF- modified')
    elif kind=='path':
        obj=json.loads(manifest.read_text());obj['original']='../outside.pdf';manifest.write_text(json.dumps(obj))
    else:
        obj=json.loads(audit.read_text())
        if kind=='source':obj['source_sha256']='0'*64
        if kind=='page':obj['rows'][0]['pdf_page_one_based']=11
        if kind=='timing':obj['checked_at']='2024-12-31T00:00:00Z'
        if kind=='duplicate':obj['rows'].append(obj['rows'][0])
        audit.write_text(json.dumps(obj))
    with pytest.raises(ValueError):run(evidence)
