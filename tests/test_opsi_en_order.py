"""EN Siren command popups must belong to this order and this map."""
from dataclasses import replace
import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic import opsi
from alas_headless.instances import device
from alas_headless.oracle.en_inventory import EN
from alas_headless.oracle.opsi_order import BOX, LEVEL, OVERLAY, PANEL, STAMINA, WORLD, en_order_prompt
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui, offline_frame_session,
)
from tests.test_original_scheduler_strategy_copy import module


@pytest.fixture(autouse=True)
def zones(monkeypatch):
    monkeypatch.setitem(sys.modules, 'module.os.map_data', NS(DIC_OS_MAP={131: dict(en='NA Ocean NE Sector A')}))
    monkeypatch.setattr(opsi, 'time', NS(monotonic=lambda: 1., sleep=lambda _: None))


def order(kind='scan', *, prompt=True, gen=12, amount=0, listed=0):
    root = LEVEL if prompt else OVERLAY
    slot = 'fov' if kind == 'scan' else 'submarine'
    path = root + PANEL + 'order_list/' + slot + '/type_enable'
    buttons = [dict(make_button('type_enable', path, 1070, 423, raycast_top=None), instance_id=-5),
               dict(make_button('back', root + PANEL + 'back', raycast_top=None), instance_id=-6),
               make_button('stamina', LEVEL + STAMINA[:-6], raycast_top=None)]
    texts = [make_text(str(listed), path + '/cost/Text'), make_text('25', LEVEL + STAMINA),
             make_text('NA Ocean NE Sector A-Siren-Controlled Zone', LEVEL + WORLD + 'title/name')]
    images = [make_image(path + '/light/icon', slot + '_icon', buttons[0]['adb_bounds'])]
    if prompt:
        cost = f'<color=#92FC63FF>{amount}</color>'
        message = (f'Spent {cost} AP to request reconnaissance?' if kind == 'scan'
                   else f'Spend {cost} AP to call in submarine support? ')
        texts.extend([
            make_text(message, BOX + 'msg_panel/base/content'),
            make_text('*The shorter the time since this command was last used,\n'
                      'the greater the AP cost will be.', BOX + 'msg_panel/base/other'),
            make_text('Info', BOX + 'top/bg/infomation/title'),
            make_text('25', BOX + 'top/bg/stamina/Text'),
            make_text('AP', BOX + 'top/bg/stamina/name'),
        ])
        for label, x in [('confirm', 790), ('cancel', 490)]:
            name = 'btn_' + label
            path = BOX + 'button_container/' + name
            buttons.append(dict(make_button(name, path, x, 542, raycast_top=None), instance_id=x))
            texts.append(make_text(label.title(), path + '/pic', buttons[-1]['adb_bounds']))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    b.ui['image_truncated'] = prompt
    for p in b.snapshot, b.buttons, b.ui:
        p.update(package=EN, generation=gen, snapshot_monotonic_ns=gen * 100_000_000)
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=EN)
    return b, o


def advance_to(b, other):
    b.snapshot, b.buttons, b.ui = other.snapshot, other.buttons, other.ui


