"""Typed clipping and scrolling for the WorldInformationUI all-missions tab."""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import ActionReceipt, Bounds, ButtonState, OracleState, Point, UiState
from .errors import (SemanticGateClosed, SemanticInputBlocked, SemanticMissionViewportCovered,
                     SemanticNavigationPending, SemanticTargetMissing)
from .input_outcome import input_result_scope


ROOT = 'OverlayCamera/Overlay/UIMain/WorldInformationUI(Clone)/'
PANEL = ROOT + 'adapt/right_panel'
TRACK = PANEL + '/main/Scrollbar'
HANDLE = TRACK + '/Sliding Area/Handle'
CONTENT = PANEL + '/main/viewport/content/'
ROW_ICONS = {CONTENT + tpl + '/base_panel/type' for tpl in ('task_tpl', 'task_tpl(Clone)')}


def _inside(inner, outer):
    return (outer.left <= inner.left < inner.right <= outer.right
            and outer.top <= inner.top < inner.bottom <= outer.bottom)


def _one(items, description):
    if (len(items) != 1 or items[0].truncated or not items[0].active_and_enabled
            or items[0].bounds is None):
        raise SemanticGateClosed('mission list has incomplete or ambiguous ' + description)
    return items[0]


def _control(images, path, sprite):
    item = _one([i for i in images if i.path == path], path)
    if (item.sprite != sprite or not item.raycast_target or item.raycast_top is False
            or item.color[3] != 1.0):
        raise SemanticGateClosed('mission list control is covered or disabled')
    return item.bounds


def _uncovered(state, ui, point, owners, *, target=None):
    # The full-screen background closes the list. It can be below the
    # viewport, but it must never be mistaken for a row or scrollbar.
    for b in state.buttons:
        if (b is target or not b.active_in_hierarchy or not b.active_and_enabled
                or not b.interactable or not b.bounds or not b.bounds.contains(point)):
            continue
        if b.path != ROOT + 'bg' or b.name != 'bg' or b.raycast_top is True:
            raise SemanticGateClosed('another button intersects the mission control')
    hits = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled
            and i.raycast_target and i.path.startswith('OverlayCamera/')
            and i.bounds and i.bounds.contains(point)]
    if (any(i.truncated for i in hits) or len(hits) != len(owners)
            or {i.path for i in hits} != owners):
        raise SemanticGateClosed('mission control does not have a unique raycast owner')


@dataclass(frozen=True, kw_only=True)
class MissionScrollReceipt(ActionReceipt):
    end: Point
    duration_ms: int
    target_instance: int


@dataclass(frozen=True, kw_only=True)
class MissionRowReceipt(ActionReceipt):
    target_instance: int | None
    mission_title: str


@dataclass(frozen=True)
class MissionRow:
    state: OracleState
    ui: UiState
    button: ButtonState
    viewport: Bounds
    track: Bounds | None = None
    handle: Bounds | None = None
    identity: tuple = ()

    @property
    def visible(self):
        return _inside(self.button.bounds, self.viewport)

    def _anchors(self):
        # The very narrow white_dot scrollbar reports position but does not
        # consume a drag on MuMu. Bind to row graphics owned by the ScrollRect,
        # away from reward buttons, item details and the dismissing backdrop.
        for icon in self.ui.images:
            if icon.path not in ROW_ICONS or not icon.active_in_hierarchy:
                continue
            bounds = _one([icon], 'scroll anchor').bounds
            point = Point(round((bounds.left + bounds.right) / 2),
                          round((bounds.top + bounds.bottom) / 2))
            if not self.viewport.contains(point):
                continue
            base = icon.path.rsplit('/', 1)[0]
            owner = _one([i for i in self.ui.images if i.path == base and i.active_in_hierarchy
                          and i.bounds and i.bounds.contains(point)], 'scroll row')
            if (not icon.sprite or not icon.sprite.startswith('type_') or not icon.raycast_target
                    or icon.raycast_top is False or icon.color[3] != 1.0
                    or not bounds.contains(point) or not _inside(bounds, owner.bounds)
                    or owner.sprite != 'white_dot' or not owner.raycast_target):
                raise SemanticGateClosed('mission scroll anchor is not a visible row icon')
            _uncovered(self.state, self.ui, point, {PANEL, base, icon.path})
            yield icon, point

    def drag(self):
        if self.visible or self.track is None or self.handle is None:
            raise SemanticGateClosed('no reviewed mission scroll is available')
        track, handle = self.track, self.handle
        down = self.button.bounds.bottom > self.viewport.bottom
        if (handle.bottom >= track.bottom if down else handle.top <= track.top):
            raise SemanticGateClosed('mission scrollbar is already at its limit')
        slider = Point((handle.left + handle.right) / 2, (handle.top + handle.bottom) / 2)
        _uncovered(self.state, self.ui, slider, {PANEL, TRACK, HANDLE})
        if type(self.identity[1]) is not int:
            raise SemanticGateClosed('mission scroll requires a stable button instance')
        anchors = sorted(self._anchors(), key=lambda pair: pair[1].y)
        if (len(anchors) < 2 or len({p.x for _, p in anchors}) != 1
                or any(a[0].bounds.bottom > b[0].bounds.top for a, b in zip(anchors, anchors[1:]))):
            raise SemanticGateClosed('mission list lacks two aligned scroll anchors')
        (icon, start), (_, end) = (anchors[-1], anchors[0]) if down else (anchors[0], anchors[-1])
        return MissionScrollReceipt('os/mission-list/scroll', self.state.generation,
                                    start, icon.bounds, icon.path, end=end, duration_ms=450,
                                    target_instance=self.identity[1])

    def tap_point(self):
        if not self.visible:
            raise SemanticGateClosed('mission control is outside the list')
        point = Point(round(self.button.point.x), round(self.button.point.y))
        if not self.button.bounds.contains(point):
            raise SemanticGateClosed('mission event point is outside its control')
        if self.identity:
            _uncovered(self.state, self.ui, point,
                       {PANEL, self.button.path, self.button.path.rsplit('/', 1)[0]}, target=self.button)
        return point


