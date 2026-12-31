from dataclasses import replace
import sys
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from alas_headless.adapter.en_opsi import COMMANDS, validate_limits, validate_panel
from alas_headless.adapter.en_restart import COMPONENT, EnRestart, PACKAGE
from alas_headless.adapter.semantic.session_combat import SessionCombatPorts
from alas_headless.oracle.transport import AdbObserverBridge
from alas_headless.opsi_daily_limits import OpsiDailyLimits
from alas_headless.semantic_oracle import SemanticGateClosed
from tests.test_inherited_opsi_auto_search_reward import setup
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_text, make_ui


@pytest.mark.parametrize("change", ["ok", "no_map", "wrong_title", "reversed", "other_client"])
def test_english_home_return_requires_world_scene_and_both_choices(change):
    from tests.semantic_support.observer_fixtures import make_image
    root = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
    stage = "LevelCamera/Canvas/LevelOrigin/top/adapt/top_stage/"
    choices = [root + f"button_container/custom_button_{i}(Clone)" for i in (1, 2)]
    b = FakeBackend([make_button(path.split("/")[-1], path) for path in choices + [stage + "back_button"]])
    b.ui = make_ui([
        make_text("Return to the home screen? ", root + "msg_panel/content"),
        make_text("Confirm" if change != "reversed" else "Cancel", choices[0] + "/pic"),
        make_text("Cancel" if change != "reversed" else "Confirm", choices[1] + "/pic"),
        make_text("NA Ocean SW Sector B - Safe Zone", stage + ("other" if change == "wrong_title" else "title/name")),
    ], images=[] if change == "no_map" else [make_image("UICamera/Canvas/UIMain/WorldUI(Clone)/panel")])
    o = make_oracle(b)
    if change != "other_client":
        o.fingerprint = replace(o.fingerprint, package=PACKAGE)
        for snap in b.snapshot, b.buttons, b.ui:
            snap["package"] = PACKAGE
    if change == "ok":
        assert o.observation_prompt_kind() == "opsi-exit"
        assert o.click_operation_siren_exit(True).semantic_id == "os/exit/confirm"
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_exit(True)
        assert not b.taps


def test_file_overlay_defers_search_only():
    from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    from alas_headless.oracle.errors import SemanticFileZoneOverlay

    def select(*args):
        raise SemanticFileZoneOverlay("covered")
    session = NS(refresh_frame=lambda: None, open=lambda: NS(click_operation_siren_globe_map_zone=select))
    for command, error in (("opsi_stronghold", AlasSemanticActionDeferred), ("opsi_daily", SemanticFileZoneOverlay)):
        with patch("alas_headless.adapter.semantic.session_opsi.current_semantic_task", return_value=command):
            with pytest.raises(error, match="covered"):
                SessionOpsiPorts.click_operation_siren_globe_map_zone(session, "卡利比安海D", (378, 77))


@pytest.mark.parametrize('case', ['safe', 'ordinary', 'archive_only', 'unknown', 'moved',
                                  'covered', 'mixed', 'truncated', 'unverified', 'other_task',
                                  'stalled_pin', 'older_pin', 'changed_pin', 'covered_pin', 'split_pin'])
