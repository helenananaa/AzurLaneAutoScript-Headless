"""A META result can return through the list, loading, then the preparation overlay."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from alas_headless.oracle.errors import SemanticGateClosed, SemanticInputBlocked
from tests.semantic_support.observer_fixtures import make_button
from tests.test_meta_assist_precombat_back import setup


@pytest.mark.parametrize('drift', [False, True])
def test_assist_controls_are_hidden_by_preparation_and_old_click_is_rejected(drift):
    backend, session = setup(drift)
    try:
        for name in ('BEACON_MY', 'ASH_START', 'BEACON_LIST', 'ASH_SHOWDOWN'):
            assert not session.appear(name)
        assert session.appear('BATTLE_PREPARATION')
        with pytest.raises(SemanticInputBlocked) as refused:
            session.open().oracle.click_meta_assist_start()
        assert refused.value.blockers == ('daily-precombat',)
        assert not backend.taps
    finally:
        session.close()


def advance(backend, session, buttons):
    backend.buttons['buttons'] = deepcopy(buttons)
    backend.buttons['button_count'] = len(buttons)
    for part in (backend.snapshot, backend.buttons, backend.ui):
        part['generation'] += 1
    session.refresh_frame()


def test_native_assist_does_not_finish_on_list_that_only_flashes_before_loading(monkeypatch):
    backend, session = setup()
    adapter = session.open()
    original = deepcopy(backend.buttons['buttons'])
    base = [b for b in original if '/PreCombatUI(Clone)/' not in b['path']]
    loading = make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)')
    now = [100.]
    monkeypatch.setattr('alas_headless.adapter.semantic.meta.time', NS(monotonic=lambda: now[0]))
    adapter._meta_precombat_start_receipt = NS(generation=backend.snapshot['generation']-5)
    session._combat_last_result_receipt = NS(generation=backend.snapshot['generation']-1,
                                           semantic_id='daily/battle/result')
    adapter._operation_siren_combat_active = True
    try:
        advance(backend, session, base)
        assert not session.appear('BEACON_MY')
        now[0] += 2
        assert not session.appear('BEACON_MY')  # same generation cannot complete a return
        advance(backend, session, base+[loading])
        assert not session.appear('ASH_START') and not session.appear('BEACON_MY')
        advance(backend, session, original)
        assert not session.appear('BEACON_MY')
        assert session.appear('BATTLE_PREPARATION')
        assert not backend.taps
        # This is the BACK_ARROW already used by the original expected_end handler.
        back = session.click('BACK_ARROW')
        assert back.semantic_id == 'daily/precombat/back'
        advance(backend, session, base)
        assert not session.appear('BEACON_MY')
        now[0] += .1
        advance(backend, session, base)
        assert not session.appear('BEACON_MY')
        now[0] += 1
        advance(backend, session, base)
        assert session.appear('BEACON_MY')
        assert session.appear('ASH_START')
        assert len(backend.taps) == 1
    finally:
        session.close()


def test_foreign_cover_does_not_become_a_reviewed_prepare_refusal():
    backend, session = setup()
    try:
        cover = make_button('confirm', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/buttons/confirm')
        advance(backend, session, backend.buttons['buttons']+[cover])
        with pytest.raises(SemanticGateClosed) as raised:
            session.open().oracle.click_meta_assist_start()
        assert not isinstance(raised.value, SemanticInputBlocked)
        assert not backend.taps
    finally:
        session.close()


def opened_notice():
    from tests.test_combat_automation_info import backend as notice
    from tests.test_daily_automation_info_underlay import dismiss

    b, s = setup()
    popup = notice()
    b.ui['texts'].extend(deepcopy(popup.ui['texts']))
    b.ui['text_count'] = len(b.ui['texts'])
    buttons = deepcopy(b.buttons['buttons'])
    popup_button = deepcopy(popup.buttons['buttons'][-1])
    popup_button.update(instance_id=-25117)
    for v in buttons:
        if v['path'].endswith('/top/back_btn'):
            v['instance_id'] = -25210
    advance(b, s, buttons + [popup_button])
    b.on_tap = lambda: dismiss(b)
    return b, s


@pytest.mark.parametrize('late', [False, True])
def test_native_assist_returns_automation_help_to_original_handler(monkeypatch, late):
    from alas_headless.oracle.errors import PrecombatMessagePending
    b, s = opened_notice()
    a = s.open()
    try:
        if late:
            # The help becomes available after the last periodic appearance check.
            def changed():
                raise PrecombatMessagePending('mounted')
            monkeypatch.setattr(a, 'click_meta_precombat_start', changed)
            ready = s._assist_automation_info
            calls = []
            def detect():
                calls.append(True)
                return len(calls)>1 and ready()
            monkeypatch.setattr(s, '_assist_automation_info', detect)
        with s.action_ledger.native_task() as usage:
            assert s.click_daily_precombat_start() is None
            assert not b.taps and not usage.get('meta.assist')
            assert s.appear('AUTOMATION_CONFIRM_CHECK')
            assert s.click('AUTOMATION_CONFIRM').semantic_id == 'os/precombat/info/confirm'
            assert len(b.taps)==1 and not usage.get('meta.assist')
    finally:
        s.close()


@pytest.mark.parametrize('damage', ['other-text', 'two-buttons', 'foreign-layer', 'unmounted', 'dispatched'])
def test_assist_notice_never_hides_another_fault_or_accepted_input(monkeypatch, damage):
    from alas_headless.oracle.errors import PrecombatMessagePending
    b, s = opened_notice()
    a = s.open()
    try:
        if damage=='unmounted':
            next(v for v in b.buttons['buttons'] if v['path'].endswith('PreCombatUI(Clone)/blur_panel/top/back_btn'))['active_in_hierarchy'] = False
        if damage=='other-text':
            b.ui['texts'][-1]['text']='other'
        if damage=='two-buttons':
            b.buttons['buttons'].append(deepcopy(b.buttons['buttons'][-1]))
            b.buttons['button_count'] += 1
        if damage=='foreign-layer':
            b.buttons['buttons'].append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
            b.buttons['button_count'] += 1
        if damage=='dispatched':
            monkeypatch.setattr(s, '_assist_automation_info', lambda: False)
        def blocked():
            if damage=='dispatched':
                a.oracle._mark_input_dispatched()
            raise PrecombatMessagePending('changed')
        monkeypatch.setattr(a, 'click_meta_precombat_start', blocked)
        with pytest.raises(SemanticGateClosed):
            s.click_daily_precombat_start()
        assert not b.taps
    finally:
        s.close()
