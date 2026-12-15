"""The date-level acquisition claim prevents duplicate requests across plans."""
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest


def test_two_plans_for_one_session_cannot_both_call_collector(tmp_path,monkeypatch):
    script=Path(__file__).resolve().parents[1]/'scripts/collect_free_increment.py'
    monkeypatch.syspath_prepend(str(script.parent))
    spec=importlib.util.spec_from_file_location('increment_launcher_fixture',script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    class Eligible(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,1,0,0,1,tzinfo=timezone.utc)
    monkeypatch.setattr(module,'ROOT',tmp_path)
    monkeypatch.setattr(module,'datetime',Eligible)
    calls=[]
    monkeypatch.setattr(module.collector,'main',lambda:calls.append('called'))
    for name in ('ROOT','PLAN','PLAN_SHA256','DAY','PRIOR_COVERAGE_PATH'):
        monkeypatch.setattr(module.collector,name,getattr(module.collector,name))
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    plan=dict(period=['2026-09-08']*2,not_before_utc='2026-12-01T00:00:00+00:00',
        registered_at='2026-11-30T20:00:00+00:00',prior_coverage_path='coverage.json',
        collector_sha256=sha(Path(module.collector.__file__)),launcher_sha256=sha(script))
    for index in (1,2):
        path=tmp_path/f'plan-{index}.json';path.write_text(json.dumps({**plan,'version':index}))
        monkeypatch.setattr(sys,'argv',['launcher','--plan',str(path),'--plan-sha256',sha(path)])
        if index==1:module.main()
        else:
            with pytest.raises(FileExistsError):module.main()
    assert calls==['called']
