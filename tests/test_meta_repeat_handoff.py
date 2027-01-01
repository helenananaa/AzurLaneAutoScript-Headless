"""An acknowledged META award can lead to a duplicate-ship result via Loading."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticSession, SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module


def result(case='valid'):
    sync = 'UICamera/Canvas/UIOrigin/MetaCharacterSynUI(Clone)/'
    row = sync + 'TaskPanel/Scroll/Viewport/Content/TaskTpl(Clone)/'
    ship = 'OverlayCamera/Overlay/UIMain/NewShipUI(Clone)/shake_panel/'
    badge = ship + 'rarity/MetaRepeat'
    b = FakeBackend([
        dict(make_button('click', ship + 'click', bounds=dict(left=0, top=0, right=1280, bottom=720),
                         raycast_top=None), instance_id=1),
        dict(make_button('BtnGetMore', sync + 'TaskPanel/BtnGetMore', raycast_top=None), instance_id=2),
    ])
    texts = [make_text('1', badge + '/Count'), make_text('X', badge + '/Symbol'),
             make_text('Ship META', ship + 'ship_type/name_bg/mask/Text'),
             make_text('Other' if case == 'name' else 'Ship META', ship + 'dialogue/bg/name'),
             make_text('Destroyer', ship + 'dialogue/bg/type'), make_text('Welcome', ship + 'dialogue/Text'),
             make_text('100', sync + 'PTPanel/Count/NumText'), make_text('100', row + 'PT/Count/NumText'),
             make_text('1', row + 'Target/IndexText')]
    images = [make_image(sync + 'TaskPanel/BtnGetMore', 'btn_getall'),
              make_image(badge, 'meta_repeat'), make_image(badge + '/Icon', '21068'),
              make_image(badge + '/Special', 'other' if case == 'special' else 'meta_repeat_special'),
              make_image(ship + 'dialogue/bg', 'liaotian04')]
    if case != 'unclaimed':
        images += [make_image(row + 'GotMask', ''), make_image(row + 'Info/AwardInfo/Award/Tag/Got', 'tag_got')]
    b.ui = make_ui(texts, images=images)
    if case == 'truncated':
        b.ui['image_truncated'] = True
    return b, make_oracle(b)


@pytest.mark.parametrize('case', ['valid', 'special', 'name', 'unclaimed', 'truncated', 'expired', 'foreign'])
def test_meta_wait_has_no_authority_to_press_another_control(case):
    backend, reader = result(case)
    a = AlasSemanticAdapter(reader, lambda: None)
    a.begin_meta_assist()
    close = NS(generation=4, semantic_id='reward/award-info/close')
    a._remember_meta_reward_close(close)
    state = NS(generation=7, buttons=[NS(active_in_hierarchy=True, path='OverlayCamera/Overlay/UIOverlay/Loading(Clone)')])
    loading = NS(read_state=lambda: state, observation_target_present=lambda _: False,
                 meta_character_sync_page_visible=lambda: True,
                 _blocking_rules=lambda *_: [NS(blocker_id='loading')])
    a._fresh_input_oracle = Mock(return_value=reader)
    if case == 'expired':
        a._meta_reward_close_until = 0
    if case == 'foreign':
        reader._mark_input_dispatched()
    if case == 'valid':
        assert a._ack_meta_reward_return(loading) is close
        assert a._ack_meta_reward_return(reader) is None
    elif case in ('expired', 'foreign'):
        assert a._ack_meta_reward_return(loading) is None
        a._fresh_input_oracle.assert_not_called()
    else:
        with pytest.raises(SemanticGateClosed):
            a._ack_meta_reward_return(loading)
    assert not backend.taps and not backend.swipes


@pytest.mark.parametrize('case', ['valid', 'changed', 'special', 'unclaimed', 'name'])
def test_two_stable_complete_repeat_results_allow_only_restart(monkeypatch, case):
    b, reader = result(case)
    runtime = NS(package=b.snapshot['package'], component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)

    def step(_):
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['generation'] += 1
        if case == 'changed':
            b.buttons['buttons'][0]['instance_id'] += 5

    monkeypatch.setattr(module, 'time', NS(sleep=step, monotonic=Mock(side_effect=[0, 13])))
    if case == 'valid':
        report = module.verify_running_client(runtime, session, handle.pid)
        assert report['mode'] == 'restart' and report['reason'] == 'inherited-meta-repeat'
    else:
        with pytest.raises((SemanticGateClosed, RuntimeError)):
            module.verify_running_client(runtime, session, handle.pid)
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('server', ['cn', 'en'])
def test_original_meta_sync_passes_claimed_repeat_to_the_ship_handler(server):
    """Exercise ALAS' real end checks before and after the topmost ship result."""
    from dataclasses import replace
    from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
    from tests.test_alas_config_branch_compatibility import method

    b, reader = result()
    if server == 'en':
        b.foreground = COMPONENT
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['package'] = PACKAGE
        reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    adapter = AlasSemanticAdapter(reader, lambda: None)
    adapter.begin_meta_assist()
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.adapter = adapter
    session.open = lambda: adapter
    session._combat_result_action_oracle = lambda _: reader
    session._arm_combat_result_transition = Mock()

    def reveal_sync():
        # The claimed panel moves from UIOrigin to UIMain when NewShip closes.
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['generation'] += 1
            for key in ('images', 'texts', 'buttons'):
                if key in doc:
                    doc[key] = [v for v in doc[key] if '/NewShipUI(Clone)/' not in v['path']]
                    doc[key[:-1] + '_count'] = len(doc[key])
                    for v in doc[key]:
                        v['path'] = v['path'].replace('UICamera/Canvas/UIOrigin/', 'OverlayCamera/Overlay/UIMain/')

    b.on_tap = reveal_sync
    controls = {name: NamedButton(name) for name in (
        'REWARD_ENTER', 'SYNC_ENTER', 'SYNC_ENTER2', 'GET_SHIP', 'NEW_SHIP', 'SYNC_REWARD_NOTICE', 'SYNC_TAP')}
    receive = method('module/meta_reward/meta_reward.py', 'BeaconReward', 'meta_sync_receive', **controls)
    ship = method('module/combat/combat.py', 'Combat', 'handle_get_ship', **controls)
    actions = []

    def appear_then_click(button, **kwargs):
        if not session.appear(button):
            return False
        actions.append(session.click(button).semantic_id)
        return True

    frames = iter([None])  # Only one observation after the acknowledgement.
    host = NS(config=NS(SERVER=server), appear=lambda button, **kw: session.appear(button),
              appear_then_click=appear_then_click, handle_popup_confirm=lambda *_: False,
              handle_get_items=lambda: False, handle_get_ship=lambda: ship(host),
              device=NS(screenshot=lambda: next(frames)))
    assert receive(host)
    assert actions == ['reward/new-ship/continue']
    assert len(b.taps) == 1 and not b.swipes


