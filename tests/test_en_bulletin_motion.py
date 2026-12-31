"""The announcement can slide both during login and after the next ALAS task starts."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import BULLETIN_CLOSE, COMPONENT, PACKAGE, EnRestart
from alas_headless.instances import device
from alas_headless.oracle.transport import AdbObserverBridge
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_ui
from tests.test_en_restart import settings
from tests.test_original_scheduler_strategy_copy import module


def panel(gen, x=1204, y=82.667, *, case='ok'):
    root = 'UICamera/Canvas/UIOrigin/NewMainMellowTheme(Clone)/frame/'
    close = make_button('close_btn', BULLETIN_CLOSE, x, y, raycast_top=case != 'covered',
                        bounds=dict(left=x-11, top=y, right=x+11, bottom=y+22.666))
    close['instance_id'] = -12 if case != 'different' else -8
    buttons = [close, make_button('battle', root + 'right/1/battle', raycast_top=False),
               make_button('formation', root + 'right/1/formation', raycast_top=False)]
    if case != 'no-dock':
        buttons.append(make_button('dock', root + 'bottom/frame/dock', raycast_top=False))
    if case == 'duplicate':
        buttons.append(dict(close))
    if case == 'foreign':
        buttons.append(make_button('unknown', 'OverlayCamera/Overlay/UIMain/Other/unknown'))
    if case == 'loading':
        buttons.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    if case == 'missing':
        buttons.remove(close)
    image = dict(make_image(BULLETIN_CLOSE, 'other' if case == 'sprite' else 'close',
                            close['adb_bounds']), raycast_target=True)
    b = FakeBackend(buttons)
    b.ui = make_ui([], images=[image])
    b.ui['image_truncated'] = case == 'incomplete'
    b.foreground = COMPONENT if case != 'background' else 'other/.Activity'
    for p in (b.snapshot, b.buttons, b.ui):
        p.update(generation=gen, package=PACKAGE, pid=1234 if case != 'pid' else 5678)
    if case == 'split':
        b.ui['generation'] += 1
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT, expected_pid=b.snapshot['pid'])
    if case == 'input':
        o._input_dispatch_count += 1
    return b, o


def launch(frames, monkeypatch, *, login=True):
    current = NS(reader=frames[0][1])
    readings = iter(frames[1:])
    def refresh():
        current.reader = next(readings)[1]
    adapter = AlasSemanticAdapter(current.reader, lambda: None,
                                  frame_observation_oracle=lambda: current.reader,
                                  input_frame_refresher=refresh)
    if login:
        adapter.begin_login()
    monkeypatch.setattr('alas_headless.adapter.semantic.login.time.sleep', lambda _: None)
    return adapter


@pytest.mark.parametrize('case', ['ok', 'duplicate', 'covered', 'different', 'missing', 'loading',
                                  'pid', 'old', 'background', 'input', 'moving', 'unknown-id'])
def test_cn_late_bulletin_requires_one_stable_control(monkeypatch, case):
    frames = [panel(321, 1190.215, 111.024)]
    if case == 'moving':
        frames += [panel(n, y=410-n) for n in range(322, 333)]
    else:
        frames.append(panel(320 if case == 'old' else 327, case=case))
        if case == 'ok':
            frames.append(panel(330))
        if case == 'unknown-id':
            frames[1][0].buttons['buttons'][0].pop('instance_id')
    package = 'com.bilibili.azurlane'
    component = package + '/com.manjuu.azurlane.MainActivity'
    for b, o in frames:
        for doc in (b.snapshot, b.buttons, b.ui):
            doc.update(package=package)
        if b.foreground == COMPONENT:
            b.foreground = component
        o.fingerprint = replace(o.fingerprint, package=package, component=component)
    a = launch(frames, monkeypatch, login=False)
    with a.prepared_input_frame(lambda: frames[0][1]):
        if case == 'ok':
            result = a.click('LOGIN_ANNOUNCE')
            assert result.generation == 330 and result.path == BULLETIN_CLOSE
            assert not a.appear('LOGIN_ANNOUNCE_2')
            with pytest.raises(SemanticGateClosed):
                a.click('LOGIN_ANNOUNCE_2')
        else:
            with pytest.raises(SemanticGateClosed):
                a.click('LOGIN_ANNOUNCE')
    assert sum(len(b.taps) for b, _ in frames) == (1 if case == 'ok' else 0)


@pytest.mark.parametrize('alias', ['LOGIN_ANNOUNCE', 'LOGIN_ANNOUNCE_2'])
@pytest.mark.parametrize('case', ['ok', 'late-motion', 'no-server', 'repeated'])
def test_moving_bulletin_uses_one_settled_frame_and_the_unchanged_bridge(monkeypatch, alias, case):
    frames = [panel(891, 1203.359, 85.595), panel(892, 1204, 82.912), panel(895), panel(898)]
    _, final = panel(901, y=84.667 if case == 'late-motion' else 82.667)
    profile = EnRestart.from_config(*settings())
    bridge = profile.make_bridge(profile.serial, PACKAGE)
    bridge.pid = 1234
    bridge.package_pid = lambda: 1234
    bridge.foreground_component = lambda: COMPONENT
    bridge.frame = lambda: (final, final.read_state(), final.read_ui_state())
    if case != 'no-server':
        profile.events.append(dict(pid=1234, surface='server', generation=390))
    if case == 'repeated':
        profile.events.append(dict(pid=1234, surface='bulletin_close', generation=771))
    for _, reader in frames:
        reader._tap_backend = bridge.tap
    a = launch(frames, monkeypatch)
    with patch.object(AdbObserverBridge, 'tap') as send, a.prepared_input_frame(lambda: frames[0][1]):
        if case == 'ok':
            result = a.click(alias)
            assert result.generation == 898 and result.semantic_id == 'overlay/bulletin/close'
            assert not a.appear('LOGIN_ANNOUNCE_2' if alias == 'LOGIN_ANNOUNCE' else 'LOGIN_ANNOUNCE')
            send.assert_called_once_with(1204, 83)
            assert profile.events[-1] == {'pid': 1234, 'generation': 901, 'surface': 'bulletin_close'}
        else:
            with pytest.raises(SemanticGateClosed):
                a.click(alias)
            send.assert_not_called()


@pytest.mark.parametrize('case', ['duplicate', 'covered', 'sprite', 'different', 'missing', 'loading', 'pid',
                                  'old', 'frozen', 'incomplete', 'split', 'background', 'input', 'moving'])
def test_bulletin_does_not_dispatch_before_proof(monkeypatch, case):
    frames = [panel(10)]
    if case == 'frozen':
        frames += [panel(10) for _ in range(11)]
    elif case == 'moving':
        frames += [panel(n, y=110-n) for n in range(11, 22)]
    else:
        frames.append(panel(9 if case == 'old' else 11, case=case))
    a = launch(frames, monkeypatch)
    with a.prepared_input_frame(lambda: frames[0][1]), pytest.raises(SemanticGateClosed):
        a.click('LOGIN_ANNOUNCE')
    assert not any(b.taps for b, _ in frames)


@pytest.mark.parametrize('case', ['ok', 'covered', 'no-dock', 'foreign', 'duplicate', 'sprite',
                                  'split', 'incomplete', 'pid', 'background'])
def test_inherited_bulletin_only_requests_native_server_verification(monkeypatch, case):
    frames = [panel(10), panel(11, case=case)]
    runtime = NS(package=PACKAGE, component=COMPONENT)
    handle = NS(pid=1234, foreground_component=lambda: COMPONENT)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=frames[0][1]))
    monkeypatch.setattr(device, 'current_pid', lambda _: 1234)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    samples = iter(frames)
    def frame():
        reader = next(samples)[1]
        return reader, reader.read_state(), reader.read_ui_state()
    profile = NS(bridge=NS(pid=1234, verify_environment=Mock(), frame=frame),
                 native_schedule=True, server='Washington', verified_pid=None)
    if case == 'ok':
        result = module.verify_running_client(runtime, session, 1234, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'verify-selected-server'
        assert result['inherited'] == 'home-bulletin' and result['generations'] == [10, 11]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, 1234, en_profile=profile)
    assert not any(b.taps for b, _ in frames) and profile.verified_pid is None
