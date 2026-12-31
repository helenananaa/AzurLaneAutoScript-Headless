from unittest.mock import patch
from types import SimpleNamespace as NS
from dataclasses import replace
import pytest
from alas_headless import SemanticGateClosed

from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_text, make_ui,
)


def setup_unpin():
    b = FakeBackend([make_button('back_button',
        'root/OverlayCamera/Overlay/UIMain/top/adapt/top_chapter/back_button')])
    b.ui = make_ui([], images=[make_image('root/SVFloatPanel(Clone)/point',
        'click_point_safe', {'left':470, 'top':396, 'right':546, 'bottom':455})])
    def marker(name, path, point):
        return dict(name=name, path=path, truncated=False, plane_hit=True,
            ui_clear=True, ui_top_path='WorldMap3D/entity/Plane',
            plane_instance_id=55, input_point=point)
    b.ui['globe_geometry'] = dict(status=1, truncated=False, error_count=0,
        camera_path='WorldMap3D/Main Camera', objects=[
            marker('map-projection', 'WorldMap3D/entity/Plane/PointerInfo/GetMapScreenPos', [508,425]),
            marker('port', 'WorldMap3D/entity/sprite_scene/port_5/port', [693,535])])
    def unpin():
        b.buttons = make_buttons(b.buttons['buttons'], generation=13)
        b.ui = make_ui([], generation=13)
        b.ui_sequence = [make_ui([], generation=12), make_ui([], generation=13)]
    b.on_swipe = unpin
    o = make_oracle(b)
    return b, o


def test_unpin_prefers_owned_anchor_outside_selected_pin():
    b, o = setup_unpin()
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True) as proof:
        receipt = o.operation_siren_globe_unpin()
    assert receipt.start == (693,535)
    assert b.swipes == [(693,535,743,485,2000)]
    proof.assert_called_once_with((693,535), (743,485))


@pytest.mark.parametrize('case', [
    'ready', 'easing', 'moving', 'new-anchor', 'stale', 'mixed', 'changed-zone', 'changed-kind',
    'blocked', 'foreign', 'pid', 'missing-panel', 'duplicate-title', 'incomplete', 'missing-proof',
])
def test_en_search_observes_a_settled_pin_before_proving_one_path(case):
    backend, oracle = setup_unpin()
    root = 'root/SVFloatPanel(Clone)/point/line/bg'
    backend.ui['texts'] = [make_text('East Continental Shelf C - Safe Zone', root + '/title/name/subText'),
                           make_text('Secured', root + '/icon/marking/Text')]
    backend.ui['text_count'] = 2
    backend.ui['images'].append(make_image(root, 'bg_safe', dict(left=64, top=161, right=512, bottom=345)))
    backend.ui['image_count'] += 1
    observed = []

    def frame():
        observed.append(True)
        gen = 10 if case == 'stale' else 10 + len(observed)
        _, reader = setup_unpin()
        state = NS(generation=gen + int(case == 'mixed'), snapshot=dict(
            package='other' if case == 'foreign' else oracle.fingerprint.package,
            pid=1235 if case == 'pid' else 1234))
        fresh = replace(oracle.read_ui_state(), generation=gen)
        pin, panel = fresh.images
        title, kind = fresh.texts
        if case == 'changed-zone':
            fresh = replace(fresh, texts=(replace(title, text='Northwest Passage A - Safe Zone'), kind))
        elif case == 'changed-kind':
            fresh = replace(fresh, texts=(title, replace(kind, text='Explorable')))
        elif case == 'missing-panel':
            fresh = replace(fresh, images=(pin,))
        elif case == 'duplicate-title':
            fresh = replace(fresh, texts=(title, kind, title))
        elif case == 'incomplete':
            fresh = replace(fresh, skipped_count=1)
        elif case == 'moving' or (case == 'easing' and len(observed) == 1):
            panel = replace(panel, bounds=replace(panel.bounds, left=160 - gen))
            fresh = replace(fresh, images=(pin, panel))
        reader._blocking_rules = lambda *_: case == 'blocked'
        paths = [((344, 580), (394, 530))] if case == 'new-anchor' else oracle._operation_siren_globe_unpin_targets()[1]
        reader._operation_siren_globe_unpin_targets = lambda: (fresh, paths)
        return reader, state, fresh

    oracle._en_exploration = lambda: NS(verified_pid=1234, active_command='opsi_stronghold',
                                        pending_file_pin=None, bridge=NS(frame=frame))
    oracle._sleep = lambda _: None
    with patch.object(oracle, 'operation_siren_globe_state'), patch.object(
            oracle, 'operation_siren_globe_drag_owned', return_value=case != 'missing-proof') as proof:
        if case in ('ready', 'easing', 'new-anchor'):
            def finish():
                backend.buttons = make_buttons(backend.buttons['buttons'], generation=16)
                backend.ui_sequence = [make_ui([], generation=15), make_ui([], generation=16)]
            backend.on_swipe = finish
            result = oracle.operation_siren_globe_unpin()
            assert len(observed) == {'ready': 1, 'easing': 3, 'new-anchor': 2}[case]
            assert result.start == ((344, 580) if case == 'new-anchor' else (693, 535))
            proof.assert_called_once_with(result.start, result.end)
            assert len(backend.swipes) == 1
        else:
            with pytest.raises(SemanticGateClosed):
                oracle.operation_siren_globe_unpin()
            assert proof.called == (case == 'missing-proof')
            assert not backend.swipes
    assert not backend.taps


