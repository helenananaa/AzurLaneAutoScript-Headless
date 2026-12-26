"""Opt-in native daily limits and purchase isolation, without device input."""
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless.adapter import (
    ActionLedger, DEFAULT_CAPABILITY_INVENTORY, RecoveryPolicy,
    compatibility_policy_sha256, compatibility_profile,
)
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.opsi_daily_limits import OpsiDailyLimits
from tests.test_alas_config_branch_compatibility import method
from tests.test_original_scheduler_strategy_copy import module as runner


SETTINGS = dict(meowfficer_cycles=1, hazard_battle_starts=2, min_farming_ap=90,
                beacon_battles=2, daily_purchases=['opsi_shop', 'opsi_voucher', 'opsi_archive'])


def policy(**values):
    return OpsiDailyLimits.parse(json.dumps({**SETTINGS, **values}))


class TaskEnd(Exception):
    pass


@pytest.mark.parametrize('task,zone,override', [
    ('OpsiMeowfficerFarming', 41, None), ('OpsiMeowfficerFarming', 22, 0),
    ('OpsiMeowfficerFarming', 44, 0), ('OpsiHazard1Leveling', 22, None),
])
@pytest.mark.parametrize('managed,stored', [(False, False), (True, False), (True, True)])
def test_native_init_preserves_zone_rules_and_reads_stored_beacon_option(task, zone, override, managed, stored):
    init = method('module/os/map.py', 'OSMap', 'os_init')
    session = Mock(opsi_limits=policy() if managed else None)
    session.operation_siren_battle_result_visible.return_value = False
    session.open.return_value.oracle.daily_battle_result_visible.return_value = False
    session.operation_siren_reward_visible.return_value = False
    key = task + '_TargetZone'
    config = SimpleNamespace(task=SimpleNamespace(command=task), bound={key: 1}, **{key: zone},
                             cross_get=Mock(return_value=stored), override=Mock(side_effect=TaskEnd))
    with pytest.raises(TaskEnd):
        init(SimpleNamespace(config=config, device=SimpleNamespace(semantic_adapter=session),
                             name_to_zone=lambda value: SimpleNamespace(zone_id=value)))
    kwargs = config.override.call_args.kwargs
    assert kwargs.get(key) == override
    if managed:
        config.cross_get.assert_called_once_with(keys='OpsiAshBeacon.OpsiAshBeacon.EnsureFullyCollected',
                                                 default=False)
        assert kwargs['OpsiAshBeacon_EnsureFullyCollected'] is stored
    else:
        config.cross_get.assert_not_called()
        assert 'OpsiAshBeacon_EnsureFullyCollected' not in kwargs


def test_native_strategic_cap_interrupts_at_second_battle_before_more_combat():
    timer = Mock()
    timer.return_value.start.return_value = timer.return_value
    timer.return_value.reached.return_value = False
    daemon = method('module/os/map.py', 'OSMap', 'os_auto_search_daemon',
                    Timer=timer, AUTO_SEARCH_OS_MAP_OPTION_OFF=object())
    config = SimpleNamespace(task_delay=Mock(), task_switched=lambda: False,
                             task_stop=Mock(side_effect=TaskEnd))
    host = SimpleNamespace(
        config=config, device=SimpleNamespace(semantic_adapter=SimpleNamespace(opsi_limits=policy()),
                                             stuck_record_clear=Mock()),
        loop=lambda: range(5), is_in_map=lambda: False, appear=lambda *a, **kw: True,
        is_in_task_cl1_leveling=True, on_auto_search_battle_count_reset=Mock(),
        on_auto_search_battle_count_add=Mock(), hp_reset=Mock(),
        handle_os_auto_search_map_option=Mock(return_value=False), handle_retirement=lambda: False,
        combat_appear=lambda: True, auto_search_combat=Mock(return_value=True),
        handle_map_event=lambda: False, interrupt_auto_search=Mock(side_effect=TaskEnd))
    with pytest.raises(TaskEnd):
        daemon(host, strategic=True)
    host.auto_search_combat.assert_called_once()
    host.interrupt_auto_search.assert_called_once()
    config.task_delay.assert_called_once_with(server_update=True)
    host.device.semantic_adapter.opsi_limits = None
    daemon(host, strategic=True)
    assert host.auto_search_combat.call_count == 6
    host.interrupt_auto_search.assert_called_once()


