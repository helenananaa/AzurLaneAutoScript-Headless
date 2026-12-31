"""A finished EN META assist can be recovered. An ongoing fight cannot."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module as runner


BATTLE = 'UICamera/Canvas/UIMain/CombatUIStandard(Clone)/'
RESULT = 'UICamera/Canvas/UIOrigin/NewBattleResultEmptyUI(Clone)'
AWARD = 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)'
CELL = AWARD + '/items/items_scroll/content/item_tpl(Clone)/bg'


def finished():
    buttons = [dict(make_button('close', AWARD + '/items/close'), instance_id=-1),
               dict(make_button('AwardInfoUI(Clone)', AWARD, raycast_top=None), instance_id=-2),
               dict(make_button('bg', CELL, raycast_top=None), instance_id=-3),
               make_button('ActCtl', BATTLE + 'Weapon_button_container/Skill_1/ActCtl', raycast_top=None),
               make_button('chatBtn', BATTLE + 'chatBtnContainer/chatBtn', raycast_top=None)]
    b = FakeBackend(buttons)
    b.foreground = COMPONENT
    b.ui = make_ui([
        make_text('00:00', BATTLE + 'Timer/Text'),
        make_text('Synchronization Point – Le Terrible META', CELL + '/name_mask/name'),
        make_text('71', CELL + '/icon_bg/count'),
    ], images=[make_image(RESULT, 'bg_mask'),
               dict(make_image(AWARD + '/items/close', 'touch_to_continue', buttons[0]['adb_bounds']),
                    raycast_target=True), make_image(CELL + '/icon_bg/icon', '21925')])
    for p in (b.snapshot, b.buttons, b.ui):
        p.update(package=PACKAGE, snapshot_monotonic_ns=100_000_000)
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, reader


@pytest.mark.parametrize('case', [
    'ok', 'timer', 'pause', 'no-title', 'ordinary', 'other-icon', 'more-items', 'zero', 'changed-points',
    'unknown', 'interactive', 'cta', 'no-owner', 'covered', 'ambiguous', 'foreign', 'same-time', 'pid',
    'changed-instance', 'split', 'image-truncated', 'text-truncated', 'wrong-mask', 'no-mask', 'bad-touch',
])
def test_restart_only_after_two_identical_finished_meta_rewards(monkeypatch, case):
    b, reader = finished()
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: COMPONENT)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(runner, 'time', NS(sleep=lambda _: None, monotonic=lambda: 1.))

    def sample():
        for p in b.snapshot, b.buttons, b.ui:
            p['generation'] += 1
            if case != 'same-time':
                p['snapshot_monotonic_ns'] += 10
        if b.snapshot['generation'] == 12:
            buttons, images, texts = b.buttons['buttons'], b.ui['images'], b.ui['texts']
            if case == 'timer':
                texts[0]['text'] = '00:05'
            elif case == 'pause':
                buttons.append(make_button('PauseBtn', BATTLE + 'PauseBtn', raycast_top=None))
            elif case == 'no-title':
                texts[1]['active_in_hierarchy'] = False
            elif case == 'ordinary':
                texts[1]['text'] = 'Oil'
            elif case == 'other-icon':
                images[-1]['sprite'] = 'oil'
            elif case == 'more-items':
                images.append(make_image(AWARD + '/items/items_scroll/content/other/bg/icon_bg/icon', 'oil'))
            elif case in ('zero', 'changed-points'):
                texts[-1]['text'] = '0' if case == 'zero' else '72'
            elif case == 'unknown':
                buttons.append(make_button('new', 'Other/new', raycast_top=None))
            elif case == 'interactive':
                buttons[-1]['raycast_top'] = True
            elif case == 'cta':
                images[1]['sprite'] = 'other'
            elif case == 'no-owner':
                buttons[1]['active_in_hierarchy'] = False
            elif case == 'covered':
                buttons[0]['raycast_top'] = False
            elif case == 'ambiguous':
                buttons.append(buttons[0].copy())
            elif case == 'foreign':
                b.foreground = 'other'
            elif case == 'pid':
                b.snapshot['pid'] += 1
            elif case == 'changed-instance':
                buttons[0]['instance_id'] -= 6
            elif case == 'split':
                b.ui['generation'] += 1
            elif case in ('image-truncated', 'text-truncated'):
                b.ui[case.replace('-', '_')] = True
            elif case == 'wrong-mask':
                images[0]['sprite'] = 'ordinary'
            elif case == 'no-mask':
                images[0]['active_in_hierarchy'] = False
            elif case == 'bad-touch':
                images[1]['raycast_target'] = False
            b.buttons['button_count'] = len(buttons)
            b.ui['image_count'] = len(images)
        return reader, reader.read_state(), reader.read_ui_state()

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=Mock(side_effect=sample))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    runtime = NS(package=PACKAGE, component=COMPONENT)
    if case == 'ok':
        result = runner.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-meta-award'
        assert result['generations'] == [11, 12]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            runner.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and not b.swipes and profile.verified_pid is None
