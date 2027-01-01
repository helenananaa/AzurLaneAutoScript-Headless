"""Exercise refresh observed late after an idle wait on a semantic client."""
from contextlib import nullcontext
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.test_alas_config_branch_compatibility import method


def test_stop_during_a_bout_yields_after_result_before_next_attempt():
    from threading import Event
    from tests.test_original_scheduler_strategy_copy import module

    stop = Event()
    log = []
    remaining = Mock(ocr=Mock(side_effect=[10, 9]))
    run = method("module/exercise/exercise.py", "Exercise", "run", page_exercise=object(),
                 OCR_PERIOD_REMAIN=Mock(ocr=Mock(return_value=timedelta(days=7))),
                 OCR_EXERCISE_REMAIN=remaining)
    config = SimpleNamespace(
        Exercise_ExerciseStrategy="aggressive", Exercise_OpponentChooseMode="max_exp",
        Exercise_OpponentTrial=1, Exercise_LowHpThreshold=0.4, Exercise_LowHpConfirmWait=0.1,
        Exercise_OpponentRefreshValue=0, Exercise_OpponentRefreshRecord=datetime(2026, 12, 31, 12),
        task_delay=Mock())
    session = SimpleNamespace(exercise_execute_allowed=lambda: True,
                              exercise_wait_overview=lambda: log.append("overview"))

    def bout():
        log.append("battle")
        stop.set()
        log.append("result")
        return True

    host = SimpleNamespace(config=config, device=SimpleNamespace(semantic_adapter=session, image=object()),
                           ui_ensure=Mock(), _get_opponent_change_count=lambda: 0,
                           _get_exercise_strategy=lambda: (0, None), _exercise_once=bout)
    record = {"command": "exercise"}
    with module.exercise_stop_boundary(session, record, stop, Mock()), pytest.raises(SystemExit) as caught:
        run(host)
    assert caught.value.code == 0 and record["operator_interrupted"] == "exercise-overview"
    assert log == ["battle", "result", "overview"]
    remaining.ocr.assert_called_once()
    config.task_delay.assert_not_called()


@pytest.mark.parametrize("hour", [0, 12, 18])
@pytest.mark.parametrize("seconds, count, semantic, preserve, allowed, recheck", [
    (6, 0, True, 0, True, True),
    (119, 0, True, 0, True, True),
    (120, 0, True, 0, True, False),
    (225, 0, True, 0, True, False),
    (22, 1, True, 0, True, False),
    (22, 0, False, 0, True, False),
    (22, 0, True, 5, True, False),
    (22, 0, True, 0, False, False),
])
def test_recheck_only_an_initial_empty_result_near_server_update(
        hour, seconds, count, semantic, preserve, allowed, recheck):
    update = datetime(2026, 12, 20, hour)
    remaining = Mock(ocr=Mock(side_effect=[count, 0]))
    last = Mock(return_value=update)
    run = method("module/exercise/exercise.py", "Exercise", "run",
                 datetime=SimpleNamespace(now=lambda: update + timedelta(seconds=seconds)),
                 timedelta=timedelta, get_server_last_update=last, page_exercise=object(),
                 OCR_PERIOD_REMAIN=Mock(ocr=Mock(return_value=timedelta(days=7))),
                 OCR_EXERCISE_REMAIN=remaining)
    config = SimpleNamespace(
        Exercise_ExerciseStrategy="aggressive", Exercise_OpponentChooseMode="max_exp",
        Exercise_OpponentTrial=1, Exercise_LowHpThreshold=0.4, Exercise_LowHpConfirmWait=0.1,
        Exercise_OpponentRefreshValue=0, Exercise_OpponentRefreshRecord=update,
        Scheduler_ServerUpdate="00:00, 12:00, 18:00", multi_set=nullcontext, set_record=Mock(),
        task_delay=Mock())
    session = SimpleNamespace(exercise_execute_allowed=lambda: allowed) if semantic else None
    host = SimpleNamespace(config=config, device=SimpleNamespace(semantic_adapter=session, image=object()),
                           ui_ensure=Mock(), _get_opponent_change_count=lambda: 0, remain=0,
                           _get_exercise_strategy=lambda: (preserve, None), _exercise_once=Mock(return_value=True))
    run(host)
    if recheck:
        last.assert_called_once_with(config.Scheduler_ServerUpdate)
        config.task_delay.assert_called_once_with(target=update + timedelta(minutes=2))
    else:
        config.task_delay.assert_called_once_with(server_update=True)
    assert host._exercise_once.call_count == count
    assert remaining.ocr.call_count == (count + 1 if allowed else 0)
