from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.semantic.dorm import DormAdapterPorts
from tests.semantic_support.fake_oracle import FakeOracle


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
    assert DormAdapterPorts._settled_food_panel(port, panel(), 0) is final
    port._dispatch_mutation.assert_not_called()


@pytest.mark.parametrize("generation,second", [
    (1, panel()), (2, panel(count=9)), (2, panel(food=21240)), (2, panel(food=15240)),
])
def test_changed_inventory_or_stale_frame_blocks_input(monkeypatch, generation, second):
    port = reader(monkeypatch, [1, generation], [second])
    with pytest.raises(SemanticGateClosed):
        DormAdapterPorts._settled_food_panel(port, panel(), 0)
    port._dispatch_mutation.assert_not_called()


def test_moving_card_stops_without_input(monkeypatch):
    port = reader(monkeypatch, range(6), [panel(pos) for pos in range(2, 7)])
    with pytest.raises(SemanticGateClosed, match="did not settle"):
        DormAdapterPorts._settled_food_panel(port, panel(), 0)
    port._dispatch_mutation.assert_not_called()


def test_later_card_waits_for_animation_and_refuses_a_second_debit(monkeypatch):
    final = panel(position=2, count=9)
    port = reader(monkeypatch, [1, 2, 3], [panel(2, count=9), final])
    assert DormAdapterPorts._settled_food_panel(port, panel(count=9), 0, after_feed=True) is final
    port = reader(monkeypatch, [3, 4], [panel(2, count=8)])
    with pytest.raises(SemanticGateClosed, match="inventory changed"):
        DormAdapterPorts._settled_food_panel(port, final, 0, after_feed=True)
    port._dispatch_mutation.assert_not_called()


def test_second_feed_requires_fresh_stationary_card_after_proven_debit(monkeypatch):
    monkeypatch.setattr("alas_headless.adapter.semantic.dorm.time.sleep", lambda _: None)
    oracle = FakeOracle()
    oracle.fingerprint = NS(package="com.YoStarEN.AzurLane")
    def refresh():
        oracle.state_generation += 1
        state = oracle.dorm_feed_state_value
        position = 1 if not state.food else oracle.state_generation
        state.items[0].button = panel(position=position).items[0].button
    adapter = AlasSemanticAdapter(
        oracle, lambda: None, dorm_feed_budget=2,
        frame_observation_oracle=lambda: oracle, input_frame_refresher=refresh,
    )
    adapter.begin_dorm()
    with pytest.raises(SemanticGateClosed, match="did not settle"):
        adapter.dorm_feed_food(0, 2)
    assert oracle.click_calls == ["dorm/feed/item/50001"]
    assert adapter._dorm_feed_consumption_proofs[0]["consumed_units"] == 1


@pytest.mark.parametrize('package', ['com.bilibili.azurlane', 'com.YoStarEN.AzurLane'])
@pytest.mark.parametrize('third', ['delayed', 'unchanged', 'old-frame', 'interrupted'])
def test_native_batch_uses_verified_debits_and_never_retries_the_third_tap(monkeypatch, third, package):
    from dataclasses import replace
    from alas_headless.adapter.semantic.contracts import AlasSemanticDormFeedResultUnproven
    from tests.test_original_scheduler_strategy_copy import module

    # Initial balance and two debits from the 20:22 run. Further updates are
    # hypothetical, to distinguish a slow server from an unverified result.
    clock = [0.]
    monkeypatch.setattr('alas_headless.adapter.semantic.dorm.time.monotonic', lambda: clock[0])
    monkeypatch.setattr('alas_headless.adapter.semantic.dorm.time.sleep',
                        lambda delay: clock.__setitem__(0, clock[0] + delay))
    oracle = FakeOracle()
    oracle.fingerprint = NS(package=package)
    state = oracle.dorm_feed_state_value
    state.food = 19698
    card = state.items[3]
    card.value, card.count, card.button = 5000, 2009, panel().items[0].button
    times = []
    settled = False

    def debit():
        state.food += card.value
        card.count -= 1

    def tap(item_id):
        assert item_id == 50004
        times.append(clock[0])
        oracle.input_dispatch_count += 1
        if len(times) != 3:
            debit()
        return replace(oracle.click_receipt('dorm/feed/item/50004'), generation=oracle.state_generation)

    def refresh():
        nonlocal settled
        if len(times) != 3 or third != 'old-frame':
            oracle.state_generation += 1
        if len(times) == 3 and not settled and clock[0] - times[-1] >= 7:
            settled = True
            if third == 'interrupted':
                oracle.input_dispatch_count += 1
            if third != 'unchanged':
                debit()

    oracle.click_dorm_food = tap
    adapter = AlasSemanticAdapter(oracle, lambda: None, dorm_feed_budget=4,
        frame_observation_oracle=lambda: oracle, input_frame_refresher=refresh)
    record = {'command': 'dorm', 'actions': [], 'native_taps': times}
    module.record_direct_actions(adapter, lambda: record, [])
    adapter.begin_dorm()
    if third == 'delayed':
        assert len(adapter.dorm_feed_food(3, 4)) == 4
        assert times[3] - times[2] >= 7
        assert (state.food, card.count) == (39698, 2005)
    else:
        with pytest.raises(SemanticGateClosed) as caught:
            adapter.dorm_feed_food(3, 4)
        assert len(times) == 3
        if third == 'unchanged':
            error = caught.value
            assert isinstance(error, AlasSemanticDormFeedResultUnproven)
            assert error.observed_generation > error.receipt.generation
            assert (error.requested_count, error.verified_count, error.observed_consumed) == (4, 2, 2)
        else:
            assert not isinstance(caught.value, AlasSemanticDormFeedResultUnproven)
    assert len(record['actions']) == len(times)
    assert all(second - first >= 2 for first, second in zip(times, times[1:]))
    assert len(adapter._dorm_feed_consumption_proofs) == (4 if third == 'delayed' else 2)
