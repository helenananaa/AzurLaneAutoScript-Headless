from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.dorm import DormAdapterPorts


def panel(position=1, count=10, food=16240):
    button = NS(path="50004/icon_bg", bounds=position, point=position)
    item = NS(item_id=50004, value=5000, count=count, button=button)
    return NS(items=[item], capacity=40000, food=food)


def reader(monkeypatch, generations, panels):
    monkeypatch.setattr("alas_headless.adapter.semantic.dorm.time.sleep", lambda _: None)
    port = Mock()
    port._require_frame_observation_oracle.return_value.read_state.side_effect = [
        NS(generation=g) for g in generations]
    port._fresh_dorm_feed_state.side_effect = panels
    return port


def test_wait_for_stationary_card_across_frames(monkeypatch):
    final = panel(position=3, food=16222)
    port = reader(monkeypatch, [1, 2, 3, 4], [panel(2), panel(3), final])
    assert DormAdapterPorts._settled_en_food_panel(port, panel(), 0) is final
    port._dispatch_mutation.assert_not_called()


@pytest.mark.parametrize("generation,second", [
    (1, panel()), (2, panel(count=9)), (2, panel(food=21240)), (2, panel(food=15240)),
])
def test_changed_inventory_or_stale_frame_blocks_input(monkeypatch, generation, second):
    port = reader(monkeypatch, [1, generation], [second])
    with pytest.raises(SemanticGateClosed):
        DormAdapterPorts._settled_en_food_panel(port, panel(), 0)
    port._dispatch_mutation.assert_not_called()


def test_moving_card_stops_without_input(monkeypatch):
    port = reader(monkeypatch, range(6), [panel(pos) for pos in range(2, 7)])
    with pytest.raises(SemanticGateClosed, match="did not settle"):
        DormAdapterPorts._settled_en_food_panel(port, panel(), 0)
    port._dispatch_mutation.assert_not_called()
