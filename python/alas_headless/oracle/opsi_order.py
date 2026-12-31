"""Operation Siren command costs from the complete EN Button and Text projections."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .contracts import ButtonState
from .en_inventory import EN
from .errors import SemanticGateClosed
from .opsi_zones import en_zone_row

OVERLAY = 'OverlayCamera/Overlay/UIMain/'
LEVEL = 'LevelCamera/Canvas/LevelOrigin/'
BOX = OVERLAY + 'Msgbox/window/'
PANEL = 'SVOrderPanel(Clone)/adapt/'
WORLD = 'top/adapt/top_stage/'
STAMINA = WORLD + 'resources/WorldResPanel(Clone)/res/stamina/value'
_COST = r'<color=#92FC63FF>(0|[1-9][0-9]{0,2})</color>'
_PROMPTS = {
    'scan': re.compile(r'Spent ' + _COST + r' AP to request reconnaissance\?'),
    'submarine': re.compile(r'Spend ' + _COST + r' AP to call in submarine support\?'),
}
_NOTICE = ('*The shorter the time since this command was last used,\n'
           'the greater the AP cost will be.')


def _require(ok, message):
    if not ok:
        raise SemanticGateClosed('EN Operation Siren order: ' + message)


def _label(ui, path, owner=None):
    found = [t for t in ui.texts if t.active_in_hierarchy and t.path == path]
    _require(len(found) == 1 and found[0].active_and_enabled and not found[0].truncated
             and found[0].bounds is not None, 'missing or ambiguous label')
    if owner is not None:
        _require(found[0].bounds.contains(owner.point), 'label does not belong to the command button')
    return found[0].text.strip()


def _number(ui, path):
    value = _label(ui, path)
    _require(re.fullmatch(r'0|[1-9][0-9]{0,3}', value), 'unrecognized AP amount')
    return int(value)


def _identity(button):
    key = button.raw.get('instance_id')
    _require(type(key) is int and key != 0 and button.active_in_hierarchy and button.bounds,
             'missing control identity')
    return key


def _slot(kind):
    _require(kind in _PROMPTS, 'unsupported command')
    return PANEL + 'order_list/' + ('fov' if kind == 'scan' else 'submarine') + '/type_enable'


def _paired(reader, state, ui):
    stamp = state.snapshot.get('snapshot_monotonic_ns')
    _require(reader.fingerprint.package == EN and state.snapshot.get('package') == EN
             and reader.fingerprint.expected_pid and state.snapshot.get('pid') == reader.fingerprint.expected_pid
             and state.generation == ui.generation and not ui.skipped_count
             and type(stamp) is int and stamp > 0 and stamp == ui.snapshot.get('snapshot_monotonic_ns')
             and state.buttons_snapshot.get('truncated') is False
             and ui.snapshot.get('text_truncated') is False and ui.snapshot.get('error_count') == 0,
             'incomplete command projection')
    return stamp


@dataclass(frozen=True)
class OrderSource:
    pid: int
    scene: int
    kind: str
    order_id: int
    back_id: int
    listed_cost: int


def order_source(reader, state, ui, kind, *, covered=False):
    _paired(reader, state, ui)
    order = reader._unique(state, 'os/order/' + kind)
    back = reader._unique(state, 'os/order/back')
    root = LEVEL if covered else OVERLAY
    _require(order.path == root + _slot(kind) and back.path == root + PANEL + 'back',
             'command owner changed')
    return OrderSource(state.snapshot['pid'], state.scene_handle, kind, _identity(order), _identity(back),
                       _number(ui, order.path + '/cost/Text'))


@dataclass(frozen=True)
class EnOrderPrompt:
    generation: int
    stamp: int
    source: OrderSource
    zone: str
    available: int
    map_ap: int
    cost: int
    confirm: ButtonState
    cancel: ButtonState

    def follows(self, prior):
        return (self.generation > prior.generation and self.stamp > prior.stamp
                and self.source == prior.source and self.zone == prior.zone
                and self.available == prior.available and self.map_ap == prior.map_ap and self.cost == prior.cost
                and all(_identity(a) == _identity(b) and a.bounds == b.bounds and a.point == b.point
                        for a, b in ((self.confirm, prior.confirm), (self.cancel, prior.cancel))))


def en_order_prompt(reader, state, ui, kind=None, *, inherited=False):
    """Only the order-specific overlay. Never infer a command from its AP cost."""
    stamp = _paired(reader, state, ui)
    message = _label(ui, BOX + 'msg_panel/base/content')
    matches = [(key, m) for key, pattern in _PROMPTS.items() if (m := pattern.fullmatch(message))]
    _require(len(matches) == 1 and (kind is None or matches[0][0] == kind), 'unrecognized command')
    kind, match = matches[0]
    source = order_source(reader, state, ui, kind, covered=True)
    available = _number(ui, BOX + 'top/bg/stamina/Text')
    # The dialog freezes its opening balance while the map regenerates
    # AP. A higher map reading can identify an orphan for restart only.
    map_ap = _number(ui, LEVEL + STAMINA)
    cost = int(match[1])
    zone = _label(ui, LEVEL + WORLD + 'title/name')
    en_zone_row(zone)
    _require(_label(ui, BOX + 'top/bg/infomation/title') == 'Info'
             and _label(ui, BOX + 'msg_panel/base/other') == _NOTICE
             and _label(ui, BOX + 'top/bg/stamina/name') == 'AP'
             and (available == map_ap or inherited and available < map_ap <= 200)
             and cost <= source.listed_cost <= 999 and cost <= available, 'AP or command details changed')
    controls = []
    for key in ('confirm', 'cancel'):
        button = reader._unique(state, 'os/order/' + key)
        point = button.point
        path = BOX + 'button_container/btn_' + key
        _require(button.path == path and _identity(button) and button.interactable and button.active_and_enabled
                 and point and button.bounds.contains(point) and button.raycast_top is not False
                 and 0 <= round(point.x) < reader.fingerprint.width and 0 <= round(point.y) < reader.fingerprint.height
                 and _label(ui, path + '/pic', button) == key.title() and not reader._blocking_rules(state, 'os/order/' + key),
                 'ambiguous or blocked command button')
        controls.append(button)
    confirm, cancel = controls
    # The world map can exceed the Image array. This proof uses only the
    # complete Button and Text families, including all active overlay controls.
    permitted = {BOX[:-1], OVERLAY + 'Msgbox', OVERLAY + 'Msgbox/bg', BOX + 'top/btnBack',
                 BOX + 'msg_panel/base/content', BOX + 'msg_panel/base/other', confirm.path, cancel.path}
    _require(_identity(confirm) != _identity(cancel)
             and not confirm.bounds.contains(cancel.point) and not cancel.bounds.contains(confirm.point)
             and all(b.path in permitted or (b.path.startswith((LEVEL + PANEL, LEVEL + 'top/adapt/'))
                                                  and b.raycast_top is not True)
                     for b in state.buttons if b.active_in_hierarchy)
             and sum(t.active_in_hierarchy and t.path.startswith(BOX) for t in ui.texts) == 7,
             'unexpected overlay')
    return EnOrderPrompt(state.generation, stamp, source, zone, available, map_ap, cost, confirm, cancel)


def inherited_idle_map(reader, state, ui):
    """Classify a stopped EN map from its complete header, without authorizing map input."""
    stamp = _paired(reader, state, ui)
    root = OVERLAY + 'top/adapt/'
    active = [b for b in state.buttons if b.active_in_hierarchy]
    _require(all(b.path.startswith(root) for b in active)
             and not reader._blocking_rules(state, 'os/map/globe')
             and reader.operation_siren_local_map_visible(), 'map has other owners')
    choices = ('right_stage/btn_list/auto_fight/', 'right_stage/btn_list/auto_switch/')
    for prefix in choices:
        _require([b.path for b in active if b.path.startswith(root + prefix)] == [root + prefix + 'off'],
                 'map is not idle')
    anchors = []
    for path in ('top_stage/back_button', 'left_stage/other/fleet_bar', 'right_stage/compass_panel/btn_order',
                 'top_stage/resources/WorldResPanel(Clone)/res/stamina', *(key + 'off' for key in choices)):
        controls = [b for b in active if b.path == root + path]
        _require(len(controls) == 1 and controls[0].active_and_enabled and controls[0].interactable
                 and controls[0].raycast_top is not False, 'missing idle-map control')
        anchors.append(_identity(controls[0]))
    _require(len(set(anchors)) == len(anchors), 'ambiguous map identity')
    header = reader._operation_siren_state_once()
    _require(header.zone_name == _label(ui, OVERLAY + WORLD + 'title/name'), 'current zone changed')
    en_zone_row(header.zone_name)
    return stamp, (state.snapshot['pid'], state.scene_handle, header, tuple(anchors))
