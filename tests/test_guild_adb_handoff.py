"""A dropped local ADB link cannot carry a stale guild input across reconnection."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter import AdbRuntimeHandle, StaleFrameError, semantic_runtime_fingerprint_sha256
from alas_headless.oracle.errors import ObserverForwardRestored, ObserverTransportError
from tests.test_observer_tcp_device_recovery import missing, rig


def guild(monkeypatch, *, drop_at=2, change=None, empty=False):
    from tests.test_semantic_oracle_guild import GuildSemanticOracleTests as GuildCases
    b = GuildCases()._navigation_backend(selected='office')
    bridge = rig('127.0.0.1:16544')
    bridge.pid = b.snapshot['pid']
    bridge.prefer_top_resumed = True
    bridge.transport.request = b.request
    new_connection = Mock()
    new_connection.request = Mock(side_effect=b.request)
    monkeypatch.setattr('alas_headless.oracle.transport.TcpObserverTransport', lambda *a, **k: new_connection)
    bridge.tap = b.tap
    bridge.swipe = b.swipe
    activity = ('ACTIVITY MANAGER TOP-RESUMED (dumpsys activity top-resumed)\n'
                f'app=ProcessRecord{{abc {bridge.pid}:{bridge.package}/u0a1}}\n'
                f'mActivityComponent={b.foreground}\nstate=RESUMED')
    device = SimpleNamespace(bound=True, checks=0, commands=[], restored=False)

    def adb(command, **kwargs):
        device.commands.append(command)
        if command == ('shell', 'dumpsys', 'activity', 'top-resumed'):
            device.checks += 1
            if device.checks == drop_at or (change == 'twice' and device.restored):
                device.bound = False
                if empty:
                    return ''
                raise missing(bridge.serial)
            if change == 'foreign' and device.restored:
                return activity.replace(b.foreground, 'other/.Activity')
            return activity
        if command == ('forward', '--list'):
            return 'other tcp:23456 tcp:1000' if change == 'reassigned' else ''
        if command == ('shell', 'pidof', bridge.package):
            if ((drop_at == 'pid-check' and device.commands.count(command) == 1)
                    or change == 'lost-again'):
                device.bound = False
            if not device.bound:
                raise missing(bridge.serial)
            return '444' if change == 'pid' else str(bridge.pid)
        if command == ('devices', '-l'):
            return ('List of devices attached\n127.0.0.1:16576 device\n'
                    + (bridge.serial + ' offline\n' if change == 'offline' else ''))
        if command == ('connect', bridge.serial):
            device.bound = True
            return 'connected'
        if command == ('forward', 'tcp:0', 'localabstract:alas.g3.' + str(bridge.pid)):
            device.restored = True
            for projection in b.snapshot, b.ui, b.buttons:
                projection['generation'] += int(change != 'same-frame')
            if change in ('already', 'different-tab'):
                b.ui = GuildCases()._navigation_backend(selected='battle' if change == 'already' else 'main').ui
                b.ui['generation'] = b.snapshot['generation']
            if change == 'wrong-page':
                b.buttons['buttons'].clear()
                b.buttons['button_count'] = 0
            return '34567'
        raise AssertionError(command)

    bridge._run = adb
    revision = b.snapshot['driver_revision']
    fp = semantic_runtime_fingerprint_sha256(package=bridge.package, component=b.foreground,
                                             driver_revision=revision, required_primary_abi='x86_64')
    session = AlasSemanticSession(driver_revision=revision,
        runtime_handle=AdbRuntimeHandle(bridge, fingerprint_sha256=fp))
    return b, bridge, device, session


@pytest.mark.parametrize('drop_at, empty', [(1, True), (1, False), (2, True), (2, False), ('pid-check', False)])
def test_local_reconnect_discards_old_frame_and_dispatches_one_guild_switch(monkeypatch, drop_at, empty):
    b, bridge, device, session = guild(monkeypatch, drop_at=drop_at, empty=empty)
    receipt = session.open().ensure_guild_section('operations')
    assert receipt.semantic_id == 'guild/nav/operations' and receipt.generation == 11
    assert len(b.taps) == session.open().oracle.input_dispatch_count == 1
    assert bridge.port == 34567
    assert [c for c in device.commands if c[0] == 'connect'] == [('connect', bridge.serial)]
    assert not any(c[0] in ('disconnect', 'kill-server', 'start-server') for c in device.commands)


@pytest.mark.parametrize('change', ['pid', 'reassigned', 'offline', 'same-frame', 'foreign', 'already',
                                    'wrong-page', 'different-tab', 'twice', 'lost-again'])
def test_unproven_transfer_does_not_click(monkeypatch, change):
    monkeypatch.setattr('alas_headless.adapter.semantic.session.time.sleep', lambda _: None)
    b, bridge, device, session = guild(monkeypatch, change=change)
    with pytest.raises((SemanticGateClosed, ObserverTransportError, StaleFrameError)):
        session.open().ensure_guild_section('operations')
    assert not b.taps
    if change in ('reassigned', 'offline'):
        assert ('connect', bridge.serial) not in device.commands


def test_post_dispatch_loss_does_not_replay_input(monkeypatch):
    b, _, _, session = guild(monkeypatch, drop_at=3)
    with pytest.raises(ObserverForwardRestored):
        session.open().ensure_guild_section('operations')
    assert len(b.taps) == session.open().oracle.input_dispatch_count == 1


@pytest.mark.parametrize('serial', ['emulator-5554', '127.0.0.2:5555', 'android.example:5555'])
def test_foreground_loss_never_connects_to_another_peer(serial):
    bridge = rig(serial)
    bridge.prefer_top_resumed = True
    bridge._run = Mock(side_effect=missing(serial))
    with pytest.raises(ObserverTransportError):
        bridge.foreground_component()
    assert bridge._run.call_count == 1
