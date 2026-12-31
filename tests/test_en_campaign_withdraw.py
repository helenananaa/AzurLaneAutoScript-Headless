"""The interrupted EN map is owned by native ALAS, never by general popup input."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module

ROOT = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
LEVEL = 'LevelCamera/Canvas/LevelOrigin/top/LevelStageView(Clone)/'
QUESTION = 'Commander, are you really sure you want to <color=#92fc63>retreat</color>?'


def prompt(case='valid'):
    controls = [make_button('back_button', LEVEL + 'top_stage/back_button', raycast_top=None),
                make_button('retreat_button', LEVEL + 'bottom_stage/Normal/retreat_button', raycast_top=None)]
    if case == 'foreign':
        controls.pop()
    message = {'caption': 'Commander, retreat?', 'purchase': 'Buy retreat supplies?',
               'cn': '真的要撤退吗？'}.get(case, QUESTION)
    texts = [make_text(message, ROOT + 'msg_panel/content'),
             make_text('Info', ROOT + 'top/bg/infomation/title')]
    for n, label in enumerate(('Confirm', 'Cancel'), 1):
        ident = f'custom_button_{n}(Clone)'
        path = ROOT + 'button_container/' + ident
        controls.append(make_button(ident, path, raycast_top=case != 'covered'))
        texts.append(make_text('Buy' if case == 'label' else label, path + '/pic'))
    if case == 'duplicate':
        controls.append(dict(controls[-1]))
    if case == 'extra':
        controls.append(make_button('extra', ROOT + 'button_container/extra'))
    if case == 'same-text':
        texts.append(dict(texts[0]))
    if case == 'truncated':
        texts[0]['flags'] |= 0x10
    b = FakeBackend(controls)
    b.ui = make_ui(texts)
    if case == 'split':
        b.ui['generation'] += 1
    package = 'com.YoStarEN.AzurLane'
    b.foreground = package + '/com.manjuu.azurlane.MainActivity'
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = package
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=package, component=b.foreground)
    return b, o


@pytest.mark.parametrize('case', [
    'valid', 'foreign', 'duplicate', 'extra', 'same-text', 'caption', 'purchase',
    'label', 'covered', 'split', 'truncated', 'cn',
])
def test_only_the_exact_map_question_has_a_target(case):
    b, reader = prompt(case)
    if case == 'valid':
        assert reader.inherited_campaign_withdraw_control(confirm=True)
        assert reader.click_campaign_withdraw(confirm=True).semantic_id == 'campaign/map/withdraw/confirm'
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            reader.click_campaign_withdraw(confirm=True)
        assert not b.taps


@pytest.mark.parametrize('opening', [None, 'stale', 'wrong', 'owned'])
def test_en_campaign_requires_its_own_earlier_open_and_never_repeats(opening):
    b, reader = prompt()
    a = AlasSemanticAdapter(reader, package_gate=lambda: None, frame_observation_oracle=lambda: reader,
                            input_frame_refresher=lambda: None)
    prior = None if opening is None else NS(
        semantic_id='other' if opening == 'wrong' else 'campaign/map/withdraw/open',
        generation=10 if opening == 'stale' else 9)
    a._campaign_context = NS(withdrawal_confirm_receipt=None, withdrawal_open_receipt=prior)
    if opening == 'owned':
        assert a._click_campaign_strategy('CAMPAIGN_WITHDRAW_CONFIRM').semantic_id == 'campaign/map/withdraw/confirm'
    with pytest.raises(SemanticGateClosed):
        a._click_campaign_strategy('CAMPAIGN_WITHDRAW_CONFIRM')
    assert len(b.taps) == int(opening == 'owned')
    a._campaign_context = None
    with pytest.raises(SemanticGateClosed):
        a._click_priority('CAMPAIGN_WITHDRAW_CONFIRM')
    assert len(b.taps) == int(opening == 'owned')


@pytest.mark.parametrize('case', ['valid', 'purchase', 'foreign', 'label', 'split', 'covered'])
def test_pinned_startup_restarts_without_answering_old_prompt(monkeypatch, case):
    b, o = prompt(case)
    runtime = NS(package=o.fingerprint.package, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for part in (b.snapshot, b.buttons, b.ui):
            part['generation'] += 1
        return o, o.read_state(), o.read_ui_state()

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'valid':
        outcome = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert outcome['mode'] == 'restart' and outcome['inherited'] == 'campaign-withdraw'
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert profile.verified_pid is None
    assert not b.taps and not b.swipes
