"""Resume only a verified idle archive, without resolving a fictional global zone."""

from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter import task_lifecycle
from alas_headless.adapter.en_restart import PACKAGE, COMPONENT
from alas_headless.adapter.semantic import session_opsi
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_alas_config_branch_compatibility import method


def room(case='ok', generation=10):
    stage = 'OverlayCamera/Overlay/UIMain/top/adapt/'
    path = stage + 'right_stage/btn_list/dock/exit_button'
    target = make_button('exit_button', path, raycast_top=False if case == 'covered' else None)
    if case != 'unknown':
        target['instance_id'] = -32 if case == 'other' else -31
    buttons = [make_button('back_button', stage + 'top_stage/back_button', raycast_top=None), target]
    if case == 'duplicate':
        buttons.append(dict(target))
    if case == 'dialog':
        buttons.append(make_button('bg', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/bg'))
    texts = [make_text('Other' if case == 'normal' else 'File Zones', stage + 'top_stage/title/name')]
    if case == 'mixed':
        texts.append(dict(texts[0]))
    images = [make_image('UICamera/Canvas/UIMain/WorldUI(Clone)/main/bg',
                         'world_map_chongdong' if case != 'globe' else 'other')]
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    for part in b.snapshot, b.buttons, b.ui:
        part.update(package=PACKAGE, generation=generation)
    if case == 'split':
        b.ui['generation'] += 1
    b.foreground = COMPONENT
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    o.operation_siren_auto_search_state = lambda: 'on' if case == 'searching' else 'off'
    o.operation_siren_local_map_visible = lambda: True
    return b, o


@pytest.mark.parametrize('case', ['ok', 'normal', 'globe', 'mixed', 'duplicate', 'unknown', 'covered',
                                  'dialog', 'split', 'searching'])
def test_file_room_identity(case):
    b, o = room(case)
    if case == 'normal':
        assert o.retained_archive_room() is None
    elif case == 'ok':
        generation, owner = o.retained_archive_room()
        assert generation == 10 and owner[-1] == -31
    else:
        with pytest.raises(SemanticGateClosed):
            o.retained_archive_room()
    assert not b.taps


@pytest.mark.parametrize('case', ['ok', 'stale', 'different', 'retarget', 'expired', 'input', 'task', 'pending'])
def test_inherited_archive_needs_stable_owner_and_a_newer_return(monkeypatch, case):
    _, first = room()
    _, second = room('other' if case == 'different' else 'ok', 10 if case == 'stale' else 11)
    b, third = room('other' if case == 'retarget' else 'ok', 12)
    _, live = room('dialog' if case == 'pending' else 'normal', 15)
    if case != 'pending':
        live._matches = lambda state, key: ()
        live.operation_siren_state = lambda: NS(zone_name='NA Ocean SW Sector B')
    a = AlasSemanticAdapter(live, package_gate=lambda: None, frame_observation_oracle=lambda: live if b.taps else third,
                            input_frame_refresher=lambda: None)
    frames = iter((first, second, second, second, second))
    session = NS(package=PACKAGE, open=lambda: a, _opsi_exchange_frame=lambda: next(frames))
    monkeypatch.setattr(session_opsi.time, 'sleep', lambda _: None)
    monkeypatch.setattr(session_opsi, 'current_semantic_task', lambda: 'opsi_archive')
    monkeypatch.setattr(task_lifecycle, 'current_semantic_task',
                        lambda: 'opsi_daily' if case == 'task' else 'opsi_archive')
    probe = session_opsi.SessionOpsiPorts.operation_siren_retained_archive
    if case in ('stale', 'different'):
        with pytest.raises(SemanticGateClosed):
            probe(session)
        assert a._archive_exit_intent is None
    else:
        assert probe(session)
        task, proof, count, end = a._archive_exit_intent
        a._archive_exit_intent = task, proof, count + int(case == 'input'), 0 if case == 'expired' else end
        if case == 'ok':
            assert a._click_archive_exit().semantic_id == 'os/map/exit'
        else:
            with pytest.raises(SemanticGateClosed):
                a._click_archive_exit()
        assert a._archive_exit_intent is None
    assert len(b.taps) == int(case in ('ok', 'pending'))


@pytest.mark.parametrize('case', ['retained', 'normal', 'legacy'])
def test_native_startup_waits_for_zone_init_before_probing_archive(case):
    class NextStep(Exception):
        pass

    fn = method('module/os/map.py', 'OSMap', 'os_init', EXCHANGE_CHECK='EXCHANGE_CHECK',
                ORDER_CHECK='ORDER_CHECK')
    no = lambda *args: False
    oracle = NS(daily_battle_result_visible=no, operation_siren_mission_list_visible=no,
                operation_siren_mission_overview_visible=no)
    session = NS(open=lambda: NS(oracle=oracle), begin_operation_siren_startup_recovery=Mock(),
                 operation_siren_battle_result_visible=no, operation_siren_reward_visible=no,
                 operation_siren_low_resolve_prompt_visible=no, operation_siren_storage_visible=no, appear=no)
    if case != 'legacy':
        session.operation_siren_retained_archive = Mock(return_value=case == 'retained')
    task = NS(command='OpsiArchive')
    host = NS(device=NS(semantic_adapter=session), config=NS(task=task, override=Mock()),
              is_in_map=lambda: True, map_exit=Mock(), zone_init=Mock(), hp_reset=Mock(side_effect=NextStep))
    with pytest.raises(NextStep):
        fn(host)
    host.map_exit.assert_not_called()
    host.zone_init.assert_called_once()
    if case != 'legacy':
        session.operation_siren_retained_archive.assert_not_called()


@pytest.mark.parametrize('case', ['retained', 'archive', 'ordinary', 'legacy', 'named'])
def test_only_mounted_archive_exits_at_original_globe_fallback(case):
    class UnknownZone(Exception):
        pass

    events = []
    timer = Mock()
    timer.start.return_value = timer
    timer.reached.side_effect = [False, False, True]
    zone_init = method('module/os/map_operation.py', 'OSMapOperation', 'zone_init',
                       Timer=lambda *a, **kw: timer, MapDetectionError=UnknownZone,
                       OS_CHECK='os', EXCHANGE_CHECK='exchange', AUTO_SEARCH_REWARD='reward')
    fallback = method('module/os/map.py', 'OSMap', 'get_current_zone_from_globe')
    session = NS()
    if case != 'legacy':
        def probe():
            events.append('probe')
            return case in ('retained', 'archive')
        session.operation_siren_retained_archive = probe

    def lookup():
        events.append('lookup')
        if case == 'named':
            return 'ordinary'
        raise UnknownZone()

    def leave():
        events.append('native-exit')
        host.zone = 'returned'

    host = NS(device=NS(semantic_adapter=session), wait_os_map_buttons=lambda: events.append('settled'),
              loop=lambda: range(4), handle_map_event=lambda: False, appear_then_click=lambda *a, **kw: False,
              is_in_globe=lambda: False, is_in_map=lambda: True, appear=lambda k, **kw: k == 'os',
              get_current_zone=lookup, get_current_zone_from_globe=lambda: fallback(host),
              map_exit=leave, os_map_goto_globe=lambda **kw: events.append('globe'),
              globe_update=Mock(), get_globe_pinned_zone=lambda: 'from globe',
              zone_config_set=Mock(), os_globe_goto_map=Mock(), zone_init=Mock())
    host.config = NS(task=NS(command='OpsiArchive' if case == 'archive' else 'OpsiDaily'))
    if case == 'archive':
        with pytest.raises(AlasSemanticActionDeferred, match='未重新进入'):
            zone_init(host)
        assert events == ['settled', 'lookup', 'lookup', 'probe', 'native-exit']
        host.globe_update.assert_not_called()
        return
    result = zone_init(host)
    if case == 'named':
        assert result == 'ordinary' and events == ['settled', 'lookup']
    elif case == 'retained':
        assert result == 'returned'
        assert events == ['settled', 'lookup', 'lookup', 'probe', 'native-exit']
        host.globe_update.assert_not_called()
    else:
        assert result == 'from globe'
        assert events[:3] == ['settled', 'lookup', 'lookup']
        assert events[3:] == (['globe'] if case == 'legacy' else ['probe', 'globe'])


@pytest.mark.parametrize('case', ['empty', 'completed', 'battle', 'ordinary', 'daily'])
def test_only_empty_archive_deferred_after_native_exit(case):
    fn = method('module/os/map.py', 'OSMap', 'run_auto_search', inflection=NS(underscore=str.lower))
    command = 'OpsiDaily' if case == 'daily' else 'OpsiArchive'
    session = NS(operation_siren_auto_search_completed_empty=lambda: case != 'completed',
                 operation_siren_retained_archive=lambda: case != 'ordinary')
    drop = NS(add=Mock(), count=0)
    host = NS(device=NS(semantic_adapter=session, image=None),
              config=NS(task=NS(command=command), DropRecord_OpsiRecord=False),
              is_in_special_zone=lambda: True, handle_ash_beacon_attack=Mock(),
              is_in_task_explore=False, os_auto_search_run=lambda _: int(case == 'battle'),
              hp_reset=Mock(), map_exit=Mock(), stat=NS(new=lambda **kw: nullcontext(drop)))
    if case == 'empty':
        with pytest.raises(AlasSemanticActionDeferred):
            fn(host, question=False, rescan=False)
        host.map_exit.assert_called_once()
    else:
        assert fn(host, question=False, rescan=False) == int(case == 'battle')
        host.map_exit.assert_not_called()
