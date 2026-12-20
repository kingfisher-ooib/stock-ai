import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

PATH = Path(__file__).parents[1]/'scripts/import_marketspeed_utm_bundle.py'
spec = importlib.util.spec_from_file_location('utm_import', PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BATCH_PATH = Path(__file__).parents[1]/'scripts/import_ready_marketspeed_utm_bundles.py'
batch_spec = importlib.util.spec_from_file_location('utm_batch_import', BATCH_PATH)
batch_module = importlib.util.module_from_spec(batch_spec)
batch_spec.loader.exec_module(batch_module)

HOST_CONTROL_PATH = Path(__file__).parents[1]/'scripts/marketspeed_utm_host_control.py'
host_control_spec = importlib.util.spec_from_file_location('utm_host_control', HOST_CONTROL_PATH)
host_control = importlib.util.module_from_spec(host_control_spec)
host_control_spec.loader.exec_module(host_control)

ENROLL_PATH = Path(__file__).parents[1]/'scripts/enroll_marketspeed_utm_ssh_host.py'
enroll_spec = importlib.util.spec_from_file_location('utm_host_enroll', ENROLL_PATH)
host_enroll = importlib.util.module_from_spec(enroll_spec)
enroll_spec.loader.exec_module(host_enroll)


def bundle(root):
    run = root/'run-1'; run.mkdir(parents=True)
    symbols = []
    files = {}
    for symbol in module.SYMBOLS:
        csv_name = f'visitor-a-{symbol}.csv'
        row = ['2026/12/18','100','102','99','101','1','500']
        raw = ('日付,始値,高値,安値,終値,前日比,出来高\n' + ','.join(row) + '\n').encode()
        (run/csv_name).write_bytes(raw)
        ui = {'symbol':symbol,'price_basis':'原株価','frequency':'日々','orders':0,'rows':[row]}
        (run/f'{symbol}-ui-capture.json').write_text(json.dumps(ui))
        symbols.append({'symbol':symbol,'status':'CAPTURED','file':csv_name,
            'sha256':module.digest(run/csv_name),
            'output_method':'accessibility_table_normalized_csv'})
    observation = {'trade_date':'2026-12-18','symbols':symbols,'all_captured':True,
        'qualified_for_real_data':False,'finality':'UNVERIFIED','orders':0}
    (run/'observation.json').write_text(json.dumps(observation))
    for path in run.iterdir():
        files[path.name] = {'bytes':path.stat().st_size,'sha256':module.digest(path)}
    ready = {'schema':'stock-ai-marketspeed-utm-ready-1','trade_date':'2026-12-18',
        'run_id':run.name,'files':files,'all_captured':True,
        'qualified_for_real_data':False,'finality':'UNVERIFIED','orders':0}
    (run/'READY.json').write_text(json.dumps(ready))
    return run


def test_complete_bundle_is_copied_and_receipted(tmp_path):
    run = bundle(tmp_path/'source')
    destination = module.import_bundle(run, tmp_path/'archive')
    assert (destination/'IMPORT_RECEIPT.json').is_file()
    assert module.validate_bundle(run)['trade_date'] == '2026-12-18'


@pytest.mark.parametrize('changed', [False, True])
def test_coverage_only_counts_validated_bundles(tmp_path, changed):
    import sys
    bridge = tmp_path/'bridge'
    run = bundle(bridge/'out')
    if changed:
        next(run.glob('*.csv')).write_bytes(b'changed')
    result = subprocess.run([
        sys.executable, str(PATH.parent/'audit_marketspeed_utm_coverage.py'),
        '--bridge-root', str(bridge), '--start', '2026-12-17', '--end', '2026-12-20',
    ], capture_output=True, text=True)
    assert result.returncode == 2
    report = json.loads(result.stdout)
    assert report['requested_dates'] == ['2026-12-17', '2026-12-18']
    assert report['missing_dates'] == (['2026-12-17', '2026-12-18'] if changed else ['2026-12-17'])
    assert bool(report['rejected']) is changed
    assert report['qualified_for_real_data'] is False


@pytest.mark.parametrize('mutation', ['missing_ready','changed_csv','bad_basis'])
def test_incomplete_or_changed_bundle_is_rejected(tmp_path, mutation):
    run = bundle(tmp_path/'source')
    if mutation == 'missing_ready':
        (run/'READY.json').unlink()
    elif mutation == 'changed_csv':
        next(run.glob('*.csv')).write_bytes(b'changed')
    else:
        path = run/'1475-ui-capture.json'
        value = json.loads(path.read_text()); value['price_basis'] = '修正株価'
        path.write_text(json.dumps(value))
        ready = json.loads((run/'READY.json').read_text())
        ready['files'][path.name] = {'bytes':path.stat().st_size,'sha256':module.digest(path)}
        (run/'READY.json').write_text(json.dumps(ready))
    with pytest.raises((ValueError, FileNotFoundError)):
        module.validate_bundle(run)


def test_batch_import_is_idempotent(tmp_path):
    bridge = tmp_path/'bridge'
    run = bundle(bridge/'out')
    archive = tmp_path/'archive'
    first = batch_module.import_ready(bridge, archive)
    second = batch_module.import_ready(bridge, archive)
    assert first['imported'] == [str((archive/run.name).resolve())]
    assert second['already_imported'] == [run.name]
    assert first['rejected'] == second['rejected'] == []


def test_batch_import_rejects_changed_source_after_import(tmp_path):
    bridge = tmp_path/'bridge'
    run = bundle(bridge/'out')
    archive = tmp_path/'archive'
    batch_module.import_ready(bridge, archive)
    csv_path = next(run.glob('*.csv'))
    csv_path.write_bytes(b'changed')
    result = batch_module.import_ready(bridge, archive)
    assert result['imported'] == []
    assert result['rejected'][0]['run_id'] == run.name


def test_rejects_inconsistent_csv_even_when_hashes_are_updated(tmp_path):
    run = bundle(tmp_path/'source')
    observation_path = run/'observation.json'
    observation = json.loads(observation_path.read_text())
    item = observation['symbols'][0]
    path = run/item['file']
    path.write_text('日付,始値,高値,安値,終値,前日比,出来高\n2026/12/18,100,102,99,999,1,500\n')
    item['sha256'] = module.digest(path)
    observation_path.write_text(json.dumps(observation))
    ready_path = run/'READY.json'
    ready = json.loads(ready_path.read_text())
    for changed in (path, observation_path):
        ready['files'][changed.name] = {'bytes':changed.stat().st_size,'sha256':module.digest(changed)}
    ready_path.write_text(json.dumps(ready))
    with pytest.raises(ValueError, match='CSV_UI_MISMATCH'):
        module.validate_bundle(run)


def test_guest_runner_reads_jxa_sources_as_explicit_utf8_under_c_locale():
    """Guest launchd may run with US-ASCII as its default external encoding."""
    runner = Path(__file__).parents[1]/'automation/utm/guest/run_capture.rb'
    source = runner.read_text()
    assert 'File.binread(path).force_encoding(Encoding::UTF_8)' in source
    result = subprocess.run(
        ['ruby', '-c', str(runner)], text=True, capture_output=True,
        env={'LC_CTYPE': 'C', 'PATH': '/usr/bin:/bin'}, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_guest_runner_publishes_complete_sanitized_observation_files():
    runner = (Path(__file__).parents[1]/'automation/utm/guest/run_capture.rb').read_text()
    assert 'def json_safe(value)' in runner
    assert 'invalid: :replace, undef: :replace' in runner
    assert '.writing-#{SecureRandom.hex(8)}' in runner
    assert 'file.fsync' in runner
    assert 'File.rename(temporary, path)' in runner


def test_guest_runner_times_out_window_access_instead_of_hanging():
    runner = (Path(__file__).parents[1]/'automation/utm/guest/run_capture.rb').read_text()
    assert "run_command('/usr/bin/osascript', '-l', 'JavaScript', '-e', probe, timeout: 5)" in runner
    assert "Open3.capture2('/usr/bin/osascript'" not in runner
    assert "pgroup: true" in runner
    assert "Process.kill('TERM', -pid)" in runner
    assert "Process.kill('KILL', -pid)" in runner
    assert 'PROBE_TIMEOUT_SECONDS = 90' in runner
    assert "driver, 'probe',\n                timeout: PROBE_TIMEOUT_SECONDS" in runner
    assert 'CAPTURE_TIMEOUT_SECONDS = 90' in runner
    assert 'timeout: CAPTURE_TIMEOUT_SECONDS' in runner


def test_guest_visitor_flow_searches_nested_login_controls_and_limits_retries():
    root = Path(__file__).parents[1]
    probe = (root/'scripts/marketspeed_visitor_probe.jxa').read_text()
    runner = (root/'automation/utm/guest/run_capture.rb').read_text()
    assert 'const firstMatching = (root, predicate, limit = 96)' in probe
    assert "const directButtons = w => safe(() => w.buttons(), []);" in probe
    assert "firstMatching(w, e =>\n      role(e) === 'AXButton' && name(e) === title, 24)" in probe
    assert "firstMatching(alertWindow, hasNetworkMessage, 32)" in probe
    assert "'ビジター接続'" in probe
    assert "'NETWORK_ALERT_UNEXPECTED'" in probe
    assert 'topItems(' not in probe
    assert probe.index("if (argv[0] === 'probe')") < probe.index('const individual =')
    assert 'MAX_NETWORK_RETRIES = 3' in runner


def test_host_control_requires_a_pinned_endpoint_and_disables_password_auth(tmp_path):
    key = tmp_path/'capture_key'; key.write_text('private')
    config = {
        'schema': 'stock-ai-marketspeed-utm-host-control-1',
        'bridge_root': str(tmp_path/'bridge'),
        'guest_endpoint_file': 'control/guest-endpoint.json',
        'agent_health_file': 'control/agent-health.json',
        'host_key_path': str(key),
        'host_known_hosts_path': str(tmp_path/'known_hosts'),
        'guest_command': 'stock-pj-capture-request',
        'orders_allowed': False,
    }
    endpoint = {'schema': 'stock-ai-utm-guest-endpoint-1', 'host': '192.168.64.12',
                'port': 22, 'user': 'guest', 'public_key_fingerprint': 'SHA256:test'}
    endpoint_path = tmp_path/'bridge/control/guest-endpoint.json'
    endpoint_path.parent.mkdir(parents=True); endpoint_path.write_text(json.dumps(endpoint))
    command = host_control.ssh_command(config, host_control.endpoint(config), '2026-12-18')
    assert '-o' in command
    assert 'PasswordAuthentication=no' in command
    assert 'KbdInteractiveAuthentication=no' in command
    assert 'StrictHostKeyChecking=yes' in command
    assert command[-4:] == ['stock-pj-capture-request', 'capture', '--date', '2026-12-18']
    with pytest.raises(ValueError, match='TRADE_DATE_INVALID'):
        host_control.ssh_command(config, endpoint, '2026-12-18;anything')


def test_host_control_refuses_submission_until_guest_agent_reports_accessibility_ready(tmp_path):
    config = {'bridge_root': str(tmp_path/'bridge'),
              'agent_health_file': 'control/agent-health.json'}
    with pytest.raises(ValueError, match='AGENT_HEALTH_MISSING'):
        host_control.require_ready_agent(config)
    path = tmp_path/'bridge/control/agent-health.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'schema': 'stock-ai-utm-agent-health-1',
                                'status': 'ACCESSIBILITY_DENIED', 'orders': 0,
                                'qualified_for_real_data': False}))
    with pytest.raises(ValueError, match='GUEST_AGENT_NOT_READY_ACCESSIBILITY_DENIED'):
        host_control.require_ready_agent(config)
    path.write_text(json.dumps({'schema': 'stock-ai-utm-agent-health-1',
                                'status': 'ACCESSIBILITY_READY', 'orders': 0,
                                'qualified_for_real_data': False}))
    host_control.require_ready_agent(config)


