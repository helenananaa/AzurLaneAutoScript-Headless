"""A live probe must not confirm an earlier run's shop transaction."""
from unittest.mock import Mock

import pytest

from scripts.python import (
    run_alas_opsi_archive_live_validation as archive,
    run_alas_opsi_shop_live_validation as shop,
    run_alas_opsi_voucher_live_validation as voucher,
)


@pytest.mark.parametrize("award,quantity", [(True, None), (False, 1), (False, 2)])
def test_retained_transaction_is_read_only(award, quantity):
    oracle = Mock()
    oracle.award_info_page_visible.return_value = award
    oracle.shop_purchase_dialog_quantity.return_value = quantity
    with pytest.raises(RuntimeError, match="original transaction evidence"):
        shop.require_fresh_shop_entry(oracle)
    assert {call[0] for call in oracle.method_calls} <= {
        "award_info_page_visible", "shop_purchase_dialog_quantity",
    }


@pytest.mark.parametrize("probe", [shop, voucher, archive])
def test_cli_preserves_partial_receipt_and_reports_failure(probe, monkeypatch, tmp_path):
    import json
    output = tmp_path / "probe.json"
    monkeypatch.setattr("sys.argv", ["probe", "--alas-root", str(tmp_path),
                                    "--driver-revision", "test", "--output", str(output)])
    partial = {"passed": False, "transactions": [{"remaining_after": 0}]}
    monkeypatch.setattr(probe, "validate", Mock(return_value=partial))
    assert probe.main() == 1
    assert json.loads(output.read_bytes()) == partial
