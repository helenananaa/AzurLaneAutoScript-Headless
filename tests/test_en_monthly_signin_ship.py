"""Monthly sign-in ownership for EN LoginHandler and a fresh worker."""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.en_restart import PACKAGE, COMPONENT, ACTIVITY_BACK, EnRestart
from alas_headless.adapter.en_signin import CONTINUE, ROOT, monthly_ship
from alas_headless.oracle.transport import AdbObserverBridge
from tests.test_en_restart import settings
from tests.test_inherited_month_sign_new_ship import ship_host


def signed_page(step=0, change=None):
    # Same Unity month-sign and delegated GET_SHIP boundary. EN uses btnBack.
    b, reader, adapter = ship_host()
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    b.foreground = COMPONENT
    reader._sleep = lambda _: None
    for doc in (b.snapshot, b.buttons, b.ui):
        doc['package'] = PACKAGE
        doc['generation'] += step
    for btn in b.buttons['buttons']:
        if btn['name'] == 'back_btn':
            btn.update(name='btnBack', path=ACTIVITY_BACK, raycast_top=None)
        if btn['path'] == ROOT + 'click':
            if change == 'hidden':
                btn['raycast_top'] = False
            if change == 'remount':
                btn['instance_id'] -= 1000
        if change == 'other-page':
            btn['path'] = btn['path'].replace('MonthSignPage(Clone)', 'OtherPage(Clone)')
    if change == 'another-owner':
        b.buttons['buttons'].append(dict(b.buttons['buttons'][0], path='OtherOwner/OtherButton'))
        b.buttons['button_count'] += 1
    for text in b.ui['texts']:
        if change == 'loading' and text['path'] == ROOT + 'dialogue/bg/name':
            text['text'] = ''
        if change == 'other-ship' and text['path'] in (ROOT + 'dialogue/bg/name', ROOT + 'ship_type/name_bg/mask/Text'):
            text['text'] = 'Other'
    if change == 'truncated':
        b.ui['image_truncated'] = True
    if change == 'stale':
        b.ui['generation'] += 1
    return b, reader, adapter


def flow(monkeypatch, first, second):
    b, reader, adapter = first
    _, later, _ = second
    profile = EnRestart.from_config(*settings())
    profile.native_schedule = True
    bridge = profile.make_bridge(profile.serial, PACKAGE)
    bridge.pid = reader.fingerprint.expected_pid
    bridge.foreground_component = lambda: COMPONENT
    bridge.package_pid = lambda: bridge.pid
    generation = reader.read_state().generation
    for surface, prior in (('server', generation - 9), ('login_award_close', generation - 4)):
        profile.events.append(dict(pid=bridge.pid, surface=surface, generation=prior))
    stream = iter((reader, later))
    def frame():
        r = next(stream, later)
        return r, r.read_state(), r.read_ui_state()
    bridge.frame = bridge.startup_frame = frame
    reader._tap_backend = bridge.tap
    send = Mock()
    monkeypatch.setattr(AdbObserverBridge, 'tap', send)
    monkeypatch.setattr('alas_headless.adapter.en_signin.time.sleep', lambda _: None)
    adapter.begin_login()
    return profile, bridge, send


@pytest.mark.parametrize('change', ['ready', 'same-generation', 'older', 'hidden', 'remount', 'another-owner',
                                    'other-ship', 'loading', 'foreign', 'wrong-pid', 'no-entry', 'no-award',
                                    'old-launch', 'stale', 'truncated', 'other-page', 'raw-back', 'raw-ship'])
def test_only_the_current_get_ship_intent_can_dismiss_the_monthly_result(monkeypatch, change):
    first = signed_page()
    second = signed_page({'same-generation': 0, 'older': -1}.get(change, 1), change)
    b, reader, a = first
    profile, bridge, send = flow(monkeypatch, first, second)
    if change == 'foreign':
        bridge.foreground_component = lambda: 'foreign'
    if change == 'wrong-pid':
        bridge.package_pid = lambda: bridge.pid + 1
    if change == 'no-entry':
        profile.events.pop(0)
    if change == 'no-award':
        profile.events.pop()
    if change == 'old-launch':
        profile.events.insert(1, dict(surface='launch', pid=bridge.pid))
    with profile.bind():
        assert not reader.enabled('event-list/page/back') and not a.appear('GOTO_MAIN')
        assert a.click('GOTO_MAIN') is None
        send.assert_not_called()
        assert a.appear('GET_SHIP')
        if change == 'ready':
            receipt = a.click('GET_SHIP')
            assert receipt.semantic_id == CONTINUE
            assert profile.events[-1]['surface'] == 'monthly_ship'
            send.assert_called_once()
            with pytest.raises(SemanticGateClosed):
                a.click('GET_SHIP')
            send.assert_called_once()
        else:
            with pytest.raises(SemanticGateClosed):
                if change.startswith('raw-'):
                    target = reader._unique(reader.read_state(), CONTINUE if change == 'raw-ship' else 'event-list/page/back')
                    bridge.tap(round(target.point.x), round(target.point.y))
                else:
                    a.click('GET_SHIP')
            send.assert_not_called()
    assert not b.taps and not second[0].taps


def test_mounting_ship_cannot_expose_a_delegated_activity_underlay():
    b, reader, a = signed_page(change='loading')
    a.begin_login()
    assert not reader.new_ship_reward_visible()
    assert not a.appear('GET_SHIP') and not a.appear('GOTO_MAIN')
    assert a.click('GOTO_MAIN') is None
    with pytest.raises(SemanticGateClosed):
        reader.click('event-list/page/back')
    assert not b.taps


@pytest.mark.parametrize('change', ['ready', 'same-generation', 'other-ship', 'other-page', 'older',
                                    'remount', 'another-owner', 'loading', 'truncated', 'stale'])
def test_worker_inherits_no_acquisition_or_server_authority(monkeypatch, change):
    from types import SimpleNamespace as NS
    from alas_headless.instances import device
    from tests.test_original_scheduler_strategy_copy import module

    first = signed_page()
    second = signed_page({'same-generation': 0, 'older': -1}.get(change, 1), change)
    profile, bridge, send = flow(monkeypatch, first, second)
    profile.events.clear()
    b, reader, adapter = first
    assert monthly_ship(reader, reader.read_state(), reader.read_ui_state())
    runtime = NS(package=PACKAGE, component=COMPONENT)
    session = NS(runtime_handle=NS(pid=bridge.pid, foreground_component=lambda: COMPONENT), open=lambda: adapter)
    monkeypatch.setattr(device, 'current_pid', lambda _: bridge.pid)
    monkeypatch.setattr(bridge, 'verify_environment', Mock())
    if change == 'same-generation':
        monkeypatch.setattr(module.time, 'monotonic', Mock(side_effect=range(0, 1000, 21)))
    if change == 'ready':
        result = module.verify_running_client(runtime, session, bridge.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'monthly-ship'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, bridge.pid, en_profile=profile)
    send.assert_not_called()
    assert not b.taps and not second[0].taps and not profile.events and profile.verified_pid is None
