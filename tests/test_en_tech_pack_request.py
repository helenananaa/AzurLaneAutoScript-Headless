"""Offline EN storage sequence adapted from retained native inventory fixtures."""
from copy import deepcopy

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.oracle.en_inventory import RETIRE
from alas_headless.oracle.en_tech_pack import EQUIPMENT_ROOT, ROOT, inherited_gear, quantity
from tests.test_en_tech_pack_information import DESCRIPTION, grid, panel, verify_startup
from tests.test_game_tips_loading_presence import host
from tests.test_storage_box_native_request import native


def publish(b, source, generation):
    pid, package = b.snapshot['pid'], b.snapshot['package']
    for field in ('snapshot', 'buttons', 'ui'):
        doc = deepcopy(getattr(source, field))
        doc.update(pid=pid, package=package, generation=generation)
        setattr(b, field, doc)


def amount_page(n=1, change=None):
    b, _, _ = host(fixture='storage-box-amount-r38.json')
    root = ROOT + 'operate/'
    labels = {
        'actions/confirm_button/label': 'Confirm',
        'actions/cancel_button/label': 'Cancel',
        'got/panel_bg/list/item/IconTpl/name': 'Random Gear',
        'got/panel_bg/list/item/IconTpl/icon_bg/count': str(n),
        'got/top_bar/got_text': 'Will get:',
        'count/number_panel/InputField/Text': str(n),
        'count/image_text': 'Amount used:',
        'item/display_panel/desc/Text': DESCRIPTION,
        'item/display_panel/name_container/name/Text': 'T1 Eagle Tech Pack',
        'item/left/own/label': 'Owned:',
        'item/left/own/Text': str(3301 - n),
        'item/top_bar/imformation/title': 'Info',
    }
    if change == 'compose':
        labels['count/image_text'] = 'Amount composed:'
    if change == 'preview':
        labels['item/left/own/Text'] = str(3300 - n)
    if change == 'description':
        labels['item/display_panel/desc/Text'] = DESCRIPTION.replace('Eagle', 'Royal')
    if change == 'result':
        labels['got/panel_bg/list/item/IconTpl/icon_bg/count'] = str(n + 1)
    for entry in b.ui['texts']:
        key = entry['path'].removeprefix(root)
        if key in labels:
            entry['text'] = labels[key]
        if entry['path'].endswith('/item_grid/311/bg/name'):
            entry['text'] = 'T1 Eagle T..'
        if entry['path'].endswith('/item_grid/311/bg/icon_bg/count'):
            entry['text'] = '3301'
    for btn in b.buttons['buttons']:
        if btn['name'] == '311':
            btn['instance_id'] = -43370 if change != 'different-cell' else -101
        if btn['path'].startswith(root + 'actions/'):
            btn['raycast_top'] = change != 'blocked'
            if change == 'new-panel':
                btn['instance_id'] -= 700
    for img in b.ui['images']:
        if img['path'].startswith(root + 'count/number_panel/'):
            img['raycast_top'] = change != 'no-hit'
        if img['path'] == root + 'got/panel_bg/list/item/IconTpl/icon_bg/icon':
            img['sprite'] = 'wrong' if change == 'foreign-item' else '53996'
    return b