def test_stronghold_file_pin_requires_a_fully_observed_named_alternative(case, monkeypatch):
    from alas_headless.adapter.semantic.opsi import OpsiAdapterPorts, AlasSemanticActionDeferred
    monkeypatch.setattr('alas_headless.adapter.semantic.opsi.time.sleep', lambda _: None)
    name = '卡利比安海D'
    profile = NS(active_command='opsi_daily' if case == 'other_task' else 'opsi_stronghold',
                 pending_file_pin=('other' if case == 'moved' else name, 11))
    options = {'ordinary': ('DANGEROUS', 'ARCHIVE'), 'archive_only': ('ARCHIVE',),
               'unknown': ('ARCHIVE', 'UNKNOWN', 'SAFE')}.get(case, ('ARCHIVE', 'SAFE'))
    selected, opened = [], []
    def open_selector(n):
        opened.append(n)
        return NS(generation=n)
    def choose(expected, *, expected_options, minimum_generation):
        assert expected_options == options
        assert minimum_generation == 16
        selected.append(expected)
        if case != 'unverified':
            profile.pending_file_pin = None
        return NS(generation=17)
    def frame(n):
        return NS(read_state=lambda: NS(generation=n), _en_file_panel=lambda _: True,
                  read_ui_state=lambda: NS(generation=n + int((case == 'mixed' and n == 16)
                                                              or (case == 'split_pin' and n == 13)),
                       image_truncated=False, skipped_count=0,
                       snapshot=dict(text_truncated=case == 'truncated' and n == 16, toggle_truncated=False)),
                  observation_target_present=lambda name: True,
                  en_file_selector_ready=lambda _: n != 14,
                  _blocking_rules=lambda *_: ((case == 'covered' and n == 16)
                                               or (case == 'covered_pin' and n == 13)),
                  click_operation_siren_globe_zone_switch=lambda: open_selector(n),
                  operation_siren_globe_zone_types=lambda: options)
    generations = {'stalled_pin': [11] * 12, 'older_pin': [10]}.get(case, [11, 11, 13, 14, 15, 16])
    def frames():
        for n in generations:
            if n == 13 and case == 'changed_pin':
                profile.pending_file_pin = ('other', n)
            yield frame(n)
    observations = frames()
    receipts = []
    adapter = NS(oracle=NS(_en_exploration=lambda: profile, click_operation_siren_globe_zone_type=choose),
                 _record_direct_action=lambda command, receipt: receipts.append((command, receipt.generation)),
                 _fresh_input_oracle=lambda: next(observations))
    def resolve():
        return OpsiAdapterPorts._resolve_stronghold_pin(adapter, name, NS(generation=10))
    if case in ('ordinary', 'safe'):
        assert resolve().generation == 17
        assert selected == ['SAFE' if case == 'safe' else 'DANGEROUS']
    else:
        with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred)):
            resolve()
        assert selected == (['SAFE'] if case == 'unverified' else [])
    assert opened == ([] if case.endswith('_pin') or case in ('moved', 'other_task') else [13])
    assert receipts == [('opsi_stronghold', generation) for generation in opened]


@pytest.mark.parametrize("case", [
    "complete", "mounting", "missing_toggle", "stale_choice", "disabled", "truncated", "overlap", "no_owner",
])
def test_stronghold_file_menu_waits_for_populated_and_uniquely_bound_controls(case):
    from alas_headless.oracle.opsi_globe import OpsiGlobeOracle, Bounds, Point
    reader = OpsiGlobeOracle()
    root = "SVFloatPanel(Clone)/select_mask/marking/"
    ui = NS(texts=[], toggles=[])
    def label(text, key, bounds):
        return NS(path=root + key, text=text, bounds=bounds, active_in_hierarchy=True,
                  active_and_enabled=True, truncated=False)
    if case != "no_owner":
        ui.texts.append(label("File Zones", "Text", Bounds(20, 20, 160, 50)))
    if case == "mounting":
        assert not reader.en_file_selector_ready(ui)
        return
    for i, text in enumerate(("File Zones", "Secured", "Explorable")):
        path = "toggles/toggle" + ("(Clone)" if i else "")
        y = 50 + i * 55
        bounds = Bounds(20, y, 160, y+55)
        ui.texts.append(label(text, path + "/Text", bounds))
        ui.toggles.append(NS(path=root + path, bounds=bounds, point=Point(90, y+20),
                             active_in_hierarchy=True, active_and_enabled=True,
                             interactable=True, raycast_top=None, checked=i == 0))
    if case == "complete":
        ui.texts.reverse()
        assert reader.en_file_selector_ready(ui)
        return
    if case == "missing_toggle":
        ui.toggles.pop()
        assert not reader.en_file_selector_ready(ui)
        return
    if case == "stale_choice":
        ui.toggles[1].checked = True
        ui.toggles[0].checked = False
    if case == "truncated":
        ui.texts[-1].truncated = True
    if case == "disabled":
        ui.toggles[-1].interactable = False
    if case == "overlap":
        ui.toggles[-1].bounds = ui.toggles[-2].bounds
    with pytest.raises(SemanticGateClosed):
        reader.en_file_selector_ready(ui)