def test_beacon_limit_keeps_original_delay_without_a_third_attack():
    attack = method('module/os_ash/meta.py', 'OpsiAshBeacon', '_make_an_attack', AshCombat=Mock())
    config = SimpleNamespace(task_stop=Mock(side_effect=TaskEnd), task_delay=Mock())
    host = SimpleNamespace(device=SimpleNamespace(semantic_adapter=SimpleNamespace(opsi_limits=policy())),
                           config=config)
    attack(host)
    attack(host)
    with pytest.raises(TaskEnd):
        attack(host)
    config.task_delay.assert_called_once_with(server_update=True)
    assert host._daily_beacon_attempts == 2


@pytest.mark.parametrize('limits,attempts,can_open', [
    (policy(), 2, False), (policy(beacon_battles=1), 1, False),
    (policy(), 1, True), (None, 2, True),
])
def test_claim_defeated_beacon_but_do_not_create_another_without_battle_capacity(limits, attempts, can_open):
    from enum import Enum
    states = Enum('MetaState', 'UNDEFINED INIT ATTACKING COMPLETE')
    attack = method('module/os_ash/meta.py', 'OpsiAshBeacon', '_attack_meta',
                    MetaState=states, BEACON_LIST='beacon', DOSSIER_LIST='dossier')
    host = SimpleNamespace(
        _daily_beacon_attempts=attempts, _meta_receive=[], handle_map_event=lambda: False,
        device=SimpleNamespace(semantic_adapter=SimpleNamespace(opsi_limits=limits), screenshot=Mock()),
        config=SimpleNamespace(check_task_switch=Mock()), appear=lambda button, **kw: button == 'beacon',
        _get_state=Mock(side_effect=[states.COMPLETE, states.INIT]),
        _handle_ash_beacon_reward=Mock(), _begin_meta=Mock(return_value=False),
    )
    attack(host)
    host._handle_ash_beacon_reward.assert_called_once_with()
    assert host._meta_receive == ['beacon']
    host.config.check_task_switch.assert_called_once_with()
    assert host._begin_meta.call_count == int(can_open)
    assert host._daily_beacon_attempts == attempts


@pytest.mark.parametrize('managed', [False, True])
def test_meowfficer_ends_after_post_search_and_preserves_default_switch(managed):
    from alas_headless.alas_opsi_task_config_contract import (
        validate_alas_opsi_ash_beacon_ensure_fully_collected,
        validate_alas_opsi_meowfficer_config,
    )
    farm = method('module/os/tasks/meowfficer_farming.py', 'OpsiMeowfficerFarming',
                  'os_meowfficer_farming',
                  validate_alas_opsi_meowfficer_config=validate_alas_opsi_meowfficer_config,
                  validate_alas_opsi_ash_beacon_ensure_fully_collected=(
                      validate_alas_opsi_ash_beacon_ensure_fully_collected))
    calls = []
    cfg = SimpleNamespace(
        OpsiMeowfficerFarming_TargetZone='22', OpsiMeowfficerFarming_HazardLevel=3,
        OpsiMeowfficerFarming_ActionPointPreserve=1000, cross_get=Mock(return_value=False),
        OpsiGeneral_BuyActionPointLimit=0, OpsiFleet_Fleet=1, OpsiFleet_Submarine=False,
        is_task_enabled=lambda _: False, check_task_switch=Mock(side_effect=TaskEnd),
        task_delay=lambda **kw: calls.append(kw), task_stop=Mock(side_effect=TaskEnd))
    host = SimpleNamespace(
        config=cfg, device=SimpleNamespace(semantic_adapter=SimpleNamespace(
            opsi_limits=policy() if managed else None)),
        name_to_zone=lambda value: SimpleNamespace(zone_id=int(value)),
        is_cl1_enabled=False, is_in_opsi_explore=lambda: False, get_action_point_limit=lambda: 2000,
        action_point_set=Mock(), globe_goto=Mock(), fleet_set=Mock(), os_order_execute=Mock(),
        run_auto_search=lambda: calls.append('run'), handle_after_auto_search=lambda: calls.append('post'))
    with pytest.raises(TaskEnd):
        farm(host)
    cfg.cross_get.assert_called_once_with('OpsiAshBeacon.OpsiAshBeacon.EnsureFullyCollected', True)
    assert calls == ['run', 'post'] + ([{'server_update': True}] if managed else [])
    assert cfg.check_task_switch.called is not managed
    assert cfg.task_stop.called is managed
    host.globe_goto.assert_called_once_with(SimpleNamespace(zone_id=22), refresh=True)


