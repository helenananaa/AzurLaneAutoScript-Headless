"""Native META recovery may leave its own precombat overlay after a result."""
import copy
import re

import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import make_button
from tests.test_opsi_repair_input_frame import host


def setup(drift=False):
    backend, session = host('meta-assist-precombat-back-r1254.json')
    if drift:
        backend.buttons['buttons'].reverse()
        backend.ui['texts'].reverse()
        backend.ui['compatible_extra'] = True
    session.begin_meta_assist()
    session.open().oracle._sleep = lambda _: None
    def finish_return():
        backend.buttons['buttons'] = [b for b in backend.buttons['buttons']
                                      if '/PreCombatUI(Clone)/' not in b['path']]
        backend.buttons['button_count'] = len(backend.buttons['buttons'])
        for projection in (backend.snapshot, backend.buttons, backend.ui):
            projection['generation'] += 1
    backend.on_tap = finish_return
    return backend, session


@pytest.mark.parametrize('drift', [False, True])
def test_retained_meta_recovery_back_uses_owned_coherent_frame_once(drift):
    backend, session = setup(drift)
    assert session.open().oracle.meta_assist_state().remaining_attempts == 2
    receipt = session.click('BACK_ARROW')
    assert receipt.semantic_id == 'daily/precombat/back'
    assert len(backend.taps) == 1
    assert session.open()._meta_precombat_back_receipt is receipt
    assert session.action_ledger.remaining('shop.purchase') == 0


@pytest.mark.parametrize("settles", [False, True])
def test_back_waits_for_native_point_to_slide_into_view(settles):
    backend, session = setup()
    oracle = session.open().oracle
    target = next(b for b in backend.buttons['buttons']
                  if b['path'].endswith('PreCombatUI(Clone)/blur_panel/top/back_btn'))
    original = copy.deepcopy(target)
    target['adb_point']['y'] = -17.806
    target['adb_bounds'].update(top=-40., bottom=5.)

    def advance(_):
        assert not backend.taps
        if settles:
            target.update(original)
            for projection in (backend.snapshot, backend.buttons, backend.ui):
                projection['generation'] += 1
    oracle._sleep = advance
    if settles:
        result = oracle.click_meta_assist_precombat_back()
        assert len(backend.taps) == 1 and result.point.y == original['adb_point']['y']
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.click_meta_assist_precombat_back()
        assert not backend.taps


def test_daily_back_still_rejects_meta_underlay_without_owned_port():
    backend, session = setup()
    with pytest.raises(SemanticGateClosed, match='meta-assist'):
        session.open().oracle.click_daily_precombat_back()
    assert backend.taps == []


@pytest.mark.parametrize('case', ['settled', 'still-offscreen', 'same-frame', 'changed', 'modal', 'pid', 'other-input'])
def test_native_back_reacquires_immutable_frame_during_assist_slide(monkeypatch, case):
    backend, session = setup()
    button = next(b for b in backend.buttons['buttons']
                  if b['path'].endswith('PreCombatUI(Clone)/blur_panel/top/back_btn'))
    original = copy.deepcopy(button)
    initial = backend.snapshot['generation']
    button['adb_point']['y'] = -17.806
    button['adb_bounds'].update(top=-40., bottom=5.)
    waits = []
    def advance(_):
        assert not backend.taps
        waits.append(True)
        if case != 'same-frame':
            for data in (backend.snapshot, backend.buttons, backend.ui):
                data['generation'] += 1
        if len(waits) < 2 or case == 'still-offscreen':
            return
        button.update(original)
        if case == 'changed':
            next(t for t in backend.ui['texts']
                 if t['path'].endswith('CurrentWorldBossChallengeUI(Clone)/point/Text'))['text'] = '1/3'
        elif case == 'modal':
            backend.buttons['buttons'].append(make_button('block',
                'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
            backend.buttons['button_count'] += 1
        elif case == 'pid':
            backend.snapshot['pid'] += 1
        elif case == 'other-input':
            session.open()._live_oracle._input_dispatch_count += 1
    monkeypatch.setattr('alas_headless.adapter.semantic.meta.time.sleep', advance)
    if case == 'settled':
        receipt = session.click('BACK_ARROW')
        assert receipt.generation == initial + 2
        assert receipt.point.y == original['adb_point']['y']
        assert len(backend.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            session.click('BACK_ARROW')
        assert not backend.taps
    assert len(waits) >= 2


def test_exhausted_attempts_do_not_prevent_return_navigation():
    backend, session = setup()
    for text in backend.ui['texts']:
        if text['path'].endswith('CurrentWorldBossChallengeUI(Clone)/point/Text'):
            text['text'] = '0/3'
    assert session.click('BACK_ARROW').semantic_id == 'daily/precombat/back'
    assert len(backend.taps) == 1


@pytest.mark.parametrize('case', ['foreign', 'loading', 'modal', 'duplicate',
                                 'covered', 'ambiguous', 'malformed', 'incoherent',
                                 'stale', 'package'])
def test_invalid_owner_or_target_never_dispatches(case):
    backend, session = setup()
    if case == 'foreign':
        backend.foreground = 'other.package/.Activity'
    elif case in ('loading', 'modal'):
        path = ('OverlayCamera/Overlay/UIOverlay/Loading(Clone)/block' if case == 'loading'
                else 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)')
        backend.buttons['buttons'].append(make_button('block', path))
        backend.buttons['button_count'] += 1
    elif case in ('duplicate', 'covered'):
        target = next(b for b in backend.buttons['buttons']
                      if b['path'].endswith('PreCombatUI(Clone)/blur_panel/top/back_btn'))
        if case == 'duplicate':
            backend.buttons['buttons'].append(copy.deepcopy(target))
            backend.buttons['button_count'] += 1
        else:
            target['raycast_top'] = False
    elif case == 'ambiguous':
        selected = next(t for t in backend.ui['texts'] if '/selected/' in t['path'])
        extra = copy.deepcopy(selected)
        extra['path'] = re.sub(r'/container/[0-9]+/', '/container/99/', extra['path'])
        backend.ui['texts'].append(extra)
        backend.ui['text_count'] += 1
    elif case == 'malformed':
        next(t for t in backend.ui['texts'] if t['path'].endswith('/point/Text'))['text'] = 'unknown'
    elif case == 'incoherent':
        backend.ui['generation'] += 3
    elif case == 'stale':
        backend.snapshot['age_ms'] = 20000
    else:
        backend.snapshot['package'] = 'other.package'
    with pytest.raises(SemanticGateClosed):
        session.click('BACK_ARROW')
    assert backend.taps == []
