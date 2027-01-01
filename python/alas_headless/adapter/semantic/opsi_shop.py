"""Opsi shop for the typed ALAS boundary."""

from __future__ import annotations

import time
from ...semantic_oracle import ActionReceipt, ObserverTransportError, SemanticGateClosed


class OpsiShopAdapterPorts:
    """Opsi shop ports on the shared adapter context."""

    def purchase_operation_siren_shop_item_once(
        self,
        index: int,
        expected_name: str,
        expected_price: int,
        *,
        scroll_history=None,
    ) -> ActionReceipt:
        """Purchase exactly one proven unified Operation Siren shop item."""

        self._require_action_grant("shop.purchase")
        before_items = self.oracle._retry_transition_read(
            self.oracle.operation_siren_shop_items,
            attempts=8,
            interval_seconds=0.2,
        )
        matches = tuple(item for item in before_items if item.index == index)
        if len(matches) != 1:
            raise SemanticGateClosed("selected Operation Siren shop item is absent")
        before = matches[0]
        if before.canonical_name != expected_name or before.price != expected_price:
            raise SemanticGateClosed("selected Operation Siren shop item identity changed")
        if before.currency != "SpecialExchangeTicket":
            raise SemanticGateClosed(
                "selected Operation Siren shop currency is not qualified"
            )
        if before.remaining <= 0:
            raise SemanticGateClosed("selected Operation Siren shop item is sold out")
        before_currency = self.oracle._retry_transition_read(
            self.oracle.operation_siren_shop_currency,
            attempts=8,
            interval_seconds=0.2,
        )
        if before_currency < expected_price:
            raise SemanticGateClosed("Operation Siren shop currency is insufficient")

        reader = self.oracle
        if (self._frame_observation_oracle is not None and self._input_frame_refresher is not None
                and reader.fingerprint.package == "com.bilibili.azurlane"):
            from ...oracle.opsi_port_card import reveal

            def refresh(delay):
                time.sleep(delay)
                self._package_gate()
                return self._fresh_input_oracle()

            # Keep any scroll strictly outside the item-tap recovery scope.
            reader = reveal(self._fresh_input_oracle(), before, before_currency, refresh,
                            scroll_history if scroll_history is not None else [])
        try:
            opened = reader.click_operation_siren_shop_item(index, expected_name, expected_price)
        except ObserverTransportError:
            # ``adb shell input tap`` can execute on-device while its host
            # acknowledgement times out.  Continue only when the exact
            # quantity-one dialog proves that this item click committed.
            if self.oracle.shop_purchase_dialog_quantity(before.display_name) != 1:
                raise
        else:
            if isinstance(opened, ActionReceipt):
                self._record_direct_action('opsi_shop', opened)
        deadline = time.monotonic() + 5.0
        while True:
            quantity = self.oracle.shop_purchase_dialog_quantity(before.display_name)
            if quantity is not None:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed(
                    "Operation Siren shop purchase dialog did not open"
                )
            time.sleep(0.2)
        if quantity != 1:
            raise SemanticGateClosed(
                "Operation Siren shop purchase did not default to one item"
            )
        receipt = self._dispatch_mutation(
            "shop.purchase",
            lambda: self.oracle.click_shop_purchase_confirm(before.display_name, 1),
        )
        self._record_direct_action('opsi_shop', receipt)
        deadline = time.monotonic() + 120.0
        while True:
            if self.oracle.shop_purchase_dialog_quantity(before.display_name) is None:
                if self.oracle.award_info_page_visible():
                    closed = self.oracle.click_exercise_award_info_close()
                    self._record_direct_action('opsi_shop', closed)
                    time.sleep(0.5)
                try:
                    after_items = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_shop_items,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                    after_currency = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_shop_currency,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                except SemanticGateClosed:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
                    continue
                after = next(
                    (item for item in after_items if item.index == index), None
                )
                if after is None:
                    raise SemanticGateClosed(
                        "purchased Operation Siren shop item disappeared"
                    )
                if (
                    after.canonical_name != before.canonical_name
                    or after.price != before.price
                    or after.remaining != before.remaining - 1
                    or after_currency != before_currency - before.price
                ):
                    raise SemanticGateClosed(
                        "Operation Siren shop purchase postcondition changed"
                    )
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed(
                    "Operation Siren shop purchase confirmation did not settle"
                )
            time.sleep(0.25)

    def resume_operation_siren_shop_purchase_once(
        self,
        index: int,
        expected_name: str,
        expected_display_name: str,
        expected_price: int,
        before_remaining: int,
        before_currency: int,
    ) -> ActionReceipt:
        """Resume an exact quantity-one dialog after an ambiguous item tap."""

        self._require_action_grant("shop.purchase")
        if self.oracle.shop_purchase_dialog_quantity(expected_display_name) != 1:
            raise SemanticGateClosed(
                "Operation Siren shop recovery dialog is absent or changed"
            )
        receipt = self._dispatch_mutation(
            "shop.purchase",
            lambda: self.oracle.click_shop_purchase_confirm(expected_display_name, 1),
        )
        deadline = time.monotonic() + 120.0
        while True:
            if self.oracle.shop_purchase_dialog_quantity(expected_display_name) is None:
                if self.oracle.award_info_page_visible():
                    self.oracle.click_exercise_award_info_close()
                    time.sleep(0.5)
                try:
                    items = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_shop_items,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                    currency = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_shop_currency,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                except SemanticGateClosed:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
                    continue
                after = next((item for item in items if item.index == index), None)
                if (
                    after is None
                    or after.canonical_name != expected_name
                    or after.price != expected_price
                    or after.remaining != before_remaining - 1
                    or currency != before_currency - expected_price
                ):
                    raise SemanticGateClosed(
                        "Operation Siren shop recovery postcondition changed"
                    )
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed(
                    "Operation Siren shop recovery confirmation did not settle"
                )
            time.sleep(0.25)

    def _prepare_cn_tuning_card(self, before):
        """Only a new frame can prove the end of an offscreen sample scroll."""
        self._package_gate()
        reader = self._fresh_input_oracle()
        items, state, ui = reader._cn_tuning_catalog_frame()
        selected = [item for item in items if item.canonical_name == before.canonical_name]
        if len(selected) != 1 or any(getattr(selected[0], key) != getattr(before, key) for key in (
                "index", "display_name", "icon_sprite", "price", "currency", "amount", "remaining", "total")):
            raise SemanticGateClosed("tuning sample quote changed before selection")

        def after_scroll():
            nonlocal reader
            time.sleep(0.5)
            self._package_gate()
            reader = self._fresh_input_oracle()
            return reader

        reader._cn_tuning_card(selected[0], state, ui, after_scroll=after_scroll)
        return reader

    def _verify_archive_debit(self, catalog, item, receipt, evidence):
        """Wait for both publications on newer frames. There is no input in this loop."""
        previous = receipt.generation
        count = self.oracle.input_dispatch_count
        stable = None
        for _ in range(32):
            time.sleep(.2)
            self._package_gate()
            reader = self._fresh_input_oracle()
            if self.oracle.input_dispatch_count != count:
                raise SemanticGateClosed('another action interrupted archive voucher verification')
            try:
                current = reader.archive_voucher_catalog()
            except SemanticGateClosed:
                stable = None
                continue
            if current.owner != catalog.owner or current.generation < previous:
                raise SemanticGateClosed('archive voucher owner or generation changed')
            if current.generation == previous:
                continue
            previous = current.generation
            complete = current.after_one(catalog, item)
            if evidence is not None:
                selected = current.selection(item.canonical_name, item.index)
                evidence['last_observed'] = dict(generation=previous, balance=current.balance,
                                                 remaining=selected.remaining, sold_out=selected.sold_out)
            if not complete:
                stable = None
                continue
            if stable is not None:
                if evidence is not None:
                    evidence['verified_generations'] = [stable, previous]
                return
            stable = previous
        raise SemanticGateClosed('archive voucher debit and inventory did not settle together')

    def purchase_operation_siren_voucher_item_once(
        self,
        index: int,
        expected_name: str,
        expected_price: int,
        expected_currency: str = "Voucher",
        *,
        evidence=None,
    ) -> ActionReceipt:
        """Exchange exactly one proven Operation Siren voucher item."""

        self._require_action_grant("shop.purchase")
        if expected_currency != "Voucher":
            raise SemanticGateClosed(
                "Operation Siren voucher Oil exchange is not qualified"
            )
        archive = expected_name.startswith('LoggerArchiveT')
        if archive:
            catalog = self.oracle._retry_transition_read(
                lambda: self._fresh_input_oracle().archive_voucher_catalog(), attempts=8, interval_seconds=.2)
            before = catalog.selection(expected_name, index)
        else:
            before_items = self.oracle._retry_transition_read(
                self.oracle.operation_siren_voucher_items, attempts=8, interval_seconds=0.2)
            before = next((item for item in before_items if item.index == index), None)
        if before is None:
            raise SemanticGateClosed("selected Operation Siren voucher item is absent")
        if (
            before.canonical_name != expected_name
            or before.price != expected_price
            or before.currency != expected_currency
        ):
            raise SemanticGateClosed(
                "selected Operation Siren voucher item identity changed"
            )
        if before.sold_out or before.remaining <= 0:
            raise SemanticGateClosed("selected Operation Siren voucher item is sold out")
        before_currency = catalog.balance if archive else self.oracle._retry_transition_read(
            self.oracle.operation_siren_voucher_currency,
            attempts=8,
            interval_seconds=0.2,
        )
        if before_currency < before.price:
            raise SemanticGateClosed(
                "Operation Siren voucher currency is insufficient"
            )

        tuning = (expected_name in ("TuningOffenseT2", "TuningSurvivalT2")
                  and self.oracle.fingerprint.package == "com.bilibili.azurlane")
        reader = self._prepare_cn_tuning_card(before) if tuning else self.oracle
        if archive and evidence is not None:
            evidence['before'] = dict(generation=catalog.generation, balance=before_currency,
                                      remaining=before.remaining, total=before.total, icon=before.icon_sprite)
        try:
            opened = reader.click_operation_siren_voucher_item(
                index, expected_name, expected_price, expected_currency
            )
            if archive:
                self._record_direct_action('opsi_archive', opened)
        except ObserverTransportError:
            if self.oracle.operation_siren_voucher_purchase_dialog_quantity(
                before.display_name, before.icon_sprite
            ) != 1:
                raise
        deadline = time.monotonic() + 5.0
        while True:
            try:
                quantity = (
                    self.oracle.operation_siren_voucher_purchase_dialog_quantity(
                        before.display_name, before.icon_sprite
                    )
                )
            except SemanticGateClosed:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)
                continue
            if quantity is not None:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed(
                    "Operation Siren voucher exchange dialog did not open"
                )
            time.sleep(0.2)
        if quantity != 1:
            raise SemanticGateClosed(
                "Operation Siren voucher exchange did not default to one item"
            )
        def confirm():
            if tuning:
                return self._fresh_input_oracle().click_operation_siren_voucher_purchase_confirm(
                    before.display_name, before.icon_sprite, 1, tuning_offer=before, tuning_balance=before_currency)
            if archive:
                current = self._fresh_input_oracle()
                state, ui = current.read_state(), current.read_ui_state()
                if (state.generation != ui.generation or state.generation <= catalog.generation
                        or state.snapshot['pid'] != catalog.owner[1] or ui.image_truncated or ui.skipped_count
                        or ui.snapshot.get('text_truncated') is not False
                        or current._blocking_rules(state, 'os/voucher/purchase/confirm')):
                    raise SemanticGateClosed('archive voucher confirmation is not current or actionable')
                return current.click_operation_siren_voucher_purchase_confirm(before.display_name, before.icon_sprite, 1)
            return self.oracle.click_operation_siren_voucher_purchase_confirm(before.display_name, before.icon_sprite, 1)

        receipt = self._dispatch_mutation("shop.purchase", confirm)
        if archive:
            self._record_direct_action('opsi_archive', receipt)
            if evidence is not None:
                evidence['confirmation_generation'] = receipt.generation
        deadline = time.monotonic() + 120.0
        while True:
            try:
                dialog_quantity = (
                    self.oracle.operation_siren_voucher_purchase_dialog_quantity(
                        before.display_name, before.icon_sprite
                    )
                )
            except SemanticGateClosed:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
                continue
            if dialog_quantity is None:
                if self.oracle.award_info_page_visible():
                    self.oracle.click_exercise_award_info_close()
                    time.sleep(0.5)
                if archive:
                    self._verify_archive_debit(catalog, before, receipt, evidence)
                    return receipt
                try:
                    after_items = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_voucher_items,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                    after_currency = self.oracle._retry_transition_read(
                        self.oracle.operation_siren_voucher_currency,
                        attempts=8,
                        interval_seconds=0.2,
                    )
                except SemanticGateClosed:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
                    continue
                after = next(
                    (item for item in after_items if item.index == index), None
                )
                if (
                    after is None
                    or after.canonical_name != before.canonical_name
                    or after.price != before.price
                    or after.currency != before.currency
                    or after.remaining != before.remaining - 1
                    or after_currency != before_currency - before.price
                ):
                    raise SemanticGateClosed(
                        "Operation Siren voucher exchange postcondition changed"
                    )
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed(
                    "Operation Siren voucher exchange confirmation did not settle"
                )
            time.sleep(0.25)
