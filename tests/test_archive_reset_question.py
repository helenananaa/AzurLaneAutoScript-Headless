"""Archive resets are separate from globe navigation and require a fresh native owner."""

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter import task_lifecycle
from alas_headless.adapter.en_restart import PACKAGE, COMPONENT
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_retained_file_zone import room


def reset_question(region, case='ok', generation=15):
    en = region == 'en'
    modal = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    level = 'LevelCamera/Canvas/LevelOrigin/top/adapt/'
    buttons = []
    for suffix in ('top_stage/back_button', 'right_stage/btn_list/dock/exit_button',
                   'right_stage/btn_list/dock/transport_button'):
        b = make_button(suffix.split('/')[-1], level + suffix, raycast_top=None)
        b['instance_id'] = -32 if case == 'owner' else -31
        buttons.append(b)
    message = ('All enemy fleets within the zone will respawn if you retreat. \nAre you sure you want to leave?'
               if en else '是否确定从该处档案海域离开？\n（离开后再次回到该海域，作战进度将会重置，需要重新击破所有敌舰。）')
    texts = [
        make_text('Unable to leave through this zone. Confirm?' if case == 'boundary' else message + ' ',
                  modal + 'msg_panel/content'),
        make_text('Info' if en else '信息', modal + 'top/bg/infomation/title'),
        make_text('Other' if case == 'wrong' else ('File Zones' if en else '档案海域'),
                  level + 'top_stage/title/name'),
    ]
    if not en:
        texts.append(make_text('INFORMATION', modal + 'top/bg/infomation/title_en'))
    for i, caption in enumerate(('Confirm', 'Cancel') if en else ('确 定', '取 消'), 1):
        name = f'custom_button_{i}(Clone)'
        path = modal + 'button_container/' + name
        b = make_button(name, path, raycast_top=case != 'covered')
        b['instance_id'] = i if case != 'replaced' else i + 10
        buttons.append(b)
        texts.append(make_text('Buy' if case == 'label' else caption, path + '/pic'))
    if case == 'duplicate':
        buttons.append(dict(buttons[-1]))
    if case == 'truncated':
        texts[0]['flags'] |= 0x10
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=[make_image('UICamera/Canvas/UIMain/WorldUI(Clone)/main/bg')])
    o = make_oracle(b)
    for part in b.snapshot, b.buttons, b.ui:
        part['generation'] = generation
        if en:
            part['package'] = PACKAGE
    if case == 'split':
        b.ui['generation'] += 1
    if en:
        b.foreground = COMPONENT
        o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, o


@pytest.mark.parametrize('region', ['cn', 'en'])
@pytest.mark.parametrize('case', ['ok', 'owner', 'replaced', 'boundary', 'wrong', 'covered',
                                  'label', 'duplicate', 'truncated', 'split', 'old', 'no-exit'])
def test_only_the_exact_reset_matches_its_own_archive(region, case):
    _, before = reset_question(region)
    expected = before.archive_reset_key(before.read_state(), before.read_ui_state())
    assert expected is not None
    b, q = reset_question(region, case)
    opening = NS(semantic_id='os/map/globe' if case == 'no-exit' else 'os/map/exit',
                 generation=15 if case == 'old' else 13)
    if case == 'ok':
        assert not q.operation_siren_exit_prompt_visible()
        assert q.confirm_archive_reset(expected, opening).semantic_id == 'os/archive/exit-confirm'
    else:
        with pytest.raises(SemanticGateClosed):
            q.confirm_archive_reset(expected, opening)
    assert len(b.taps) == int(case == 'ok')


@pytest.mark.parametrize('case', ['ok', 'same-question', 'intervening', 'changed-task', 'wrong-identity'])
def test_archive_confirmation_is_consumed_once_and_requires_the_returned_map(monkeypatch, case):
    b, first = room(generation=12)
    m, question = reset_question('en')
    _, after = room('normal', generation=18)
    after._matches = lambda state, key: ()
    after.operation_siren_state = lambda: NS(zone_name='NA Ocean SW Sector B')
    _, final = reset_question('en', 'replaced' if case == 'wrong-identity' else 'ok', generation=16)
    if case != 'wrong-identity':
        final = question
    task = 'opsi_archive'
    monkeypatch.setattr(task_lifecycle, 'current_semantic_task', lambda: task)
    source = iter((first, question, final, question if case == 'same-question' else after))
    current = [first]
    a = AlasSemanticAdapter(after, package_gate=lambda: None, frame_observation_oracle=lambda: current[0],
                            input_frame_refresher=lambda: current.__setitem__(0, next(source, question)))
    a._archive_exit_intent = (task, (11, first.retained_archive_room()[1]), after.input_dispatch_count, float('inf'))
    assert a.click('MAP_EXIT').semantic_id == 'os/map/exit'
    assert not a.appear('MAP_EXIT') and not a.operation_siren_map_visible()
    if case == 'intervening':
        current_task, key, origin, count, expiry = a._archive_exit_question
        a._archive_exit_question = current_task, key, origin, count + 1, expiry
    if case == 'changed-task':
        task = 'opsi_daily'
    if case == 'ok':
        assert a.try_click_operation_siren_map_exit_confirm().semantic_id == 'os/archive/exit-confirm'
    else:
        with pytest.raises(SemanticGateClosed):
            a.try_click_operation_siren_map_exit_confirm()
    assert a._archive_exit_question is None
    assert a.try_click_operation_siren_map_exit_confirm() is None
    assert len(b.taps) == 1 and len(m.taps) == int(case in ('ok', 'same-question'))