def test_guest_host_control_is_restricted_to_request_files_and_existing_runner():
    root = Path(__file__).parents[1]
    command = (root/'automation/utm/guest/stock-pj-capture-request').read_text()
    agent = (root/'automation/utm/guest/host_capture_request_agent.rb').read_text()
    installer = (root/'automation/utm/guest/install_host_control.sh').read_text()
    assert 'HOST_COMMAND_REJECTED' in command
    assert 'HOST_REQUEST_LOCK_BUSY' in command
    assert 'HOST_REQUEST_DUPLICATE_ACTIVE' in command
    assert 'no-port-forwarding' in installer
    assert 'no-pty' in installer
    assert 'com.yuki.stock-pj.utm-host-capture-agent.plist' in installer
    assert 'launchctl bootstrap' in installer
    assert 'launchctl kickstart -k' in installer
    assert "HOST_CONTROL_AND_CAPTURE_AGENT_PREPARED'" in installer
    assert 'REMOTE_LOGIN_NOT_ENABLED' not in installer
    assert "'/usr/bin/ruby', RUNNER" in agent
    assert "'REQUEST_ORDERS_FORBIDDEN'" in agent
    assert "'REQUEST_INTERRUPTED_BEFORE_RESULT'" in agent
    assert 'File::EXCL' in agent
    assert 'Open3.capture2e' in agent
    assert "'runner_output'" in agent
    assert "'ACCESSIBILITY_DENIED'" in agent
    assert "'agent-health.json'" in agent
    assert "p.windows().length >= 0" in agent
    assert 'run_capture.rb' in agent


def test_host_key_enrollment_rejects_missing_or_malformed_expected_fingerprint(tmp_path):
    config_path = tmp_path/'config.json'
    config_path.write_text(json.dumps({
        'schema': 'stock-ai-marketspeed-utm-host-control-1',
        'bridge_root': str(tmp_path/'bridge'),
        'guest_endpoint_file': 'control/guest-endpoint.json',
        'host_known_hosts_path': str(tmp_path/'known_hosts'),
    }))
    endpoint_path = tmp_path/'bridge/control/guest-endpoint.json'
    endpoint_path.parent.mkdir(parents=True)
    endpoint_path.write_text(json.dumps({
        'schema': 'stock-ai-utm-guest-endpoint-1', 'host': '192.168.64.12', 'port': 22,
    }))
    config, endpoint = host_enroll.load_endpoint(config_path)
    assert endpoint['host'] == '192.168.64.12'
    with pytest.raises(ValueError, match='EXPECTED_FINGERPRINT_INVALID'):
        host_enroll.scan_and_verify(endpoint['host'], 22, 'not-a-fingerprint')