def test_english_pin_panel_prefers_the_already_reviewed_opposite_segment():
    b, o = setup_unpin()
    b.ui['globe_geometry']['objects'] = b.ui['globe_geometry']['objects'][:1]
    b.ui['images'].append(make_image('root/SVFloatPanel(Clone)/point/line/bg', 'bg_safe',
        dict(left=64, top=161, right=512, bottom=345)))
    b.ui['image_count'] += 1
    en = 'com.YoStarEN.AzurLane'
    o.fingerprint = replace(o.fingerprint, package=en)
    for part in b.snapshot, b.buttons, b.ui:
        part['package'] = en
    with patch.object(o, 'operation_siren_globe_state'):
        _, paths = o._operation_siren_globe_unpin_targets()
    assert paths[:2] == [((458,475), (408,525)), ((558,375), (608,325))]
    assert not b.swipes


@pytest.mark.parametrize('case', ['unchanged', 'different', 'pid', 'stale', 'cover', 'kind', 'pending',
                                  'skipped', 'truncated'])
def test_unchanged_stronghold_pin_must_be_proven_twice_or_stay_closed(case):
    from alas_headless.oracle.errors import SemanticNavigationPending
    backend, oracle = setup_unpin()
    en = 'com.YoStarEN.AzurLane'
    oracle.fingerprint = replace(oracle.fingerprint, package=en)
    label = NS(text='Secured', active_in_hierarchy=True, active_and_enabled=True, bounds=True, truncated=False,
               path='root/SVFloatPanel(Clone)/point/line/bg/icon/marking/Text')
    before = NS(texts=[label], generation=10, image_truncated=False, skipped_count=0)
    gens = iter((11, 11 if case == 'stale' else 12))
    def frame():
        gen = next(gens)
        selected = NS(zone_name='other' if case == 'different' and gen == 12 else 'target',
                      zone_type='普通海域' if case == 'kind' else '安全海域')
        reader = NS(_blocking_rules=lambda *_: case == 'cover',
                    operation_siren_globe_visible=lambda: True,
                    operation_siren_globe_state=lambda: selected)
        return reader, NS(snapshot=dict(pid=90 if case != 'pid' else 91, package=en),
                          generation=gen), NS(generation=gen, image_truncated=case == 'truncated',
                                              skipped_count=int(case == 'skipped'))
    profile = NS(active_command='opsi_stronghold', pending_file_pin=case == 'pending', verified_pid=90,
                 bridge=NS(frame=frame))
    oracle._en_exploration = lambda: profile
    oracle._operation_siren_globe_zone_name_from_ui = lambda _: 'target'
    oracle._sleep = lambda _: None
    if case == 'unchanged':
        with pytest.raises(SemanticNavigationPending) as exc:
            oracle._check_unchanged_search_pin(before, (1, 1), (2, 2))
        assert exc.value.generation == 12
    else:
        assert oracle._check_unchanged_search_pin(before, (1, 1), (2, 2)) is None
    assert not backend.swipes and not backend.taps


