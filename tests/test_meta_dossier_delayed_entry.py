"""Dossier entry remains one navigation action across delayed UI publication."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.dossier_resume import installed_dossier_resume
from alas_headless.adapter.task_lifecycle import _current_task
from tests.semantic_support.observer_fixtures import make_image, make_oracle, make_button, make_buttons
from tests.test_alas_config_branch_compatibility import method
from tests.test_meta_dossier_sync import backend, ROOT
from tests.test_meta_dossier_sync_arrival import arrival


def advance(b, to):
    for packet in b.ui, b.buttons, b.snapshot:
        packet['generation'] = to


def source():
    b = backend()
    a = AlasSemanticAdapter(make_oracle(b), package_gate=lambda: None)
    a.begin_meta_beacon()
    b.on_tap = lambda: advance(b, 11)
    return b, a


def add_reward(b):
    path = ROOT.replace('ArchivesWorldBossEmptyUI', 'ArchivesWorldBossListUI') + 'main/award/get_all'
    reward = make_button('get_all', path, raycast_top=None)
    b.buttons = make_buttons([*b.buttons['buttons'], reward], generation=b.snapshot['generation'])
    b.ui['images'].append(make_image(path, 'get_all', bounds=dict(reward['adb_bounds'])))
    b.ui['image_count'] += 1


def test_installed_enter_on_delayed_frame_sends_one_input(monkeypatch):
    b, a = source()
    actions = []
    calls = []
    def next_frame():
        calls.append(1)
        assert len(calls) < 5
    def click(resource):
        actions.append(a.click(resource))
    host = NS(device=NS(screenshot=next_frame, click=click),
              appear=lambda button, **kwargs: a.appear(button))
    native = method('module/meta_reward/meta_reward.py', 'DossierReward', 'meta_reward_enter',
                    **{key: NS(name=key) for key in (
                        'DOSSIER_LIST', 'DOSSIER_REWARD_ENTER', 'DOSSIER_REWARD_CHECK')})
    monkeypatch.setattr('alas_headless.adapter.semantic.meta.time',
                        NS(monotonic=lambda: 3, sleep=lambda _: arrival(b, generation=13)))
    native(host)
    assert len(actions) == 2 and actions[0] is actions[1]
    assert len(b.taps) == 1 and a.oracle.meta_dossier_progress() == (53590, 70000)


@pytest.mark.parametrize('case', ['timeout', 'foreign', 'changed', 'cover', 'intervening', 'other-total', 'other-score'])
def test_accepted_entry_stops_on_drift_instead_of_a_second_tap(monkeypatch, case):
    b, a = source()
    now = [10]
    monkeypatch.setattr('alas_headless.adapter.semantic.meta.time',
                        NS(monotonic=lambda: now[0], sleep=lambda _: now.__setitem__(0, now[0]+3)))
    a.click('DOSSIER_REWARD_ENTER')
    if case == 'changed':
        b.ui['texts'][-1]['text'] = '2/70000'
    elif case == 'foreign':
        b.foreground = 'other/.Activity'
    elif case == 'intervening':
        a._meta_sync_expected = ((53590, 70000), 0, 22)
    elif case == 'cover':
        path = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'
        b.buttons = make_buttons([*b.buttons['buttons'], make_button('custom_button_1(Clone)', path)], generation=11)
    elif case.startswith('other-'):
        arrival(b)
        if case == 'other-total':
            b.ui['texts'][1]['text'] = '同步值(53590/80000)'
        else:
            b.ui['texts'][0]['text'] = '60000'
            b.ui['texts'][1]['text'] = '同步值(60000/70000)'
    with pytest.raises(SemanticGateClosed):
        a.click('DOSSIER_REWARD_ENTER')
    assert len(b.taps) == 1


@pytest.mark.parametrize('case', ['claim', 'ack', 'changed', 'stale'])
def test_reward_binding_covers_both_first_and_delayed_arrival(case):
    b, a = source()
    a.click('DOSSIER_REWARD_ENTER')
    arrival(b)
    add_reward(b)
    if case == 'ack':
        a.click('DOSSIER_REWARD_ENTER')
    if case == 'changed':
        b.ui['texts'][1]['text'] = '同步值(53590/80000)'
    if case == 'stale':
        a._meta_sync_expected = ((53590, 70000), a.oracle.input_dispatch_count, 0)
    def received():
        advance(b, 12)
        b.ui['images'][0].update(active_in_hierarchy=False, active_and_enabled=False)
        b.ui['images'][0]['flags'] &= ~3
    b.on_tap = received
    if case in ('claim', 'ack'):
        assert a.click('DOSSIER_REWARD_RECEIVE').semantic_id == 'meta/dossier/sync/rewards'
        with pytest.raises(SemanticGateClosed):
            a.click('DOSSIER_REWARD_RECEIVE')
        assert len(b.taps) == 2
    else:
        with pytest.raises(SemanticGateClosed):
            a.click('DOSSIER_REWARD_RECEIVE')
        assert len(b.taps) == 1


@pytest.mark.parametrize('case', ['eligible', 'queued', 'no-reward', 'no-list', 'foreign', 'other-task', 'unknown'])
def test_inherited_list_restores_only_native_category_and_uses_native_navigation(case):
    calls = []
    class Worker:
        _meta_receive = ['beacon', 'dossier'] if case == 'queued' else ['beacon']
        run = method('module/os_ash/meta.py', 'OpsiAshBeacon', 'run')
        def _begin_beacon(self):
            calls.append('original')
    b, a = source()
    if case != 'no-list':
        arrival(b)
        if case != 'unknown':
            add_reward(b)
        if case == 'no-reward':
            b.ui['images'][0].update(active_in_hierarchy=False, active_and_enabled=False)
            b.ui['images'][0]['flags'] &= ~3
    session = NS(open=lambda: a)
    host = Worker()
    host.device = NS(semantic_adapter=None if case == 'foreign' else session)
    host.ui_ensure = Mock(side_effect=lambda page: calls.append(page))
    original = Worker._begin_beacon
    token = _current_task.set('reward' if case == 'other-task' else 'opsi_ash_beacon')
    try:
        with installed_dossier_resume(Worker, session, 'reward-page'):
            if case == 'unknown':
                with pytest.raises(SemanticGateClosed):
                    host._begin_beacon()
            else:
                host._begin_beacon()
    finally:
        _current_task.reset(token)
    assert Worker._begin_beacon is original
    assert Worker._meta_receive == (['beacon', 'dossier'] if case == 'queued' else ['beacon'])
    assert host._meta_receive == (['beacon', 'dossier'] if case in ('eligible', 'queued') else ['beacon'])
    assert calls == ([] if case == 'unknown' else ['reward-page', 'original']
                     if case in ('eligible', 'queued', 'no-reward') else ['original'])
    assert not b.taps


@pytest.mark.parametrize('label,valid', [('Sync Pt(53590/70000)', True), ('Sync Pt (53590/70000)', True),
                                         ('同步值(53590/70000)', False), ('Sync Pt(53591/70000)', False),
                                         ('Sync Pt(53590/0)', False), ('Sync Pt(53590/50000)', False)])
def test_english_progress_requires_the_selected_current_total(label, valid):
    from dataclasses import replace
    from alas_headless.oracle.en_inventory import EN
    b = backend()
    arrival(b)
    b.ui['texts'][1]['text'] = label
    for packet in (b.snapshot, b.ui, b.buttons):
        packet['package'] = EN
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=EN)
    if valid:
        assert o.meta_dossier_progress() == (53590, 70000)
    else:
        with pytest.raises(SemanticGateClosed):
            o.meta_dossier_progress()
    assert not b.taps
