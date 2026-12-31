"""One ALAS-selected commission, its exact Oil question, and a later running detail."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.instances import device
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module


WINDOW = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
SELECTED = (0, 'BIW Gear Transport', 1, 3600, 'pending', 'jianduixunlian')
PROMPT = 'This commission will expend <icon name=oil w=0.7 h=0.7/><color=#92fc63>5</color> Oil.'


def frame(generation, mode='prompt', *, label='BIW Gear Transport', cost=5):
    area = ('UICamera/Canvas/UIOrigin/' if mode == 'prompt' else 'OverlayCamera/Overlay/UIMain/') + 'blur_panel/'
    root = area + 'scrollItem/'
    panel = root + 'maskDetail/detailPanel/'
    buttons = [
        make_button('back_btn', area + 'adapt/top/back_btn'),
        dict(make_button('btn', panel + 'btn'), instance_id=-275),
        make_button('btn_recommend', panel + 'btn_recommend'),
        make_button('event', 'UICamera/Canvas/UIMain/EventUI(Clone)/event'),
    ]
    for i in range(1, 7):
        side = 'left' if i <= 3 else 'right'
        path = panel + f'frame/ship_contain_{side}/ship_{(i-1)%3+1}/shiptpl/icon_bg'
        buttons.append(dict(make_button('icon_bg', path), instance_id=-660-i))
    running = mode == 'running'
    texts = [make_text(label, root + 'labelName$'), make_text('1', root + 'level/labelLv$'),
             make_text('00:59:58' if running else '01:00:00', root + 'labelTime$/Text'),
             make_text(str(cost), panel + 'consume/Text'),
             make_text('Cancel' if running else 'Start', panel + ('btn/giveup/text' if running else 'btn/start/text'))]
    images = [make_image(root + 'iconType$', SELECTED[-1]), make_image(panel + 'consume/icon', 'res_oil'),
              make_image(root + ('iconState$/1' if running else 'iconState$/0'),
                         'tag_ongoing' if running else 'kongxian_bg')]
    if mode == 'prompt':
        for i, name in enumerate(('Confirm', 'Cancel'), 1):
            btn = f'custom_button_{i}(Clone)'
            path = WINDOW + 'button_container/' + btn
            texts.append(make_text(name, path + '/pic'))
            buttons.append(dict(make_button(btn, path, x=850-i*220, y=540), instance_id=-800-i))
        texts.extend([make_text(PROMPT, WINDOW + 'msg_panel/content'),
                      make_text('Info', WINDOW + 'top/bg/infomation/title')])
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    b.foreground = COMPONENT
    for v in (b.ui, b.snapshot, b.buttons):
        v.update(package=PACKAGE, generation=generation)
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, o


def start():
    backend, active = frame(10, 'selection')
    a = AlasSemanticAdapter(active, lambda: None, commission_start_budget=1)
    a.begin_commission()
    a._commission_context.selected_signature = SELECTED
    a.click(NamedButton('COMMISSION_START'))
    assert len(backend.taps) == 1 and a._commission_context.start_oil_binding
    return a, backend, active


def test_english_question_requires_a_running_timer_after_exact_confirmation():
    a, b, active = start()
    popup, prompt = frame(11)
    b.ui, b.buttons, b.snapshot = popup.ui, popup.buttons, popup.snapshot
    assert not a.commission_start_confirmed()
    control = NamedButton('POPUP_CONFIRM_COMMISSION_START')
    assert a.appear(control)
    accepted = a.click(control)
    assert accepted.semantic_id == 'commission/start/confirm'
    assert not a.appear(control)
    with pytest.raises(SemanticGateClosed):
        a.click(control)
    running, _ = frame(13, 'running')
    b.ui, b.buttons, b.snapshot = running.ui, running.buttons, running.snapshot
    assert a.commission_start_confirmed()
    proof = a.commission_start_proof()
    assert proof.name == SELECTED[1] and proof.after_status_sprite == 'tag_ongoing'
    assert proof.generation > accepted.generation and proof.after_duration_seconds == 3598
    assert len(b.taps) == 2 and a._action_ledger.remaining('commission.start') == 0


@pytest.mark.parametrize('case', ['covered', 'other-oil', 'other-commission', 'changed-quote', 'slot', 'no-start',
                                  'disabled', 'covered-title', 'foreign-cost', 'duplicate', 'truncated', 'mixed',
                                  'reused', 'stale', 'prompt-only', 'missing-slot', 'unknown-type', 'other-input'])
def test_invalid_en_quote_never_spends_oil(case):
    a, _, live = start()
    b, quoted = frame(10 if case == 'stale' else 12, cost=100 if case == 'changed-quote' else 5,
                      label='Different' if case == 'other-commission' else SELECTED[1])
    a._fresh_input_oracle = lambda: quoted
    live.commission_start_prompt_cost = lambda: 5
    if case == 'covered':
        b.buttons['buttons'][-2]['raycast_top'] = False
    elif case == 'other-oil':
        b.ui['texts'][-2]['text'] = PROMPT.replace('>5<', '>50<')
    elif case == 'slot':
        b.buttons['buttons'][5]['instance_id'] -= 1534
    elif case == 'no-start':
        a._commission_context.start_oil_binding = None
    elif case == 'disabled':
        b.buttons['buttons'][-1]['interactable'] = False
    elif case == 'covered-title':
        b.ui['texts'][-1]['text'] = 'Warning'
    elif case == 'foreign-cost':
        b.ui['images'][1]['sprite'] = 'gold'
    elif case == 'duplicate':
        b.ui['texts'].append(dict(b.ui['texts'][-2]))
        b.ui['text_count'] += 1
    elif case == 'truncated':
        b.ui['text_truncated'] = True
    elif case == 'mixed':
        b.ui['generation'] += 1
    elif case == 'reused':
        a._commission_context.start_confirm_receipt = NS(generation=11)
    elif case == 'prompt-only':
        b.buttons['buttons'].pop(3)
        b.buttons['button_count'] -= 1
    elif case == 'missing-slot':
        b.buttons['buttons'].pop(5)
        b.buttons['button_count'] -= 1
    elif case == 'unknown-type':
        b.ui['images'][0]['sprite'] = 'other'
    elif case == 'other-input':
        live._tap(5, 6)
    with pytest.raises(SemanticGateClosed):
        a.click(NamedButton('POPUP_CONFIRM_COMMISSION_START'))
    assert not b.taps


def test_inherited_oil_prompt_is_only_a_relogin_reason(monkeypatch):
    first, second = frame(12), frame(13)
    b, o = first
    runtime = NS(package=PACKAGE, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    pairs = iter([first, second])
    def sample():
        _, reader = next(pairs)
        return reader, reader.read_state(), reader.read_ui_state()
    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=sample)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert result['mode'] == 'restart' and result['inherited'] == 'commission-oil'
    assert not any(b.taps for b, _ in (first, second))
