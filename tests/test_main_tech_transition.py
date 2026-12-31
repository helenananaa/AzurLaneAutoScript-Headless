from types import SimpleNamespace
import pytest
from alas_headless import AlasSemanticAdapter, SemanticTargetMissing, SemanticGateClosed
from tests.semantic_support.adapter_fixtures import FakeOracle


@pytest.mark.parametrize("back,generation,expired", [
    ("research-menu/page/back", 11, True),
    ("research-menu/page/back", 10, False),
    ("research-menu/page/back", 9, False),
    ("research/page/back", 11, False),
    ("storage/page/back", 11, False),
])
def test_tech_entry_ends_only_after_a_later_menu_return(back, generation, expired):
    adapter = AlasSemanticAdapter(FakeOracle(), package_gate=lambda: None)
    previous = adapter._main_tech_entry_receipt = SimpleNamespace(generation=10)
    receipt = SimpleNamespace(semantic_id=back, generation=generation)
    assert adapter._record_mission_transition(receipt) is receipt
    assert adapter._main_tech_entry_receipt is (None if expired else previous)
    if expired:
        assert adapter._research_back_receipt is receipt


@pytest.mark.parametrize("covered", [False, True])
@pytest.mark.parametrize("research_context", [False, True])
def test_research_storage_round_trip_waits_for_a_new_home_entry(monkeypatch, covered, research_context):
    from tests.test_frame_post_input_foreground import session_for_meta
    from alas_headless.adapter.semantic import dispatch_actions

    backend, session, _ = session_for_meta("main-tech-after-wait-r256.json")
    adapter = session.open()
    current = adapter.oracle.read_state()
    path = adapter.oracle._unique(current, "main/tech").path
    target = next(b for b in backend.buttons["buttons"] if b["path"] == path)
    target["raycast_top"] = False
    adapter._main_tech_entry_receipt = SimpleNamespace(generation=current.generation - 3)
    if research_context:
        adapter.begin_research()
        adapter._research_context.navigation_receipts.update({
            "main/tech": adapter._main_tech_entry_receipt,
            "research-menu/research": SimpleNamespace(generation=current.generation - 3),
        })
    adapter._record_mission_transition(SimpleNamespace(
        semantic_id="research-menu/page/back", generation=current.generation - 2))
    if research_context:
        assert not adapter._research_context.navigation_receipts
    adapter._record_mission_transition(SimpleNamespace(
        semantic_id="storage/page/back", generation=current.generation - 1))
    elapsed = [0.0]

    def wait(seconds):
        assert not backend.taps
        elapsed[0] += seconds
        if not covered:
            target["raycast_top"] = True
            for state in (backend.snapshot, backend.buttons, backend.ui):
                state["generation"] += 1

    monkeypatch.setattr(dispatch_actions, "time", SimpleNamespace(
        monotonic=lambda: elapsed[0], sleep=wait))
    if covered:
        with pytest.raises(SemanticGateClosed):
            adapter._click_mapped("MAIN_GOTO_RESHMENU", "main/tech")
        assert not backend.taps
        assert adapter._main_tech_entry_receipt is None
    else:
        receipt = adapter._click_mapped("MAIN_GOTO_RESHMENU", "main/tech")
        assert receipt.generation > current.generation
        assert len(backend.taps) == 1
        assert adapter._main_tech_entry_receipt is receipt


@pytest.mark.parametrize('present,enabled,generation,reuse', [
    (True, True, 11, True), (False, True, 11, False),
    (True, False, 11, False), (True, True, 10, False),
])
def test_tech_repeat_requires_observed_destination(present, enabled, generation, reuse):
    oracle = FakeOracle()
    oracle.observation_target_present = lambda target: target == 'research-menu/page/back' and present
    oracle.enabled = lambda target: target == 'research-menu/page/back' and enabled
    oracle.read_state = lambda: SimpleNamespace(generation=generation)
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    prior = SimpleNamespace(generation=10)
    adapter._main_tech_entry_receipt = prior
    receipt = adapter._click_mapped('MAIN_GOTO_RESHMENU', 'main/tech')
    assert (receipt is prior) == reuse
    assert oracle.click_calls == ([] if reuse else ['main/tech'])
    adapter.reset_task_state()
    assert adapter._main_tech_entry_receipt is None


