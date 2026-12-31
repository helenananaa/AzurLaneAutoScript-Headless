"""Prove a File Zones menu and the result of one native search selection."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re
from typing import Callable, NamedTuple

from .errors import SemanticGateClosed, SemanticNavigationPending, SemanticTargetNotActionable


_MASK = 'os/globe/zone-type-mask'
_MENU = 'OverlayCamera/Overlay/UIMain/top/SVFloatPanel(Clone)/select_mask/'
_PIN = 'SVFloatPanel(Clone)/point/line/bg/'
_CN = 'com.bilibili.azurlane'
_local_search = ContextVar('alas_local_stronghold_search', default=None)


def file_title(reader):
    return '档案海域' if getattr(getattr(reader, 'fingerprint', None), 'package', None) == _CN else 'File Zones'


@dataclass
class _LocalSearch:
    """Bind the native CN frame reader only during the current ALAS map selection."""
    owner: object
    acquire: Callable
    verified_pid: int
    inputs: int
    pending_file_pin: "StrongholdPin | None" = None
    active_command = 'opsi_stronghold'

    @property
    def bridge(self):
        return self

    def frame(self):
        reader = self.acquire()
        if search_profile(reader) is not self:
            raise SemanticGateClosed('stronghold reader changed during map selection')
        return reader, reader.read_state(), reader.read_ui_state()


@contextmanager
def local_search(oracle, acquire):
    """A pin cannot outlive its call or transfer between workers or tasks."""
    from ..adapter.task_lifecycle import current_semantic_task
    if (getattr(getattr(oracle, 'fingerprint', None), 'package', None) != _CN
            or current_semantic_task() != 'opsi_stronghold'):
        yield
        return
    pid = oracle.fingerprint.expected_pid
    if type(pid) is not int or pid <= 0 or _local_search.get() is not None:
        raise SemanticGateClosed('unverified or nested stronghold search')
    token = _local_search.set(_LocalSearch(oracle, acquire, pid, oracle.input_dispatch_count))
    try:
        yield
    finally:
        _local_search.reset(token)


def search_profile(oracle):
    owner = _local_search.get()
    if owner is None:
        return oracle._en_exploration()
    from ..adapter.task_lifecycle import current_semantic_task
    if (current_semantic_task() != owner.active_command or oracle.fingerprint.package != _CN
            or oracle.fingerprint.expected_pid != owner.verified_pid
            or oracle.fingerprint.component != owner.owner.fingerprint.component
            or oracle.fingerprint.driver_revision != owner.owner.fingerprint.driver_revision):
        raise SemanticGateClosed('stronghold task or device changed during map selection')
    return owner


class StrongholdPin(NamedTuple):
    name: str
    generation: int
    position: tuple[int, int]
    zone_id: int
    english: str
    pid: int


def _map_data():
    from module.os.globe_zone import Zone
    from module.os.map_data import DIC_OS_MAP
    return DIC_OS_MAP, Zone


def stronghold_pin(name, generation, area_pos, pid):
    """Bind one ALAS search intent to an unambiguous non-port in the installed map."""
    if (not isinstance(name, str) or not name.strip() or type(generation) is not int or generation <= 0
            or type(pid) is not int or pid <= 0 or type(area_pos) not in (list, tuple)
            or len(area_pos) != 2 or any(type(x) is not int for x in area_pos)):
        return None
    position = tuple(area_pos)
    try:
        rows, zone_type = _map_data()
        matches = [(key, row) for key, row in rows.items()
                   if row['cn'] == name or tuple(row['area_pos']) == position]
        if len(matches) != 1:
            return None
        number, row = matches[0]
        if (type(number) is not int or row['cn'] != name or tuple(row['area_pos']) != position
                or any(type(x) is not int for x in row['area_pos'])
                or not isinstance(row['en'], str) or not row['en'].strip()
                or sum(r['en'] == row['en'] for r in rows.values()) != 1
                or type(row['region']) is not int or row['region'] not in (1, 2, 3, 4)
                or zone_type(number, row).is_port is not False):
            return None
    except (ImportError, AttributeError, KeyError, TypeError, ValueError):
        return None
    return StrongholdPin(name, generation, position, number, row['en'], pid)


def verify_search_pin(profile, pin):
    if (not isinstance(pin, StrongholdPin) or profile.active_command != 'opsi_stronghold'
            or profile.pending_file_pin != pin or profile.verified_pid != pin.pid
            or stronghold_pin(pin.name, pin.generation, pin.position, pin.pid) != pin):
        raise SemanticGateClosed('search pin no longer matches the installed map or active task')


def verify_local_inputs(profile, count):
    if isinstance(profile, _LocalSearch) and profile.owner.input_dispatch_count != profile.inputs + count:
        raise SemanticGateClosed('stronghold input count changed during archive selection')


def _signature(reader, state, ui, options):
    """Clones share their path. Match by complete native label and toggle bounds."""
    if not reader.observation_target_present(_MASK):
        raise SemanticGateClosed('EN file selector closed before observation')
    mask = reader._unique(state, _MASK)
    instance = mask.raw.get('instance_id')
    if (type(instance) is not int or not instance or mask.path != _MENU + 'bg'
            or not reader.en_file_selector_ready(ui)
            or set(reader.operation_siren_globe_zone_types()) != set(options)):
        raise SemanticGateClosed('EN file selector choices or mask changed')
    title = [v for v in ui.texts if v.active_in_hierarchy and v.path.endswith(_PIN + 'title/name/subText')]
    costs = [v for v in ui.texts if v.active_in_hierarchy and v.path.endswith(_PIN + 'enter/cost/Text')]
    if (len(title) != 1 or title[0].text != file_title(reader) or len(costs) != 1
            or not re.fullmatch(r'[0-9]+/0', re.sub(r'<[^>]*>', '', costs[0].text).strip())
            or any(t.truncated or not t.bounds or not t.active_and_enabled for t in title + costs)):
        raise SemanticGateClosed('EN file selector is no longer attached to the archive')
    root = _MENU + 'marking/toggles/'
    controls = {}
    for label in ui.texts:
        if not label.active_in_hierarchy or not label.path.startswith(root) or not label.path.endswith('/Text'):
            continue
        path = label.path.removesuffix('/Text')
        toggles = [v for v in ui.toggles if v.active_in_hierarchy and v.path == path and v.bounds == label.bounds]
        backgrounds = [v for v in ui.images if v.active_in_hierarchy and v.path == path and v.bounds == label.bounds]
        if (len(toggles) != 1 or len(backgrounds) != 1 or backgrounds[0].truncated
                or not backgrounds[0].active_and_enabled or backgrounds[0].sprite != 'toggle_bg'
                or backgrounds[0].raw.get('raycast_target') is not True or label.text in controls):
            raise SemanticGateClosed('EN file selector has no unique active control surface')
        toggle = toggles[0]
        controls[label.text] = (path, label.bounds, toggle.point, toggle.checked)
    if len(controls) != len(options):
        raise SemanticGateClosed('incomplete EN file selector')
    return instance, mask.bounds, costs[0].text, controls


@dataclass(frozen=True)
class SearchMenu:
    profile: object
    pending: tuple
    options: tuple
    scene: int
    inputs: int
    signature: tuple

    def check(self, oracle, reader, state, ui, *, sent):
        if (search_profile(oracle) is not self.profile or self.profile.active_command != 'opsi_stronghold'
                or self.profile.pending_file_pin != self.pending
                or state.generation != ui.generation or state.scene_handle != self.scene
                or state.snapshot.get('pid') != self.profile.verified_pid
                or state.snapshot.get('package') != oracle.fingerprint.package
                or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False
                or oracle.input_dispatch_count != self.inputs + int(sent)
                or reader._blocking_rules(state, 'os/globe/zone-switch')
                or not reader.operation_siren_globe_visible()):
            raise SemanticGateClosed('EN file selector owner, input count or projection changed')

    def settle(self, oracle, receipt, expected):
        """Never repeat the toggle. Success needs the actual named pin on the uncovered globe."""
        previous = receipt.generation
        unchanged = []
        for _ in range(12):
            oracle._sleep(.25)
            reader, state, ui = self.profile.bridge.frame()
            self.check(oracle, reader, state, ui, sent=True)
            if state.generation <= previous:
                raise SemanticGateClosed('EN file selector result did not advance')
            previous = state.generation
            if reader.observation_target_present(_MASK):
                # The selected toggle may update before the mask collapses.
                # Such a transition cannot later qualify as an unchanged menu.
                try:
                    same = _signature(reader, state, ui, self.options) == self.signature
                except SemanticGateClosed:
                    same = False
                if same:
                    unchanged.append(previous)
                else:
                    unchanged.clear()
                continue
            unchanged.clear()
            try:
                after = reader.operation_siren_globe_state()
            except SemanticGateClosed:
                continue  # The mask can disappear before the named pin is published.
            if after.zone_name == after.zone_type == '档案海域':
                continue
            if after.zone_type not in expected or after.zone_name != self.pending[0]:
                raise SemanticGateClosed('EN file selector resolved another zone')
            self.profile.pending_file_pin = None
            return receipt
        if len(unchanged) == 12 and oracle._foreground_component() == oracle.fingerprint.component:
            raise SemanticNavigationPending(
                receipt.semantic_id, dict(zone=self.pending[0], generation=receipt.generation,
                                          options=list(self.options), selected='ARCHIVE',
                                          observations=unchanged), previous,
                '要塞搜索仍停在档案海域选择页，未重复切换或进入海域')
        raise SemanticGateClosed('EN file zone result was not proven')


def settle_search_menu(oracle, profile, pending, options, minimum, reader, state, ui):
    """Observe an unchanged fully mounted selector, then use only the new frame for input."""
    verify_search_pin(profile, pending)
    verify_local_inputs(profile, 2)
    if (minimum is None or not pending[1] < minimum < ui.generation
            or 'ARCHIVE' not in options or not set(options) <= {'ARCHIVE', 'SAFE', 'DANGEROUS'}):
        raise SemanticGateClosed('EN file selector is not owned by the requested pin')
    marker = _signature(reader, state, ui, options)
    menu = SearchMenu(profile, pending, tuple(options), state.scene_handle, oracle.input_dispatch_count, marker)
    menu.check(oracle, reader, state, ui, sent=False)
    # The mask, labels and toggles may already be present during the animation.
    # Do not use the opening snapshot to dispatch the selection.
    oracle._sleep(.65)
    fresh, now, view = profile.bridge.frame()
    menu.check(oracle, fresh, now, view, sent=False)
    verify_search_pin(profile, pending)
    if now.generation <= state.generation:
        raise SemanticGateClosed('EN file selector did not advance before input')
    if _signature(fresh, now, view, options) != marker:
        raise SemanticTargetNotActionable('os/globe/zone-switch', now.generation)
    return menu, fresh, now, view