@pytest.mark.parametrize('stage', ['before', 'first', 'settled'])
@pytest.mark.parametrize('change', ['image_truncated', 'skipped_count'])
def test_unpin_cannot_use_an_incomplete_pin_projection_even_with_the_globe_visible(stage, change):
    b, o = setup_unpin()
    o._sleep = lambda _: None
    value = True if change == 'image_truncated' else 1
    original = b.on_swipe
    def incomplete():
        original()
        b.ui_sequence[int(stage == 'settled')][change] = value
    b.on_swipe = incomplete
    if stage == 'before':
        b.ui[change] = value
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True), patch.object(
            o, 'operation_siren_globe_visible', return_value=True):
        with pytest.raises(SemanticGateClosed, match='pin observation is incomplete'):
            o.operation_siren_globe_unpin()
    assert len(b.swipes) == int(stage != 'before')
    assert not b.taps


def test_unpin_rejects_transient_panel_disappearance_after_zone_selection():
    b, o = setup_unpin()
    pin = b.ui['images'][0]
    def select_other_zone():
        b.buttons = make_buttons(b.buttons['buttons'], generation=13)
        b.ui = make_ui([], images=[pin], generation=13)
        b.ui_sequence = [make_ui([], generation=12), b.ui]
    b.on_swipe = select_other_zone
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True):
        with pytest.raises(SemanticGateClosed, match='unpin was not proven'):
            o.operation_siren_globe_unpin()
    assert len(b.swipes) == 1


def test_unpin_checks_next_native_anchor_before_any_input():
    b, o = setup_unpin()
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', side_effect=[False, True]) as proof:
        receipt = o.operation_siren_globe_unpin()
    assert proof.call_args_list[0].args == ((693,535), (743,485))
    assert proof.call_args_list[1].args == ((508,425), (558,375))
    assert receipt.start == (508,425)
    assert b.swipes == [(508,425,558,375,2000)]


def test_unpin_all_native_paths_obscured_has_no_input():
    b, o = setup_unpin()
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=False) as proof:
        with pytest.raises(SemanticGateClosed, match='outside the owned plane'):
            o.operation_siren_globe_unpin()
    assert proof.call_count == 4
    assert b.swipes == []


def test_selected_panel_covers_default_end_reverse_native_path_sends_one_drag():
    b, o = setup_unpin()
    b.ui['globe_geometry']['objects'] = b.ui['globe_geometry']['objects'][:1]
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', side_effect=[False, True]) as proof:
        receipt = o.operation_siren_globe_unpin()
    assert proof.call_args_list[0].args == ((558,375), (608,325))
    assert proof.call_args_list[1].args == ((458,475), (408,525))
    assert receipt.end == (408,525)
    assert b.swipes == [(458,475,408,525,2000)]


def test_only_native_anchor_inside_pin_uses_proven_next_drag_segment():
    b, o = setup_unpin()
    b.ui['globe_geometry']['objects'] = b.ui['globe_geometry']['objects'][:1]
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True) as proof:
        receipt = o.operation_siren_globe_unpin()
    proof.assert_called_once_with((558,375), (608,325))
    assert receipt.start == (558,375)
    assert b.swipes == [(558,375,608,325,2000)]


