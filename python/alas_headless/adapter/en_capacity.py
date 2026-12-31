"""EN inventory observations. All navigation stays on ALAS's native page graph."""
from __future__ import annotations

import re

from .en_restart import PACKAGE, require


LIMITS = {"ENHANCEMENT": 5, "RETIREMENT": 1, "STORAGE_DISASSEMBLE": 100}


def inherited_material_page(reader, state, ui):
    """Identify a settled material inventory for a fresh login, never for input."""
    if reader is None or ui is None:
        return None
    pid = reader.fingerprint.expected_pid
    if (not pid or reader.fingerprint.package != PACKAGE or state.generation != ui.generation
            or any(p.get('package') != PACKAGE or p.get('pid') != pid
                   for p in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or state.buttons_snapshot.get('truncated') is not False
            or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
            or ui.image_truncated or ui.skipped_count or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False or not reader.storage_material_visible()
            or reader._blocking_rules(state, 'storage/page/back')):
        return None
    top = 'OverlayCamera/Overlay/UIMain/'
    header = top + 'blur_panel/adapt/top/'
    selection = top + 'topItems/adapt/select_panel/'
    from ..oracle.en_tech_pack import recycled_cell
    backs, items, recycled = [], [], []
    for button in state.buttons:
        if not button.active_in_hierarchy:
            continue
        if button.path == header + 'back_btn' and button.actionable:
            backs.append(button)
        elif re.fullmatch(r'UICamera/Canvas/UIMain/StoreHouseUI\(Clone\)/(?:adapt/)?item_scrollview/item_grid/[0-9]+',
                          button.path):
            items.append(button)
        elif recycled_cell(reader, button):
            recycled.append(button)
        elif button.path in (selection + 'confirm_button', selection + 'cancel_button'):
            if button.raycast_top is not False:
                return None
        elif button.path not in (header + 'option', '__Pool__/MetaBtn(Clone)'):
            return None
    if (len(backs) != 1 or not items or len({b.path for b in items}) != len(items)
            or any(i.active_in_hierarchy and (i.truncated or i.path.startswith('OverlayCamera/Overlay/')
                   and not i.path.startswith((top + 'blur_panel/', top + 'topItems/adapt/bottom_back/', selection)))
                   for i in ui.images)):
        return None
    bar = reader.storage_scrollbar_state()
    if bar.generation != state.generation or not all(c.active_in_hierarchy for c in bar.controls):
        return None
    ids = [b.raw.get('instance_id') for b in backs + items + recycled]
    if any(type(v) is not int or not v for v in ids) or len(set(ids)) != len(ids):
        return None
    return (pid, state.scene_handle, ids[0], tuple(sorted((b.path, b.raw['instance_id']) for b in items)),
            bar.direction, bar.value, bar.size, bar.controls, tuple(sorted(b.raw['instance_id'] for b in recycled)))


def inventory_selection(reader, state, ui, item):
    """Bind the full material grid to one actionable cell, before its info opens."""
    from ..oracle.en_tech_pack import GRID, Inspection, TITLES, identity
    title = TITLES.get(item.display_label)
    button = item.button
    if (not title or item.icon_sprite != '30001' or item.background_sprite != 'bg1'
            or item.generation != state.generation or item.quantity <= 1
            or button not in state.buttons or not button.actionable or not button.path.endswith('/item_grid/' + item.slot)
            or not inherited_material_page(reader, state, ui)
            or reader._blocking_rules(state, 'storage/material/inspect/' + item.slot)):
        return None
    names = [t for t in ui.texts if t.active_in_hierarchy and t.path.startswith(GRID)
             and t.path.endswith('/bg/name') and t.text.strip() == item.display_label]
    if len(names) != 1 or names[0].path != button.path + '/bg/name':
        return None
    return Inspection(state.generation, reader.input_dispatch_count, identity(state, title, item.quantity, button))


def refresh_inspection(adapter, candidate):
    """Wait for the next frame of exactly the same slot, without repeating any input."""
    from ..oracle.errors import SemanticGateClosed
    original = candidate.inspection
    if not original or type(candidate.requested) is not int or candidate.requested <= 0:
        raise SemanticGateClosed('EN Tech Pack inspection is missing the remaining ALAS request')
    for attempt in range(6):
        if attempt:
            adapter.oracle._sleep(.14)
        reader = adapter._fresh_input_oracle()
        item = reader.storage_material_item(candidate.slot)
        latest = inventory_selection(reader, reader.read_state(), reader.read_ui_state(), item)
        if (not original.unchanged(latest) or item.quantity != candidate.quantity
                or item.display_label != candidate.display_label or item.icon_sprite != candidate.icon_sprite):
            raise SemanticGateClosed('EN Tech Pack inventory changed before inspection')
        if latest.generation > original.generation:
            return reader
    raise SemanticGateClosed('EN Tech Pack inventory did not advance before inspection')


def validate_recovery(source):
    general = source["General"]
    retire = general["OldRetire"]
    enhance = general["Enhance"]
    require(general["Retirement"]["RetireMode"] == "enhance"
            and general["OneClickRetire"]["KeepLimitBreak"] == "keep_limit_break"
            and retire["N"] is True and retire["R"] is True
            and retire["SR"] is False and retire["SSR"] is False
            and enhance["ShipToEnhance"] == "all" and enhance["Filter"] is None
            and enhance["CheckPerCategory"] == 5, "EN capacity recovery policy changed")


def filter_control(reader, *, cancel):
    """Only the ordinary Dock filter opener and the modal cancel control."""
    if cancel:
        state, ui = reader._retirement_records()
        path = "OverlayCamera/Overlay/UIMain/CustomIndexUI(Clone)/index_panel/layout/btns/cancel"
        sprites = ("btn_big_red",)
        tag = "gems-farming/dock/filter/cancel"
    else:
        state, ui = reader._enhancement_dock_records()
        path = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button"
        sprites = ("shaixuan_on", "shaixuan_off")
        tag = "enhancement/dock/filter/open"
    images = [i for i in ui.images if i.path == path and i.active_in_hierarchy and i.active_and_enabled]
    require(len(images) == 1 and images[0].sprite in sprites and images[0].raycast_target
            and not images[0].truncated and images[0].raycast_top is not False
            and images[0].bounds and not reader._blocking_rules(state, tag), "unverified dock filter link")
    return state, images[0], tag


def inspect_dock_filter(session):
    reader = session.open().oracle
    receipt = reader._click_exact_image(*filter_control(reader, cancel=False))
    state, ui = reader._retry_transition_read(
        lambda: _filter_page(reader, receipt.generation), attempts=20, interval_seconds=0.1)
    labels = {t.path.split("/container/")[-1]: t.text for t in ui.texts
              if "/CustomIndexUI(Clone)/index_panel/layout/container/indexsort_" in t.path
              and t.path.endswith("/Image") and t.active_in_hierarchy and t.active_and_enabled
              and not t.truncated}
    require(reader.cancel_gems_farming_dock_filter_if_visible() is not None, "dock filter did not close")
    return labels


def _filter_page(reader, generation):
    state, ui = reader._retirement_records()
    require(state.generation > generation and not ui.image_truncated and not ui.skipped_count
            and any(t.path.endswith("/indexsort_extraindex/bg/3/Image") for t in ui.texts),
            "dock filter did not appear")
    return state, ui


def dock_capacity(oracle):
    state, ui = oracle._enhancement_dock_records()
    path = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/capacity/Text"
    values = [t for t in ui.texts if t.path == path and t.active_in_hierarchy and t.active_and_enabled]
    require(len(values) == 1 and not values[0].truncated and re.fullmatch(r"[0-9]+/[0-9]+", values[0].text)
            and not ui.skipped_count and not ui.image_truncated and not ui.snapshot.get("text_truncated")
            and not oracle._blocking_rules(state, "dock/page/back"), "incomplete EN dock capacity")
    used, total = map(int, values[0].text.split("/"))
    require(total > 0, "invalid EN dock capacity")
    return dict(generation=ui.generation, used=used, total=total)


INSPECTION = ("DISASSEMBLE", "EQUIPMENT_FILTER", "EQUIPMENT_FILTER_CANCEL", "DISASSEMBLE_CANCEL")


def inspect_equipment_filter(session, profile, capacity):
    """Enter and cancel the existing ALAS controls. Never select any stack."""
    reader = session.open().oracle
    for index, control in enumerate(INSPECTION):
        receipt = reader.click_storage_equipment_control(control)
        expected = ("selection", "filter", "selection", "equipment")[index]

        def mounted():
            current, state, ui = profile.bridge.frame()
            mode = current.storage_equipment_mode()
            require(state.generation > receipt.generation and mode and mode[1] == expected,
                    "EN equipment probe transition unproven")
            if expected == "selection":
                require(current._storage_equipment_count(ui) == 0, "unexpected equipment selection")
            if expected == "equipment":
                require(current._storage_equipment_capacity(ui) == capacity, "EN equipment capacity changed")
            return state.generation

        reader._retry_transition_read(mounted, attempts=12, interval_seconds=0.2)


def recover_full_storage(storage, session, used, total):
    """Use one native common-equipment batch without the tech-box fallback."""
    require(total > 0 and used >= 0, "invalid equipment capacity")
    if used < total:
        return 0
    before = len(session.storage_equipment_disassembly_receipts())
    storage._storage_enter_disassemble()
    oracle = session.open().oracle
    require(oracle.storage_equipment_capacity() == (used, total)
            and oracle.storage_equipment_selected_count() == 0, "EN storage changed before recovery")
    storage.equipment_filter_set(rarity=1)
    # One whole stack can exceed the requested quantity. The typed input
    # port charges the actual count and checks quality and upgrade level.
    count = storage._storage_disassemble_equipment_execute_once(amount=1)
    receipts = session.storage_equipment_disassembly_receipts()[before:]
    require(not session.storage_equipment_disassembly_pending()
            and len(receipts) == int(count > 0)
            and oracle.storage_equipment_capacity() == (used - count, total)
            and oracle.storage_equipment_selected_count() == 0,
            "EN storage recovery did not settle")
    storage.equipment_filter_set()
    oracle.click_storage_equipment_control("DISASSEMBLE_CANCEL")
    storage._storage_enter_equipment(skip_first_screenshot=False)
    return int(count)


def storage_round_trip(app, profile, *, recover=False):
    """Read capacity on ALAS's normal equipment tab. Diagnostics never spend."""
    from module.ui.page import page_main, page_storage
    from module.storage.storage import StorageHandler
    from module.storage.assets import EQUIPMENT_ENTER
    from .task_lifecycle import semantic_task_scope

    session = app.device.semantic_adapter
    storage = StorageHandler(app.config, device=app.device)
    with semantic_task_scope(session, "storage_capacity" if recover else "storage_probe"):
        storage.ui_goto_storage()
        app.device.screenshot()
        oracle = session.open().oracle
        _, tabs = oracle._storage_page_snapshot()
        require(tabs is not None, "EN storage not mounted")
        if not tabs["weapon"].checked:
            app.device.click(EQUIPMENT_ENTER)
        for _ in range(16):
            app.device.sleep(0.25)
            app.device.screenshot()
            reader, state, ui = profile.bridge.frame()
            _, tabs = reader._storage_page_snapshot()
            if tabs and tabs["weapon"].checked:
                used, total = reader._storage_equipment_capacity(ui)
                labels = [t.text.strip() for t in ui.texts if t.path.endswith("/bottom_back/dispos/Image")
                          and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
                if not labels:
                    continue
                break
        else:
            raise RuntimeError("EN equipment tab not mounted")
        count = 0
        if recover:
            require(profile.capacity_recovery and labels == ["Disassemble"], "EN storage entry changed")
            count = recover_full_storage(storage, session, used, total)
        else:
            inspect_equipment_filter(session, profile, (used, total))
        app.device.screenshot()
        storage.ui_goto(page_main)
        home = profile.verify_home()
        require(home["frames"][0]["generation"] > state.generation, "storage return did not advance")
        return dict(generation=state.generation, used=used, total=total, home=home, entry=labels,
                    selection_cancelled=not recover, disassembled=count, remaining=used-count)
