"""The configurable task boundary isolates proven local faults before ALAS exits."""
from copy import deepcopy
from types import ModuleType
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.errors import ActionLeaseError
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.oracle.errors import ObserverTransportError
from alas_headless.recovery_policy import evaluate
from alas_headless.recovery_replay import _decision
from alas_headless.task_isolation import set_enabled
from tests.test_managed_recovery import run_case, original_run
from tests.test_task_isolation import case
from tests.test_operator_console import instance, read


def task_body(error, source='alas_headless.oracle.opsi_globe', wrapped=None):
    """Use the same code for a task and a shared module to check the ownership boundary."""
    mod = ModuleType(source)
    mod.error, mod.wrapped = error, wrapped
    exec('''def probe():
        if wrapped is not None:
            try:
                raise wrapped
            except BaseException as cause:
                raise error from cause
        raise error
    ''', vars(mod))
    return mod.probe


def record(c, selected='Hard'):
    c.config.task.command = selected
    c.record = dict(selected_task=selected, command=selected.lower(), runtime_bound=True,
                    action_units={}, actions=[], native_taps=[])


def invoke(c):
    with c.managed():
        c.record["return"] = original_run()(c.app, c.record["command"])
    c.policy.finish(c.app, c.session, c.record)
    c.record.update(terminal=True, native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome)


@pytest.mark.parametrize('source,error,owner', [
    ('alas_headless.oracle.opsi_globe', SemanticGateClosed('arbitrary detail'), 'oracle'),
    ('alas_headless.adapter.semantic.campaign', ValueError('not a number'), 'adapter'),
    ('module.hard.hard', IndexError('bad index'), 'native'),
])
def test_proven_task_error_is_deferred_and_third_disables_only_that_task(run_case, source, error, owner):
    c = run_case
    c.app.hard = task_body(error, source)
    for attempt in (1, 2, 3):
        record(c)
        invoke(c)
        t = c.record
        assert t['return'] is None and t['native_error']['type'] == type(error).__name__
        assert t['task_outcome']==dict(task='hard', outcome='recovery-deferred')
        assert t['recovery']['boundary']['origin'] == owner
        assert t['recovery_step']['attempts'] == attempt and t['recovery_step']['isolate']
        assert t['recovery_step']['escalation'] == ('isolate' if attempt == 3 else 'defer')
        assert _decision(t) == 'defer-local'
        assert not c.app.stop_event.is_set()
        c.config.task_call.assert_not_called()
    assert c.config.task_delay.call_count == 3
    assert t['failure_isolation']['action'] == 'disabled'
    assert not read(c.bundle.config_path)['Hard']['Scheduler']['Enable']
    record(c, 'Exercise')
    c.app.exercise = Mock()
    invoke(c)
    assert c.record['return'] is True and _decision(c.record) == 'returned'


@pytest.mark.parametrize('source,error', [
    ('module.config.config', KeyError('bad key')),
    ('module.device.connection', RuntimeError('bad connection')),
    ('alas_headless.adapter.runtime_handle', SemanticGateClosed('from shared code')),
    ('alas_headless.oracle.core', SemanticGateClosed('identity')),
    ('alas_headless.oracle.transport', RuntimeError('io')),
    ('alas_headless.adapter.semantic.core', RuntimeError('contract')),
    ('module.research.research', ObserverTransportError('timeout')),
    ('module.research.research', SystemExit(1)),
    ('module.research.research', KeyboardInterrupt()),
    ('module.research.research', OSError('disk full')),
    ('module.research.research', MemoryError()),
    ('module.research.research', AssertionError('invariant')),
    ('module.research.research', ActionLeaseError()),
])
def test_shared_faults_and_control_flow_never_isolate(run_case, source, error):
    c = run_case
    record(c)
    with pytest.raises(type(error)) as caught, c.managed(), semantic_task_scope(c.session, 'hard'):
        c.session.refresh_frame()
        task_body(error, source)()
    assert caught.value is error and c.generation == 11