@pytest.mark.parametrize('kind', ['scan', 'submarine'])
@pytest.mark.parametrize('case', [
    'confirm', 'cancel', 'price', 'input', 'stale', 'replacement', 'wrong-order', 'covered', 'no-proof',
])
def test_en_order_native_flow_on_one_lease_per_input(kind, case):
    b, _ = order(kind, prompt=False, gen=11, listed=5)
    session, adapter, _, _ = offline_frame_session(b)
    mounted, _ = order(kind, amount=4, listed=5)
    b.on_tap = lambda *_: advance_to(b, mounted)
    opened = adapter.click(NamedButton('ORDER_' + kind.upper()))
    assert opened.semantic_id == 'os/order/' + kind and len(b.taps) == 1
    assert adapter.appear(NamedButton('POPUP_CONFIRM'))
    last, _ = order(kind, gen=12 if case == 'stale' else 13, amount=4, listed=5)
    if case == 'price':
        last.ui['texts'][3]['text'] = last.ui['texts'][3]['text'].replace('>4<', '>5<')
    elif case == 'input':
        adapter.oracle._mark_input_dispatched()
    elif case == 'wrong-order':
        last, _ = order('scan' if kind == 'submarine' else 'submarine', gen=13, amount=4, listed=5)
    elif case == 'replacement':
        last.buttons['buttons'][-2]['instance_id'] -= 1
    elif case == 'covered':
        last.buttons['buttons'][-2]['raycast_top'] = False
    elif case == 'no-proof':
        adapter._en_order_proof = None
    advance_to(b, last)
    b.on_tap = None
    button = NamedButton('POPUP_' + ('CANCEL' if case == 'cancel' else 'CONFIRM') + '_ORDER_' + kind.upper())
    if case in ('confirm', 'cancel'):
        result = adapter.click(button)
        assert result.semantic_id == 'os/order/' + case and result.generation == 13
        assert adapter._en_order_proof is None and adapter._operation_siren_pending_order is None
        assert len(b.taps) == 2 and adapter.oracle.input_dispatch_count == 2
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click(button)
        assert len(b.taps) == 1
    session.close()


@pytest.mark.parametrize('case', [
    'currency', 'split', 'stamp', 'truncated', 'loading', 'foreign', 'missing', 'message', 'price', 'covered',
    'resupply', 'ap-increased', 'ap-decreased', 'zone', 'no-id', 'wrong-label', 'balance', 'truncated-button', 'moved-label',
])
def test_en_order_refuses_other_ap_dialogs_or_partial_projection(case):
    b, reader = order()
    ui, buttons = b.ui, b.buttons['buttons']
    if case == 'currency':
        ui['texts'][7]['text'] = 'Gems'
    elif case == 'split':
        ui['generation'] += 1
    elif case == 'stamp':
        ui['snapshot_monotonic_ns'] -= 1
    elif case == 'truncated':
        ui['text_truncated'] = True
    elif case == 'truncated-button':
        b.buttons['truncated'] = True
    elif case == 'loading':
        buttons.append(make_button('extra', OVERLAY + 'other'))
        b.buttons['button_count'] += 1
    elif case == 'foreign':
        reader.fingerprint = replace(reader.fingerprint, package='another')
    elif case == 'missing':
        ui['texts'][3]['active_in_hierarchy'] = False
    elif case == 'message':
        ui['texts'][3]['text'] += ' extra'
    elif case == 'resupply':
        ui['texts'][3]['text'] = "Spend <color=#92FC63FF>0</color> AP to resupply your \nsubmarine fleet's HP and ammo?"
    elif case == 'price':
        ui['texts'][3]['text'] = ui['texts'][3]['text'].replace('>0<', '>1<')
    elif case == 'covered':
        buttons[-1]['raycast_top'] = False
    elif case == 'ap-increased':
        ui['texts'][1]['text'] = '26'
    elif case == 'ap-decreased':
        ui['texts'][1]['text'] = '24'
    elif case == 'zone':
        ui['texts'][2]['text'] = 'Unknown'
    elif case == 'no-id':
        del buttons[-2]['instance_id']
    elif case == 'moved-label':
        ui['texts'][-2]['adb_bounds'] = ui['texts'][-1]['adb_bounds']
    elif case == 'wrong-label':
        ui['texts'][-1]['text'] = 'Confirm'
    elif case == 'balance':
        ui['texts'][6]['text'] = '-1'
    with pytest.raises(SemanticGateClosed):
        en_order_prompt(reader, reader.read_state(), reader.read_text_state(), 'scan')
    assert not b.taps