def _identity(row, images, ui, package):
    base = row.path.rsplit('/', 1)[0]
    background = _one([i for i in images if i.path == base and i.bounds
                       and i.bounds.contains(row.point)], 'row panel')
    if not _inside(row.bounds, background.bounds):
        raise SemanticGateClosed('mission control is outside its row')

    def element(items, suffix):
        return _one([v for v in items if v.path == base + '/' + suffix and v.active_in_hierarchy
                     and v.bounds and _inside(v.bounds, background.bounds)], suffix)

    button = element(images, row.name)
    # Unity can mount the row buttons a frame before loading the type icon.
    # Only a missing icon is a negative ALAS presence probe. A direct action
    # still fails, and duplicate, displaced or incomplete graphics stay errors.
    kinds = [i for i in images if i.path == base + '/type'
             and (not i.bounds or i.bounds.top <= row.point.y <= i.bounds.bottom)]
    if not kinds:
        raise SemanticTargetMissing('mission row type icon has not mounted')
    kind = _one(kinds, 'type')
    if not _inside(kind.bounds, background.bounds):
        raise SemanticGateClosed('mission type is outside its row')
    if not kind.sprite:
        raise SemanticTargetMissing('mission row type icon has not loaded')
    title = element(ui.texts, 'base_show/title/Text').text.strip()
    # The English description extends slightly below the row graphic.
    # Associate it by its intersection with this button's vertical span.
    desc = _one([t for t in ui.texts if t.active_in_hierarchy and t.path == base + '/base_show/desc'
                 and t.bounds and t.bounds.top <= row.bounds.bottom
                 and row.bounds.top <= t.bounds.bottom], 'description').text.strip()
    label = element(ui.texts, row.name + '/Text')
    captions = {'com.bilibili.azurlane': ('查看', '领取'), 'com.YoStarEN.AzurLane': ('View', 'Collect')}
    index = 0 if row.name == 'btn_go' else 1
    if (package not in captions or label.text.strip() != captions[package][index]
            or not _inside(label.bounds, row.bounds)
            or button.sprite != ('btn_big_grey', 'btn_big_blue')[index]
            or button.bounds != row.bounds or not button.raycast_target or button.raycast_top is False
            or not title or not desc):
        raise SemanticGateClosed('mission action or title is inconsistent')
    return (row.path, row.raw.get('instance_id'), kind.sprite, title, desc)