@pytest.mark.parametrize('unsafe', [
    'off', 'handle-off', 'unbound', 'interrupted', 'uncertain', 'pending', 'resource', 'record-error',
    'missing-action', 'other-task', 'wrapped', 'stop', 'no-baseline', 'same-generation', 'replaced',
])
def test_extra_guard_never_relaxes_the_existing_recovery_refusals(run_case, unsafe):
    c = run_case
    record(c)
    error = SemanticGateClosed('no detail')
    with pytest.raises(SemanticGateClosed) as caught, c.managed(), semantic_task_scope(c.session, 'hard'):
        if unsafe != 'no-baseline':
            c.session.refresh_frame()
        if unsafe == 'off':
            set_enabled(c.config.data, False)
        if unsafe == 'handle-off':
            c.config.Error_HandleError = False
        if unsafe == 'unbound':
            c.record.pop('runtime_bound')
        if unsafe == 'interrupted':
            c.record['operator_interrupted'] = 'operator'
        if unsafe == 'resource':
            c.record['action_units']['research.start'] = 1
        if unsafe == 'uncertain':
            error.input_outcome_uncertain = True
        if unsafe == 'pending':
            c.journal.mkdir()
            (c.journal/'order.pending.json').write_text('{}')
        if unsafe == 'record-error':
            c.record['action_recording_errors'] = ['unclear']
        if unsafe == 'missing-action':
            c.record['native_taps'].append({'returned': True})
        if unsafe == 'other-task':
            c.config.task.command = 'Other'
        if unsafe == 'stop':
            c.app.stop_event.set()
        if unsafe == 'same-generation':
            c.session.adapter.oracle._request = c.backend.request
        if unsafe == 'replaced':
            c.handle.validate_input_process.side_effect = SemanticGateClosed('identity changed')
        task_body(error, wrapped=ObserverTransportError() if unsafe == 'wrapped' else None)()
    assert caught.value is error and c.session.last_task_outcome['outcome']=='raised'
    assert not c.policy.suspended


def test_recorded_boundary_proof_is_required_offline(run_case):
    c = run_case
    record(c)
    c.app.hard = task_body(SemanticGateClosed())
    invoke(c)
    assert _decision(c.record) == 'defer-local'
    for k, v in [('origin', 'shared'), ('isolate', False), ('dispatches', True)]:
        bad = deepcopy(c.record)
        bad['recovery']['boundary'][k] = v
        assert _decision(bad) == 'mismatch'
    for key, val in [('runtime_bound', False), ('native_taps', [{'returned': True}]), ('action_recording_errors', ['x'])]:
        bad = deepcopy(c.record)
        bad[key] = val
        assert _decision(bad) == 'mismatch'
    old = deepcopy(c.record['recovery'])
    del old['boundary']
    assert evaluate(old)=='unclassified'


@pytest.mark.parametrize('change', ['clean', 'covered', 'replaced', 'button', 'blocked', 'missing-pin'])
def test_closed_gate_on_retained_opsi_globe_needs_native_control_identity(run_case, change):
    from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_image
    from tests.test_globe_stronghold_decoration import stronghold, PANEL

    c = run_case
    record(c)
    original, _ = stronghold()
    button = dict(original.buttons['buttons'][0], instance_id=-345)
    if change == 'button':
        button['interactable'] = False
    if change == 'blocked':
        button['raycast_top'] = False
    c.backend.buttons = make_buttons([button, make_button('zone', 'UICamera/WorldUI(Clone)/zone',
                                                          raycast_top=None)])
    c.backend.ui = original.ui
    images = c.backend.ui['images']
    if change == 'covered':
        images.append(make_image('OverlayCamera/Overlay/UIMain/Unknown/cover', 'cover'))
    if change == 'missing-pin':
        images[:] = [v for v in images if v['path'] != PANEL[:-1]]
    c.backend.ui['image_count'] = len(images)
    if change == 'replaced':
        request = c.session.adapter.oracle._request

        def replace(line):
            if line == 'GET /v1/state\n':
                c.backend.buttons['buttons'][0]['instance_id'] -= 1
            return request(line)
        c.session.adapter.oracle._request = replace
    expected = TaskCapabilityUnavailable if change == 'clean' else SemanticGateClosed
    with pytest.raises(expected), c.managed(), semantic_task_scope(c.session, 'hard'):
        c.session.refresh_frame()
        task_body(SemanticGateClosed('zone probe'))()
    evidence = c.record['recovery']
    if change == 'clean':
        assert evaluate(evidence) == 'defer-local'
        first, second = evidence['samples']
        assert first['globe'] == second['globe'] and first['target'] == 'os/globe/map'
        second['globe'] = 'b' * 64
        assert evaluate(evidence) == 'waiting'
        second['globe'] = 1
        assert evaluate(evidence) == 'unsafe-surface'
    else:
        assert not evaluate(evidence).startswith('defer-')


def test_native_script_error_requires_the_registered_type(run_case):
    from alas_headless.adapter.managed_recovery import managed_recovery
    from tests.test_managed_recovery import GamePageUnknownError

    class ScriptError(Exception):
        pass

    c = run_case
    record(c)
    c.app.hard = task_body(ScriptError('task script'), 'module.hard.hard')
    with managed_recovery(c.app, c.session, c.runtime, c.record, c.journal, c.logger,
                          GamePageUnknownError, script_error=ScriptError):
        assert original_run()(c.app, 'hard') is None
    assert c.record['recovery']['boundary']['origin'] == 'native'
    c.config.task_delay.assert_called_once_with(success=False)
    with pytest.raises(ScriptError), c.managed(), semantic_task_scope(c.session, 'hard'):
        c.session.refresh_frame()
        c.app.hard()