@pytest.mark.parametrize('case', ['restart', 'regen', 'decrease', 'changed', 'foreign', 'stale', 'truncated'])
def test_en_order_inherited_requires_stable_proof_and_never_accepts(monkeypatch, case):
    b, reader = order()
    runtime = NS(package=EN, component=reader.fingerprint.component)
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module, 'time', NS(sleep=lambda _: None, monotonic=lambda: 1.))

    def sample():
        for p in b.snapshot, b.buttons, b.ui:
            p['generation'] += 1
            if case != 'stale':
                p['snapshot_monotonic_ns'] += 10
        if case in ('regen', 'decrease'):
            b.ui['texts'][1]['text'] = '26' if case == 'regen' else '24'
        if case == 'changed' and b.snapshot['generation'] > 13:
            b.buttons['buttons'][-2]['instance_id'] -= 1
        if case == 'foreign':
            b.foreground = 'foreign'
        if case == 'truncated':
            b.ui['text_truncated'] = True
        return reader, reader.read_state(), reader.read_text_state()

    bridge = NS(verify_environment=Mock(), pid=handle.pid, frame=Mock(side_effect=sample))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case in ('restart', 'regen'):
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-opsi-order'
        with pytest.raises(SemanticGateClosed):
            reader.click_operation_siren_order_confirmation('scan', confirm=True)
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and profile.verified_pid is None


@pytest.mark.parametrize('case', [
    'order', 'buttons', 'texts', 'foreign', 'unrelated', 'other-order', 'uid', 'abi', 'stamp', 'skipped', 'toggles',
])
def test_startup_exception_is_exclusive_to_complete_order_text_and_button_families(case):
    from alas_headless.adapter.en_restart import COMPONENT, EnBridge
    b, _ = order()
    b.foreground = COMPONENT
    for p in (b.snapshot, b.buttons, b.ui):
        p.update(uid=123456, abi='arm64-v8a')
    profile = NS(revision=b.snapshot['driver_revision'])
    bridge = EnBridge('offline-en-order', EN, profile=profile)
    bridge.pid = b.snapshot['pid']
    bridge.package_pid = Mock(return_value=bridge.pid)
    bridge.foreground_component = b.foreground_component
    bridge.transport = NS(request=b.request)
    if case == 'buttons':
        b.buttons['truncated'] = True
    elif case == 'texts':
        b.ui['text_truncated'] = True
    elif case == 'toggles':
        b.ui['toggle_truncated'] = True
    elif case == 'foreign':
        b.foreground = 'other/.Activity'
    elif case == 'unrelated':
        for button in b.buttons['buttons']:
            button['path'] = button['path'].replace('SVOrderPanel', 'Unknown')
    elif case == 'other-order':
        b.ui['texts'][3]['text'] = 'Spend 1 AP to deploy?'
    elif case == 'uid':
        b.ui['uid'] += 1
    elif case == 'abi':
        b.snapshot['abi'] = 'x86_64'
    elif case == 'stamp':
        b.buttons['snapshot_monotonic_ns'] -= 1
    elif case == 'skipped':
        b.ui['skipped_count'] = 1
    with pytest.raises(SemanticGateClosed):
        bridge.frame()
    if case == 'order':
        reader, state, ui = bridge.startup_frame()
        assert ui.image_truncated and en_order_prompt(reader, state, ui, inherited=True).cost == 0
    else:
        with pytest.raises(SemanticGateClosed):
            bridge.startup_frame()
    assert not b.taps and not b.swipes


def idle_map():
    root = OVERLAY + 'top/adapt/'
    buttons = [dict(make_button(path.rsplit('/', 1)[1], root + path, raycast_top=None), instance_id=i)
               for i, path in enumerate((
                   'top_stage/back_button', 'left_stage/other/fleet_bar', 'right_stage/compass_panel/btn_order',
                   'top_stage/resources/WorldResPanel(Clone)/res/stamina', 'right_stage/btn_list/auto_fight/off',
                   'right_stage/btn_list/auto_switch/off',
               ), start=1)]
    values = {'Whuobi/value': '300506', 'stamina/value': '27', 'stamina/max_value': 'MAX:200',
              'boss_progress/value': '60/200', 'boss_progress/max_value': 'DAILY:0/200'}
    texts = [make_text(amount, root + 'top_stage/resources/WorldResPanel(Clone)/res/' + key)
             for key, amount in values.items()]
    texts.append(make_text('NA Ocean NE Sector A-Siren-Controlled Zone', root + 'top_stage/title/name'))
    texts.append(make_text('125', root + 'left_stage/bg/fleet/main/shiptpl(Clone)/icon_bg/lv/Text'))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts)
    b.ui['image_truncated'] = True
    for p in (b.snapshot, b.buttons, b.ui):
        p.update(package=EN, uid=123456, abi='arm64-v8a', snapshot_monotonic_ns=10_000_000_000)
    return b


