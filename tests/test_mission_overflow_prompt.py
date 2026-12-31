from tests.alas_test_source import patched_alas_root
from types import SimpleNamespace
from dataclasses import replace
import copy
import pytest
from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_oracle, make_text, make_ui)

ROOT = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
PAGE = 'root/TaskScene(Clone)/blur_panel/adapt/top/back_btn'


def fixture(en=False):
    buttons = [make_button('back_btn', PAGE, raycast_top=False),
               make_button('custom_button_1(Clone)', ROOT+'button_container/custom_button_1(Clone)', 790, 515),
               make_button('custom_button_2(Clone)', ROOT+'button_container/custom_button_2(Clone)', 490, 515)]
    b = FakeBackend(buttons)
    b.ui = make_ui([make_text(t, ROOT+p) for p,t in (
        ('item_panel/Text', '以下奖励因超出上限而<color=#ff5c5c>无法获得</color>，是否仍要领取？'),
        ('button_container/custom_button_1(Clone)/pic', '确 定'),
        ('button_container/custom_button_2(Clone)/pic', '取 消'),
        ('item_panel/scrollview/list/item/IconTpl/name', '特装原型'),
        ('item_panel/scrollview/list/item/IconTpl/icon_bg/count', '<color=#FF5C5CFF>125</color>'))])
    oracle = make_oracle(b)
    if en:
        pkg = 'com.YoStarEN.AzurLane'
        b.foreground = pkg + '/com.manjuu.azurlane.MainActivity'
        oracle.fingerprint = replace(oracle.fingerprint, package=pkg, component=b.foreground)
        for data in (b.snapshot, b.buttons, b.ui):
            data['package'] = pkg
        values = ['Resources or items that exceed the maximum limit will be lost. Do you still wish to continue?',
                  'Confirm', 'Cancel', 'Specializ..', '<color=#FF5C5CFF>250</color>']
        for entry, value in zip(b.ui['texts'], values):
            entry['text'] = value
    return b,oracle


def test_original_popup_confirm_uses_mission_overflow_port():
    b,o=fixture()
    a=AlasSemanticAdapter(o,package_gate=lambda:None)
    a.begin_mission_reward(False,True)
    assert a.appear(SimpleNamespace(name='POPUP_CANCEL'))
    assert a.appear(SimpleNamespace(name='POPUP_CONFIRM'))
    def dismiss():
        b.snapshot['generation']=11
        b.buttons=make_buttons([make_button('back_btn',PAGE)],generation=11)
        b.ui=make_ui([],generation=11)
    b.on_tap=dismiss
    r=a.click(SimpleNamespace(name='POPUP_CONFIRM_MISSION_REWARD'))
    assert r.semantic_id=='task/overflow/confirm'
    assert b.taps==[(790,515)]


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('change',['purchase','wrong_label','duplicate','bad_count','covered','other_blocker','no_mission','stale'])
def test_unproven_overflow_never_inputs(change, en):
    b,o=fixture(en)
    if change=='purchase': b.ui['texts'][0]['text']='是否花费钻石购买？'
    if change=='wrong_label': b.ui['texts'][1]['text']='购买'
    if change=='duplicate':
        b.ui['texts'].append(copy.deepcopy(b.ui['texts'][0]));b.ui['text_count']+=1
    if change=='bad_count': b.ui['texts'][-1]['text']='unknown'
    if change=='covered': b.buttons['buttons'][1]['raycast_top']=False
    if change=='other_blocker':
        b.buttons['buttons'].append(make_button('block','root/UIOverlay/Loading(Clone)/button'))
        b.buttons['button_count']+=1
    if change=='no_mission':
        b.buttons['buttons']=b.buttons['buttons'][1:];b.buttons['button_count']-=1
    if change=='stale': b.ui['generation']+=3
    with pytest.raises(SemanticGateClosed): o.click_mission_overflow_confirm()
    assert b.taps==[]


