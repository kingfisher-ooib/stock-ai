import hashlib
import pytest
from stock_ai.backtest.forward_journal_synthetic import append_synthetic_observation
from test_forward_plan_synthetic import setup,run


def prepare(e):
    root,plan=e;run(e)
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    tail=None
    def append(obs):
        nonlocal tail
        result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,expected_tail=tail,observation=obs)
        tail=result['record_hash']
        return result
    return append


def obs(day):
    return dict(session=day,decision_at=day+'T06:50:00Z',sources=[
        dict(symbol=s,observed_at=day+'T06:40:00Z',source_sha256='a'*64) for s in ('1475','1306')])


def test_sequential_journal_and_immutable_plan(setup):
    append=prepare(setup);a=append(obs('2026-11-27'));b=append(obs('2026-11-30'))
    assert a['status']=='OBSERVED_SYNTHETIC' and b['previous_hash']==a['record_hash']
    assert not b['qualified_for_real_data'] and not b['source_hashes_verified']
    with pytest.raises(ValueError,match='already recorded'):append(obs('2026-11-30'))


@pytest.mark.parametrize('bad',['missing','late','early','gap','symbol','hash'])
def test_bad_session_is_permanently_stopped(setup,bad):
    append=prepare(setup);data=obs('2026-11-27')
    if bad=='missing':data['sources'].pop()
    if bad=='late':data['decision_at']='2026-11-27T07:01:00Z'
    if bad=='early':data['sources'][0]['observed_at']='2026-11-27T06:29:00Z'
    if bad=='gap':data=obs('2026-11-30')
    if bad=='symbol':data['sources'].reverse()
    if bad=='hash':data['sources'][0]['source_sha256']='bad'
    stopped=append(data)
    assert stopped['status']=='STOPPED' and stopped['observation'] is None
    assert stopped['reason_code']=={'missing':'missing_or_out_of_order_symbols',
        'late':'decision_outside_window','early':'source_outside_window',
        'gap':'missing_or_out_of_order_session','symbol':'missing_or_out_of_order_symbols',
        'hash':'invalid_source_hash'}[bad]
    with pytest.raises(ValueError,match='cannot resume'):append(obs('2026-11-27'))


def test_changed_record_or_plan_refused(setup):
    append=prepare(setup);append(obs('2026-11-27'))
    root,_=setup;path=root/'data/synthetic-forward-journal/sample/000000.json'
    path.write_text(path.read_text().replace('OBSERVED_SYNTHETIC','STOPPED'))
    with pytest.raises(ValueError,match='integrity'):append(obs('2026-11-30'))


def test_changed_plan_blocks_further_append(setup):
    append=prepare(setup);append(obs('2026-11-27'))
    root,_=setup
    path=root/'data/synthetic-forward-registry/sample.json'
    path.write_text(path.read_text()+' ')
    with pytest.raises(ValueError,match='plan hash mismatch'):append(obs('2026-11-30'))


def test_removed_tail_detected_by_caller_receipt(setup):
    append=prepare(setup);append(obs('2026-11-27'))
    root,_=setup
    (root/'data/synthetic-forward-journal/sample/000000.json').unlink()
    with pytest.raises(ValueError,match='caller receipt'):append(obs('2026-11-27'))


def test_stale_receipt_cannot_overwrite_concurrent_result(setup):
    append=prepare(setup);append(obs('2026-11-27'))
    root,_=setup
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='caller receipt'):
        append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
                                     expected_tail=None,observation=obs('2026-11-30'))
    assert append(obs('2026-11-30'))['status']=='OBSERVED_SYNTHETIC'


def test_parallel_writers_with_same_receipt_only_append_once(setup):
    from concurrent.futures import ThreadPoolExecutor
    append=prepare(setup);first=append(obs('2026-11-27'))
    root,_=setup
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    def attempt():
        try:
            return append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
                    expected_tail=first['record_hash'],observation=obs('2026-11-30'))['status']
        except ValueError:
            return 'rejected'
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _:attempt(),range(2)))==['OBSERVED_SYNTHETIC','rejected']
    assert len(list((root/'data/synthetic-forward-journal/sample').glob('*.json')))==2


def test_summary_distinguishes_stop_from_completion(setup):
    from stock_ai.backtest.forward_journal_synthetic import summarize_synthetic_journal
    append=prepare(setup);first=append(obs('2026-11-27'))
    root,_=setup;sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    def summary(tail):
        return summarize_synthetic_journal(root,run_id='sample',plan_sha256=sha,expected_tail=tail)
    initial=summary(first['record_hash'])
    assert initial['status']=='IN_PROGRESS_SYNTHETIC' and initial['unobserved_sessions']==1
    invalid=obs('2026-11-30');invalid['sources'].pop()
    stopped=append(invalid);report=summary(stopped['record_hash'])
    assert report['status']=='STOPPED' and report['stop_reason']=='missing_or_out_of_order_symbols'
    assert report['metrics'] is None and not report['qualified_for_real_data']
    with pytest.raises(ValueError,match='receipt'):summary(first['record_hash'])


def test_completed_summary_is_still_synthetic(setup):
    from stock_ai.backtest.forward_journal_synthetic import summarize_synthetic_journal
    append=prepare(setup);append(obs('2026-11-27'));end=append(obs('2026-11-30'))
    root,_=setup;sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    result=summarize_synthetic_journal(root,run_id='sample',plan_sha256=sha,expected_tail=end['record_hash'])
    assert result['status']=='COMPLETED_SYNTHETIC' and result['observed_sessions']==2
    assert result['metrics'] is None and result['pnl_runs']==0


def test_supplied_synthetic_blobs_are_checked_without_retention(setup):
    root,_=setup;run(setup)
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    blobs={'1475':b'first synthetic source','1306':b'second synthetic source'}
    observation=obs('2026-11-27')
    for row in observation['sources']:
        row['source_sha256']=hashlib.sha256(blobs[row['symbol']]).hexdigest()
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
                                       expected_tail=None,observation=observation,source_blobs=blobs)
    assert result['status']=='OBSERVED_SYNTHETIC' and result['source_hashes_verified'] is True
    assert not result['qualified_for_real_data'] and result['pnl_runs']==0
    assert sorted(p.name for p in (root/'data/synthetic-forward-journal/sample').iterdir())==['.lock','000000.json']


@pytest.mark.parametrize('blobs,reason',[
    ({'1475':b'wrong','1306':b'wrong'},'source_blob_hash_mismatch'),
    ({'1475':b'only one'},'source_blobs_missing_or_invalid'),
    ({'1475':'text','1306':b'second'},'source_blobs_missing_or_invalid'),
    ({'1475':b'a','1306':b'b','1321':b'c'},'source_blobs_missing_or_invalid'),
])
def test_bad_supplied_blobs_stop_journal_permanently(setup,blobs,reason):
    root,_=setup;run(setup)
    sha=hashlib.sha256((root/'data/synthetic-forward-registry/sample.json').read_bytes()).hexdigest()
    result=append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
        expected_tail=None,observation=obs('2026-11-27'),source_blobs=blobs)
    assert result['status']=='STOPPED' and result['reason_code']==reason
    assert result['source_hashes_verified'] is False and result['observation'] is None
    with pytest.raises(ValueError,match='cannot resume'):
        append_synthetic_observation(root,run_id='sample',plan_sha256=sha,
            expected_tail=result['record_hash'],observation=obs('2026-11-27'))
