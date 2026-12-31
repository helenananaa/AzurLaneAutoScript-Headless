"""Mail for the typed ALAS boundary."""

from __future__ import annotations

import re
from typing import Optional, Tuple
from .contracts import ActionReceipt, OracleState
from .errors import SemanticGateClosed


CN = 'com.bilibili.azurlane'
EN = 'com.YoStarEN.AzurLane'
EN_CLAIM = '* Would you like to claim the items of all selected mail?'
CLAIM_TEXT = {CN: '※是否领取所有选中的邮件', EN: EN_CLAIM}
COLLECTED_MAIL = {
    CN: '确定要删除选中的已读邮件吗？<color=#238c40>（未领取附件的邮件将会保留）</color>',
    EN: ('Would you like to delete all your selected mail? '
         '<color=#238c40>(Mail with unclaimed items will not be deleted.)</color>'),
}


def classify_mail_confirmation_text(value: str) -> str:
    plain = "".join(value.split())
    if plain == CLAIM_TEXT[CN]:
        return "claim"
    if plain in (
        "※是否删除所有选中的邮件",
        COLLECTED_MAIL[CN],
    ):
        return "delete"
    if plain == "没有符合条件的邮件":
        return "empty"
    raise SemanticGateClosed("mail confirmation text is unsupported")


