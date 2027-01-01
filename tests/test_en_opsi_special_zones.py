"""English special pins must match the installed map, the selected type and the next input."""
from dataclasses import replace
import sys
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.oracle.opsi_zones import EN_ABYSSAL_WARNING
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_toggle, make_ui,
)
from tests.test_globe_stronghold_decoration import PANEL, stronghold
from tests.test_opsi_month_boss_route import arena, settlement
from tests.test_semantic_oracle_opsi_map_geometry import setup_map

WINDOW = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
STAGE = 'LevelCamera/Canvas/LevelOrigin/top/adapt/top_stage/'
TYPES = {
    'Stronghold': ('Siren-Controlled Zone', '塞壬要塞', 7),
    'Abyssal': ('Abyssal Zone', '深渊海域', 5),
    'Hidden': ('Obscured Zone', '隐秘海域', 4),
    'Secured': ('Safe Zone', '安全海域', 6),
}


@pytest.fixture(autouse=True)
def zone_table(monkeypatch):
    table = {73: dict(en='Mediterranee C', cn='陆间海C', shape='C3'),
             74: dict(en='Mediterranee D', cn='陆间海D', shape='C3')}
    monkeypatch.setitem(sys.modules, 'module.os.map_data', NS(DIC_OS_MAP=table))
    return table


def english(b, oracle=None):
    o = oracle or make_oracle(b)
    b.foreground = COMPONENT
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = PACKAGE
    return o


def advance(b):
    for part in (b.snapshot, b.buttons, b.ui):
        part['generation'] += 1


def marking(b, label):
    suffix, _, level = TYPES[label]
    fields = {'line/bg/title/name/subText': 'Méditerranée C - ' + suffix,
              'line/bg/danger_text': str(level), 'line/bg/icon/marking/Text': label}
    for text in b.ui['texts']:
        if text['path'].endswith('/reset_coutdown/Text'):
            text['text'] = 'Operation Siren resets in 4 day(s)'
        for path, value in fields.items():
            if text['path'] == PANEL + path:
                text['text'] = value


def special(label):
    b, o = stronghold()
    marking(b, label)
    b.buttons['buttons'].append(make_button('enter', PANEL + 'line/bg/enter', raycast_top=None))
    b.buttons['button_count'] += 1
    return b, english(b, o)


@pytest.mark.parametrize('label', ['Stronghold', 'Abyssal', 'Hidden'])
def test_english_globe_and_local_geometry_share_identity(label):
    b, o = special(label)
    suffix, kind, hazard = TYPES[label]
    pin = o.operation_siren_globe_state()
    assert (pin.zone_name, pin.zone_type, pin.danger_level) == ('陆间海C', kind, hazard)
    local, reader = setup_map()
    english(local, reader)
    local.ui['texts'][0]['text'] = 'Méditerranée C - ' + suffix
    assert len(reader.operation_siren_map_geometry('陆间海C', rows=3, columns=3).cells) == 9
    with pytest.raises(SemanticGateClosed):
        reader.operation_siren_map_geometry('陆间海D', rows=3, columns=3)
    assert not local.taps and not b.taps


@pytest.mark.parametrize('change', ['name', 'kind', 'hazard', 'missing', 'duplicate', 'unknown', 'wrong-icon',
                                    'conflicting-icon'])
def test_stronghold_requires_marker_title_and_unique_zone(change, zone_table):
    b, o = special('Stronghold')
    title = next(t for t in b.ui['texts'] if t['path'].endswith('/name/subText'))
    if change == 'missing':
        title['text'] = 'Méditerranée C'
    elif change == 'duplicate':
        zone_table[75] = zone_table[73]
    elif change == 'unknown':
        title['text'] = 'Méditerranée C - Siren-Occupied Zone'
    elif change == 'name':
        title['text'] = 'Other - Siren-Controlled Zone'
    elif change == 'kind':
        title['text'] = 'Méditerranée C - Safe Zone'
    elif change == 'hazard':
        next(t for t in b.ui['texts'] if t['path'].endswith('/danger_text'))['text'] = '6'
    elif change == 'conflicting-icon':
        b.ui['images'].append(dict(b.ui['images'][0], sprite='other'))
        b.ui['image_count'] += 1
    else:
        b.ui['images'][0]['sprite'] = 'other'
    with pytest.raises(SemanticGateClosed):
        o.operation_siren_globe_state()
    assert not b.taps