@pytest.mark.parametrize('command', ['OpsiHazard1Leveling', 'OpsiMeowfficerFarming'])
def test_native_farm_gate_reads_current_ap_not_box_stock(command):
    handler = method('module/os_handler/action_point.py', 'ActionPointHandler', 'handle_action_point',
                     ActionPointLimit=TaskEnd, validate_alas_opsi_action_point_purchase=Mock())
    session = SimpleNamespace(opsi_limits=policy(),
                              operation_siren_action_point_state=lambda: SimpleNamespace(
                                  current=89, item_counts=(0, 100, 100, 100)),
                              click_operation_siren_action_point_control=Mock())
    config = SimpleNamespace(task=SimpleNamespace(command=command),
                             OpsiGeneral_BuyActionPointLimit=0, OpsiGeneral_OilLimit=1000)
    with pytest.raises(TaskEnd):
        handler(SimpleNamespace(device=SimpleNamespace(semantic_adapter=session), config=config),
                None, None, cost=0, check_rest_ap=True)
    session.click_operation_siren_action_point_control.assert_called_once_with(False)


@pytest.mark.parametrize('field,bad', [
    ('meowfficer_cycles', True), ('hazard_battle_starts', 0), ('hazard_battle_starts', 11),
    ('beacon_battles', 3), ('min_farming_ap', 0), ('daily_purchases', ['shop_once']),
    ('daily_purchases', ['opsi_shop', 'opsi_shop']), ('unknown', False),
])
def test_bad_limits_fail_before_device_access(field, bad):
    with pytest.raises(ValueError):
        policy(**{field: bad})


def test_native_capability_and_configuration_checks(tmp_path):
    limits = policy()
    config = {'OpsiAshBeacon': {'OpsiAshBeacon': {
        'OneHitMode': False, 'RequestAssist': False, 'AttackMode': 'current', 'DossierAutoAttackMode': False}},
        'OpsiGeneral': {'OpsiGeneral': {'BuyActionPointLimit': 0}}}
    with pytest.raises(ValueError, match='patch'):
        limits.validate_native(tmp_path, config, {})
    for module, field in [('os/tasks/meowfficer_farming', 'meowfficer_cycles'),
                          ('os/tasks/hazard_leveling', 'opsi_limits'),
                          ('os/tasks/explore', 'opsi_limits'),
                          ('os/map', 'hazard_battle_starts'),
                          ('os_handler/action_point', 'min_farming_ap'),
                          ('os_ash/meta', 'beacon_battles')]:
        p = tmp_path / 'module' / (module + '.py')
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text('value = limits.' + field, encoding='utf8')
    with pytest.raises(ValueError, match='os/map'):
        limits.validate_native(tmp_path, config, {})
    with (tmp_path / 'module/os/map.py').open('a', encoding='utf8') as stream:
        stream.write("\nconfig.cross_get(keys='OpsiAshBeacon.OpsiAshBeacon.EnsureFullyCollected')")
    limits.validate_native(tmp_path, config, {})
    with pytest.raises(ValueError, match='zero global'):
        limits.validate_native(tmp_path, config, {'ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET': '1'})
    for flag in ('OneHitMode', 'RequestAssist', 'DossierAutoAttackMode'):
        config['OpsiAshBeacon']['OpsiAshBeacon'][flag] = True
        with pytest.raises(ValueError, match=flag):
            limits.validate_native(tmp_path, config, {})
        config['OpsiAshBeacon']['OpsiAshBeacon'][flag] = False
    config['OpsiGeneral']['OpsiGeneral']['BuyActionPointLimit'] = 1
    with pytest.raises(ValueError, match='oil'):
        limits.validate_native(tmp_path, config, {})


def test_purchase_reservations_survive_restart_and_reset_by_date(tmp_path):
    first = date(2026, 12, 20)
    assert policy().reserve_purchase(tmp_path, 'opsi_shop', first) == 1
    assert policy().reserve_purchase(tmp_path, 'opsi_shop', first) == 0
    assert policy().reserve_purchase(tmp_path, 'opsi_archive', first) == 1
    assert policy().reserve_purchase(tmp_path, 'shop_once', first) == 0
    assert policy().reserve_purchase(tmp_path, 'opsi_shop', date(2026, 12, 21)) == 1
    assert policy(daily_purchases=[]).reserve_purchase(tmp_path, 'opsi_voucher', first) == 0


