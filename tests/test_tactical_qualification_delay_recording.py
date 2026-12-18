"""Qualification-only tracing must not interrupt native scheduling with dates."""
import ast
import dataclasses
from collections.abc import Mapping
from pathlib import Path
from datetime import datetime
from unittest.mock import Mock
from types import SimpleNamespace
ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'tests/fixtures/tactical-delay-recorder-20261025.py'


def functions(path):
    tree = ast.parse(path.read_text(encoding='utf8'))
    return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}


def test_snapshot_matches_retained_hooks_when_available():
    # The private runners are ignored by Git. Compare their definitions locally
    # without importing a live runner or putting its directory on sys.path.
    retained = ROOT / 'artifacts/full-feature-live-20261025'
    snapshot = functions(FIXTURE)
    assert set(snapshot) == {'public_value', 'delay_evidence_value', 'observe_native_delay'}
    for source, names in (
        ('protected_handler_capture_r2.py', ['public_value']),
        ('qualify_tactical_complete_native_r2.py', ['delay_evidence_value', 'observe_native_delay']),
    ):
        if (retained / source).is_file():
            original = functions(retained / source)
            for name in names:
                assert ast.dump(snapshot[name]) == ast.dump(original[name])


def hook(fail_save=False):
    nodes = list(functions(FIXTURE).values())
    original=Mock(return_value='native-result')
    ns = dict(
        dataclasses=dataclasses, Mapping=Mapping, datetime=datetime,
        r={'native_task_delay_calls': [], 'recording_errors': []}, original_delay=original,
        app=SimpleNamespace(config=SimpleNamespace(Scheduler_NextRun=datetime(2026, 10, 27, 21, 7, 35))),
        save=Mock(side_effect=RuntimeError('recording failed') if fail_save else None),
    )
    exec(compile(ast.Module(body=nodes,type_ignores=[]),'<local-tactical-tracer>','exec'),ns)
    ns['encode'] = ns['public_value']
    return ns,original


def test_datetime_target_recording_preserves_original_native_argument():
    ns,original=hook()
    target=[datetime(2026,10,27,21,7,35),datetime(2026,10,28,0,13,39)]
    assert ns['observe_native_delay'](target=target)=='native-result'
    original.assert_called_once_with(target=target)
    assert original.call_args.kwargs['target'] is target
    assert ns['r']['native_task_delay_calls'][0]['kwargs']['target'][0]=='2026-10-27T21:07:35'


def test_recording_failure_does_not_prevent_or_repeat_native_task_delay():
    ns,original=hook(True)
    assert ns['observe_native_delay'](server_update=True)=='native-result'
    original.assert_called_once_with(server_update=True)
    assert ns['r']['recording_errors']
