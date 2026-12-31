"""Replay the installed MailWhite settings without starting a game or reading mail."""
from __future__ import annotations

import ast
import copy
from functools import cached_property
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter import (
    ActionLedger, DEFAULT_CAPABILITY_INVENTORY, RecoveryPolicy,
    compatibility_policy_sha256, compatibility_profile,
)
from alas_headless.adapter.mail_selection import installed_mail_selection
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.oracle.mail import CN, EN
from tests.alas_test_source import patched_alas_root
from tests.semantic_support.adapter_fixtures import FakeOracle


def native_settings(session):
    # Use the installed defaults, setting groups, selection loop and batch order.
    base = patched_alas_root() / 'module'
    timer = Mock()
    timer.return_value.start.return_value.reached.return_value = False
    scope = dict(copy=copy, UI=object, ButtonGrid=type('Grid', (), {}), logger=Mock(),
                 Timer=timer, dict_to_kv=str, cached_property=cached_property, __name__='mail_replay')
    for name in ('cube', 'coins', 'oil', 'merit', 'gems', 'all'):
        scope['MAIL_SELECT_' + name.upper()] = name
    for path in (base / 'ui/setting.py', base / 'freebies/mail_white.py'):
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        code = [n for n in tree.body if isinstance(n, ast.ClassDef)
                and n.name in ('Setting', 'MailSelectSetting', 'MailWhite')]
        exec(compile(ast.Module(body=code, type_ignores=[]), str(path), 'exec'), scope)
    host = scope['MailWhite']()
    host.device = NS(semantic_adapter=session)
    host._mail_enter = lambda: True
    host._mail_quit = Mock()
    active = set()
    host.image_color_count = lambda option, **_: option in active
    host.device.click = lambda option: active.symmetric_difference_update([option])
    host.device.screenshot = Mock()
    timer.return_value.reached.return_value = True
    return scope['MailSelectSetting'], host, active, timer


def setup_flow(package, reader=None):
    grants = {'mail.mutation': 0}
    ledger = ActionLedger(profile=compatibility_profile('legacy-session', grants),
                          inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
                          recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256('legacy-session', grants))
    if reader is None:
        reader = FakeOracle()
        reader.fingerprint = NS(package=package)
        reader.enabled_values.update({'mail/manage/claim': True, 'mail/manage/delete': True})
    adapter = AlasSemanticAdapter(reader, lambda: None, action_ledger=ledger)
    adapter.begin_mail()
    return reader, ledger, adapter, NS(open=lambda: adapter)


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('mask', [1, 2, 4, 5, 7, 9, 15])
def test_native_filters_follow_installed_setting_and_do_not_repeat(package, mask):
    reader, ledger, a, session = setup_flow(package)
    cls, host, active, _ = native_settings(session)
    verified = []
    reader.mail_selection = lambda **_: tuple(sorted(active))
    reader.mail_confirmation_kind = lambda **_: 'empty'

    def submit(action):
        active_before = set(active)
        assert set(a._mail_context.requested_filters) == active_before
        request = a.click(action)
        assert not a._mail_context.requested_filters
        assert request.semantic_id == ('mail/manage/claim' if action == 'MAIL_BATCH_CLAIM'
                                       else 'mail/manage/delete')
        assert a.click('POPUP_CONFIRM').semantic_id == 'mail/confirm/empty'
        with pytest.raises(AlasSemanticActionDeferred):
            a.click(action)
        verified.append(active_before)
        active.clear()

    host._mail_claim_execute = lambda: submit('MAIL_BATCH_CLAIM')
    host._mail_delete = lambda: submit('MAIL_BATCH_DELETE')
    with ledger.native_task() as counts, installed_mail_selection(cls, session):
        host.mail_claim(*[bool(mask & bit) for bit in (1, 2, 4, 8)])
    expected = []
    if mask & 1:
        expected.append({'merit'})
    if mask & 2:
        expected.extend([{'coins', 'oil'}, {'coins', 'oil', 'gems'}])
    if mask & 4:
        expected.append({'cube', 'coins', 'oil'})
    if mask & 8:
        expected.append({'all'})
    assert verified == expected
    assert counts == {'mail.mutation': len(expected)}
    assert '_set_execute' not in vars(cls)
    assert not ledger.in_native_task
    host._mail_quit.assert_called_once()


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('case', ['timeout', 'lost', 'other', 'added', 'foreign', 'expired',
                                  'delete', 'delete-filter', 'no-setting', 'incomplete-api'])