@pytest.mark.parametrize('change', ['ready', 'unobserved', 'input', 'later-task', 'expired',
                                    'locked', 'unknown-lock', 'zone', 'hazard', 'type', 'covered'])
def test_native_special_entry_reproves_exact_earlier_pin(change):
    b, o = special('Abyssal')
    adapter = AlasSemanticAdapter(o, package_gate=lambda: None)
    if change != 'unobserved':
        adapter.operation_siren_globe_state()
    advance(b)
    if change == 'input':
        o._mark_input_dispatched()
    elif change == 'later-task':
        adapter.reset_task_state()
    elif change == 'expired':
        adapter._en_special_pin = (*adapter._en_special_pin[:-1], 0)
    elif change in ('locked', 'unknown-lock'):
        b.ui['texts'].append(make_text('Secure Nearby Zones' if change == 'locked' else 'Unknown',
                                      PANEL + 'line/bg/lock/Text'))
        b.ui['text_count'] += 1
        if change == 'locked':
            assert o.operation_siren_globe_zone_locked()
    elif change == 'zone':
        next(t for t in b.ui['texts'] if t['path'].endswith('/name/subText'))['text'] = 'Méditerranée D - Abyssal Zone'
    elif change == 'type':
        marking(b, 'Hidden')
    elif change == 'hazard':
        next(t for t in b.ui['texts'] if t['path'].endswith('/danger_text'))['text'] = '6'
    elif change == 'covered':
        b.buttons['buttons'][-1]['raycast_top'] = False
    if change == 'ready':
        assert adapter.click_operation_siren_globe_zone_enter().semantic_id == 'os/globe/zone-enter'
        with pytest.raises(SemanticGateClosed):
            adapter.click_operation_siren_globe_zone_enter()
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click_operation_siren_globe_zone_enter()
        assert not b.taps


def warning(b):
    advance(b)
    b.ui['texts'].append(make_text(EN_ABYSSAL_WARNING, WINDOW + 'msg_panel/content'))
    for index, label in enumerate(('Confirm', 'Cancel'), 1):
        name = f'custom_button_{index}(Clone)'
        path = WINDOW + 'button_container/' + name
        b.buttons['buttons'].append(make_button(name, path, x=120 * index))
        b.ui['texts'].append(make_text(label, path + '/pic'))
    b.buttons['button_count'] += 2
    b.ui['text_count'] += 3


@pytest.mark.parametrize('case', ['confirm', 'cancel', 'no-entry', 'expired', 'stale', 'covered',
                                  'wrong-zone', 'changed-kind', 'wrong-prompt', 'wrong-caption', 'other-input',
                                  'loading', 'mixed', 'second-window', 'duplicate', 'truncated'])