def test_all_inside_pin_segments_obscured_remain_zero_input():
    b, o = setup_unpin()
    b.ui['globe_geometry']['objects'] = b.ui['globe_geometry']['objects'][:1]
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=False) as proof:
        with pytest.raises(SemanticGateClosed, match='outside the owned plane'):
            o.operation_siren_globe_unpin()
    assert proof.call_count == 4
    assert not b.swipes


def test_unpin_unknown_proof_stops_without_trying_another_anchor():
    b, o = setup_unpin()
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, 'operation_siren_globe_drag_owned',
            side_effect=SemanticGateClosed('malformed proof')) as proof:
        with pytest.raises(SemanticGateClosed, match='malformed proof'):
            o.operation_siren_globe_unpin()
    assert proof.call_count == 1
    assert b.swipes == []


def test_transient_empty_native_anchors_retry_read_before_one_input():
    b,o=setup_unpin();complete=b.ui
    import copy
    transient=copy.deepcopy(complete);transient['globe_geometry']['objects']=[]
    b.ui_sequence=[transient,complete]
    with patch.object(o,'operation_siren_globe_state'), patch.object(
            o,'operation_siren_globe_drag_owned',return_value=True):
        receipt=o.operation_siren_globe_unpin()
    assert receipt.start==(693,535)
    assert len(b.swipes)==1


def test_persistent_absent_anchors_remain_closed_without_input():
    b,o=setup_unpin();b.ui['globe_geometry']['objects']=[]
    with patch.object(o,'operation_siren_globe_state'), patch.object(
            o,'operation_siren_globe_drag_owned') as proof:
        with pytest.raises(SemanticGateClosed,match='no unobscured typed plane target'):
            o.operation_siren_globe_unpin()
    proof.assert_not_called()
    assert not b.swipes


def test_loading_after_anchor_read_reproves_whole_preparation_before_one_input():
    b, o = setup_unpin()
    from alas_headless.oracle.blockers import DEFAULT_BLOCKERS
    loading = next(rule for rule in DEFAULT_BLOCKERS if rule.blocker_id == 'loading')
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, '_blocking_rules', side_effect=[[loading], [], [], []]), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True) as proof:
        receipt = o.operation_siren_globe_unpin()
    assert receipt.start == (693, 535)
    proof.assert_called_once()
    assert len(b.swipes) == 1


def test_persistent_foreign_foreground_preparation_never_proves_path_or_inputs():
    b, o = setup_unpin()
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, '_foreground_component', return_value='unrelated.package/Activity'), patch.object(
            o, 'operation_siren_globe_drag_owned') as proof:
        with pytest.raises(SemanticGateClosed, match='top-resumed'):
            o.operation_siren_globe_unpin()
    proof.assert_not_called()
    assert not b.swipes


def test_loading_after_complete_drag_proof_remains_zero_input():
    b, o = setup_unpin()
    from alas_headless.oracle.blockers import DEFAULT_BLOCKERS
    loading = next(rule for rule in DEFAULT_BLOCKERS if rule.blocker_id == 'loading')
    with patch.object(o, 'operation_siren_globe_state'), patch.object(
            o, '_blocking_rules', side_effect=[[], [loading]]), patch.object(
            o, 'operation_siren_globe_drag_owned', return_value=True):
        with pytest.raises(SemanticGateClosed, match='changed after unpin drag proof'):
            o.operation_siren_globe_unpin()
    assert not b.swipes