def archive(generation, *, loading=False, change=None):
    from dataclasses import replace
    from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
    from tests.semantic_support.observer_fixtures import make_buttons

    b, reader = result()
    base = 'UICamera/Canvas/UIMain/WorldBossUI(Clone)/pages/ArchivesWorldBossListUI(Clone)/'
    root = base + 'main/award/'
    row = root + 'scrollrect/conent/'
    earlier, later = row + '37/', row + '38/'
    buttons = [dict(make_button('back', base + 'blur_panel/adapt/top/back', raycast_top=None),
                    instance_id=-3 if change == 'back' else -2)]
    if loading:
        buttons.append(dict(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'),
                            instance_id=-4))
    else:
        buttons.append(b.buttons['buttons'][0])
    texts = [make_text('29500', root + 'pt/Text'), make_text('Synchronization Progress', root + 'pt/label'),
             make_text('Sync Pt(29500/70000)', base + 'main/list/scrollrect/content/0/underway/label'),
             make_text('27000', earlier + 'point/text'), make_text('Claimed', earlier + 'got'),
             make_text('29000' if change == 'threshold' else '30000', later + 'point/text')]
    images = [make_image(root + 'pt/icon', '21912'), make_image(earlier + 'item/mask/Got', 'item_tag_got'),
              make_image(later + 'item/mask/Lock', 'item_tag_lock'),
              dict(make_image(root + 'get_all', 'get_all'), active_in_hierarchy=change == 'available',
                   active_and_enabled=change == 'available')]
    if change == 'missing':
        images.pop()
    if change == 'foreign':
        buttons.append(make_button('ok', 'Other/confirm'))
    if change == 'active':
        texts.append(make_text('Claim', earlier + 'get'))
    if not loading:
        texts.extend(t for t in b.ui['texts'] if '/NewShipUI(Clone)/' in t['path'])
        images.extend(i for i in b.ui['images'] if '/NewShipUI(Clone)/' in i['path'])
    b.buttons = make_buttons(buttons)
    b.ui = make_ui(texts, images=images)
    b.foreground = COMPONENT
    for doc in (b.snapshot, b.buttons, b.ui):
        doc.update(package=PACKAGE, generation=generation)
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, reader