def test_one_way_warning_cannot_be_accepted_outside_the_exact_abyssal_entry(case):
    b, o = special('Abyssal')
    adapter = AlasSemanticAdapter(o, package_gate=lambda: None)
    if case != 'no-entry':
        adapter.operation_siren_globe_state()
        advance(b)
        adapter.click_operation_siren_globe_zone_enter()
    count = len(b.taps)
    warning(b)
    if case == 'expired':
        adapter._en_abyssal_pending = (*adapter._en_abyssal_pending[:2], 0)
    elif case == 'stale':
        for part in b.snapshot, b.buttons, b.ui:
            part['generation'] -= 1
    elif case == 'covered':
        b.buttons['buttons'][-2]['raycast_top'] = False
    elif case == 'wrong-zone':
        next(t for t in b.ui['texts'] if t['path'].endswith('/name/subText'))['text'] = 'Méditerranée D - Abyssal Zone'
    elif case == 'changed-kind':
        marking(b, 'Secured')
    elif case == 'wrong-prompt':
        b.ui['texts'][-3]['text'] += ' Continue?'
    elif case == 'wrong-caption':
        b.ui['texts'][-2]['text'] = 'Cancel'
    elif case == 'other-input':
        o._mark_input_dispatched()
    elif case == 'loading':
        b.buttons['buttons'].append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
        b.buttons['button_count'] += 1
    elif case == 'mixed':
        b.ui['generation'] += 1
    elif case == 'second-window':
        b.ui['texts'].append(make_text('Foreign', 'Other/Msgbox(Clone)/window/msg_panel/content'))
        b.ui['text_count'] += 1
    elif case == 'duplicate':
        b.ui['texts'].append(dict(b.ui['texts'][-1]))
        b.ui['text_count'] += 1
    elif case == 'truncated':
        b.ui['image_truncated'] = True
    if case in ('confirm', 'cancel'):
        assert o.observation_prompt_kind() == 'opsi-abyssal-entry'
        button = 'POPUP_' + case.upper()
        assert adapter.click(button).semantic_id == 'os/abyssal/entry/' + case
        with pytest.raises(SemanticGateClosed):
            adapter.click(button)
        assert len(b.taps) == count + 1
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click('POPUP_CONFIRM')
        assert len(b.taps) == count


@pytest.mark.parametrize('case', ['ready', 'wrong-title', 'wrong-zone', 'missing', 'duplicate', 'invalid'])
def test_stronghold_progress_uses_matching_english_title_and_percentage(case):
    path = STAGE + 'features/status_field/poison_rate'
    b = FakeBackend([make_button('back_button', STAGE + 'back_button'), make_button('poison_rate', path)])
    title = make_text('Méditerranée C - Siren-Controlled Zone', STAGE + 'title/name')
    level = make_text('80%', path + '/bg/Text')
    if case == 'wrong-title':
        title['text'] = 'Méditerranée C - Safe Zone'
    elif case == 'wrong-zone':
        title['text'] = 'Unknown - Siren-Controlled Zone'
    elif case == 'invalid':
        level['text'] = '101%'
    b.ui = make_ui([title] + ([] if case == 'missing' else [level]) + ([dict(title)] if case == 'duplicate' else []))
    o = english(b)
    if case == 'ready':
        assert o.operation_siren_stronghold_percentage() == 80
    else:
        with pytest.raises(SemanticGateClosed):
            o.operation_siren_stronghold_percentage()
    assert not b.taps


@pytest.mark.parametrize('label', ['Hidden', 'Abyssal', 'Stronghold', 'Secured'])
def test_special_inventory_and_abyssal_exit_do_not_confuse_ordinary_maps(label):
    root = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/'
    path = root + 'shop/frame/scrollview/view/item_tpl(Clone)'
    b = FakeBackend([make_button('back_button', root + 'top/title/back_button'),
                     make_button('item_tpl(Clone)', path)])
    text = 'Méditerranée C - ' + TYPES[label][0]
    tile = 'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/cell_6_6/attachments/event_4100212/icon/model/'
    b.ui = make_ui([make_text(text, STAGE + 'title/name')], images=[
        make_image(tile + 'taban(Clone)/taban', 'taban01', dict(left=572, top=445, right=708, bottom=565))])
    o = english(b)
    assert o.operation_siren_post_search_loot_visible() == (label != 'Secured')
    assert o.operation_siren_abyssal_exit_available() == (label == 'Abyssal')
    b.ui['texts'][0]['text'] = 'Unknown - ' + TYPES[label][0]
    assert not o.operation_siren_post_search_loot_visible() and not o.operation_siren_abyssal_exit_available()
    assert not b.taps


@pytest.mark.parametrize('case', ['valid', 'header', 'blocked', 'wrong-pid', 'no-owner', 'changed-zone',
                                  'unconfirmed', 'duplicate-kind', 'wrong-toggle', 'other-target', 'still-open'])