@pytest.mark.parametrize('case', [
    'loading', 'guild-message', 'long', 'late-clear', 'changed', 'moved', 'foreign', 'stale',
    'input', 'other', 'both', 'unknown-with-loading', 'post-proof',
])
def test_en_pin_cover_discards_old_geometry_and_diagnoses_without_input(case):
    from alas_headless.oracle.contracts import BlockerRule
    from alas_headless.oracle.errors import SemanticInputBlocked
    backend, oracle = setup_unpin()
    root = 'root/SVFloatPanel(Clone)/point/line/bg'
    backend.ui['texts'] = [make_text('NA Ocean SW Sector B - Safe Zone', root + '/title/name/subText'),
                           make_text('Secured', root + '/icon/marking/Text')]
    backend.ui['text_count'] = 2
    backend.ui['images'].append(make_image(root, 'bg_safe', dict(left=64, top=161, right=512, bottom=345)))
    backend.ui['image_count'] = 2
    observed, proved = [], []
    live = oracle.read_state()
    initial = oracle.read_ui_state()
    known = BlockerRule('loading', '/UIOverlay/Loading(Clone)')
    notice = BlockerRule('guild-message', '/GuildMsgBoxUI(Clone)/')
    unexpected = BlockerRule('other', '/Other/')
    profile = NS(verified_pid=1234, active_command='opsi_stronghold', pending_file_pin=None)

    def frame():
        number = len(observed) + 1
        gen = 10 + number
        _, reader = setup_unpin()
        state = replace(live, generation=gen)
        fresh = replace(initial, generation=gen)
        rules = ()
        if number == 1 or (case == 'late-clear' and number < 4) or case == 'long':
            rules = {
                'guild-message': (notice,), 'both': (known, notice), 'other': (unexpected,),
                'unknown-with-loading': (known, unexpected), 'post-proof': (),
            }.get(case, (known,))
        if number == 2:
            if case == 'changed':
                fresh = replace(fresh, texts=(replace(fresh.texts[0], text='Caribbean Sea B'), fresh.texts[1]))
            elif case == 'foreign':
                state = replace(state, snapshot={**state.snapshot, 'pid': 7777})
            elif case == 'stale':
                state, fresh = replace(state, generation=11), replace(fresh, generation=11)
            elif case == 'input':
                oracle._mark_input_dispatched()
        reader._blocking_rules = lambda *_: rules
        def paths():
            assert not rules
            proved.append(gen)
            anchors = [((344, 580), (394, 530))]
            if case == 'moved' and number >= 3:
                anchors = [((693, 535), (743, 485))]
            if case == 'post-proof':
                anchors = oracle._operation_siren_globe_unpin_targets()[1]
            return fresh, anchors
        reader._operation_siren_globe_unpin_targets = paths
        observed.append(state)
        return reader, state, fresh

    def drag_proof(*_):
        if case == 'post-proof':
            backend.buttons['buttons'].append(make_button('loading', 'root/UIOverlay/Loading(Clone)'))
            backend.buttons['button_count'] += 1
        return True

    profile.bridge = NS(frame=frame)
    oracle._en_exploration = lambda: profile
    oracle._sleep = lambda _: None
    with patch.object(oracle, 'operation_siren_globe_state'), patch.object(
            oracle, 'operation_siren_globe_drag_owned', side_effect=drag_proof) as proof:
        if case in ('loading', 'guild-message', 'both', 'moved'):
            def finish():
                backend.buttons = make_buttons(backend.buttons['buttons'], generation=16)
                backend.ui_sequence = [make_ui([], generation=15), make_ui([], generation=16)]
            backend.on_swipe = finish
            result = oracle.operation_siren_globe_unpin()
            assert proved == ([12, 13, 14] if case == 'moved' else [12, 13])
            assert result.start == ((693, 535) if case == 'moved' else (344, 580))
            proof.assert_called_once_with(result.start, result.end)
            assert len(backend.swipes) == 1
        elif case in ('other', 'unknown-with-loading', 'long', 'late-clear', 'post-proof'):
            with pytest.raises(SemanticInputBlocked) as rejected:
                oracle.operation_siren_globe_unpin()
            error = rejected.value
            assert error.semantic_id == 'os/globe/zone/unpin'
            assert error.observed_state.generation == error.generation and error.blockers
            if case in ('other', 'unknown-with-loading'):
                assert 'other' in error.blockers and len(observed) == 1
            if case == 'late-clear':
                assert proved == [14] and error.generation == 13
            assert proof.called == (case == 'post-proof') and not backend.swipes
        else:
            with pytest.raises(SemanticGateClosed) as error:
                oracle.operation_siren_globe_unpin()
            assert not isinstance(error.value, SemanticInputBlocked)
            assert not proof.called and not backend.swipes
    assert not backend.taps