def equipment_page(n, confirmation=False, change=None):
    b, _, _ = host(fixture=('storage-box-destroy-r46.json' if confirmation else 'storage-box-equipment-r41.json'))
    for text in b.ui['texts']:
        name = text['path'].removeprefix(EQUIPMENT_ROOT)
        if name == text['path']:
            continue
        text['text'] = RETIRE.get(text['text'], text['text'])
        if name.endswith('/name'):
            text['text'] = 'Coins'
        if name.endswith('got/title'):
            text['text'] = 'Other' if change == 'wrong-preview' else ' ' if change == 'missing-title' else 'Will get:'
        if name == 'main/title/Text' and change == 'wrong-gear':
            text['text'] = 'Select gear'
        if name.endswith('/icon_bg/count'):
            text['text'] = str(n)
        if name.endswith('/selected/reduce/Text'):
            text['text'] = '1' if change == 'partial' else str(n)
    for btn in b.buttons['buttons']:
        if btn['path'].endswith(('/main/ok_btn', '/destroy_confirm/actions/destroy_button')):
            btn['raycast_top'] = True
    if change == ('other-reward' if confirmation else 'higher-rarity'):
        for img in b.ui['images']:
            if img['path'].startswith(EQUIPMENT_ROOT) and img['path'].endswith('/icon_bg'):
                img['sprite'] = 'bg4'
            if img['path'].startswith(EQUIPMENT_ROOT) and img['path'].endswith('/icon_bg/icon'):
                img['sprite'] = 'diamond'
    return b


def progress_notification(page):
    prefix = 'OverlayCamera/Overlay/UIOverlay/ToastUI(Clone)/container/crusing_pt_tpl(Clone)/'
    for path, text in [('info/pt', '+60'), ('info/name', 'Progress Pts')]:
        page.ui['texts'].append(dict(page.ui['texts'][0], path=prefix + path, text=text))
    for path, sprite in [('PointIcon', 'battlepass_pt'), ('BG', 'bg')]:
        page.ui['images'].append(dict(page.ui['images'][0], path=prefix + path, sprite=sprite))
    page.ui.update(text_count=len(page.ui['texts']), image_count=len(page.ui['images']))
    return page


def test_inherited_selection_is_a_read_only_restart_identity():
    b, r, _ = grid()
    def key(page, generation):
        publish(b, page, generation)
        return inherited_gear(r, r.read_state(), r.read_ui_state())

    before = key(equipment_page(8), 2600)
    assert before and key(equipment_page(8), 2602) == before
    assert key(equipment_page(7), 2604) != before
    assert not key(equipment_page(8, change='higher-rarity'), 2605)
    assert not key(equipment_page(8, change='partial'), 2606)
    assert not key(progress_notification(equipment_page(8)), 2607)
    assert not key(equipment_page(8, confirmation=True), 2608)
    assert not b.taps


@pytest.mark.parametrize('case', ['stable', 'changed-stack', 'same-generation', 'toast', 'destroy'])
def test_selection_can_only_restart_with_two_matching_frames(monkeypatch, case):
    b, first, _ = grid()
    c, second, _ = grid()
    publish(b, equipment_page(8), 2600)
    after = equipment_page(7 if case == 'changed-stack' else 8, confirmation=case == 'destroy')
    if case == 'toast':
        progress_notification(after)
    publish(c, after, 2600 if case == 'same-generation' else 2602)
    if case == 'stable':
        report = verify_startup(monkeypatch, first, second)
        assert report['mode'] == 'restart' and report['inherited'] == 'storage-gear-selection'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            verify_startup(monkeypatch, first, second)
    assert not b.taps and not c.taps


