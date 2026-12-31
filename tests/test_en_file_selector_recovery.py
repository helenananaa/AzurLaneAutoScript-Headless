"""Only a proven, unchanged File Zones selector can yield without choosing twice."""

from types import SimpleNamespace as NS

import pytest

from alas_headless.oracle import opsi_file_selector as selector
from alas_headless.oracle.errors import SemanticGateClosed, SemanticNavigationPending
from alas_headless.oracle.opsi_file_selector import _MASK, _MENU, _PIN
from alas_headless.oracle.opsi_globe import Bounds, OpsiGlobeOracle, Point


PACKAGE = 'com.YoStarEN.AzurLane'
FOREGROUND = PACKAGE + '/com.manjuu.azurlane.MainActivity'

@pytest.fixture
def zones(monkeypatch):
    table = {
        14: dict(cn='卡利比安海D', en='Caribbean Sea D', area_pos=(378, 77), region=3),
        91: dict(cn='NA海域西北A', en='NA Ocean NW Sector A', area_pos=(886, 955), region=1),
        141: dict(cn='东北航道A', en='Northeast Passage A', area_pos=(1154, 1163), region=2),
        0: dict(cn='纽约', en='NY City', area_pos=(130, 495), region=1),
    }
    monkeypatch.setattr(selector, '_map_data', lambda: (table, lambda index, _: NS(is_port=index == 0)))
    return table


@pytest.mark.parametrize("kind", [None, '档案海域'])
def test_cn_stronghold_cannot_enter_a_missing_or_archive_type_after_the_search_scope(monkeypatch, kind):
    from tests.semantic_support.observer_fixtures import FakeBackend, make_oracle
    b = FakeBackend([])
    reader = make_oracle(b)
    pin = NS(zone_name="NA海域西北A")
    if kind:
        pin.zone_type = kind
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: 'opsi_stronghold')
    monkeypatch.setattr(reader, 'operation_siren_globe_state', lambda: pin)
    with pytest.raises(SemanticGateClosed, match='unresolved'):
        reader.click_operation_siren_globe_zone_enter('NA海域西北A')
    assert not b.taps


@pytest.mark.parametrize('case', [
    'port', 'collision-cn', 'collision-en', 'collision-point', 'region', 'unknown', 'changed', 'float',
    'missing', 'pid', 'partial', 'mistyped', 'empty',
])
def test_search_rejects_ambiguous_or_foreign_map_bindings(zones, case):
    zone = 0 if case == 'port' else 141
    row = zones[zone]
    pos = row['area_pos']
    if case.startswith('collision-'):
        key = {'collision-cn': 'cn', 'collision-en': 'en', 'collision-point': 'area_pos'}[case]
        zones[14][key] = row[key]
    elif case == 'region':
        row['region'] = 5
    elif case == 'unknown':
        del zones[zone]
    elif case == 'changed':
        pos = (1154, 1162)
    elif case == 'float':
        pos = (1154., 1163.)
    elif case == 'missing':
        pos = None
    elif case == 'partial':
        del row['en']
    elif case == 'empty':
        row['en'] = ''
    elif case == 'mistyped':
        row['region'] = True
    assert selector.stronghold_pin(row['cn'], 5, pos, 0 if case == 'pid' else 100) is None


def test_file_panel_does_not_own_another_task_or_authorize_zone_entry(zones):
    o = OpsiGlobeOracle()
    profile = NS(active_command='opsi_stronghold', pending_file_pin=None, verified_pid=100)
    o._en_exploration = lambda: profile
    o._en_file_panel = lambda ui: ui.cost == 0
    pos = zones[141]['area_pos']
    ui = NS(generation=34, cost=0)
    assert not o._en_file_overlay(ui, '卡利比安海D', pos)
    assert not o._en_file_overlay(NS(generation=34, cost=10), '东北航道A', pos)
    profile.active_command = 'opsi_explore'
    assert not o._en_file_overlay(ui, '东北航道A', pos)
    profile.active_command = 'opsi_stronghold'
    assert o._en_file_overlay(ui, '东北航道A', pos)
    pending = profile.pending_file_pin
    assert pending.name == '东北航道A' and pending.zone_id == 141 and pending.pid == 100
    assert not o._en_file_overlay(ui, '东北航道A', pos)
    o.operation_siren_globe_state = lambda: NS(zone_type='档案海域')
    with pytest.raises(SemanticGateClosed, match='unresolved'):
        o.click_operation_siren_globe_zone_enter()
    with pytest.raises(SemanticGateClosed, match='ordinary'):
        o.click_operation_siren_globe_zone_type('ARCHIVE')
    with pytest.raises(SemanticGateClosed, match='fully observed'):
        o.click_operation_siren_globe_zone_type('SAFE')
    zones[141]['area_pos'] = (1154, 1162)
    with pytest.raises(SemanticGateClosed, match='installed map'):
        selector.verify_search_pin(profile, pending)


