"""Recognize a field merchant for native ALAS navigation only. No purchasing port."""
from __future__ import annotations

import re
from typing import NamedTuple

from .opsi_map import OperationSirenMapAttachment, reviewed_akashi_merchant

PANEL = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/'
ITEM = PANEL + 'shop/frame/scrollview/view/item_tpl'
HUD = 'LevelCamera/Canvas/LevelOrigin/top/adapt/'
_MODEL = re.compile(r'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/'
                    r'cell_(\d+)_(\d+)/attachments/event_(190[1245])/char/shadow')


class FieldMerchant(NamedTuple):
    pid: int
    scene: int
    title: str
    fleet: tuple[int, ...]
    event: tuple[int, ...]
    back: int
    items: tuple[int, ...]


def shop_covers_map(state):
    """The reparented top bar remains visible under an unrelated input owner."""
    return (any(b.active_in_hierarchy and b.path.startswith(ITEM) for b in state.buttons)
            and any(b.active_in_hierarchy and b.path == HUD + 'top_stage/back_button'
                    for b in state.buttons))


def field_merchant_key(reader, state, ui):
    """Prove a merchant on a safe map separately from port shops and special-zone loot."""
    pid = reader.fingerprint.expected_pid
    if (not pid or state.generation != ui.generation or not shop_covers_map(state)
            or state.buttons_snapshot.get('truncated') is not False or state.buttons_snapshot.get('error_count') != 0
            or ui.skipped_count or ui.image_truncated or ui.snapshot.get('error_count') != 0
            or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False
            or any(d.get('pid') != pid or d.get('package') != reader.fingerprint.package
                   for d in (state.snapshot, state.buttons_snapshot, ui.snapshot))):
        return None
    active = [b for b in state.buttons if b.active_in_hierarchy and not b.path.startswith(HUD)]
    items = [b for b in active if b.path in (ITEM, ITEM + '(Clone)')]
    backs = [b for b in active if b.path == PANEL+'top/title/back_button']
    allowed = {PANEL + 'top/title/option'} | {
        PANEL + 'top/title/resources/WorldResPanel(Clone)/res/' + name
        for name in ('Whuobi', 'stamina', 'boss_progress')}
    if (len(backs) != 1 or not items or any(b not in items + backs and b.path not in allowed for b in active)
            or any(not b.active_and_enabled for b in items)
            or not reader.operation_siren_local_map_visible() or not reader.enabled('os/shop/back')
            or reader._blocking_rules(state, 'os/shop/back')):
        return None
    ids = [b.raw.get('instance_id') for b in backs + items]
    if any(type(v) is not int or v == 0 for v in ids) or len(set(ids)) != len(ids):
        return None
    model = reader._operation_siren_selected_fleet_model(ui)
    if not model or model.get('moving_known') is not True or model.get('moving') is not False:
        return None
    title = reader.operation_siren_state().zone_name
    suffix = {'com.bilibili.azurlane': '-安全海域', 'com.YoStarEN.AzurLane': ' - Safe Zone'}
    labels = [v for v in ui.texts if v.active_in_hierarchy and v.path == HUD + 'top_stage/title/name']
    if (len(labels) != 1 or labels[0].truncated or not labels[0].active_and_enabled
            or reader.fingerprint.package not in suffix or not title.endswith(suffix[reader.fingerprint.package])
            or labels[0].text.strip() != title):
        return None
    found = []
    for image in ui.images:
        if not image.active_in_hierarchy:
            continue
        if (image.truncated or image.path.startswith('OverlayCamera/Overlay/') and not image.path.startswith(PANEL)):
            return None
        match = _MODEL.fullmatch(image.path)
        if match and image.active_and_enabled:
            row, col, code = map(int, match.groups())
            if abs(row - model['row']) + abs(col - model['column']) != 1:
                continue
            path = image.path.removesuffix('/char/shadow')
            sprites = tuple((i.path, i.sprite) for i in ui.images
                            if i.active_in_hierarchy and i.path.startswith(path + '/'))
            marker = OperationSirenMapAttachment(row+1, col+1, 'event', code, path, sprites)
            if reviewed_akashi_merchant(marker):
                found.append((row, col, code))
    if len(found) != 1:
        return None
    fleet = (model['map_id'], model['fleet_index'], model['fleet_id'], model['row'], model['column'])
    return FieldMerchant(pid, state.scene_handle, title, fleet, found[0], ids[0], tuple(sorted(ids[1:])))
