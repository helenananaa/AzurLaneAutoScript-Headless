from dataclasses import replace
from types import SimpleNamespace
import pytest
from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_oracle, make_text, make_ui)

ROOT = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
CONTENT = '<color=#92fc63>「瑟堡」</color>学习完成，<color=#92fc63>「波谲云诡」</color>技能获得<color=#92fc63>150</color>点经验(技能等级提升:9→10）！'
STUDENTS = 'UICamera/Canvas/UIMain/NewNavalTacticsUI(Clone)/adpter/NewNavalTacticsStudentsPage(Clone)/1/info/skill/level'


@pytest.mark.parametrize('case', [
    'ready', 'wrong_skill', 'other_student', 'progress', 'level', 'running', 'extra', 'purchase',
    'covered', 'label', 'no_owner', 'stale', 'split', 'truncated',
])
def test_en_skill_change_without_level_clause_requires_one_matching_finished_student(case):
    page = 'UICamera/Canvas/UIOrigin/NewNavalTacticsUI(Clone)/adpter/'
    slot = page + 'NewNavalTacticsStudentsPage(Clone)/info(Clone)'
    popup = ROOT + 'button_container/'
    buttons = [make_button('custom_button_1(Clone)', popup + 'custom_button_1(Clone)', 810, 510),
               make_button('custom_button_2(Clone)', popup + 'custom_button_2(Clone)', 471, 510,
                           raycast_top=case != 'covered')]
    if case != 'no_owner':
        buttons += [make_button('btnBack', page + 'frame/btnBack'),
                    make_button('123456', slot + '/123456', 140, 115),
                    make_button('cancel_btn', slot + '/cancel_btn', 140, 450)]
    if case == 'extra':
        buttons.append(make_button('custom_button_3(Clone)', popup + 'custom_button_3(Clone)'))
    b = FakeBackend(buttons)
    message = ('<color=#92fc63>Student</color> has finished class! Her <color=#92fc63>Skill!</color> '
               'skill received <color=#92fc63>450</color> EXP.\n'
               'Do you want to change skills and continue with the upgrade?')
    if case == 'purchase':
        message += ' Exchange an item?'
    b.ui = make_ui([
        make_text(message, ROOT + 'msg_panel/content'),
        make_text('Confirm', popup + 'custom_button_1(Clone)/pic'),
        make_text('Buy' if case == 'label' else 'Cancel', popup + 'custom_button_2(Clone)/pic'),
        make_text('Other' if case == 'other_student' else 'Student', slot + '/123456/content/info/name_mask/name'),
        make_text('110', slot + '/123456/content/dockyard/lv/Text'),
        make_text('Other' if case == 'wrong_skill' else 'Skill!', slot + '/skill/name_Text'),
        make_text('9' if case == 'level' else '10', slot + '/skill/level'),
        make_text('870/5800' if case == 'progress' else '5800/5800', slot + '/skill/next'),
        make_text('00:03:00' if case == 'running' else '', slot + '/timer_Text'),
    ])
    o = make_oracle(b)
    en = 'com.YoStarEN.AzurLane'
    o.fingerprint = replace(o.fingerprint, package=en)
    for part in b.buttons, b.ui, b.snapshot:
        part['package'] = en
    if case == 'split':
        b.ui['generation'] += 1
    if case == 'stale':
        b.snapshot['age_ms'] = 50000
    if case == 'truncated':
        b.ui['texts'][0]['flags'] |= 0x10
    if case == 'ready':
        assert o.tactical_continue_prompt_text()
        assert o.click('tactical/continue/cancel').semantic_id == 'tactical/continue/cancel'
        assert b.taps == [(471, 510)]
    else:
        with pytest.raises(SemanticGateClosed):
            o.click('tactical/continue/cancel')
        assert not b.taps


def backend():
    b = FakeBackend([make_button('custom_button_1(Clone)', ROOT+'button_container/custom_button_1(Clone)')])
    b.ui = make_ui([make_text(CONTENT, ROOT+'msg_panel/content'),
                   make_text('确 定', ROOT+'button_container/custom_button_1(Clone)/pic'),
                   make_text('10', STUDENTS)])
    def close():
        b.snapshot['generation'] = 11
        b.buttons = make_buttons([], generation=11)
        b.ui['generation'] = 11
    b.on_tap = close
    return b

