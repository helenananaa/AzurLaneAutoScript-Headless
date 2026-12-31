"""A fifth task can have a screen point even when it is outside WorldInformationUI."""
from dataclasses import replace

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.oracle.errors import SemanticNavigationPending, SemanticTargetMissing
from alas_headless.oracle.opsi_mission_view import HANDLE, PANEL, ROOT, TRACK
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_text, make_ui,
)


def rect(left, top, right, bottom):
    return dict(left=left, top=top, right=right, bottom=bottom)


def graphic(path, sprite, bounds):
    return dict(make_image(path, sprite, bounds), raycast_target=True)


def show(b, *, scroll=0, generation=10, action='checkout', en=False, drift='', target_index=4):
    buttons = [make_button('bg', ROOT + 'bg', bounds=rect(0, 0, 1280, 720), raycast_top=None),
               make_button('close_btn', PANEL + '/title/close_btn', 1119, 132,
                           rect(1083, 106, 1155, 158), raycast_top=None)]
    texts = [make_text('Missions' if en else '任务总汇', PANEL + '/title/task_all'),
             make_text('Operation Info' if en else '作战情报', ROOT + 'adapt/left_panel/title/Text')]
    delta = scroll if drift != 'slider-still' else 0
    images = [graphic(PANEL, 'panel_bg_right', rect(432, 94, 1175, 626)),
              graphic(TRACK, 'white_dot', rect(1150, 186, 1153, 597)),
              graphic(HANDLE, 'white_dot', rect(1150, 186 + delta, 1153, 414 + delta)),
              make_image(PANEL + '/title/task_all/selected_line', 'white_dot')]
    for index, y in enumerate([221, 334, 447, 561, 674, 787, 901]):
        if scroll and drift != 'rows-still':
            y -= 340
        target = index == target_index
        base = PANEL + '/main/viewport/content/task_tpl(Clone)/base_panel/'
        go = (target and action == 'checkout') or index > 4
        name, sprite, label = (('btn_go', 'btn_big_grey', 'View' if en else '查看') if go
                                else ('btn_get', 'btn_big_blue', 'Collect' if en else '领取'))
        kind = 'type_search' if target else 'type_special'
        title = 'Mission' if en else '物资打捞·I'
        desc = 'Salvage resources' if en else '打捞资源'
        if not target or drift == 'exchange':
            desc = 'Exchange tickets' if en else '提交特别凭证兑换'
        if target and drift == 'other':
            title = '其他任务'
        if target and drift == 'label':
            label = '兑换'
        point = rect(1025, y - 17, 1115, y + 17)
        buttons.append(dict(make_button(name, base + name, 1070, y, point, raycast_top=None),
                            instance_id=index + (20 if target and drift == 'instance' else 0)))
        images.extend([
            graphic(base[:-1], 'white_dot', rect(466, y - 51, 1141, y + 43)),
            graphic(base + 'type', kind, rect(466, y - 51, 604, y + 43)),
            graphic(base + name, sprite, point.copy()),
        ])
        texts.extend([
            make_text(title, base + 'base_show/title/Text', rect(568, y - 40, 775, y - 9)),
            make_text(desc, base + 'base_show/desc', rect(562, y, 875, y + (45 if en else 40))),
            make_text(label, base + name + '/Text', rect(1027, y - 17, 1114, y + 13)),
        ])
    if drift == 'handle':
        images.pop(2)
    if drift == 'panel':
        images.pop(0)
    if drift == 'cover':
        images.append(graphic('OverlayCamera/Overlay/foreign', 'cover', rect(1010, 180, 1170, 598)))
    if drift == 'button':
        buttons.append(make_button('unknown', 'unrelated/unknown', 1070, 334))
    if drift == 'anchor-button':
        buttons.append(make_button('unknown', 'unrelated/unknown', 535, 557,
                                   rect(517, 535, 553, 578)))
    if drift == 'anchor-cover':
        images.append(graphic('OverlayCamera/Overlay/foreign', 'cover', rect(517, 210, 553, 232)))
    if drift == 'anchor-disabled':
        images[5]['raycast_target'] = False
    if drift == 'anchor-skew':
        images[5]['adb_bounds']['right'] += 10
    if drift == 'anchor-duplicate':
        images.append(images[5].copy())
    if drift == 'anchor-missing':
        images = [i for i in images if not i['path'].endswith('/type') or i['sprite'] != 'type_special']
    if drift == 'no-instance':
        for row in buttons:
            row.pop('instance_id', None)
    if drift == 'foreign-panel':
        images.append(graphic('OverlayCamera/Overlay/foreign', 'cover', rect(750, 340, 810, 370)))
    if drift == 'duplicate':
        images.append(images[2].copy())
    b.buttons = make_buttons(buttons, generation=generation)
    b.ui = make_ui(texts, images=images, generation=generation + (drift == 'skew'))
    b.ui['image_truncated'] = drift == 'truncated'
    b.snapshot['generation'] = generation
    if en:
        for data in (b.snapshot, b.buttons, b.ui):
            data['package'] = 'com.YoStarEN.AzurLane'
    if drift == 'pid':
        b.snapshot['pid'] += 1