def test_file_pin_does_not_authorize_archive_entry_or_another_zone():
    from alas_headless.oracle.opsi_globe import OpsiGlobeOracle
    from alas_headless.adapter.en_restart import current_profile
    o = OpsiGlobeOracle()
    o.fingerprint = NS(package=PACKAGE, expected_pid=12)
    profile = NS(active_command="opsi_explore", verified_pid=12, pending_file_pin=None)
    root = "SVFloatPanel(Clone)/point/line/bg/"
    labels = [NS(path=root + suffix, text=text, active_and_enabled=True, active_in_hierarchy=True,
                 bounds=True, truncated=False) for suffix, text in (
                     ("title/name/subText", "File Zones"), ("icon/marking/Text", "File Zones"),
                     ("enter/cost/Text", "<color=#92FC63FF>191</color>/0"))]
    ui = NS(skipped_count=0, image_truncated=False, generation=23, texts=labels)
    expected = "卡利比安海D"
    assert not o._en_file_overlay(ui, expected, (378, 77))
    token = current_profile.set(profile)
    try:
        with patch("alas_headless.adapter.task_lifecycle.current_semantic_task", return_value="opsi_explore"):
            assert not o._en_file_overlay(ui, expected, (378, 78))
            assert not o._en_file_overlay(ui, "other", (378, 77))
            labels[-1].text = "191/10"
            assert not o._en_file_overlay(ui, expected, (378, 77))
            labels[-1].text = "191/0"
            assert o._en_file_overlay(ui, expected, (378, 77))
            assert profile.pending_file_pin == (expected, 23)
            o.operation_siren_globe_state = lambda: NS(zone_type="档案海域")
            with pytest.raises(SemanticGateClosed, match="unresolved"):
                o.click_operation_siren_globe_zone_enter()
            with pytest.raises(SemanticGateClosed, match="ordinary"):
                o.click_operation_siren_globe_zone_type("ARCHIVE")
    finally:
        current_profile.reset(token)


@pytest.mark.parametrize("change", ["ok", "blocked", "mixed", "duplicate", "disabled", "wrong_zone"])
def test_en_file_overlay_selector_requires_matching_control_and_named_result(change):
    from alas_headless.oracle.opsi_globe import OpsiGlobeOracle, Bounds
    o = OpsiGlobeOracle()
    o.fingerprint = NS(package=PACKAGE, component=COMPONENT)
    path = "SVFloatPanel(Clone)/select_mask/marking/toggles/toggle(Clone)"
    base = dict(active_in_hierarchy=True, active_and_enabled=True, bounds=Bounds(11, 22, 91, 72))
    label = NS(path=path + "/Text", text="Secured", truncated=False, **base)
    toggle = NS(path=path, interactable=change != "disabled", checked=False, raycast_top=None, **base)
    ui = NS(generation=15, texts=[label], toggles=[toggle] * (2 if change == "duplicate" else 1))
    state = NS(generation=16 if change == "mixed" else 15)
    p = NS(pending_file_pin=("卡利比安海D", 10), bridge=NS(frame=lambda: (o, state, ui)))
    o._en_exploration = lambda: p
    o.operation_siren_globe_zone_types = lambda: ("SAFE", "DANGEROUS", "ARCHIVE")
    o._blocking_rules = lambda *args: change == "blocked"
    o._foreground_component = lambda: COMPONENT
    o.operation_siren_globe_state = lambda: NS(
        zone_name="wrong" if change == "wrong_zone" else "卡利比安海D", zone_type="安全海域")
    o.read_state = lambda: NS(generation=20)
    o._sleep = lambda _: None
    taps = []
    o._tap = lambda *args: taps.append(args)
    if change == "ok":
        assert o.click_operation_siren_globe_zone_type("SAFE").generation == 15
        assert not p.pending_file_pin
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_globe_zone_type("SAFE")
        assert p.pending_file_pin
    assert len(taps) == int(change in ("ok", "wrong_zone"))


