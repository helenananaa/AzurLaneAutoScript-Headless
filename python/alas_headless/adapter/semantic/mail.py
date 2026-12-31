"""Mail for the typed ALAS boundary."""

from __future__ import annotations

import time
from dataclasses import replace

from ...oracle.mail import COLLECTED_MAIL
from ...alas_mail_config_contract import (
    AlasMailConfigSnapshot,
    validate_alas_mail_config,
)
from ...semantic_oracle import SemanticGateClosed, SemanticTargetMissing
from .contracts import AlasSemanticActionDeferred, AlasSemanticUnmapped, _MailFlowContext
from .dispatch_result import UNHANDLED
from .resources import (
    MAIL_CLICK_RESOURCES,
    MAIL_TOGGLE_TARGETS,
    MAIL_VIRTUAL_RESOURCES,
    MISSION_VIRTUAL_RESOURCES,
)


class MailAdapterPorts:
    """Mail ports on the shared adapter context."""

    def _pending_mail_kind(self, reader=None):
        reader = self.oracle if reader is None else reader
        context = self._mail_context
        if context.confirmation_consumed and context.pending_confirmation is None:
            # A delayed popup after our own acknowledgement is not an
            # inherited request. Wait for ALAS to start its next batch.
            return None
        if (context.pending_confirmation == 'delete' and context.collected_delete_request is not None
                or context.pending_confirmation == 'claim' and context.selected_claim_request is not None):
            return reader.mail_confirmation_kind(inspect_only=True)
        return reader.mail_confirmation_kind()

    def mail_reward_active(self) -> bool:
        """Return whether ALAS currently owns the white-mail flow."""

        return self._mail_context is not None

    def validate_mail_config(self, **values: object) -> AlasMailConfigSnapshot:
        return validate_alas_mail_config(**values)

    def begin_mail(self) -> None:
        """Open one ALAS-owned mail state-machine invocation."""

        self._package_gate()
        if (
            self._mail_context is not None
            or self._login_flow.active
            or self._mission_context is not None
            or self._research_context is not None
            or self._dorm_context is not None
            or self._supply_pack_context is not None
            or self._minigame_context is not None
            or self._build_context is not None
            or self._commission_context is not None
            or self._campaign_context is not None
        ):
            raise SemanticGateClosed("nested semantic ALAS flow is not allowed")
        self._mail_context = _MailFlowContext(
            passive_transition_until=time.monotonic() + 20.0,
        )

    def end_mail(self) -> None:
        self._mail_context = None

    def _known_mail_surface_exists(self) -> bool:
        return any(
            self.oracle.exists(semantic_id)
            for semantic_id in (
                "main/mail",
                "mail/page/back",
                "mail/manage",
                "mail/manage/back",
                "mail/manage/claim",
                "mail/manage/delete",
                "reward/award-info/close",
                "reward/award-info1/close",
            )
        )

    def _appear_mail_entry(self, name):
        if self._mail_context is not None:
            context = self._mail_context
            if time.monotonic() <= context.leaving_page_until:
                if name in (
                    "MAIN_GOTO_CAMPAIGN",
                    "MAIN_GOTO_CAMPAIGN_WHITE",
                ):
                    return self.oracle.main_page_visible()
                return False
            if not context.initial_surface_probed:
                context.surface_kind = self.oracle.mail_surface_kind()
                context.initial_surface_probed = True
                if context.surface_kind in ("manager", "page", "confirmation"):
                    context.recovered_existing_page = True
            surface = context.surface_kind
            if surface == "blocked":
                if name == "POPUP_CONFIRM":
                    return self.oracle.enabled("overlay/network-reconnect/confirm")
                if name == "POPUP_CANCEL":
                    return self.oracle.enabled("overlay/network-reconnect/cancel")
                return False
            if surface in ("manager", "page"):
                if name == "MAIL_CHECK":
                    return True
                if name == "MAIL_MANAGE":
                    return surface == "manager"
                if name == "GOTO_MAIN_WHITE":
                    return True
                if name in (
                    "MAIN_GOTO_CAMPAIGN",
                    "MAIN_GOTO_CAMPAIGN_WHITE",
                ):
                    return False
                if name not in (
                    "POPUP_CONFIRM",
                    "POPUP_CANCEL",
                    "POPUP_CONFIRM_UI_ADDITIONAL",
                    "POPUP_CONFIRM_MAIL_CLAIM",
                    "POPUP_CONFIRM_MAIL_QUIT",
                    *MAIL_VIRTUAL_RESOURCES,
                ):
                    return False
        return UNHANDLED

    def _appear_mail(self, name):
        if (self._mail_context is None and name == "GOTO_MAIN_WHITE"
                and any(self.oracle.observation_target_present(target)
                        and self.oracle.enabled(target)
                        for target in ('mail/manage/back', 'mail/page/back'))):
            # Other tasks can inherit this overlay. The native page recovery
            # owns its exact back edge, then rediscovers the underlying MailUI.
            return True
        if self._mail_context is not None and name == "MAIL_MANAGE":
            return bool(
                self.oracle.enabled("mail/manage")
                or self.oracle.enabled("mail/manage/back")
            )
        if self._mail_context is not None and name in ("POPUP_CONFIRM", "POPUP_CANCEL"):
            kind = self._pending_mail_kind()
            if kind == 'selected-claim':
                return self._mail_context.selected_claim_request is not None
            if kind == 'collected-only':
                return self._mail_context.collected_delete_request is not None
            if (
                kind is not None
                and self._mail_context.pending_confirmation is None
            ):
                self._mail_context.recovered_existing_page = True
                if kind == "empty":
                    self._mail_context.pending_confirmation = kind
                    self._mail_context.recovered_confirmation = False
                elif self._action_ledger.allowed("mail.mutation"):
                    self._mail_context.pending_confirmation = kind
                    self._mail_context.recovered_confirmation = True
            matched = bool(
                kind is not None
                and (
                    kind == self._mail_context.pending_confirmation
                    or (
                        kind == "empty"
                        and self._mail_context.pending_confirmation in ("claim", "delete")
                    )
                )
            )
            return matched
        if self._mail_context is not None and name == "MAIL_CHECK":
            # MailMgrMsgboxUI overlays, but does not replace, the MailUI page.
            # Preserve ALAS' page identity only while the exact manager back
            # control proves that this is the owned mail overlay.
            if self.oracle.enabled("mail/manage/back"):
                self._mail_context.recovered_existing_page = True
                return self.oracle.exists("mail/page/back")
            if self.oracle.enabled("mail/page/back"):
                # An interrupted prior invocation may leave the exact MailUI
                # page itself foregrounded with no manager overlay.
                self._mail_context.recovered_existing_page = True
                return True
        if (
            self._mail_context is not None
            and name in ("MAIN_GOTO_CAMPAIGN", "MAIN_GOTO_CAMPAIGN_WHITE")
        ):
            # ALAS uses the battle entrance as the new-main page identity.  On
            # return from MailUI it can mount one frame before the formation
            # entrance; only the complete exact main-page pair is a stable
            # destination for this flow.
            if self.oracle.enabled("mail/manage/back"):
                return False
            if self.oracle.enabled("mail/page/back"):
                return False
            return self.oracle.main_page_visible()
        if self._mail_context is not None and name in MAIL_VIRTUAL_RESOURCES:
            if name == "GOTO_MAIN_WHITE":
                return bool(
                    self.oracle.enabled("mail/manage/back")
                    or self.oracle.enabled("mail/page/back")
                )
            if name in ("GET_ITEMS_1", "GET_ITEMS_2"):
                return self._award_close_target() is not None
            if name == "MAIL_BATCH_CLAIM":
                return self.oracle.enabled("mail/manage/claim")
            if name == "MAIL_BATCH_DELETE":
                return self.oracle.enabled("mail/manage/delete")
            if name == "MAIL_WHITE_EMPTY":
                if (self.oracle.exists("mail/manage/back")
                        and self.oracle.enabled("mail/manage/back")):
                    # The manager can finish mounting between ALAS' claim
                    # probe and this empty-page probe. The next native loop
                    # owns its claim sentinel; never read the covered page.
                    return False
                # MailWhite probes this while it is still waiting for the
                # navigation click to mount MailUI.  An empty-mail reading
                # needs the exact page tree (and its count text), whereas a
                # pre-mount probe is only an ALAS control-flow sentinel.
                # Treat that transient state as a passive non-match.
                if not self.oracle.exists("mail/page/back"):
                    return False
                return self.oracle.mail_is_empty()
            return False
        if (
            self._mail_context is None
            and name in MAIL_VIRTUAL_RESOURCES
            and name not in MISSION_VIRTUAL_RESOURCES
        ):
            if name == 'GOTO_MAIN_WHITE':
                reader = self._frame_or_live_observation_oracle()
                if not any(reader.exists(target) for target in
                           ('mail/manage/back', 'mail/page/back')):
                    # Native UI discovery probes this before campaign's
                    # withdrawal confirmation. A complete frame without a
                    # Mail back control proves absence, not flow misuse.
                    return False
            if self._inherited_login_allows_passive_probe():
                # Native page discovery can inherit LoginUI2 while another
                # task still owns the adapter. This is only a mail absence
                # probe; the reviewed login input port keeps its own checks.
                return False
            if (
                self.oracle.daily_page_visible()
                or self.oracle.daily_precombat_visible()
            ):
                # ui_get_current_page() probes the white-theme mail escape
                # before DAILY_CHECK.  A typed Daily root proves that this is
                # only a page-enumeration miss, not mail-flow misuse.
                return False
            if self._commission_context is not None:
                # ui_get_current_page() probes Mail's white-theme escape while
                # a restarted Commission invocation may still be inside one
                # of the typed multi-reward popups. It is presence-only here.
                return False
            raise AlasSemanticUnmapped(
                "ALAS mail resource used outside mail flow: {0}".format(name)
            )
        return UNHANDLED

    def _click_mail_blocked(self, name):
        if (
            self._mail_context is not None
            and self._mail_context.surface_kind == "blocked"
            and name in ("POPUP_CONFIRM", "POPUP_CANCEL")
        ):
            target = (
                "overlay/network-reconnect/confirm"
                if name == "POPUP_CONFIRM"
                else "overlay/network-reconnect/cancel"
            )
            receipt = self.oracle.click(target)
            self._mail_context.initial_surface_probed = False
            self._mail_context.surface_kind = None
            return receipt
        return UNHANDLED

    def _click_mail_manager(self, name):
        if self._mail_context is not None and name == "MAIL_MANAGE":
            # The same ALAS resource opens and closes management. Never
            # invert its original direction while waiting for the raycast.
            before = self._frame_or_live_observation_oracle()
            closing = before.enabled("mail/manage/back")
            target = 'mail/manage/back' if closing else 'mail/manage'
            reader = self._fresh_input_oracle()
            for _ in range(5):
                if reader.enabled('mail/manage/back') and not closing:
                    raise SemanticTargetMissing('mail management already opened')
                if reader.enabled(target):
                    break
                state = reader.read_state()
                if not reader.exists(target) or reader._blocking_rules(state, target):
                    break
                time.sleep(.15)
                reader = self._fresh_input_oracle()
                current = reader.read_state()
                if (current.scene_handle != state.scene_handle
                        or current.snapshot['pid'] != state.snapshot['pid'] or current.generation < state.generation):
                    raise SemanticGateClosed('mail manager owner changed while opening')
            if not closing and reader.enabled('mail/manage/back'):
                raise SemanticTargetMissing('mail management already opened')
            return reader.click(target)
        if self._mail_context is not None and name == "POPUP_CONFIRM":
            # Route the shared ALAS popup asset through the owned mail flow
            # before the generic mapping can interpret it as a network
            # reconnect confirmation.
            context = self._mail_context
            # Classify and confirm on the very same prepared frame. A live
            # second read may have crossed into the next manager or reward.
            reader = self._fresh_input_oracle()
            kind = self._pending_mail_kind(reader)
            if kind == 'selected-claim':
                request, filters = context.selected_claim_request, context.claim_selection
                if context.pending_confirmation != 'claim' or request is None or not filters:
                    raise SemanticGateClosed('邮件领取缺少本次筛选请求')
                context.selected_claim_request = context.pending_confirmation = None
                context.claim_selection = ()
                context.confirmation_consumed = True
                context.recovered_confirmation = False
                return reader.click_selected_mail_confirm(request, filters)
            if kind == 'collected-only':
                request = context.collected_delete_request
                if context.pending_confirmation != 'delete' or request is None:
                    raise SemanticGateClosed('邮件清理缺少本次任务请求')
                # Consume before dispatch. Never replay a confirmation on
                # transport failure, stale frames, or a delayed server reply.
                context.collected_delete_request = None
                context.pending_confirmation = None
                context.confirmation_consumed = True
                context.recovered_confirmation = False
                receipt = reader.click_collected_mail_confirm(request)
                for _ in range(30):
                    after = self._live_oracle.read_state()
                    if (after.generation > receipt.generation
                            and not any(b.active_in_hierarchy and '/MailConfirmationMsgboxUI(Clone)/' in b.path
                                        for b in after.buttons)
                            and self._live_oracle.enabled('mail/manage/delete')):
                        return receipt
                    time.sleep(.2)
                raise SemanticGateClosed('邮件清理结果尚未核实，未重复确认')
            if kind is None:
                # The positive screenshot may precede an already accepted
                # confirmation producing its reward. No current prompt means
                # no input; native click_if_present returns to its own loop.
                raise SemanticTargetMissing('mail confirmation disappeared before input')
            if not (
                kind == context.pending_confirmation
                or (
                    kind == "empty"
                    and context.pending_confirmation in ("claim", "delete")
                )
            ):
                raise SemanticGateClosed("mail confirmation identity changed")
            if kind not in ('claim', 'empty'):
                raise SemanticGateClosed('邮件领取不能用于确认清理')
            recovered = context.recovered_confirmation
            context.pending_confirmation = None
            context.collected_delete_request = context.selected_claim_request = None
            context.claim_selection = ()
            context.recovered_confirmation = False
            context.confirmation_consumed = True

            def confirm():
                if reader.mail_confirmation_kind() != kind:
                    raise SemanticGateClosed('邮件确认内容有变化，未重复提交')
                result = reader.click('mail/confirm/claim')
                return replace(result, semantic_id='mail/confirm/empty') if kind == 'empty' else result

            if recovered and kind != 'empty':
                return self._dispatch_mutation('mail.mutation', confirm)
            return confirm()
        return UNHANDLED

    def _click_mail(self, name):
        if (name == "GOTO_MAIN_WHITE" and self._mail_context is None
                and self.oracle.observation_target_present("mail/manage/back")
                and self.oracle.enabled("mail/manage/back")):
            receipt = self.oracle.click("mail/manage/back")
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if (self.oracle.read_state().generation > receipt.generation
                        and not self.oracle.observation_target_present("mail/manage/back")
                        and self.oracle.enabled("mail/page/back")):
                    return receipt
                time.sleep(0.2)
            raise SemanticGateClosed("mail manager return did not restore mail page")
        if (name == "GOTO_MAIN_WHITE" and self._mail_context is None
                and self.oracle.observation_target_present("mail/page/back")
                and self.oracle.enabled("mail/page/back")):
            # ALAS may start another task while an earlier Mail invocation
            # left its page open. The generic page graph still owns this
            # exact return edge; it need not enter the Mail reward flow.
            receipt = self.oracle.click("mail/page/back")
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if (self.oracle.read_state().generation > receipt.generation
                        and self.oracle.main_page_visible()
                        and not self.oracle.observation_target_present("mail/page/back")):
                    return receipt
                time.sleep(0.2)
            raise SemanticGateClosed("mail page return did not reach main")
        if self._mail_context is not None and name in MAIL_CLICK_RESOURCES:
            toggle_target = MAIL_TOGGLE_TARGETS.get(name)
            if toggle_target is not None:
                return self.oracle.click_toggle(toggle_target)
            if name in ("MAIL_BATCH_CLAIM", "MAIL_BATCH_DELETE"):
                # MailWhite reuses MAIL_BATCH_CLAIM as its generic dismiss
                # input after a successful claim has opened an award popup.
                # That input is a read-only popup-close continuation, not a
                # second manager mutation.  The manager action is no longer
                # actionable behind that foreground popup, which gives this
                # otherwise overloaded ALAS input an exact typed meaning.
                target = (
                    "mail/manage/claim"
                    if name == "MAIL_BATCH_CLAIM"
                    else "mail/manage/delete"
                )
                if name == "MAIL_BATCH_CLAIM" and not self.oracle.enabled(target):
                    award_target = self._award_close_target()
                    if award_target is not None:
                        return self.oracle.click(award_target)
                known_client = getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) in COLLECTED_MAIL
                claiming = name == 'MAIL_BATCH_CLAIM'
                native = self._action_ledger.in_native_task
                requested = self._mail_context.requested_filters
                self._mail_context.requested_filters = ()
                if native and (not known_client or not requested or self._mail_context.pending_confirmation is not None):
                    raise AlasSemanticActionDeferred('邮件缺少原版本次筛选结果，未领取或清理')
                reader = self._fresh_input_oracle() if known_client else self.oracle
                filters = reader.mail_selection(manager_request=True) if known_client and claiming else ()
                if native:
                    active = filters if claiming else reader.mail_selection(all_mail=True, manager_request=True)
                    if set(requested) != set(active):
                        raise AlasSemanticActionDeferred('邮件实际筛选与原版请求不符，未领取或清理')
                receipt = self._dispatch_mutation('mail.mutation', lambda: reader.click(target))
                self._mail_context.selected_claim_request = receipt if filters else None
                self._mail_context.claim_selection = filters
                self._mail_context.pending_confirmation = (
                    "claim" if name == "MAIL_BATCH_CLAIM" else "delete"
                )
                self._mail_context.confirmation_consumed = False
                self._mail_context.recovered_confirmation = False
                self._mail_context.collected_delete_request = (
                    receipt if not claiming and known_client else None)
                return receipt
            if name == "GOTO_MAIN_WHITE":
                if self._mail_context.surface_kind == "manager" or self.oracle.enabled("mail/manage/back"):
                    # Recovery may begin on a manager overlay left by an
                    # interrupted prior ALAS invocation. Its exact enabled
                    # back target is sufficient to dismiss only that overlay.
                    receipt = self.oracle.click("mail/manage/back")
                    self._mail_context.initial_surface_probed = False
                    self._mail_context.surface_kind = None
                    return receipt
                if not (
                    self._mail_context.entry_clicked
                    or self._mail_context.recovered_existing_page
                ):
                    raise SemanticGateClosed("mail entry identity is not proven")
                receipt = self.oracle.click("mail/page/back")
                self._mail_context.initial_surface_probed = False
                self._mail_context.surface_kind = None
                self._mail_context.leaving_page_until = time.monotonic() + 12.0
                return receipt
            if name in ("GET_ITEMS_1", "GET_ITEMS_2"):
                target = self._award_close_target()
                if target is None:
                    raise SemanticGateClosed("reviewed mail reward popup is absent")
                return self.oracle.click(target)
        return UNHANDLED