def test_unrelated_msgbox_remains_a_negative_probe():
    b,o=fixture();b.ui['texts'][0]['text']='是否花费钻石购买？'
    assert not o.mission_overflow_prompt_visible()
    assert b.taps==[]


def test_reordered_texts_additive_fields_and_equal_items_in_distinct_rows():
    b,o=fixture()
    for t in copy.deepcopy(b.ui['texts'][-2:]):
        t['path']=t['path'].replace('/list/item/', '/list/item(Clone)/')
        b.ui['texts'].append(t)
    b.ui['texts'].append(make_text('new harmless metadata',ROOT+'extra/Text'))
    b.ui['text_count']=len(b.ui['texts'])
    b.ui['texts'].reverse()
    assert o._mission_overflow_prompt()[1] == (('特装原型',125),('特装原型',125))
    assert b.taps==[]


@pytest.mark.parametrize('en', [False, True])
def test_original_info_handler_pair_and_temporary_name(en):
    import ast
    from pathlib import Path
    source = patched_alas_root() / 'module/handler/info_handler.py'
    node = next(n for n in ast.walk(ast.parse(source.read_text(encoding='utf-8')))
                if isinstance(n,ast.FunctionDef) and n.name=='handle_popup_confirm')
    confirm=SimpleNamespace(name='POPUP_CONFIRM')
    cancel=SimpleNamespace(name='POPUP_CANCEL')
    namespace={'POPUP_CONFIRM':confirm,'POPUP_CANCEL':cancel,'POPUP_CONFIRM_WHITE':SimpleNamespace(name='POPUP_CONFIRM_WHITE')}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(source),'exec'),namespace)
    b,o=fixture(en);a=AlasSemanticAdapter(o,package_gate=lambda:None)
    a.begin_mission_reward(False,True)
    def dismiss():
        b.snapshot['generation']=11
        b.buttons=make_buttons([make_button('back_btn',PAGE)],generation=11)
        b.ui=make_ui([],generation=11)
        b.buttons['package'] = b.ui['package'] = b.snapshot['package']
    b.on_tap=dismiss
    host=SimpleNamespace(_popup_offset=(3,30),device=SimpleNamespace(semantic_adapter=a,click=a.click),
                         appear=lambda button,**kw:a.appear(button))
    assert namespace['handle_popup_confirm'](host,'MISSION_REWARD')
    assert confirm.name=='POPUP_CONFIRM'
    assert b.taps==[(790,515)]


@pytest.mark.parametrize('en', [True, False])
@pytest.mark.parametrize('case', ['ok', 'two', 'logger-error', 'frozen'])
def test_overflow_task_receipt_and_warning_refer_to_the_confirmed_rows(en, case):
    import json
    from unittest.mock import Mock
    from tests.test_original_scheduler_strategy_copy import module as runner
    b, oracle = fixture(en)
    if case == 'two':
        for item in copy.deepcopy(b.ui['texts'][-2:]):
            item['path'] = item['path'].replace('/list/item/', '/list/item(Clone)/')
            b.ui['texts'].append(item)
        b.ui['text_count'] = len(b.ui['texts'])
    title, count = ('Specializ..', 250) if en else ('特装原型', 125)
    rows = [(title, count)] * (2 if case == 'two' else 1)
    after, live = fixture(en) if case == 'frozen' else (b, oracle)

    def dismissed():
        after.snapshot['generation'] = 12
        after.buttons = make_buttons([make_button('back_btn', PAGE)], generation=12)
        after.ui = make_ui([], generation=12)
        after.buttons['package'] = after.ui['package'] = after.snapshot['package']

    b.on_tap = dismissed
    adapter = AlasSemanticAdapter(live, package_gate=lambda: None)
    adapter.begin_mission_reward(False, True)
    record = dict(command='reward', actions=[], native_taps=b.taps)
    warning = Mock(side_effect=OSError('log') if case == 'logger-error' else None)
    seen = []
    dispatch = runner.recorded_click(adapter.click, lambda: record, seen, warn=warning)
    with adapter.prepared_input_frame(lambda: oracle):
        result = dispatch('POPUP_CONFIRM_MISSION_REWARD')
    assert result.overflow_items == tuple(rows)
    assert result.generation == 10 and result.dismissed_generation == 12
    assert b.taps == [(790, 515)]
    # Cached client acknowledgements must not log twice.
    assert runner.recorded_click(lambda: result, lambda: record, seen, warn=warning)() is result
    warning.assert_called_once()
    message = warning.call_args[0][0]
    assert message.count(f'{title} × {count}') == len(rows)
    assert '无法获得' in message and '已确认继续领取' in message
    assert len(record['actions']) == 1
    assert json.loads(json.dumps(record))['actions'][0]['overflow_items'] == [list(r) for r in rows]
    assert record.get('action_recording_errors', []) == (['OSError'] if case == 'logger-error' else [])