def test_setting_failure_or_mismatch_never_opens_batch(case, package):
    reader, ledger, a, session = setup_flow(package)
    cls, host, active, timer = native_settings(session)
    target = 'MAIL_BATCH_CLAIM'
    reader.mail_selection = Mock(return_value=('merit',))
    if case == 'incomplete-api':
        cls._product_setting_status = None
    with ledger.native_task() as counts, installed_mail_selection(cls, session):
        if case not in ('no-setting', 'incomplete-api', 'delete-filter'):
            if case == 'foreign':
                host.device.semantic_adapter = object()
            host.mail_select_setting.set(contains=['merit'])
        if case == 'timeout':
            timer.return_value.start.return_value.reached.return_value = True
            with pytest.raises(AlasSemanticActionDeferred, match='筛选未完成'):
                host.mail_select_setting.set(contains=['coins', 'oil'])
        elif case == 'expired':
            a.end_mail()
            a.begin_mail()
        elif case == 'delete-filter':
            host.mail_select_all_setting.set(contains=['all'])
            target = 'MAIL_BATCH_DELETE'
        elif case == 'delete':
            target = 'MAIL_BATCH_DELETE'
            reader.mail_selection.return_value = ('all',)
        elif case in ('added', 'lost', 'other'):
            reader.mail_selection.return_value = {
                'added': ('merit', 'oil'), 'lost': (), 'other': ('cube',)}[case]
        with pytest.raises(AlasSemanticActionDeferred):
            a.click(target)
        assert not a._mail_context.requested_filters
        assert not counts and not reader.click_calls
    assert '_set_execute' not in vars(cls)


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('case', ['ok', 'initial-change', 'final-change', 'same-generation', 'wrong-prompt'])
def test_native_merit_uses_one_request_and_rechecks_popup_selection(package, case):
    from tests.semantic_support.observer_fixtures import make_button, make_buttons
    from tests.test_en_selected_mail import claim
    b, reader = claim(package=package)
    _, ledger, a, session = setup_flow(package, reader)
    cls, host, _, _ = native_settings(session)
    prompt = copy.deepcopy((b.snapshot, b.buttons, b.ui))
    root = 'OverlayCamera/Overlay/UIMain/MailMgrMsgboxUI(Clone)/window/'
    b.buttons = make_buttons([make_button('btn_get', root + 'button_container/btn_get', 780, 502)])
    b.buttons['package'] = package
    b.ui.update(texts=[], text_count=0, images=b.ui['images'][2:], image_count=5)
    for item in b.ui['images'] + b.ui['toggles']:
        item['path'] = item['path'].replace('UICamera/Canvas/UIOrigin', 'OverlayCamera/Overlay/UIMain')
    with ledger.native_task() as counts, installed_mail_selection(cls, session):
        host.mail_select_setting.set(contains=['merit'])
        if case == 'initial-change':
            b.ui['toggles'][-1]['checked'] = True
            with pytest.raises(AlasSemanticActionDeferred):
                a.click('MAIL_BATCH_CLAIM')
            assert not b.taps and not counts
            return
        assert a.click('MAIL_BATCH_CLAIM').semantic_id == 'mail/manage/claim'
        assert b.taps == [(780, 502)] and counts == {'mail.mutation': 1}
        b.snapshot, b.buttons, b.ui = prompt
        for projection in prompt:
            projection['generation'] = 10 if case == 'same-generation' else 11
        assert a.appear('POPUP_CONFIRM')
        if case == 'final-change':
            b.ui['toggles'][-1]['checked'] = True
        if case == 'wrong-prompt':
            b.ui['texts'][0]['text'] = 'Delete'
        if case == 'ok':
            assert a.click('POPUP_CONFIRM').semantic_id == 'mail/confirm/claim'
            assert b.taps == [(780, 502), (769, 506)]
            assert not a.appear('POPUP_CONFIRM')
        else:
            with pytest.raises(SemanticGateClosed):
                a.click('POPUP_CONFIRM')
            assert b.taps == [(780, 502)]
        assert counts == {'mail.mutation': 1}
