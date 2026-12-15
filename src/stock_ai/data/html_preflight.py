"""Static HTML table-row matching; never a rendered/PIT/market certificate."""
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import unicodedata

from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import MarketEvidenceManifest, preflight_market_evidence


def _normalized(value):
    return ''.join(unicodedata.normalize('NFKC',value).split())


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[];self.table=-1;self.in_table=False;self.row=None;self.cell=None;self.ignore=0

    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):
            self.ignore+=1
            return
        if self.ignore:return
        if tag=='table':
            if self.in_table:raise ValueError('nested tables unsupported')
            self.table+=1;self.in_table=True
        if not self.in_table:return
        if tag=='tr':
            if self.row is not None:raise ValueError('unclosed table row')
            self.row=[]
        if tag in ('td','th'):
            if self.row is None or self.cell is not None:raise ValueError('malformed table cell')
            if any(k in ('rowspan','colspan') and v!='1' for k,v in attrs):
                raise ValueError('spanning cells unsupported')
            self.cell=[]

    def handle_endtag(self,tag):
        if tag in ('script','style') and self.ignore:
            self.ignore-=1
            return
        if self.ignore:return
        if tag in ('td','th') and self.in_table:
            if self.cell is None:raise ValueError('unmatched table cell')
            self.row.append(_normalized(''.join(self.cell)));self.cell=None
        if tag=='tr' and self.in_table:
            if self.row is None or self.cell is not None:raise ValueError('unclosed table cell')
            self.rows.append((self.table,self.row));self.row=None
        if tag=='table':
            if not self.in_table or self.row is not None:raise ValueError('malformed table end')
            self.in_table=False

    def handle_data(self,data):
        if not self.ignore and self.cell is not None:self.cell.append(data)


def match_html_row(html, *, symbol, code_column, expected_cells):
    """Compare one unique static row. Caller-supplied labels are not authenticated."""
    if symbol not in ('1475','1306','1321','1346','2558'):
        raise ValueError('candidate required')
    if (type(code_column) is not int or code_column<0 or not isinstance(expected_cells,(list,tuple))
            or not expected_cells or any(not isinstance(v,str) or not v.strip() for v in expected_cells)
            or code_column>=len(expected_cells) or _normalized(expected_cells[code_column])!=symbol):
        raise ValueError('explicit code column and nonempty cells required')
    parser=_Tables();parser.feed(html);parser.close()
    if parser.in_table or parser.row is not None or parser.cell is not None:
        raise ValueError('incomplete HTML table')
    found=[(table,row) for table,row in parser.rows if len(row)>code_column and row[code_column]==symbol]
    if len(found)!=1:raise ValueError('unique candidate row required')
    table,row=found[0]
    return dict(table_index=table,code_column=code_column,cells=row,
                field_match=row==[_normalized(v) for v in expected_cells])


def audit_html_item(raw_manifest, *, manifest_sha256, source_root, as_of,
                    item_id, code_column, expected_cells):
    base=preflight_market_evidence(raw_manifest,sha256=manifest_sha256,
                                  source_root=source_root,as_of=as_of)
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    selected=[i for i in manifest.items if i.item_id==item_id]
    if len(selected)!=1:raise ValueError('registered item required')
    item=selected[0];source=next(s for s in manifest.sources if s.source_id==item.source_id)
    root=Path(source_root).resolve();path=(root/source.path).resolve()
    if not path.is_relative_to(root):raise ValueError('original outside source root')
    match=None;reason=None
    if not path.is_file():reason='original_missing'
    else:
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source.sha256:reason='original_hash_mismatch'
        else:
            try:
                match=match_html_row(raw.decode('utf-8-sig'),symbol=item.symbol,
                                     code_column=code_column,expected_cells=expected_cells)
                if not match['field_match']:reason='declared_cells_differ_from_html'
            except (ValueError,UnicodeError):reason='html_table_extraction_unresolved'
    return dict(schema_version='stock-ai-html-row-check-1',manifest_sha256=manifest_sha256,
                source_sha256=source.sha256,item_id=item_id,expected_cells=list(expected_cells),
                match=match,reason_code=reason or 'declared_cells_match_html',
                field_match=reason is None,semantic_certification=False,
                publication_time_certification=False,rendered_visibility_certification=False,
                base_preflight=base,status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)