@pytest.mark.parametrize('change', [None, 'missing', 'available', 'active', 'threshold', 'foreign', 'back'])
def test_en_dossier_return_never_dispatches_a_duplicate_item_close(change):
    first, loading = archive(10, loading=True)
    last, reader = archive(12, change=change)
    adapter = AlasSemanticAdapter(loading, lambda: None)
    adapter.begin_meta_beacon()
    prior = NS(semantic_id='reward/award-info/close', generation=9)
    adapter._remember_meta_reward_close(prior)
    adapter._fresh_input_oracle = Mock(side_effect=(loading, reader))
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.adapter = adapter
    session.open = lambda: adapter
    session._combat_result_action_oracle = lambda _: loading
    session.refresh_frame = lambda: NS(frame_id=1)
    session._frame_clock = NS(borrow=Mock())
    adapter._require_frame_observation_oracle = lambda: loading
    if change is None:
        assert session.click(NamedButton('GET_ITEMS_1')) is prior
        assert adapter._meta_reward_close_receipt is None
        adapter = AlasSemanticAdapter(reader, lambda: None)
        adapter.begin_meta_beacon()
        session.adapter = adapter
        assert not session.appear(NamedButton('DOSSIER_REWARD_RECEIVE'))
        assert not session.appear(NamedButton('GET_ITEMS_1'))
        assert session.appear(NamedButton('GET_SHIP'))
    else:
        with pytest.raises(SemanticGateClosed):
            session.click(NamedButton('GET_ITEMS_1'))
    assert not first.taps and not last.taps and not first.swipes and not last.swipes


@pytest.mark.parametrize('change', [None, 'back', 'available', 'threshold', 'missing', 'foreign'])
def test_inherited_en_dossier_repeat_is_for_stable_restart_only(monkeypatch, change):
    first, old = archive(12)
    last, new = archive(14, change=change)
    runtime = NS(package=first.snapshot['package'], component=first.foreground)
    handle = NS(pid=first.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=old))
    frames = [(r, r.read_state(), r.read_ui_state()) for r in (old, new)]
    bridge = NS(pid=handle.pid, frame=Mock(side_effect=frames), verify_environment=Mock())
    en = NS(native_schedule=True, bridge=bridge, server='en')
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    if change is None:
        report = module.verify_running_client(runtime, session, handle.pid, en_profile=en)
        assert report['mode'] == 'restart' and report['reason'] == 'inherited-meta-repeat'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid, en_profile=en)
    assert not first.taps and not last.taps
