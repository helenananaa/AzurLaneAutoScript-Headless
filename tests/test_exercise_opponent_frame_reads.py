"""Inspect four changing rivals without re-polling a frame's projections."""
import copy
import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.frame import _FrameBoundSemanticOracle
from alas_headless.oracle.errors import SemanticNavigationPending
from tests.test_frame_post_input_foreground import session_for_meta
from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_image, make_text, make_ui


def workflow(drift=False, foreign_on_detail=False):
    backend, session, _ = session_for_meta('exercise-retained-r185.json')
    overview = copy.deepcopy((backend.snapshot, backend.buttons, backend.ui))
    powers = tuple(session.open().oracle.exercise_opponent_power(i) for i in range(1, 5))
    generation = max(p['generation'] for p in overview)
    detail = 'root/OverlayCamera/Overlay/UIMain/RivalInfoUI(Clone)/'

    def transition():
        nonlocal generation
        generation += 1
        if len(backend.taps) % 2:
            rival = (len(backend.taps) + 1) // 2
            backend.snapshot = copy.deepcopy(overview[0])
            area = {'left': 0, 'top': 0, 'right': 1280, 'bottom': 720}
            start = detail+'ships_container/start_btn'
            backend.buttons = make_buttons([
                dict(make_button('bg', detail+'bg', bounds=area, raycast_top=None), instance_id=-100),
                dict(make_button('start_btn', start, raycast_top=None), instance_id=-200),
                *copy.deepcopy(overview[1]['buttons']),
            ])
            backend.ui = make_ui([
                *copy.deepcopy(overview[2]['texts']),
                make_text('rival', detail+'info/title_miex'),
                *[make_text(str(value), detail+'ships_container/'+fleet+'_comprehensive/Text')
                  for value, fleet in zip(powers[rival-1], ('main', 'vanguard'))],
                *[make_text(str(level), detail+'ships_container/ships/'+fleet+
                           '/ShipCardTpl(Clone)/content/dockyard/lv/Text')
                  for fleet, level in [('main', 100+rival), ('vanguard', 120+rival)]],
            ], images=[
                *copy.deepcopy(overview[2]['images']),
                dict(make_image(detail+'bg', 'bg', area), raycast_target=True),
                make_image(start, 'bat_start', {'left':620,'right':660,'top':340,'bottom':380}),
            ])
            if foreign_on_detail:
                backend.foreground = 'unrelated/.Activity'
        else:
            backend.snapshot, backend.buttons, backend.ui = copy.deepcopy(overview)
        for p in (backend.snapshot, backend.buttons, backend.ui):
            p.update(generation=generation, pid=overview[0]['pid'],
                     driver_revision=overview[0]['driver_revision'])
        if drift:
            backend.buttons['buttons'].reverse()
            backend.ui['texts'].reverse()
            backend.buttons['optional_upstream_metadata'] = True

    refresh = session.refresh_frame

    def refresh_detail(*args, **kwargs):
        nonlocal generation
        if len(backend.taps) % 2:
            generation += 1
            for part in (backend.snapshot, backend.buttons, backend.ui):
                part['generation'] = generation
        return refresh(*args, **kwargs)

    session.refresh_frame = refresh_detail
    backend.on_tap = transition
    backend.foreground_requests = 0
    backend.requests.clear()
    return backend, session, powers


@pytest.mark.parametrize('drift', [False, True])
def test_four_rivals_use_coherent_frame_reads_and_preserve_values(drift):
    from tests.test_original_scheduler_strategy_copy import module
    backend, session, powers = workflow(drift)
    task = dict(command='exercise', actions=[], native_taps=backend.taps)
    module.record_direct_actions(session.open(), lambda: task, [])
    assert session.exercise_opponents() == tuple(
        (power, (100+i, 0, 0, 120+i, 0, 0)) for i, power in enumerate(powers, 1))
    assert len(backend.taps) == 8
    assert session.open().oracle.input_dispatch_count == 8
    assert [a['semantic_id'] for a in task['actions']] == [
        name for i in range(1, 5) for name in (f'exercise/opponent/{i}', 'exercise/opponent/back')]
    # Includes actual-input foreground checks; repeated passive parsing adds none.
    assert backend.foreground_requests < 60


def test_foreground_loss_after_selection_never_closes_or_selects_another_rival(monkeypatch):
    from tests.test_original_scheduler_strategy_copy import module
    backend, session, _ = workflow(foreign_on_detail=True)
    task = dict(command='exercise', actions=[], native_taps=backend.taps)
    module.record_direct_actions(session.open(), lambda: task, [])
    # This is an established runtime, not initial game startup; avoid spending
    # its long startup observation allowance on an offline foreign activity.
    session._INITIAL_GAME_STARTUP_RETRY_ATTEMPTS = 0
    clock = [0.0]
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.sleep',
                        lambda seconds: clock.__setitem__(0, clock[0]+seconds))
    with pytest.raises(SemanticGateClosed):
        session.exercise_opponents()
    assert [a['semantic_id'] for a in task['actions']] == ['exercise/opponent/1']
    assert len(backend.taps) == 1


