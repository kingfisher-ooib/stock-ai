"""Synthetic HTML fixtures; static text matching is not a market fact audit."""
import hashlib
import json

import pytest

from stock_ai.data.html_preflight import match_html_row,audit_html_item
from test_market_preflight import bundle

HTML='<p>1306 99口</p><table><tr><th>コード</th><th>単位</th></tr><tr><td>1346</td><td><b>1</b>口<br>（旧：10口）</td></tr></table>'
CELLS=['1346','1口(旧:10口)']


def test_exact_static_row_ignores_other_text():
    r=match_html_row(HTML,symbol='1346',code_column=0,expected_cells=CELLS)
    assert r['field_match'] and r['cells']==CELLS


def test_script_and_comments_do_not_supply_cells():
    html=HTML.replace('<b>1</b>','<script>99</script><!--88-->1')
    assert match_html_row(html,symbol='1346',code_column=0,expected_cells=CELLS)['field_match']


def test_wrong_cells_not_satisfied_by_elsewhere_text():
    r=match_html_row(HTML+'<p>99口</p>',symbol='1346',code_column=0,expected_cells=['1346','99口'])
    assert not r['field_match']


@pytest.mark.parametrize('html',[HTML+HTML,HTML.replace('1346','1306'),HTML.replace('</td>','',1),
    HTML.replace('</table>',''),HTML.replace('<td>1346','<td colspan="2">1346'),
    HTML.replace('<b>1</b>','<table></table>1')])
def test_ambiguous_or_unsupported_tables_rejected(html):
    with pytest.raises(ValueError):match_html_row(html,symbol='1346',code_column=0,expected_cells=CELLS)


@pytest.mark.parametrize('column,cells',[(True,CELLS),(-1,CELLS),(2,CELLS),(0,['1306','1口']),(0,['1346',''])])
def test_invalid_selection_rejected(column,cells):
    with pytest.raises(ValueError):match_html_row(HTML,symbol='1346',code_column=column,expected_cells=cells)


def test_manifest_connection_and_original_change(bundle):
    manifest,root=bundle;blob=HTML.encode();(root/'original').write_bytes(blob)
    manifest['sources'][0]['sha256']=hashlib.sha256(blob).hexdigest()
    raw=json.dumps(manifest).encode()
    args=dict(manifest_sha256=hashlib.sha256(raw).hexdigest(),source_root=root,
              as_of='2026-11-24T02:00:00Z',item_id='i1',code_column=0,expected_cells=CELLS)
    r=audit_html_item(raw,**args)
    assert r['field_match'] and r['status']=='BLOCKED' and not r['qualified_for_real_data']
    assert not r['publication_time_certification']
    (root/'original').write_bytes(b'changed')
    assert audit_html_item(raw,**args)['reason_code']=='original_hash_mismatch'
