"""Inspect the operator launch plan without touching a device or configuration."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which('pwsh') or shutil.which('powershell')
pytestmark = pytest.mark.skipif(not POWERSHELL, reason='PowerShell is unavailable')


@pytest.mark.parametrize('mode, expected', [
    ([], ['--max-tasks', '3']),
    (['-MaxTasks', '1'], ['--max-tasks', '1']),
    (['-MaxTasks', '3', '-StopAt', '2030-12-12T21:30:00+08:00'],
     ['--max-tasks', '3', '--stop-at', '2030-12-12T21:30:00+08:00']),
    (['-Continuous', '-RestartBeforeLoop'], ['--continuous', '--restart-before-loop']),
    (['-Continuous', '-ContinueAfterFailure', '-StopFile', 'operator request.stop'],
     ['--continuous', '--continue-after-failure', '--stop-file']),
])
def test_plan_uses_current_checkout_and_preserves_native_arguments(tmp_path, mode, expected):
    bundle = tmp_path / 'bundle with spaces'
    bundle.mkdir()
    manifest = {
        'repository': 'obsolete-worktree',
        'python': 'does-not-exist-python',
        'alas_root': 'existing ALAS runtime',
        'scheduler_seed': 'seed',
        'scheduler_config': 'persistent',
        'observer': {'revision': 'retained-driver'},
        'adb_directory': 'platform tools',
        'scheduler_budgets': ['ALAS_SEMANTIC_COMMISSION_START_BUDGET=4'],
    }
    source = json.dumps(manifest)
    (bundle / 'manifest.json').write_text(source, encoding='utf-8')
    result = subprocess.run([
        POWERSHELL, '-NoProfile', '-NonInteractive', '-File',
        str(ROOT / 'scripts/windows/run-alas-local-scheduler.ps1'),
        '-BundleDirectory', str(bundle), '-Plan', *mode,
    ], capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout.lstrip('\ufeff'))
    assert Path(plan['repository']) == ROOT
    assert Path(plan['arguments'][0]) == ROOT / 'scripts/python/run_alas_configured_scheduler_live.py'
    for argument in expected:
        assert argument in plan['arguments']
    assert '--continuous' in plan['arguments'] if '-Continuous' in mode else '--continuous' not in plan['arguments']
    assert ('--restart-before-loop' in plan['arguments']) == ('-RestartBeforeLoop' in mode)
    assert plan['arguments'][plan['arguments'].index('--persistent-config') + 1] == 'persistent'
    assert plan['arguments'][plan['arguments'].index('--budget') + 1] == manifest['scheduler_budgets'][0]
    if '-StopFile' in mode:
        stop_file = Path(plan['arguments'][plan['arguments'].index('--stop-file') + 1])
        assert stop_file.is_absolute() and stop_file.name == 'operator request.stop'
    assert not plan['executes_game']
    assert list(bundle.iterdir()) == [bundle / 'manifest.json']
    assert (bundle / 'manifest.json').read_text(encoding='utf-8') == source


def test_en_daily_plan_keeps_restart_settings_separate(tmp_path):
    configs = tmp_path / 'alas' / 'config'
    configs.mkdir(parents=True)
    for name in ('login', 'daily'):
        (configs / (name + '.json')).write_text('{}', encoding='utf-8')
    manifest = {
        'python': 'unused', 'alas_root': str(configs.parent), 'scheduler_managed': True,
        'runtime_config': 'runtime.json', 'scheduler_seed': 'login', 'scheduler_config': 'login',
        'observer': {'revision': 'driver'}, 'scheduler_budgets': [],
        'scheduler_en_restart_profile': 'login.json',
        'scheduler_en_daily': {'profile': 'daily.json', 'config': 'daily',
                               'opsi_limits': {'daily_purchases': ['opsi_voucher']},
                               'budgets': ['ALAS_SEMANTIC_MISSION_CLAIM_BUDGET=16']},
    }
    (tmp_path / 'en-exchanges').mkdir()
    (tmp_path / 'en-exchanges' / 'opsi_voucher.pending.json').write_text('{}')
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    for daily in (True, False):
        result = subprocess.run([
            POWERSHELL, '-NoProfile', '-NonInteractive', '-File',
            str(ROOT / 'scripts/windows/run-alas-local-scheduler.ps1'),
            '-BundleDirectory', str(tmp_path), '-Plan', '-MaxTasks', '2',
            *(['-EnDaily'] if daily else []),
        ], capture_output=True, text=True, encoding='utf-8', timeout=30, check=True)
        args = json.loads(result.stdout.lstrip('\ufeff'))['arguments']
        expected = 'daily' if daily else 'login'
        assert args[args.index('--persistent-config') + 1] == expected
        assert Path(args[args.index('--en-restart-profile') + 1]).name == expected + '.json'
        assert ('--verify-en-restart' in args) != daily
        assert ('--budget' in args) == daily
        assert ('--opsi-limits' in args) == daily
        if daily:
            status = json.loads(result.stdout.lstrip('\ufeff'))['opsi']
            assert status['exchange_mode'] == 'verified_per_transaction'
            assert status['pending'] == ['opsi_voucher']
            assert json.loads(args[args.index('--opsi-limits') + 1]) == manifest['scheduler_en_daily']['opsi_limits']


@pytest.mark.parametrize('exit_code', [0, 23])
def test_dispatch_preserves_arguments_and_runner_exit_without_a_device(tmp_path, exit_code):
    capture = tmp_path / 'captured.json'
    stub = tmp_path / 'fake python.ps1'
    stub.write_text(
        '@{arguments=@($args); path=$env:PATH} | ConvertTo-Json -Depth 4 | '
        'Set-Content -LiteralPath $env:ALAS_LAUNCH_TEST_CAPTURE -Encoding UTF8\n'
        '$global:LASTEXITCODE = [int]$env:ALAS_LAUNCH_TEST_EXIT\n', encoding='utf-8')
    manifest = {
        'python': str(stub), 'alas_root': 'runtime with spaces',
        'scheduler_seed': 'seed', 'scheduler_config': 'persistent',
        'observer': {'revision': 'driver'}, 'adb_directory': 'adb tools',
        'scheduler_budgets': ['ALAS_SEMANTIC_RESEARCH_START_BUDGET=6'],
    }
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    result = subprocess.run([
        POWERSHELL, '-NoProfile', '-NonInteractive', '-File',
        str(ROOT / 'scripts/windows/run-alas-local-scheduler.ps1'),
        '-BundleDirectory', str(tmp_path), '-MaxTasks', '1',
        '-RestartBeforeLoop', '-Output', str(tmp_path / 'receipt with spaces.json'),
        '-StopAt', '2030-12-12T21:30:00+08:00',
    ], env={**os.environ, 'ALAS_LAUNCH_TEST_CAPTURE': str(capture),
            'ALAS_LAUNCH_TEST_EXIT': str(exit_code)},
        capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert result.returncode == exit_code, result.stdout + result.stderr
    dispatched = json.loads(capture.read_text(encoding='utf-8-sig'))
    assert dispatched['arguments'][2] == 'runtime with spaces'
    assert '--restart-before-loop' in dispatched['arguments']
    assert dispatched['arguments'][dispatched['arguments'].index('--stop-at') + 1] == '2030-12-12T21:30:00+08:00'
    assert dispatched['arguments'][-2:] == ['--budget', manifest['scheduler_budgets'][0]]
    assert dispatched['path'].startswith('adb tools' + os.pathsep)
    assert not (tmp_path / 'receipt with spaces.json').exists()


def managed_command(bundle, *args, shell=POWERSHELL):
    return subprocess.run([
        shell, '-NoProfile', '-NonInteractive', '-File',
        str(ROOT / 'scripts/windows/run-alas-local-scheduler.ps1'),
        '-BundleDirectory', str(bundle), *args,
    ], capture_output=True, text=True, encoding='utf-8', timeout=30)


@pytest.fixture
def managed(tmp_path):
    bundle = tmp_path / 'retained bundle'
    (bundle / 'config').mkdir(parents=True)
    (bundle / 'manifest.json').write_text(json.dumps({
        'python': 'not-invoked', 'alas_root': str(bundle), 'scheduler_managed': True,
        'runtime_config': 'runtime-config.json', 'scheduler_config': 'regular',
        'scheduler_seed': 'obsolete', 'scheduler_stop_local': '22:30',
        'observer': {'revision': 'retained'},
    }), encoding='utf-8')
    (bundle / 'config' / 'regular.json').write_text(json.dumps({
        'Main': {'Scheduler': {'Enable': False}},
        'Research': {'Scheduler': {'Enable': True, 'NextRun': '2026-12-18 01:32:21'}},
    }), encoding='utf-8')
    return bundle


@pytest.mark.parametrize('mode, verify', [
    (['-MaxTasks', '1'], False), (['-MaxTasks', '2'], True), (['-Continuous'], False)
])
def test_en_profile_only_for_explicit_managed_bundle(managed, mode, verify):
    base = managed_command(managed, '-Plan', *mode)
    assert base.returncode == 0
    assert '--en-restart-profile' not in json.loads(base.stdout)['arguments']
    manifest = managed / 'manifest.json'
    data = json.loads(manifest.read_text('utf-8'))
    data['scheduler_en_restart_profile'] = 'en.json'
    manifest.write_text(json.dumps(data), encoding='utf-8')
    plan = managed_command(managed, '-Plan', *mode)
    assert plan.returncode == 0
    args = json.loads(plan.stdout)['arguments']
    assert args[args.index('--en-restart-profile') + 1] == str(managed / 'en.json')
    assert ('--verify-en-restart' in args) == verify
    assert '--restart-before-loop' in args
    assert ('if-missing' in args) == ('-Continuous' in mode)
    assert '--budget' not in args


def test_managed_plan_separates_qualification_limits(managed):
    manifest = managed / 'manifest.json'
    data = json.loads(manifest.read_text('utf-8'))
    limits = {'meowfficer_cycles': 1, 'hazard_battle_starts': 2, 'min_farming_ap': 90,
              'beacon_battles': 2, 'daily_purchases': ['opsi_voucher', 'opsi_shop']}
    data['scheduler_opsi_limits'] = limits
    manifest.write_text(json.dumps(data), encoding='utf-8')
    allowances = managed / 'opsi-allowances' / 'regular'
    allowances.mkdir(parents=True)
    from datetime import date
    (allowances / f'{date.today()}-opsi_shop.json').write_text('{}', encoding='utf8')
    (allowances / '1999-01-01-opsi_voucher.json').write_text('{}', encoding='utf8')
    result = managed_command(managed, '-Continuous', '-Plan')
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout.lstrip('\ufeff'))
    args = plan['arguments']
    assert plan['opsi_limits'] is None and '--opsi-limits' not in args
    assert '--native-task-settings' in args and '--budget' not in args
    bounded = managed_command(managed, '-MaxTasks', '1', '-Plan')
    bounded_args = json.loads(bounded.stdout.lstrip('\ufeff'))['arguments']
    assert json.loads(bounded_args[bounded_args.index('--opsi-limits') + 1]) == limits
    assert plan['opsi']['reserved'] == ['opsi_shop']


def test_managed_plan_is_read_only_and_explicit_deadline_wins(managed):
    files = {p: p.read_bytes() for p in managed.rglob('*') if p.is_file()}
    for extra in ([], ['-StopAt', '2031-05-01T15:00:00+08:00']):
        result = managed_command(managed, '-Continuous', '-Plan', *extra)
        assert result.returncode == 0, result.stderr
        plan = json.loads(result.stdout.lstrip('\ufeff'))
        args = plan['arguments']
        assert plan['managed'] and args[args.index('--restart-before-loop') + 1] == 'if-missing'
        assert args[args.index('--runtime-config') + 1] == str(managed / 'runtime-config.json')
        assert args[args.index('--stop-file') + 1] == plan['output'] + '.stop'
        assert plan['schedule'] == [{'task': 'Research', 'next_run': '2026-12-18 01:32:21'}]
        assert plan['stop_at'] == extra[-1] if extra else 'T22:30:00' in plan['stop_at']
    assert files == {p: p.read_bytes() for p in managed.rglob('*') if p.is_file()}


@pytest.mark.parametrize('shell', sorted({p for p in (POWERSHELL, shutil.which('powershell.exe')) if p}))
def test_managed_status_and_stop_use_only_current_receipt(managed, shell):
    status = managed_command(managed, '-Status', shell=shell)
    assert status.returncode == 0, status.stderr
    initial = json.loads(status.stdout.lstrip('\ufeff'))
    assert not initial['running'] and initial['session_state'] == 'idle', status.stderr
    receipt, stop = managed / 'run.json', managed / 'request.stop'
    (managed / 'operator-current.json').write_text(json.dumps({
        'output': str(receipt), 'pid': os.getpid(), 'stop_file': str(stop)
    }), encoding='utf-8')
    receipt.write_text(json.dumps({'terminal': True, 'passed': False,
                                   'tasks': [{'command': 'daily', 'terminal': True, 'return': None}],
                                   'project': {'cleanup_completed': True}}), encoding='utf-8')
    status = json.loads(managed_command(managed, '-Status', shell=shell).stdout.lstrip('\ufeff'))
    assert status['failed_commands'] == ['daily'] and status['passed'] is False
    assert status['project_cleanup_completed']
    assert status['session_state'] == 'finished'
    assert managed_command(managed, '-RequestStop', shell=shell).returncode != 0
    assert not stop.exists()
    receipt.write_text(json.dumps({'terminal': False, 'passed': False, 'tasks': [{'command': 'daily'}]}), encoding='utf-8')
    status = json.loads(managed_command(managed, '-Status', shell=shell).stdout.lstrip('\ufeff'))
    assert status['running'] and status['last_command'] == 'daily'
    assert status['passed'] is None and status['session_state'] == 'running'
    assert managed_command(managed, '-RequestStop', shell=shell).returncode == 0
    assert stop.is_file()
    status = json.loads(managed_command(managed, '-Status', shell=shell).stdout.lstrip('\ufeff'))
    assert status['running'] and status['session_state'] == 'stopping'
    stop.write_text('original request')
    assert managed_command(managed, '-RequestStop', shell=shell).returncode == 0
    assert stop.read_text() == 'original request'


@pytest.mark.parametrize('case,expected', [
    ('owned', 'stopped'), ('attached', 'released'), ('cleanup-error', 'cleanup_unconfirmed'),
    ('no-cleanup', 'cleanup_unconfirmed'), ('reused-pid', 'interrupted'),
    ('mismatch', 'unknown'), ('missing', 'unknown'), ('bad-pid', 'unknown'), ('malformed', 'unknown'),
])
def test_managed_shutdown_distinguishes_released_and_interrupted_runs(managed, case, expected):
    receipt = managed / 'run.json'
    session = managed / 'operator-current.json'
    stop = managed / 'request.stop'
    record = dict(pid=os.getpid(), run_config='regular', stop_file=str(stop), output=str(receipt))
    if case == 'bad-pid':
        record['pid'] = [record['pid']]
    session.write_text(json.dumps(record), encoding='utf8')
    if case == 'reused-pid':
        # Simulate a newer process holding the same PID, without killing any process.
        os.utime(session, (946684800, 946684800))
    data = dict(terminal=case in ('owned', 'attached', 'no-cleanup', 'cleanup-error'), passed=False,
                project={'owned': case != 'attached', 'cleanup_completed': case != 'no-cleanup'},
                stop_file=str(stop), run_config='different' if case == 'mismatch' else 'regular')
    if case == 'cleanup-error':
        data['cleanup_error'] = 'failed to close'
    if case != 'missing':
        receipt.write_text('{' if case == 'malformed' else json.dumps(data), encoding='utf8')
    status = managed_command(managed, '-Status')
    assert status.returncode == 0, status.stderr
    output = json.loads(status.stdout.lstrip('\ufeff'))
    assert output['session_state'] == expected and not output['running']
    assert bool(output['session_error']) == (expected == 'unknown')
    assert managed_command(managed, '-RequestStop').returncode != 0
    assert not stop.exists()


@pytest.mark.parametrize('named, running, expected', [
    ('', 'unrelated', 'False'),
    ('another-project', '', 'True'),
    ('', 'alas-redroid-wsl-localdev', 'True'),
    ('', 'alas-redroid-wsl-api31-extra', 'False'),
    ('', 'read-error', 'refused'),
])
def test_keepalive_cleanup_checks_only_running_containers(named, running, expected):
    # Execute the manager function in isolation. Windows PowerShell 5.1 treats
    # stderr on inspect of a missing historical container as an exception.
    script = (ROOT / 'scripts/windows/manage-redroid-wsl-local-dev.ps1').read_text(encoding='utf8')
    check = script[script.index('function Test-ManagedContainerRunning'):script.index('switch ($Action)')]
    stub = r"""