def scenario(*, en=False, action='checkout', drift='', initial=''):
    b = FakeBackend([])
    show(b, action=action, en=en, drift=initial)
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=b.snapshot['package'])
    def next_frame(_):
        assert len(b.swipes) == 1 and not b.taps
        gen = b.snapshot['generation'] + (drift != 'stale')
        show(b, generation=gen, scroll=0 if drift == 'still' else 183, en=en, action=action, drift=drift)
        if drift == 'foreign':
            b.foreground = 'foreign/.Activity'
        if drift == 'other-input':
            o._input_dispatch_count += 1
    o._sleep = next_frame
    return b, o


@pytest.mark.parametrize('transition', ['settled', 'stale', 'input', 'scene', 'covered', 'ambiguous'])
@pytest.mark.parametrize('action', ['checkout', 'finish'])
def test_mission_list_waits_only_to_read_fresh_uncovered_rows(monkeypatch, transition, action):
    from alas_headless import AlasSemanticSession
    from unittest.mock import Mock
    b, reader = scenario(action=action)
    show(b, generation=11, action=action, drift='duplicate' if transition == 'ambiguous' else 'cover')
    adapter = AlasSemanticAdapter(reader, lambda: None, frame_observation_oracle=lambda: reader)
    session = object.__new__(AlasSemanticSession)
    session.open = lambda: adapter
    monkeypatch.setattr('alas_headless.adapter.semantic.session_dispatch.time.sleep', lambda _: None)

    def refresh():
        gen = b.snapshot['generation'] + (transition != 'stale')
        show(b, generation=gen, action=action, drift='cover' if transition == 'covered' else '')
        if transition == 'scene':
            b.snapshot['scene_handle'] += 1
        if transition == 'input':
            reader._mark_input_dispatched()

    session.refresh_frame = Mock(side_effect=refresh)
    name = 'MISSION_' + action.upper()
    if transition == 'settled':
        assert session.match_template_color(name)
    else:
        with pytest.raises(SemanticGateClosed):
            session.match_template_color(name)
    assert session.refresh_frame.call_count == {'covered': 4, 'ambiguous': 0}.get(transition, 1)
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('en', [True, False])
@pytest.mark.parametrize('action', ['checkout', 'finish'])
def test_clipped_mission_scrolls_once_then_clicks_only_the_revalidated_row(en, action):
    b, o = scenario(en=en, action=action)
    actions = []
    o._mission_action_sink = actions.append
    assert getattr(o, 'operation_siren_mission_' + action + '_available')()
    assert not b.swipes and not b.taps
    r = getattr(o, 'click_operation_siren_mission_' + action)()
    assert r.generation == 12 and r.semantic_id == 'os/mission-list/' + action
    assert b.swipes == [(535, 557, 535, 217, 450)]
    assert b.taps == [(1070, 334)]
    scroll, selection = actions
    assert scroll.semantic_id == 'os/mission-list/scroll' and scroll.generation == 10
    assert (scroll.point.x, scroll.point.y, scroll.end.x, scroll.end.y, scroll.duration_ms) == b.swipes[0]
    assert selection is r and selection.target_instance == scroll.target_instance == 4
    assert selection.mission_title == ('Mission' if en else '物资打捞·I')


