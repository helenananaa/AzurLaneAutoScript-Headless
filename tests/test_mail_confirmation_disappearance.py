from tests.alas_test_source import patched_alas_root
import ast
from pathlib import Path
from types import MethodType, SimpleNamespace
import pytest
from alas_headless import AlasSemanticAdapter, AlasSemanticSession, SemanticGateClosed
from alas_headless.semantic_oracle import SemanticTargetMissing
from alas_headless.adapter.semantic.contracts import _MailFlowContext
from tests.test_game_tips_loading_presence import host
from tests.semantic_support.adapter_fixtures import FakeOracle
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.test_presence_driven_reward_refresh import session_for


@pytest.mark.parametrize('drift', [False, True])
def test_actual_reward_after_confirmation_classifies_missing_without_input(drift):
    b, o, a = host(drift, 'mail-award-after-confirm-r144.json')
    a._mail_context = _MailFlowContext(pending_confirmation='claim', recovered_confirmation=True)
    assert o.mail_confirmation_kind() is None
    with pytest.raises(SemanticTargetMissing):
        a.click('POPUP_CONFIRM')
    assert not b.taps


def test_confirm_disappearing_after_positive_probe_does_not_consume_grant():
    o = FakeOracle()
    o.mail_confirmation_kind_value = 'claim'
    a = AlasSemanticAdapter(o, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    assert a.appear('POPUP_CONFIRM')
    o.mail_confirmation_kind_value = None
    with pytest.raises(SemanticTargetMissing):
        a.click('POPUP_CONFIRM')
    assert not o.click_calls
    assert a._action_ledger.allowed('mail.mutation')
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.click = lambda button, require_present: a.click(button)
    assert session.click_if_present('POPUP_CONFIRM') is None
    assert not o.click_calls


def test_changed_confirmation_kind_still_rejects_without_input():
    o = FakeOracle()
    o.mail_confirmation_kind_value = 'claim'
    a = AlasSemanticAdapter(o, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    assert a.appear('POPUP_CONFIRM')
    o.mail_confirmation_kind_value = 'delete'
    with pytest.raises(SemanticGateClosed, match='identity changed'):
        a.click('POPUP_CONFIRM')
    assert not o.click_calls


@pytest.mark.parametrize('kind', [None, 'delete'])
def test_original_direct_mail_popup_click_preserves_transition_and_wrong_kind(kind):
    o = FakeOracle()
    s, a = session_for(o)
    a._minigame_context = None
    a._mail_context = _MailFlowContext(pending_confirmation='claim')
    o.mail_confirmation_kind_value = kind
    button = NamedButton('POPUP_CONFIRM_MAIL_CLAIM')
    if kind is None:
        assert s.click(button) is None
    else:
        with pytest.raises(SemanticGateClosed, match='identity changed'):
            s.click(button)
    assert not o.click_calls


def test_retained_native_info_handler_continues_after_no_input_disappearance():
    path = patched_alas_root() / 'module/handler/info_handler.py'
    if not path.exists():
        pytest.skip('retained native ALAS handler unavailable')
    tree = ast.parse(path.read_text(encoding='utf8'))
    method = next(v for v in ast.walk(tree) if isinstance(v, ast.FunctionDef) and v.name == 'handle_popup_confirm')
    names = {n: SimpleNamespace(name=n) for n in ('POPUP_CONFIRM', 'POPUP_CANCEL', 'POPUP_CONFIRM_WHITE')}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), names)
    o = FakeOracle()
    s, a = session_for(o)
    a._minigame_context = None
    a._mail_context = _MailFlowContext(pending_confirmation='empty')
    o.mail_confirmation_kind_value = None
    host = SimpleNamespace(device=SimpleNamespace(semantic_adapter=s, click=s.click),
                           appear=lambda *args, **kwargs: True, _popup_offset=(3, 30))
    control = path.parents[1] / 'device/control.py'
    control_method = next(v for v in ast.walk(ast.parse(control.read_text(encoding='utf8')))
                          if isinstance(v, ast.FunctionDef) and v.name == 'click')
    messages = []
    control_names = {'logger': SimpleNamespace(info=messages.append)}
    exec(compile(ast.Module(body=[control_method], type_ignores=[]), str(control), 'exec'), control_names)
    host.device.handle_control_check = lambda button: None
    host.device.click = MethodType(control_names['click'], host.device)
    assert names['handle_popup_confirm'](host, 'MAIL_CLAIM')
    assert names['POPUP_CONFIRM'].name == 'POPUP_CONFIRM'
    assert not o.click_calls
    assert messages and 'without input' in messages[-1]


@pytest.mark.parametrize('kind', ['claim', 'empty'])
def test_mail_confirmation_cannot_repeat_or_become_an_inherited_batch(kind):
    o = FakeOracle()
    o.enabled_values['mail/manage/claim'] = True
    a = AlasSemanticAdapter(o, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    a.click('MAIL_BATCH_CLAIM')
    o.mail_confirmation_kind_value = kind
    assert a.appear('POPUP_CONFIRM')
    receipt = a.click('POPUP_CONFIRM_MAIL_CLAIM')
    assert receipt.semantic_id == 'mail/confirm/' + kind
    # The exact same panel persists on screen after dispatch.
    assert not a.appear('POPUP_CONFIRM')
    with pytest.raises(SemanticTargetMissing):
        a.click('POPUP_CONFIRM')
    assert o.click_calls.count('mail/confirm/claim') == 1
    assert not a._mail_context.recovered_confirmation


@pytest.mark.parametrize('outcome', ['empty', 'delete', 'changed', 'transport'])
@pytest.mark.parametrize('package', ['com.bilibili.azurlane', 'com.YoStarEN.AzurLane'])
def test_both_servers_require_current_protected_deletion(package, outcome):
    from unittest.mock import Mock
    o = FakeOracle()
    o.fingerprint = SimpleNamespace(package=package)
    o.enabled_values['mail/manage/delete'] = True
    status = 'empty' if outcome == 'empty' else 'collected-only'
    o.mail_confirmation_kind = lambda *, inspect_only=False: status if inspect_only or status == 'empty' else None
    a = AlasSemanticAdapter(o, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    assert not a._mail_context.collected_delete_request
    request = a.click('MAIL_BATCH_DELETE')
    assert a.appear('POPUP_CONFIRM')
    reply = SimpleNamespace(generation=request.generation + 1, semantic_id='mail/confirm/delete-collected')
    o.read_state = lambda: SimpleNamespace(buttons=(), generation=reply.generation + 1)
    o.click_collected_mail_confirm = Mock(return_value=reply)
    if outcome == 'transport':
        o.click_collected_mail_confirm.side_effect = ConnectionError
        with pytest.raises(ConnectionError):
            a.click('POPUP_CONFIRM')
    elif outcome == 'changed':
        status = 'claim'
        with pytest.raises(SemanticGateClosed, match='identity changed'):
            a.click('POPUP_CONFIRM')
        o.click_collected_mail_confirm.assert_not_called()
        return
    else:
        result = a.click('POPUP_CONFIRM')
        assert result.semantic_id == ('mail/confirm/empty' if outcome == 'empty'
                                      else 'mail/confirm/delete-collected')
    assert a._mail_context.collected_delete_request is None
    assert not a.appear('POPUP_CONFIRM')
    if outcome == 'empty':
        o.click_collected_mail_confirm.assert_not_called()
    else:
        o.click_collected_mail_confirm.assert_called_once_with(request)
        assert o.click_calls == ['mail/manage/delete']
