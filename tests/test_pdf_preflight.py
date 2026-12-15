"""Template tests use synthetic text and a synthetic parser, never market prices."""
import hashlib
import json
import sys
from types import SimpleNamespace

import pytest

from stock_ai.data.pdf_preflight import extract_maxis_final_page, audit_maxis_pdf_item
from test_market_preflight import bundle

TEXT='''2024年1月16日
三菱ＵＦＪアセットマネジメント株式会社
MAXIS ETFの収益分配のお知らせ
下記のとおり確定いたしましたので
① ＭＡＸＩＳ 日経２２５上場投信（1346） 1口につき282円
② ＭＡＸＩＳ トピックス上場投信（1348） 100口につき2,560円
３．分配金支払開始予定日 2024年02月22日
'''


def test_specific_row_units_and_scheduled_date_only():
    r=extract_maxis_final_page(TEXT,symbol='1346')
    assert r['quoted_amount']=='282' and r['quoted_units']=='1'
    assert r['scheduled_payment_date']=='2024-02-22'
    assert r['ex_date'] is None and r['available_at'] is None and r['cash_available_at'] is None


@pytest.mark.parametrize('old,new', [('確定いたしました','見込みです'),
    ('三菱ＵＦＪ','別の発行者'),('（1346）','（1348）'),('1口につき282円','282円'),
    ('1口につき282円','1口につき28,2円'),('1口につき282円','1口につき-282円'),
    ('2024年02月22日','2024年02月30日')])
def test_unsupported_or_ambiguous_text_refused(old,new):
    with pytest.raises(ValueError):extract_maxis_final_page(TEXT.replace(old,new),symbol='1346')


def test_duplicate_candidate_row_refused():
    with pytest.raises(ValueError):
        extract_maxis_final_page(TEXT+'（1346）1口につき282円\n',symbol='1346')


@pytest.fixture
def pdfbundle(bundle,monkeypatch):
    manifest,root=bundle;blob=b'%PDF-synthetic-parser-fixture'
    (root/'original').write_bytes(blob)
    manifest['sources'][0].update(sha256=hashlib.sha256(blob).hexdigest(),document_date='2024-01-16')
    manifest['items'][0]['unit_basis']='quoted_units:1'
    monkeypatch.setitem(sys.modules,'pypdf',SimpleNamespace(PdfReader=lambda _:SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda:TEXT)])))
    return manifest,root


def run(bundle,**kwargs):
    manifest,root=bundle;raw=json.dumps(manifest).encode()
    return audit_maxis_pdf_item(raw,manifest_sha256=hashlib.sha256(raw).hexdigest(),
                               source_root=root,as_of='2026-11-24T02:00:00Z',item_id='i1',**kwargs)


def test_parser_connection_remains_blocked(pdfbundle):
    r=run(pdfbundle)
    assert r['field_match'] and not r['qualified_for_real_data']
    assert not r['publication_time_certification'] and r['base_preflight']['status']=='BLOCKED'


@pytest.mark.parametrize('page',[0,True,2])
def test_wrong_page_refused_or_unresolved(pdfbundle,page):
    if page in (0,True):
        with pytest.raises(ValueError):run(pdfbundle,page=page)
    else:assert run(pdfbundle,page=page)['reason_code']=='pdf_extraction_unresolved'


def test_mismatch_and_hash_failure(pdfbundle):
    pdfbundle[0]['items'][0]['quoted_amount']='283'
    assert run(pdfbundle)['reason_code']=='declared_fields_differ_from_pdf'
    (pdfbundle[1]/'original').write_bytes(b'changed')
    assert run(pdfbundle)['reason_code']=='original_hash_mismatch'


def test_missing_parser_blocks(pdfbundle,monkeypatch):
    monkeypatch.setitem(sys.modules,'pypdf',None)
    assert run(pdfbundle)['reason_code']=='pdf_reader_unavailable'
