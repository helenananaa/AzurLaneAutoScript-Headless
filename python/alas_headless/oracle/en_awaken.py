"""Review the translated Awakening quote without inferring prices or ship identity."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .contracts import AwakenCostState
from .en_inventory import EN
from .errors import SemanticGateClosed


ROOT = 'OverlayCamera/Overlay/UIMain/ShipCustomMsgBox(Clone)/frame/'
PANEL = ROOT + 'bg/item_panel/'
NOTICE = ("The resources below will be used to induce a Cognitive Awakening and increase this ship's Level Cap.\n"
          "Level Cap increase after Cognitive Awakening:")
NAME = '/blur_panel/adapt/name/nameRect/name_mask/Text'
LEVEL = '/ShipDetailView(Clone)/attrs/attrs/property/level_bg/'
GOLD = '/ResPanel(Clone)/frame/gold/gold_value'


@dataclass(frozen=True)
class Quote:
    pid: int
    scene: int
    ship: str
    level: int
    cap: int
    controls: tuple[int, int]
    resources: tuple[tuple[str, int, int], ...]

    def cost(self, ship_id, ship_name, generation):
        if self.ship != ship_name:
            raise SemanticGateClosed('awaken quote no longer belongs to the selected ship')
        rows = {sprite: (available, required) for sprite, available, required in self.resources}
        return AwakenCostState(generation, ship_id, ship_name, self.level, self.cap,
                               *rows['gold'], *rows['15008'], *rows.get('15012', (None, None)))


def text_value(ui, suffix):
    found = [t for t in ui.texts if t.active_in_hierarchy and t.path.endswith(suffix)]
    if (len(found) != 1 or not found[0].active_and_enabled or found[0].truncated
            or not found[0].bounds or not found[0].text.strip()):
        raise SemanticGateClosed('incomplete awakening text: ' + suffix)
    return found[0].text.strip()


def complete_pair(state, ui):
    return (ui is not None and state.generation == ui.generation
            and state.snapshot['package'] == ui.snapshot.get('package') == EN
            and state.snapshot['pid'] == ui.snapshot.get('pid')
            and not ui.skipped_count and not ui.image_truncated
            and ui.snapshot.get('text_truncated') is False and ui.snapshot.get('toggle_truncated') is False)


def inherited_entry(reader, state, ui):
    """An idle max-level detail can be left via relogin. Never open its quote."""
    if (reader is None or reader.fingerprint.package != EN or not complete_pair(state, ui)
            or not re.fullmatch(r'[0-9]+/Max', text_value(ui, LEVEL + 'exp_info'))):
        return None
    level = text_value(ui, LEVEL + 'level_label/Text')
    entry = reader._awaken_entry(state, ui)
    if (not entry or not entry[0][2] or level not in {'100', '105', '110', '115', '120'}):
        return None
    return text_value(ui, NAME), level, entry[0]


def quote(reader, state, ui):
    """All resource rows and both choices must belong to this one live ship detail frame."""
    if reader is None or reader.fingerprint.package != EN or not complete_pair(state, ui):
        raise SemanticGateClosed('incomplete EN awakening frame')
    if (text_value(ui, ROOT + 'top/title_list/infomation/title') != 'Awakening'
            or text_value(ui, PANEL + 'content') != NOTICE):
        raise SemanticGateClosed('unexpected EN awakening question')
    name = text_value(ui, NAME)
    match = re.fullmatch(r'(100|105|110|115|120)->(105|110|115|120|125)', text_value(ui, PANEL + 'content_num'))
    if not match or text_value(ui, LEVEL + 'level_label/Text') != match[1] or int(match[2]) != int(match[1]) + 5:
        raise SemanticGateClosed('EN awakening level or new level cap is inconsistent')
    if not re.fullmatch(r'[0-9]+/Max', text_value(ui, LEVEL + 'exp_info')):
        raise SemanticGateClosed('EN awakening requires the original maxed detail')
    ids = []
    choices = [b for b in state.buttons if b.active_in_hierarchy and b.path.startswith(ROOT + 'btns/')]
    for button, label in (('confirm_btn', 'Confirm'), ('cancel_btn', 'Cancel')):
        path = ROOT + 'btns/' + button
        found = [b for b in choices if b.path == path and b.name == button]
        if (len(choices) != 2 or len(found) != 1 or not found[0].active_and_enabled
                or not found[0].interactable or found[0].raycast_top is False
                or not found[0].bounds or not found[0].point or not found[0].bounds.contains(found[0].point)
                or not 0 <= found[0].point.x < reader.fingerprint.width
                or not 0 <= found[0].point.y < reader.fingerprint.height
                or text_value(ui, path + '/Image') != label):
            raise SemanticGateClosed('EN awakening controls are not unique and enabled')
        ids.append(found[0].raw.get('instance_id'))
    if (not all(type(i) is int and i for i in ids) or ids[0] == ids[1]
            or reader._blocking_rules(state, 'awaken/confirm/commit')
            or any('/Msgbox(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons)):
        raise SemanticGateClosed('EN awakening modal is covered or ambiguous')
    items = PANEL + 'items/'
    icons = [i for i in ui.images if i.path.startswith(items) and i.path.endswith('/icon_bg/icon')
             and i.active_in_hierarchy]
    counts = [t for t in ui.texts if t.path.startswith(items) and t.path.endswith('/icon_bg/count')
              and t.active_in_hierarchy]
    expected = {'gold', '15008'} if match[1] != '120' else {'gold', '15008', '15012'}
    if (len(icons) != len(expected) or len(counts) != len(icons) or {i.sprite for i in icons} != expected
            or any(not v.bounds or v.truncated or not v.active_and_enabled for v in [*icons, *counts])):
        raise SemanticGateClosed('EN awakening resource list is incomplete')
    costs = []
    for icon in icons:
        aligned = [t for t in counts if t.path == icon.path[:-4] + 'count'
                   and icon.bounds.left <= (t.bounds.left + t.bounds.right) / 2 <= icon.bounds.right]
        if len(aligned) != 1:
            raise SemanticGateClosed('EN awakening cost is ambiguous')
        counts.remove(aligned[0])
        amount = re.fullmatch(r'<color=#[0-9A-Fa-f]{8}>([0-9]+)</color>/([1-9][0-9]*)', aligned[0].text)
        if not amount or (icon.sprite == 'gold' and text_value(ui, GOLD) != amount[1]):
            raise SemanticGateClosed('EN awakening balances or price are inconsistent')
        costs.append((icon.sprite, int(amount[1]), int(amount[2])))
    return Quote(state.snapshot['pid'], state.scene_handle, name, int(match[1]), int(match[2]),
                 tuple(ids), tuple(sorted(costs)))


RESULT = 'OverlayCamera/Overlay/UIMain/AwakenCompleteWindows(Clone)'


def completion_text(text, cap):
    return text == ("Cognitive Awakening Complete\nThis ship's Level Cap has increased to Level "
                    f"<color=#92fc63FF>{cap}</color>")


def completion(reader, state, ui, *, cost=None):
    """Prove the new cap on the same detail before dismissing the result once."""
    if reader is None or reader.fingerprint.package != EN or not complete_pair(state, ui):
        return None
    owners = [b for b in state.buttons if b.active_in_hierarchy and b.path == RESULT]
    if (len(owners) != 1 or any(b.active_in_hierarchy and (
            b.path.startswith(ROOT) or '/Msgbox(Clone)' in b.path) for b in state.buttons)):
        return None
    target = owners[0]
    instance = target.raw.get('instance_id')
    if (target.name != 'AwakenCompleteWindows(Clone)' or not target.active_and_enabled
            or not target.interactable or target.raycast_top is False or not target.bounds
            or not target.point or not target.bounds.contains(target.point)
            or type(instance) is not int or not instance
            or not 0 <= target.point.x < reader.fingerprint.width
            or not 0 <= target.point.y < reader.fingerprint.height
            or reader._blocking_rules(state, 'awaken/completion/close')):
        return None
    try:
        desc = text_value(ui, RESULT + '/window/desc')
        ship = text_value(ui, NAME)
        level = text_value(ui, LEVEL + 'level_label/Text')
        exp = text_value(ui, LEVEL + 'exp_info')
        gold = text_value(ui, GOLD)
    except SemanticGateClosed:
        return None
    cap = next((n for n in (105, 110, 115, 120, 125) if completion_text(desc, n)), None)
    if (not cap or not re.fullmatch('[0-9]{3}', level) or not cap - 5 <= int(level) <= cap
            or not re.fullmatch(r'[0-9]+/(?:Max|[1-9][0-9]*)', exp)
            or (int(level) == cap - 5 and exp.endswith('/Max')) or not re.fullmatch('[0-9]+', gold)):
        return None
    if cost is not None and (ship != cost.ship_name or cap != cost.target_level
                             or int(gold) != cost.coins_available - cost.coins_required):
        return None
    key = (state.snapshot['pid'], state.scene_handle, instance, target.bounds, target.point,
           ship, int(level), cap, exp, int(gold))
    return key, target
