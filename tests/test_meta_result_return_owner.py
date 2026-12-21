from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from alas_headless import AlasSemanticAdapter, AlasSemanticSession
from tests.semantic_support.adapter_fixtures import FakeOracle, NamedButton
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle


@pytest.mark.parametrize('owner', ['beacon', 'assist'])
@pytest.mark.parametrize('receipt,newer,result,combat,page,released', [
    (True, True, False, False, True, True),
    (False, True, False, False, True, False),
    (True, False, False, False, True, False),
    (True, True, True, False, True, False),
    (True, True, False, True, True, False),
    (True, True, False, False, False, False),
])
def test_meta_return_releases_only_accepted_result_on_new_proven_page(
        owner, receipt, newer, result, combat, page, released):
    o = FakeOracle()
    o.read_state = Mock(return_value=SimpleNamespace(generation=11 if newer else 10))
    o.daily_battle_result_visible = lambda: result
    o.daily_combat_visible = lambda: combat
    o.meta_page_visible_value = page
    o.operation_siren_battle_result_visible = lambda: False
    a = AlasSemanticAdapter(o, package_gate=lambda: None)
    getattr(a, 'begin_meta_' + owner)()
    a._operation_siren_combat_active = True
    s = AlasSemanticSession('emulator-test', '506b76f698b5089aaa29c4e7908b48edb8532a44')
    s.adapter = a
    s.open = lambda: a
    s._combat_last_result_receipt = SimpleNamespace(generation=10) if receipt else None
    s._live_combat_visible = Mock(return_value=())
    # This is the first presence probe in the original META expected_end.
    assert not s.appear(NamedButton('BATTLE_PREPARATION'))
    assert a.operation_siren_combat_committed() is (not released)
    if released:
        s._live_combat_visible.assert_not_called()
        assert s._combat_last_result_receipt is None
    assert o.click_calls == []


@pytest.mark.parametrize("case", ["valid", "assist", "missing", "duplicate", "covered", "stale"])
def test_own_beacon_can_return_to_preparation_only_after_an_accepted_result(case):
    detail = "UICamera/Canvas/UIMain/WorldBossUI(Clone)/pages/CurrentWorldBossDetailUI(Clone)/"
    prep = "OverlayCamera/Overlay/UIMain/PreCombatUI(Clone)/"
    paths = [detail + "list_btn", detail + "btns/help_btn", detail + "btns/start_btn",
             prep + "adapt/right/start", prep + "blur_panel/top/back_btn"]
    buttons = [make_button(path.split("/")[-1], path, raycast_top=None) for path in paths]
    if case == "missing":
        buttons.pop(1)
    if case == "duplicate":
        buttons.append(dict(buttons[-1]))
    if case == "covered":
        buttons[-1]["raycast_top"] = False
    backend = FakeBackend(buttons)
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    if case == "assist":
        adapter.begin_meta_assist()
    else:
        adapter.begin_meta_beacon()
    adapter._operation_siren_combat_active = True
    session = AlasSemanticSession("emulator-test", oracle.fingerprint.driver_revision)
    session.adapter = adapter
    session.open = lambda: adapter
    session._live_combat_visible = Mock(return_value=())
    session._combat_last_result_receipt = SimpleNamespace(generation=10 if case == "stale" else 9)
    assert session.appear(NamedButton("BATTLE_PREPARATION")) is (case == "valid")
    assert adapter.operation_siren_combat_committed() is (case != "valid")
    assert not backend.taps
