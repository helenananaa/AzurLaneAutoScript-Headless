"""Warm attachment after native beacon assist leaves META milestones open."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless.instances import device
from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_oracle
from tests.test_meta_reward_entry import sync_backend
from tests.test_original_scheduler_strategy_copy import module


def completed(generation, change=None):
    b = sync_backend(claimed=1 if change == 'pending' else 2)
    back = make_button('back', 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back',
                       raycast_top=change != 'covered')
    back['instance_id'] = -3 if change == 'remounted' else -1
    more, = b.buttons['buttons']
    more.update(instance_id=-2, raycast_top=False)
    buttons = [more, back]
    if change == 'duplicate':
        buttons.append(dict(back))
    if change == 'modal':
        buttons.append(make_button('other', 'OverlayCamera/Overlay/UIMain/Other/confirm'))
    if change == 'reordered':
        buttons.reverse()
        b.ui['images'].reverse()
    if change == 'missing':
        more.pop('instance_id')
    b.buttons = make_buttons(buttons, generation=generation)
    b.ui['generation'] = b.snapshot['generation'] = generation
    if change == 'partial':
        b.ui['image_truncated'] = True
    if change == 'split':
        b.ui['generation'] += 1
    return b, make_oracle(b)


@pytest.mark.parametrize('case', ['complete', 'reordered', 'selected', 'pending', 'remounted', 'covered',
                                  'duplicate', 'modal', 'partial', 'split', 'missing', 'stale', 'pid'])
def test_meta_sync_needs_two_complete_unchanged_frames(case, monkeypatch):
    a, first = completed(12)
    b, last = completed(12 if case == 'stale' else 13, case)
    source = NS(read_state=Mock(side_effect=[completed(g)[1].read_state() for g in (10, 11)]))
    adapter = NS(oracle=source, _require_frame_observation_oracle=Mock(side_effect=[first] + [last] * 5))
    handle = NS(pid=1234, foreground_component=lambda: first.fingerprint.component)
    session = NS(runtime_handle=handle, refresh_frame=Mock(), open=lambda: adapter)
    runtime = NS(component=first.fingerprint.component, package=first.fingerprint.package)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    monkeypatch.setattr(device, 'current_pid', Mock(side_effect=[1234, 5678 if case == 'pid' else 1234]))
    if case in ('complete', 'selected', 'reordered'):
        result = module.verify_running_client(runtime, session, 1234, cn_server='server' if case == 'selected' else '')
        assert result['mode'] == ('restart' if case == 'selected' else 'attach')
        assert result['result_generations'] == [12, 13]
    else:
        with pytest.raises((SemanticGateClosed, RuntimeError)):
            module.verify_running_client(runtime, session, 1234)
    assert not a.taps and not b.taps
