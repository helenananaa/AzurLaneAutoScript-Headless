"""Preserve the name of ALAS' single-button item-expiry probe on legacy clients."""
from __future__ import annotations

from contextlib import contextmanager
from functools import wraps

from ..oracle.errors import SemanticGateClosed
from ..oracle.item_expiry import acknowledge_expiry, item_expiry_notice


@contextmanager
def installed_item_expiry(handler, get_session):
    """ALAS probes GET_MISSION for both urgent commissions and item expiry.

    Its shared asset is renamed only at click time. Keep the native timing,
    control checks and action, but carry the handler's intent into appear().
    """
    original = vars(handler).get("handle_popup_single")
    code = getattr(original, "__code__", None)
    if code is None or not {"GET_MISSION", "POPUP_CONFIRM", "appear", "click"}.issubset(code.co_names):
        yield
        return
    asset = original.__globals__.get("GET_MISSION")

    @wraps(original)
    def single(owner, name="", *args, **kwargs):
        session = get_session()
        if (name != "ITEM_EXPIRED" or session is None
                or getattr(owner.device, "semantic_adapter", None) is not session):
            return original(owner, name, *args, **kwargs)
        if (asset is None or original.__globals__.get("GET_MISSION") is not asset
                or asset.name != "GET_MISSION" or getattr(session, "_expiry_button", None) is not None):
            raise SemanticGateClosed("道具到期提醒的原版按钮已变化")
        session._expiry_button = asset
        session._expiry_probe = None
        try:
            return original(owner, name, *args, **kwargs)
        finally:
            # ALAS restores this alias only after a *successful* click.
            if asset.name == "POPUP_CONFIRM_ITEM_EXPIRED":
                asset.name = "GET_MISSION"
            session._expiry_button = session._expiry_probe = None

    handler.handle_popup_single = single
    try:
        yield
    finally:
        if vars(handler).get("handle_popup_single") is single:
            handler.handle_popup_single = original


def probe_expiry(session, adapter):
    session._expiry_probe = None
    reader = adapter._require_frame_observation_oracle()
    notice = item_expiry_notice(reader)
    if notice is None:
        return False
    if getattr(session, "_unconfirmed_expiry", None) == (notice.pid, notice.message):
        raise SemanticGateClosed("到期提醒关闭结果未确认，未重复提交")
    session._expiry_probe = (notice, adapter._live_oracle.input_dispatch_count)
    return True


def confirm_expiry(session, adapter):
    probe = getattr(session, "_expiry_probe", None)
    session._expiry_probe = None
    if probe is None:
        raise SemanticGateClosed("道具到期提醒缺少本次观测，未确认")
    adapter._package_gate()
    current = adapter._fresh_input_oracle()
    live = adapter._live_oracle
    if live.input_dispatch_count != probe[1]:
        raise SemanticGateClosed("道具到期提醒期间发生其他输入，未确认")
    try:
        return acknowledge_expiry(live, current, probe[0], next_frame=adapter._fresh_input_oracle)
    except Exception:
        if live.input_dispatch_count != probe[1]:
            session._unconfirmed_expiry = (probe[0].pid, probe[0].message)
        raise