@pytest.mark.parametrize("flags", [
    {"abyssal_cycles": 2}, {"abyssal_cycles": True}, {"abyssal_loggers": 1},
    {"abyssal_cycles": 1, "abyssal_loggers": True},
])
def test_abyssal_limits_are_opt_in_and_single_cycle(flags):
    assert policy().abyssal_cycles == policy().abyssal_loggers == 0
    with pytest.raises(ValueError):
        policy(**flags)


def test_survey_exchange_is_exact_and_separate_from_normal_shop(tmp_path):
    limits = policy(daily_purchases=["opsi_daily", "opsi_shop"])
    today = date(2026, 12, 21)
    assert limits.accepts("opsi_daily", "LoggerAbyssal", 50, "SpecialExchangeTicket")
    assert not limits.accepts("opsi_daily", "LoggerAbyssal", 50, "SpecialExchangeTicket", en=True)
    assert not limits.accepts("opsi_daily", "LoggerAbyssal", 50, "Voucher")
    assert not limits.accepts("opsi_daily", "LoggerAbyssal", 20, "SpecialExchangeTicket")
    assert not policy().accepts("opsi_daily", "LoggerAbyssal", 50, "SpecialExchangeTicket")
    assert limits.reserve_purchase(tmp_path, "opsi_daily", today) == 1
    assert limits.reserve_purchase(tmp_path, "opsi_shop", today) == 1
    assert limits.reserve_purchase(tmp_path, "opsi_daily", today) == 0


