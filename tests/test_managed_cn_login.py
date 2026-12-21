"""Only the configured CN server can authorize the managed login root."""

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.flows.login import LoginFlow, require_cn_login_server
from tests.semantic_support.observer_fixtures import make_text, make_ui, make_oracle
from tests.test_inherited_login_passive_probes import LOGIN, login_backend


SERVER = LOGIN + "/adapt/current_server/server_name"


def fixture():
    backend, _ = login_backend()
    reader = make_oracle(backend)
    flow = LoginFlow(lambda: None, observation_oracle=lambda: reader)
    flow.begin(conflicting_flow_active=False)
    return backend, flow


@pytest.mark.parametrize("name", [None, "", " "])
def test_sdk_transition_waits_until_selection(name):
    backend, flow = fixture()
    backend.ui = make_ui([] if name is None else [make_text(name, SERVER)])
    with require_cn_login_server("测试区"):
        assert flow.observe("LOGIN_CHECK") is False
        with pytest.raises(SemanticGateClosed):
            flow.click("LOGIN_CHECK")
        assert not backend.taps
        backend.ui = make_ui([make_text("测试区", SERVER)])
        assert flow.observe("LOGIN_CHECK") is True
        assert flow.click("LOGIN_CHECK").semantic_id == "login/enter"
        assert len(backend.taps) == 1


@pytest.mark.parametrize("case", ["changed", "ambiguous", "incomplete", "skew"])
def test_login_rechecks_server_and_disables_no_other_profile(case):
    backend, flow = fixture()
    backend.ui = make_ui([make_text("测试区", SERVER)])
    with require_cn_login_server("测试区"):
        assert flow.observe("LOGIN_CHECK")
        if case == "changed":
            backend.ui = make_ui([make_text("另一区", SERVER)])
        elif case == "ambiguous":
            backend.ui = make_ui([make_text("测试区", SERVER)] * 2)
        elif case == "incomplete":
            backend.ui["text_truncated"] = True
        else:
            backend.ui["generation"] += 1
        with pytest.raises(SemanticGateClosed):
            flow.click("LOGIN_CHECK")
        assert not backend.taps
    backend.snapshot["generation"] = backend.buttons["generation"] = 12
    backend.ui = make_ui([], generation=12)
    assert flow.observe("LOGIN_CHECK")


@pytest.mark.parametrize("name", [None, "", "  ", "区服 ", "区\n服", False])
def test_reject_bad_server_name(name):
    with pytest.raises(ValueError):
        with require_cn_login_server(name):
            pytest.fail("invalid local binding")
