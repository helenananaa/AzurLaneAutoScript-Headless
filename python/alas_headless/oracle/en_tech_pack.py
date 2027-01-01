"""Read a complete, unsubmitted T1 Tech Pack item page. No input is sent."""
from dataclasses import dataclass
import re

from .contracts import ButtonState, ImageState
from .en_inventory import EN, RETIRE
from .en_items import shop_item_name


ROOT = 'OverlayCamera/Overlay/UIMain/ItemInfoUI(Clone)/'
GRID = 'UICamera/Canvas/UIMain/StoreHouseUI(Clone)/'
ORIGIN = 'UICamera/Canvas/UIOrigin/'
TITLES = {
    'T1 Eagle T..': 'T1 Eagle Tech Pack',
    'T1 Royal T..': 'T1 Royal Tech Pack',
    'T1 Sakura ..': 'T1 Sakura Tech Pack',
    'T1 Iron Bl..': 'T1 Iron Blood Tech Pack',
}


@dataclass(frozen=True)
class Inspection:
    generation: int
    dispatches: int
    origin: tuple

    def unchanged(self, newer):
        return (isinstance(newer, Inspection) and self.generation <= newer.generation
                and self.dispatches == newer.dispatches and self.origin == newer.origin)


def identity(state, name, quantity, source):
    return (state.snapshot['pid'], state.scene_handle, name, quantity, source.path,
            source.raw.get('instance_id'))


@dataclass(frozen=True)
class Information:
    name: str
    quantity: int
    source: ButtonState
    use: ButtonState
    back: ButtonState

    def key(self, state):
        return identity(state, self.name, self.quantity, self.source) + (
            self.use.raw['instance_id'], self.back.raw['instance_id'])


def _one(values, path):
    matches = [v for v in values if v.path == path and v.active_in_hierarchy]
    if (len(matches) == 1 and matches[0].active_and_enabled and matches[0].bounds
            and not getattr(matches[0], 'truncated', False)):
        return matches[0]
    return None


def _text(ui, path):
    entry = _one(ui.texts, path)
    return entry.text.strip() if entry is not None else ''


def _sprite(ui, path):
    entry = _one(ui.images, path)
    return entry.sprite if entry is not None else ''