@pytest.mark.parametrize("loggers", [0, 1])
def test_single_abyssal_allowance_does_not_leak_across_tasks_or_restarts(tmp_path, loggers):
    grants = {'shop.purchase': 0, 'operation_siren.coordinate_checkout': 0, 'mission.claim': 1}
    profile = compatibility_profile('legacy-session', grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    adapter = SimpleNamespace(_action_ledger=ledger)
    session = SimpleNamespace(open=lambda: adapter, action_ledger=ledger,
                              opsi_limits=policy(abyssal_cycles=1, abyssal_loggers=loggers))
    renew = runner.maybe_renew_native_task_grants
    command = 'opsi_abyssal'
    assert not renew(session, False, command, command, allowance_dir=tmp_path)
    assert not renew(session, True, command, 'opsi_daily', allowance_dir=tmp_path)
    assert not list(tmp_path.iterdir())
    for task, amount in [(command, 1 + loggers), ("commission", 0), (command, 0)]:
        assert renew(session, True, task, task, allowance_dir=tmp_path)
        assert session.action_ledger.remaining('operation_siren.coordinate_checkout') == amount
        assert not session.action_ledger.allowed('shop.purchase')
        assert session.action_ledger.remaining('mission.claim') == 1
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize("retained,ap,grant,loggers,entered", [
    (True, 0, False, 0, True), (False, 99, True, 1, False), (False, 130, False, 1, False),
    (False, 100, True, 1, True), (False, 115, True, 0, True),
])
def test_native_abyssal_resumes_before_stock_and_never_enters_a_second_coordinate(
        retained, ap, grant, loggers, entered):
    from contextlib import nullcontext
    clear = method("module/os/tasks/abyssal.py", "OpsiAbyssal", "clear_abyssal")
    session = SimpleNamespace(opsi_limits=policy(abyssal_cycles=1, abyssal_loggers=loggers),
                              operation_siren_retained_abyssal=lambda: retained,
                              operation_siren_coordinate_checkout_allowed=lambda: grant,
                              operation_siren_state=lambda: SimpleNamespace(action_points=ap))
    config = SimpleNamespace(temporary=lambda **kw: nullcontext(), override=Mock(),
                             OpsiGeneral_UseLogger=False, task_delay=Mock(), task_stop=Mock(side_effect=TaskEnd))
    host = SimpleNamespace(device=SimpleNamespace(semantic_adapter=session), config=config,
                           cl1_ap_preserve=Mock(), _activate_abyssal_logger=Mock(),
                           storage_get_next_item=Mock(return_value=True), zone_init=Mock(),
                           run_abyssal=Mock(return_value=True), fleet_repair=Mock())
    with pytest.raises(TaskEnd):
        clear(host)
    assert host.cl1_ap_preserve.call_count == int(entered and not retained)
    assert host.storage_get_next_item.call_count == int(entered and not retained)
    assert host._activate_abyssal_logger.call_count == int(entered and not retained and loggers)
    assert host.run_abyssal.call_count == host.fleet_repair.call_count == int(entered)
    config.task_delay.assert_called_once_with(server_update=True)


def test_stronghold_slot_is_opt_in_and_survives_restart(tmp_path):
    today = date(2026, 12, 21)
    assert not policy().reserve_stronghold(tmp_path, "opsi_stronghold", today)
    for bad in [False, True, -1, 2, 0.0, "1"]:
        with pytest.raises(ValueError):
            policy(stronghold_cycles=bad)
    limits = policy(stronghold_cycles=1)
    assert not limits.reserve_stronghold(tmp_path, "opsi_daily", today)
    assert limits.reserve_stronghold(tmp_path, "opsi_stronghold", today)
    assert not policy(stronghold_cycles=1).reserve_stronghold(tmp_path, "opsi_stronghold", today)
    assert limits.reserve_stronghold(tmp_path, "opsi_stronghold", date(2026, 12, 22))


def test_obscure_and_abyssal_never_borrow_each_others_coordinate_grants(tmp_path):
    for value in [True, False, -1, 2, "1", 0.0]:
        with pytest.raises(ValueError):
            policy(obscure_cycles=value)
    assert not policy().reserve_obscure(tmp_path, "opsi_obscure", date.today())
    limits = policy(obscure_cycles=1, abyssal_cycles=1, abyssal_loggers=1)
    grants = {"shop.purchase": 0, "operation_siren.coordinate_checkout": 0}
    profile = compatibility_profile("legacy-session", grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    adapter = SimpleNamespace(_action_ledger=ledger)
    session = SimpleNamespace(open=lambda: adapter, action_ledger=ledger, opsi_limits=limits)
    renew = runner.maybe_renew_native_task_grants
    assert not renew(session, False, "opsi_obscure", "opsi_obscure", allowance_dir=tmp_path)
    assert not renew(session, True, "opsi_obscure", "opsi_abyssal", allowance_dir=tmp_path)
    assert not list(tmp_path.iterdir())
    for task, units in [("opsi_obscure", 1), ("opsi_daily", 0), ("opsi_abyssal", 2),
                        ("opsi_obscure", 0), ("opsi_abyssal", 0)]:
        assert renew(session, True, task, task, allowance_dir=tmp_path)
        assert session.action_ledger.remaining("operation_siren.coordinate_checkout") == units
        assert not session.action_ledger.allowed("shop.purchase")
    assert len(list(tmp_path.iterdir())) == 2


def test_stronghold_grant_is_absent_in_bounded_or_unselected_tasks(tmp_path):
    s = Mock()
    limits = policy(stronghold_cycles=1)
    runner.bind_opsi_limits(s, limits, lambda: {})
    for continuous, selected in [(False, "opsi_stronghold"), (True, "commission")]:
        assert not runner.maybe_renew_native_task_grants(
            s, continuous, "opsi_stronghold", selected, allowance_dir=tmp_path)
        assert s.opsi_stronghold_granted is False
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("retained,ap,grant,found,fought", [
    (None, 199, True, True, False), (None, 200, False, True, False),
    (None, 200, True, False, False), (None, 200, True, True, True),
    (80, 19, False, False, True), (0, 19, True, True, True),
])
def test_native_stronghold_runs_at_most_one_and_can_resume_without_refill(
        retained, ap, grant, found, fought):
    from alas_headless import SemanticGateClosed
    clear = method("module/os/tasks/stronghold.py", "OpsiStronghold", "clear_stronghold",
                   SemanticGateClosed=SemanticGateClosed)
    zone = SimpleNamespace(zone_id=63, cn="NA海域东南C")
    session = Mock(opsi_limits=policy(stronghold_cycles=1), opsi_stronghold_granted=grant)
    session.operation_siren_stronghold_room.side_effect = [retained, 100]
    session.operation_siren_state.return_value = SimpleNamespace(action_points=ap)
    host = Mock(device=SimpleNamespace(semantic_adapter=session), zone=zone)
    host.config.task_stop.side_effect = TaskEnd
    host.find_siren_stronghold.return_value = zone if found else None
    host.run_stronghold.return_value = True
    with pytest.raises(TaskEnd):
        clear(host)
    host.config.task_delay.assert_called_once_with(server_update=True)
    assert host.cl1_ap_preserve.call_count == int(retained is None and grant and ap >= 200)
    assert host.globe_enter.call_count == int(fought and retained is None)
    assert host.os_order_execute.call_count == int(fought and retained is None)
    assert host.run_stronghold.call_count == host.fleet_repair.call_count == int(fought)
    assert host.handle_fleet_resolve.call_count == int(fought)
    assert session.operation_siren_select_stronghold.call_count == int(fought)
    assert session.operation_siren_finish_stronghold.call_count == int(fought)


def test_native_grants_follow_only_the_selected_task(tmp_path):
    grants = {'shop.purchase': 0, 'mission.claim': 3}
    profile = compatibility_profile('legacy-session', grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    a = SimpleNamespace(_action_ledger=ledger)
    s = SimpleNamespace(open=lambda: a, action_ledger=ledger, opsi_limits=policy())
    renew = runner.maybe_renew_native_task_grants
    assert not renew(s, False, 'opsi_shop', 'opsi_shop', allowance_dir=tmp_path)
    assert not renew(s, True, 'goto_main', 'opsi_shop', allowance_dir=tmp_path)
    assert not list(tmp_path.iterdir())
    for command, expected in [('opsi_shop', 1), ('commission', 0), ('opsi_voucher', 1),
                              ('opsi_shop', 0), ('shop_once', 0)]:
        assert renew(s, True, command, command, allowance_dir=tmp_path)
        assert a._action_ledger is s.action_ledger
        assert s.action_ledger.allowed('shop.purchase') is bool(expected)
        assert s.action_ledger.remaining('shop.purchase') == expected
        assert s.action_ledger.remaining('mission.claim') == 3
        assert s.action_ledger.policy_sha256 == compatibility_policy_sha256(
            profile.profile_id, {**grants, 'shop.purchase': expected})


@pytest.mark.parametrize('command,name,price,currency,ok', [
    ('opsi_shop', 'DevelopmentMaterialT3', 1, None, True),
    ('opsi_shop', 'DevelopmentMaterialT3', 2, None, False),
    ('opsi_voucher', 'HECombatPlan', 100, 'Voucher', True),
    ('opsi_voucher', 'HECombatPlan', 100, 'Oil', False),
    ('opsi_archive', 'LoggerArchiveT10', 800, 'Voucher', True),
    ('opsi_archive', 'LoggerArchiveT11', 800, 'Voucher', False),
    ('opsi_archive', 'HECombatPlan', 100, 'Voucher', False),
    ('opsi_shop', 'DevelopmentMaterialT3', 1, 'SpecialExchangeTicket', False),
])
def test_selected_quote_only_and_never_replay(command, name, price, currency, ok, monkeypatch):
    purchase = Mock(return_value=SimpleNamespace(generation=80, capability_id='shop.purchase'))
    session = SimpleNamespace(operation_siren_action_point_state=Mock(),
                              purchase_operation_siren_shop_item_once=purchase,
                              purchase_operation_siren_voucher_item_once=purchase)
    record = {'command': command}
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: command)
    runner.bind_opsi_limits(session, policy(), lambda: record)
    call = (session.purchase_operation_siren_shop_item_once if currency is None
            else session.purchase_operation_siren_voucher_item_once)
    args = (1, name, price) if currency is None else (1, name, price, currency)
    if not ok:
        with pytest.raises(AlasSemanticActionDeferred):
            call(*args)
        purchase.assert_not_called()
        return
    call(*args)
    purchase.assert_called_once_with(*args)
    assert record['opsi_purchases'][0]['verified']
    with pytest.raises(AlasSemanticActionDeferred):
        call(*args)
    record.clear()
    record['command'] = 'commission'
    with pytest.raises(AlasSemanticActionDeferred):
        call(*args)
    purchase.assert_called_once()


def test_en_exact_exchanges_repeat_only_after_proof(tmp_path, monkeypatch):
    grants = {'shop.purchase': 0, 'mission.claim': 3}
    profile = compatibility_profile('legacy-session', grants)
    original = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                            recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                            policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    adapter = SimpleNamespace(_action_ledger=original)
    record = {'command': 'opsi_voucher'}
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: 'opsi_voucher')

    def verified(index, *args):
        assert not adapter._action_ledger.allowed('mission.claim')
        adapter._action_ledger.dispatch('shop.purchase', lambda: None)
        if index == 3:
            raise TimeoutError
        return SimpleNamespace(generation=80+index, capability_id='shop.purchase')

    session = Mock(purchase_operation_siren_voucher_item_once=verified, open=lambda: adapter)
    runner.bind_opsi_limits(session, policy(), lambda: record, en_exchange_dir=tmp_path)
    call = session.purchase_operation_siren_voucher_item_once
    invalid = [('HECombatPlan', 101, 'Voucher'), ('HECombatPlan', 100, 'Gem'), ('LoggerArchiveT2', 800, 'Voucher')]
    for args in invalid:
        with pytest.raises(AlasSemanticActionDeferred):
            call(0, *args)
    for i in [1, 2]:
        assert session.shop_purchase_allowed()
        call(i, 'HECombatPlan', 100, 'Voucher')
        assert not list(tmp_path.iterdir())
        assert adapter._action_ledger is original and not original.allowed('shop.purchase')
    with pytest.raises(TimeoutError):
        call(3, 'HECombatPlan', 100, 'Voucher')
    assert [p['verified'] for p in record['opsi_purchases']] == [True, True, False]
    assert adapter._action_ledger is original
    record.clear()
    record['command'] = 'opsi_voucher'
    assert not session.shop_purchase_allowed()
    with pytest.raises(AlasSemanticActionDeferred):
        call(4, 'HECombatPlan', 100, 'Voucher')
    assert original.remaining('mission.claim') == 3


def test_unsettled_purchase_is_not_replayed_within_task(monkeypatch):
    command = 'opsi_shop'
    record = {'command': command}
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: command)
    purchase = Mock(side_effect=TimeoutError)
    session = Mock(purchase_operation_siren_shop_item_once=purchase)
    runner.bind_opsi_limits(session, policy(), lambda: record)
    for error in (TimeoutError, AlasSemanticActionDeferred):
        with pytest.raises(error):
            session.purchase_operation_siren_shop_item_once(1, 'DevelopmentMaterialT3', 1)
    purchase.assert_called_once()
    assert not record['opsi_purchases'][0]['verified']