class MailOracle:
    """Mail operations sharing the oracle frame and input boundary."""

    def mail_count(self) -> Tuple[int, int]:
        """Return the explicit ``used/capacity`` marker from the pinned mail page."""

        button_state = self.read_state()
        return self._mail_count_from_state(button_state)

    def _mail_count_from_state(self, button_state: OracleState) -> Tuple[int, int]:
        page_back = self._unique(button_state, "mail/page/back")
        if not page_back.actionable or self._blocking_rules(
            button_state, "mail/page/back"
        ):
            raise SemanticGateClosed("mail page identity is not safely actionable")

        ui_state = self.read_text_state()
        suffix = "MailUI(Clone)/adapt/main/content/left/left_content/top/count"
        matches = tuple(
            item
            for item in ui_state.texts
            if item.path.endswith(suffix)
            and item.name == "count"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if len(matches) != 1:
            raise SemanticGateClosed("mail count marker is absent or ambiguous")
        plain = re.sub(r"<[^>]*>", "", matches[0].text).strip()
        count_match = re.fullmatch(r"(\d{1,3})/(\d{1,3})", plain)
        if count_match is None:
            raise SemanticGateClosed("mail count marker is malformed")
        used = int(count_match.group(1))
        capacity = int(count_match.group(2))
        if capacity <= 0 or used > capacity:
            raise SemanticGateClosed("mail count marker is inconsistent")
        return used, capacity

    def mail_surface_kind(self) -> Optional[str]:
        """Classify the exact mail layer from one atomic button snapshot."""

        state = self.read_state()
        if self._matches(state, "mail/confirm/claim") or self._matches(
            state, "mail/confirm/cancel"
        ):
            return "confirmation"
        if self._matches(state, "overlay/network-reconnect/confirm") or self._matches(
            state, "overlay/network-reconnect/cancel"
        ):
            # Text/label validation remains mandatory in enabled()/click().
            # This layer marker only prevents an underlying MailUI button from
            # being selected while a standard Msgbox owns the raycast surface.
            return "blocked"
        manager = self._matches(state, "mail/manage/back")
        if len(manager) > 1:
            raise SemanticGateClosed("mail manager back target is ambiguous")
        if manager and self._mail_manager_back_delegated_raycast_proven(state):
            return "manager"
        page = self._matches(state, "mail/page/back")
        if len(page) > 1:
            raise SemanticGateClosed("mail page back target is ambiguous")
        if page:
            return "page"
        return None

    def _mail_manager_back_delegated_raycast_proven(self, state: OracleState) -> bool:
        """Accept the exact UIOrigin manager back control despite false top-raycast."""

        matches = self._matches(state, "mail/manage/back")
        return bool(
            len(matches) == 1
            and matches[0].path.endswith("MailMgrMsgboxUI(Clone)/window/top/btnBack")
            and matches[0].active_in_hierarchy
            and matches[0].active_and_enabled
            and matches[0].interactable
            and matches[0].point is not None
            and matches[0].bounds is not None
            and not any("/Msgbox(Clone)/" in button.path for button in state.buttons)
        )

    def mail_is_empty(self) -> bool:
        """Classify empty mail only from the explicit typed counter."""

        state = self.read_state()
        blockers = self._blocking_rules(state, "mail/page/back")
        if blockers and all(rule.blocker_id == "loading" for rule in blockers):
            # A presence sentinel may see MailUI during its native load.
            # Do not read the covered counter or authorize a mail action.
            self._unique(state, "mail/page/back")
            return False
        if blockers and all(rule.blocker_id == "mail-manager" for rule in blockers):
            # A mounting manager already covers MailUI before its back or
            # claim control becomes actionable. This passive empty sentinel
            # must yield to ALAS' next frame, without reading the underlay.
            if len(self._matches(state, "mail/manage/back")) > 1:
                raise SemanticGateClosed("mail manager back target is ambiguous")
            return False
        used, _ = self._mail_count_from_state(state)
        return used == 0

    def mail_confirmation_kind(self, *, inspect_only=False) -> Optional[str]:
        """Recognize the exact white-mail batch claim/delete confirmation."""

        state = self.read_state()
        return self._mail_confirmation_from_state(state, inspect_only=inspect_only)

    def _mail_confirmation_from_state(self, state, *, inspect_only=False, exact_generation=False):
        confirm = self._matches(state, "mail/confirm/claim")
        cancel = self._matches(state, "mail/confirm/cancel")
        if not confirm and not cancel:
            return None
        ui_state = self.read_ui_state()
        en = self.fingerprint.package == "com.YoStarEN.AzurLane"
        if not state.generation <= ui_state.generation <= state.generation + (0 if exact_generation else 2):
            raise SemanticGateClosed("mail confirmation frames are incoherent")
        texts = tuple(
            item
            for item in ui_state.texts
            if any(
                item.path.endswith(suffix)
                for suffix in (
                    "MailConfirmationMsgboxUI(Clone)/adapt/window/item_panel/tip/confire_text",
                    "MailConfirmationMsgboxUI(Clone)/adapt/window/msg_panel/content",
                )
            )
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        confirm_labels = tuple(
            item
            for item in ui_state.texts
            if item.path.endswith(
                "MailConfirmationMsgboxUI(Clone)/adapt/window/button_container/btn_ok/Text"
            )
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        cancel_labels = tuple(
            item
            for item in ui_state.texts
            if item.path.endswith(
                "MailConfirmationMsgboxUI(Clone)/adapt/window/button_container/btn_not/Text"
            )
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        if (
            len(confirm) != 1
            or len(cancel) != 1
            or len(texts) != 1
            or len(confirm_labels) != 1
            or len(cancel_labels) != 1
            or "".join(confirm_labels[0].text.split()) != ("Confirm" if en else "确定")
            or "".join(cancel_labels[0].text.split()) != ("Cancel" if en else "取消")
        ):
            raise SemanticGateClosed("mail confirmation is incomplete or ambiguous")
        if self.fingerprint.package not in COLLECTED_MAIL:
            raise SemanticGateClosed("unrecognized mail client")
        if inspect_only:
            claim = texts[0].text.strip() == CLAIM_TEXT[self.fingerprint.package]
            if self._batch_mail_prompt(state, ui_state, texts[0], confirm[0], cancel[0], claim):
                return "selected-claim" if claim else "collected-only"
        if en:
            if (texts[0].path.endswith("MailConfirmationMsgboxUI(Clone)/adapt/window/msg_panel/content")
                    and texts[0].text.strip() == "No mail found meeting these conditions."):
                return "empty"
            raise SemanticGateClosed("美服邮件确认内容未识别，未领取或删除")
        kind = classify_mail_confirmation_text(texts[0].text)
        if kind == 'claim':
            raise SemanticGateClosed("邮件领取缺少本次请求或筛选证明，未领取")
        if kind == 'delete':
            # Classification alone must never turn an old or unprotected
            # deletion warning into the generic claim button.
            raise SemanticGateClosed("邮件清理缺少本次请求或未领取附件保护，未删除")
        return kind

    def _batch_mail_prompt(self, state, ui, content, confirm, cancel, claim):
        root = "OverlayCamera/Overlay/UIMain/MailConfirmationMsgboxUI(Clone)/adapt/window/"
        manager = "UICamera/Canvas/UIOrigin/MailMgrMsgboxUI(Clone)/window/frame/toggle_group/"
        message = (CLAIM_TEXT if claim else COLLECTED_MAIL)[self.fingerprint.package]
        panel = "item_panel/tip/confire_text" if claim else "msg_panel/content"
        if (content.path != root + panel or not content.bounds
                or content.text.strip() != message
                or state.generation != ui.generation or ui.method_mask & 0x9 != 0x9
                or ui.snapshot.get("toggle_truncated") is not False
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, "mail/confirm/claim")):
            return False
        for key, checked in (("all", not claim), ("filter", claim)):
            if [t.checked for t in ui.toggles if t.path == manager + key
                    and t.active_in_hierarchy and t.active_and_enabled] != [checked]:
                return False
        for button, name, sprite in ((confirm, "btn_ok", "extend_buy_big"), (cancel, "btn_not", "button_gray_new_big")):
            if (button.path != root + "button_container/" + name
                    or not button.active_in_hierarchy or not button.active_and_enabled
                    or not button.interactable or button.raycast_top is not None
                    or not button.bounds or not button.point or not button.bounds.contains(button.point)
                    or [(i.sprite, i.bounds) for i in ui.images if i.path == button.path
                        and i.active_in_hierarchy and i.active_and_enabled and i.raycast_target
                        and i.raycast_top is not False and not i.truncated] != [(sprite, button.bounds)]):
                return False
        return not cancel.bounds.contains(confirm.point)

    def mail_selection(self, *, all_mail=False, generation=None, manager_request=False):
        """Read only the native selection controls. Never read mail bodies."""
        state, ui = self._coherent_image_input_states()
        if (self.fingerprint.package not in CLAIM_TEXT or state.generation != ui.generation
                or (generation is not None and generation != state.generation)
                or not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or ui.skipped_count or ui.image_truncated or ui.method_mask & 1 == 0
                or ui.snapshot.get('toggle_truncated') is not False or ui.snapshot.get('text_truncated') is not False):
            raise SemanticGateClosed('邮件筛选状态不完整')
        selected = []
        controls = set()
        group = 'MailMgrMsgboxUI(Clone)/window/'
        owner = None
        if manager_request:
            target = 'mail/manage/delete' if all_mail else 'mail/manage/claim'
            owner = self._unique(state, target).path.partition(group)[0]
        names = ('all', 'filter') if all_mail else ('all', 'filter', 'cube', 'coins', 'oil', 'merit', 'gems')
        for name in names:
            matches = self._toggle_matches(ui, 'mail/manage/' + name)
            if (len(matches) != 1 or not matches[0].active_in_hierarchy
                    or not matches[0].active_and_enabled or id(matches[0]) in controls):
                raise SemanticGateClosed('邮件筛选项缺失或重复')
            prefix = matches[0].path.partition(group)[0]
            if owner is None:
                owner = prefix
            if not matches[0].bounds or prefix != owner:
                raise SemanticGateClosed('邮件筛选项与操作控件不属于同一管理页')
            controls.add(id(matches[0]))
            if matches[0].checked:
                selected.append(name)
        if all_mail:
            if selected != ['all']:
                raise SemanticGateClosed('邮件清理未选中全部，未提交')
            return ('all',)
        if (selected[:1] != ['filter'] or len(selected) < 2
                or any(t.active_in_hierarchy and t.checked and id(t) not in controls
                       and 'MailMgrMsgboxUI(Clone)/window/frame/toggle_group/' in t.path for t in ui.toggles)):
            raise SemanticGateClosed('邮件筛选范围无法核实')
        return tuple(selected[1:])

    def click_collected_mail_confirm(self, request):
        """Only the same ALAS batch request can confirm protected deletion."""
        return self._click_batch_mail(request, 'collected-only')

    def click_selected_mail_confirm(self, request, selection):
        return self._click_batch_mail(request, 'selected-claim', selection)

    def _click_batch_mail(self, request, kind, selection=None):
        claim = kind == 'selected-claim'
        state = self.read_state()
        if (self.fingerprint.package not in COLLECTED_MAIL
                or not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or request is None or request.semantic_id != ('mail/manage/claim' if claim else 'mail/manage/delete')
                or state.generation <= request.generation
                or self._mail_confirmation_from_state(
                    state, inspect_only=True, exact_generation=True) != kind
                or (claim and (not selection or self.mail_selection(generation=state.generation) != selection))):
            raise SemanticGateClosed('邮件请求、筛选项与确认框不一致，未提交')
        target = self._unique(state, 'mail/confirm/claim')
        point = target.point
        if (not 0 <= round(point.x) < self.fingerprint.width
                or not 0 <= round(point.y) < self.fingerprint.height
                or any(b is not target and b.actionable and b.bounds.contains(point) for b in state.buttons)
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed('邮件清理按钮被遮挡或游戏前台发生变化')
        self._tap(round(point.x), round(point.y))
        action = 'mail/confirm/claim' if claim else 'mail/confirm/delete-collected'
        return ActionReceipt(action, state.generation, point, target.bounds, target.path)

    def main_mail_unread_count(self) -> int:
        """Read the exact numeric badge attached to the pinned main mail Button."""

        button_state = self.read_state()
        mail = self._unique(button_state, "main/mail")
        if not mail.actionable or self._blocking_rules(button_state, "main/mail"):
            raise SemanticGateClosed("main mail identity is not safely actionable")
        ui_state = self.read_ui_state()
        suffix = "NewMainMellowTheme(Clone)/frame/top/btns/mail/Text"
        matches = tuple(
            item
            for item in ui_state.texts
            if item.name == "Text"
            and item.path.endswith(suffix)
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if not matches:
            return 0
        if len(matches) != 1 or re.fullmatch(r"[1-9]\d{0,2}", matches[0].text) is None:
            raise SemanticGateClosed("main mail unread badge is malformed or ambiguous")
        return int(matches[0].text)