@pytest.mark.parametrize('case', [
    'ok', 'auto', 'switch', 'both', 'loading', 'battle', 'covered', 'incomplete', 'missing', 'unrecognized',
    'not-advancing', 'stale-ui', 'changed', 'resources', 'partial', 'foreign', 'unknown', 'inactive',
])
def test_inherited_idle_map_is_only_usable_for_restart(monkeypatch, case):
    from alas_headless.adapter.en_restart import COMPONENT, EnBridge
    b = idle_map()
    b.foreground = COMPONENT
    runtime = NS(package=EN, component=COMPONENT)
    profile = NS(revision=b.snapshot['driver_revision'], native_schedule=True, server='Washington', verified_pid=None)
    bridge = profile.bridge = EnBridge('offline-en-map', EN, profile=profile)
    bridge.pid = b.snapshot['pid']
    bridge.verify_environment = Mock()
    bridge.package_pid = Mock(return_value=bridge.pid)
    bridge.foreground_component = b.foreground_component
    bridge.transport = NS(request=b.request)
    session = NS(runtime_handle=bridge, open=lambda: NS(oracle=make_oracle(b)))
    monkeypatch.setattr(device, 'current_pid', lambda _: bridge.pid)
    monkeypatch.setattr(module, 'time', NS(sleep=lambda _: None, monotonic=lambda: 1.))
    original = bridge.startup_frame

    def advance():
        for p in (b.snapshot, b.buttons, b.ui):
            p['generation'] += 1
            if case != 'not-advancing':
                p['snapshot_monotonic_ns'] += 1
        if b.snapshot['generation'] == 12:
            buttons = b.buttons['buttons']
            if case in ('auto', 'switch'):
                idx = -2 if case == 'auto' else -1
                buttons[idx]['path'] = buttons[idx]['path'][:-3] + 'on'
            elif case == 'both':
                buttons.append(make_button('on', buttons[-2]['path'][:-3] + 'on'))
            elif case in ('battle', 'loading', 'unknown'):
                buttons.append(make_button('unknown', OVERLAY + case + '/unknown'))
            elif case == 'covered':
                buttons[0]['raycast_top'] = False
            elif case == 'incomplete':
                b.ui['text_truncated'] = True
            elif case == 'missing':
                buttons.pop(2)
            elif case == 'unrecognized':
                b.ui['texts'][-2]['text'] = 'Another Sea'
            elif case == 'stale-ui':
                b.ui['snapshot_monotonic_ns'] -= 1
            elif case == 'changed':
                buttons[-1]['instance_id'] += 10
            elif case == 'resources':
                b.ui['texts'][1]['text'] = '18'
            elif case == 'partial':
                b.ui['texts'].pop()
                b.ui['text_count'] -= 1
            elif case == 'foreign':
                b.foreground = 'other'
            elif case == 'inactive':
                buttons[0]['interactable'] = False
            b.buttons['button_count'] = len(buttons)
        return original()

    bridge.startup_frame = advance
    with pytest.raises(SemanticGateClosed):
        bridge.frame()
    if case == 'ok':
        result = module.verify_running_client(runtime, session, bridge.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'opsi-idle-map'
        assert result['generations'] == [11, 12]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, bridge.pid, en_profile=profile)
    assert not b.taps and not b.swipes and profile.verified_pid is None
