import pytest
from alas_headless import SemanticGateClosed
from alas_headless.adapter.frame import _FrameBoundSemanticOracle
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_ui, make_text, make_oracle,
)


def books():
    page = 'root/Overlay/UIMain/NewNavalTacticsLessonPage(Clone)/'
    item = page + 'items/scorll/content/item'
    backend = FakeBackend([make_button('confirm_btn',page+'confirm_btn'),
                           make_button('cancel_btn',page+'cancel_btn')])
    bounds = dict(left=300,top=180,right=500,bottom=450)
    image = make_image(item,'item',bounds)
    image.update(raycast_target=True,raycast_top=True)
    backend.ui = make_ui([make_text('3',item+'/icon_bg/count',bounds),
                          make_text('EXP200%',item+'/addition',bounds)],
        images=[image,make_image(item+'/icon_bg/icon','16024',bounds),
                make_image(item+'/selected','selected',bounds)])
    return backend, make_oracle(backend)


def test_live_projection_race_re_reads_complete_view_without_input():
    backend, oracle = books()
    backend.ui['generation'] = 13
    sleeps = []
    def publish(_):
        sleeps.append(True)
        assert backend.taps == [] and oracle.input_dispatch_count == 0
        backend.snapshot['generation'] = backend.buttons['generation'] = 14
        backend.ui['generation'] = 14
        backend.ui['images'].reverse()
        backend.snapshot['extra_metadata'] = 'additive update'
    oracle._sleep = publish
    result = oracle.tactical_books()
    assert result[0].item_id == '16024' and result[0].count == 3
    assert len(sleeps) == 1
    assert backend.taps == [] and oracle.input_dispatch_count == 0


@pytest.mark.parametrize('case', ['persistent-race','foreign','stale','ambiguous','covered'])
def test_bounded_complete_retry_never_accepts_unsafe_book_input(case):
    backend, oracle = books()
    if case == 'persistent-race': backend.ui['generation'] = 13
    elif case == 'foreign': backend.snapshot['package'] = 'unrelated.package'
    elif case == 'stale': backend.snapshot['age_ms'] = 100000
    elif case == 'ambiguous':
        backend.ui['images'].append(dict(backend.ui['images'][1]))
        backend.ui['image_count'] += 1
    else: backend.ui['images'][0]['raycast_top'] = False
    sleeps = []
    oracle._sleep = lambda _: sleeps.append(True)
    with pytest.raises(SemanticGateClosed): oracle.click_tactical_book(0)
    assert len(sleeps) == 3
    assert backend.taps == [] and oracle.input_dispatch_count == 0


def test_immutable_frame_projection_is_not_re_read_or_slept():
    backend, original = books()
    backend.ui['generation'] = 13
    sleeps = []
    oracle = _FrameBoundSemanticOracle(backend.request, backend.foreground_component,
        backend.tap, original.fingerprint, sleep=lambda _: sleeps.append(True),frame_guard=lambda:None)
    with pytest.raises(SemanticGateClosed,match='not coherent'): oracle.tactical_books()
    assert sleeps == [] and backend.taps == []


@pytest.mark.parametrize('case', [
    'mounted', 'blank', 'stalled', 'missing', 'unknown', 'ambiguous', 'skipped', 'truncated', 'blocked',
])
def test_lease_waits_only_for_a_missing_lesson_icon_on_a_new_frame(case, monkeypatch):
    from types import SimpleNamespace
    from alas_headless import AlasSemanticAdapter
    from alas_headless.adapter.semantic.session_tasks import SessionTasksPorts
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred

    b, live = books()
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.sleep', lambda _: None)
    images = b.ui['images']
    saved = images[1].copy()
    if case == 'unknown':
        images[1]['sprite'] = 'unrecognised'
    elif case == 'blank':
        images[1]['sprite'] = ''
    elif case == 'ambiguous':
        images.append(dict(saved))
    else:
        images.pop(1)
    b.ui['image_count'] = len(images)
    b.ui['image_truncated'] = case == 'truncated'
    b.ui['skipped_count'] = int(case == 'skipped')
    frames = []
    def reader():
        return _FrameBoundSemanticOracle(b.request, b.foreground_component, b.tap, live.fingerprint,
                                         frame_guard=lambda: None)
    def refresh():
        frames.append(1)
        if case != 'stalled':
            for part in b.ui, b.snapshot, b.buttons:
                part['generation'] += 1
        if case == 'blocked':
            b.buttons['buttons'].append(make_button('x','OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/x'))
            b.buttons['button_count'] += 1
        if len(frames) == 2 and case in ('mounted', 'blank', 'stalled'):
            if case == 'blank':
                images[1] = saved
            else:
                images.insert(1, saved)
            b.ui['image_count'] = len(images)
    adapter = AlasSemanticAdapter(live, lambda: None, frame_observation_oracle=reader)
    adapter.begin_tactical()
    session = SimpleNamespace(open=lambda: adapter, refresh_frame=refresh)
    if case in ('mounted', 'blank'):
        result = SessionTasksPorts.tactical_books(session)
        assert len(frames) == 2
        assert [(v.item_id, v.count, v.selected) for v in result] == [('16024', 3, True)]
    elif case in ('blocked', 'missing', 'stalled'):
        with pytest.raises(AlasSemanticActionDeferred):
            SessionTasksPorts.tactical_books(session)
        assert len(frames) == (1 if case == 'blocked' else 10)
    else:
        with pytest.raises(SemanticGateClosed):
            SessionTasksPorts.tactical_books(session)
        assert not frames
    assert not b.taps