@pytest.mark.parametrize('content', [CONTENT, '「A」学习完成，「B」技能获得300点经验（技能等级提升:9→10)！'])
def test_original_urgent_notice_handler_acknowledges_max_level(content):
    b = backend(); b.ui['texts'][0]['text'] = content
    a = AlasSemanticAdapter(make_oracle(b), package_gate=lambda: None, allow_tactical_rewards=True)
    a.begin_tactical()
    button = SimpleNamespace(name='GET_MISSION')
    assert a.appear(button)
    assert a.click(button).semantic_id == 'tactical/completion/ack'
    assert len(b.taps) == 1

@pytest.mark.parametrize('change', ['purchase', 'continue', 'not_max', 'label', 'duplicate', 'truncated', 'raycast', 'loading', 'foreground', 'students', 'two_buttons', 'coherence'])
def test_unproven_completion_never_grants_input(change):
    b = backend(); o = make_oracle(b)
    if change == 'purchase': b.ui['texts'][0]['text'] = '是否购买教材？'
    elif change == 'continue': b.ui['texts'][0]['text'] += '是否继续学习该技能？'
    elif change == 'not_max': b.ui['texts'][0]['text'] = CONTENT.replace('→10', '→9')
    elif change == 'label': b.ui['texts'][1]['text'] = '购买'
    elif change == 'duplicate':
        b.ui['texts'].append(dict(b.ui['texts'][0])); b.ui['text_count'] += 1
    elif change == 'truncated': b.ui['texts'][0]['flags'] |= 0x10
    elif change == 'raycast': b.buttons['buttons'][0]['raycast_top'] = False
    elif change == 'loading':
        b.buttons['buttons'].append(make_button('block', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)/block'))
        b.buttons['button_count'] += 1
    elif change == 'foreground': o._foreground_component = lambda: 'com.android.launcher/.Launcher'
    elif change == 'students': b.ui['texts'][2]['path'] = 'UnrelatedUI/level'
    elif change == 'two_buttons':
        b.buttons['buttons'].append(make_button('custom_button_2(Clone)', ROOT+'button_container/custom_button_2(Clone)'))
        b.buttons['button_count'] += 1
    else: b.ui['generation'] += 3
    with pytest.raises(SemanticGateClosed): o.click_tactical_completion_ack()
    assert not b.taps

def test_unclosed_popup_does_not_repeat_input():
    b = backend(); b.on_tap = None
    with pytest.raises(SemanticGateClosed, match='did not close'):
        make_oracle(b).click_tactical_completion_ack()
    assert len(b.taps) == 1


@pytest.mark.parametrize('case', ['continue', 'stale', 'purchase', 'covered', 'wrong-label'])
def test_max_level_ack_can_yield_to_next_students_continue_prompt(case):
    b = backend()
    def replace_prompt():
        generation = 10 if case == 'stale' else 11
        b.snapshot['generation'] = generation
        b.buttons = make_buttons([
            make_button('custom_button_1(Clone)', ROOT+'button_container/custom_button_1(Clone)'),
            make_button('custom_button_2(Clone)', ROOT+'button_container/custom_button_2(Clone)',
                        raycast_top=case != 'covered'),
        ], generation=generation)
        message = '「A」学习完成，「B」技能获得150点经验是否继续学习该角色技能？'
        b.ui = make_ui([
            make_text('是否购买教材？' if case == 'purchase' else message, ROOT+'msg_panel/content'),
            make_text('确 定', ROOT+'button_container/custom_button_1(Clone)/pic'),
            make_text('购买' if case == 'wrong-label' else '取 消',
                      ROOT+'button_container/custom_button_2(Clone)/pic'),
            make_text('6', STUDENTS),
        ], generation=generation)
    b.on_tap = replace_prompt
    oracle = make_oracle(b)
    oracle._sleep = lambda _: None
    if case == 'continue':
        assert oracle.click_tactical_completion_ack().semantic_id == 'tactical/completion/ack'
        assert oracle.tactical_continue_prompt_text() is not None
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.click_tactical_completion_ack()
    assert len(b.taps) == 1


def test_reward_permission_and_task_context_are_required():
    b = backend(); o = make_oracle(b)
    a = AlasSemanticAdapter(o, package_gate=lambda: None); a.begin_tactical()
    button = SimpleNamespace(name='GET_MISSION')
    assert not a.appear(button)
    with pytest.raises(SemanticGateClosed): a.click(button)
    assert not b.taps


@pytest.mark.parametrize('valid', [True, False])
def test_consumed_reward_receipt_still_requires_exact_live_completion(valid):
    from tests.semantic_support.adapter_fixtures import FakeOracle
    b = backend()
    if not valid:
        b.ui['texts'][0]['text'] = '是否购买教材？'
    a = AlasSemanticAdapter(make_oracle(b), package_gate=lambda: None, allow_tactical_rewards=True)
    a.begin_tactical()
    a._commission_context.tactical_reward_receipt = a._dispatch_mutation(
        'tactical.reward', lambda: FakeOracle().click_receipt('reward/tactical/finish'))
    assert a._action_ledger.remaining('tactical.reward') == 0
    button = SimpleNamespace(name='GET_MISSION')
    assert a.appear(button) is valid
    if valid:
        assert a.click(button).semantic_id == 'tactical/completion/ack'
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            a.click(button)
        assert not b.taps

def test_disappeared_course_waits_for_new_running_slot_without_input(monkeypatch):
    from tests.semantic_support.adapter_fixtures import FakeOracle, NamedButton
    o = FakeOracle()
    a = AlasSemanticAdapter(o, package_gate=lambda: None, tactical_assign_budget=1)
    a.begin_tactical()
    o.tactical_slot_values = []
    prior = a.click(NamedButton('POPUP_CONFIRM'))
    o.enabled_values['tactical/course/confirm'] = False
    o.read_state = lambda: SimpleNamespace(generation=prior.generation + 1)
    samples = iter([(), (), (SimpleNamespace(slot=1, ship_id=207094, status='running', remaining_seconds=7200),)])
    o.tactical_slots = lambda: next(samples)
    monkeypatch.setattr('alas_headless.adapter.semantic.tactical.time.sleep', lambda _: None)
    assert a.click(NamedButton('POPUP_CONFIRM')) is prior
    assert o.click_calls == ['tactical/course/confirm']

def test_finished_same_student_becomes_running_after_confirmation():
    from tests.semantic_support.adapter_fixtures import FakeOracle, NamedButton
    o = FakeOracle()
    a = AlasSemanticAdapter(o, package_gate=lambda: None, tactical_assign_budget=1)
    a.begin_tactical()
    o.tactical_slot_values = [SimpleNamespace(slot=1, ship_id=207094, status='finished')]
    prior = a.click(NamedButton('POPUP_CONFIRM'))
    o.enabled_values['tactical/course/confirm'] = False
    o.read_state = lambda: SimpleNamespace(generation=prior.generation + 1)
    o.tactical_slot_values[0].status = 'running'
    o.tactical_slot_values[0].remaining_seconds = 7200
    assert a.click(NamedButton('POPUP_CONFIRM')) is prior
    assert o.click_calls == ['tactical/course/confirm']


@pytest.mark.parametrize('case', [
    'insert', 'last', 'different_ship', 'old_student_lost', 'only_reordered', 'timer',
    'missing_timer', 'duplicate', 'two_new', 'finished',
])
def test_class_proof_uses_the_new_student_and_positive_timer_not_dense_slot_numbers(case):
    from alas_headless.adapter.semantic.tactical import _new_course_observed

    before = {100001, 100002, 100004}
    ids = {
        'last': [100001, 100002, 100004, 100003], 'different_ship': [100001, 100002, 100005, 100004],
        'old_student_lost': [100001, 100002, 100003, 100005], 'only_reordered': [100004, 100001, 100002],
        'duplicate': [100001, 100002, 100003, 100003], 'two_new': [100001, 100002, 100003, 100004, 100005],
    }.get(case, [100001, 100002, 100003, 100004])
    slots = [SimpleNamespace(slot=i, ship_id=ship, status='running', remaining_seconds=300 + i)
             for i, ship in enumerate(ids, 1)]
    if case == 'timer':
        slots[2].remaining_seconds = 0
    if case == 'missing_timer':
        slots[2].remaining_seconds = None
    if case == 'finished':
        slots[2].status = 'finished'
    assert _new_course_observed(before, slots, 100003) is (case in ('insert', 'last'))

def test_missing_prior_slots_cannot_reuse_existing_running_course():
    from tests.semantic_support.adapter_fixtures import FakeOracle, NamedButton
    o = FakeOracle()
    a = AlasSemanticAdapter(o, package_gate=lambda: None, tactical_assign_budget=1)
    a.begin_tactical()
    def missing():
        raise SemanticGateClosed('missing classroom observation')
    o.tactical_slots = missing
    a.click(NamedButton('POPUP_CONFIRM'))
    o.enabled_values['tactical/course/confirm'] = False
    o.tactical_slots = lambda: (SimpleNamespace(slot=1, ship_id=207094, status='running'),)
    with pytest.raises(SemanticGateClosed, match='prior tactical course slot observation'):
        a.click(NamedButton('POPUP_CONFIRM'))
    assert o.click_calls == ['tactical/course/confirm']
