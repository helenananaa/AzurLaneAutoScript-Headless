import pytest
from unittest.mock import Mock
from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_text, make_image, make_ui, make_oracle,
)


ROOT = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/'


@pytest.mark.parametrize('kind', ['valid', 'absent', 'hidden', 'foreign', 'duplicate', 'truncated'])
def test_zero_task_rows_require_exact_coherent_empty_marker(kind):
    backend = FakeBackend([make_button('back_button', ROOT + 'top/title/back_button', raycast_top=None)])
    marker = make_text('当前没有任务可以接取', ROOT + 'tasks/frame/empty/Text')
    if kind == 'hidden':
        marker['active_in_hierarchy'] = False
    elif kind == 'foreign':
        marker['path'] = 'OtherPage/tasks/frame/empty/Text'
    elif kind == 'truncated':
        marker['flags'] |= 0x10
    texts = [] if kind == 'absent' else [marker]
    if kind == 'duplicate':
        texts.append(dict(marker))
    backend.ui = make_ui(texts, images=[make_image(ROOT + 'top/title/title', sprite='task_daily_task')])
    oracle = make_oracle(backend)
    oracle.read_ui_state = Mock(wraps=oracle.read_ui_state)
    if kind == 'valid':
        assert oracle.operation_siren_mission_overview_empty()
        assert oracle.read_ui_state.call_count == 1
        assert not oracle.operation_siren_mission_overview_accept_available()
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.operation_siren_mission_overview_empty()
    assert backend.taps == []


def overview_backend():
    action = ROOT + 'top/title/btn_accept_all'
    row = ROOT + 'tasks/frame/viewport/content/task_tpl'
    bounds = dict(left=1000, top=8, right=1160, bottom=100)
    buttons = [make_button('back_button', ROOT + 'top/title/back_button', 60, 60, raycast_top=None),
               make_button('option', ROOT + 'top/title/option', 1220, 60, raycast_top=None),
               make_button('btn_accept_all', action, 1160, 8, bounds, raycast_top=None)]
    graphic = make_image(action, 'btn_accept_all', bounds=bounds.copy())
    graphic['raycast_target'] = True
    images = [make_image(ROOT + 'top/title/title', 'task_daily_task'), graphic]
    texts = []
    for index, suffix in enumerate(('', '(Clone)', '(Clone)')):
        base = row + suffix
        buttons.append(make_button('inactive', base + '/button/inactive', 1050, 220 + index * 170,
                                   raycast_top=None))
        images.append(make_image(base + '/button/inactive', 'btn_inactive_2'))
        texts.append(make_text('海域探索', base + '/name/Text'))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    return b


def test_inactive_rows_with_reviewed_accept_all_are_not_an_empty_overview():
    from alas_headless import AlasSemanticAdapter
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    b = overview_backend()
    b.buttons['buttons'].reverse()
    o = make_oracle(b)
    a = AlasSemanticAdapter(o, package_gate=lambda: None)
    a._fresh_input_oracle = lambda: o
    assert not a.appear('MISSION_OVERVIEW_EMPTY')
    assert a.appear('MISSION_OVERVIEW_ACCEPT')
    assert not a.appear('MISSION_OVERVIEW_ACCEPT_SINGLE')
    receipt = a.click('MISSION_OVERVIEW_ACCEPT')
    assert receipt.path == ROOT + 'top/title/btn_accept_all'
    with pytest.raises(AlasSemanticActionDeferred):
        a.click('MISSION_OVERVIEW_ACCEPT')
    assert b.taps == [(1080, 54)]


@pytest.mark.parametrize('change', [
    'duplicate', 'different-control', 'disabled', 'covered', 'wrong-icon', 'incomplete',
    'empty-conflict', 'bad-row', 'other-button', 'shifted', 'no-control',
])
def test_bulk_accept_fails_closed_on_identity_or_visibility_drift(change):
    b = overview_backend()
    buttons = b.buttons['buttons']
    if change == 'duplicate':
        buttons.append(dict(buttons[2]))
    elif change == 'different-control':
        buttons[2]['path'] = ROOT + 'top/title/option'
    elif change == 'disabled':
        buttons[2]['interactable'] = False
    elif change == 'covered':
        buttons[2]['raycast_top'] = False
    elif change == 'wrong-icon':
        b.ui['images'][1]['sprite'] = 'viewall_1920'
    elif change == 'incomplete':
        b.ui['texts'][0]['flags'] |= 0x10
    elif change == 'empty-conflict':
        b.ui = make_ui([*b.ui['texts'], make_text('当前没有任务可以接取', ROOT + 'tasks/frame/empty/Text')],
                       images=b.ui['images'])
    elif change == 'bad-row':
        b.ui['images'][-1]['sprite'] = 'other'
    elif change == 'other-button':
        buttons.append(make_button('other', 'OverlayCamera/Overlay/other', 1080, 54))
    elif change == 'shifted':
        b.ui['images'][1]['adb_bounds']['left'] += 2
    else:
        buttons.pop(2)
        b.ui = make_ui(b.ui['texts'], images=b.ui['images'][:1] + b.ui['images'][2:])
    b.buttons = make_buttons(buttons)
    with pytest.raises(SemanticGateClosed):
        make_oracle(b).click_operation_siren_mission_overview_accept_all()
    assert not b.taps