def test_record_only_ap_frames_read_within_selected_task(monkeypatch):
    command = 'opsi_meowfficer_farming'
    record = {'command': command}
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: command)
    state = SimpleNamespace(generation=7, current=104, item_counts=(0, 32, 4, 3))
    read = Mock(return_value=state)
    session = Mock(operation_siren_action_point_state=read)
    runner.bind_opsi_limits(session, policy(), lambda: record)
    read.assert_not_called()
    assert session.operation_siren_action_point_state() is state
    assert session.operation_siren_action_point_state() is state
    assert read.call_count == 2
    assert record['opsi_action_points'] == [{'generation': 7, 'current': 104, 'boxes': [32, 4, 3]}]
    record.clear()
    record['command'] = 'goto_main'
    session.operation_siren_action_point_state()
    assert 'opsi_action_points' not in record


@pytest.mark.parametrize("retained,allowed,ap,inventory,exit_open", [
    (False, False, 120, True, False),
    (False, True, 99, True, False),
    (False, True, 100, False, False),
    (False, True, 100, True, False),
    (True, False, 0, False, False),
    (True, False, 0, False, True),
])
def test_managed_obscure_runs_only_one_coordinate_or_resumes_the_existing_map(
        retained, allowed, ap, inventory, exit_open):
    from alas_headless import SemanticGateClosed, validate_alas_opsi_obscure_config

    clear = method("module/os/tasks/obscure.py", "OpsiObscure", "clear_obscure",
                   validate_alas_opsi_obscure_config=validate_alas_opsi_obscure_config,
                   get_os_reset_remain=lambda: 10, SemanticGateClosed=SemanticGateClosed)
    host = Mock()
    host.config.configure_mock(OpsiObscure_ForceRun=False, OpsiGeneral_UseLogger=False,
                               OpsiFleet_Fleet=3, OpsiFleet_Submarine=False)
    host.config.task_stop.side_effect = TaskEnd
    session = host.device.semantic_adapter
    session.opsi_limits = policy(obscure_cycles=1)
    session.operation_siren_retained_obscure.side_effect = [retained, False]
    session.operation_siren_coordinate_checkout_allowed.return_value = allowed
    session.operation_siren_state.return_value.action_points = ap
    session.operation_siren_obscure_exit_passage_position.return_value = (0, -1) if exit_open else None
    host.storage_get_next_item.return_value = inventory
    host.is_in_special_zone.return_value = True
    with pytest.raises(TaskEnd):
        clear(host)
    eligible = not retained and allowed and ap >= 100
    entered = eligible and inventory
    assert host.storage_get_next_item.call_count == int(eligible)
    if eligible:
        host.storage_get_next_item.assert_called_once_with("OBSCURE", use_logger=False)
    assert host.fleet_set.call_count == host.os_order_execute.call_count == int(entered)
    if entered:
        host.fleet_set.assert_called_once_with(3)
        host.os_order_execute.assert_called_once_with(recon_scan=True, submarine_call=False)
    assert host.run_auto_search.call_count == int(entered or (retained and not exit_open))
    assert host.map_exit.call_count == host.handle_after_auto_search.call_count == int(entered or retained)
    host.config.task_delay.assert_called_once_with(server_update=True)


