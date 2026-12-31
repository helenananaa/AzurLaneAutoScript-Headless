"""File Zones boundary navigation needs a current, single-use ALAS globe input."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import PACKAGE, COMPONENT
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module


def make_prompt(case='ok'):
    modal = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    level = 'LevelCamera/Canvas/LevelOrigin/top/adapt/'
    controls = []
    for suffix in ('top_stage/back_button', 'right_stage/btn_list/dock/exit_button',
                   'right_stage/btn_list/dock/transport_button',
                   'top_stage/resources/WorldResPanel(Clone)/res/stamina'):
        controls.append(make_button(suffix.split('/')[-1], level + suffix, raycast_top=None))
    if case == 'no-transport':
        del controls[2]
    description = 'Unable to leave through this zone. Confirm?'
    texts = [
        make_text('Buy map?' if case == 'cost' else description, modal + 'msg_panel/content'),
        make_text('Info', modal + 'top/bg/infomation/title'),
        make_text('Other' if case == 'zone' else 'File Zones', level + 'top_stage/title/name'),
    ]
    for i, label in enumerate(('Confirm', 'Cancel'), 1):
        name = f'custom_button_{i}(Clone)'
        path = modal + 'button_container/' + name
        controls.append(make_button(name, path, raycast_top=case != 'covered'))
        texts.append(make_text('Purchase' if case == 'label' else label, path + '/pic'))
    if case == 'duplicate':
        controls.append(dict(controls[-1]))
    if case == 'extra':
        controls.append(make_button('extra', modal + 'button_container/extra'))
    if case == 'mixed':
        texts.append(make_text('Other', modal + 'msg_panel/content'))
    if case == 'blocked':
        controls.append(make_button('use', 'root/WorldStaminaRecoverUI(Clone)/use'))
    if case == 'partial':
        texts[0]['flags'] |= 0x10
    b = FakeBackend(controls)
    b.ui = make_ui(texts, images=[] if case == 'no-world' else [
        make_image('UICamera/Canvas/UIMain/WorldUI(Clone)/panel')])
    if case == 'split':
        b.ui['generation'] += 1
    o = make_oracle(b)
    if case != 'cn':
        b.foreground = COMPONENT
        o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
        for part in (b.snapshot, b.buttons, b.ui):
            part['package'] = PACKAGE
    return b, o


@pytest.mark.parametrize('case', [
    'ok', 'no-world', 'no-transport', 'cost', 'zone', 'label', 'covered', 'duplicate', 'extra',
    'mixed', 'blocked', 'partial', 'split', 'cn',
])
def test_only_file_zone_boundary(case):
    b, o = make_prompt(case)
    if case == 'ok':
        assert o.observation_prompt_kind() == 'opsi-exit'
        assert o.operation_siren_exit_prompt_visible()
    else:
        assert not o.en_file_exit_prompt(o.read_state(), o.read_ui_state())
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_exit(True, globe_opening=NS(semantic_id='os/map/globe', generation=9))
    with pytest.raises(SemanticGateClosed):
        o.click_operation_siren_exit(True)
    assert not b.taps


@pytest.mark.parametrize('case', ['ok', 'old', 'wrong', 'intervening', 'expired', 'unowned', 'changed'])
def test_only_this_navigation_can_answer_once(case):
    b, o = make_prompt()
    final = make_prompt('zone')[1] if case == 'changed' else o
    a = AlasSemanticAdapter(o, package_gate=lambda: None, frame_observation_oracle=lambda: o,
                            input_frame_refresher=lambda: None)
    if case != 'unowned':
        receipt = NS(semantic_id='wrong' if case == 'wrong' else 'os/map/globe',
                     generation=10 if case == 'old' else 9)
        a._en_file_globe_opening = (receipt, o.input_dispatch_count + int(case == 'intervening'))
        a._operation_siren_entry_transition_until = 0 if case == 'expired' else float('inf')
    assert a.appear('POPUP_CONFIRM')
    if case == 'ok':
        assert a.click('POPUP_CONFIRM').semantic_id == 'os/exit/confirm'
    with a.prepared_input_frame(lambda: final), pytest.raises(SemanticGateClosed):
        a.click('POPUP_CONFIRM')
    assert len(b.taps) == int(case == 'ok')


@pytest.mark.parametrize('case', ['ok', 'covered', 'changed'])
def test_pinned_startup_only_restarts(monkeypatch, case):
    b, o = make_prompt('covered' if case == 'covered' else 'ok')
    runtime = NS(package=PACKAGE, component=COMPONENT)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for part in (b.snapshot, b.buttons, b.ui):
            part['generation'] += 1
        if case == 'changed' and b.ui['generation'] == 12:
            b.ui['texts'][2]['text'] = 'Other'
        return o, o.read_state(), o.read_ui_state()

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'ok':
        outcome = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert outcome['mode'] == 'restart' and outcome['inherited'] == 'opsi-file-exit'
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert profile.verified_pid is None
    assert not b.taps and not b.swipes