def submit_overview():
    from alas_headless import AlasSemanticAdapter
    b = overview_backend()
    o = make_oracle(b)
    a = AlasSemanticAdapter(o, package_gate=lambda: None)
    a._fresh_input_oracle = lambda: o
    a.click('MISSION_OVERVIEW_ACCEPT')
    return a, b


def reduced_overview(b, count, generation=11):
    b.snapshot['generation'] = generation
    b.buttons = make_buttons(b.buttons['buttons'][:2] + b.buttons['buttons'][3:3 + count], generation=generation)
    texts = b.ui['texts'][:count] if count else [
        make_text('当前没有任务可以接取', ROOT + 'tasks/frame/empty/Text')]
    b.ui = make_ui(texts, images=b.ui['images'][:1] + b.ui['images'][2:2 + count], generation=generation)


def test_published_offer_can_lag_one_screenshot_without_repeating_acceptance():
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    a, b = submit_overview()
    for data in (b.snapshot, b.buttons, b.ui):
        data['generation'] = 11
    assert not a.appear('MISSION_OVERVIEW_EMPTY')
    assert not a.appear('MISSION_OVERVIEW_ACCEPT')
    assert not a.appear('MISSION_OVERVIEW_ACCEPT_SINGLE')
    with pytest.raises(AlasSemanticActionDeferred):
        a.operation_siren_mission_overview_remaining()
    with pytest.raises(AlasSemanticActionDeferred):
        a.click('MISSION_OVERVIEW_ACCEPT')
    reduced_overview(b, 1, generation=12)
    assert a.appear('MISSION_OVERVIEW_EMPTY')
    assert a._opsi_expected_missions == (12, ('海域探索', '海域探索'))
    with pytest.raises(AlasSemanticActionDeferred):
        a.operation_siren_mission_overview_remaining()
    assert b.taps == [(1080, 54)]


def test_original_overview_loop_reads_past_the_departing_offer():
    from types import SimpleNamespace
    from alas_headless import AlasSemanticAdapter
    from tests.semantic_support.adapter_fixtures import NamedButton
    from tests.test_alas_config_branch_compatibility import method

    keys = ['MISSION_OVERVIEW_' + s for s in ('CHECK', 'EMPTY', 'ACCEPT', 'ACCEPT_SINGLE')]
    accept = method('module/os_handler/mission.py', 'MissionHandler', 'os_mission_overview_accept',
                    Timer=Mock(), **{key: NamedButton(key) for key in keys})
    b = overview_backend()
    o = make_oracle(b)
    a = AlasSemanticAdapter(o, package_gate=lambda: None)
    navigation = Mock()
    session = SimpleNamespace(refresh_frame=Mock(), open=lambda: SimpleNamespace(oracle=navigation))

    def offers():
        yield 10
        assert b.taps == [(1080, 54)]
        for data in (b.snapshot, b.buttons, b.ui):
            data['generation'] = 11
        yield 11
        reduced_overview(b, 1, generation=12)
        yield 12
        pytest.fail('native loop failed to observe the reduced list')

    def click_if_offered(button, **kwargs):
        if not a.appear(button):
            return False
        a.click(button)
        return True

    host = SimpleNamespace(
        device=SimpleNamespace(semantic_adapter=session), interval_timer={},
        os_map_goto_globe=Mock(), os_globe_goto_map=Mock(), is_in_globe=lambda: True,
        loop=Mock(side_effect=[(0,), offers(), (0,)]), info_bar_count=Mock(return_value=0),
        appear=lambda button, **kw: a.appear(button), appear_then_click=click_if_offered,
    )
    assert accept(host)
    assert b.taps == [(1080, 54)]
    assert a._opsi_expected_missions == (12, ('海域探索', '海域探索'))
    navigation.click_operation_siren_mission_overview_back.assert_called_once_with()
    host.os_globe_goto_map.assert_called_once_with()


