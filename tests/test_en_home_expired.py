"""An expired final EN home observation never authorizes input or a second login."""

from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest

from alas_headless.adapter.en_restart import EnRestart
from alas_headless.oracle.errors import SemanticGateClosed, SemanticSnapshotStale
from tests.test_en_restart import settings


def test_expired_home_read_discards_incomplete_streak(monkeypatch):
    profile = EnRestart.from_config(*settings())
    bridge = profile.bridge = Mock(pid=9)
    profile.events.append(dict(surface="server", pid=9))
    bridge._run.return_value = "vendor=Google Inc. (NULL) renderer=ANGLE (NULL, NULL, )"
    monkeypatch.setattr("alas_headless.adapter.en_restart.time.sleep", lambda _: None)

    def frame(n):
        oracle = Mock()
        oracle._blocking_rules.return_value = []
        return oracle, NS(generation=n, buttons=[]), NS(images=[], snapshot={"age_ms": 20})

    bridge.frame.side_effect = [frame(1), frame(2), SemanticSnapshotStale(1290, 1200),
                                frame(3), frame(4), frame(5)]
    result = profile.verify_home()
    assert [sample["generation"] for sample in result["frames"]] == [3, 4, 5]
    assert result["expired_samples"] == 1 and profile.verified_pid == bridge.pid
    bridge._run.assert_called_once()
    assert not bridge._native_input.called


@pytest.mark.parametrize('case', ['frozen', 'identity', 'uncertain', 'invalid'])
def test_no_home_permission_if_projection_cannot_be_verified(monkeypatch, case):
    profile = EnRestart.from_config(*settings())
    bridge = profile.bridge = Mock(pid=9)
    profile.events.append(dict(surface="server", pid=9))
    bridge._run.return_value = "vendor=Google Inc. (NULL) renderer=ANGLE (NULL, NULL, )"
    monkeypatch.setattr("alas_headless.adapter.en_restart.time.sleep", lambda _: None)

    def failure():
        if case == 'identity':
            bridge.pid = 10
        if case == 'invalid':
            raise SemanticGateClosed("incomplete projection")
        exc = SemanticSnapshotStale(1300, 1200)
        exc.input_outcome_uncertain = case == 'uncertain'
        raise exc

    bridge.frame.side_effect = failure
    with pytest.raises(SemanticGateClosed):
        profile.verify_home()
    assert bridge.frame.call_count == (5 if case == 'frozen' else 1)
    assert profile.verified_pid is None
    assert not bridge._native_input.called
