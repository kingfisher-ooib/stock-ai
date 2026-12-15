"""Narrow MAXIS final-distribution PDF extraction; no PIT or release certificate."""
from datetime import date
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import unicodedata

from stock_ai.data.market_preflight import MarketEvidenceManifest, preflight_market_evidence
from stock_ai.data.jquants_audit import _object


def extract_maxis_final_page(text, *, symbol):
    """Match a final notice row without borrowing another ETF's amount or units."""
    if symbol not in ('1475','1306','1321','1346','2558'):
        raise ValueError('unsupported candidate')
    text=unicodedata.normalize('NFKC',text)
    lines=[''.join(line.split()) for line in text.splitlines()]
    compact=''.join(lines)
    if ('三菱UFJアセットマネジメント株式会社' not in compact
            or 'MAXISETFの収益分配のお知らせ' not in compact
            or '確定いたしました' not in compact):
        raise ValueError('unsupported final notice template')
    dates=re.findall(r'(\d{4})年(\d{1,2})月(\d{1,2})日',lines[0] if lines else '')
    payments=re.findall(r'分配金支払開始予定日(\d{4})年(\d{1,2})月(\d{1,2})日',compact)
    if len(dates)!=1 or len(payments)!=1:
        raise ValueError('unambiguous notice and scheduled payment dates required')
    rows=[line for line in lines if '('+symbol+')' in line]
    if len(rows)!=1:
        raise ValueError('one candidate row required; cross-line reconstruction unsupported')
    match=re.search(r'\('+symbol+r'\)([1-9][0-9]*)口につき([0-9][0-9,]*)円$',rows[0])
    if not match:
        raise ValueError('candidate row must include quoted units and amount')
    amount=match[2]
    if not re.fullmatch(r'(0|[1-9][0-9]*|[1-9][0-9]{0,2}(,[0-9]{3})+)',amount):
        raise ValueError('invalid quoted amount grouping')
    as_date=lambda parts:date(*map(int,parts)).isoformat()
    return dict(symbol=symbol,quoted_units=match[1],quoted_amount=amount.replace(',',''),
                document_date=as_date(dates[0]),scheduled_payment_date=as_date(payments[0]),
                record_date=None,ex_date=None,cash_available_at=None,available_at=None)


def audit_maxis_pdf_item(raw_manifest, *, manifest_sha256, source_root, as_of, item_id, page=1):
    """Verify the original and extract one page. pypdf is an optional reader.

    Missing parser, unsupported layout and unresolved facts remain BLOCKED. This
    source-specific reader does not convert a document date to a public timestamp.
    """
    if type(page) is not int or page<1:
        raise ValueError('positive integer page required')
    base=preflight_market_evidence(raw_manifest,sha256=manifest_sha256,
                                  source_root=source_root,as_of=as_of)
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    selected=[i for i in manifest.items if i.item_id==item_id]
    if len(selected)!=1 or selected[0].kind!='distribution':
        raise ValueError('registered distribution item required')
    item=selected[0];source=next(s for s in manifest.sources if s.source_id==item.source_id)
    root=Path(source_root).resolve();path=(root/source.path).resolve()
    if not path.is_relative_to(root):raise ValueError('original outside source root')
    extracted=None;reason=None
    if not path.is_file():reason='original_missing'
    else:
        blob=path.read_bytes()
        if hashlib.sha256(blob).hexdigest()!=source.sha256:reason='original_hash_mismatch'
        elif not blob.startswith(b'%PDF-'):reason='unsupported_original_format'
        else:
            try:
                from pypdf import PdfReader
            except ImportError:
                reason='pdf_reader_unavailable'
            else:
                try:
                    reader=PdfReader(BytesIO(blob))
                    extracted=extract_maxis_final_page(reader.pages[page-1].extract_text(),symbol=item.symbol)
                    expected_unit='quoted_units:'+extracted['quoted_units']
                    if (item.quoted_amount!=extracted['quoted_amount'] or item.unit_basis!=expected_unit
                            or source.document_date!=extracted['document_date']):
                        reason='declared_fields_differ_from_pdf'
                except Exception:
                    # Do not echo arbitrary parser payloads, paths or document contents.
                    reason='pdf_extraction_unresolved'
    return dict(schema_version='stock-ai-maxis-pdf-check-1',manifest_sha256=manifest_sha256,
                source_sha256=source.sha256,item_id=item_id,page=page,extracted=extracted,
                field_match=reason is None,reason_code=reason or 'declared_fields_match_pdf',
                semantic_scope='final_amount_and_scheduled_payment_only',
                publication_time_certification=False,status='BLOCKED',
                qualified_for_real_data=False,pnl_runs=0,base_preflight=base)
