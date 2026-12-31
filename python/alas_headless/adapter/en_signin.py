"""The EN monthly sign-in can present an acquisition over an active event page."""
from __future__ import annotations

import time
from contextvars import ContextVar

from .en_restart import ACTIVITY_BACK, ACTIVITY_ROOT, PACKAGE, activity_page, current_profile, require

OVERLAY = 'OverlayCamera/Overlay/UIMain/NewShipUI(Clone)/'
ROOT = OVERLAY + 'shake_panel/'
CONTINUE = 'reward/new-ship/continue'
_intent = ContextVar('en_monthly_ship', default=None)


def monthly_ship(reader, state, ui):
    """Read a complete monthly acquisition. No acknowledgement or server authority."""
    if reader is None or ui is None:
        return None
    pid = reader.fingerprint.expected_pid
    if (not pid or reader.fingerprint.package != PACKAGE or state.generation != ui.generation
            or any(p.get('pid') != pid or p.get('package') != PACKAGE
                   for p in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or state.buttons_snapshot.get('truncated') is not False
            or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
            or ui.skipped_count or ui.image_truncated or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False):
        return None
    active = [b for b in state.buttons if b.active_in_hierarchy]
    if (any(not b.path.startswith((ACTIVITY_ROOT, ROOT))
            or b.path.startswith(ACTIVITY_ROOT) and b.actionable for b in active)
            or any(v.active_in_hierarchy and v.path.startswith('OverlayCamera/Overlay/')
                   and not v.path.startswith(OVERLAY) and v.path != 'OverlayCamera/Overlay/UIOverlay/FpsPanel'
                   for items in (ui.images, ui.texts, ui.toggles) for v in items)
            or activity_page(state, ui) != 'MonthSignPage(Clone)'):
        return None
    backs = [b for b in active if b.path == ACTIVITY_BACK]
    targets = [b for b in active if b.path == ROOT + 'click']
    if len(backs) != 1 or len(targets) != 1:
        return None
    target = targets[0]
    ids = (backs[0].raw.get('instance_id'), target.raw.get('instance_id'))
    # The shared GET_SHIP mapping handles the delegated full-screen button
    # using its bounds, dialogue background and exact typed name/type/dialogue.
    if (not all(type(i) is int and i for i in ids) or ids[0] == ids[1]
            or target.raycast_top is False or not target.bounds or not target.point
            or not target.bounds.contains(target.point) or not reader._new_ship_reward_visible_in_state(state)
            or not reader.enabled(CONTINUE) or reader._blocking_rules(state, CONTINUE)):
        return None
    labels = []
    for suffix in ('ship_type/name_bg/mask/Text', 'dialogue/bg/name', 'dialogue/bg/type', 'dialogue/Text'):
        rows = [t for t in ui.texts if t.active_in_hierarchy and t.path == ROOT + suffix]
        if len(rows) != 1 or rows[0].truncated or not rows[0].active_and_enabled or not rows[0].text.strip():
            return None
        labels.append(rows[0].text.strip())
    if labels[0] != labels[1]:
        return None
    return (pid, state.scene_handle, ids, tuple(labels), target.bounds, target.point)


def _entry(bridge, state):
    entries = bridge.profile.events
    last_launch = next((i for i in range(len(entries) - 1, -1, -1) if entries[i].get('surface') == 'launch'), -1)
    events = entries[last_launch + 1:]
    require(bridge.profile is current_profile.get() and not bridge.profile.active_command
            and bridge.profile.native_schedule and bridge.profile.bridge is bridge and events
            and not any(e.get('surface') == 'monthly_ship' for e in events)
            and events[-1].get('surface') in ('login_award_close', 'login_award1_close')
            and events[-1].get('pid') == bridge.pid == state.snapshot['pid']
            and type(events[-1].get('generation')) is int and events[-1]['generation'] < state.generation
            and any(e.get('surface') == 'server' and e.get('pid') == bridge.pid
                    and type(e.get('generation')) is int and e['generation'] < events[-1]['generation']
                    for e in events), 'monthly ship without a current sign-in award')


def acknowledge(oracle):
    """Only ALAS' GET_SHIP may arm the bridge, never GOTO_MAIN or a prior worker."""
    profile = current_profile.get()
    require(profile is not None and profile.bridge is not None and _intent.get() is None,
            'monthly ship outside login')
    bridge = profile.bridge
    reader, state, ui = bridge.frame()
    _entry(bridge, state)
    key = monthly_ship(reader, state, ui)
    require(key is not None and oracle.fingerprint.expected_pid == key[0], 'unverified monthly ship')
    token = _intent.set((bridge, state.generation, key))
    try:
        return oracle.click(CONTINUE)
    finally:
        _intent.reset(token)


def admission(bridge, x, y):
    intent = _intent.get()
    if intent is None:
        return None
    owner, generation, key = intent
    require(owner is bridge, 'changed monthly ship owner')
    for attempt in range(5):
        if attempt:
            time.sleep(.12)
        reader, state, ui = bridge.frame()
        _entry(bridge, state)
        require(state.generation >= generation and monthly_ship(reader, state, ui) == key,
                'changed monthly ship')
        if state.generation == generation:
            continue
        target = reader._unique(state, CONTINUE)
        require(target.path == ROOT + 'click' and (x, y) == (round(target.point.x), round(target.point.y)),
                'changed acquisition target')
        return state.generation
    require(False, 'monthly ship did not advance')
