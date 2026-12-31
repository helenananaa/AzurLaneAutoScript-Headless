"""Exact typed mail confirmation wording."""

import pytest

from alas_headless.oracle.errors import SemanticGateClosed
from alas_headless.oracle.mail import classify_mail_confirmation_text


def test_en_empty_mail_is_not_authority_for_a_batch_claim_or_delete():
    from dataclasses import replace
    from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_text, make_ui, make_oracle
    root = 'OverlayCamera/Overlay/UIMain/MailConfirmationMsgboxUI(Clone)/adapt/window/'
    choices = root + 'button_container/'
    backend = FakeBackend([make_button(key, choices + key, raycast_top=None) for key in ('btn_ok', 'btn_not')])
    backend.ui = make_ui([make_text('No mail found meeting these conditions.', root + 'msg_panel/content'),
                          make_text('Confirm', choices + 'btn_ok/Text'), make_text('Cancel', choices + 'btn_not/Text')])
    oracle = make_oracle(backend)
    with pytest.raises(SemanticGateClosed):
        oracle.mail_confirmation_kind()
    package = 'com.YoStarEN.AzurLane'
    oracle.fingerprint = replace(oracle.fingerprint, package=package)
    for projection in (backend.ui, backend.snapshot, backend.buttons):
        projection['package'] = package
    assert oracle.mail_confirmation_kind() == 'empty'
    backend.ui['texts'][0]['text'] = 'Delete all mail?'
    with pytest.raises(SemanticGateClosed):
        oracle.mail_confirmation_kind()
    assert not backend.taps


@pytest.mark.parametrize('cn', [False, True])
@pytest.mark.parametrize('case', ['ok', 'inherited', 'claim', 'stale', 'wrong_selection', 'different_text',
                                  'wrong_icon', 'duplicate', 'truncated', 'covered', 'wrong_pid', 'foreign',
                                  'toggle_truncated', 'legacy', 'wrong_locale', 'other_filter', 'changed_owner',
                                  'no_toggles', 'no_images'])
def test_collected_only_requires_current_request_and_attachment_protection(cn, case):
    from dataclasses import replace
    from types import SimpleNamespace as NS
    from tests.semantic_support.observer_fixtures import (
        FakeBackend, make_button, make_text, make_toggle, make_image, make_ui, make_oracle,
    )
    root = 'OverlayCamera/Overlay/UIMain/MailConfirmationMsgboxUI(Clone)/adapt/window/'
    options = 'UICamera/Canvas/UIOrigin/MailMgrMsgboxUI(Clone)/window/frame/toggle_group/'
    message = ('Would you like to delete all your selected mail? '
               '<color=#238c40>(Mail with unclaimed items will not be deleted.)</color>')
    if cn != (case == 'wrong_locale'):
        message = '确定要删除选中的已读邮件吗？<color=#238c40>（未领取附件的邮件将会保留）</color>'
    if case == 'different_text':
        message = message.replace('not ', '').replace('保留', '删除')
    if case == 'legacy':
        message = '※是否删除所有选中的邮件'
    if case == 'changed_owner':
        options = options.replace('UIOrigin', 'UIMain')
    texts = [make_text(message, root + 'msg_panel/content')]
    images, buttons = [], []
    for key, label, x, sprite in [('btn_ok', 'Confirm', 769, 'extend_buy_big'),
                                  ('btn_not', 'Cancel', 509, 'button_gray_new_big')]:
        path = root + 'button_container/' + key
        button = make_button(key, path, x, 506, raycast_top=False if case == 'covered' else None)
        buttons.append(button)
        images.append(dict(make_image(path, sprite, button['adb_bounds']), raycast_target=True))
        if cn:
            label = '确定' if key == 'btn_ok' else '取消'
        texts.append(make_text(label, path + '/Text'))
    if case == 'wrong_icon':
        images[0]['sprite'] = 'other'
    if case == 'duplicate':
        buttons.append(dict(buttons[0]))
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts, images=images, toggles=[
        make_toggle(options + 'all', checked=case != 'wrong_selection'),
        make_toggle(options + 'filter', checked=case == 'other_filter')])
    oracle = make_oracle(backend)
    if case == 'toggle_truncated':
        backend.ui['toggle_truncated'] = True
    if case in ('no_toggles', 'no_images'):
        backend.ui['method_mask'] &= ~(1 if case == 'no_toggles' else 8)
    package = 'com.bilibili.azurlane' if cn else 'com.YoStarEN.AzurLane'
    oracle.fingerprint = replace(oracle.fingerprint, package=package)
    for projection in (backend.ui, backend.snapshot, backend.buttons):
        projection['package'] = package
    if case == 'truncated':
        backend.ui['image_truncated'] = True
    if case == 'foreign':
        backend.foreground = 'other/.Activity'
    if case == 'wrong_pid':
        backend.snapshot['pid'] += 1
    request = NS(semantic_id='mail/manage/claim' if case == 'claim' else 'mail/manage/delete',
                 generation=10 if case == 'stale' else 9)
    if case == 'ok':
        with pytest.raises(SemanticGateClosed):
            oracle.mail_confirmation_kind()
        assert oracle.mail_confirmation_kind(inspect_only=True) == 'collected-only'
        assert oracle.click_collected_mail_confirm(request).semantic_id == 'mail/confirm/delete-collected'
        assert backend.taps == [(769, 506)]
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.click_collected_mail_confirm(None if case == 'inherited' else request)
        assert not backend.taps


def test_current_cn_read_mail_delete_confirmation():
    text = (
        "确定要删除选中的已读邮件吗？"
        "<color=#238c40>（未领取附件的邮件将会保留）</color>"
    )
    assert classify_mail_confirmation_text(text) == "delete"


def test_unreviewed_mail_delete_wording_stays_closed():
    with pytest.raises(SemanticGateClosed, match="unsupported"):
        classify_mail_confirmation_text("确定要删除所有邮件吗？")