@pytest.mark.parametrize('drift', ['cover', 'panel', 'handle', 'label', 'duplicate', 'truncated', 'skew', 'pid',
                                   'anchor-button', 'anchor-cover', 'anchor-disabled', 'anchor-skew',
                                   'anchor-duplicate', 'anchor-missing', 'foreign-panel', 'no-instance'])
def test_unknown_viewport_has_no_input(drift):
    b, o = scenario(initial=drift)
    with pytest.raises(SemanticGateClosed):
        o.click_operation_siren_mission_checkout()
    assert not b.swipes and not b.taps


@pytest.mark.parametrize('drift', ['other', 'instance', 'button', 'cover', 'foreign', 'pid', 'label',
                                   'other-input', 'stale', 'skew', 'still', 'slider-still', 'rows-still'])
def test_unconfirmed_mission_scroll_never_taps_or_repeats(drift):
    b, o = scenario(drift=drift)
    actions = []
    o._mission_action_sink = actions.append
    with pytest.raises(SemanticGateClosed) as refused:
        o.click_operation_siren_mission_checkout()
    if drift in ('still', 'slider-still', 'rows-still'):
        assert isinstance(refused.value, SemanticNavigationPending)
        assert refused.value.receipt.path.endswith('/base_panel/type')
        assert refused.value.receipt.bounds.contains(refused.value.receipt.point)
    assert len(b.swipes) == 1 and not b.taps
    assert [a.semantic_id for a in actions] == ['os/mission-list/scroll']


def test_exchange_never_inherits_free_reward_authority():
    b, o = scenario(action='finish', drift='exchange')
    with pytest.raises(SemanticGateClosed):
        o.click_operation_siren_mission_finish()
    assert len(b.swipes) == 1 and not b.taps
    assert not o.operation_siren_mission_finish_available()


def test_scroll_back_to_a_free_reward_above_the_current_viewport():
    b = FakeBackend([])
    show(b, scroll=183, target_index=0, action='finish')
    o = make_oracle(b)

    def next_frame(_):
        assert not b.taps and len(b.swipes) == 1
        show(b, target_index=0, action='finish', generation=b.snapshot['generation'] + 1)

    o._sleep = next_frame
    receipt = o.click_operation_siren_mission_finish()
    assert receipt.generation == 12
    assert b.swipes == [(535, 217, 535, 557, 450)]
    assert b.taps == [(1070, 221)]


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('missing', ['late-image', 'late-sprite'])
def test_early_checkout_probe_waits_for_type_without_closing_or_reentering_the_panel(en, missing):
    b, o = scenario(en=en)
    adapter = AlasSemanticAdapter(o, package_gate=lambda: None)
    images = b.ui['images']
    kind = next(i for i in images if i['sprite'] == 'type_search')
    if missing == 'late-image':
        images.remove(kind)
        b.ui['image_count'] = len(images)
    else:
        kind['sprite'] = ''
    assert adapter.appear('MISSION_CHECK')
    assert not adapter.appear('MISSION_CHECKOUT')
    with pytest.raises(SemanticTargetMissing):
        o.click_operation_siren_mission_checkout()
    assert not b.swipes and not b.taps
    show(b, generation=11, en=en)
    assert adapter.appear('MISSION_CHECKOUT')
    assert not b.swipes and not b.taps


@pytest.mark.parametrize('drift', ['duplicate', 'outside', 'truncated'])
def test_malformed_type_is_not_a_pending_checkout_probe(drift):
    b, o = scenario()
    images = b.ui['images']
    kind = next(i for i in images if i['sprite'] == 'type_search')
    if drift == 'duplicate':
        images.append(kind.copy())
        b.ui['image_count'] = len(images)
    elif drift == 'outside':
        kind['adb_bounds']['left'] -= 10
    else:
        kind['flags'] |= 0x10
    adapter = AlasSemanticAdapter(o, package_gate=lambda: None)
    with pytest.raises(SemanticGateClosed) as refused:
        adapter.appear('MISSION_CHECKOUT')
    assert not isinstance(refused.value, SemanticTargetMissing)
    assert not b.swipes and not b.taps