@pytest.mark.parametrize('case', [
    'ok', 'partial', 'higher-rarity', 'other-reward', 'missing-title', 'new-panel', 'different-cell',
    'wrong-preview', 'wrong-gear', 'progress-toast', 'unknown-toast',
    'rewards', 'foreign-input', 'superseded-reward', 'stale-reward', 'same-gear-frame', 'lost-reward',
])
def test_approved_quantity_handoff(monkeypatch, case):
    from alas_headless.oracle import en_inventory
    monkeypatch.setattr(en_inventory, 'native_schedule', lambda: True)
    b, r, a = grid()
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: a
    a._fresh_input_oracle = lambda: r
    with native(a) as counts:
        candidate = session.storage_box_candidate(1).for_requested_quantity(8)
        assert candidate.slot == '311'
        publish(b, grid()[0], 1920)
        assert session.click(candidate).semantic_id == 'storage/material/inspect/311'
        publish(b, panel()[0], 2476)
        assert a.appear('BOX_USE')
        publish(b, panel()[0], 2480)
        a.click('BOX_USE')
        publish(b, amount_page(), 2500)
        assert session.storage_box_amount_quantity() == 1
        for i in range(2, 9):
            a.click('AMOUNT_PLUS')
            publish(b, amount_page(i), 2500 + i)
        assert session.storage_box_amount_quantity() == 8
        if case in ('new-panel', 'different-cell'):
            publish(b, amount_page(8, case), 2509)
            with pytest.raises(SemanticGateClosed):
                a.click('BOX_AMOUNT_CONFIRM')
            assert not counts and len(b.taps) == 9
            return
        assert a.click('BOX_AMOUNT_CONFIRM').quantity == 8
        if case in ('rewards', 'foreign-input', 'superseded-reward', 'stale-reward',
                    'progress-toast', 'unknown-toast',
                    'same-gear-frame', 'lost-reward'):
            award = host(fixture='storage-equipment-disassembly-award-20261027.json')[0]
            publish(b, award, 2508 if case == 'stale-reward' else 2590)
            if case == 'foreign-input':
                r.click('reward/award-info/close')
                publish(b, award, 2591)
            if case in ('stale-reward', 'foreign-input'):
                before = len(b.taps)
                with pytest.raises(SemanticGateClosed):
                    a.click('MATERIAL_ENTER')
                assert len(b.taps) == before
                return
            assert a.appear('GET_ITEMS_1')
            if case == 'lost-reward':
                click = r.click

                def lost(target):
                    click(target)
                    raise RuntimeError('lost reply')

                monkeypatch.setattr(r, 'click', lost)
                with pytest.raises(RuntimeError, match='lost reply'):
                    a.click('MATERIAL_ENTER')
                monkeypatch.setattr(r, 'click', click)
                with pytest.raises(SemanticGateClosed):
                    a.click('MATERIAL_ENTER')
                assert len(b.taps) == 11
                return
            assert a.click('MATERIAL_ENTER').semantic_id == 'reward/award-info/close'
            assert not a.appear('GET_ITEMS_1')
            with pytest.raises(SemanticGateClosed):
                a.click('MATERIAL_ENTER')
            if case in ('progress-toast', 'unknown-toast'):
                notice = progress_notification(equipment_page(8))
                if case == 'unknown-toast':
                    notice.ui['texts'][-1]['text'] = 'Unknown'
                publish(b, notice, 2595)
                if case == 'progress-toast':
                    for name in ('BOX_USE', 'EQUIP_CONFIRM', 'EQUIP_CONFIRM_2'):
                        assert not a.appear(name)
                else:
                    with pytest.raises(SemanticGateClosed):
                        a.appear('BOX_USE')
                with pytest.raises(SemanticGateClosed):
                    a.click('EQUIP_CONFIRM')
                assert len(b.taps) == 11 and counts == {'storage.box_use': 8}
                if case == 'unknown-toast':
                    return
            if case == 'superseded-reward':
                r.click('reward/award-info/close')
            if case in ('same-gear-frame', 'superseded-reward'):
                publish(b, equipment_page(8), 2590 if case == 'same-gear-frame' else 2592)
                before = len(b.taps)
                with pytest.raises(SemanticGateClosed):
                    a.click('EQUIP_CONFIRM')
                assert counts == {'storage.box_use': 8} and len(b.taps) == before
                return
        publish(b, equipment_page(8, change=case), 2600)
        if case in ('partial', 'higher-rarity', 'wrong-gear'):
            with pytest.raises(SemanticGateClosed):
                a.click('EQUIP_CONFIRM')
            assert counts == {'storage.box_use': 8} and len(b.taps) == 10
            return
        assert a.appear('EQUIP_CONFIRM')
        assert a.click('EQUIP_CONFIRM').semantic_id == 'storage/box/equipment/confirm-selection'
        publish(b, equipment_page(8, True, case), 2610)
        if case in ('missing-title', 'other-reward', 'wrong-preview'):
            with pytest.raises(SemanticGateClosed):
                a.click('EQUIP_CONFIRM_2')
            assert counts == {'storage.box_use': 8, 'storage.disassemble': 0} and len(b.taps) == 11
            return
        assert a.appear('EQUIP_CONFIRM_2')
        a.click('EQUIP_CONFIRM_2')
        assert counts == {'storage.box_use': 8, 'storage.disassemble': 8}
        if case in ('rewards', 'progress-toast'):
            publish(b, award, 2620)
            assert a.appear('GET_ITEMS_1')
            a.click('MATERIAL_ENTER')
            assert not a.appear('GET_ITEMS_1')
            with pytest.raises(SemanticGateClosed):
                a.click('MATERIAL_ENTER')
            assert len(b.taps) == 14
        else:
            assert len(b.taps) == 12


