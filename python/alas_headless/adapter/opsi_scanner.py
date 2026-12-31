"""Observe the CN Operation Siren resource scan selected by ALAS, without repeating it."""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

from ..oracle.errors import SemanticGateClosed
from ..oracle.opsi_map import OperationSirenMapAttachment, reviewed_scanning_device

_ROOT = 'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/'
_STORY = 'OverlayCamera/Overlay/UIOverlay/NewStoryUI(Clone)'
_HUD = 'OverlayCamera/Overlay/UIMain/top/adapt/'
_OPTION = _STORY + '/front/dialogue/1/options_panel/options_c/option_tpl(Clone)'
_LABEL = '反复尝试探测隐藏的资源，每次消耗2个[特别兑换凭证]'
_SUPPLY = re.compile(re.escape(_ROOT) + r'cell_(\d+)_(\d+)/attachments/event_1502/icon/model/sairenbuji\(Clone\)')


@dataclass(frozen=True)
class Scanner:
    pid: int
    scene: int
    map_id: int
    fleet: int
    fleet_id: int
    row: int
    column: int
    title: str

    @property
    def cell(self):
        return _ROOT + f'cell_{self.row}_{self.column}/attachments/'


def _identity(reader, state, ui):
    pid = reader.fingerprint.expected_pid
    if (not pid or reader.fingerprint.package != 'com.bilibili.azurlane'
            or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
            or state.buttons_snapshot.get('truncated') is not False
            or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False
            or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
            or any(d.get('pid') != pid or d.get('package') != reader.fingerprint.package
                   for d in (state.snapshot, state.buttons_snapshot, ui.snapshot))):
        raise SemanticGateClosed('incomplete scanner observation')
    model = reader._operation_siren_selected_fleet_model(ui)
    if not model or model.get('moving_known') is not True or model.get('moving') is not False:
        raise SemanticGateClosed('scanner fleet is not stationary')
    return Scanner(pid, state.scene_handle, model['map_id'], model['fleet_index'], model['fleet_id'],
                   model['row'], model['column'], reader.operation_siren_state().zone_name)


def _supplies(ui):
    slots = [m.groups() for image in ui.images if image.active_in_hierarchy and image.active_and_enabled
             and not image.truncated and image.sprite == 'sairenbuji' and (m := _SUPPLY.fullmatch(image.path))]
    if len(set(slots)) != len(slots):
        raise SemanticGateClosed('scanner supply marker is ambiguous')
    return frozenset(slots)


def resource_scan(reader):
    """Recognize only the exact five-choice prompt. The original option index remains authoritative."""
    state = reader.read_state()
    if not any(b.active_in_hierarchy and b.path == _OPTION for b in state.buttons):
        return None
    ui = reader.read_ui_state()
    labeled = any(t.active_in_hierarchy and t.text == _LABEL for t in ui.texts)
    if not (labeled or any(i.active_in_hierarchy and i.path.startswith(_ROOT)
                           and '/attachments/event_1401/' in i.path for i in ui.images)):
        return None
    source = _identity(reader, state, ui)
    if not labeled and not any(i.active_in_hierarchy and i.path.startswith(source.cell + 'event_1401/')
                               for i in ui.images):
        return None
    if any(i.truncated for i in ui.images if i.active_in_hierarchy):
        raise SemanticGateClosed('scanner projection is truncated')
    images = tuple((i.path, i.sprite) for i in ui.images if i.path.startswith(source.cell)
                   and i.active_in_hierarchy and i.active_and_enabled)
    event = OperationSirenMapAttachment(source.row+1, source.column+1, 'event', 1401,
                                        source.cell + 'event_1401', images)
    if (not reviewed_scanning_device(event) or not reader.operation_siren_local_map_visible()
            or not reader.event_story_dialogue_visible()
            or [b.blocker_id for b in reader._blocking_rules(state, 'os/map/globe')] != ['event-story']
            or any(not b.path.startswith((_HUD, _STORY)) for b in state.buttons if b.active_in_hierarchy)):
        raise SemanticGateClosed('scanner story has another owner')
    options, _ = reader._event_story_options(state)
    if len(options) != 5 or options[-2].path != _OPTION:
        raise SemanticGateClosed('scanner option order changed')
    target = options[-2]
    # Each label is inset horizontally inside its button and has exactly
    # the same vertical edges. Clones cannot be identified by path alone.
    labels = [t for t in ui.texts if t.path == target.path + '/content/Text'
              and t.active_in_hierarchy and t.active_and_enabled and t.bounds
              and t.bounds.top == target.bounds.top and t.bounds.bottom == target.bounds.bottom
              and target.bounds.left <= t.bounds.left < t.bounds.right <= target.bounds.right]
    graphics = [i for i in ui.images if i.path == target.path + '/content'
                and i.active_in_hierarchy and i.active_and_enabled and i.bounds == target.bounds]
    if (len(labels) != 1 or labels[0].truncated or labels[0].text != _LABEL
            or len(graphics) != 1 or graphics[0].truncated or graphics[0].sprite != 'option_bg_center'
            or not graphics[0].raycast_target or graphics[0].raycast_top is False):
        raise SemanticGateClosed('scanner choice does not match the labeled control')
    return source, _supplies(ui)


def _returned(reader, source):
    state = reader.read_state()
    if any(b.active_in_hierarchy and not b.path.startswith(_HUD) for b in state.buttons):
        return None
    if (not reader.operation_siren_local_map_visible() or reader.operation_siren_map_overlay_present()
            or not reader.event_story_surface_absent()):
        return None
    ui = reader.read_ui_state()
    owner, before = source
    if _identity(reader, state, ui) != owner:
        raise SemanticGateClosed('scanner map or selected fleet changed')
    if (any(i.active_in_hierarchy and (i.path.startswith(owner.cell) or i.path.startswith(_STORY)
                                      or i.truncated) for i in ui.images)
            or reader.operation_siren_auto_search_state() != 'off'):
        return None
    added = _supplies(ui) - before
    return (state.generation, added) if added else None


def wait_for_return(session, adapter, source, receipt):
    """Release the story guard only after two newer matching result frames. No input here."""
    dispatches = adapter.oracle.input_dispatch_count
    previous = receipt.generation
    last = None
    for _ in range(24):
        time.sleep(.2)
        frame = session.refresh_frame()
        if (frame.pid != source[0].pid or session.open() is not adapter
                or adapter.oracle.input_dispatch_count != dispatches or frame.generation < previous):
            raise SemanticGateClosed('scanner owner changed after selection')
        if frame.generation == previous:
            continue
        previous = frame.generation
        sample = _returned(adapter._require_frame_observation_oracle(), source)
        if sample is not None and sample[0] != frame.generation:
            raise SemanticGateClosed('scanner result frame changed')
        if sample and last and sample[0] > last[0] and sample[1] == last[1]:
            adapter._event_story_transition_until = 0.0
            return
        last = sample
    raise SemanticGateClosed('scanner result unconfirmed, did not repeat the resource choice')
