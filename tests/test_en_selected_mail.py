"""Both clients require the current ALAS filter request and exact confirmation."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.oracle.mail import CN, EN
from tests.semantic_support.adapter_fixtures import FakeOracle
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_toggle, make_ui,
)


def claim(case='ok', package=EN):
    root = 'OverlayCamera/Overlay/UIMain/MailConfirmationMsgboxUI(Clone)/adapt/window/'
    group = 'UICamera/Canvas/UIOrigin/MailMgrMsgboxUI(Clone)/window/frame/toggle_group/'
    buttons, images = [], []
    text = '* Would you like to claim the items of all selected mail?'
    if (package == CN) != (case == 'foreign'):
        text = '※是否领取所有选中的邮件'
    if case == 'wording':
        text = text.replace('claim the items of', 'remove').replace('领取', '删除')
    path = 'msg_panel/content' if case == 'path' else 'item_panel/tip/confire_text'
    texts = [make_text(text, root + path)]
    for key, label, x, sprite in [('btn_ok', 'Confirm', 769, 'extend_buy_big'),
                                  ('btn_not', 'Cancel', 509, 'button_gray_new_big')]:
        path = root + 'button_container/' + key
        button = make_button(key, path, x, 506, raycast_top=None)
        buttons.append(button)
        images.append(dict(make_image(path, sprite, button['adb_bounds']), raycast_target=True))
        if package == CN:
            label = '确定' if key == 'btn_ok' else '取消'
        texts.append(make_text(label, path + '/Text'))
    toggles = [make_toggle(group + 'all', checked=case == 'all'), make_toggle(group + 'filter', True)]
    for i, sprite in enumerate(('20001', 'gold', 'oil', 'exploit', 'gem')):
        if case == 'missing' and i == 1:
            continue
        path = group + 'filter/content/toggle_tpl' + ('(Clone)' if i else '')
        box = dict(left=100+i*90, top=240, right=170+i*90, bottom=300)
        toggles.append(make_toggle(path, checked=(i == 3 and case != 'empty') or (case == 'added' and i == 4),
                                   bounds=box, x=135+i*90, y=270))
        images.append(make_image(path + '/Icon', sprite, box))
    if case == 'duplicate':
        toggles.append(toggles[-2].copy())
    if case == 'unknown':
        toggles.append(make_toggle(group + 'filter/content/unrecognized', True))
    if case == 'covered':
        buttons.append(make_button('cover', root + 'other', 769, 506))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images, toggles=toggles)
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=package)
    for projection in (b.ui, b.buttons, b.snapshot):
        projection['package'] = package
    if case == 'stale':
        b.ui['generation'] += 1
    elif case == 'foreground':
        b.foreground = 'other/.Activity'
    elif case == 'truncated':
        b.ui['toggle_truncated'] = True
    elif case == 'incomplete':
        b.ui['method_mask'] &= ~1
    elif case == 'text':
        b.ui['text_truncated'] = True
    elif case == 'icons':
        b.ui['image_truncated'] = True
    return b, o


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('case', ['ok', 'wording', 'path', 'added', 'empty', 'unknown', 'duplicate', 'missing',
                                  'foreign', 'text', 'icons', 'incomplete',
                                  'covered', 'truncated', 'stale', 'all', 'foreground', 'older', 'delete', 'absent'])
def test_selected_claim_needs_live_receipt_and_matching_toggles(case, package):
    b, o = claim(case, package)
    request = NS(semantic_id='mail/manage/delete' if case == 'delete' else 'mail/manage/claim',
                 generation=11 if case == 'older' else 9)
    with pytest.raises(SemanticGateClosed):
        o.mail_confirmation_kind()
    if case == 'ok':
        assert o.mail_selection() == ('merit',)
        assert o.mail_confirmation_kind(inspect_only=True) == 'selected-claim'
        assert o.click_selected_mail_confirm(request, ('merit',)).semantic_id == 'mail/confirm/claim'
        assert b.taps == [(769, 506)]
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_selected_mail_confirm(None if case == 'absent' else request, ('merit',))
        assert not b.taps


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('case', ['ok', 'empty', 'error'])
def test_native_claim_has_one_confirm_in_current_flow(case, package):
    o = FakeOracle()
    o.fingerprint = NS(package=package)
    o.enabled_values['mail/manage/claim'] = True
    o.mail_selection = Mock(return_value=('merit',))
    o.mail_confirmation_kind = lambda *, inspect_only=False: (
        'empty' if case == 'empty' else 'selected-claim' if inspect_only else None)
    reply = NS(semantic_id='mail/confirm/claim', generation=12)
    o.click_selected_mail_confirm = Mock(return_value=reply)
    a = AlasSemanticAdapter(o, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    request = a.click('MAIL_BATCH_CLAIM')
    assert a.appear('POPUP_CONFIRM')
    if case == 'error':
        o.click_selected_mail_confirm.side_effect = ConnectionError
        with pytest.raises(ConnectionError):
            a.click('POPUP_CONFIRM')
    elif case == 'empty':
        assert a.click('POPUP_CONFIRM').semantic_id == 'mail/confirm/empty'
    else:
        assert a.click('POPUP_CONFIRM') is reply
    if case == 'empty':
        o.click_selected_mail_confirm.assert_not_called()
    else:
        o.click_selected_mail_confirm.assert_called_once_with(request, ('merit',))
    assert not a.appear('POPUP_CONFIRM')
    assert a._mail_context.selected_claim_request is None and not a._mail_context.claim_selection


@pytest.mark.parametrize('package', [CN, EN])
@pytest.mark.parametrize('case', ['claim', 'all', 'wrong-kind', 'all-plus-filter', 'stale', 'pid',
                                  'owner', 'mixed', 'missing', 'duplicated', 'other-generation'])
def test_request_binds_to_one_manager_and_its_own_filters(package, case):
    b, o = claim(package=package)
    group = 'MailMgrMsgboxUI(Clone)/window/'
    root = 'UICamera/Canvas/UIOrigin/' + group
    use_all = case in ('all', 'all-plus-filter', 'wrong-kind')
    target = 'btn_delete' if use_all else 'btn_get'
    buttons = [make_button(target, root + 'button_container/' + target, 801, 506)]
    b.buttons['buttons'] = buttons
    b.ui.update(texts=[], text_count=0, images=b.ui['images'][2:], image_count=len(b.ui['images']) - 2)
    if case in ('all', 'all-plus-filter'):
        b.ui['toggles'][0]['checked'] = True
        b.ui['toggles'][1]['checked'] = case == 'all-plus-filter'
    if case == 'mixed':
        b.ui['toggles'][0]['path'] = 'other/' + group + 'frame/toggle_group/all'
    if case == 'owner':
        buttons[0]['path'] = 'other/' + group + 'button_container/btn_get'
    if case == 'stale':
        b.ui['generation'] += 1
    if case == 'pid':
        b.snapshot['pid'] += 1
    if case == 'missing':
        buttons.clear()
    if case == 'duplicated':
        buttons.append(buttons[0].copy())
    b.buttons['button_count'] = len(buttons)
    if case in ('claim', 'all'):
        assert o.mail_selection(all_mail=use_all, manager_request=True) == (('all',) if use_all else ('merit',))
    else:
        with pytest.raises(SemanticGateClosed):
            o.mail_selection(all_mail=use_all, manager_request=True,
                             generation=9 if case == 'other-generation' else None)
    assert not b.taps


def test_current_prompt_and_final_click_share_the_prepared_frame():
    b, frozen = claim()
    live = FakeOracle()
    live.fingerprint = NS(package=EN)
    live.enabled_values['mail/manage/claim'] = True
    live.mail_selection = Mock(return_value=('merit',))
    a = AlasSemanticAdapter(live, lambda: None, allow_mail_mutations=True)
    a.begin_mail()
    a.click('MAIL_BATCH_CLAIM')
    a._mail_context.selected_claim_request = NS(semantic_id='mail/manage/claim', generation=9)
    live.mail_confirmation_kind = Mock(side_effect=AssertionError('unexpected second projection'))
    with a.prepared_input_frame(lambda: frozen):
        assert a.click('POPUP_CONFIRM').semantic_id == 'mail/confirm/claim'
    assert b.taps == [(769, 506)] and live.click_calls == ['mail/manage/claim']