def test_english_special_selector_uses_one_exact_toggle_and_rechecks_same_named_zone(case):
    b, o = special('Secured')
    root = 'OverlayCamera/Overlay/UIMain/top/SVFloatPanel(Clone)/select_mask/'
    b.buttons['buttons'].append(make_button('bg', root + 'bg'))
    b.buttons['button_count'] += 1
    b.ui['texts'].append(make_text('Explorable' if case == 'header' else 'Secured', root + 'marking/Text'))
    for n, name in enumerate(('Secured', 'Hidden', 'Explorable')):
        bounds = dict(left=100, right=200, top=100 + n * 60, bottom=150 + n * 60)
        path = root + 'marking/toggles/toggle' + ('(Clone)' if n else '')
        b.ui['toggles'].append(make_toggle(path, checked=n == 0, x=144, y=119 + n * 60, bounds=bounds))
        b.ui['texts'].append(make_text(name, path + '/Text', bounds))
    b.ui['text_count'] += 4
    b.ui['toggle_count'] = 3
    if case == 'blocked':
        b.ui['toggles'][1]['raycast_top'] = False
    elif case == 'wrong-toggle':
        b.ui['toggles'][1]['checked'] = True
    elif case == 'duplicate-kind':
        b.ui['texts'][-1]['text'] = 'Hidden'
    elif case == 'other-target':
        b.ui['toggles'][1]['adb_point']['x'] = 666
    owner = NS(verified_pid=24 if case == 'wrong-pid' else 1234, active_command='opsi_obscure',
               bridge=NS(frame=lambda: (o, o.read_state(), o.read_ui_state())))
    o._en_globe_profile = lambda: None if case == 'no-owner' else owner

    def selected():
        advance(b)
        if case != 'still-open':
            b.buttons['buttons'].pop()
            b.buttons['button_count'] -= 1
        if case != 'unconfirmed':
            marking(b, 'Hidden')
        if case == 'changed-zone':
            next(t for t in b.ui['texts'] if t['path'].endswith('/name/subText'))['text'] = 'Méditerranée D - Obscured Zone'

    b.on_tap = selected
    if case == 'valid':
        assert o.click_operation_siren_globe_zone_type('OBSCURE').semantic_id == 'os/globe/zone-type/obscure'
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_globe_zone_type('OBSCURE')
    assert b.taps == ([(144, 179)] if case in ('valid', 'changed-zone', 'unconfirmed', 'still-open') else [])


@pytest.mark.parametrize('case', ['ready', 'other-zone', 'central', 'wrong-id', 'wrong-title', 'wrong-level'])
def test_unknown_sector_is_only_the_installed_forward_base(zone_table, case):
    zone_table[155 if case == 'wrong-id' else 154] = dict(
        en='Forward Base', cn='NA海域中心' if case == 'wrong-title' else '核心区前哨站')
    b, o = special('Stronghold')
    for t in b.ui['texts']:
        if t['path'].endswith('/name/subText'):
            t['text'] = {'central': 'NA Ocean Central Sector - Safe Zone', 'other-zone': 'Méditerranée C'}.get(
                case, 'Forward Base')
        elif t['path'].endswith('/marking/Text'):
            t['text'] = 'Unknown Sector'
        elif t['path'].endswith('/danger_text') and case == 'wrong-level':
            t['text'] = '5'
    if case == 'ready':
        assert o.operation_siren_globe_state().zone_name == '核心区前哨站'
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_globe_zone_enter()
    else:
        with pytest.raises(SemanticGateClosed):
            o.operation_siren_globe_state()
    assert not b.taps