@pytest.mark.parametrize('change', ['retitled', 'expired', 'covered', 'other-input', 'wrong-sprite'])
def test_pending_offer_requires_unchanged_rows_and_owner(change):
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    a, b = submit_overview()
    for data in (b.snapshot, b.buttons, b.ui):
        data['generation'] = 11
    if change == 'retitled':
        b.ui['texts'][0]['text'] = '航道维护'
    elif change == 'expired':
        a._opsi_overview_pending = (a.oracle.input_dispatch_count, 0)
    elif change == 'covered':
        b.buttons = make_buttons(b.buttons['buttons'] + [
            make_button('other', 'OverlayCamera/Overlay/other', 1080, 54)], generation=11)
    elif change == 'other-input':
        a.oracle._input_dispatch_count += 1
    else:
        b.ui['images'][1]['sprite'] = 'other'
    with pytest.raises(AlasSemanticActionDeferred):
        a.appear('MISSION_OVERVIEW_EMPTY')
    with pytest.raises(AlasSemanticActionDeferred):
        a.click('MISSION_OVERVIEW_ACCEPT_SINGLE')
    assert b.taps == [(1080, 54)]


@pytest.mark.parametrize('case', ['stale', 'unchanged', 'different', 'missing-title',
                                  'no-marker', 'still-visible', 'truncated'])
def test_ambiguous_acceptance_does_not_finish_the_overview_or_repeat_input(case):
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    a, b = submit_overview()
    if case != 'still-visible':
        reduced_overview(b, 3 if case == 'unchanged' else 1, 10 if case == 'stale' else 11)
    if case == 'different':
        b.ui['texts'][0]['text'] = '其他任务'
    elif case == 'missing-title':
        b.ui['texts'][0]['active_in_hierarchy'] = False
    elif case == 'no-marker':
        b.buttons = make_buttons(b.buttons['buttons'][:2], generation=11)
        b.ui = make_ui([], images=b.ui['images'][:1], generation=11)
    elif case == 'truncated':
        b.ui['texts'][0]['flags'] |= 0x10
    with pytest.raises(AlasSemanticActionDeferred):
        a.appear('MISSION_OVERVIEW_EMPTY')
    with pytest.raises(AlasSemanticActionDeferred):
        a.click('MISSION_OVERVIEW_ACCEPT')
    assert b.taps == [(1080, 54)]


@pytest.mark.parametrize('left,transferred,valid', [(1, 2, True), (0, 3, True), (1, 1, False), (0, 0, False)])
def test_first_mission_list_must_contain_every_removed_title(left, transferred, valid):
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    from tests.test_opsi_mission_list_identity import ROW, mission_panel
    a, b = submit_overview()
    reduced_overview(b, left)
    assert a.appear('MISSION_OVERVIEW_EMPTY')
    with pytest.raises(AlasSemanticActionDeferred):
        a.operation_siren_mission_overview_remaining()
    panel, _ = mission_panel()
    b.snapshot['generation'] = 12
    b.buttons = make_buttons(panel.buttons['buttons'], generation=12)
    texts = [make_text('海域探索', ROW + 'base_show/title/Text') for _ in range(transferred)]
    b.ui = make_ui([*panel.ui['texts'], *texts], images=panel.ui['images'], generation=12)
    if valid:
        assert a.appear('MISSION_CHECK')
        assert a.operation_siren_mission_overview_remaining() == left
        # Once confirmed, later list visits can legitimately show fewer titles.
        b.ui = make_ui(panel.ui['texts'], images=panel.ui['images'], generation=12)
        assert a.appear('MISSION_CHECK')
    else:
        with pytest.raises(AlasSemanticActionDeferred):
            a.appear('MISSION_CHECK')
    assert b.taps == [(1080, 54)]
    a.reset_task_state()
    assert a.appear('MISSION_CHECK')
    assert a.operation_siren_mission_overview_remaining() == 0


def test_returning_to_a_full_list_keeps_its_deferred_row_count():
    from alas_headless import AlasSemanticAdapter
    b = overview_backend()
    reduced_overview(b, 2)
    a = AlasSemanticAdapter(make_oracle(b), package_gate=lambda: None)
    assert a.appear('MISSION_OVERVIEW_EMPTY')
    assert a.operation_siren_mission_overview_remaining() == 2
    assert not b.taps
