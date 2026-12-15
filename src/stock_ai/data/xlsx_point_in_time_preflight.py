"""Conservative XLSX cell/locator triage; never market qualification."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from stock_ai.data.jquants_audit import _object
from stock_ai.data.market_preflight import MarketEvidenceManifest,preflight_market_evidence
from stock_ai.data.swing_v3_schema import instant


def audit_registered_xlsx_pit(raw_manifest,*,manifest_sha256,source_root,as_of,item_id,decision_at,
                              sheet,row,code_column,amount_column,unit_column,expected_cells):
    """Check pinned XLSX row cells without guessing types, formulas or time."""
    if not isinstance(raw_manifest,bytes) or hashlib.sha256(raw_manifest).hexdigest()!=manifest_sha256:
        raise ValueError('manifest SHA-256 mismatch')
    if instant(decision_at)>instant(as_of):raise ValueError('decision after as-of')
    if (not isinstance(sheet,str) or not sheet or type(row) is not int or not 1<=row<=1048576
            or type(code_column) is not int or not 1<=code_column<=16384 or not isinstance(expected_cells,dict)
            or type(amount_column) is not int or type(unit_column) is not int
            or len({code_column,amount_column,unit_column})!=3
            or not {code_column,amount_column,unit_column}.issubset(expected_cells)
            or any(type(k) is not int or not 1<=k<=16384 or not isinstance(v,str) or not v
                   for k,v in expected_cells.items())):
        raise ValueError('explicit worksheet, row and cells required')
    base=preflight_market_evidence(raw_manifest,sha256=manifest_sha256,source_root=source_root,as_of=as_of)
    manifest=MarketEvidenceManifest.model_validate(json.loads(raw_manifest,object_pairs_hook=_object))
    selected=[item for item in manifest.items if item.item_id==item_id]
    if len(selected)!=1:raise ValueError('registered item required')
    item=selected[0];source=next(s for s in manifest.sources if s.source_id==item.source_id)
    if (expected_cells[code_column]!=item.symbol or item.quoted_amount is None
            or expected_cells[amount_column]!=item.quoted_amount or expected_cells[unit_column]!=item.unit_basis):
        raise ValueError('registered symbol, amount or unit mismatch')
    locator=f'xlsx-sheet:{sheet}:row:{row}:code-column:{code_column}:amount-column:{amount_column}:unit-column:{unit_column}'
    reasons=[]
    if item.extraction_locator!=locator:reasons.append('registered_locator_mismatch')
    root=Path(source_root).resolve();path=(root/source.path).resolve();matched=False
    if not path.is_relative_to(root):raise ValueError('original outside source root')
    if not path.is_file():reasons.append('original_missing')
    else:
        blob=path.read_bytes()
        if hashlib.sha256(blob).hexdigest()!=source.sha256:reasons.append('original_hash_mismatch')
        else:
            try:
                workbook=load_workbook(BytesIO(blob),read_only=False,data_only=False,keep_links=False)
                try:
                    if sheet not in workbook.sheetnames:raise ValueError('worksheet absent')
                    ws=workbook[sheet]
                    if ws.sheet_state!='visible' or ws.row_dimensions[row].hidden:raise ValueError('hidden row or worksheet')
                    values={}
                    for column in expected_cells:
                        cell=ws.cell(row,column)
                        if (ws.column_dimensions[get_column_letter(column)].hidden
                                or cell.data_type=='f' or cell.coordinate in ws.merged_cells):
                            raise ValueError('formula or merged cell unsupported')
                        value=cell.value
                        if type(value) not in (str,int):raise ValueError('unsupported cell type')
                        values[column]=str(value)
                    matched=values==expected_cells
                    if not matched:reasons.append('declared_cells_differ_from_xlsx')
                finally:workbook.close()
            except Exception:
                reasons.append('xlsx_extraction_unresolved')
    if source.available_at is None:reasons.append('historical_availability_unconfirmed')
    elif instant(source.available_at)>instant(decision_at):reasons.append('information_after_decision')
    else:reasons.append('publication_time_and_semantics_not_independently_verified')
    item_result=dict(item_id=item.item_id,symbol=item.symbol,kind=item.kind,source_id=source.source_id,
        source_sha256=source.sha256,registered_locator=item.extraction_locator,checked_locator=locator,
        decision_at=instant(decision_at).isoformat(),declared_available_at=source.available_at,
        source_retrieved_after_decision=instant(source.retrieved_at)>instant(decision_at),
        declared_fields_match=matched,status='BLOCKED',reason_codes=reasons,qualified_for_real_data=False)
    return dict(schema_version='stock-ai-xlsx-pit-triage-1',manifest_sha256=manifest_sha256,
                items=[item_result],base_preflight=base,status='BLOCKED',qualified_for_real_data=False,pnl_runs=0)