@pytest.mark.parametrize('dispatched', [False, True])
def test_tech_transition_race_is_rechecked_only_before_input(dispatched):
    oracle = FakeOracle()
    observations = iter((False, True))
    oracle.observation_target_present = lambda target: next(observations)
    oracle.enabled = lambda target: True
    oracle.read_state = lambda: SimpleNamespace(generation=11)
    oracle.input_dispatch_count = 0
    def click(target):
        oracle.input_dispatch_count += int(dispatched)
        raise SemanticTargetMissing('source unmounted')
    oracle.click = click
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    prior = SimpleNamespace(generation=10)
    adapter._main_tech_entry_receipt = prior
    if dispatched:
        with pytest.raises(SemanticTargetMissing):
            adapter._click_mapped('MAIN_GOTO_RESHMENU', 'main/tech')
    else:
        assert adapter._click_mapped('MAIN_GOTO_RESHMENU', 'main/tech') is prior


@pytest.mark.parametrize('main,dispatched,ready', [
    (True, False, True), (True, False, False),
    (False, False, True), (True, True, True),
])
@pytest.mark.parametrize('target',['main/tech','main/more','main/live','main/shop'])
def test_tech_home_return_waits_for_actionability_without_dispatch(monkeypatch, main, dispatched, ready,target):
    from alas_headless.adapter.semantic import dispatch_actions
    clock = [0.0]
    monkeypatch.setattr(dispatch_actions.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(dispatch_actions.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    oracle = FakeOracle()
    oracle.input_dispatch_count = 0
    oracle.main_page_visible = lambda: main
    oracle.enabled = lambda target: ready and clock[0] >= 0.4
    calls = []
    receipt = SimpleNamespace(generation=11)
    def click(target):
        calls.append(target)
        if len(calls) == 1:
            oracle.input_dispatch_count += int(dispatched)
            raise SemanticGateClosed('semantic target is not actionable')
        oracle.input_dispatch_count += 1
        return receipt
    oracle.click = click
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    if main and not dispatched and ready:
        assert adapter._click_main_ready(target) is receipt
        assert oracle.input_dispatch_count == 1
        assert len(calls) == 2
    else:
        with pytest.raises(SemanticGateClosed):
            adapter._click_main_ready(target)
        assert oracle.input_dispatch_count == int(dispatched)
        assert len(calls) == 1


@pytest.mark.parametrize('failure', [SemanticTargetMissing, SemanticGateClosed])
@pytest.mark.parametrize('case', ['arrives', 'no_receipt', 'dispatched', 'never_arrives', 'old_generation'])
def test_submitted_tech_entry_waits_for_destination_without_repeating_input(monkeypatch, failure, case):
    from alas_headless.adapter.semantic import dispatch_actions
    clock = [0.0]
    monkeypatch.setattr(dispatch_actions.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(dispatch_actions.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    oracle = FakeOracle()
    oracle.input_dispatch_count = 0
    oracle.main_page_visible = lambda: False
    oracle.observation_target_present = lambda target: target == 'research-menu/page/back' and clock[0] >= .4
    oracle.enabled = lambda target: target == 'research-menu/page/back' and case != 'never_arrives'
    oracle.read_state = lambda: SimpleNamespace(generation=10 if case == 'old_generation' else 11)
    calls = []
    def click(target):
        calls.append(target)
        oracle.input_dispatch_count += int(case == 'dispatched')
        raise failure('semantic target is absent: main/tech' if failure is SemanticTargetMissing
                      else 'semantic target is not actionable')
    oracle.click = click
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    prior = SimpleNamespace(generation=10)
    if case != 'no_receipt':
        adapter._main_tech_entry_receipt = prior
    if case == 'arrives':
        assert adapter._click_mapped('MAIN_GOTO_RESHMENU', 'main/tech') is prior
    else:
        with pytest.raises(failure):
            adapter._click_mapped('MAIN_GOTO_RESHMENU', 'main/tech')
    assert calls == ['main/tech']
    assert oracle.input_dispatch_count == int(case == 'dispatched')