def test_en_shop_catalog_labels_require_matching_icons_and_client():
    from tests.test_semantic_oracle_opsi_voucher_catalog import catalog_backend
    backend = catalog_backend(icon="Wdanganluopan1")
    oracle = make_oracle(backend)
    label = next(t for t in backend.ui["texts"] if t["path"].endswith("name_mask/name"))
    label["text"] = "Classified .."
    with pytest.raises(SemanticGateClosed):
        oracle.operation_siren_voucher_items()
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = PACKAGE
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    assert oracle.operation_siren_voucher_items()[0].canonical_name == "LoggerArchiveT1"
    label["text"] = "High-Effici.."
    with pytest.raises(SemanticGateClosed):
        oracle.operation_siren_voucher_items()
    resolve = oracle._canonical_operation_siren_shop_name
    assert resolve("Supercavita..", "21131", en=True) == "SupercavitationGenerator"
    with pytest.raises(SemanticGateClosed):
        resolve("Supercavita..", "21111", en=True)
    assert not backend.taps


def test_archive_first_volume_is_en_only_and_uses_the_same_voucher_quote():
    limits = OpsiDailyLimits(1, 2, 90, 2, ("opsi_archive",))
    args = ("opsi_archive", "LoggerArchiveT1", 800, "Voucher")
    assert limits.accepts(*args, en=True)
    assert not limits.accepts(*args)
    for name, amount, currency in [("LoggerArchiveT1", 800, "Gem"),
                                   ("LoggerArchiveT1", 900, "Voucher"),
                                   ("LoggerArchiveT11", 800, "Voucher")]:
        assert not limits.accepts("opsi_archive", name, amount, currency, en=True)


def test_en_material_tiers_follow_the_display_name_and_exact_token_price():
    from alas_headless.oracle.opsi_shop import OpsiShopOracle
    policy = OpsiDailyLimits(1, 2, 90, 2, ("opsi_shop",))
    resolve = OpsiShopOracle._canonical_operation_siren_shop_name
    for tier, icon, price in [(1, 3, 1), (2, 2, 5), (3, 1, 20)]:
        name = "DevelopmentMaterialT" + str(tier)
        sprite = "Wsucaixiang" + str(icon)
        assert resolve(f"T{tier} Developm..", sprite, en=True) == name
        assert resolve("材料", sprite) == "DevelopmentMaterialT" + str(icon)
        with pytest.raises(SemanticGateClosed):
            resolve("unknown", sprite, en=True)
        assert policy.accepts("opsi_shop", name, price, "SpecialExchangeTicket", en=True)
        assert not policy.accepts("opsi_shop", name, price, "Oil", en=True)
        assert not policy.accepts("opsi_shop", name, price + 1, "SpecialExchangeTicket", en=True)
    assert not policy.accepts("opsi_shop", "DevelopmentMaterialT3", 1, "SpecialExchangeTicket", en=True)


def test_voucher_catalog_waits_only_for_unmounted_sprites(monkeypatch):
    from unittest.mock import Mock
    from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
    from alas_headless.oracle.errors import SemanticVoucherIconPending
    monkeypatch.setattr("alas_headless.adapter.semantic.session_opsi.time.sleep", lambda _: None)
    session = Mock()
    read = session.open.return_value.oracle.operation_siren_voucher_items
    read.side_effect = [SemanticVoucherIconPending("Operation Siren voucher icon not mounted"), ("ready",),
                        SemanticGateClosed("Operation Siren voucher card icon is ambiguous")]
    assert SessionOpsiPorts.operation_siren_voucher_items(session) == ("ready",)
    with pytest.raises(SemanticGateClosed, match="ambiguous"):
        SessionOpsiPorts.operation_siren_voucher_items(session)
    session.refresh_frame.assert_called_once_with()


