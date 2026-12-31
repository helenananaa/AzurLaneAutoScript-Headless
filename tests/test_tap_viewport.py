"""A Unity point outside the viewport cannot consume a dispatch or hit ADB."""

from unittest.mock import Mock

import pytest

from alas_headless.adapter.frame import _FrameBoundSemanticOracle
from alas_headless.oracle.errors import SemanticInputBlocked
from tests.semantic_support.observer_fixtures import FakeBackend, make_oracle


@pytest.mark.parametrize('frozen', [False, True])
@pytest.mark.parametrize('x,y', [(2238, 293), (1280, 719), (1, 720), (-.1, 0), (0, -2),
                                 (1279.8, 231), (400, float('nan')), (float('inf'), 11)])
def test_outside_point_is_refused_before_preflight_or_backend(frozen, x, y):
    backend = FakeBackend([])
    live = make_oracle(backend)
    preflight = live._input_preflight = Mock()
    reader = live
    if frozen:
        reader = _FrameBoundSemanticOracle(
            backend.request, backend.foreground_component, backend.tap, live.fingerprint,
            frame_guard=lambda: None, input_dispatch_counter=lambda: live.input_dispatch_count)
    state = reader.read_state()
    with pytest.raises(SemanticInputBlocked, match='画面外') as exc:
        reader._tap(x, y)
    assert exc.value.generation == state.generation and reader.input_dispatch_count == 0
    preflight.assert_not_called()
    assert not backend.taps


def test_visible_edges_keep_exact_coordinates_and_one_dispatch_each():
    backend = FakeBackend([])
    reader = make_oracle(backend)
    reader.read_state()
    reader._tap(0, 0)
    reader._tap(1279, 719)
    assert backend.taps == [(0, 0), (1279, 719)]
    assert reader.input_dispatch_count == 2