@pytest.mark.parametrize(('offset', 'cn', 'en'), [
    (0, '天帕岚斯·XIV', 'Temperance XIV'), (1, '司特莲库斯·VIII', 'Strength VIII'), (2, '赫米忒·IX', 'The Hermit IX'),
])
@pytest.mark.parametrize('hard', [True, False])
@pytest.mark.parametrize('client', ['cn', 'en'])
def test_arbiter_room_and_phase_award_match_the_exact_rotation(offset, cn, en, hard, client):
    live_map = arena(boss=(0, -5), model=True)
    if client == 'en':
        title = ('Hard' if hard else 'Normal') + ' - Arbiter: ' + en
        drop = settlement(['Arbiter Battle Reward Crate (' + 'SML'[offset] + ')'])
    else:
        title = ('困难' if hard else '普通') + '难度：仲裁者·' + cn
        drop = settlement(['仲裁机关战利品回收箱（' + '小中大'[offset] + '）'])
    room_id = 43000 + 10 * hard + offset
    for source in live_map, drop:
        source.ui['texts'][0]['text'] = title
        source.ui['operation_siren_map_state']['map_id'] = room_id
    reader = english if client == 'en' else make_oracle
    difficulty = 'hard' if hard else 'normal'
    route = reader(live_map).operation_siren_month_boss_route(difficulty)
    assert route.map_id == room_id and route.boss == (0, -5)
    assert reader(drop).operation_siren_arbiter_award().map_id == room_id
    # The same difficulty alone must never identify a different month's boss.
    for source in live_map, drop:
        source.ui['operation_siren_map_state']['map_id'] = 43000 + 10 * hard + (offset + 1) % 3
    with pytest.raises(SemanticGateClosed):
        reader(live_map).operation_siren_month_boss_route(difficulty)
    with pytest.raises(SemanticGateClosed):
        reader(drop).operation_siren_arbiter_award()
    assert not live_map.taps and not drop.taps


@pytest.mark.parametrize('case', ['practice', 'wrong-case', 'duplicate', 'untranslated', 'bad-crate', 'truncated'])
def test_english_arbiter_award_rejects_practice_or_unrelated_inventory(case):
    crate = {'bad-crate': 'Arbiter Battle Reward Crate (XL)', 'untranslated': '仲裁机关战利品回收箱（大）'}
    b = settlement([crate.get(case, 'Arbiter Battle Reward Crate (M)')])
    title = b.ui['texts'][0]
    title['text'] = {'practice': 'Hard - Arbiter (Practice)', 'wrong-case': 'hard - Arbiter: The Hermit IX'}.get(
        case, 'Hard - Arbiter: The Hermit IX')
    if case == 'duplicate':
        b.ui['texts'].append(dict(title))
        b.ui['text_count'] += 1
    if case == 'truncated':
        b.ui['image_truncated'] = True
    with pytest.raises(SemanticGateClosed):
        english(b).operation_siren_arbiter_award()
    assert not b.taps


def _moved_selector():
    """The EN client moves the marking to select_mask when the menu expands."""
    b, reader = special('Hidden')
    old = next(t for t in b.ui['texts'] if t['path'].endswith('/icon/marking/Text'))
    old.update(active_in_hierarchy=False, active_and_enabled=False)
    root = 'OverlayCamera/Overlay/UIMain/top/SVFloatPanel(Clone)/select_mask/'
    b.buttons['buttons'][0]['instance_id'] = -30
    b.buttons['buttons'].append(make_button(
        'res', 'OverlayCamera/Overlay/UIMain/top/adapt/top_chapter/resources/WorldResPanel(Clone)/res/stamina'))
    b.buttons['button_count'] += 1
    b.buttons['buttons'].append(dict(make_button('bg', root + 'bg', raycast_top=None), instance_id=-31))
    b.buttons['button_count'] += 1
    b.ui['texts'].append(make_text('Hidden', root + 'marking/Text'))
    for n, name in enumerate(('Hidden', 'Secured', 'Explorable')):
        box = dict(left=100, right=200, top=100 + n * 60, bottom=150 + n * 60)
        path = root + 'marking/toggles/toggle' + ('(Clone)' if n else '')
        b.ui['toggles'].append(make_toggle(path, checked=n == 0, x=144, y=119 + n * 60,
                                            bounds=box, raycast_top=None))
        b.ui['texts'].append(make_text(name, path + '/Text', box))
    b.ui['text_count'] += 4
    b.ui['toggle_count'] = 3
    reader._en_globe_profile = lambda: NS(
        verified_pid=1234, active_command='opsi_meowfficer_farming',
        bridge=NS(frame=lambda: (reader, reader.read_state(), reader.read_ui_state())))

    def selected():
        advance(b)
        b.buttons['buttons'].pop()
        b.buttons['button_count'] -= 1
        old.update(active_in_hierarchy=True, active_and_enabled=True)
        marking(b, 'Secured')

    b.on_tap = selected
    return b, reader


