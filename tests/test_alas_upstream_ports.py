"""Exercise the installed devices, prep and tracking seams on the locked ALAS source."""
import ast
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticUnmapped, SemanticGateClosed
from alas_headless.adapter.semantic.campaign_preparation import CampaignPreparationAdapterPorts
from tests.test_alas_config_branch_compatibility import method, source


@pytest.mark.parametrize("operation,arguments", [
    ("input_text", ("dummy", object())), ("current_ime", ()), ("get_clipboard", ()),
    ("ensure_clipboard", ()), ("drag", ((0, 0), (1, 1))),
])
def test_device_input_cannot_reach_platform_backends(operation, arguments):
    owner = "Control" if operation == "drag" else "Input"
    dispatch = method(f"module/device/{owner.lower()}.py", owner, operation)
    reject = Mock(side_effect=AlasSemanticUnmapped("unreviewed input"))
    device = SimpleNamespace(semantic_adapter=SimpleNamespace(reject_raw_input=reject))
    kwargs = {"hold_duration": 1.05} if operation == "drag" else {}
    with pytest.raises(AlasSemanticUnmapped, match="unreviewed input"):
        dispatch(device, *arguments, **kwargs)
    reject.assert_called_once_with(operation)


@pytest.mark.parametrize("alias,identity", [
    ("TACTICAL_CHECK_2", "TACTICAL_CHECK"), ("MAP_PREPARATION_HARD", "MAP_PREPARATION"),
    ("RAID_CHECK_20260827", "RAID_CHECK"),
])
def test_extra_art_does_not_change_the_semantic_target(alias, identity):
    assert AlasSemanticAdapter._button_name(SimpleNamespace(name=alias)) == identity
    assert AlasSemanticAdapter._button_name(alias + "_OTHER") == alias + "_OTHER"


@pytest.mark.parametrize("class_name,prefix", [
    ("SwitchClearMode", "FAST_FORWARD"), ("SwitchAutoSearch", "AUTO_SEARCH"),
])
def test_native_switch_rechecks_current_state_before_dispatch(class_name, prefix):
    path = "module/handler/fast_forward.py"
    classes = [node for node in ast.parse(source(path)).body if isinstance(node, ast.ClassDef)
               and node.name in ("PreparationSwitch", class_name)]
    env = {"Switch": object}
    exec(compile(ast.Module(body=classes, type_ignores=[]), path, "exec"), env)
    control = env[class_name]()
    session = SimpleNamespace(appear=Mock(side_effect=lambda resource: resource == prefix + "_OFF"))
    main = SimpleNamespace(device=SimpleNamespace(semantic_adapter=session, click=Mock()))
    assert control.get(main) == "off"
    control.click("off", main)
    main.device.click.assert_called_once_with(prefix + "_OFF")
    session.appear.side_effect = lambda resource: resource == prefix + "_ON"
    with pytest.raises(SemanticGateClosed):
        control.click("off", main)
    session.appear.side_effect = lambda _: False
    assert control.get(main) == "unknown"
    with pytest.raises(SemanticGateClosed):
        control.click("on", main)
    assert main.device.click.call_count == 1


@pytest.mark.parametrize("key,bar,count", [("fleet1", "FLEET_1_BAR", 6),
                                          ("fleet2", "FLEET_2_BAR", 6),
                                          ("submarine", "SUBMARINE_BAR", 2)])
def test_native_fleet_detector_uses_only_the_owned_complete_dropdown(key, bar, count):
    state = SimpleNamespace(options=tuple(range(count)), active_indices=(2,))
    context = SimpleNamespace(fleet_dropdown_row=key)
    read = Mock(return_value=state)
    adapter = SimpleNamespace(_require_campaign_context=lambda: context,
                              oracle=SimpleNamespace(campaign_fleet_dropdown_state=read))
    session = SimpleNamespace(campaign_fleet_options=lambda row:
                              CampaignPreparationAdapterPorts.campaign_fleet_options(adapter, row))
    update = method("module/map/map_fleet_preparation.py", "FleetOperator", "update_options",
                    Button=SimpleNamespace)
    operator = SimpleNamespace(_bar=bar, _semantic_adapter=lambda: session, _semantic_row_key=lambda: key)
    update(operator)
    read.assert_called_once_with()
    assert [row.name for row in operator.options.values()] == [f"{bar}_INDEX_{i+1}" for i in range(count)]
    assert [i for i, row in operator.options.items() if row.selected] == [2]
    assert not any(row.area or row.button for row in operator.options.values())
    state.options = state.options[:-1]
    with pytest.raises(SemanticGateClosed, match="size"):
        update(operator)
    assert not operator.options
    context.fleet_dropdown_row = "other"
    with pytest.raises(SemanticGateClosed, match="identity"):
        update(operator)
    read.return_value = None
    update(operator)
    assert not operator.options



@pytest.mark.parametrize("flag", [None, 0, 1, "False"])
def test_merit_shop_never_treats_unknown_ownership_as_an_obtained_ship(flag):
    check_item = method("module/shop/shop_merit.py", "MeritShop_250814", "shop_check_custom_item")
    shop = SimpleNamespace(config=SimpleNamespace(MeritShop_BuyUnobtainedShip=False), _currency=20000)
    item = SimpleNamespace(semantic_shop_index=0, cost="Merit", price=20000)
    if flag is not None:
        item.is_unobtained_ship = flag
    assert check_item(shop, item) is False
    shop.config.MeritShop_BuyUnobtainedShip = True
    with pytest.raises(SemanticGateClosed, match="BuyUnobtainedShip.*ownership tag"):
        check_item(shop, item)
    item.is_unobtained_ship = False
    assert check_item(shop, item) is False
    item.is_unobtained_ship = True
    assert check_item(shop, item) is True
    shop._currency -= 1
    assert check_item(shop, item) is False
