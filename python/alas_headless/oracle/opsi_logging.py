"""Observe a completed CN logging tower. No authority to click the reward or submit energy."""
import re

from .opsi_map import logging_tower_model


BUFF = 'OverlayCamera/Overlay/UIMain/SVGlobalBuff(Clone)'
GRID = 'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/'


def logging_tower_result(reader, state, ui):
    """Bind the displayed increase to the completed tower under the selected fleet."""
    pid = state.snapshot.get('pid')
    if (reader.fingerprint.package != 'com.bilibili.azurlane'
            or pid != reader.fingerprint.expected_pid or not pid or state.generation != ui.generation
            or any(d.get('pid') != pid or d.get('package') != reader.fingerprint.package
                   for d in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or state.buttons_snapshot.get('truncated') is not False
            or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
            or ui.skipped_count or ui.image_truncated or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False):
        return None
    overlay = [b for b in state.buttons if b.active_in_hierarchy
               and not b.path.startswith('LevelCamera/Canvas/LevelOrigin/top/')]
    if (len(overlay) != 1 or overlay[0].path != BUFF or not overlay[0].active_and_enabled
            or not overlay[0].interactable or type(overlay[0].raw.get('instance_id')) is not int
            or not reader.operation_siren_local_map_visible()
            or reader._blocking_rules(state, 'os/map/globe')):
        return None
    model = reader._operation_siren_selected_fleet_model(ui)
    if not model or model.get('moving_known') is not True or model.get('moving') is not False:
        return None
    row, col = model['row'], model['column']
    base = GRID + f'cell_{row}_{col}/attachments/'
    path = base + 'event_1107'
    images = [a for a in ui.images if a.active_in_hierarchy and a.active_and_enabled]
    if any(a.truncated or (a.path.startswith('OverlayCamera/Overlay/')
                           and a.path != BUFF and not a.path.startswith(BUFF + '/'))
           for a in images):
        return None
    icons = tuple((a.path, a.sprite) for a in images if a.path.startswith(base))
    # Both tower phases share a model. The initial event_1101 is never a result.
    if (not icons or any(not p.startswith(path + '/') for p, _ in icons)
            or not logging_tower_model(path, icons)):
        return None

    def label(suffix):
        matches = [t for t in ui.texts if t.active_in_hierarchy and t.active_and_enabled
                   and t.path == BUFF + '/frame/buff_panel/info/' + suffix]
        return matches[0].text if len(matches) == 1 and not matches[0].truncated else ''

    def sprite(suffix, expected):
        matches = [a for a in images if a.path == BUFF + '/frame/' + suffix]
        return len(matches) == 1 and matches[0].sprite == expected

    before, after = label('value_before'), label('value')
    if (label('name') != '适应性调整-攻击'
            or not re.fullmatch('[0-9]{1,4}', before) or not re.fullmatch('[0-9]{1,4}', after)
            or int(after) - int(before) != 5
            or not sprite('close', 'touch_to_continue') or not sprite('titles/title', 'buff_up')
            or not sprite('buff_panel/buff_bg/401', 'buff_401')
            or len([a for a in images if a.path.startswith(BUFF + '/frame/buff_panel/buff_bg/')]) != 1):
        return None
    return (pid, state.scene_handle, model['map_id'], model['fleet_index'], model['fleet_id'],
            row, col, overlay[0].raw['instance_id'], before, after)