def mission_row(oracle, frame, rows, *, expected=None):
    """Resolve only ALAS-eligible rows. A paid exchange never enters this set."""
    if not rows:
        return None
    state, ui, close, _, _ = frame
    screen = Bounds(0, 0, oracle.fingerprint.width, oracle.fingerprint.height)
    if ui.image_truncated or ui.snapshot.get('text_truncated') is not False:
        raise SemanticGateClosed('mission list is truncated')
    images = [i for i in ui.images if i.active_in_hierarchy and i.path.startswith(PANEL)]
    if not any(i.path == PANEL or i.path.startswith(TRACK) for i in images):
        # Older, non-scrolling layouts expose only the tab and row controls.
        if expected is not None or any('/main/viewport/content/' in i.path for i in images):
            raise SemanticGateClosed('mission list viewport is missing')
        visible = oracle._operation_siren_actionable_rows(rows, screen.right, screen.bottom)
        return MissionRow(state, ui, visible[0], screen) if visible else None
    panel = _control(images, PANEL, 'panel_bg_right')
    if (not _inside(panel, screen) or not _inside(close.bounds, panel)
            or ui.skipped_count or not ui.method_mask & 8):
        raise SemanticGateClosed('mission panel is not fully mounted')
    track = handle = None
    clip = Bounds(panel.left, close.bounds.bottom, panel.right, panel.bottom)
    if any(i.path.startswith(TRACK) for i in images):
        track = _control(images, TRACK, 'white_dot')
        handle = _control(images, HANDLE, 'white_dot')
        if not _inside(track, clip) or not _inside(handle, track):
            raise SemanticGateClosed('mission scrollbar is detached')
        clip = Bounds(panel.left, track.top, track.left, track.bottom)
    if any(i.active_in_hierarchy and i.active_and_enabled and i.raycast_target
           and i.path.startswith('OverlayCamera/') and i.path != PANEL
           and not i.path.startswith(PANEL + '/') and i.bounds
           and oracle._bounds_overlap(i.bounds, clip) for i in ui.images):
        raise SemanticMissionViewportCovered(state)
    choices = []
    for b in rows:
        if not b.interactable or b.raycast_top is not None:
            continue
        if (not b.bounds or not b.point or not b.bounds.contains(b.point)
                or not clip.left <= b.bounds.left < b.bounds.right <= clip.right):
            raise SemanticGateClosed('mission row is detached')
        identity = _identity(b, images, ui, oracle.fingerprint.package)
        choices.append(MissionRow(state, ui, b, clip, track, handle, identity))
    if expected is not None:
        choices = [r for r in choices if r.identity == expected.identity]
        if len(choices) != 1 or choices[0].track != expected.track or choices[0].viewport != expected.viewport:
            raise SemanticGateClosed('mission selection changed while scrolling')
        return choices[0]
    if not choices:
        return None
    chosen = next((r for r in choices if r.visible), choices[0])
    if not chosen.visible and (track is None or oracle._swipe is None):
        raise SemanticInputBlocked('os/mission-list/' + chosen.button.name, state.generation,
                                   ('任务在列表外，无法确认滚动条或滑动能力，未点击',))
    return chosen


def reveal_mission_row(reader, choice, frame, action, exclude_monthly_boss, sleep, record):
    """Drag the list once, then correlate its slider and row in two fresh frames."""
    receipt = choice.drag()
    start, end = receipt.point, receipt.end
    if reader._foreground_component() != reader.fingerprint.component:
        raise SemanticGateClosed('foreground changed before mission list scroll')
    before = reader.input_dispatch_count
    reader._swipe(start.x, start.y, end.x, end.y, receipt.duration_ms)
    if record is not None:
        record(receipt)
    direction = 1 if end.y < start.y else -1
    previous = None
    generation = choice.state.generation
    for _ in range(20):
        with input_result_scope():
            sleep(.12)
            reader = frame()
            moved = reader._mission_choice(action, exclude_monthly_boss, expected=choice)
        if (moved is None or moved.state.generation != moved.ui.generation
                or moved.state.generation < generation
                or moved.state.snapshot['pid'] != choice.state.snapshot['pid']
                or reader.input_dispatch_count != before + 1):
            raise SemanticGateClosed('mission list changed during scroll')
        if moved.state.generation == generation:
            continue
        generation = moved.state.generation
        position = moved.handle, moved.button.bounds, moved.button.point
        if (moved.visible and (moved.handle.top - choice.handle.top) * direction > 0
                and (choice.button.point.y - moved.button.point.y) * direction > 0
                and previous == position):
            return reader, moved
        previous = position
    if generation <= choice.state.generation:
        raise SemanticGateClosed('no new frame after mission list scroll')
    raise SemanticNavigationPending(receipt.semantic_id, receipt, generation,
        '大世界任务列表滚动后未确认原任务进入可见区域，未点击。')
