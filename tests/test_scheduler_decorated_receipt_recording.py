"""Metadata decoration does not become another reported native dispatch."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from alas_headless.semantic_oracle import ActionReceipt, Point, Bounds
from tests.test_original_scheduler_strategy_copy import module


@pytest.mark.parametrize('case', ['verified', 'changed-task', 'failed', 'no-input', 'no-progress', 'multiple'])
def test_storage_scroll_keeps_actual_postcondition_separate_from_taps(case):
    from alas_headless.oracle.storage import StorageScrollbarDragReceipt
    record = dict(command='research', actions=[], native_taps=[])
    current = record
    oracle = SimpleNamespace(input_dispatch_count=7)
    receipt = StorageScrollbarDragReceipt('storage/material/scroll', 41, 41 if case == 'no-progress' else 43,
                                          (35, 26), (35, 64), 1, 0, .86)

    def drag(position):
        nonlocal current
        assert position == 1
        if case == 'changed-task':
            current = {}
        if case != 'no-input':
            oracle.input_dispatch_count += 2 if case == 'multiple' else 1
        if case == 'failed':
            raise RuntimeError('original postcondition')
        return receipt
    oracle.drag_storage_native_scroll_toward = Mock(side_effect=drag)
    operation = oracle.drag_storage_native_scroll_toward
    module.record_storage_scrolls(oracle, lambda: current)
    if case == 'failed':
        with pytest.raises(RuntimeError, match='original postcondition'):
            oracle.drag_storage_native_scroll_toward(1)
    else:
        assert oracle.drag_storage_native_scroll_toward(1) is receipt
    operation.assert_called_once_with(1)
    assert not record['actions'] and not record['native_taps']
    assert ('storage_scrolls' in record) == (case == 'verified')
    assert record.get('unverified_storage_scrolls', 0) == {'failed': 1, 'no-progress': 1, 'multiple': 2}.get(case, 0)
    if case == 'verified':
        movement, = record['storage_scrolls']
        assert (movement['generation'], movement['post_generation'], movement['after_position']) == (41, 43, .86)


@pytest.mark.parametrize("case", ["zone", "port", "missing", "stale", "no-input", "unknown", "changed"])
def test_verified_globe_miss_is_not_a_selection_or_a_second_tap(case):
    from alas_headless.oracle.errors import SemanticGlobeSelectionMissed
    target = "os/globe/port/select" if case == "port" else "os/globe/zone/select"
    proof = (target, 13, 13 if case == "stale" else 16)
    error = SemanticGlobeSelectionMissed("SENSITIVE", unselected=None if case == "missing" else proof)
    record = {"native_taps": [{"returned": True}], "actions": []}
    current = record

    class Session:
        def click_operation_siren_globe_map_zone(self):
            nonlocal current
            if case != "no-input":
                record["native_taps"].append({"returned": case != "unknown"})
            if case == "changed":
                current = None
            raise error

    session = Session()
    module.record_session_click_ports(session, lambda: current, [])
    with pytest.raises(SemanticGlobeSelectionMissed) as raised:
        session.click_operation_siren_globe_map_zone()
    assert raised.value is error and not record["actions"]
    assert len(record["native_taps"]) == 1 + (case != "no-input")
    assert "SENSITIVE" not in str(record)
    if case in ("zone", "port"):
        assert record["globe_selection_misses"] == [
            dict(semantic_id=target, generation=13, proof_generation=16, tap_ordinal=2)]
    else:
        assert "globe_selection_misses" not in record


def test_enhancement_history_survives_dock_resets_without_leaking_between_tasks():
    history = [{'generation': 1}]
    record = {'enhancement_receipts': []}

    def choose(*generations):
        history.extend({'generation': n} for n in generations)
        if not generations:
            raise RuntimeError('no result')
        return True, 1

    session = SimpleNamespace(enhancement_choose=choose, enhancement_receipts=lambda: tuple(history))
    module.record_session_enhancements(session, lambda: record)
    history.clear()
    assert session.enhancement_choose(2, 3) == (True, 1)
    history.clear()
    session.enhancement_choose(4)
    session.enhancement_choose(5)
    assert [r['generation'] for r in record['enhancement_receipts']] == [2, 3, 4, 5]
    record = {'enhancement_receipts': []}
    with pytest.raises(RuntimeError, match='no result'):
        session.enhancement_choose()
    assert record['enhancement_receipts'] == []


@pytest.mark.parametrize('when', ['before', 'after'])
def test_enhancement_recorder_errors_do_not_change_native_selection(when):
    error = RuntimeError('unavailable')
    session = SimpleNamespace(enhancement_choose=Mock(return_value=(False, 0)),
        enhancement_receipts=Mock(side_effect=[error] if when == 'before' else [(), error]))
    record = {'enhancement_receipts': []}
    module.record_session_enhancements(session, lambda: record)
    assert session.enhancement_choose(1) == (False, 0)
    assert record == {'enhancement_receipts': [], 'enhancement_recording_errors': ['unavailable']}


def receipt():
    return ActionReceipt('reward/commission/finish', 17595, Point(465, 285),
                         Bounds(400, 250, 500, 300), 'exact/event/frame/finish_btn')


def test_raw_guild_and_mission_helpers_record_only_the_actual_typed_input():
    seen, record = [], dict(actions=[], native_taps=[])
    def tap(tag):
        record['native_taps'].append(dict(returned=True))
        return replace(receipt(), semantic_id=tag)
    oracle = SimpleNamespace(
        click_guild_exchange_item=lambda: tap('guild/logistics/item'),
        click_operation_siren_mission_overview=lambda: tap('os/globe/mission-overview'),
        open_awaken_confirmation=lambda: (object(), tap('awaken/detail/open')),
        open_awaken_dock_candidate=lambda: (object(), (tap('awaken/dock/ship/1'), tap('awaken/help'))),
        return_from_awaken_detail_to_dock=lambda: receipt(),
    )
    module.record_direct_oracle_actions(oracle, lambda: record, seen)
    guild = oracle.click_guild_exchange_item()
    module.record_action_receipt(record, guild, seen)
    oracle.click_operation_siren_mission_overview()
    oracle.open_awaken_dock_candidate()
    oracle.open_awaken_confirmation()
    oracle.return_from_awaken_detail_to_dock()
    assert [a['semantic_id'] for a in record['actions']] == [
        'guild/logistics/item', 'os/globe/mission-overview', 'awaken/dock/ship/1',
        'awaken/help', 'awaken/detail/open']


def test_dock_nested_reset_preserves_order_and_ignores_missing_typed_receipts():
    seen, record = [], dict(actions=[], native_taps=[])
    def tap(tag):
        record['native_taps'].append(dict(returned=True))
        return replace(receipt(), semantic_id=tag)
    def reset():
        return tap('first'), oracle.set_enhancement_dock_favourite(), tap('last')
    def bad():
        tap('missing')
        return tap('partial')
    oracle = SimpleNamespace(set_enhancement_dock_favourite=lambda: tap('favourite'),
                             reset_enhancement_dock=reset,
                             click_guild_exchange_item=bad)
    module.record_direct_oracle_actions(oracle, lambda: record, seen)
    oracle.reset_enhancement_dock()
    oracle.click_guild_exchange_item()
    assert [a['semantic_id'] for a in record['actions']] == ['first', 'favourite', 'last']
    assert len(record['native_taps']) == 5


def test_direct_hard_continue_and_book_selection_record_only_real_inputs():
    from alas_headless import AlasSemanticSession

    session = object.__new__(AlasSemanticSession)
    record = {'actions': [], 'native_taps': []}
    results = [replace(receipt(), semantic_id=key) for key in
               ('reward/campaign-total/go', 'tactical/book/select')]

    def direct(index):
        record['native_taps'].append({'returned': True})
        return results[index]

    session.continue_campaign_hard_auto_search = lambda: direct(0)
    session.tactical_select_book = direct
    session.try_click_operation_siren_reward_close = lambda: replace(results[1])
    module.record_session_click_ports(session, lambda: record, [])
    assert session.continue_campaign_hard_auto_search() is results[0]
    assert session.tactical_select_book(1) is results[1]
    assert session.try_click_operation_siren_reward_close() == results[1]
    assert [a['semantic_id'] for a in record['actions']] == [r.semantic_id for r in results]


def test_direct_session_combat_results_and_nested_clicks_are_recorded_once():
    from alas_headless import AlasSemanticSession

    session = object.__new__(AlasSemanticSession)
    record, seen = {'actions': [], 'native_taps': []}, []
    start = replace(receipt(), semantic_id='daily/precombat/start')
    confirm = replace(receipt(), semantic_id='meta/beacon/sortie/confirm')

    def start_once():
        record['native_taps'].append({'returned': True})
        return start

    def confirm_once():
        record['native_taps'].append({'returned': True})
        module.record_action_receipt(record, confirm, seen)
        return confirm

    session.click_daily_precombat_start = start_once
    session.click_meta_beacon_sortie_confirm = confirm_once
    session.click_operation_siren_battle_result = lambda: replace(start)
    session.click_if_present = lambda button: None
    session.click = Mock()
    session.click_operation_siren_port_repair = Mock()
    original = session.click, session.click_operation_siren_port_repair
    module.record_session_click_ports(session, lambda: record, seen)
    assert session.click_daily_precombat_start() is start
    assert session.click_meta_beacon_sortie_confirm() is confirm
    assert session.click_operation_siren_battle_result() == start
    assert session.click_if_present('absent') is None
    assert (session.click, session.click_operation_siren_port_repair) == original
    assert len(record['native_taps']) == 2
    assert [a['semantic_id'] for a in record['actions']] == [start.semantic_id, confirm.semantic_id]


@pytest.mark.parametrize('result', ['changed-task', 'already', 'missing', 'raised'])
def test_direct_session_does_not_guess_receipts_after_input(result):
    task = {'actions': [], 'native_taps': []}
    new_task = {'actions': [], 'native_taps': []}
    current = task

    class Session:
        def click_daily_precombat_start(self):
            nonlocal current
            current['native_taps'].append({'returned': True})
            if result == 'changed-task':
                current = new_task
                return receipt()
            if result == 'already':
                return replace(receipt(), semantic_id='example/already')
            if result == 'raised':
                raise RuntimeError('after dispatch')
            return False

    session = Session()
    module.record_session_click_ports(session, lambda: current, [])
    if result == 'raised':
        with pytest.raises(RuntimeError, match='after dispatch'):
            session.click_daily_precombat_start()
    else:
        session.click_daily_precombat_start()
    assert len(task['native_taps']) == 1
    assert not task['actions'] and not new_task['actions']


def test_shipyard_frozen_series_actions_and_direct_helpers_record_only_actual_inputs(monkeypatch):
    from alas_headless import AlasSemanticAdapter
    from tests.test_shipyard_state import series_frame, make_oracle
    monkeypatch.setattr('alas_headless.adapter.semantic.research.time.sleep', lambda _: None)
    record, seen = {'command': 'shipyard', 'actions': [], 'native_taps': []}, []
    frames = [series_frame(10), series_frame(11, selector=True), series_frame(12, version=4)]
    for backend in frames:
        backend.taps = record['native_taps']
    readers = iter(make_oracle(b) for b in frames)
    live = make_oracle(frames[-1])
    adapter = AlasSemanticAdapter(live, package_gate=lambda: None, input_frame_refresher=lambda: None,
                                  frame_observation_oracle=lambda: next(readers))
    module.record_direct_actions(adapter, lambda: record, seen)
    selected = adapter.shipyard_select_series(4)
    module.record_action_receipt(record, selected, seen)
    assert len(record['native_taps']) == len(record['actions']) == 2
    assert [a['semantic_id'] for a in record['actions']] == ['shipyard/series/open', 'shipyard/series/4']
    live.click_shipyard_fate = lambda _: replace(receipt(), semantic_id='shipyard/fate/open')
    live.click_shipyard_quantity = lambda *_: (replace(receipt(), semantic_id='shipyard/quantity'), False)
    adapter._record_direct_action('shipyard', replace(receipt(), semantic_id='shipyard/ship/2/already'))
    adapter.shipyard_enter_fate(2)
    assert adapter.shipyard_change_quantity(2, 1) is False
    assert [a['semantic_id'] for a in record['actions'][2:]] == ['shipyard/fate/open', 'shipyard/quantity']
    record = {'command': 'research'}
    adapter.shipyard_enter_fate(2)
    assert record == {'command': 'research'}


@pytest.mark.parametrize('case', ['quit', 'leave-failed', 'other-task'])
def test_exercise_retreat_records_each_returned_control_before_next_read(case):
    from alas_headless import AlasSemanticSession, AlasSemanticAdapter, SemanticGateClosed
    record = dict(command='exercise' if case != 'other-task' else 'research', actions=[], native_taps=[])
    oracle = Mock()
    oracle.exercise_combat_pause_menu_visible.side_effect = [False, True]
    oracle.exercise_combat_quit_confirm_visible.return_value = True
    oracle.daily_precombat_visible.return_value = True
    oracle.exercise_page_visible.return_value = True
    oracle._blocking_rules.return_value = ()
    names = ['exercise/combat/' + n for n in ['pause', 'leave', 'quit-confirm']]
    def send(i):
        if case == 'leave-failed' and i == 1:
            raise SemanticGateClosed('leave rejected')
        record['native_taps'].append({'returned': True})
        return replace(receipt(), semantic_id=names[i], generation=i + 1)
    oracle.click_exercise_combat_pause.side_effect = lambda: send(0)
    oracle.click_exercise_combat_leave.side_effect = lambda: send(1)
    oracle.click_exercise_combat_quit_confirm.side_effect = lambda: send(2)
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    session = object.__new__(AlasSemanticSession)
    session.open = lambda: adapter
    seen = []
    module.record_direct_actions(adapter, lambda: record, seen)
    if case == 'leave-failed':
        with pytest.raises(SemanticGateClosed, match='leave rejected'):
            session.exercise_quit_low_hp()
        assert len(record['native_taps']) == 1
        assert [a['semantic_id'] for a in record['actions']] == names[:1]
    else:
        results = session.exercise_quit_low_hp()
        assert tuple(r.semantic_id for r in results) == tuple(names)
        assert len(record['native_taps']) == 3
        if case == 'quit':
            for r in results:
                module.record_action_receipt(record, r, seen)
        assert [a['semantic_id'] for a in record['actions']] == (names if case == 'quit' else [])


@pytest.mark.parametrize('case', ['confirmed', 'unavailable', 'resume-only', 'changed', 'already-running'])
def test_research_reports_the_actual_terminal_action_even_if_a_later_check_fails(case):
    from alas_headless import SemanticGateClosed
    from tests.test_research_series_identity import selected_adapter
    adapter, oracle = selected_adapter()
    record, seen = dict(command='research', actions=[], native_taps=oracle.click_calls), []
    module.record_direct_actions(adapter, lambda: record, seen)
    if case == 'unavailable':
        oracle.research_detail_value.can_start = False
    elif case == 'already-running':
        oracle.research_detail_value.is_running = True
    if case == 'changed':
        adapter._confirm_research_start = Mock(side_effect=SemanticGateClosed('changed'))
        with pytest.raises(SemanticGateClosed, match='changed'):
            adapter.start_research_project_code('G-412-MI', series=9)
    else:
        started = adapter.start_research_project_code('G-412-MI', series=9, resume_only=case == 'resume-only')
        assert started is (case in ('confirmed', 'already-running'))
    assert [a['semantic_id'] for a in record['actions']] == oracle.click_calls
    assert len(record['actions']) == (3 if case == 'confirmed' else 1 if case == 'already-running' else 2)
    if case == 'confirmed':
        module.record_action_receipt(record, adapter._research_context.start_confirm_receipt, seen)
        assert len(record['actions']) == 3
        assert record['actions'][-1]['capability_id'] == 'research.start'


def test_tactical_return_outside_session_wrapper_keeps_one_actual_receipt():
    from alas_headless import AlasSemanticAdapter
    from tests.semantic_support.adapter_fixtures import FakeOracle
    oracle = FakeOracle()
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    adapter.begin_tactical()
    record, seen = dict(command='tactical', actions=[], native_taps=oracle.click_calls), []
    module.record_direct_actions(adapter, lambda: record, seen)
    issued = oracle.click('tactical/page/back')
    assert adapter._record_mission_transition(issued) is issued
    assert [a['semantic_id'] for a in record['actions']] == ['tactical/page/back']
    module.record_action_receipt(record, issued, seen)
    assert len(record['actions']) == len(oracle.click_calls) == 1
    record = dict(command='commission', actions=[], native_taps=[])
    adapter._record_mission_transition(issued)
    assert not record['actions']


def test_direct_mission_scroll_then_session_finish_are_recorded_once_each():
    from tests.test_opsi_mission_view import scenario
    backend, oracle = scenario(action='finish')
    record, seen = {'actions': [], 'native_taps': backend.taps}, []
    oracle._mission_action_sink = lambda r: module.record_action_receipt(record, r, seen)
    click = module.recorded_click(lambda _: oracle.click_operation_siren_mission_finish(),
                                  lambda: record, seen)
    click('MISSION_FINISH')
    scroll, selection = record['actions']
    assert scroll['semantic_id'] == 'os/mission-list/scroll'
    assert scroll['end'] == {'x': 535, 'y': 217}
    assert scroll['target_instance'] == selection['target_instance']
    assert selection['semantic_id'] == 'os/mission-list/finish'
    assert selection['mission_title'] == '物资打捞·I'
    assert len(backend.swipes) == len(backend.taps) == 1


@pytest.mark.parametrize('complete', [True, False])
def test_shipyard_receipt_keeps_submit_separate_from_payment_and_verification(complete):
    from alas_headless import AlasSemanticAdapter
    from tests.test_shipyard_en import add_en_prompt, en_oracle
    from tests.test_shipyard_purchase import purchase_backend
    b = purchase_backend(series=5)
    adapter = AlasSemanticAdapter(en_oracle(b), package_gate=lambda: None, shop_purchase_budget=1)
    session = SimpleNamespace(adapter=adapter, end_shipyard_purchase=adapter.end_shipyard_purchase)
    record = {'command': 'shipyard', 'actions': [], 'native_taps': b.taps}
    module.record_session_shipyard(session, lambda: record, [])
    adapter.begin_shipyard_purchase(3, 'PR', 2, 150)
    assert adapter.shipyard_purchase_submit()
    if complete:
        add_en_prompt(b)
        assert adapter.shipyard_purchase_confirm('BP_BUY')
        b.snapshot['generation'] = b.buttons['generation'] = b.ui['generation'] = 12
        b.ui['shipyard_strengthen'].update(coins=1850, purchased=4, exp=12)
        assert adapter.shipyard_purchase_completed()
    session.end_shipyard_purchase()
    assert adapter._shipyard_purchase_context is None
    attempt, = record['shipyard_attempts']
    assert attempt['submitted'] and attempt['confirmed'] == attempt['verified'] == complete
    assert attempt['before']['panel']['total_price'] == 150
    assert (attempt['after']['coins'] == 1850 if complete else attempt['after'] is None)
    assert len(record['actions']) == len(b.taps) == (2 if complete else 1)


def test_shipyard_inventory_record_is_local_to_the_task_and_not_a_purchase():
    from alas_headless import AlasSemanticAdapter
    from tests.test_shipyard_en import en_oracle
    from tests.test_shipyard_blueprint_use import use_backend, finish
    b = use_backend()
    adapter = AlasSemanticAdapter(en_oracle(b), package_gate=lambda: None)
    session = SimpleNamespace(adapter=adapter, end_shipyard_blueprint_use=adapter.end_shipyard_blueprint_use)
    record = {'command': 'shipyard', 'actions': [], 'native_taps': b.taps}
    module.record_session_shipyard(session, lambda: record, [])
    adapter.begin_shipyard_blueprint_use(3, 1)
    adapter.shipyard_blueprint_use_submit()
    finish(b)
    assert adapter.shipyard_blueprint_use_completed()
    session.end_shipyard_blueprint_use()
    attempt, = record['shipyard_attempts']
    assert attempt['kind'] == 'blueprint_use' and attempt['verified']
    assert not attempt['confirmed'] and attempt['after']['blueprint_count'] == 12
    assert len(record['actions']) == len(b.taps) == 1
    record = {'command': 'research'}
    session.end_shipyard_blueprint_use()
    assert record == {'command': 'research'}


def test_authorization_copy_updates_one_actual_input_record():
    raw = receipt()
    authorized = replace(raw, policy_sha256='a' * 64, capability_id='commission.reward')
    record, seen = {'actions': [], 'native_taps': [{'point': [465, 285]}]}, []
    module.record_action_receipt(record, raw, seen)
    module.record_action_receipt(record, authorized, seen)
    module.record_action_receipt(record, authorized, seen)
    assert len(record['actions']) == 1
    assert record['actions'][0]['policy_sha256'] == 'a' * 64
    assert record['actions'][0]['capability_id'] == 'commission.reward'


def test_two_real_inputs_at_the_same_generation_are_both_retained():
    record, seen = {'actions': [], 'native_taps': []}, []
    for _ in range(2):
        record['native_taps'].append({'point': [465, 285]})
        raw = receipt()
        module.record_action_receipt(record, raw, seen)
        module.record_action_receipt(record,
            replace(raw, policy_sha256='a' * 64, capability_id='commission.reward'), seen)
    assert len(record['actions']) == 2


@pytest.mark.parametrize('change', ['extra-input', 'different-target', 'different-generation', 'no-input-counter'])
def test_annotation_is_not_collapsed_without_the_same_dispatch_evidence(change):
    raw = receipt()
    record, seen = {'actions': [], 'native_taps': [{}]}, []
    if change == 'no-input-counter': record.pop('native_taps')
    module.record_action_receipt(record, raw, seen)
    if change == 'extra-input': record['native_taps'].append({})
    authorized = replace(raw, policy_sha256='a' * 64, capability_id='commission.reward',
        semantic_id='another/target' if change == 'different-target' else raw.semantic_id,
        generation=raw.generation+1 if change == 'different-generation' else raw.generation)
    module.record_action_receipt(record, authorized, seen)
    assert len(record['actions']) == 2


@pytest.mark.parametrize('decorated', [True, False])
def test_research_confirmation_has_one_card_identity_even_after_cached_acknowledgement(decorated):
    raw = replace(receipt(), semantic_id='research/queue/confirm')
    accepted = replace(raw, policy_sha256='a' * 64, capability_id='research.start') if decorated else raw
    add = replace(raw, semantic_id='research/detail/queue', generation=raw.generation - 1)
    context = SimpleNamespace(selected_slot=3, selected_series=9, selected_code='E-031-MI',
                              queue_add_receipt=add, queue_confirm_receipt=accepted)
    session = SimpleNamespace(adapter=SimpleNamespace(_research_context=context))
    record, seen = {'command': 'research', 'actions': [], 'native_taps': [{}]}, []
    module.record_action_receipt(record, add, seen)
    record['native_taps'].append({})
    module.record_action_receipt(record, raw, seen)
    click = module.recorded_click(lambda _: accepted, lambda: record, seen, session=session)
    assert click('POPUP_CONFIRM') is accepted
    context.selected_code = 'G-412-MI'
    assert click('POPUP_CONFIRM') is accepted
    assert len(record['actions']) == 2
    assert record['research_queue_confirmations'] == [{
        'action_index': 1, 'generation': raw.generation, 'queue_add_generation': add.generation,
        'slot': 3, 'series': 9, 'code': 'E-031-MI',
    }]
    assert 'research_queue_recording_errors' not in record


@pytest.mark.parametrize('case', ['foreign', 'missing', 'changed', 'same-frame', 'no-series', 'bad-slot'])
def test_research_confirmation_never_guesses_a_project_or_replays_input(case):
    action = replace(receipt(), semantic_id='research/queue/confirm')
    add = replace(action, semantic_id='research/detail/queue',
                  generation=action.generation - int(case != 'same-frame'))
    context = SimpleNamespace(selected_slot=0 if case == 'bad-slot' else 3,
                              selected_series=None if case == 'no-series' else 9, selected_code='E-031-MI',
                              queue_add_receipt=add,
                              queue_confirm_receipt=replace(action) if case == 'changed' else action)
    session = SimpleNamespace(adapter=SimpleNamespace(_research_context=None if case == 'missing' else context))
    record = {'command': 'daily' if case == 'foreign' else 'research', 'actions': [], 'native_taps': [{}]}
    native = Mock(return_value=action)
    click = module.recorded_click(native, lambda: record, [], session=session)
    assert click('POPUP_CONFIRM') is action
    native.assert_called_once()
    assert len(record['actions']) == 1
    assert 'research_queue_confirmations' not in record
    assert bool(record.get('research_queue_recording_errors')) == (case != 'foreign')