@pytest.mark.parametrize('change', ['compose', 'preview', 'description', 'result', 'blocked', 'no-hit', 'foreign-item'])
def test_incomplete_order_cannot_be_inherited_or_confirmed(change):
    b, reader, _ = grid()
    publish(b, amount_page(1, change), 2500)
    assert quantity(reader, reader.read_state(), reader.read_ui_state()) is None
    with pytest.raises(SemanticGateClosed):
        reader.click_storage_box_amount('confirm', expected_name='T1 Eagle Tech Pack',
                                        expected_rarity=1, expected_quantity=1)
    assert not b.taps


@pytest.mark.parametrize('case', ['plus', 'minus', 'last', 'stuck', 'skipped', 'foreign', 'same-frame',
                                  'new-panel', 'different-cell', 'preview', 'no-hit', 'result'])
def test_delayed_adjustment_is_observed_before_any_next_tech_pack_action(monkeypatch, case):
    from types import SimpleNamespace
    from alas_headless.adapter.semantic import dispatch_observation
    from alas_headless.oracle import en_inventory

    monkeypatch.setattr(en_inventory, 'native_schedule', lambda: True)
    b, reader, adapter = grid()
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: adapter
    adapter._fresh_input_oracle = lambda: reader
    start, target = (2, 1) if case == 'minus' else (1, 2)
    with native(adapter) as counts:
        selected = session.storage_box_candidate(1).for_requested_quantity(1 if case == 'minus' else 8)
        publish(b, grid()[0], 1920)
        session.click(selected)
        publish(b, panel()[0], 2476)
        assert adapter.appear('BOX_USE')
        publish(b, panel()[0], 2480)
        adapter.click('BOX_USE')
        publish(b, amount_page(start), 2500)
        assert session.storage_box_amount_quantity() == start
        receipt = adapter.click('AMOUNT_MINUS' if case == 'minus' else 'AMOUNT_PLUS')
        assert receipt.quantity == start and len(b.taps) == 3
        publish(b, amount_page(start), 2503)
        reads = []

        def settle(delay):
            reads.append(delay)
            assert len(b.taps) == 3  # No second adjustment while the value is unchanged.
            if case == 'foreign':
                reader._mark_input_dispatched()
            value = {'stuck': start, 'skipped': 3}.get(case, target)
            publish(b, amount_page(value, case), 2503 if case == 'same-frame' else 2503 + len(reads))

        monkeypatch.setattr(dispatch_observation, 'time', SimpleNamespace(sleep=settle))
        if case == 'plus':
            assert adapter.click('AMOUNT_PLUS').quantity == 2
            assert len(b.taps) == 4 and len(reads) == 1
        elif case in ('last', 'minus'):
            assert session.storage_box_amount_quantity() == target
            assert len(b.taps) == 3 and len(reads) == 1
        else:
            with pytest.raises(SemanticGateClosed):
                adapter.click('AMOUNT_PLUS')
            assert len(b.taps) == 3 and len(reads) == (8 if case == 'stuck' else 1)
        assert not counts
