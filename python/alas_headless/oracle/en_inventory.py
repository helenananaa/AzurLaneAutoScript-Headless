"""Package-specific labels for existing Dock, Retire and Depot controls."""
from __future__ import annotations

from .errors import SemanticGateClosed

EN = "com.YoStarEN.AzurLane"


def native_schedule():
    """Separate normal ALAS commands from the bounded EN capacity probes."""
    from ..adapter.en_restart import current_profile
    return getattr(current_profile.get(), "native_schedule", False) is True


def english(ui):
    # Oracle identity is verified before UiState is constructed.
    return getattr(ui, "snapshot", {}).get("package") == EN


FILTER = {
    "全部": "All", "全阵营": "All factions", "无限制": "No Limit", "等级": "Lv.",
    "可强化": "Enhanceable", "未满级": "Not Max Lvl", "普通": "Common",
    "稀有": "Rare", "精锐": "Elite", "超稀有": "Super Rare", "驱逐": "DD",
    "轻巡": "CL", "重巡": "CA", "战列": "BB", "航母": "CV", "维修": "AR",
    "潜艇": "SS", "其他": "Misc",
    "<size=36>可认知觉醒</size>": "Can Cog. Aw.",
    "<size=36>可认知觉醒</size><size=30>II</size>": "Can Cog. AW+ ",
}

RETIRE = {
    "请选择用于<color=#92fc63>退役</color>的角色：": "Select characters to <color=#92fc63>Retire</color>:",
    "退役设置": "Retire Settings", "唯一舰船退役保护": "Accidental Retire Protection",
    "选择优先级1": "Prioritize Rarity 1", "选择优先级2": "Prioritize Rarity 2",
    "选择优先级3": "Prioritize Rarity 3", "一键退役": "Quick Retire",
    "确 定": "Confirm", "取 消": "Cancel", "信息": "Info", "全部": "All",
    "已选中:": "Selected:", "可获得:": "Obtainable:",
    "请选择需要拆解的装备，未选的装备将放入仓库":
        "Select gear to disassemble, gear not selected will be stored in storage",
    "不进行任何操作，所有装备会放入<color=#5f984d>仓库</color>\n是否退出？":
        "If no action is taken, all the gear will be sent to your <color=#5f984d>Depot</color>.\n"
        "Return to the previous screen?",
}


def validate_retirement_batch(oracle, state, ui, before, count):
    """Verify the complete selection, capacity and lock markers before submission."""
    probe = not native_schedule()
    current = oracle.retirement_selection_state((state, ui))
    if ((probe and current.capacity_used < current.capacity_total) or current.capacity_used != before.capacity_used
            or current.capacity_total != before.capacity_total or current.selected_count != count
            or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated")):
        raise SemanticGateClosed("EN retirement capacity or selection changed")
    cards = oracle._retirement_cv_cards_from_records(state, ui)
    if not count or len(cards) != count:
        raise SemanticGateClosed("EN retirement cannot verify every selected ship")
    for card in cards:
        if probe and (card.level != 1 or card.rarity_frame not in ("1", "2")):
            raise SemanticGateClosed("EN retirement requires level 1 Common or Rare ships")
        if any(i.active_in_hierarchy and i.active_and_enabled
               and i.path.startswith(card.button.path + "/")
               and ("lock" in i.name.lower() or "lock" in i.sprite.lower()) for i in ui.images):
            raise SemanticGateClosed("EN retirement lock marker present")