@pytest.mark.parametrize("wrapped", [False, True])
def test_complete_pre_dispatch_refusal_survives_native_ledger(run_case, wrapped):
    """A refunded reservation is local only if its original cause was also local."""
    c = run_case
    record(c)
    err = SemanticGateClosed("task declined before input")
    origin = ObserverTransportError("not local") if wrapped else None
    refused = task_body(err, wrapped=origin)
    adapter = c.session.open()

    def hard():
        adapter._dispatch_mutation("research.start", refused)

    with adapter._action_ledger.native_task() as ledger:
        c.record["action_units"] = ledger
        if wrapped:
            with pytest.raises(SemanticGateClosed) as caught, c.managed(), semantic_task_scope(c.session, "hard"):
                c.session.refresh_frame()
                hard()
            assert caught.value is err and err.__cause__ is origin
        else:
            c.app.hard = hard
            invoke(c)
            assert _decision(c.record) == "defer-local"
        assert ledger == {"research.start": 0}
    assert not c.app.stop_event.is_set()


@pytest.mark.parametrize("source, label", [
    ("module.hard.hard", "任务脚本"), ("alas_headless.oracle.combat", "游戏状态校验"),
    ("alas_headless.adapter.semantic.meta", "任务适配")])
def test_public_labels_reflect_reviewed_faults_without_exporting_exception_text(run_case, source, label):
    from alas_headless.recovery_policy import task_fault_detail
    from alas_headless.recovery_replay import _web_event

    c = run_case
    c.app.hard = task_body(KeyError("PRIVATE_RAW_DATA"), source)
    for attempt in (1, 2, 3):
        record(c)
        invoke(c)
        task = c.record
        action = (task.get("failure_isolation") or {}).get("action")
        event = {"decision": _decision(task)}
        _web_event(task, event, {"Hard": "困难"}, action)
        assert event["decision"] == "defer-local"
        assert label in event["detail"] and "KeyError" in event["detail"]
        assert f"连续失败 {attempt} 次" in event["detail"]
        assert ("延后" in event["detail"]) is (attempt < 3)
        assert "PRIVATE" not in str(event)
    assert event["action"] == "disabled"
    task["recovery"]["cause"] = "PRIVATE_RAW_DATA"
    assert task_fault_detail(task) == ""
    assert _decision(task) == 'mismatch'


@pytest.mark.parametrize("sequence", [
    ("stuck", "guard", "missing"), ("missing", "stuck", "guard"), ("guard", "missing", "stuck"),
    ("stuck", "guard", "stuck"), ("guard", "stuck", "guard"),
])
def test_local_failures_share_one_streak_without_double_counting_native_attempts(run_case, sequence):
    c = run_case
    from tests.test_task_isolation import outcome
    for n, kind in enumerate(sequence, 1):
        if kind == "stuck":
            returned, t = outcome(c)
            if returned is False:
                c.app.failure_record["Hard"] = c.app.failure_record.get("Hard", 0) + 1
        elif kind == "guard":
            record(c)
            c.app.hard = task_body(SemanticGateClosed("bad selection"))
            invoke(c)
            t = c.record
            assert t["recovery_step"]["attempts"] == n and _decision(t) == "defer-local"
        else:
            _, t = outcome(c, value=None, reason="AlasSemanticUnmapped", kind="capability-unavailable")
        if n < 3:
            assert "failure_isolation" not in t
    assert t["failure_isolation"]["attempts"] == 3
    assert t["failure_isolation"]["action"] == "disabled"
    assert not c.app.stop_event.is_set()
    assert "Hard" not in c.app.failure_record and c.policy.suspended == {"Hard"}


@pytest.mark.parametrize("break_kind", ["success", "unavailable", "shared"])
def test_neutral_or_shared_events_do_not_become_part_of_a_task_streak(run_case, break_kind):
    from tests.test_task_isolation import outcome

    c = run_case
    c.app.hard = task_body(SemanticGateClosed("local"))
    for _ in range(2):
        record(c)
        invoke(c)
    if break_kind == "success":
        outcome(c, value=True, reason=None, kind="returned")
    elif break_kind == "shared":
        outcome(c, reason="GameNotRunningError")
        c.app.failure_record["Hard"] = 1
    else:
        outcome(c, value=None, reason="AlasSemanticActionDeferred", kind="action-deferred")
    record(c)
    invoke(c)
    assert c.record["recovery_step"]["attempts"] == 1
    assert not c.policy.suspended and not c.app.stop_event.is_set()