def test_normal_schedule_counts_instead_of_limiting_repeated_purchases(tmp_path, monkeypatch):
    grants = {"shop.purchase": 0, "campaign.sortie": 0}
    profile = compatibility_profile("legacy-session", grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    session = SimpleNamespace(action_ledger=ledger)
    def verified(index, *args):
        ledger.dispatch("shop.purchase", lambda: None)
        if index == 71:
            raise TimeoutError
        return SimpleNamespace(generation=80+index, capability_id="shop.purchase")
    session.purchase_operation_siren_voucher_item_once = verified
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_voucher")
    record = {"command": "opsi_voucher"}
    assert not ledger.allowed("shop.purchase")
    with runner.native_task(session, record, tmp_path):
        call = session.purchase_operation_siren_voucher_item_once
        assert ledger.allowed("shop.purchase") and ledger.remaining("shop.purchase") is None
        assert not ledger.allowed("unknown.operation")
        for i in range(70):
            call(i, "HECombatPlan", 100, "Voucher")
        assert ledger.used("shop.purchase") == 70
        with pytest.raises(TimeoutError):
            call(71, "HECombatPlan", 100, "Voucher")
        with pytest.raises(AlasSemanticActionDeferred):
            call(72, "HECombatPlan", 100, "Voucher")
    assert record["action_units"] == {"shop.purchase": 71}
    assert not ledger.allowed("shop.purchase") and ledger.remaining("shop.purchase") == 0
    assert session.purchase_operation_siren_voucher_item_once is verified
    assert not hasattr(session, "opsi_current_record")
    assert (tmp_path / "opsi_voucher.pending.json").exists()


def test_native_task_scope_is_synchronous_and_released_on_failure(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from alas_headless.adapter.ledger import ActionNotDispatched
    grants = {"campaign.sortie": 0, "mission.claim": 1}
    ledger = ActionLedger(profile=compatibility_profile("legacy-session", grants),
                          inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256("legacy-session", grants))
    session = SimpleNamespace(action_ledger=ledger)
    record = {"command": "main"}
    with pytest.raises(RuntimeError, match="test failure"), runner.native_task(session, record, tmp_path):
        with ThreadPoolExecutor(1) as pool:
            assert not pool.submit(ledger.allowed, "campaign.sortie").result()
            assert not pool.submit(ledger.allowed, "mission.claim").result()
        def rejected():
            raise ActionNotDispatched(ValueError("stale frame"))
        with pytest.raises(ValueError, match="stale frame"):
            ledger.dispatch("campaign.sortie", rejected)
        assert ledger.used("campaign.sortie") == 0
        for _ in range(100):
            before = ledger.checkpoint("campaign.sortie")
            ledger.dispatch("campaign.sortie", lambda: None)
            assert ledger.checkpoint("campaign.sortie") == before - 1
        assert ledger.used("campaign.sortie") == 100
        raise RuntimeError("test failure")
    assert not ledger.allowed("campaign.sortie") and ledger.remaining("mission.claim") == 1
    assert record["action_units"] == {"campaign.sortie": 100}
