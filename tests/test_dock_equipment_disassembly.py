from types import SimpleNamespace

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.dock import DockAdapterPorts
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_oracle, make_snapshot, make_buttons, make_button,
    make_ui, make_text, make_image, set_enhancement_page,
    set_retirement_selection,
)


ROOT = 'OverlayCamera/Overlay/UIMain/ResolveEquipmentUI(Clone)/'


def equipment(backend, generation=30, selected=True):
    root = ROOT + 'main/'
    buttons = [make_button('cancel_btn', root+'cancel_btn', 844, 606, raycast_top=True),
               make_button('ok_btn', root+'ok_btn', 1080, 606, raycast_top=True),
               make_button('ALL', root+'options/ALL', 200, 601, raycast_top=True)]
    if selected:
        buttons.append(make_button('reduce', root+'frame/view/content/0/frame/bg/selected/reduce',
                                   250, 156, raycast_top=True))
    backend.snapshot = make_snapshot(generation=generation)
    backend.buttons = make_buttons(buttons, generation=generation)
    backend.ui = make_ui([
        make_text('请选择需要拆解的装备，未选的装备将放入仓库',root+'title/Text'),
        make_text('确 定',root+'ok_btn/Image'), make_text('取 消',root+'cancel_btn/Image'),
        make_text('全部',root+'options/ALL/Label'),
        make_text('2',root+'frame/view/content/0/frame/bg/icon_bg/count'),
    ],images=[make_image(root+'options/ALL/Background/Checkmark','toggle_on')] if selected else [],
       generation=generation)


def confirmation(backend, generation=31, case='valid'):
    root=ROOT+'destroy_confirm/'
    backend.snapshot=make_snapshot(generation=generation)
    backend.buttons=make_buttons([
        make_button('destroy_button',root+'actions/destroy_button',790,510,raycast_top=case!='blocked'),
        make_button('cancel_button',root+'actions/cancel_button',480,510,raycast_top=True),
    ],generation=generation)
    backend.ui=make_ui([
        make_text('wrong' if case=='wrong-title' else '将获得以下材料:',root+'got/title'),
        make_text('确 定',root+'actions/destroy_button/Image'),
        make_text('取 消',root+'actions/cancel_button/Image'),
    ],generation=generation)


def award(backend, generation=32):
    root='OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/'
    backend.snapshot=make_snapshot(generation=generation)
    backend.buttons=make_buttons([make_button('close',root+'close',640,482,raycast_top=True)],generation=generation)
    backend.ui=make_ui([
        make_text('物资',root+'items_scroll/content/item_tpl(Clone)/bg/name_mask/name'),
        make_text('4',root+'items_scroll/content/item_tpl(Clone)/bg/icon_bg/count'),
    ],generation=generation)


@pytest.mark.parametrize('owner',['enhancement','retirement'])
@pytest.mark.parametrize('selected',[True,False])
@pytest.mark.parametrize('english', [False, True])
def test_disassembly_has_owned_confirmations_reward_and_native_return(owner, selected, english, monkeypatch):
    from alas_headless.oracle import en_inventory

    def localize():
        if english:
            for item in backend.ui['texts']:
                item['text'] = en_inventory.RETIRE.get(item['text'], item['text'])
                if item['path'].endswith('/add_ship_panel/title/Image'):
                    item['text'] = 'Add Materials'
                if item['path'].endswith('/got/title'):
                    item['text'] = 'Materials'

    monkeypatch.setattr(en_inventory, 'english', lambda ui: english)
    backend=FakeBackend([]); equipment(backend,selected=selected)
    localize()
    phases=[lambda: confirmation(backend),lambda: award(backend),
            lambda: set_enhancement_page(backend,33,enhanced=True)]
    if not selected: phases.insert(0,lambda: equipment(backend,generation=31))
    # Advance every transition's generation even when select-all was needed.
    def advance():
        phases.pop(0)()
        localize()
        generation=30+len(backend.taps)*2
        for record in (backend.snapshot,backend.buttons,backend.ui):record['generation']=generation
    backend.on_tap=advance
    oracle=make_oracle(backend)
    oracle.retirement_selection_state=lambda: SimpleNamespace(generation=backend.snapshot['generation'],selected_count=0)
    quantities,actions,rewards=oracle._finish_dock_equipment_disassembly(owner=owner,timeout_seconds=2)
    assert quantities==((0,2),) and rewards==(('物资',4),)
    assert len(backend.taps)==(3 if selected else 4)
    assert all(a.semantic_id.startswith(owner+'/equipment/') for a in actions)
    assert backend.taps[-2:]==[(790,510),(640,482)]


