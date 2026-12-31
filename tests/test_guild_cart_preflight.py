"""An expired final lease is not a confirmed Guild purchase or a new shop order."""
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.errors import ExpiredFrameError, StaleFrameError
from alas_headless.adapter.semantic import guild_shop as port
from alas_headless.oracle.guild_shop import PANEL
from tests.semantic_support.observer_fixtures import offline_frame_session
from tests.test_shop_cn_guild import advance, text_at
from tests.test_shop_guild_native import batch


@pytest.mark.parametrize('cn', [False, True])
@pytest.mark.parametrize('case', [
    'ok', 'stale', 'expired-again', 'other-input', 'wrong-generation', 'backend', 'uncertain', 'pid',
    'same-generation', 'clock', 'scene', 'price', 'stock', 'changed', 'balance', 'covered', 'quantity',
    'no-journal', 'new-journal', 'no-identity', 'wrong-currency',
])
def test_one_reservation_and_one_fresh_final_frame(monkeypatch, tmp_path, cn, case):
    b, _, item, added = batch(5, cn)
    if case != 'no-identity':
        for i, button in enumerate(b.buttons['buttons']):
            button['instance_id'] = -400 - i
    b.snapshot['snapshot_monotonic_ns'] = 9_000_000_000
    session, adapter, bridge, clock = offline_frame_session(b, shop_purchase_budget=1)
    monkeypatch.setattr(port, 'time', NS(sleep=lambda _: None))
    journal = tmp_path / 'guild-shop.pending.json'
    cart = port.GuildPurchase('gun', journal, {})
    checks = []
    quoted = adapter._fresh_input_oracle().guild_shop_quote(item, 'gun', 1200, added, 5)
    attempt = dict(quote_generation=quoted[0].generation)
    advance(b)
    b.snapshot['snapshot_monotonic_ns'] += 100_000_000

    def validate():
        assert journal.exists()
        checks.append(b.snapshot['generation'])
        if case == 'backend':
            return bridge.pid
        if len(checks) == 2 and case != 'expired-again':
            return bridge.pid
        if case == 'stale':
            raise StaleFrameError()
        if case == 'wrong-generation':
            raise ExpiredFrameError(8)
        if case == 'uncertain':
            exc = ExpiredFrameError(checks[-1])
            exc.input_outcome_uncertain = True
            raise exc
        if case == 'other-input':
            adapter.oracle._mark_input_dispatched()
        if case != 'same-generation':
            advance(b)
        if case != 'clock':
            b.snapshot['snapshot_monotonic_ns'] += 1_500_000_000
        if case == 'scene':
            b.snapshot['scene_handle'] += 1
        elif case == 'price':
            text_at(b, '/content/3/consume/contain/Text')['text'] = '90'
        elif case == 'stock':
            text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 4/5' if cn else 'Limit:4/5'
        elif case == 'changed':
            next(x for x in b.buttons['buttons'] if x['path'] == PANEL + 'confirm')['instance_id'] = -5000
        elif case == 'balance':
            text_at(b, '/gem/Text')['text'] = '122'
        elif case == 'covered':
            next(x for x in b.buttons['buttons'] if x['path'] == PANEL + 'confirm')['raycast_top'] = False
        elif case == 'quantity':
            text_at(b, '/cnt/Text')['text'] = '4'
        elif case == 'wrong-currency':
            next(x for x in b.ui['images'] if x['path'] == PANEL + 'confirm/consume/icon')['sprite'] = 'gem'
        elif case == 'new-journal':
            journal.write_text('{"new": true}', encoding='utf-8')
        elif case == 'no-journal':
            journal.unlink()
        elif case == 'pid':
            return bridge.pid + 1
        clock.now += (session.observer_max_age_ms + 1000) * 1_000_000
        return bridge.pid

    bridge.package_pid.side_effect = validate
    if case == 'backend':
        def fail_after_tap(*_):
            raise ExpiredFrameError(b.snapshot['generation'])
        b.on_tap = fail_after_tap

    def submit():
        return port._submit(adapter, journal, attempt, lambda reader: port._confirm_cart(
            adapter, reader, cart, item, 1200, added, quoted, 5, attempt))

    if case == 'ok':
        result = submit()
        assert result.semantic_id == 'shop/guild/confirm' and result.generation == 12
        assert attempt['expired_preflight_generation'] == 11
        assert attempt['rechecked_generation'] == attempt['confirm_generation'] == 12
    else:
        with pytest.raises(SemanticGateClosed):
            submit()
    assert checks == ([11, 12] if case in ('ok', 'expired-again') else [11])
    assert len(b.taps) == int(case in ('ok', 'backend'))
    assert journal.exists() == (case in ('ok', 'backend', 'other-input', 'uncertain', 'new-journal'))
    if case == 'new-journal':
        assert journal.read_text(encoding='utf-8') == '{"new": true}'
    assert adapter._action_ledger.remaining('shop.purchase') == int(case not in ('ok', 'backend', 'other-input'))
    session.close()