@pytest.mark.parametrize('case', ['stale', 'no-title', 'image', 'text', 'toggle', 'pid', 'unknown-package'])
def test_overflow_no_dispatch_on_incomplete_confirmation(case):
    b, o = fixture()
    if case == 'stale':
        b.ui['generation'] += 1
    elif case == 'no-title':
        b.ui['texts'][-2]['text'] = '<color=#000></color>'
    elif case == 'pid':
        o.fingerprint = replace(o.fingerprint, expected_pid=None)
    elif case == 'unknown-package':
        o.fingerprint = replace(o.fingerprint, package='com.other')
        for p in (b.snapshot, b.buttons, b.ui):
            p['package'] = 'com.other'
    else:
        b.ui[case + '_truncated'] = True
    with pytest.raises(SemanticGateClosed):
        o.click_mission_overflow_confirm()
    assert not b.taps


@pytest.mark.parametrize('case', ['same', 'pid', 'package', 'visible'])
def test_no_success_warning_if_prompt_not_cleared(monkeypatch, case):
    from unittest.mock import Mock
    from tests.test_original_scheduler_strategy_copy import module as runner
    b, o = fixture()
    monkeypatch.setattr(o, '_retry_transition_read', lambda f, **_: f())
    state = o.read_state()
    info = dict(state.snapshot)
    if case in ('pid', 'package'):
        info[case] = 0 if case == 'pid' else 'com.other'
    later = replace(state, generation=10 if case == 'same' else 12, snapshot=info,
                    buttons=state.buttons if case == 'visible' else ())
    warning = Mock()
    record = dict(command='reward', actions=[], native_taps=b.taps)
    call = runner.recorded_click(o.click_mission_overflow_confirm, lambda: record, [], warn=warning)
    with pytest.raises(SemanticGateClosed, match='did not dismiss'):
        call(observe=lambda: later)
    assert b.taps == [(790, 515)] and not record['actions']
    warning.assert_not_called()


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('case', ['absent', 'hidden', 'extra', 'overlap', 'duplicate', 'orphan-count'])
def test_overflow_binds_both_options_and_complete_rows(en, case):
    b, o = fixture(en)
    buttons = b.buttons['buttons']
    if case == 'absent':
        buttons.pop()
    if case == 'hidden':
        buttons[-1]['raycast_top'] = False
    if case == 'extra':
        buttons.append(make_button('extra', ROOT + 'button_container/extra', 520, 510))
    if case == 'overlap':
        buttons[-1] = make_button('custom_button_2(Clone)', buttons[-1]['path'], 790, 515)
    if case == 'duplicate':
        b.ui['texts'].append(dict(b.ui['texts'][-1], truncated=True))
    if case == 'orphan-count':
        count = copy.deepcopy(b.ui['texts'][-1])
        count['path'] = count['path'].replace('/list/item/', '/list/item(Clone)/')
        b.ui['texts'].append(count)
    b.ui['text_count'] = len(b.ui['texts'])
    b.buttons['button_count'] = len(buttons)
    with pytest.raises(SemanticGateClosed):
        o.click_mission_overflow_confirm()
    assert not b.taps
