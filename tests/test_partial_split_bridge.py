import hashlib
import json

import pytest

from stock_ai.data.official_inventory import CANDIDATES
from stock_ai.data.partial_split_bridge import load_partial_split_declarations


def test_partial_original_link_does_not_backdate_split_observation(tmp_path):
    raw=tmp_path/'raw';raw.mkdir();original=raw/'source.bin';original.write_bytes(b'synthetic split source')
    digest=hashlib.sha256(original.read_bytes()).hexdigest()
    source=dict(name='split',file=original.name,sha256=digest,bytes=original.stat().st_size,status=200,
                retrieved_at='2024-04-01T00:00:00Z')
    rows=[dict(symbol=s,actions_complete=False,qualified_for_backtest=False) for s in CANDIDATES]
    rows[0].update(source='split',source_sha256=digest,observed_at=source['retrieved_at'],
                   ratio_new_per_old=10,market_price_switch_date='2024-06-03')
    report=dict(role='partial_corporate_action_evidence_not_backtest_input',no_pnl=True,
                created_at='2024-04-02T00:00:00Z',raw_directory='raw',sources=[source],rows=rows)
    path=tmp_path/'actions.json';path.write_text(json.dumps(report))
    args=dict(source_root=tmp_path,action_path=path,action_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
              as_of='2024-05-01T00:00:00Z')
    early=load_partial_split_declarations(decision_at='2024-03-01T00:00:00Z',**args)
    assert early['inventory'][0]['declaration'] is None
    assert early['inventory'][0]['reason']=='source_not_observed_by_decision'
    later=load_partial_split_declarations(decision_at='2024-04-03T00:00:00Z',**args)
    first=later['inventory'][0]
    assert first['declaration'].source_sha256==digest and first['declaration'].ratio_new_per_old=='10'
    assert first['history_complete'] is False and later['qualified_for_real_data'] is False
    assert all(r['declaration'] is None for r in later['inventory'][1:])
    original.write_bytes(b'changed')
    with pytest.raises(ValueError,match='SHA'):
        load_partial_split_declarations(decision_at='2024-04-03T00:00:00Z',**args)