$ErrorActionPreference = 'Stop'
function wsl.exe {
    if ($args -notcontains 'ps') { throw 'unexpected container operation' }
    $global:LASTEXITCODE = 0
    if ($args -contains '--filter') { return $env:ALAS_TEST_NAMED }
    if ($env:ALAS_TEST_RUNNING -eq 'read-error') { $global:LASTEXITCODE = 1; return }
    return @('unrelated', $env:ALAS_TEST_RUNNING)
}
"""
    result = subprocess.run([
        shutil.which('powershell.exe') or POWERSHELL, '-NoProfile', '-NonInteractive',
        '-Command', stub + check + "\ntry { Test-ManagedContainerRunning } catch { 'refused' }",
    ], capture_output=True, text=True, timeout=20,
        env={**os.environ, 'ALAS_TEST_NAMED': named, 'ALAS_TEST_RUNNING': running})
    assert result.returncode == 0 and result.stdout.strip() == expected, result.stderr


def test_cn_continuous_uses_native_task_settings_but_not_one_shot(managed):
    manifest = managed / "manifest.json"
    data = json.loads(manifest.read_text("utf-8"))
    data.update(scheduler_cn_login_server="test", scheduler_opsi_limits={
        "meowfficer_cycles": 1, "hazard_battle_starts": 2, "min_farming_ap": 90,
        "beacon_battles": 2, "daily_purchases": [],
    })
    manifest.write_text(json.dumps(data), encoding="utf-8")
    for flags, expected in [(("-Continuous",), 1), (("-MaxTasks", "1"), 0)]:
        result = managed_command(managed, *flags, "-Plan")
        assert result.returncode == 0, result.stderr
        plan = json.loads(result.stdout.lstrip("\ufeff"))
        assert not plan["executes_game"]
        assert plan["arguments"].count("--native-task-settings") == expected