@pytest.mark.parametrize("change", ["none", "stale", "price", "duplicate"])
def test_en_voucher_drag_requires_same_quote_new_frame_and_unique_handle(change):
    from tests.test_semantic_oracle_opsi_voucher_catalog import catalog_backend, ROOT
    from alas_headless.oracle.contracts import Bounds
    from unittest.mock import Mock
    oracle = make_oracle(catalog_backend())
    items, state, ui = oracle._voucher_catalog_frame()
    item = replace(items[0], bounds=Bounds(300, -20, 450, 130))
    path = ROOT + "adapt/middle/content/world_shop/Scrollbar"
    track = replace(ui.images[0], path=path, sprite="Background", raycast_target=True,
                    raycast_top=None, bounds=Bounds(900, 180, 910, 680))
    handle = replace(track, path=path + "/Sliding Area/Handle", sprite="slider",
                     bounds=Bounds(900, 300, 910, 500))
    def view(target, slider):
        controls = tuple(replace(b, bounds=target.bounds) if b.name == 'item_tpl' else b
                         for b in state.buttons)
        images = (track, slider, slider) if change == "duplicate" else (track, slider)
        return (replace(state, generation=target.generation, buttons=controls),
                replace(ui, generation=target.generation, images=images))
    after = replace(item, bounds=Bounds(300, 190, 450, 340), price=101 if change == "price" else 100,
                    generation=item.generation + int(change != "stale"))
    oracle._voucher_catalog_frame = lambda: ((after,), *view(after, replace(handle, bounds=Bounds(900, 180, 910, 380))))
    oracle._swipe = Mock()
    oracle._sleep = Mock()
    if change == "none":
        assert oracle._en_voucher_position(item, *view(item, handle))[0] == after
    else:
        with pytest.raises(SemanticGateClosed):
            oracle._en_voucher_position(item, *view(item, handle))
    assert oracle._swipe.call_count == int(change != "duplicate")


def test_en_meta_post_award_acknowledges_existing_receipt_without_tapping():
    from alas_headless import AlasSemanticAdapter
    from tests.test_meta_reward_entry import character_backend
    backend = character_backend("4740/5000")
    oracle = make_oracle(backend)
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = PACKAGE
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    adapter.begin_meta_beacon()
    receipt = NS(generation=backend.snapshot["generation"] - 1, semantic_id="reward/award-info/close")
    adapter._meta_reward_close_receipt = receipt
    assert adapter.click(NS(name="GET_ITEMS_1")) is receipt
    assert adapter._meta_reward_close_receipt is None
    assert not backend.taps


def test_empty_en_assist_list_has_no_combat_target():
    from tests.semantic_support.observer_fixtures import make_image
    root = "UICamera/Canvas/UIMain/WorldBossUI(Clone)/pages/CurrentWorldBossChallengeUI(Clone)/"
    backend = FakeBackend([make_button("point", root + "point")])
    backend.ui = make_ui([make_text("0/3", root + "point/Text")], images=[
        make_image(root + f"list_panel/mask/bg/container/{i}/empty", "empty") for i in range(1, 9)])
    oracle = make_oracle(backend)
    assert not oracle.en_meta_empty_assist_list()
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = PACKAGE
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    assert oracle.en_meta_empty_assist_list()
    with pytest.raises(SemanticGateClosed):
        oracle.meta_assist_state()
    backend.ui["images"][0]["path"] = "unknown"
    assert not oracle.en_meta_empty_assist_list()
    assert not backend.taps


def test_en_voucher_preserves_logger_inventory_only_with_explicit_disabled_setting(monkeypatch):
    from alas_headless.adapter.en_opsi import voucher_without_loggers
    class Storage:
        def logger_use(self):
            raise AssertionError("unrequested activation")

    class OperationSiren(Storage):
        config = NS(cross_get=lambda keys: False)

    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_voucher")
    with voucher_without_loggers(OperationSiren):
        OperationSiren().logger_use()
        OperationSiren.config.cross_get = lambda keys: True
        with pytest.raises(SemanticGateClosed):
            OperationSiren().logger_use()
    assert OperationSiren.logger_use is Storage.logger_use


def test_meta_4500_requires_both_progress_labels_on_en():
    from tests.test_meta_reward_entry import ready_character_backend
    backend = ready_character_backend()
    oracle = make_oracle(backend)
    for text in backend.ui["texts"]:
        text["text"] = "<color=#92FC63FF>4740</color>/4500"
    with pytest.raises(SemanticGateClosed):
        oracle.meta_sync_progress_target()
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = PACKAGE
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    assert oracle.meta_sync_progress_target()
    backend.ui["texts"][1]["text"] = "<color=#92FC63FF>4740</color>/2000"
    with pytest.raises(SemanticGateClosed):
        oracle.meta_sync_progress_target()
    assert not backend.taps