@pytest.mark.parametrize('case', ['valid', 'header', 'title', 'inactive', 'truncated', 'toggle', 'mask',
                                  'ambiguous', 'disagree', 'corrupt'])
def test_en_open_menu_replaces_only_the_moved_pin_marking(case):
    b, reader = _moved_selector()
    with pytest.raises(SemanticGateClosed):
        reader.operation_siren_globe_state()  # The underlying pin is still covered.
    if case == 'header':
        b.ui['texts'][-4]['text'] = 'Explorable'
    if case == 'title':
        next(t for t in b.ui['texts'] if t['path'].endswith('/name/subText'))['text'] = 'Méditerranée C - Safe Zone'
    if case == 'inactive':
        b.ui['texts'][-4]['active_in_hierarchy'] = False
    if case == 'truncated':
        b.ui['texts'][-4]['flags'] |= 0x10
    if case == 'toggle':
        b.ui['toggles'][0]['checked'] = False
    if case == 'mask':
        b.buttons['buttons'][-1]['raycast_top'] = False
    if case == 'ambiguous':
        b.ui['texts'].append(dict(b.ui['texts'][-4]))
        b.ui['text_count'] += 1
    if case == 'disagree':
        old = next(t for t in b.ui['texts'] if t['path'].endswith('/icon/marking/Text'))
        old.update(active_in_hierarchy=True, active_and_enabled=True, text='Secured')
    if case == 'corrupt':
        b.ui['toggle_truncated'] = True
    if case == 'valid':
        assert reader.click_operation_siren_globe_zone_type('SAFE').semantic_id == 'os/globe/zone-type/safe'
        assert b.taps == [(144, 179)]
    else:
        with pytest.raises(SemanticGateClosed):
            reader.click_operation_siren_globe_zone_type('SAFE')
        assert not b.taps


def test_recovery_requires_two_identical_en_menu_owners_and_no_resource_action():
    from unittest.mock import Mock
    from alas_headless.adapter.managed_recovery import _probe
    from alas_headless.recovery_policy import SCHEMA, evaluate

    b, reader = _moved_selector()
    def sample():
        state = reader.read_state()
        frame = NS(frame_id=1, generation=state.generation, pid=1234, scene_handle=state.scene_handle,
                   fingerprint_sha256='fingerprint')
        session = NS(runtime_handle=NS(pid=1234, foreground_component=lambda: COMPONENT,
                                      validate_input_process=Mock()),
                     _frame_clock=NS(acquire=lambda **kw: frame, borrow=Mock()),
                     adapter=NS(oracle=reader, _require_frame_observation_oracle=lambda: reader))
        return dict(_probe(session, NS(package=PACKAGE, component=COMPONENT), 1234, 'fingerprint'), gaps=0)

    first = sample()
    advance(b)
    second = sample()
    case = dict(schema=SCHEMA, task='OpsiMeowfficerFarming', command='opsi_meowfficer_farming', stopping=False,
                handle_errors=True, uncertain=False, pending=False, units=0, cause='SemanticReadUnavailable',
                classified=True, generation=9, dispatches=0, probe_failed=False, samples=[first, second])
    assert first['target'] == 'os/globe/zone-type-mask' and first['zone_selector'] == second['zone_selector']
    assert evaluate(case) == 'defer-local'
    assert evaluate(dict(case, units=1)) == evaluate(dict(case, pending=True)) == 'effect-unverified'
    assert evaluate(dict(case, task='Commission', command='commission')) == 'unsafe-surface'
    assert evaluate(dict(case, samples=[first, dict(second, target='os/globe/map')])) == 'unsafe-surface'
    assert evaluate(dict(case, samples=[first, dict(second, zone_selector='')])) == 'unsafe-surface'
    advance(b)
    b.buttons['buttons'][-1]['instance_id'] -= 1
    assert evaluate(dict(case, samples=[first, sample()])) == 'waiting'
    assert not b.taps and not b.swipes
