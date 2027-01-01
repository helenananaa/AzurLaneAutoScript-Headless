"""A pinned EN server needs a fresh login even when the old home shows network loss."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module


@pytest.mark.parametrize('case', ['stable', 'count', 'remount', 'covered', 'extra', 'stale'])
def test_en_exercise_list_rechecks_server_without_challenging(monkeypatch, case):
    from tests.test_game_tips_loading_presence import host
    from tests.test_en_tech_pack_information import verify_startup
    from alas_headless.adapter.en_restart import COMPONENT, PACKAGE

    def frame(generation, changed=False):
        backend, reader, _ = host(fixture='exercise-retained-r185.json')
        reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
        backend.foreground = COMPONENT
        for doc in (backend.buttons, backend.ui, backend.snapshot):
            doc.update(package=PACKAGE, generation=generation)
        if changed:
            for b in backend.buttons['buttons']:
                if b['name'] == 'rivaltpl_1':
                    if case == 'remount':
                        b['instance_id'] -= 100
                    if case == 'covered':
                        b['raycast_top'] = False
            if case == 'extra':
                backend.buttons['buttons'].append(make_button('unknown', 'Foreign/unknown'))
                backend.buttons['button_count'] += 1
            if case == 'count':
                for t in backend.ui['texts']:
                    if t['path'].endswith('/season_info/count'):
                        t['text'] = '9/10'
        return backend, reader

    b, first = frame(18)
    c, second = frame(18 if case == 'stale' else 19, True)
    if case == 'stable':
        result = verify_startup(monkeypatch, first, second)
        assert result['mode'] == 'restart' and result['inherited'] == 'exercise-overview'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            verify_startup(monkeypatch, first, second)
    assert not b.taps and not c.taps


@pytest.mark.parametrize('case', [
    'ConnectionReset', 'NetworkDown', 'HostNotFound', 'unknown', 'wrong-title', 'buy',
    'no-home', 'missing-choice', 'extra-choice', 'duplicate', 'covered', 'truncated',
    'split', 'foreign', 'replaced', 'stale', 'background',
])
def test_pinned_en_reconnect_never_dispatches_or_proves_server(monkeypatch, case):
    package = 'com.YoStarEN.AzurLane'
    home = 'UICamera/Canvas/UIOrigin/NewMainMellowTheme(Clone)/frame/right/1/'
    modal = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    buttons = [make_button('battle', home + 'battle', raycast_top=False)]
    if case != 'no-home':
        buttons.append(make_button('formation', home + 'formation', raycast_top=False))
    for index in (1, 2, 3):
        if index == 2 and case == 'missing-choice' or index == 3 and case != 'extra-choice':
            continue
        name = f'custom_button_{index}(Clone)'
        buttons.append(make_button(name, modal + 'button_container/' + name,
                                   raycast_top=case != 'covered'))
    if case == 'duplicate':
        buttons.append(dict(buttons[-1]))
    b = FakeBackend(buttons)
    code = case if case in ('NetworkDown', 'HostNotFound', 'unknown') else 'ConnectionReset'
    message = 'Purchase?' if case == 'wrong-title' else f'Network connection failed. Reconnect now?\n[{code}]'
    b.ui = make_ui([
        make_text(message, modal + 'msg_panel/content'),
        make_text('Purchase' if case == 'buy' else 'Confirm', modal + 'button_container/custom_button_1(Clone)/pic'),
        make_text('Cancel', modal + 'button_container/custom_button_2(Clone)/pic'),
    ])
    runtime = NS(package=package, component=package + '/com.manjuu.azurlane.MainActivity')
    b.foreground = runtime.component
    for obj in (b.snapshot, b.buttons, b.ui):
        obj['package'] = package
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=package, component=runtime.component)
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for obj in (b.snapshot, b.buttons, b.ui):
            obj['generation'] += 1
        s, ui = reader.read_state(), reader.read_ui_state()
        if s.generation > 11:
            if case == 'stale':
                s = replace(s, generation=9, snapshot={**s.snapshot, 'generation': 9})
            if case == 'foreign':
                s = replace(s, snapshot={**s.snapshot, 'package': 'other'})
            if case == 'replaced':
                s = replace(s, snapshot={**s.snapshot, 'pid': handle.pid + 1})
            if case == 'split':
                ui = replace(ui, generation=s.generation + 1)
            if case == 'truncated':
                ui = replace(ui, image_truncated=True)
            if case == 'background':
                handle.foreground_component = lambda: 'other'
        return reader, s, ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=Mock(side_effect=frame))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case in ('ConnectionReset', 'NetworkDown', 'HostNotFound'):
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'verify-selected-server'
        assert result['inherited'] == 'network-reconnect'
        assert result['generations'] == [11, 12] and bridge.frame.call_count == 2
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and not b.swipes and profile.verified_pid is None


@pytest.mark.parametrize('case', ['valid', 'foreign', 'split', 'truncated', 'covered', 'different-tab'])
def test_inherited_return_summary_is_restarted_without_assuming_a_selected_server(monkeypatch, case):
    from tests.test_login_return_info import context

    package = 'com.YoStarEN.AzurLane'
    runtime = NS(package=package, component=package + '/com.manjuu.azurlane.MainActivity')
    b, reader, _ = context(raycast=case != 'covered')
    if case == 'foreign':
        b.buttons['buttons'].append(make_button('unknown', 'Foreign/unknown'))
        b.buttons['button_count'] += 1
    if case == 'different-tab':
        b.buttons['buttons'][1]['path'] = b.buttons['buttons'][1]['path'].replace('RefluxSummaryUI', 'Other')
    b.ui['image_truncated'] = case == 'truncated'
    b.foreground = runtime.component
    for data in (b.snapshot, b.buttons, b.ui):
        data['package'] = package
    reader.fingerprint = replace(reader.fingerprint, package=package, component=runtime.component)
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(module.time, 'monotonic', Mock(side_effect=[1, 15]))

    def frame():
        for obj in (b.snapshot, b.buttons, b.ui):
            obj['generation'] += 1
        s, ui = reader.read_state(), reader.read_ui_state()
        return reader, s, replace(ui, generation=s.generation + 1) if case == 'split' else ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=Mock(side_effect=frame))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'valid':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-login-return-summary'
        assert '回归手册' in module.startup_restart_reason(result['reason'])
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and not b.swipes and profile.verified_pid is None


@pytest.mark.parametrize('case', [
    'valid', 'pinned', 'foreign', 'wrong-tab', 'changed-pid', 'hidden', 'covered', 'duplicate', 'split', 'truncated',
])
def test_cn_return_summary_attach_requires_current_client_and_complete_page(monkeypatch, case):
    from tests.test_login_return_info import context

    b, reader, _ = context(raycast=case != 'covered', duplicates=case == 'duplicate')
    runtime = NS(package=b.snapshot['package'], component=b.foreground)
    if case == 'foreign':
        b.buttons['buttons'].append(make_button('unknown', 'Foreign/unknown'))
        b.buttons['button_count'] += 1
    if case == 'wrong-tab':
        b.buttons['buttons'][1]['path'] = b.buttons['buttons'][1]['path'].replace('RefluxSummaryUI', 'Other')
    if case == 'hidden':
        b.buttons['buttons'][1]['active_in_hierarchy'] = False
    b.ui['toggle_truncated'] = case == 'truncated'
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid + (case == 'changed-pid'))
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(module.time, 'monotonic', Mock(side_effect=[1, 15]))
    original = reader.read_state

    def sample():
        for obj in (b.snapshot, b.buttons, b.ui):
            obj['generation'] += 1
        if case == 'split':
            b.ui['generation'] += 1
        return original()

    monkeypatch.setattr(reader, 'read_state', sample)
    if case in ('valid', 'pinned'):
        result = module.verify_running_client(runtime, session, handle.pid,
                                              cn_server='test' if case == 'pinned' else None)
        assert result['pages'] == ['return-summary']
        assert result['mode'] == ('restart' if case == 'pinned' else 'attach')
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid)
    assert not b.taps and not b.swipes


def test_new_startup_reason_cannot_break_logging_of_a_verified_restart():
    assert module.startup_restart_reason('untranslated') == '启动检查要求重新登录'


@pytest.mark.parametrize('case', ['ready', 'selector', 'stale', 'foreign', 'blocked', 'hidden', 'truncated', 'split'])
def test_selected_server_can_restart_from_a_proven_shipyard_without_inheriting_input(monkeypatch, case):
    runtime = NS(package='com.YoStarEN.AzurLane', component='en/main')
    handle = NS(pid=731, foreground_component=lambda: runtime.component)
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(module.time, 'monotonic', Mock(side_effect=[0, 14]))
    reader = NS(shipyard_page_visible=lambda: case != 'foreign', click=Mock(),
                shipyard_series_choices_visible=lambda: case == 'selector',
                enabled=lambda _: case != 'hidden', _blocking_rules=lambda *_: case == 'blocked',
                shipyard_selected_state=lambda: NS(generation=12 - int(case == 'stale')))
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))

    def frame(n):
        state = NS(generation=n, snapshot=dict(package=runtime.package, pid=handle.pid, generation=n),
                   buttons=[NS(active_in_hierarchy=True, path='UICamera/Canvas/UIMain/ShipBluePrintUI(Clone)/main')])
        ui = NS(generation=n + int(case == 'split'), skipped_count=0, image_truncated=False,
                snapshot=dict(text_truncated=False, toggle_truncated=case == 'truncated'))
        return reader, state, ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=Mock(side_effect=[frame(11), frame(12)]))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'ready':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-shipyard'
        assert '开发船坞' in module.startup_restart_reason(result['reason'])
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    reader.click.assert_not_called()
    assert profile.verified_pid is None


@pytest.mark.parametrize('case', ['complete', 'pending', 'covered', 'mixed', 'missing-back', 'truncated'])
def test_restarting_from_meta_summary_requires_complete_matching_counts(monkeypatch, case):
    runtime = NS(package='com.YoStarEN.AzurLane', component='en/main')
    handle = NS(pid=731, foreground_component=lambda: runtime.component)
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(module.time, 'monotonic', Mock(side_effect=[0, 14]))
    reader = NS(meta_character_sync_page_visible=lambda: True, click=Mock(),
        enabled=lambda key: key == 'meta/character/back' and case != 'missing-back',
        award_info_page_visible=lambda: case == 'covered',
        meta_character_sync_rewards=lambda: (6885, 16, 15 if case == 'pending' else 16))
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))

    def frame(n):
        state = NS(generation=n, snapshot=dict(package=runtime.package, pid=handle.pid, generation=n),
                   buttons=[NS(active_in_hierarchy=True,
                      path='OverlayCamera/Overlay/UIMain/MetaCharacterSynUI(Clone)/TaskPanel/BtnGetMore')])
        ui = NS(generation=n + int(case == 'mixed'), skipped_count=0,
                image_truncated=case == 'truncated', snapshot={'text_truncated': False})
        return reader, state, ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=Mock(side_effect=[frame(11), frame(12)]))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'complete':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and '同步' in module.startup_restart_reason(result['reason'])
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    reader.click.assert_not_called()
    assert profile.verified_pid is None


@pytest.mark.parametrize('case', ['ready', 'cancel', 'stale', 'background', 'pid', 'timeout'])
def test_mumu_startup_only_extends_advancing_readonly_loading(case, monkeypatch):
    package = 'com.YoStarEN.AzurLane'
    runtime = NS(package=package, component=package + '/com.manjuu.azurlane.MainActivity',
                 desktop_machine={'kind': 'mumu'})
    handle = NS(pid=1234, foreground_component=Mock(return_value=runtime.component))
    reader = Mock()
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    clock = iter([0, 13, 17, 151])
    monkeypatch.setattr(module, 'time', NS(sleep=lambda _: None, monotonic=lambda: next(clock)))
    monkeypatch.setattr(device, 'current_pid', lambda _: 1235 if case == 'pid' else 1234)
    ticks = []
    def sample():
        n = len(ticks)
        ticks.append(n)
        if case == 'background' and n:
            handle.foreground_component.return_value = 'other'
        gen = 1 if case == 'stale' else n + 1
        buttons = ([NS(active_in_hierarchy=True, path='UI/LoginUI2(Clone)/background')]
                   if n > 1 and case == 'ready' else [])
        return reader, NS(generation=gen, buttons=buttons, snapshot=dict(
            pid=1234, package=package, generation=gen)), None
    profile = NS(native_schedule=True, server='', bridge=NS(pid=1234, frame=sample, verify_environment=lambda: None))
    waiting = []
    def attach():
        return module.verify_running_client(runtime, session, 1234, en_profile=profile,
            waiting=waiting.append, cancelled=lambda: case == 'cancel' and bool(waiting))
    if case in ('ready', 'cancel'):
        assert attach()['mode'] == ('login' if case == 'ready' else 'stopped')
        assert len(waiting) == 1
    else:
        with pytest.raises(RuntimeError):
            attach()
    reader.click.assert_not_called()