def test_en_reward_title_and_button_must_match_the_same_client():
    backend, oracle = setup()
    exit_label, title = backend.ui["texts"]
    exit_label["text"] = "Exit"
    title["text"] = "Total Rewards"
    title["path"] = title["path"].removesuffix("/title_en")
    assert not oracle._operation_siren_auto_search_reward_control_proven(oracle.read_state())
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = PACKAGE
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    assert oracle._operation_siren_auto_search_reward_control_proven(oracle.read_state())
    title["text"] = "Rewards"
    assert not oracle._operation_siren_auto_search_reward_control_proven(oracle.read_state())
    assert not backend.taps


def test_opsi_command_scoped_to_verified_login_and_matching_panel():
    profile = EnRestart("serial", "Washington", "a"*40, {}, daily_tasks=frozenset(COMMANDS))
    profile.bridge = NS(pid=22)
    profile.verified_pid = 22
    panel = dict(Scheduler=dict(Command="OpsiDaily"), OpsiFleet=dict(Fleet=1, Submarine=False),
                 OpsiDaily=dict(UseTuningSample=False))
    with profile.daily_command("OpsiDaily", "opsi_daily", panel):
        assert profile.active_command == "opsi_daily"
    for command in ("opsidaily", "opsi_shop", "opsi_month_boss"):
        with pytest.raises(SemanticGateClosed), profile.daily_command("OpsiDaily", command, panel):
            pytest.fail("cross-task command")
    panel["OpsiFleet"]["Submarine"] = True
    with pytest.raises(SemanticGateClosed):
        validate_panel("OpsiDaily", panel)


def test_opsi_limits_are_mandatory_and_exchanges_cannot_be_inherited():
    limits = OpsiDailyLimits(1, 2, 90, 2, ("opsi_voucher",))
    validate_limits({"OpsiVoucher"}, limits)
    for tasks, policy in [({"OpsiDaily"}, None), ({"OpsiDaily"}, limits),
                          ({"OpsiShop"}, limits), ({"Dorm"}, limits),
                          ({"OpsiVoucher"}, replace(limits, min_farming_ap=70))]:
        with pytest.raises(ValueError):
            validate_limits(tasks, policy)


def test_zone_type_tokens_do_not_cross_clients():
    _, oracle = setup()
    assert oracle._globe_zone_label("Secured") == "Secured"
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    assert oracle._globe_zone_label("Secured") == "安全海域"
    assert oracle._globe_zone_label("Explorable") == "普通海域"
    assert oracle._globe_zone_label("File Zones") == "档案海域"
    with pytest.raises(SemanticGateClosed):
        oracle._globe_zone_label("Secured?")


def test_en_search_transition_does_not_replay_input_during_combat(monkeypatch):
    from unittest.mock import Mock
    from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
    session = Mock()
    reader = session.open.return_value.oracle
    reader.read_state.side_effect = ["loading", "battle", "returned"]
    reader._matches.side_effect = lambda state, key: state != "battle" and key == "os/page/back"
    reader._blocking_rules.side_effect = [(NS(blocker_id="loading"),), ()]
    reader.operation_siren_strategic_search_state.return_value = "off"
    monkeypatch.setattr("alas_headless.adapter.semantic.session_opsi.time.sleep", lambda _: None)
    assert SessionOpsiPorts._en_strategic_transition(session) == "off"
    assert session.refresh_frame.call_count == 2
    reader.operation_siren_strategic_search_state.assert_called_once_with()
    reader.click.assert_not_called()


