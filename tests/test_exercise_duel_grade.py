"""An EN duel can finish while the native low-HP decision is being processed."""
import ast
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.instances import device
from tests.alas_test_source import patched_alas_root
from tests.semantic_support.observer_fixtures import (FakeBackend, make_button, make_image, make_oracle,
                                                       make_text, make_ui)
from tests.test_exercise_hp_mount_readiness import host
from tests.test_original_scheduler_strategy_copy import module


def grade(case='ready'):
    root = 'UICamera/Canvas/UIMain/CombatUIStandard(Clone)/'
    vs = root + 'DuelDamageRate/'
    panel = 'OverlayCamera/Overlay/UIMain/NewBattleResultEmptyUI(Clone)/'
    name = 'NewBattleResultGradePage(Clone)'
    buttons = [make_button(name, panel + name, raycast_top=case != 'covered'),
               make_button('chatBtn', root + 'chatBtnContainer/chatBtn', raycast_top=None)]
    if case == 'pause':
        buttons.append(make_button('PauseBtn', root + 'PauseBtn', raycast_top=None))
    if case == 'foreign':
        buttons.append(make_button('other', 'OverlayCamera/Overlay/Other/other'))
    if case == 'duplicate':
        buttons.append(dict(buttons[0]))
    images = [make_image(vs + 'VSLabel', 'VS_hp_bar02' if case != 'not-duel' else 'other')]
    for side in ('left', 'right'):
        if case == 'missing' and side == 'left':
            continue
        images.append(make_image(vs + side + 'DamageBar/bar/progress', 'hp_1'))
    text = make_text({'defeat': 'DEFEAT', 'unknown': 'Loading'}.get(case, 'VICTORY'), panel + 'Effect/bg03/Text')
    b = FakeBackend(buttons)
    b.ui = make_ui([text], images=images)
    b.foreground = COMPONENT
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = PACKAGE
    b.ui['text_truncated'] = case == 'truncated'
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, o


@pytest.mark.parametrize('case', ['ready', 'defeat', 'pause', 'not-duel', 'covered', 'duplicate',
                                  'foreign', 'missing', 'unknown', 'truncated', 'pid', 'stale', 'split'])
def test_relogin_only_from_completed_duel_not_active_combat(monkeypatch, case):
    b, o = grade(case)
    pid = b.snapshot['pid']
    handle = NS(pid=pid, foreground_component=lambda: COMPONENT)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    runtime = NS(component=COMPONENT, package=PACKAGE)
    monkeypatch.setattr(device, 'current_pid', lambda _: pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    def frame():
        for p in (b.snapshot, b.buttons, b.ui):
            p['generation'] += 1
        state, ui = o.read_state(), o.read_ui_state()
        if state.generation > 11:
            if case == 'pid':
                state = replace(state, snapshot={**state.snapshot, 'pid': pid+1})
            elif case == 'stale':
                state = replace(state, generation=7, snapshot={**state.snapshot, 'generation': 7})
            elif case == 'split':
                ui = replace(ui, generation=ui.generation+1)
        return o, state, ui
    bridge = NS(pid=pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case in ('ready', 'defeat'):
        result = module.verify_running_client(runtime, session, pid, en_profile=profile)
        assert result['inherited'] == 'exercise-result' and result['mode'] == 'restart'
        assert result['generations'] == [11, 12]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, pid, en_profile=profile)
    assert not b.taps and profile.verified_pid is None


def test_lost_pause_after_hp_returns_to_original_result_loop(monkeypatch):
    b, o, _ = host()
    result, _ = grade()
    hp = o.exercise_duel_hp

    def transition():
        values = hp()
        generation = b.snapshot['generation'] + 1
        for source, dest in ((b.snapshot, result.snapshot), (b.buttons, result.buttons), (b.ui, result.ui)):
            for k in ('driver_revision', 'package', 'pid'):
                dest[k] = source[k]
            dest['generation'] = generation
        b.snapshot, b.buttons, b.ui = result.snapshot, result.buttons, result.ui
        return values

    monkeypatch.setattr(o, 'exercise_duel_hp', transition)
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: NS(oracle=o)
    session.complete_exercise_battle_result = Mock()
    path = patched_alas_root() / 'module/exercise/combat.py'
    node = next(n for n in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig')))
                if isinstance(n, ast.FunctionDef) and n.name == '_combat_execute')
    scope = dict(logger=Mock(), Timer=Mock(), BATTLE_STATUS_S='success', BATTLE_STATUS_D='failed',
                 BATTLE_PREPARATION='preparation', CLICK_SAFE_AREA='legacy')
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), scope)
    native = NS(config=NS(Exercise_LowHpConfirmWait=0), _at_low_hp=Mock(return_value=True),
                _in_exercise=Mock(side_effect=[False, False, True]), device=Mock(semantic_adapter=session),
                is_combat_executing=Mock(side_effect=[True, False]),
                appear=lambda key, **kw: key == 'success' and o.daily_battle_result_visible())
    assert scope['_combat_execute'](native)
    session.complete_exercise_battle_result.assert_called_once_with()
    native.device.click.assert_not_called()
    assert not b.taps and not result.taps


@pytest.mark.parametrize('case', ['ready', 'defeat', 'stale', 'split', 'pause', 'not-duel',
                                  'covered', 'duplicate', 'foreign', 'unknown', 'extra-dispatch'])
@pytest.mark.parametrize('region', ['cn', 'en'])
def test_grade_after_dispatched_pause_never_sends_leave(case, region, monkeypatch):
    b, o, _ = host()
    result, _ = grade(case)
    if region == 'en':
        b.foreground = COMPONENT
        for part in (b.snapshot, b.buttons, b.ui):
            part['package'] = PACKAGE
        o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    generation = b.snapshot['generation']

    def finish(x, y):
        b.tap(x, y)
        for src, dst in ((b.snapshot, result.snapshot), (b.buttons, result.buttons), (b.ui, result.ui)):
            for k in ('driver_revision', 'package', 'pid'):
                dst[k] = src[k]
            dst['generation'] = generation + int(case != 'stale')
        if case == 'split':
            result.ui['generation'] += 1
        if case == 'extra-dispatch':
            o._mark_input_dispatched()
        b.snapshot, b.buttons, b.ui = result.snapshot, result.buttons, result.ui

    monkeypatch.setattr(o, '_tap_backend', finish)
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time',
                        NS(monotonic=Mock(side_effect=[0, 1, 11]), sleep=Mock()))
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    report = Mock()
    session.open = lambda: NS(oracle=o, _record_direct_action=report)
    if case in ('ready', 'defeat'):
        assert session.exercise_quit_low_hp() == ()
        assert o.daily_battle_result_visible()
    else:
        with pytest.raises(SemanticGateClosed, match='pause menu did not appear'):
            session.exercise_quit_low_hp()
    report.assert_called_once()
    command, receipt = report.call_args.args
    assert command == 'exercise' and receipt.semantic_id == 'exercise/combat/pause'
    assert receipt.generation == generation and len(b.taps) == 1


def test_prepared_result_frame_never_pauses_the_previous_live_projection():
    b, o = grade()
    live = Mock(input_dispatch_count=0)
    live._matches.return_value = []
    live.daily_battle_result_visible.return_value = True
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: NS(oracle=live, _fresh_input_oracle=lambda: o)
    assert session.exercise_quit_low_hp() == ()
    assert not b.taps
    live.click_exercise_combat_pause.assert_not_called()
    live.click_exercise_combat_leave.assert_not_called()
