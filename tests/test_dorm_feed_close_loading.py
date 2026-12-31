from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_ui


def panel(generation, case='ready', *, en=False):
    root = 'UICamera/Canvas/UIMain/'
    close = make_button('close', root + 'BackYardFeedUI(Clone)/close', 215, 180,
                        bounds=dict(left=0, top=0, right=1280, bottom=720))
    close['instance_id'] = -40 if case != 'replaced' else -41
    enter = make_button('feed_btn', root + 'CourtYardUI(Clone)/main/bottomPanel/bottomleft/feed_btn',
                        raycast_top=False)
    controls = [enter, close]
    if case in ('loading', 'only-loading', 'both'):
        controls.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    if case in ('loading', 'unknown', 'both'):
        close.update(raycast_top=False, adb_point=dict(x=610, y=350))
    if case in ('both', 'foreign'):
        controls.append(make_button('custom_button_1(Clone)',
            'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
    if case == 'missing':
        controls.pop()
        enter['raycast_top'] = True
    if case == 'duplicate':
        controls.append(dict(close))
    if case == 'disabled':
        close['interactable'] = False
    if case == 'no-id':
        del close['instance_id']
    if case == 'moved':
        close['adb_bounds']['right'] -= 1
    b = FakeBackend(controls)
    b.ui = make_ui([])
    o = make_oracle(b)
    if en:
        pkg = 'com.YoStarEN.AzurLane'
        b.foreground = pkg + '/com.manjuu.azurlane.MainActivity'
        o.fingerprint = replace(o.fingerprint, package=pkg, component=b.foreground)
    if case == 'pid':
        o.fingerprint = replace(o.fingerprint, expected_pid=4321)
    for p in (b.buttons, b.ui, b.snapshot):
        p.update(generation=generation, package=o.fingerprint.package, pid=o.fingerprint.expected_pid)
    if case == 'scene':
        b.snapshot['scene_handle'] -= 1
    if case == 'background':
        b.foreground = 'other/.Activity'
    if case == 'stale':
        b.snapshot['age_ms'] = 60000
    if case == 'input':
        o._input_dispatch_count += 1  # unrelated input between observations
    return b, o


def host(frames, monkeypatch):
    live = frames[0][1]
    remaining = iter(frames[1:])
    entry = SimpleNamespace(reader=live)
    def refresh():
        entry.reader = next(remaining)[1]
    a = AlasSemanticAdapter(live, package_gate=lambda: None, input_frame_refresher=refresh,
                            frame_observation_oracle=lambda: entry.reader)
    a.begin_dorm()
    a._dorm_context.feed_panel_observed = True
    monkeypatch.setattr('alas_headless.adapter.semantic.dorm.time.sleep', lambda _: None)
    return a


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('sequence', [('ready', 'loading', 'ready'), ('loading', 'ready'),
                                     ('ready', 'only-loading', 'loading', 'ready'), ('ready', 'ready')])
@pytest.mark.parametrize('intent', ['DORM_FEED_ENTER', 'DORM_FEED_CANCEL'])
def test_exit_can_wait_through_loading_without_a_second_food_tap(monkeypatch, en, sequence, intent):
    frames = [panel(i, value, en=en) for i, value in enumerate(sequence, 10)]
    a = host(frames, monkeypatch)
    with a.prepared_input_frame(lambda: frames[0][1]):
        result = a.click(intent)
    assert result.semantic_id == 'dorm/feed/close' and result.generation == len(frames) + 9
    assert not a._dorm_context.feed_panel_observed
    assert [b.taps for b, _ in frames] == [[]] * (len(frames) - 1) + [[(215, 180)]]


@pytest.mark.parametrize('case', ['replaced', 'unknown', 'missing', 'duplicate', 'disabled', 'moved',
                                  'no-id', 'pid', 'scene', 'stale', 'background', 'foreign', 'both',
                                  'old', 'input', 'unchanged', 'busy'])
def test_loading_cannot_authorize_a_different_panel_or_cover(monkeypatch, case):
    frames = [panel(10), panel(11, 'loading')]
    if case == 'busy':
        frames += [panel(i, 'loading') for i in range(12, 34)]
    elif case == 'unchanged':
        frames += [panel(11) for _ in range(22)]
    else:
        frames.append(panel(9 if case == 'old' else 12, case))
    a = host(frames, monkeypatch)
    with a.prepared_input_frame(lambda: frames[0][1]), pytest.raises(SemanticGateClosed):
        a.click('DORM_FEED_ENTER')
    assert all(not b.taps for b, _ in frames)
    assert a._dorm_context.feed_panel_observed


def test_failed_dispatch_does_not_try_a_second_close(monkeypatch):
    frames = [panel(i) for i in (10, 11, 12)]
    a = host(frames, monkeypatch)
    frames[1][0].on_tap = Mock(side_effect=ConnectionError)
    with a.prepared_input_frame(lambda: frames[0][1]), pytest.raises(ConnectionError):
        a.click('DORM_FEED_ENTER')
    assert [len(b.taps) for b, _ in frames] == [0, 1, 0]