def test_expired_overview_is_reacquired_before_first_rival_input(monkeypatch):
    backend, session, powers = workflow()
    now = [session._frame_clock.borrow().captured_monotonic_ns]
    session._frame_clock._monotonic_ns = lambda: now[0]
    original = _FrameBoundSemanticOracle.exercise_opponent_power
    expired = []
    def slow_powers(reader, index):
        result = original(reader, index)
        if index == 4 and not expired:
            assert not backend.taps
            now[0] += 11_000_000_000
            expired.append(reader)
        return result
    monkeypatch.setattr(_FrameBoundSemanticOracle, 'exercise_opponent_power', slow_powers)
    assert session.exercise_opponents() == tuple(
        (power, (100+i, 0, 0, 120+i, 0, 0)) for i, power in enumerate(powers, 1))
    assert len(expired) == 1
    assert len(backend.taps) == session.open().oracle.input_dispatch_count == 8


def closing_detail_workflow(monkeypatch, drift=False, stuck=False):
    backend, session, powers = workflow(drift)
    transition = backend.on_tap
    closing = [False]
    waits = []
    clock = [0.0]
    def tap():
        if closing[0]:
            raise AssertionError('next rival selected through closing detail underlay')
        if len(backend.taps) % 2:
            transition()
        else:
            # A real closing frame keeps both its detail and overview alive.
            for payload in (backend.snapshot, backend.buttons, backend.ui):
                payload['generation'] += 1
            closing[0] = True
    def settle(interval):
        if not closing[0] and len(backend.taps) % 2:
            clock[0] += interval
            return
        assert closing[0] and len(backend.taps) % 2 == 0
        waits.append(interval)
        clock[0] += 21 if stuck else interval
        if not stuck:
            transition()
            closing[0] = False
    backend.on_tap = tap
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.sleep', settle)
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.monotonic', lambda: clock[0])
    return backend, session, powers, waits


@pytest.mark.parametrize('drift', [False, True])
def test_closing_detail_underlay_is_not_a_completed_return(monkeypatch, drift):
    backend, session, powers, waits = closing_detail_workflow(monkeypatch, drift)
    assert session.exercise_opponents() == tuple(
        (power, (100+i, 0, 0, 120+i, 0, 0)) for i, power in enumerate(powers, 1))
    assert waits == [.25] * 4
    assert len(backend.taps) == session.open().oracle.input_dispatch_count == 8


def test_stuck_closing_detail_never_selects_next_rival(monkeypatch):
    backend, session, _, waits = closing_detail_workflow(monkeypatch, stuck=True)
    with pytest.raises(SemanticGateClosed, match='detail did not close'):
        session.exercise_opponents()
    assert waits == [.25]
    assert len(backend.taps) == session.open().oracle.input_dispatch_count == 2


def test_fourth_rival_timeout_keeps_the_overview_without_an_extra_input(monkeypatch):
    backend, session, _ = workflow()
    transition = backend.on_tap
    clock = [0.0]
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.sleep',
                        lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    def fourth_stays_on_overview():
        if len(backend.taps) != 7:
            transition()
            return
        for part in (backend.snapshot, backend.buttons, backend.ui):
            part['generation'] += 1

    backend.on_tap = fourth_stays_on_overview
    with pytest.raises(SemanticNavigationPending) as caught:
        session.exercise_opponents()
    assert caught.value.semantic_id == 'exercise/opponent/4'
    assert caught.value.generation > caught.value.receipt.generation
    assert len(backend.taps) == 7


@pytest.mark.parametrize("fault", [
    "power", "counter", "bg", "covered", "anchor", "remounted", "stale", "extra-input",
    "level", "missing-start", "unknown-plane", "incomplete",
])
def test_no_back_or_next_selection_when_new_rival_frame_is_not_proven(monkeypatch, fault):
    backend, session, _ = workflow()
    waits = []

    def change_detail(_):
        assert len(backend.taps) == 1
        waits.append(True)
        items = backend.ui["texts"]
        images = backend.ui["images"]
        buttons = backend.buttons["buttons"]
        def change(label, value):
            next(t for t in items if t["path"].endswith(label))["text"] = value

        background = next(v for v in images if v["path"].endswith("/RivalInfoUI(Clone)/bg"))
        if fault == "power":
            change("ships_container/main_comprehensive/Text", "1")
        elif fault == "counter":
            change("season_info/count", "1/10")
        elif fault == "bg":
            background["raycast_target"] = False
        elif fault == "covered":
            images.append(dict(background, path=background["path"]+"/mask", name="mask"))
            backend.ui["image_count"] = len(images)
        elif fault == "anchor":
            next(v for v in images if v["path"].endswith("backBtn/mask/Image"))["sprite"] = "wrong"
        elif fault == "remounted":
            buttons[0]["instance_id"] = -321
        elif fault == "stale":
            session.refresh_frame = lambda: None
        elif fault == "extra-input":
            session.open().oracle._mark_input_dispatched()
        elif fault == "level":
            change("ships_container/ships/main/ShipCardTpl(Clone)/content/dockyard/lv/Text", "1")
        elif fault == "missing-start":
            next(v for v in buttons if v["name"] == "start_btn")["interactable"] = False
        elif fault == "unknown-plane":
            next(v for v in images if v["path"].endswith("backBtn/mask/Image"))["active_in_hierarchy"] = False
        else:
            backend.ui["text_truncated"] = True

    monkeypatch.setattr("alas_headless.adapter.semantic.session_tasks.time.sleep", change_detail)
    with pytest.raises(SemanticGateClosed):
        session.exercise_opponents()
    assert waits == [True] and len(backend.taps) == 1