@pytest.mark.parametrize('change', ['recover', 'loading', 'guild', 'reappear', 'scene', 'no-advance',
                                     'selection', 'owner', 'other-input', 'moved', 'path', 'partial'])
def test_en_cover_between_source_projection_and_live_unpin_check_requires_two_new_anchors(change):
    from alas_headless.oracle.errors import SemanticInputBlocked
    backend, oracle = setup_unpin()
    root = 'root/SVFloatPanel(Clone)/point/line/bg'
    backend.ui['texts'] = [make_text('NA Ocean SE Sector C - Safe Zone', root + '/title/name/subText'),
                           make_text('Secured', root + '/icon/marking/Text')]
    backend.ui['text_count'] = 2
    backend.ui['images'].append(make_image(root, 'bg_safe', dict(left=64, top=161, right=512, bottom=345)))
    backend.ui['image_count'] += 1
    initial = oracle.read_state()
    source = oracle.read_ui_state()
    first = [((693, 535), (743, 485))]
    current = [((344, 580), (394, 530))]
    covered = (NS(blocker_id='guild-message' if change == 'guild' else 'loading'),)
    seen = []
    profile = NS(verified_pid=1234, active_command='opsi_stronghold', pending_file_pin=None)

    def frame():
        cycle = len(seen) + 1
        gen = 10 if change == 'no-advance' else 10 + cycle
        seen.append(gen)
        state = replace(initial, generation=gen, scene_handle=initial.scene_handle + (change == 'scene'))
        ui = replace(source, generation=gen)
        if change == 'partial':
            ui = replace(ui, image_truncated=True)
        if change == 'selection':
            ui = replace(ui, texts=(replace(ui.texts[0], text='Another zone'), ui.texts[1]))
        if change == 'owner':
            profile.pending_file_pin = object()
        if change == 'other-input':
            oracle._mark_input_dispatched()
        blockers = covered if change == 'loading' or (change == 'reappear' and cycle == 2) else ()
        anchors = first if change == 'moved' and cycle == 1 else current
        reader = NS(_blocking_rules=lambda *_: blockers,
                    _operation_siren_globe_unpin_targets=lambda: (ui, anchors))
        return reader, state, ui
    profile.bridge = NS(frame=frame)
    oracle._en_exploration = lambda: profile
    oracle._blocking_rules = lambda *_: () if seen else covered
    oracle._operation_siren_globe_unpin_targets = lambda: (source, first)

    def finish():
        backend.buttons = make_buttons(backend.buttons['buttons'], generation=21)
        backend.ui_sequence = [make_ui([], generation=20), make_ui([], generation=21)]
    backend.on_swipe = finish
    with patch.object(oracle, 'operation_siren_globe_drag_owned', return_value=change != 'path') as proof:
        if change in ('recover', 'guild', 'reappear', 'moved'):
            result = oracle.operation_siren_globe_unpin()
            assert len(seen) == {'moved': 3, 'reappear': 4}.get(change, 2)
            assert len(backend.swipes) == 1 and result.start == current[0][0]
            proof.assert_called_once_with(*current[0])
        else:
            with pytest.raises(SemanticInputBlocked if change == 'loading' else SemanticGateClosed):
                oracle.operation_siren_globe_unpin()
            assert not backend.swipes
    assert not backend.taps