def test_en_hazard_encounter_hands_real_combat_to_native_counter(monkeypatch):
    from unittest.mock import Mock
    from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
    session = SessionOpsiPorts()
    session.package = PACKAGE
    adapter = Mock()
    session.open = lambda: adapter
    session.refresh_frame = Mock()
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_hazard1_leveling")
    adapter.oracle._daily_combat_visible.return_value = True
    adapter._operation_siren_strategic_search_owned = False
    assert session.start_operation_siren_strategic_search() == ()
    assert adapter._operation_siren_combat_active is True
    assert adapter._operation_siren_auto_search_active is True
    assert not adapter._operation_siren_strategic_search_owned
    adapter.oracle.click.assert_not_called()


def test_globe_names_bind_to_unique_installed_zone(monkeypatch):
    _, oracle = setup()
    oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE)
    table = {71: dict(en="Mediterranee A", cn="陆间海A")}
    monkeypatch.setitem(sys.modules, "module.os.map_data", NS(DIC_OS_MAP=table))
    label = NS(text="Méditerranée A - Safe Zone", active_in_hierarchy=True, active_and_enabled=True,
               bounds=object(), truncated=False, path="SVFloatPanel(Clone)/point/line/bg/title/name/subText")
    ui = NS(texts=[label])
    assert oracle._operation_siren_globe_zone_name_from_ui(ui) == "陆间海A"
    table[72] = dict(en="Mediterranee A", cn="other")
    with pytest.raises(SemanticGateClosed):
        oracle._operation_siren_globe_zone_name_from_ui(ui)


def test_en_meta_landing_preserves_progress_and_days():
    root = "WorldBossUI(Clone)/pages/WorldBossEntranceUI(Clone)/"
    b = FakeBackend([make_button("back", root+"blur_panel/adapt/top/back"),
                     make_button("current", root+"current"), make_button("past", root+"past")])
    b.ui = make_ui([make_text(text, root+suffix) for suffix, text in (
        ("current_progress/value", "40/200"), ("past_progress/value", "70/1400"),
        ("current/acc", "40/200"), ("current/consume", "100"), ("current/time", "80 day(s)"))])
    o = make_oracle(b)
    for snapshot in (b.snapshot, b.buttons, b.ui):
        snapshot["package"] = PACKAGE
    o.fingerprint = replace(o.fingerprint, package=PACKAGE)
    state = o.meta_entrance_state()
    assert (state.current_points, state.consume_points, state.remaining_days) == (40, 100, 80)
    b.ui["texts"][-1]["text"] = "80 hours"
    with pytest.raises(SemanticGateClosed):
        o.meta_entrance_state()


def test_en_combat_rebinds_only_verified_runtime_not_cn_selectors():
    revision = "a"*40
    profile = EnRestart("serial", "Washington", revision, {"apk": "1"*64, "il2cpp": "2"*64})
    host = NS(package=PACKAGE, component=COMPONENT, driver_revision=revision,
              trace=None, runtime_handle=NS(pid=27), _combat_manifest=None)
    with profile.bind():
        with pytest.raises(SemanticGateClosed):
            SessionCombatPorts._live_combat_manifest(host)
        profile.verified_pid = 27
        en = SessionCombatPorts._live_combat_manifest(host)
    host._combat_manifest = None
    cn = SessionCombatPorts._live_combat_manifest(host)
    assert en.package == PACKAGE and cn.package == "com.bilibili.azurlane"
    assert en.game_fingerprint != cn.game_fingerprint
    assert en.resources == cn.resources


def test_map_projection_requires_verified_same_task():
    profile = EnRestart("serial", "Washington", "a"*40, {}, daily_tasks=frozenset({"OpsiDaily"}))
    bridge = profile.make_bridge("serial", PACKAGE)
    bridge.pid = profile.verified_pid = 123
    line = "GET /v1/globe-map-drag 558 375 608 325\n"
    with patch.object(AdbObserverBridge, "request") as call:
        with pytest.raises(SemanticGateClosed):
            bridge.request(line)
        profile.active_command = "opsi_daily"
        with patch("alas_headless.adapter.task_lifecycle.current_semantic_task", return_value="opsi_daily"):
            bridge.request(line)
            with pytest.raises(SemanticGateClosed):
                bridge.request("GET /v1/retirement-scrollbar-input 2 3\n")
            bridge.pid += 1
            with pytest.raises(SemanticGateClosed):
                bridge.request(line)
        call.assert_called_once_with(line)
