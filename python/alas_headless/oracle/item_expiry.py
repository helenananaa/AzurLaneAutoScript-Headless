"""Single-button, informational skin coupon expiry on the CN home page."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

from .contracts import ActionReceipt, ButtonState, Point
from .errors import SemanticGateClosed

ROOT = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/"
WINDOW = ROOT + "window/"
BUTTON = WINDOW + "button_container/custom_button_1(Clone)"
BACK = WINDOW + "top/btnBack"
PANEL = WINDOW + "item_panel/"
ITEM = PANEL + "scrollview/list/item"
TITLE = WINDOW + "top/bg/infomation/"
TARGET = "main/item-expiry/ack"
MESSAGE = re.compile(
    r"道具换装折扣券（(世界巡游 冬日赠礼|归航献礼)）将于([0-9]{1,2})\.([0-9]{1,2}) 24时后到期，请及时前往换装商店使用"
)


@dataclass(frozen=True)
class ExpiryNotice:
    pid: int
    generation: int
    message: str
    item_id: int
    button_id: int
    button: ButtonState


def item_expiry_notice(reader):
    """Distinguish the non-purchasing reminder from shop, usage and other Msgbox actions."""
    if reader.fingerprint.package != "com.bilibili.azurlane":
        return None
    state = reader.read_state()
    buttons = [b for b in state.buttons if b.active_in_hierarchy and "/Msgbox(Clone)/" in b.path]
    if not any(b.path == ITEM for b in buttons):
        return None
    if (len(buttons) != 4 or {b.path for b in buttons} != {ITEM, BUTTON, BACK, ROOT + "bg"}
            or not reader.main_page_visible()
            or any((r.blocker_id, r.path_fragment) != ("tactical-continue", "/Msgbox(Clone)/")
                   for r in reader._blocking_rules(state, TARGET))):
        return None
    for anchor in ("main/battle", "main/formation"):
        owner = reader._matches(state, anchor)
        if len(owner) != 1 or not owner[0].active_and_enabled or owner[0].raycast_top is not False:
            return None
    by_path = {b.path: b for b in buttons}
    button, item = by_path[BUTTON], by_path[ITEM]
    if (not button.actionable or not by_path[BACK].actionable
            or not item.active_and_enabled or item.raycast_top is not None
            or any(b.active_in_hierarchy and b.raycast_top is True
                   and b.path not in (BUTTON, BACK) for b in state.buttons)):
        return None
    ids = (item.raw.get("instance_id"), button.raw.get("instance_id"))
    if any(type(i) is not int or i == 0 for i in ids) or ids[0] == ids[1]:
        return None
    ui = reader.read_ui_state()
    if (ui.generation != state.generation or ui.skipped_count or ui.image_truncated
            or ui.snapshot.get("text_truncated") is not False
            or ui.snapshot.get("toggle_truncated") is not False
            or any(a.active_in_hierarchy and "/Msgbox(Clone)/" in a.path for a in ui.toggles)):
        return None

    texts = [t for t in ui.texts if t.active_in_hierarchy and "/Msgbox(Clone)/" in t.path]
    if any(t.truncated or not t.active_and_enabled or t.bounds is None for t in texts):
        return None
    labels = {t.path: t.text.strip() for t in texts}
    message = labels.pop(PANEL + "Text", "")
    match = MESSAGE.fullmatch(message)
    if (len(texts) != 6 or not match or labels.pop(ITEM + "/IconTpl/name", "") not in
            ("换装折扣券（..", f"换装折扣券（{match[1]}）")
            or labels != {BUTTON + "/pic": "确 定", TITLE + "title_en": "INFORMATION",
                          TITLE + "title": "信息", ITEM + "/IconTpl/icon_bg/count": "1"}):
        return None
    try:
        date(2000, int(match[2]), int(match[3]))
    except ValueError:
        return None
    for path, sprite in ((ITEM + "/IconTpl/icon_bg/icon", "skin_180_blackfriday"),
                         (BUTTON, "btn_big_blue"), (BACK, "close_btn")):
        icons = [image for image in ui.images if image.path == path and image.active_in_hierarchy]
        if (len(icons) != 1 or icons[0].sprite != sprite or icons[0].truncated
                or not icons[0].active_and_enabled or icons[0].bounds is None):
            return None
    point = Point(round(button.point.x), round(button.point.y))
    if (not button.bounds.contains(point)
            or not next(t.bounds for t in texts if t.path == BUTTON + "/pic").contains(point)
            or not 0 <= point.x < reader.fingerprint.width or not 0 <= point.y < reader.fingerprint.height):
        return None
    return ExpiryNotice(state.snapshot["pid"], state.generation, message, *ids, button)


def acknowledge_expiry(live, source, observed, *, next_frame):
    """One dispatch. A new coupon must go back through ALAS for its own probe."""
    current = item_expiry_notice(source)
    if (observed is None or current is None or current.pid != observed.pid
            or current.generation < observed.generation or current.message != observed.message
            or (current.button_id, current.item_id) != (observed.button_id, observed.item_id)
            or source.fingerprint != live.fingerprint):
        raise SemanticGateClosed("到期提醒或所属物品已变化，未确认")
    target = current.button
    if live._foreground_component() != live.fingerprint.component:
        raise SemanticGateClosed("到期提醒确认前游戏不在前台")
    live._tap(round(target.point.x), round(target.point.y))

    def returned():
        reader = next_frame()
        state = reader.read_state()
        if (reader.fingerprint != live.fingerprint or state.snapshot["pid"] != current.pid
                or state.generation <= current.generation):
            raise SemanticGateClosed("到期提醒关闭后未取得同一进程的新帧，未重复确认")
        if any(b.active_in_hierarchy and "/Msgbox(Clone)/" in b.path for b in state.buttons):
            # The next coupon reuses the item slot. Both the full name and
            # the button instance must change on the same complete frame.
            following = item_expiry_notice(reader)
            if (following is None or following.generation != state.generation
                    or following.button_id == current.button_id
                    or MESSAGE.fullmatch(following.message)[1] == MESSAGE.fullmatch(current.message)[1]):
                raise SemanticGateClosed("尚未核实到期提醒已经切换，未重复确认")
        elif any(b.active_in_hierarchy and "/ManualsUI(Clone)/" in b.path for b in state.buttons):
            # Native GOTO_MAIN owns this page. The notice authorizes no Back
            # action and grants no access to any other tab of the manual.
            if not reader.return_summary_ready(state, reader.read_ui_state()):
                raise SemanticGateClosed("到期提醒后的回归手册尚未就绪，未重复确认")
        elif not reader.main_page_visible() or not reader.enabled("main/battle"):
            raise SemanticGateClosed("到期提醒关闭后尚未核实母港，未重复确认")
        return state

    live._retry_transition_read(returned, attempts=20, interval_seconds=.15)
    return ActionReceipt(TARGET, current.generation, target.point, target.bounds, target.path)