def _material_overlay(reader, state, ui):
    pid = reader.fingerprint.expected_pid
    if (not pid or reader.fingerprint.package != EN or state.generation != ui.generation
            or any(p.get('pid') != pid or p.get('package') != EN
                   for p in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or state.buttons_snapshot.get('truncated') is not False
            or any(p.get('error_count') != 0 for p in (state.buttons_snapshot, ui.snapshot))
            or ui.image_truncated or ui.skipped_count or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False):
        return False
    tabs = ORIGIN + 'topItems/adapt/bottom_back/types/'
    selected = [v for v in ui.toggles if v.active_in_hierarchy and v.path.startswith(tabs) and v.checked]
    if len(selected) != 1 or selected[0].path != tabs + 'material' or not selected[0].active_and_enabled:
        return False
    for entries in (ui.images, ui.texts, ui.toggles):
        if any(v.active_in_hierarchy and v.path.startswith('OverlayCamera/Overlay/')
               and not v.path.startswith(ROOT) and v.path != 'OverlayCamera/Overlay/UIOverlay/FpsPanel'
               for v in entries):
            return False
    return True


def recycled_cell(reader, button):
    """A recycled grid cell is off screen, without a raycast. Never select it."""
    box = button.bounds
    return (button.name == '-1' and button.raycast_top is None and box is not None
            and button.path.startswith(GRID)
            and re.fullmatch(r'(?:adapt/)?item_scrollview/item_grid/-1', button.path[len(GRID):]) is not None
            and (box.right <= 0 or box.bottom <= 0 or box.left >= reader.fingerprint.width
                 or box.top >= reader.fingerprint.height))


def _source(reader, state, ui, title, quantity):
    names = [v for v in ui.texts if v.active_in_hierarchy and v.path.startswith(GRID)
             and v.path.endswith('/bg/name') and TITLES.get(v.text.strip()) == title]
    if len(names) != 1:
        return None
    matches = []
    for b in state.buttons:
        if not b.active_in_hierarchy or not b.path.startswith(GRID):
            continue
        # Recycled cells share the reserved -1 name. They may still have
        # labels but must never supply the selected slot or accept input.
        if recycled_cell(reader, b):
            continue
        if not re.fullmatch(r'(?:adapt/)?item_scrollview/item_grid/[0-9]+', b.path[len(GRID):]):
            return None
        base = b.path + '/bg/'
        if TITLES.get(_text(ui, base + 'name')) != title:
            continue
        if (not b.active_and_enabled or b.actionable or b.name != b.path.rsplit('/', 1)[-1]
                or _text(ui, base + 'icon_bg/count') != str(quantity)
                or _sprite(ui, base + 'icon_bg/icon') != '30001' or _sprite(ui, base + 'icon_bg') != 'bg1'):
            return None
        matches.append(b)
    return matches[0] if len(matches) == 1 else None


def _controls(state, paths, passive):
    buttons = tuple(_one(state.buttons, ROOT + path) for path in paths)
    if any(not b or not b.actionable for b in buttons):
        return None
    for b in state.buttons:
        if not b.active_in_hierarchy or b in buttons:
            continue
        if b.actionable or (not b.path.startswith((GRID, ORIGIN + 'topItems/', ORIGIN + 'blur_panel/'))
                            and b.path not in (ROOT + 'bg', ROOT + passive)):
            return None
    return buttons


def _pack_name(ui, item):
    title = _text(ui, item + 'display_panel/name_container/name/Text')
    icon = _sprite(ui, item + 'left/IconTpl/icon_bg/icon')
    description = _text(ui, item + 'display_panel/desc/Text')
    if (title not in TITLES.values() or shop_item_name(title, icon) != 'BoxT1'
            or _text(ui, item + 'left/own/label') != 'Owned:'):
        return None
    nation = title.removeprefix('T1 ').removesuffix(' Tech Pack')
    plain = re.sub(r'</?color(?:=#[A-Fa-f0-9]{6,8})?>', '', description)
    if plain.splitlines() != [f'Contains 1 piece of Common {nation} faction gear:', 'Contains Common gear',
                              f'May combine 5 to craft 1 T2 {nation} Tech Pack']:
        return None
    return title


def _valid_controls(source, controls):
    ids = [b.raw.get('instance_id') for b in (source, *controls)]
    return all(type(i) is int and i for i in ids) and len(set(ids)) == len(ids)


def information(reader, state, ui):
    if not _material_overlay(reader, state, ui) or reader._blocking_rules(state, 'storage/box/detail'):
        return None
    controls = _controls(state, ('window/actions/use_one_button', 'window/top/btnBack'),
                         'window/actions/compose_button')
    if not controls:
        return None
    item = ROOT + 'window/item/'
    title = _pack_name(ui, item)
    own = _text(ui, item + 'left/own/Text')
    if (not title or not re.fullmatch(r'[1-9][0-9]*', own)
            or _text(ui, ROOT + 'window/actions/use_one_button/pic') != 'Use'
            or _text(ui, ROOT + 'window/actions/compose_button/pic') != 'Compose'
            or _text(ui, ROOT + 'window/top/bg/infomation/title') != 'Info'):
        return None
    source = _source(reader, state, ui, title, int(own))
    if source is None or not _valid_controls(source, controls):
        return None
    return Information(title, int(own), source, *controls)


@dataclass(frozen=True)
class Quantity:
    name: str
    quantity: int
    remaining: int
    source: ButtonState
    confirm: ButtonState
    cancel: ButtonState
    minus: ImageState
    plus: ImageState

    def key(self, state):
        return identity(state, self.name, self.quantity + self.remaining, self.source) + (
            self.confirm.raw['instance_id'], self.cancel.raw['instance_id'],
            self.minus.bounds, self.plus.bounds, self.quantity)


def quantity(reader, state, ui):
    """Read the *preview*, requiring both the unchanged stock and the exact selected amount."""
    if not _material_overlay(reader, state, ui) or reader._blocking_rules(state, 'storage/box/amount'):
        return None
    controls = _controls(state, ('operate/actions/confirm_button', 'operate/actions/cancel_button'),
                         'operate/count/max')
    if not controls:
        return None
    root = ROOT + 'operate/'
    item = root + 'item/'
    title = _pack_name(ui, item)
    selected = _text(ui, root + 'count/number_panel/InputField/Text')
    remaining = _text(ui, item + 'left/own/Text')
    got = root + 'got/panel_bg/list/item/IconTpl/'
    if (not title or not re.fullmatch(r'[1-9][0-9]*', selected)
            or not re.fullmatch(r'0|[1-9][0-9]*', remaining)
            or _text(ui, root + 'count/image_text') != 'Amount used:'
            or _text(ui, root + 'actions/confirm_button/label') != 'Confirm'
            or _text(ui, root + 'actions/cancel_button/label') != 'Cancel'
            or _text(ui, root + 'got/top_bar/got_text') != 'Will get:'
            or _text(ui, got + 'name') != 'Random Gear'
            or _text(ui, got + 'icon_bg/count') != selected
            or _sprite(ui, got + 'icon_bg') != 'bg1' or _sprite(ui, got + 'icon_bg/icon') != '53996'
            or _text(ui, item + 'top_bar/imformation/title') != 'Info'):
        return None
    minus = _one(ui.images, root + 'count/number_panel/left')
    plus = _one(ui.images, root + 'count/number_panel/right')
    if (not minus or not plus or minus.sprite != 'mius' or plus.sprite != 'add'
            or not minus.raycast_target or not plus.raycast_target
            or minus.raycast_top is not True or plus.raycast_top is not True
            or minus.bounds.right > plus.bounds.left):
        return None
    stock = int(selected) + int(remaining)
    source = _source(reader, state, ui, title, stock)
    if stock <= 1 or source is None or not _valid_controls(source, controls):
        return None
    return Quantity(title, int(selected), int(remaining), source, *controls, minus, plus)


def inherited(reader, state, ui):
    if reader is None or ui is None:
        return None
    info = information(reader, state, ui)
    if info:
        return 'storage-tech-pack-info', info.key(state)
    amount = quantity(reader, state, ui)
    if amount:
        return 'storage-tech-pack-amount', amount.key(state)
    return None


EQUIPMENT_ROOT = 'OverlayCamera/Overlay/UIMain/ResolveEquipmentUI(Clone)/'


def _gear_owner(reader, state, ui):
    pid = reader.fingerprint.expected_pid
    return bool(pid and reader.fingerprint.package == EN and state.generation == ui.generation
                and all(v.get('pid') == pid and v.get('package') == EN
                        for v in (state.snapshot, state.buttons_snapshot, ui.snapshot))
                and state.buttons_snapshot.get('truncated') is False
                and state.buttons_snapshot.get('error_count') == ui.snapshot.get('error_count') == 0
                and not ui.skipped_count and not ui.image_truncated
                and ui.snapshot.get('text_truncated') is False and ui.snapshot.get('toggle_truncated') is False
                and not any(b.actionable and not b.path.startswith(EQUIPMENT_ROOT) for b in state.buttons)
                and not any(v.active_in_hierarchy and v.path.startswith('OverlayCamera/Overlay/')
                            and v.path != EQUIPMENT_ROOT.rstrip('/') and not v.path.startswith(EQUIPMENT_ROOT)
                            and v.path != 'OverlayCamera/Overlay/UIOverlay/FpsPanel'
                            for group in (ui.texts, ui.images, ui.toggles) for v in group))


def progress_points_toast(ui):
    """A passive battle pass notification, never authority to click through it."""
    root = 'OverlayCamera/Overlay/UIOverlay/ToastUI(Clone)/container/crusing_pt_tpl(Clone)/'
    return bool(_text(ui, root + 'info/name') == 'Progress Pts'
                and re.fullmatch(r'\+[1-9][0-9]*', _text(ui, root + 'info/pt'))
                and _sprite(ui, root + 'PointIcon') == 'battlepass_pt'
                and _sprite(ui, root + 'BG') == 'bg')


def selected_gear(reader, equipment, *, records=None):
    """Prove the selected quantity of every Common stack, including duplicates."""
    state, ui = records if records is not None else (reader.read_state(), reader.read_ui_state())
    root = EQUIPMENT_ROOT + 'main/'
    if (not _gear_owner(reader, state, ui) or state.generation != equipment.generation
            or _text(ui, root + 'title/Text') != RETIRE['请选择需要拆解的装备，未选的装备将放入仓库']
            or _text(ui, root + 'ok_btn/Image') != 'Confirm' or _text(ui, root + 'cancel_btn/Image') != 'Cancel'
            or _text(ui, root + 'options/ALL/Label') != 'All'
            or reader._blocking_rules(state, 'storage/box/equipment/confirm-selection')):
        return False
    for slot, count in equipment.item_quantities:
        row = root + 'frame/view/content/' + str(slot) + '/frame/bg/'
        if (_text(ui, row + 'selected/reduce/Text') != str(count)
                or _sprite(ui, row + 'icon_bg') != 'bg1'
                or not re.fullmatch(r'[1-9][0-9]*', _sprite(ui, row + 'icon_bg/icon'))):
            return False
    return True


def inherited_gear(reader, state, ui):
    """Identify a stable selection for re-login only. Never carry it into a new task."""
    if reader is None or ui is None or not _gear_owner(reader, state, ui):
        return None
    if not any(b.active_in_hierarchy and b.path.startswith(GRID) for b in state.buttons):
        return None
    controls = tuple(_one(state.buttons, EQUIPMENT_ROOT + 'main/' + name)
                     for name in ('ok_btn', 'cancel_btn'))
    if (not all(b and b.actionable for b in controls)
            or not _valid_controls(controls[0], controls[1:])
            or any(b.active_in_hierarchy and b.path.startswith(EQUIPMENT_ROOT + 'destroy_confirm/')
                   for b in state.buttons)):
        return None
    equipment = reader._retirement_equipment_state((state, ui))
    if (not equipment.all_checked
            or equipment.selected_slots != tuple(slot for slot, _ in equipment.item_quantities)
            or not selected_gear(reader, equipment, records=(state, ui))):
        return None
    root = EQUIPMENT_ROOT + 'main/frame/view/content/'
    items = tuple((slot, count, _sprite(ui, root + str(slot) + '/frame/bg/icon_bg/icon'))
                  for slot, count in equipment.item_quantities)
    return (state.snapshot['pid'], state.scene_handle, *(b.raw['instance_id'] for b in controls), items)


def gear_confirmation(reader, state, ui):
    """Reuse the dock's localized disassembly dialog and require its coin preview."""
    root = EQUIPMENT_ROOT + 'destroy_confirm/'
    item = root + 'got/scrollview/list/item(Clone)/'
    return bool(_gear_owner(reader, state, ui)
                and _text(ui, root + 'got/title') == 'Will get:'
                and _text(ui, root + 'actions/destroy_button/Image') == 'Confirm'
                and _text(ui, root + 'actions/cancel_button/Image') == 'Cancel'
                and _text(ui, item + 'name') == 'Coins' and _sprite(ui, item + 'icon_bg/icon') == 'gold'
                and re.fullmatch(r'[1-9][0-9]*', _text(ui, item + 'icon_bg/count')))
