"""Place ALAS' selected CN port offer in view without submitting an exchange."""
import math
from dataclasses import dataclass

from .contracts import Bounds, Point
from .errors import SemanticInputBlocked

SHOP = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/new_shop/"
VIEW = SHOP + "frame/content/right/page/view/"


class PortCardUnavailable(SemanticInputBlocked):
    """The list is not ready. No item or transaction control was pressed."""


@dataclass(frozen=True)
class PortCard:
    generation: int
    owner: tuple
    bounds: Bounds
    track: Bounds
    handle: Bounds

    def visible(self):
        return self.track.top <= self.bounds.top < self.bounds.bottom <= self.track.bottom


def _require(ok, generation, reason):
    if not ok:
        raise PortCardUnavailable("os/shop/card", generation, (reason,))


def observe(reader, expected, balance):
    """All labels, stock, controls and the scroll track must be from this lease."""
    state, ui = reader.read_state(), reader.read_ui_state()
    gen = state.generation
    _require(reader.fingerprint.package == "com.bilibili.azurlane"
             and gen == ui.generation and gen >= expected.generation
             and not ui.image_truncated and not ui.skipped_count
             and ui.snapshot.get("text_truncated") is False
             and not reader._blocking_rules(state, "os/shop/back"),
             gen, "港口商店页面不完整或有遮挡")
    matches = [i for i in reader.operation_siren_shop_items() if i.index == expected.index]
    _require(len(matches) == 1 and matches[0].generation == gen
             and expected.currency == "SpecialExchangeTicket" and expected.remaining > 0
             and balance >= expected.price > 0 and reader.operation_siren_shop_currency() == balance
             and all(getattr(matches[0], key) == getattr(expected, key) for key in (
                 "display_name", "canonical_name", "icon_sprite", "amount",
                 "remaining", "total", "currency", "price")),
             gen, "商品、价格、库存或兑换凭证余额已变化")
    bounds = matches[0].bounds
    controls = [b for b in state.buttons if b.active_in_hierarchy and b.bounds == bounds
                and b.path.startswith(VIEW + "content/") and "/container/item_tpl" in b.path]
    _require(len(controls) == 1 and controls[0].name in ("item_tpl", "item_tpl(Clone)")
             and controls[0].active_and_enabled and controls[0].interactable
             and controls[0].raycast_top is not False, gen, "商品按钮不可用")
    instance = controls[0].raw.get("instance_id")
    _require(type(instance) is int and instance and
             sum(b.raw.get("instance_id") == instance for b in state.buttons) == 1,
             gen, "商品按钮身份不唯一")

    def control(path, sprite):
        images = [i for i in ui.images if i.path == VIEW + path and i.active_in_hierarchy]
        _require(len(images) == 1 and images[0].active_and_enabled and images[0].bounds
                 and images[0].sprite == sprite and not images[0].truncated
                 and images[0].raycast_target and images[0].raycast_top is not False,
                 gen, "港口商店滚动条不可用")
        return images[0].bounds

    track = control("Scrollbar", "sroll_bg")
    handle = control("Scrollbar/Sliding Area/Handle", "scroll")
    _require(0 <= bounds.left < bounds.right < track.left <= handle.left < handle.right
             <= track.right <= reader.fingerprint.width
             and 0 <= track.top <= handle.top < handle.bottom <= track.bottom <= reader.fingerprint.height,
             gen, "港口商店滚动条位置不一致")
    mid = Point(round((bounds.left + bounds.right) / 2), round((bounds.top + bounds.bottom) / 2))
    _require(not any(b.active_in_hierarchy and b.interactable and b.bounds and b.bounds.contains(mid)
                     and b is not controls[0] and b.path.startswith(SHOP) for b in state.buttons),
             gen, "商品被其他按钮遮挡")
    return PortCard(gen, (state.snapshot["pid"], state.scene_handle, instance), bounds, track, handle)


def reveal(reader, expected, balance, refresh, history):
    """Scroll once, then require the same stationary card on two newer frames."""
    initial = observe(reader, expected, balance)
    if initial.visible():
        return reader
    bar, thumb = initial.track, initial.handle
    down = initial.bounds.bottom > bar.bottom
    x = round((thumb.left + thumb.right) / 2)
    start = Point(x, round((thumb.top + thumb.bottom) / 2))
    end = Point(x, math.ceil(bar.bottom) - 1 if down else math.ceil(bar.top))
    _require(reader._swipe is not None and thumb.contains(start) and bar.contains(end)
             and not thumb.contains(end) and reader._foreground_component() == reader.fingerprint.component,
             initial.generation, "商品不在可视区域，滚动目标未核实")
    attempt = dict(index=expected.index, generation=initial.generation,
                   direction="down" if down else "up", verified=False)
    history.append(attempt)
    before = reader.input_dispatch_count
    reader._swipe(start.x, start.y, end.x, end.y, 450)
    old = initial
    for delay in (.5, .2):
        reader = refresh(delay)
        now = observe(reader, expected, balance)
        moved = ((now.handle.top > thumb.top and now.bounds.top < initial.bounds.top) if down
                 else (now.handle.top < thumb.top and now.bounds.top > initial.bounds.top))
        _require(now.generation > old.generation and now.owner == initial.owner and now.track == bar
                 and reader.input_dispatch_count == before + 1 and moved and now.visible()
                 and (old is initial or (now.handle == old.handle and now.bounds == old.bounds)),
                 now.generation, "滚动后未核实原商品稳定可见，未提交兑换")
        old = now
    attempt.update(verified=True, after=old.generation)
    return reader
