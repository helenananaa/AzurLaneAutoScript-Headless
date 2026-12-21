"""A new completion on the sidebar must not inherit the prior claim."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless.oracle.errors import SemanticGateClosed, SemanticInputTargetMissing
from alas_headless.semantic_oracle import CommissionRewardProof
from tests.test_alas_config_branch_compatibility import method
from tests.test_commission_reward_input_frame import host


def settled(generation):
    return CommissionRewardProof(1, 0, generation - 10, ("reward/award-info/close",), generation)


@pytest.mark.parametrize("drift", [False, True])
def test_distinct_completion_requires_newer_frame_and_a_settled_claim(drift):
    backend, session, adapter = host(drift)
    generation = backend.snapshot["generation"]
    with pytest.raises(SemanticGateClosed, match="settled claim"):
        session.commission_reward_arrived_after_claim(generation - 1)
    proof = settled(generation - 2)
    adapter._commission_context.reward_proof = proof
    assert session.commission_reward_arrived_after_claim(generation - 1)
    with pytest.raises(SemanticGateClosed, match="not proven"):
        session.commission_reward_arrived_after_claim(generation)
    assert adapter._commission_context.reward_proof is proof
    assert session.action_ledger.remaining("commission.reward") == 2
    assert not backend.taps


@pytest.mark.parametrize("change", ["contradictory", "covered", "absent"])
def test_unproven_finish_does_not_release_another_claim(change):
    backend, session, adapter = host()
    generation = backend.snapshot["generation"]
    adapter._commission_context.reward_proof = settled(generation - 2)
    owner = next(b for b in backend.buttons["buttons"] if b["path"].endswith("/event/frame/finish_btn"))
    if change == "covered":
        owner["raycast_top"] = False
    elif change == "absent":
        backend.buttons["buttons"].remove(owner)
        backend.buttons["button_count"] = len(backend.buttons["buttons"])
    else:
        for text in backend.ui["texts"]:
            if text["path"].endswith("/event/frame/counter/finished/Text"):
                text["text"] = "0"
    session.refresh_frame()
    if change == "absent":
        assert not session.commission_reward_arrived_after_claim(generation - 1)
    else:
        with pytest.raises(SemanticGateClosed):
            session.commission_reward_arrived_after_claim(generation - 1)
    assert not backend.taps
    assert session.action_ledger.remaining("commission.reward") == 2


class Handoff(Exception):
    pass


@pytest.mark.parametrize("arrival,missing,error", [
    ([True], None, Handoff),
    ([False, True], "reward/commission/go", Handoff),
    ([False, False], "reward/commission/go", SemanticInputTargetMissing),
    ([False], "commission/page/back", SemanticInputTargetMissing),
    ([False], None, StopIteration),
])
def test_native_handoff_after_claim_only_on_new_completion(arrival, missing, error):
    run = method("module/commission/commission.py", "RewardCommission", "run",
                 page_commission="commission", page_reward="reward")
    session = Mock()
    session.commission_reward_pending.return_value = False
    session.confirm_commission_reward.return_value = settled(100)
    session.commission_reward_arrived_after_claim.side_effect = arrival
    config = SimpleNamespace(Commission_PresetFilter="cube", Commission_CustomFilter="",
                             Commission_DoMajorCommission=False, task_stop=Mock(side_effect=Handoff))
    app = SimpleNamespace(config=config, device=SimpleNamespace(semantic_adapter=session, screenshot=Mock()),
                          commission_receive=Mock(), handle_info_bar=Mock(),
                          commission_start=Mock(side_effect=StopIteration),
                          ui_ensure=Mock(side_effect=[None, SemanticInputTargetMissing(missing, 103)
                                                      if missing else None]))
    with pytest.raises(error):
        run(app)
    app.commission_receive.assert_called_once_with()
    session.confirm_commission_reward.assert_called_once_with()
    session.end_commission.assert_called_once_with()
    assert app.commission_start.called == (error is StopIteration)
    assert config.task_stop.called == (error is Handoff)
    calls = session.commission_reward_arrived_after_claim.call_args_list
    assert [c.args[0] for c in calls] == [100, 103][:len(arrival)]
    assert app.device.screenshot.call_count == len(arrival)
