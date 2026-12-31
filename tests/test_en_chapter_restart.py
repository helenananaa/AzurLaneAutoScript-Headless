"""An idle post-sortie chapter only permits a fresh ALAS server check."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module


def chapter(case):
    root = 'UICamera/Canvas/UIMain/LevelMainScene(Clone)/'
    back = make_button('back_button', root + 'top/top_chapter/back_button', raycast_top=case != 'covered')
    switch = 'btn_normal' if case in ('hard', 'wrong-mode') else 'btn_elite'
    buttons = [back, make_button(switch, root + 'main/left_chapter/buttons/' + switch)]
    texts = [make_text("Mariana's Turmoil Pt. 1", root + 'top/top_chapter/title_chapter/name')]
    for i in (3, 4):
        ch = 11 if case == 'mixed' and i == 4 else 12
        ident = ch * 100 + i + (10000 if case == 'hard' else 0)
        path = root + f'float/levels/items/Chapter_{ident}/main'
        buttons.append(make_button('main', path, raycast_top=case != 'disabled'))
        texts.extend([
            make_text(f'{ch}–{i}  ', path + '/info/bk/title_form/title_index'),
            make_text(f'Stage {i}', path + '/info/bk/title_form/title'),
        ])
    if case == 'ambiguous':
        texts.append(dict(texts[0]))
    if case == 'duplicate':
        buttons.append(dict(back))
    if case == 'truncated':
        texts[0]['flags'] |= 0x10
    if case == 'no-switch':
        del buttons[1]
    b = FakeBackend(buttons)
    b.ui = make_ui(texts)
    b.foreground = COMPONENT
    for part in b.snapshot, b.buttons, b.ui:
        part['package'] = PACKAGE
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, o


@pytest.mark.parametrize('case', [
    'normal', 'hard', 'wrong-mode', 'mixed', 'ambiguous', 'changed', 'covered', 'disabled',
    'duplicate', 'split', 'truncated', 'no-switch',
])
def test_chapter_restart_needs_two_consistent_idle_frames(monkeypatch, case):
    b, o = chapter(case)
    runtime = NS(package=PACKAGE, component=COMPONENT)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    observations = []

    def frame():
        # Each bridge pair has its own immutable reader, including the first
        # one inspected after the second generation has been published.
        current, reader = chapter(case)
        observations.append(current)
        for part in current.snapshot, current.buttons, current.ui:
            part['generation'] += len(observations)
        if case == 'split':
            current.ui['generation'] += 1
        if case == 'changed' and current.snapshot['generation'] == 12:
            current.ui['texts'][0]['text'] = 'Another chapter'
        return reader, reader.read_state(), reader.read_ui_state()

    profile = NS(bridge=NS(pid=handle.pid, verify_environment=Mock(), frame=frame),
                 native_schedule=True, server='Washington', verified_pid=None)
    if case in ('normal', 'hard'):
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'verify-selected-server'
        assert result['inherited'] == 'campaign-chapter' and result['generations'] == [11, 12]
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert profile.verified_pid is None
    assert observations and all(not raw.taps and not raw.swipes for raw in [b, *observations])
