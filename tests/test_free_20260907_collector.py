"""Bounded acquisition tests; no network requests are made."""
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import shutil

import pytest


@pytest.fixture
def collector(tmp_path,monkeypatch):
    root=Path(__file__).resolve().parents[1]
    script=root/'scripts/collect_free_20260907.py'
    spec=importlib.util.spec_from_file_location('free_collector_fixture',script)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    for name in (module.PLAN,'config/swing.yaml','data/results/swing-fixed-period-coverage-2026-11-27-v6.json',
                 'data/results/multi-etf-full-calendar-audit-2026-11-21.json'):
        dest=tmp_path/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,dest)
    monkeypatch.setattr(module,'ROOT',tmp_path)
    return module,tmp_path


def test_before_free_boundary_reads_no_credentials_and_makes_no_calls(collector,monkeypatch):
    module,root=collector
    class Early(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,11,29,23,59,59,tzinfo=timezone.utc)
    monkeypatch.setattr(module,'datetime',Early)
    monkeypatch.setattr(module,'dotenv_values',lambda *a:pytest.fail('credentials must not be read'))
    monkeypatch.setattr(module.urllib.request,'urlopen',lambda *a,**k:pytest.fail('network must not be used'))
    with pytest.raises(SystemExit,match='boundary not reached'):module.main()
    assert not (root/'data/raw').exists()


def test_failed_first_response_is_preserved_and_never_retried(collector,monkeypatch):
    module,root=collector
    class Eligible(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,11,30,0,0,1,tzinfo=timezone.utc)
    class Response:
        status=200
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def read(self,limit):return b'not-json'
    calls=[]
    monkeypatch.setattr(module,'datetime',Eligible)
    monkeypatch.setattr(module,'dotenv_values',lambda *a:{'JQUANTS_API_KEY':'fixture-secret'})
    monkeypatch.setattr(module.urllib.request,'urlopen',lambda *a,**k:(calls.append(1) or Response()))
    module.main()
    directories=list((root/'data/raw').glob('jquants-free-increment-*'))
    assert len(directories)==1 and calls==[1]
    manifest=json.loads((directories[0]/'manifest.json').read_text())
    assert manifest['status']=='STOPPED_NO_RETRY' and len(manifest['requests'])==1
    assert 'fixture-secret' not in (directories[0]/'manifest.json').read_text()
    with pytest.raises(FileExistsError):module.main()
    assert calls==[1]
