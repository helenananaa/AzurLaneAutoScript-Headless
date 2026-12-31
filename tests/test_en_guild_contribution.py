"""An inherited EN contribution can allow relogin but cannot authorize spending."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from alas_headless.oracle.contracts import GuildExchangeItemState
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module


PACKAGE = 'com.YoStarEN.AzurLane'
MODAL = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
PROMPT = ('You are about to contribute <color=#92FC63FF>10 Secret Coolant</color> to the Guild '
          '(Currently held: <color=#92FC63FF>10806</color>). Are you sure you want to continue?')


def dialog(case='valid'):
    root = 'UICamera/Canvas/UIOrigin/TaskPanel(Adapt)/TaskPanel/SubmitPanel/list/'
    buttons = [make_button('help', 'UICamera/Canvas/UIMain/GuildEmptyUI(Clone)/frame/help')]
    buttons += [make_button('submit', root + row + '/submit', 512 + 198 * i, 626, raycast_top=None)
                for i, row in enumerate(('tpl', 'tpl(Clone)', 'tpl(Clone)'))]
    images = []
    message = PROMPT
    if case == 'different':
        message = message.replace('Secret Coolant', 'Other Coolant')
    if case == 'quantity':
        message = message.replace('10 Secret', '20 Secret')
    if case == 'inventory':
        message = message.replace('10806', '11000')
    texts = [make_text(message, MODAL + 'msg_panel/content')]
    for idx, x, caption, sprite in ((1, 790, 'Confirm', 'btn_big_blue'), (2, 490, 'Cancel', 'btn_big_grey')):
        name = f'custom_button_{idx}(Clone)'
        path = MODAL + 'button_container/' + name
        button = make_button(name, path, x, 515, raycast_top=case != 'covered')
        buttons.append(button)
        images.append(dict(make_image(path, sprite, button['adb_bounds']), raycast_target=True))
        texts.append(make_text(caption, path + '/pic'))
    if case == 'third':
        buttons.append(make_button('custom_button_3(Clone)', MODAL + 'button_container/custom_button_3(Clone)'))
    if case == 'swapped':
        images[0]['sprite'], images[1]['sprite'] = images[1]['sprite'], images[0]['sprite']
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    b.foreground = PACKAGE + '/com.manjuu.azurlane.MainActivity'
    for obj in (b.buttons, b.snapshot, b.ui):
        obj['package'] = PACKAGE
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=b.foreground)
    coin = GuildExchangeItemState(0, 'gold', 98000, 600, 75, None, owned_abbreviated=True)
    item = GuildExchangeItemState(2, 'mizhilengqueshui', 10000, 10, 75, None, owned_abbreviated=True)
    if case == 'exact':
        item = replace(item, owned_abbreviated=False)
    office = (coin, replace(item if case == 'ambiguous' else coin, index=1), item)
    o.guild_logistics_state = lambda: NS(generation=b.ui['generation'], exchange_items=office,
                                         exchange_remaining=0 if case == 'exhausted' else 2)
    return b, o, office


def test_english_secret_coolant_requires_current_selection_and_a_new_prompt():
    b, o, items = dialog()
    assert o.en_inherited_guild_contribution_visible()
    assert not o.enabled('guild/exchange/confirm')
    for selection in [(0, 9, items[0]), (0, 9, items[1]), (1, 9, items[2]), (0, 10, items[2])]:
        o._en_guild_selection = selection
        assert not o.enabled('guild/exchange/confirm')
    o._en_guild_selection = (0, 9, items[2])
    assert o.click('guild/exchange/confirm').point.x == 790
    assert not o.enabled('guild/exchange/confirm')
    assert b.taps == [(790, 515)]


@pytest.mark.parametrize('case', ['different', 'quantity', 'inventory', 'exact', 'covered', 'third', 'swapped'])
def test_unmatched_guild_submission_is_not_actionable(case):
    b, o, items = dialog(case)
    assert not o.en_inherited_guild_contribution_visible()
    o._en_guild_selection = (0, 9, items[2])
    with pytest.raises(SemanticGateClosed):
        o.click('guild/exchange/confirm')
    assert not b.taps


@pytest.mark.parametrize('case', ['valid', 'exhausted', 'ambiguous', 'inventory'])
def test_relogin_does_not_inherit_permission_to_contribute(monkeypatch, case):
    b, o, _ = dialog(case)
    runtime = NS(package=PACKAGE, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for data in (b.snapshot, b.buttons, b.ui):
            data['generation'] += 1
        return o, o.read_state(), o.read_ui_state()

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'valid':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and '后勤' in module.startup_restart_reason(result['reason'])
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not o.enabled('guild/exchange/confirm')
    assert not b.taps and not b.swipes and profile.verified_pid is None