@pytest.mark.parametrize('zone_id', [14, 141, 91])
@pytest.mark.parametrize('case', [
    'ok', 'mount', 'slow', 'fold', 'checked', 'unpinned', 'dangerous', 'unchanged', 'same-but-reordered',
    'stale', 'other-zone', 'other-type', 'mixed', 'truncated', 'other-pin', 'account', 'input',
    'swapped', 'missing-icon', 'disabled', 'covered', 'moved', 'ambiguous', 'price', 'changed',
    'scene', 'swapped-after', 'stale-after', 'no-mask', 'no-mask-before', 'covered-after', 'input-after',
    'lost-owner', 'foreign', 'wrong-source', 'wrong-task', 'new-option', 'wrong-title',
])
def test_file_zone_search_proves_menu_then_a_new_named_pin_or_verified_nontransition(case, zones, zone_id, monkeypatch):
    cn = zone_id == 91
    package = 'com.bilibili.azurlane' if cn else PACKAGE
    title = '档案海域' if cn else 'File Zones'
    command = 'opsi_stronghold'
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: command)
    requested = zones[zone_id]['cn']
    pin = selector.stronghold_pin(requested, 10, zones[zone_id]['area_pos'], 100)
    assert pin is not None
    original = OpsiGlobeOracle()
    component = package + '/com.manjuu.azurlane.MainActivity'
    original.fingerprint = NS(package=package, component=component, width=1280, height=720,
                              driver_revision='fixture', expected_pid=100)
    original._foreground_component = lambda: 'other/.Activity' if case == 'foreign' else component
    original._sleep = lambda _: None
    original.input_dispatch_count = 0
    taps = []
    options = ('DANGEROUS', 'ARCHIVE') if case == 'dangerous' else ('DANGEROUS', 'SAFE', 'ARCHIVE')
    ordinary = 'DANGEROUS' if case == 'dangerous' else 'SAFE'
    target = '普通海域' if case == 'dangerous' else '安全海域'
    profile = NS(active_command='opsi_stronghold', verified_pid=100,
                 pending_file_pin=pin._replace(name='other') if case == 'wrong-source' else pin)
    original._en_exploration = lambda: profile
    original.operation_siren_globe_zone_types = lambda: options

    def select(x, y):
        assert (x, y) == (105, 165 if case == 'dangerous' else 115)
        taps.append((x, y))
        original.input_dispatch_count += 1

    def text(value, path, bounds):
        return NS(text=value, path=path, bounds=bounds, active_in_hierarchy=True,
                  active_and_enabled=True, truncated=False)

    frames = iter(range(20, 50))

    def frame():
        nonlocal command
        n = next(frames)
        before, post = n == 21, n == 22
        scene = -4 if case == 'scene' and before else -3
        pid = 101 if case == 'account' and before else 100
        gen = n - int((case == 'mount' and n == 20) or (case == 'stale-after' and post))
        if case == 'stale' and before:
            gen -= 1
        state = NS(generation=gen, scene_handle=scene, snapshot=dict(pid=pid, package=package))
        ui = NS(generation=gen + int(case == 'mixed' and before), skipped_count=0, image_truncated=False,
                snapshot=dict(text_truncated=case == 'truncated' and before, toggle_truncated=False),
                texts=[], toggles=[], images=[])
        ui.texts.extend([
            text(title, _MENU + 'marking/Text', Bounds(50, 15, 160, 38)),
            text('unknown' if case == 'wrong-title' and before else title,
                 _PIN + 'title/name/subText', Bounds(10, 5, 100, 15)),
            text('25/5' if case == 'price' and before else '25/0', _PIN + 'enter/cost/Text', Bounds(15, 70, 46, 90)),
        ])
        labels = (title, '安全海域', '普通海域') if cn else (title, 'Secured', 'Explorable')
        for j, label in enumerate(labels):
            if case == 'dangerous' and j == 1:
                continue
            path = _MENU + 'marking/toggles/toggle' + ('(Clone)' if j else '')
            y = 65 + j * 50 + int(case == 'moved' and before and j == 1)
            box = Bounds(50, y - 20, 160, y + 20)
            ui.texts.append(text(label, path + '/Text', box))
            toggle = NS(path=path, active_in_hierarchy=True, active_and_enabled=True, bounds=box,
                        point=Point(105, y), checked=(j == 1 if case == 'checked' and post else not j),
                        raycast_top=None, interactable=not (case == 'disabled' and before))
            ui.toggles.append(toggle)
            if not (case == 'missing-icon' and before and j == 1):
                ui.images.append(NS(path=path, active_in_hierarchy=True, active_and_enabled=True, bounds=box,
                                    truncated=False, sprite='toggle_bg', raw=dict(raycast_target=True)))
        if case == 'same-but-reordered' and n % 2:
            ui.texts.reverse()
            ui.toggles.reverse()
        if case == 'ambiguous' and before:
            ui.images.append(ui.images[1])
        reader = OpsiGlobeOracle()
        reader.fingerprint = original.fingerprint
        visible = n <= 21 or case in ('unchanged', 'same-but-reordered', 'swapped-after', 'covered-after',
                                      'stale-after', 'lost-owner', 'no-mask', 'input-after')
        if ((case == 'slow' and n <= 27) or (case == 'checked' and post)
                or (case == 'mount' and post)):
            visible = True
        swapped = (case == 'swapped' and before) or (case == 'swapped-after' and n >= 22)
        mask = NS(path=_MENU + 'bg', raw=dict(instance_id=-3 if swapped else -4), active_in_hierarchy=True,
                  active_and_enabled=True, interactable=True, bounds=Bounds(0, 0, 1280, 720))
        reader._unique = lambda *args: mask
        reader.read_state, reader.read_ui_state = lambda: state, lambda: ui
        reader.operation_siren_globe_visible = lambda: True
        reader.observation_target_present = lambda name: name == _MASK and visible and not (
            (case == 'no-mask' and post) or (case == 'no-mask-before' and before))
        reader._blocking_rules = lambda *_: (case == 'covered' and before) or (case == 'covered-after' and post)
        if (case == 'input' and before) or (case == 'input-after' and post):
            original.input_dispatch_count += 1
        if case == 'other-pin' and before:
            profile.pending_file_pin = ('other', 13)
        if case == 'wrong-task' and before:
            profile.active_command = 'opsi_explore'
        if case == 'lost-owner' and post:
            original._en_exploration = lambda: None
            command = None
        if case == 'changed' and before:
            ui.texts[-1].text = 'Unknown'
        if case == 'new-option' and before:
            reader.operation_siren_globe_zone_types = lambda: (*options, 'STRONGHOLD')

        def destination():
            if post and (case == 'unpinned' or case == 'no-mask'):
                raise SemanticGateClosed('waiting for selected pin')
            if case == 'fold' and post:
                return NS(zone_name='档案海域', zone_type='档案海域')
            return NS(zone_name='other' if case == 'other-zone' else requested,
                      zone_type='塞壬要塞' if case == 'other-type' else target)

        reader.operation_siren_globe_state = destination
        return reader, state, ui

    original._tap = select
    profile.bridge = NS(frame=frame)

    def run():
        nonlocal profile
        if not cn:
            return original.click_operation_siren_globe_zone_type(ordinary, expected_options=options, minimum_generation=19)
        original._en_exploration = lambda: None
        try:
            with selector.local_search(original, lambda: frame()[0]):
                pending = profile.pending_file_pin
                profile = selector.search_profile(original)
                profile.pending_file_pin = pending
                original.input_dispatch_count += 2  # map pin followed by selector opening
                return original.click_operation_siren_globe_zone_type(
                    ordinary, expected_options=options, minimum_generation=19)
        finally:
            assert selector.search_profile(original) is None

    if case in ('ok', 'mount', 'slow', 'fold', 'checked', 'unpinned', 'dangerous'):
        result = run()
        assert result.generation == (22 if case == 'mount' else 21)
        assert result.semantic_id == 'os/globe/zone-type/' + ordinary.lower()
        assert profile.pending_file_pin is None and len(taps) == 1
    elif case in ('unchanged', 'same-but-reordered'):
        with pytest.raises(SemanticNavigationPending) as caught:
            run()
        error = caught.value
        assert error.semantic_id == 'os/globe/zone-type/safe'
        assert error.receipt['observations'] == list(range(22, 34))
        assert error.generation == 33 and error.receipt['zone'] == requested
        assert len(taps) == 1 and profile.pending_file_pin == pin
    else:
        with pytest.raises(SemanticGateClosed) as caught:
            run()
        assert not isinstance(caught.value, SemanticNavigationPending)
        assert profile.pending_file_pin
        assert len(taps) == int(case in ('other-zone', 'other-type', 'swapped-after', 'covered-after',
                                         'stale-after', 'lost-owner', 'no-mask', 'input-after'))
