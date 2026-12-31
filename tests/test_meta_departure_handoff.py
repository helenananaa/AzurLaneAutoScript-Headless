"""The next ALAS page survey must not run campaign checks on a departing META entrance."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from alas_headless.oracle.errors import SemanticNavigationPending
from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_text, make_ui
from tests.test_frame_post_input_foreground import session_for_meta

META = "UICamera/Canvas/UIMain/WorldBossUI(Clone)/"
ROOT = META + "pages/WorldBossEntranceUI(Clone)/"


def landing():
    b, session, _ = session_for_meta()
    generation = b.snapshot["generation"]+3

    def publish(buttons, texts, gen):
        b.buttons = make_buttons(buttons, generation=gen)
        b.ui = make_ui(texts, generation=gen)
        b.snapshot["generation"] = gen
        for block in (b.buttons, b.ui):
            for k in ("package", "pid", "driver_revision", "peer_uid"):
                block[k] = b.snapshot[k]

    paths = [ROOT+s for s in ("blur_panel/adapt/top/back", "current_progress", "past_progress",
                              "current", "past")] + [META+"option"]
    buttons = [dict(make_button(path.split("/")[-1], path, 80+i*100, 80, raycast_top=None), instance_id=-100-i)
               for i, path in enumerate(paths)]
    texts = [make_text(text, ROOT+suffix) for suffix, text in (
        ("current_progress/value", "40/200"), ("past_progress/value", "70/1400"),
        ("current/acc", "40/200"), ("current/consume", "100"), ("current/time", "80天"))]
    publish(buttons, texts, generation)
    session.refresh_frame()
    assert session.open().appear("GOTO_MAIN")
    receipt = session.open().click("GOTO_MAIN")
    assert receipt.semantic_id == "meta/home" and len(b.taps) == 1
    publish(deepcopy(buttons), deepcopy(texts), generation+1)
    return b, session, receipt, publish


@pytest.mark.parametrize("case", ["next", "drift", "expiry", "remounted", "award", "modal", "foreign",
                                   "extra-input", "no-proof", "campaign", "changed", "broken-title"])
def test_meta_exit_waits_only_for_the_same_verified_landing(monkeypatch, case):
    backend, session, receipt, publish = landing()
    a = session.open()
    events = []
    if case == "drift":
        backend.buttons["buttons"].reverse()
        backend.buttons["extra_info"] = True
    elif case == "expiry":
        a._meta_home_until = 0
    elif case == "remounted":
        backend.buttons["buttons"][-1]["instance_id"] -= 1
    elif case in ("modal", "award", "foreign"):
        path = {"modal": "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)",
                "award": "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close",
                "foreign": "OtherUI(Clone)/Button"}[case]
        backend.buttons["buttons"].append(make_button(path.split("/")[-1], path))
        backend.buttons["button_count"] += 1
    elif case == "extra-input":
        a.oracle._mark_input_dispatched()
    elif case == "no-proof":
        a._meta_home_receipt = None
    elif case == "campaign":
        a._campaign_context = SimpleNamespace()
    elif case == "changed":
        backend.buttons["buttons"][-1]["adb_point"]["x"] += 2
    elif case == "broken-title":
        backend.ui["texts"][-1]["text"] = "invalid"

    def advance(interval):
        assert len(backend.taps) == 1
        events.append(interval)
        target = "UICamera/Canvas/UIOrigin/NewMainUI(Clone)/frame/right/1/battle"
        publish([make_button("battle", target)], [], receipt.generation + 2)

    monkeypatch.setattr("alas_headless.adapter.semantic.session.time.sleep", advance)
    if case == "expiry":
        with pytest.raises(SemanticNavigationPending) as raised:
            session.refresh_frame()
        assert raised.value.receipt is receipt
    else:
        frame = session.refresh_frame()
        if case in ("next", "drift"):
            assert events == [.15]
            assert frame.generation == receipt.generation + 2
            assert not any("WorldBossUI" in b["path"] for b in frame.projections["buttons"]["buttons"])
        else:
            assert not events and frame.generation == receipt.generation + 1
    assert len(backend.taps) == 1 and not backend.swipes
    session.close()