@pytest.mark.parametrize('case', ['valid', 'materials', 'text', 'target', 'covered', 'generation', 'changed'])
def test_relogin_over_enhancement_award_never_answers_previous_worker(monkeypatch, case):
    from dataclasses import replace
    from unittest.mock import Mock
    from alas_headless.instances import device
    from tests.test_original_scheduler_strategy_copy import module

    b = FakeBackend([])
    materials = ((0, 'xiaolietuquan'),) if case == 'materials' else ()
    set_enhancement_page(b, 10, enhanced=True, materials=materials, complete_card_images=True)
    for item in b.buttons['buttons'] + b.ui['images'] + b.ui['toggles'] + b.ui['texts']:
        item['path'] = item['path'].replace('OverlayCamera/Overlay/UIMain/', 'UICamera/Canvas/UIOrigin/')
    root = 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/'
    prefix = root + 'items_scroll/content/item_tpl(Clone)/bg/'
    b.buttons['buttons'].extend([
        make_button('close', root + 'close', raycast_top=case != 'covered'),
        make_button('back', 'UICamera/Canvas/UIOrigin/ShipMainScene(Clone)/back'),
    ])
    b.buttons['button_count'] = len(b.buttons['buttons'])
    b.ui['texts'][1]['text'] = 'Other' if case == 'target' else 'Materials'
    b.ui['texts'].extend([make_text('Gems' if case == 'text' else 'Coins', prefix + 'name_mask/name'),
                          make_text('78', prefix + 'icon_bg/count')])
    b.ui['text_count'] = len(b.ui['texts'])
    runtime = SimpleNamespace(package='com.YoStarEN.AzurLane', component=b.foreground)
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = runtime.package
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=runtime.package)
    handle = SimpleNamespace(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = SimpleNamespace(runtime_handle=handle, open=lambda: SimpleNamespace(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for part in (b.snapshot, b.buttons, b.ui):
            part['generation'] += 1
        if case == 'changed' and b.snapshot['generation'] == 12:
            b.ui['texts'][-1]['text'] = '79'
        s, ui = reader.read_state(), reader.read_ui_state()
        if case == 'generation':
            ui = replace(ui, generation=s.generation+1)
        return reader, s, ui

    bridge = SimpleNamespace(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = SimpleNamespace(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'valid':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'enhancement-reward'
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert profile.verified_pid is None and not b.taps and not b.swipes


@pytest.mark.parametrize('case', ['ready', 'still-covered', 'different'])
def test_disassembly_waits_for_reward_raycast_and_closes_only_once(case):
    backend = FakeBackend([])
    equipment(backend)
    clock = [0.]
    def advance():
        if len(backend.taps) == 1:
            confirmation(backend, 31)
        elif len(backend.taps) == 2:
            award(backend, 32)
            backend.buttons['buttons'][0]['raycast_top'] = False
        else:
            assert len(backend.taps) == 3
    backend.on_tap = advance
    oracle = make_oracle(backend)
    reads = []
    def poll(seconds):
        clock[0] += seconds
        if len(backend.taps) == 2:
            reads.append(1)
            if len(reads) == 2 and case != 'still-covered':
                award(backend, 33)
                if case == 'different':
                    backend.ui['texts'][1]['text'] = '5'
        if len(backend.taps) == 3 and clock[0] >= 1.2:
            set_enhancement_page(backend, 36, enhanced=True)
    oracle._monotonic = lambda: clock[0]
    oracle._sleep = poll
    if case == 'ready':
        _, actions, rewards = oracle._finish_dock_equipment_disassembly(owner='enhancement', timeout_seconds=3)
        assert rewards == (('物资', 4),)
        assert [a.semantic_id for a in actions].count('enhancement/equipment/reward/close') == 1
    else:
        with pytest.raises(SemanticGateClosed):
            oracle._finish_dock_equipment_disassembly(owner='enhancement', timeout_seconds=3)
    assert len(backend.taps) == (3 if case == 'ready' else 2)


@pytest.mark.parametrize('case',['wrong-title','blocked','stale','no-reward'])
def test_unknown_or_unsettled_destroy_never_repeats_confirmation(case):
    backend=FakeBackend([]);equipment(backend)
    def advance():
        if len(backend.taps)==1:confirmation(backend,30 if case=='stale' else 31,case)
        else:set_enhancement_page(backend,32,enhanced=True)
    backend.on_tap=advance
    oracle=make_oracle(backend)
    with pytest.raises(SemanticGateClosed):
        oracle._finish_dock_equipment_disassembly(owner='enhancement',timeout_seconds=.2)
    assert len(backend.taps)==(2 if case=='no-reward' else 1)


def test_enhancement_receipt_records_actual_disassembly():
    backend=FakeBackend([]);set_enhancement_page(backend,20)
    phases=[lambda:set_enhancement_page(backend,21,materials=((0,'xiaolietuquan'),),complete_card_images=True),
            lambda:equipment(backend),lambda:confirmation(backend),lambda:award(backend),
            lambda:set_enhancement_page(backend,33,enhanced=True)]
    backend.on_tap=lambda:phases.pop(0)()
    receipt=make_oracle(backend).enhance_with_official_recommendation(preserve_equipment=False)
    assert receipt.consumed_count==1 and receipt.equipment_disassembled
    assert not receipt.equipment_preserved and receipt.equipment_policy=='disassemble'
    assert receipt.equipment_quantities==((0,2),)


def test_policy_is_explicit_and_local(monkeypatch):
    monkeypatch.delenv('ALAS_SEMANTIC_DOCK_EQUIPMENT_POLICY',raising=False)
    assert DockAdapterPorts._dock_equipment_options()=={}
    monkeypatch.setenv('ALAS_SEMANTIC_DOCK_EQUIPMENT_POLICY','disassemble')
    assert DockAdapterPorts._dock_equipment_options()=={'preserve_equipment':False}
    monkeypatch.setenv('ALAS_SEMANTIC_DOCK_EQUIPMENT_POLICY','unknown')
    with pytest.raises(SemanticGateClosed):DockAdapterPorts._dock_equipment_options()


def test_retirement_receipt_keeps_ship_and_equipment_outcomes_separate():
    from alas_headless.oracle.contracts import RetirementSettingsState
    backend=FakeBackend([]);award(backend,20)
    phases=[lambda:equipment(backend),lambda:confirmation(backend),lambda:award(backend),
            lambda:set_retirement_selection(backend,33,970)]
    backend.on_tap=lambda:phases.pop(0)()
    settings=RetirementSettingsState(20,True,('R','SR','N'),'keep_none','keep_none')
    receipt=make_oracle(backend)._finish_retirement_transaction(
        SimpleNamespace(capacity_used=973,capacity_total=910),3,settings,[],3,
        preserve_equipment=False)
    assert receipt.retired_count==3 and receipt.equipment_disassembled
    assert not receipt.equipment_preserved and receipt.equipment_policy=='disassemble'
    assert receipt.equipment_quantities==((0,2),) and receipt.equipment_rewards==(('物资',4),)
