"""A scanner's resource choice must not be re-submitted while its page fades."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter import opsi_scanner
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_text, make_ui


def frame(generation, *, story=True, case='ok'):
    cell = 'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/'
    ship = 'OverlayCamera/Overlay/UIMain/top/adapt/left_stage/other/fleet_bar/text_selected/x'
    root = 'OverlayCamera/Overlay/UIOverlay/NewStoryUI(Clone)/front/dialogue/1/options_panel/options_c/'
    controls, texts, graphics = [], [], [make_image(ship, '1')]
    if story:
        choices = ['one', 'two', 'three', '反复尝试探测隐藏的资源，每次消耗2个[特别兑换凭证]', '离开']
        if case == 'order':
            choices.reverse()
        if case == 'price':
            choices[3] = choices[3].replace('2', '3')
        for i, text in enumerate(choices):
            name = 'option_tpl(Clone)' if i else 'option_tpl'
            path = root + name
            b = make_button(name, path, y=180 + 65*i, raycast_top=case != 'covered')
            controls.append(b)
            bounds = b['adb_bounds']
            texts.append(make_text(text, path + '/content/Text', dict(bounds, left=bounds['left']+1)))
            graphic = make_image(path + '/content', 'option_bg_center', bounds)
            graphic['raycast_target'] = True
            graphics.append(graphic)
        if case == 'duplicate':
            texts.append(dict(texts[3]))
        if case == 'other-control':
            controls.append(make_button('other', 'root/blocker'))
    if story or case == 'not-cleared':
        target = cell + 'cell_3_10/attachments/event_1401/icon/model/laohuji(Clone)'
        graphics.append(make_image(target, 'other' if case == 'wrong-event' else 'laohuji'))
    if (not story and case != 'no-marker') or case == 'existing':
        graphics.append(make_image(cell+'cell_4_6/attachments/event_1502/icon/model/sairenbuji(Clone)', 'sairenbuji'))
    backend = FakeBackend(controls)
    backend.ui = make_ui(texts, images=graphics)
    backend.ui['operation_siren_map_state'] = dict(
        schema_version=1, status=1, stack_balanced=True, active=True, valid=True, truncated=False,
        map_id=1012, fleet_index=1, fleet_id=1, row=3, column=11 if case == 'other-cell' else 10,
        moving_known=True, moving=case == 'walking')
    for part in (backend.snapshot, backend.buttons, backend.ui):
        part['generation'] = generation
    if case == 'incomplete':
        backend.ui['image_truncated'] = True
    reader = make_oracle(backend)
    reader.operation_siren_state = lambda: NS(zone_name='B' if case != 'other-map' else 'C')
    reader.operation_siren_local_map_visible = lambda: True
    reader.operation_siren_auto_search_state = lambda: 'off'
    reader.event_story_dialogue_visible = lambda: story
    reader.event_story_surface_absent = lambda: not story
    reader.operation_siren_map_overlay_present = lambda: story or case == 'modal'
    reader._blocking_rules = lambda *_: [NS(blocker_id='event-story')] if story else []
    return backend, reader


def session(monkeypatch, *frames):
    monkeypatch.setattr(opsi_scanner.time, 'sleep', lambda _: None)
    live = NS(reader=frames[0][1])
    source = AlasSemanticAdapter(live.reader, package_gate=lambda: None, frame_observation_oracle=lambda: live.reader)
    s = object.__new__(AlasSemanticSession)
    s.open = lambda: source
    stream = iter(frames[1:])

    def advance():
        live.reader = next(stream, frames[-1])[1]
        snapshot = live.reader.read_state()
        return NS(pid=snapshot.snapshot['pid'], generation=snapshot.generation)
    s.refresh_frame = advance
    return s


@pytest.mark.parametrize('case', ['ok', 'late', 'remount', 'no-marker', 'existing', 'other-map',
                                  'other-cell', 'incomplete', 'unchanged', 'not-cleared', 'modal',
                                  'walking', 'stale', 'regression'])
def test_only_confirmed_supply_returns_to_map_before_native_page_timeout(monkeypatch, case):
    before = frame(10, case='existing' if case == 'existing' else 'ok')
    frames = [before, frame(11), frame(12)]
    if case == 'remount':
        frames += [frame(13, story=False), frame(14)]
    if case == 'late':
        frames += [frame(n) for n in range(13, 18)]
    if case == 'regression':
        frames.append(frame(11, story=False))
    elif case != 'unchanged':
        frames += [frame(20, story=False, case=case), frame(20 if case == 'stale' else 21, story=False, case=case)]
    s = session(monkeypatch, *frames)
    recorder = s.open()._direct_action_sink = Mock()
    if case in ('ok', 'late', 'remount'):
        receipt = s.click_event_story_option(-2)
        assert receipt.generation == 10 and receipt.semantic_id == 'story/option/-2'
        assert s.open()._event_story_transition_until == 0
    else:
        with pytest.raises(SemanticGateClosed) as failed:
            s.click_event_story_option(-2)
        assert failed.value.input_outcome_uncertain
        assert s.open()._event_story_transition_until > 0
    assert recorder.call_count == 1
    assert len(before[0].taps) == 1
    assert all(not b.taps and not b.swipes for b, _ in frames[1:])


@pytest.mark.parametrize('case', ['price', 'order', 'other-control', 'wrong-event', 'covered', 'duplicate',
                                  'other-cell', 'walking', 'incomplete'])
def test_changed_scanner_never_receives_input(monkeypatch, case):
    b, reader = frame(10, case=case)
    s = session(monkeypatch, (b, reader))
    with pytest.raises(SemanticGateClosed):
        s.click_event_story_option(-2)
    assert not b.taps and not b.swipes
