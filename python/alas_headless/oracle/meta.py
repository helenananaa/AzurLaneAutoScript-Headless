"""Meta for the typed ALAS boundary."""

from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Dict, Mapping, Optional, Tuple
from .contracts import (
    ActionReceipt,
    MetaAssistState,
    MetaCurrentDetailState,
    MetaDossierDetailState,
    MetaEntranceState,
    Point,
    TextState,
)
from .errors import SemanticReadUnavailable
from .errors import SemanticGateClosed, SemanticInputBlocked, SemanticTargetNotActionable


@dataclass(frozen=True)
class MetaHomeReceipt(ActionReceipt):
    """Only a fully identified landing panel can own a passive departure wait."""

    landing_owner: tuple = ()


def landing_owner(state):
    """Identify all commanding objects of the META entrance, independently of list order."""
    root = "UICamera/Canvas/UIMain/WorldBossUI(Clone)/"
    entrance = root + "pages/WorldBossEntranceUI(Clone)/"
    expected = (root + "option",) + tuple(entrance + name for name in (
        "blur_panel/adapt/top/back", "current", "past", "current_progress", "past_progress"))
    active = [b for b in state.buttons if b.active_in_hierarchy]
    if (state.buttons_snapshot.get("truncated") is not False or state.buttons_snapshot.get("error_count") != 0
            or len(active) != len(expected) or set(b.path for b in active) != set(expected)):
        return ()
    ids = {b.path: b.raw.get("instance_id") for b in active}
    if (not all(type(i) is int and i for i in ids.values()) or len(set(ids.values())) != len(ids)
            or not all(b.active_and_enabled and b.interactable and b.point and b.bounds and b.bounds.contains(b.point)
                       for b in active)):
        return ()
    return state.snapshot["pid"], state.scene_handle, tuple(ids[path] for path in expected)


class MetaSyncThresholdUnavailable(SemanticTargetNotActionable):
    """The ready panel is coherent but its reward tier is not yet reviewed."""

    def __init__(self, generation: int, threshold: int):
        super().__init__("meta/character/progress", generation)
        self.args = (f"META synchronization threshold {threshold} is not reviewed for this client",)


class MetaOracle:
    """Meta operations sharing the oracle frame and input boundary."""

    def inherited_en_meta_award(self, state, ui):
        """Read the finished META reward, never treat a mounted battle HUD as a win."""
        from .en_inventory import EN

        battle = 'UICamera/Canvas/UIMain/CombatUIStandard(Clone)/'
        result = 'UICamera/Canvas/UIOrigin/NewBattleResultEmptyUI(Clone)'
        award = 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)'
        cell = award + '/items/items_scroll/content/item_tpl(Clone)/bg'

        def one(values, path):
            hits = [x for x in values if x.active_in_hierarchy and x.path == path]
            if (len(hits) != 1 or not hits[0].active_and_enabled or not hits[0].bounds
                    or getattr(hits[0], 'truncated', False)):
                raise SemanticGateClosed('EN META result is incomplete or ambiguous')
            return hits[0]

        if (self.fingerprint.package != EN or state.snapshot.get('package') != EN
                or not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or state.generation != ui.generation or ui.image_truncated or ui.skipped_count
                or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False):
            raise SemanticGateClosed('EN META result needs a complete frame')
        close = one(state.buttons, award + '/items/close')
        owner = one(state.buttons, award)
        item = one(state.buttons, cell)
        overlay = one(ui.images, result)
        action = one(ui.images, close.path)
        icon = one(ui.images, cell + '/icon_bg/icon')
        title = one(ui.texts, cell + '/name_mask/name').text.strip()
        count = one(ui.texts, cell + '/icon_bg/count').text.strip()
        allowed = {award, cell, close.path, battle + 'chatBtnContainer/chatBtn',
                   *(battle + f'Weapon_button_container/Skill_{i}/ActCtl' for i in range(1, 4))}
        ids = tuple(b.raw.get('instance_id') for b in (close, owner, item))
        if (any(v.path not in allowed or (v is not close and v.actionable)
                for v in state.buttons if v.active_in_hierarchy)
                or not all(type(v) is int and v for v in ids) or len(set(ids)) != 3
                or not close.actionable or self._unique(state, 'reward/award-info/close') is not close
                or self._blocking_rules(state, 'reward/award-info/close')
                or overlay.sprite != 'bg_mask' or action.sprite != 'touch_to_continue'
                or not action.raycast_target or action.raycast_top is False or action.bounds != close.bounds
                or one(ui.texts, battle + 'Timer/Text').text.strip() != '00:00'
                or not re.fullmatch(r'Synchronization Point [–-] [^<>\r\n]+ META', title)
                or not re.fullmatch(r'219[0-9]{2}', icon.sprite)
                or not re.fullmatch(r'[1-9][0-9]*', count)
                or sum(i.active_in_hierarchy and i.path.startswith(award + '/items/items_scroll/content/')
                       and i.path.endswith('/icon_bg/icon') for i in ui.images) != 1):
            raise SemanticGateClosed('EN META battle completion is not proven')
        return state.scene_handle, ids, title, count, icon.sprite, close.bounds

    def _meta_skill_full_prompt_state(self):
        state = self.read_state()
        if not any(b.active_in_hierarchy and b.active_and_enabled
                   for b in self._matches(state, 'os/exit/confirm')):
            return None
        pattern = r'[^\n]{1,128}META的当前研习技能已达满级，是否前往切换研习技能？'
        # Classify only this message before attempting its stable sandwich.
        # A foreign course/purchase dialog must remain with its own task port,
        # including while that dialog's text and Button slices are mounting.
        ui = self.read_ui_state()
        contents = [t for t in ui.texts
                    if t.path.endswith('Msgbox(Clone)/window/msg_panel/content')
                    and t.active_in_hierarchy and t.active_and_enabled
                    and not t.truncated and t.bounds is not None]
        if not any(re.fullmatch(pattern, re.sub(r'<[^>]*>', '', t.text).strip())
                   for t in contents):
            return None
        parts = self._msgbox_prompt_parts(state)
        if (parts is None or parts[1:] != ('取消', '确定')
                or re.fullmatch(pattern, parts[0]) is None):
            return None
        return state

    def meta_skill_full_prompt_visible(self) -> bool:
        return self._meta_skill_full_prompt_state() is not None

    def click_meta_skill_full_prompt(self, confirm: bool) -> ActionReceipt:
        state = self._meta_skill_full_prompt_state()
        if state is None:
            raise SemanticGateClosed('META skill-full prompt identity is not proven')
        target_id = 'os/exit/confirm' if confirm else 'os/exit/cancel'
        target = self._unique(state, target_id)
        # The shared Msgbox rule is historically named tactical-continue.
        # This exact text/choice sandwich proves that very modal as our owner;
        # After commission rewards the client moves the sidebar to UIOrigin
        # behind the modal. A live or raycastable sidebar still blocks input.
        sidebar = [b for b in state.buttons if b.active_in_hierarchy
                   and '/CommissionInfoUI4Mellow(Clone)' in b.path]
        behind_prompt = bool(sidebar and target.raycast_top is True and all(
            b.path.startswith('UICamera/Canvas/UIOrigin/CommissionInfoUI4Mellow(Clone)')
            and b.raycast_top is not True for b in sidebar))
        blockers = tuple(rule for rule in self._blocking_rules(state, target_id)
                         if not (rule.blocker_id == 'tactical-continue'
                                 and rule.path_fragment == '/Msgbox(Clone)/')
                         and not (behind_prompt and rule.blocker_id == 'reward-page'
                                  and rule.path_fragment == '/CommissionInfoUI4Mellow(Clone)/'))
        if (not target.actionable or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point) or blockers):
            raise SemanticGateClosed('META skill-full choice is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META skill-full input')
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        for _ in range(16):
            self._sleep(.25)
            after = self.read_state()
            if (after.generation > state.generation
                    and not any(b.active_in_hierarchy and '/Msgbox(Clone)/' in b.path
                                for b in after.buttons)):
                return ActionReceipt(
                    semantic_id='meta/skill-full/' + ('confirm' if confirm else 'cancel'),
                    generation=state.generation, point=target.point,
                    bounds=target.bounds, path=target.path)
        raise SemanticGateClosed('META skill-full prompt did not close after input')

    def meta_beacon_precombat_return_visible(self) -> bool:
        """Identify the fleet overlay restored on top of the current beacon."""
        state = self.read_state()
        if (not self._daily_precombat_visible(state)
                or self._blocking_rules(state, 'daily/precombat/back')):
            return False
        for key in ('meta/current/detail/list', 'meta/current/help', 'meta/current/start',
                    'daily/precombat/start', 'daily/precombat/back'):
            targets = [b for b in self._matches(state, key)
                       if b.active_in_hierarchy and b.active_and_enabled]
            if len(targets) != 1:
                return False
            target = targets[0]
            if (not target.interactable or target.raycast_top is not None
                    or target.point is None or target.bounds is None
                    or not target.bounds.contains(target.point)):
                return False
        return True

    def meta_character_menu_visible(self) -> bool:
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/character/sync')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return False
        if len(targets) != 1:
            raise SemanticGateClosed('META synchronization menu is ambiguous')
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META synchronization menu frames are incoherent')
        images = [i for i in ui.images if i.path == targets[0].path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if len(images) != 1 or images[0].sprite != 'menu_syn_btn':
            raise SemanticGateClosed('META synchronization menu identity is unsupported')
        return not self._blocking_rules(state, 'meta/character/sync')

    def click_meta_character_sync(self) -> ActionReceipt:
        if not self.meta_character_menu_visible():
            raise SemanticGateClosed('META synchronization menu is absent')
        # Generic typed click revalidates unique target, exact top raycast,
        # freshness, blockers and foreground immediately before input.
        return self.click('meta/character/sync')

    def meta_character_tactics_page_visible(self) -> bool:
        root = 'OverlayCamera/Overlay/UIMain/MetaCharacterTacticsUI(Clone)/'
        state = self.read_state()
        skills = [b for b in state.buttons
                  if b.path == root + 'SkillPanel/Skills/Content/SkillTpl(Clone)'
                  and b.active_in_hierarchy and b.active_and_enabled]
        if not skills:
            return False
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META tactics frames are incoherent')
        names = [t for t in ui.texts
                 if t.path == root + 'NamePanel/NameMask/NameText'
                 and t.active_in_hierarchy and t.active_and_enabled
                 and not t.truncated and t.bounds is not None]
        return (len(names) == 1 and names[0].text.strip().endswith('META')
                and len(self._matches(state, 'meta/character/back')) == 1)

    def meta_character_page_visible(self) -> bool:
        if self.meta_character_tactics_page_visible():
            return True
        state = self.read_state()
        root = 'UICamera/Canvas/UIMain/MetaCharacterUI(Clone)/HidePanel/PTPanel/'
        if any(b.path.startswith(root) and b.active_in_hierarchy
               and b.active_and_enabled for b in state.buttons):
            return True
        return self._meta_catalogue_visible(state) or self.meta_character_sync_page_visible()

    def _meta_catalogue_visible(self, state):
        catalogue = ('UICamera/Canvas/UIMain/MetaCharacterUI(Clone)/HidePanel/'
                     'ScrollPanel/ListPanel/Container/BannerTpl(Clone)')
        if any(b.path == catalogue and b.active_in_hierarchy
               and b.active_and_enabled for b in state.buttons):
            # Back from focused detail can reveal the catalogue before leaving
            # META. Its native page graph must observe this existing owner too.
            backs = self._matches(state, 'meta/character/back')
            if len(backs) > 1:
                raise SemanticGateClosed('META catalogue return target is ambiguous')
            if (backs and backs[0].actionable
                    and not self._blocking_rules(state, 'meta/character/back')):
                return True
        return False

    def meta_catalogue_navigation_visible(self) -> bool:
        """Identify the uncovered catalogue, including the frame before its menu mounts."""
        state = self.read_state()
        if not self._meta_catalogue_visible(state) or self._blocking_rules(state, 'ui/absence-probe'):
            return False
        panel = 'UICamera/Canvas/UIMain/MetaCharacterUI(Clone)/HidePanel/'
        banner = panel + 'ScrollPanel/ListPanel/Container/BannerTpl(Clone)'
        top = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/'
        return all(b.path == banner or b.path.startswith(panel + 'MenuPanel/')
                   or b.path in {top + key for key in ('back', 'help', 'index', 'option')}
                   for b in state.buttons if b.active_in_hierarchy and b.active_and_enabled)

    def meta_character_sync_page_visible(self) -> bool:
        root = 'OverlayCamera/Overlay/UIMain/MetaCharacterSynUI(Clone)/'
        paths = (root + 'TaskPanel/BtnGetMore', root + 'TaskPanel/BtnGetAll')
        controls = [b for b in self.read_state().buttons
                    if b.active_in_hierarchy and b.active_and_enabled and b.path in paths]
        if len(controls) > 1:
            raise SemanticGateClosed('META synchronization reward control is ambiguous')
        return bool(controls)

    def completed_meta_sync_key(self):
        """Recognize an unattended CN milestone page with nothing left to collect."""
        state, ui = self.read_state(), self.read_ui_state()
        pid = self.fingerprint.expected_pid
        if (self.fingerprint.package != 'com.bilibili.azurlane' or not pid
                or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False
                or any(part.get('pid') != pid or part.get('package') != self.fingerprint.package
                       for part in (state.snapshot, state.buttons_snapshot, ui.snapshot))
                or self._blocking_rules(state, 'meta/character/back') or self.award_info_page_visible()):
            return None
        root = 'OverlayCamera/Overlay/UIMain/MetaCharacterSynUI(Clone)/'
        header = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/'
        back = self._matches(state, 'meta/character/back')
        buttons = [b for b in state.buttons if b.active_in_hierarchy]
        more = [b for b in buttons if b.path == root + 'TaskPanel/BtnGetMore']
        if (len(back) != 1 or back[0].path != header + 'back' or not back[0].actionable
                or len(more) != 1 or not more[0].active_and_enabled
                or any(b is not back[0] and (b.actionable or not (b.path.startswith(root)
                           or b.path in (header + 'option', header + 'help'))) for b in buttons)):
            return None
        instances = back[0].raw.get('instance_id'), more[0].raw.get('instance_id')
        if any(type(i) is not int or not i for i in instances) or instances[0] == instances[1]:
            return None
        points, eligible, claimed = self._meta_character_sync_rewards_in_state(state, ui)
        if eligible != claimed:
            return None
        return pid, state.scene_handle, instances, points, claimed

    def meta_character_sync_rewards(self) -> Tuple[int, int, int]:
        """Read complete milestone totals without relying on repeated-row order."""
        state = self.read_state()
        ui = self.read_ui_state()
        return self._meta_character_sync_rewards_in_state(state, ui)

    def claimed_dossier_key(self, state, ui):
        """Read the EN archive underlay. This proof can never select or claim an item."""
        world = 'UICamera/Canvas/UIMain/WorldBossUI(Clone)/'
        root = world + 'pages/ArchivesWorldBossListUI(Clone)/'
        award = root + 'main/award/'
        rows = award + 'scrollrect/conent/'
        ship = 'OverlayCamera/Overlay/UIMain/NewShipUI(Clone)/shake_panel/'
        loading = 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'
        if (self.fingerprint.package != 'com.YoStarEN.AzurLane' or state.generation != ui.generation
                or state.buttons_snapshot.get('truncated') is not False or ui.skipped_count
                or ui.image_truncated or ui.snapshot.get('text_truncated') is not False
                or any(b.active_in_hierarchy and not b.path.startswith((root, ship))
                       and b.path not in (world + 'option', loading) for b in state.buttons)):
            return None
        back = [b for b in state.buttons if b.active_in_hierarchy and b.path == root + 'blur_panel/adapt/top/back']
        markers = [i for i in ui.images if i.path == award + 'get_all']
        if (len(back) != 1 or not back[0].active_and_enabled or not back[0].interactable
                or type(back[0].raw.get('instance_id')) is not int or not back[0].raw['instance_id']
                or len(markers) != 1 or markers[0].truncated or markers[0].sprite != 'get_all'
                or markers[0].active_in_hierarchy or markers[0].active_and_enabled
                or any(b.active_in_hierarchy and b.path == award + 'get_all' for b in state.buttons)):
            return None

        def one(group, path, key):
            values = [v for v in group if v.active_in_hierarchy and v.path == path]
            if len(values) == 1 and values[0].active_and_enabled and not values[0].truncated:
                return getattr(values[0], key)
            return ''

        icon = one(ui.images, award + 'pt/icon', 'sprite')
        if (not re.fullmatch(r'[1-9][0-9]*', icon)
                or one(ui.texts, award + 'pt/label', 'text') != 'Synchronization Progress'):
            return None
        points, maximum = self._meta_dossier_progress_in_ui(ui)
        # The list is virtualized. Require adjacent claimed and locked milestones
        # bracketing the exact points, in addition to the inactive Get All marker.
        thresholds = {}
        for text in ui.texts:
            if not text.active_in_hierarchy or not text.path.startswith(rows):
                continue
            if text.path.endswith('/get') and text.text.strip():
                return None
            if not text.path.endswith('/point/text'):
                continue
            index = text.path[len(rows):-len('/point/text')]
            if (not text.active_and_enabled or text.truncated or not re.fullmatch('[0-9]+', index)
                    or not re.fullmatch('[1-9][0-9]*', text.text) or int(index) in thresholds):
                return None
            thresholds[int(index)] = int(text.text)
        if not thresholds or sorted(set(thresholds.values())) != [thresholds[i] for i in sorted(thresholds)]:
            return None
        claimed = max((i for i, value in thresholds.items() if value <= points), default=None)
        if claimed is None or not points < thresholds.get(claimed + 1, 0) <= maximum:
            return None
        prior, following = rows + str(claimed) + '/', rows + str(claimed + 1) + '/'
        if (one(ui.texts, prior + 'got', 'text') != 'Claimed'
                or one(ui.images, prior + 'item/mask/Got', 'sprite') != 'item_tag_got'
                or one(ui.images, following + 'item/mask/Lock', 'sprite') != 'item_tag_lock'
                or any(i.active_in_hierarchy and i.path in (
                    prior + 'item/mask/Lock', following + 'item/mask/Got') for i in ui.images)):
            return None
        return (state.snapshot['pid'], state.scene_handle, back[0].raw['instance_id'], icon, points,
                maximum, claimed, thresholds[claimed], thresholds[claimed + 1])

    def completed_meta_repeat(self, state, ui):
        """A duplicate ship already awarded by the covered synchronization page.

        This proof can retire the previous award-close receipt or request a
        clean re-login. It never authorizes another claim or ship operation.
        """
        ship = 'OverlayCamera/Overlay/UIMain/NewShipUI(Clone)/shake_panel/'
        sync = 'UICamera/Canvas/UIOrigin/MetaCharacterSynUI(Clone)/'
        dossier = None
        if any(b.active_in_hierarchy and '/ArchivesWorldBossListUI(Clone)/' in b.path for b in state.buttons):
            dossier = self.claimed_dossier_key(state, ui)
            if not dossier:
                return None
        if (not state.generation <= ui.generation <= state.generation + 2
                or state.buttons_snapshot.get('truncated') is not False or ui.skipped_count
                or ui.image_truncated or ui.snapshot.get('text_truncated') is not False
                or (not dossier and any(b.active_in_hierarchy and not b.path.startswith((
                    ship, sync, 'UICamera/Canvas/UIOrigin/blur_panel/')) for b in state.buttons))
                or not self._new_ship_reward_visible_in_state(state, ui_state=ui)):
            return None
        badge = ship + 'rarity/MetaRepeat'
        def one(group, path, attr):
            values = [v for v in group if v.active_in_hierarchy and v.path == path]
            if (len(values) == 1 and values[0].active_and_enabled
                    and not values[0].truncated and values[0].bounds):
                return getattr(values[0], attr)
            return ''
        icon = one(ui.images, badge + '/Icon', 'sprite')
        if (not re.fullmatch(r'[1-9][0-9]*', icon)
                or one(ui.images, badge, 'sprite') != 'meta_repeat'
                or one(ui.images, badge + '/Special', 'sprite') != 'meta_repeat_special'
                or one(ui.texts, badge + '/Count', 'text') != '1'
                or one(ui.texts, badge + '/Symbol', 'text') != 'X'):
            return None
        if dossier:
            click = [b.raw.get('instance_id') for b in state.buttons if b.active_in_hierarchy and b.path == ship + 'click']
            if len(click) != 1 or type(click[0]) is not int or not click[0] or click[0] == dossier[2]:
                return None
            return (*dossier, icon, click[0])
        controls = [b.raw.get('instance_id') for b in state.buttons if b.active_in_hierarchy
                    and b.path in (ship + 'click', sync + 'TaskPanel/BtnGetMore')]
        if len(controls) != 2 or any(type(i) is not int or not i for i in controls) or len(set(controls)) != 2:
            return None
        points, eligible, claimed = self._meta_sync_totals(state, ui, sync)
        if eligible != claimed or not claimed:
            return None
        return state.snapshot['pid'], state.scene_handle, tuple(sorted(controls)), icon, points, claimed

    def _meta_character_sync_rewards_in_state(self, state, ui) -> Tuple[int, int, int]:
        return self._meta_sync_totals(state, ui, 'OverlayCamera/Overlay/UIMain/MetaCharacterSynUI(Clone)/')

    def _meta_sync_totals(self, state, ui, root):
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META synchronization reward frames are incoherent')
        paths = (root+'TaskPanel/BtnGetMore', root+'TaskPanel/BtnGetAll')
        controls = [b for b in state.buttons if b.path in paths
                    and b.active_in_hierarchy and b.active_and_enabled]
        images = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled]
        identity = [i for i in images if len(controls) == 1 and i.path == controls[0].path]
        if len(controls) != 1 or len(identity) != 1 or identity[0].truncated or identity[0].sprite != 'btn_getall':
            raise SemanticGateClosed('META synchronization reward identity is unsupported')
        texts = [t for t in ui.texts if t.active_in_hierarchy and t.active_and_enabled]
        def numbers(path):
            matches = [t for t in texts if t.path == path]
            if not matches or any(t.truncated or not re.fullmatch(r'[0-9]+', t.text.strip()) for t in matches):
                raise SemanticGateClosed('META synchronization reward numbers are incomplete')
            return [int(t.text.strip()) for t in matches]
        points = numbers(root+'PTPanel/Count/NumText')
        row = root+'TaskPanel/Scroll/Viewport/Content/TaskTpl(Clone)/'
        thresholds = numbers(row+'PT/Count/NumText')
        indices = numbers(row+'Target/IndexText')
        got = [i for i in images if i.path == row+'Info/AwardInfo/Award/Tag/Got']
        masks = [i for i in images if i.path == row+'GotMask']
        if (len(points) != 1 or len(thresholds) != len(set(thresholds))
                or len(indices) != len(thresholds) or len(set(indices)) != len(indices)
                or any(t <= 0 for t in thresholds)
                or len(masks) != len(got) or any(i.truncated for i in masks+got)
                or any(i.sprite != 'tag_got' for i in got)):
            raise SemanticGateClosed('META synchronization reward rows are incomplete or ambiguous')
        eligible = sum(t <= points[0] for t in thresholds)
        if len(got) > eligible or self._blocking_rules(state, 'meta/character/rewards'):
            raise SemanticGateClosed('META synchronization reward state is inconsistent or obscured')
        return points[0], eligible, len(got)

    def click_meta_character_sync_rewards(self) -> ActionReceipt:
        state = self.read_state()
        ui = self.read_ui_state()
        _, eligible, claimed = self._meta_character_sync_rewards_in_state(state, ui)
        if eligible <= claimed:
            raise SemanticGateClosed('META synchronization has no claimable rewards')
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META synchronization claim frames are incoherent')
        root = 'OverlayCamera/Overlay/UIMain/MetaCharacterSynUI(Clone)/TaskPanel/'
        targets = [b for b in state.buttons if b.path in (root+'BtnGetMore', root+'BtnGetAll')
                   and b.active_in_hierarchy and b.active_and_enabled]
        if len(targets) != 1:
            raise SemanticGateClosed('META synchronization claim target is absent or ambiguous')
        target = targets[0]
        images = [i for i in ui.images if i.path == target.path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if (not target.interactable or target.raycast_top is False
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or len(images) != 1 or images[0].sprite != 'btn_getall'
                or images[0].raycast_target is not True or images[0].bounds != target.bounds
                or self._blocking_rules(state, 'meta/character/rewards')):
            raise SemanticGateClosed('META synchronization claim target is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META synchronization claim')
        self._tap(round(target.point.x), round(target.point.y))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed after META synchronization claim')
        receipt = ActionReceipt(semantic_id='meta/character/rewards', generation=state.generation,
                                path=target.path, point=target.point, bounds=target.bounds)
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if self.read_state().generation > receipt.generation:
                if self.award_info_page_visible():
                    return receipt
                try:
                    if self.meta_character_sync_rewards()[2] > claimed:
                        return receipt
                except SemanticGateClosed:
                    pass
            self._sleep(0.2)
        raise SemanticGateClosed('META synchronization claim did not reach its reward postcondition')

    def meta_sync_progress_target(self):
        """The unlock control is distinct from the post-unlock menu."""
        root = 'UICamera/Canvas/UIMain/MetaCharacterUI(Clone)/HidePanel/PTPanel/'
        state = self.read_state()
        buttons = [b for b in state.buttons if b.active_in_hierarchy
                   and b.active_and_enabled and b.path.startswith(root)]
        syn = [b for b in buttons if b.path == root + 'SynBtn']
        if not syn:
            return None
        ui = self.read_ui_state()
        if (len(syn) != 1 or sum(b.path == root + 'PreviewBtn' for b in buttons) != 1
                or any(b.path == root + 'ShowWayBtn' for b in buttons)
                or state.generation != ui.generation or ui.image_truncated
                or self._blocking_rules(state, 'meta/character/progress')):
            raise SemanticGateClosed('META unlock controls are incomplete or ambiguous')
        target = syn[0]
        if (not target.interactable or target.raycast_top is not True or target.point is None
                or target.bounds is None or not target.bounds.contains(target.point)):
            raise SemanticGateClosed('META unlock is not actionable')
        for name, sprite in (('SynBtn', 'ptpanel_btn_syn'), ('SynBtn/Tag', 'menu_tag'),
                             ('PreviewBtn', 'ptpanel_btn_preview')):
            images = [i for i in ui.images if i.path == root + name
                      and i.active_in_hierarchy and i.active_and_enabled]
            if (len(images) != 1 or images[0].truncated or images[0].sprite != sprite
                    or images[0].bounds is None or (name == 'SynBtn' and (
                        images[0].bounds != target.bounds or not images[0].raycast_target))):
                raise SemanticGateClosed('META unlock graphic is not proven')
        amounts = []
        for suffix in ('Text', 'RedText'):
            texts = [t for t in ui.texts if t.path == root + 'Progress/PT/PTProgress' + suffix
                     and t.active_in_hierarchy and t.active_and_enabled]
            if len(texts) != 1 or texts[0].truncated or texts[0].bounds is None:
                raise SemanticGateClosed('META unlock progress is incomplete')
            match = re.fullmatch(r'<color=#[0-9A-Fa-f]{8}>([0-9]{1,9})</color>/([1-9][0-9]{0,8})', texts[0].text)
            if not match or int(match[1]) < int(match[2]):
                raise SemanticGateClosed('META synchronization threshold not proven')
            amounts.append((int(match[1]), int(match[2])))
        if amounts[0] != amounts[1]:
            raise SemanticGateClosed('META unlock progress is inconsistent')
        threshold = amounts[0][1]
        reviewed = {'com.bilibili.azurlane': {2000, 2500}, 'com.YoStarEN.AzurLane': {2000, 4500}}
        if threshold not in reviewed.get(self.fingerprint.package, {2000}):
            raise MetaSyncThresholdUnavailable(state.generation, threshold)
        return state.generation, target

    def click_meta_sync_progress(self) -> ActionReceipt:
        ready = self.meta_sync_progress_target()
        if ready is None or self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('META unlock is unavailable')
        generation, target = ready
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(semantic_id='meta/character/progress', generation=generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_character_pending_sync(self) -> Tuple[int, int]:
        """Read the pre-unlock phase; other reward phases remain unqualified."""
        state = self.read_state()
        root = 'UICamera/Canvas/UIMain/MetaCharacterUI(Clone)/HidePanel/PTPanel/'
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META character progress frames are incoherent')
        for name, sprite in [('ShowWayBtn', 'ptpanel_btn_showway'), ('PreviewBtn', 'ptpanel_btn_preview')]:
            buttons = [b for b in state.buttons if b.path == root + name
                       and b.active_in_hierarchy and b.active_and_enabled]
            images = [i for i in ui.images if i.path == root + name and i.active_in_hierarchy
                      and i.active_and_enabled and not i.truncated]
            if len(buttons) != 1 or len(images) != 1 or images[0].sprite != sprite:
                raise SemanticGateClosed('META character reward phase is not yet adapted')
        texts = [t for t in ui.texts if t.path == root + 'Progress/PT/PTProgressText'
                 and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if len(texts) != 1:
            raise SemanticGateClosed('META character progress is missing or ambiguous')
        match = re.fullmatch(r'([0-9]+)/([1-9][0-9]*)', re.sub(r'<[^>]*>', '', texts[0].text).strip())
        if match is None:
            raise SemanticGateClosed('META character progress is malformed')
        current, required = int(match[1]), int(match[2])
        if current >= required:
            raise SemanticGateClosed('META synchronization-ready reward phase is not yet adapted')
        if self._blocking_rules(state, 'meta/character/progress'):
            raise SemanticGateClosed('META character progress is obscured')
        return current, required

    def click_meta_character_back(self) -> ActionReceipt:
        if not (self.meta_character_page_visible() or self.meta_character_menu_visible()):
            raise SemanticGateClosed('META character page is absent')
        state = self.read_state()
        target = self._unique(state, 'meta/character/back')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is False
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/character/back')):
            raise SemanticGateClosed('META character back is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META character back')
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(semantic_id='meta/character/back', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_reward_preview_entry_visible(self) -> bool:
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/reward-preview/open')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return False
        if len(targets) != 1:
            raise SemanticGateClosed('META reward entry is ambiguous')
        target = targets[0]
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META reward entry frames are incoherent')
        images = [i for i in ui.images if i.path == target.path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if len(images) != 1 or images[0].sprite != 'btn_award':
            raise SemanticGateClosed('META reward entry identity is unsupported')
        return not self._blocking_rules(state, 'meta/reward-preview/open')

    def click_meta_reward_preview_entry(self) -> ActionReceipt:
        if not self.meta_reward_preview_entry_visible():
            raise SemanticGateClosed('META reward entry is absent')
        state = self.read_state()
        target = self._unique(state, 'meta/reward-preview/open')
        if (not target.actionable or target.raycast_top is not True
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/reward-preview/open')):
            raise SemanticGateClosed('META reward entry is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META reward entry')
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(semantic_id='meta/reward-preview/open', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_dossier_detail_visible(self) -> bool:
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/dossier/list')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return False
        if len(targets) != 1:
            raise SemanticGateClosed('META dossier list identity is ambiguous')
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META dossier frames are incoherent')
        root = targets[0].path.rsplit('/', 1)[0]
        hp = [t for t in ui.texts if t.path == root + '/hp/Text'
              and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if len(hp) != 1:
            raise SemanticGateClosed('META dossier HP identity is incomplete')
        match = re.fullmatch(r'([0-9]+)/([1-9][0-9]*)', re.sub(r'<[^>]*>', '', hp[0].text).strip())
        if match is None or int(match[1]) > int(match[2]):
            raise SemanticGateClosed('META dossier HP is malformed')
        return True

    def click_meta_dossier_list(self) -> ActionReceipt:
        if not self.meta_dossier_detail_visible():
            raise SemanticGateClosed('META dossier page is absent')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/list')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not True
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/list')):
            raise SemanticGateClosed('META dossier list target is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier input')
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(semantic_id='meta/dossier/list', generation=state.generation,
            path=target.path, point=target.point, bounds=target.bounds)

    def meta_dossier_detail_state(self, *, allow_auto_prompt=False, allow_auto_result=False) -> MetaDossierDetailState:
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/list')
        root = target.path.rsplit('/', 1)[0] + '/'
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('META dossier detail frames are incoherent')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or any(not ((rule.blocker_id == 'meta-dossier-auto-prompt' and allow_auto_prompt)
                            or (rule.blocker_id == 'meta-dossier-auto-result' and allow_auto_result))
                       for rule in self._blocking_rules(state, 'meta/dossier/list'))):
            raise SemanticReadUnavailable('META dossier detail is absent or obscured')
        def exact(path):
            texts = [t for t in ui.texts if t.path == root+path
                     and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
            if len(texts) != 1:
                raise SemanticGateClosed('META dossier detail text is absent or ambiguous: '+path)
            return re.sub(r'<[^>]*>', '', texts[0].text).strip()
        def fraction(path):
            value = re.fullmatch(r'([0-9]+)/([1-9][0-9]*)', exact(path))
            if value is None or int(value[1]) > int(value[2]):
                raise SemanticGateClosed('META dossier detail fraction is malformed: '+path)
            return int(value[1]), int(value[2])
        points, capacity = fraction('progress/value')
        hp, maximum = fraction('hp/Text')
        level = exact('hp/level/Text')
        if re.fullmatch(r'[1-9][0-9]*', level) is None:
            raise SemanticGateClosed('META dossier detail level is malformed')
        images = [i for i in ui.images if i.path == root+'btns/auto_btn'
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if not images and hp == 0:
            reward = self._unique(state, 'meta/dossier/reward')
            reward_images = [i for i in ui.images if i.path == reward.path
                             and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
            if (not reward.active_in_hierarchy or not reward.active_and_enabled
                    or len(reward_images) != 1 or reward_images[0].sprite != 'btn_get'):
                raise SemanticGateClosed('META completed dossier reward identity is incomplete')
            return MetaDossierDetailState(points, capacity, int(level), hp, maximum, None)
        if len(images) != 1 or not images[0].sprite:
            raise SemanticGateClosed('META dossier auto control identity is incomplete')
        return MetaDossierDetailState(points, capacity, int(level), hp, maximum, images[0].sprite)

    def meta_dossier_auto_result(self):
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/dossier/auto/result/confirm')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return None
        if len(targets) != 1:
            raise SemanticGateClosed('META dossier auto result is ambiguous')
        target = targets[0]
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation+2:
            raise SemanticGateClosed('META dossier auto result frames are incoherent')
        root = target.path.rsplit('/btns/start', 1)[0]
        def text(suffix):
            items = [t for t in ui.texts if t.path == root+'/'+suffix
                     and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
            if len(items) != 1:
                raise SemanticGateClosed('META dossier auto result text is incomplete: '+suffix)
            return re.sub(r'\s+', '', items[0].text)
        if (text('top/title') != '自动作战' or text('msg_panel/label') != '自动作战完成'
                or text('btns/start/pic') != '确定'):
            raise SemanticGateClosed('META dossier auto result identity is unsupported')
        values = [text('msg_panel/'+s+'/Text') for s in ('oil', 'battle_cnt', 'damage')]
        if any(re.fullmatch(r'[0-9]+', v) is None for v in values) or int(values[1]) <= 0 or int(values[2]) <= 0:
            raise SemanticGateClosed('META dossier auto result amounts are malformed')
        images = [i for i in ui.images if i.path == target.path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if (len(images) != 1 or images[0].sprite != 'btn_big_red'
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/auto/result/confirm')):
            raise SemanticGateClosed('META dossier auto result confirmation is not actionable')
        if self.meta_dossier_detail_state(allow_auto_result=True).current_hp != 0:
            raise SemanticGateClosed('META dossier auto result has remaining HP')
        return dict(oil=int(values[0]), battle_count=int(values[1]), damage=int(values[2]))

    def click_meta_dossier_auto_result_confirm(self) -> ActionReceipt:
        result = self._retry_transition_read(self.meta_dossier_auto_result)
        if result is None:
            raise SemanticGateClosed('META dossier auto result is absent')
        self.last_meta_dossier_auto_result = result
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/auto/result/confirm')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/auto/result/confirm')):
            raise SemanticGateClosed('META dossier auto result target changed')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier auto result input')
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic()+12.0
        while True:
            after = self.read_state()
            try:
                closed = (after.generation > state.generation and self.meta_dossier_auto_result() is None
                          and self.meta_dossier_detail_state().current_hp == 0)
            except SemanticGateClosed:
                closed = False
            if closed:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier auto result did not close')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/auto/result/confirm', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_dossier_reward_visible(self):
        if not self.meta_dossier_detail_visible():
            return False
        return self.meta_dossier_detail_state().current_hp == 0

    def click_meta_dossier_reward(self) -> ActionReceipt:
        if not self._retry_transition_read(self.meta_dossier_reward_visible):
            raise SemanticGateClosed('META completed dossier reward is absent')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/reward')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/reward')):
            raise SemanticGateClosed('META dossier reward is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier reward input')
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic()+12.0
        while True:
            after = self.read_state()
            if after.generation > state.generation and self.award_info_page_visible():
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier reward did not reach its award postcondition')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/reward', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_dossier_auto_remaining_seconds(self):
        detail = self.meta_dossier_detail_state()
        if detail.auto_sprite != 'auto_02':
            return None
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/auto/start')
        ui = self.read_ui_state()
        texts = [t for t in ui.texts if t.path == target.path+'/Text'
                 and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if not state.generation <= ui.generation <= state.generation+2 or len(texts) != 1:
            raise SemanticGateClosed('META dossier automatic countdown is incomplete')
        match = re.fullmatch(r'([0-9]+):([0-5][0-9]):([0-5][0-9])', texts[0].text.strip())
        if match is None or detail.current_hp <= 0:
            raise SemanticGateClosed('META dossier automatic countdown is malformed')
        return int(match[1])*3600+int(match[2])*60+int(match[3])

    def meta_dossier_auto_prompt(self):
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/dossier/auto/confirm')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return None
        if len(targets) != 1:
            raise SemanticGateClosed('META dossier auto prompt is ambiguous')
        target = targets[0]
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation+2:
            raise SemanticGateClosed('META dossier auto prompt frames are incoherent')
        root = target.path.rsplit('/btns/start', 1)[0]
        def text(suffix):
            items = [t for t in ui.texts if t.path == root+'/'+suffix
                     and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
            if len(items) != 1:
                raise SemanticGateClosed('META dossier auto prompt text is incomplete: '+suffix)
            return items[0].text.strip()
        if text('top/title') != '自动作战' or text('btns/start/pic') != '开始':
            raise SemanticGateClosed('META dossier auto prompt identity is unsupported')
        minutes = re.fullmatch(r'([1-9][0-9]*)MIN', text('msg_panel/time/Text'))
        values = [text('msg_panel/'+s+'/Text') for s in ('oil', 'battle_cnt', 'highest_damage')]
        # CN caps only the estimated battle count. Oil and duration must
        # still be exact. Preserve the displayed bound in the receipt.
        capped = values[1] == '>100' and self.fingerprint.package == 'com.bilibili.azurlane'
        if capped and (text('msg_panel/battle_cnt/label') != '作战次数'
                       or text('msg_panel/oil/label') != '累计油耗'
                       or text('msg_panel/time/label') != '所需时间'):
            raise SemanticGateClosed('META dossier auto prompt labels changed')
        if (minutes is None or not re.fullmatch(r'[0-9]+', values[0])
                or not re.fullmatch(r'[0-9]+', values[2])
                or not (capped or re.fullmatch(r'[0-9]+', values[1]))):
            raise SemanticGateClosed('META dossier auto prompt costs are malformed')
        if (not capped and int(values[1]) <= 0) or int(values[2]) <= 0:
            raise SemanticGateClosed('META dossier auto prompt has no proven challenge')
        images = [i for i in ui.images if i.path == target.path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        if (len(images) != 1 or images[0].sprite != 'btn_big_red'
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/auto/confirm')):
            raise SemanticGateClosed('META dossier auto confirmation is not actionable')
        return {'minutes': int(minutes[1]), 'oil': int(values[0]),
                'battle_count': values[1] if capped else int(values[1]), 'highest_damage': int(values[2])}

    def click_meta_dossier_auto_confirm(self) -> ActionReceipt:
        costs = self._retry_transition_read(self.meta_dossier_auto_prompt)
        if costs is None:
            raise SemanticGateClosed('META dossier auto confirmation is absent')
        detail = self.meta_dossier_detail_state(allow_auto_prompt=True)
        if detail.current_hp <= 0 or detail.auto_sprite != 'auto_01':
            raise SemanticGateClosed('META dossier auto confirmation has no available dossier')
        if self.meta_dossier_auto_prompt() != costs:
            raise SemanticGateClosed('META dossier auto costs changed before confirmation')
        self.last_meta_dossier_auto_costs = costs
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/auto/confirm')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/auto/confirm')):
            raise SemanticGateClosed('META dossier auto confirmation target changed')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier auto confirmation')
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic()+12.0
        while True:
            after = self.read_state()
            try:
                advanced = (after.generation > state.generation
                            and self.meta_dossier_auto_prompt() is None
                            and self.meta_dossier_auto_remaining_seconds() is not None)
            except SemanticGateClosed:
                # The native server transition briefly mounts Loading. Wait
                # for typed postconditions without dispatching another input.
                advanced = False
            if advanced:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier auto confirmation did not change its phase')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/auto/confirm', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def click_meta_dossier_auto_start(self) -> ActionReceipt:
        summary = self._retry_transition_read(self.meta_dossier_detail_state)
        if summary.auto_sprite == 'auto_03':
            raise SemanticGateClosed('META dossier automatic attack requires one completed challenge')
        if summary.current_hp <= 0 or summary.auto_sprite != 'auto_01':
            raise SemanticGateClosed('META dossier automatic attack is not available')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/auto/start')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/auto/start')):
            raise SemanticGateClosed('META dossier auto target is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier auto input')
        self.last_meta_dossier_auto_transition = []
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic() + 12.0
        while True:
            after = self.read_state()
            ui = self.read_ui_state()
            if after.generation <= ui.generation <= after.generation + 2:
                self.last_meta_dossier_auto_transition.append({
                    'generation': after.generation,
                    'texts': [{'path': t.path, 'text': t.text} for t in ui.texts
                              if t.active_in_hierarchy and t.active_and_enabled
                              and not t.truncated and t.text.strip()
                              and 'ArchivesWorldBossDetailUI(Clone)' not in t.path],
                    'buttons': [b.path for b in after.buttons if b.active_in_hierarchy
                                and b.active_and_enabled and '/WorldBossUI(Clone)/' not in b.path],
                })
                self.last_meta_dossier_auto_transition = self.last_meta_dossier_auto_transition[-32:]
            if (after.generation > state.generation and self.meta_dossier_auto_prompt() is not None):
                # Only acknowledge opening the confirmation layer. Its content
                # and input require a separate reviewed confirmation port.
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier auto start did not reach its confirmation postcondition')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/auto/start', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def click_meta_dossier_start(self) -> ActionReceipt:
        summary = self._retry_transition_read(self.meta_dossier_detail_state)
        if summary.current_hp <= 0:
            raise SemanticGateClosed('META dossier has no remaining HP')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/start')
        ui = self.read_ui_state()
        images = [i for i in ui.images if i.path == target.path and i.active_in_hierarchy
                  and i.active_and_enabled and not i.truncated]
        if (not state.generation <= ui.generation <= state.generation+2
                or len(images) != 1 or images[0].sprite != 'btn_start'
                or not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/start')):
            raise SemanticGateClosed('META dossier start is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier start')
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic()+12.0
        while True:
            after = self.read_state()
            if after.generation > state.generation and self.daily_precombat_visible():
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier start did not reach its fleet preparation postcondition')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/start', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def meta_dossier_assist_visible(self) -> bool:
        state = self.read_state()
        targets = [b for b in self._matches(state, 'meta/dossier/current')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if not targets:
            return False
        if len(targets) != 1:
            raise SemanticGateClosed('META dossier assist list is ambiguous')
        root = targets[0].path.rsplit('/', 1)[0]
        return sum(b.path == root + '/list_panel/frame/filter/refresh_btn'
                   and b.active_in_hierarchy and b.active_and_enabled for b in state.buttons) == 1

    def click_meta_dossier_current(self) -> ActionReceipt:
        if not self.meta_dossier_assist_visible():
            raise SemanticGateClosed('META dossier assist page is unavailable')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/current')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not True
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/current')):
            raise SemanticGateClosed('META current list target is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META list input')
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(semantic_id='meta/dossier/current', generation=state.generation,
            path=target.path, point=target.point, bounds=target.bounds)

    def meta_entrance_available(self) -> bool:
        """Admit the exact META link card on the reward summary page."""

        state = self.read_state()
        page = self._matches(state, "reward/page/back")
        entrance = self._matches(state, "reward/meta/enter")
        if len(page) != 1 or len(entrance) != 1:
            return False
        target = entrance[0]
        # This Selectable delegates the final raycast to its child Image.  The
        # observer therefore reports no top Button while still proving the
        # unique enabled/interactable card and its exact geometry.
        return bool(
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "reward/meta/enter")
        )

    def click_meta_entrance(self) -> ActionReceipt:
        """Open META through the proven delegated reward-summary card."""

        if not self.meta_entrance_available():
            raise SemanticGateClosed("META entrance is not actionable")
        state = self.read_state()
        target = self._unique(state, "reward/meta/enter")
        assert target.point is not None and target.bounds is not None
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="reward/meta/enter",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def meta_entrance_state(self) -> MetaEntranceState:
        """Read current and dossier META resources from the landing page."""

        button_state = self.read_state()
        back = self._unique(button_state, "meta/page/back")
        current = self._unique(button_state, "meta/current/open")
        dossier = self._unique(button_state, "meta/dossier/open")
        if not all(
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            for target in (back, current, dossier)
        ):
            raise SemanticGateClosed("META landing page identity is absent")
        ui_state = self.read_ui_state()
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed("META landing snapshots are not coherent")
        root = "WorldBossUI(Clone)/pages/WorldBossEntranceUI(Clone)/"

        def exact(path: str) -> str:
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(root + path)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "META landing text is absent or ambiguous: " + path
                )
            return re.sub(r"<[^>]*>", "", matches[0].text).strip()

        def fraction(value: str, field: str) -> Tuple[int, int]:
            match = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", value)
            if match is None:
                raise SemanticGateClosed("META " + field + " is malformed")
            actual, capacity = map(int, match.groups())
            if actual > capacity:
                raise SemanticGateClosed("META " + field + " is inconsistent")
            return actual, capacity

        current_points, current_capacity = fraction(
            exact("current_progress/value"), "current progress"
        )
        dossier_points, dossier_capacity = fraction(
            exact("past_progress/value"), "dossier progress"
        )
        daily_points, daily_capacity = fraction(exact("current/acc"), "daily progress")
        consume_text = exact("current/consume")
        remaining_text = exact("current/time")
        day_pattern = (r"([0-9]+)\s+day\(s\)" if self.fingerprint.package == "com.YoStarEN.AzurLane"
                       else r"([0-9]+)天")
        days = re.fullmatch(day_pattern, remaining_text)
        if (
            re.fullmatch(r"[1-9][0-9]*", consume_text) is None
            or days is None
        ):
            raise SemanticGateClosed("META schedule summary is malformed")
        return MetaEntranceState(
            current_points=current_points,
            current_capacity=current_capacity,
            dossier_points=dossier_points,
            dossier_capacity=dossier_capacity,
            daily_points=daily_points,
            daily_capacity=daily_capacity,
            consume_points=int(consume_text),
            remaining_days=int(days.group(1)),
        )

    def meta_page_visible(self) -> bool:
        """Return whether a reviewed WorldBoss page owns UI."""

        for probe in (
            self.meta_entrance_state,
            self.meta_current_empty_points,
            self.meta_dossier_empty_points,
            self.meta_dossier_sync_points,
            self.meta_current_detail_state,
            self.meta_assist_state,
        ):
            try:
                probe()
                return True
            except SemanticGateClosed:
                pass
        return self.meta_dossier_detail_visible()

    def click_meta_home(self) -> ActionReceipt:
        """Return from any reviewed META page through its exact home control."""

        def read_target():
            if not self.meta_page_visible():
                raise SemanticGateClosed("META page identity is absent")
            state = self.read_state()
            target = self._unique(state, "meta/home")
            if not (
                target.active_in_hierarchy
                and target.active_and_enabled
                and target.interactable
                and target.raycast_top is None
                and target.point is not None
                and target.bounds is not None
                and target.bounds.contains(target.point)
                and not self._blocking_rules(state, "meta/home")
            ):
                raise SemanticReadUnavailable("META home control is not actionable")
            return state, target

        # Re-read the complete existing proof while the returned assist list
        # settles. The common transition helper injects no input and still
        # fails after its bounded attempts if any proof remains unavailable.
        state, target = self._retry_transition_read(read_target)
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed before META home input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed after META home input")
        return MetaHomeReceipt(
            landing_owner=landing_owner(state),
            semantic_id="meta/home",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def meta_category_back_control(self):
        """Prove the inner-page return used by ALAS' ASH_QUIT branch."""
        if not self.meta_page_visible():
            raise SemanticGateClosed("META category page identity is absent")
        state = self.read_state()
        target = self._unique(state, 'meta/category/back')
        if not (
            target.active_in_hierarchy and target.active_and_enabled
            and target.interactable and target.raycast_top in (None, True)
            and target.point is not None and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, 'meta/category/back')
        ):
            raise SemanticGateClosed("META category back control is not actionable")
        return state, target

    def click_meta_category_back(self) -> ActionReceipt:
        state, target = self.meta_category_back_control()
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt('meta/category/back', state.generation,
                             target.point, target.bounds, target.path)

    def click_meta_card(self, dossier: bool) -> ActionReceipt:
        """Open one exact META category card from a proven landing state."""

        self.meta_entrance_state()
        state = self.read_state()
        semantic_id = "meta/dossier/open" if dossier else "meta/current/open"
        target = self._unique(state, semantic_id)
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, semantic_id)
        ):
            raise SemanticGateClosed("META category card is not actionable")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id=semantic_id,
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def meta_current_detail_state(self) -> MetaCurrentDetailState:
        """Read the exact self-beacon detail page before assist or combat."""

        button_state = self.read_state()
        reward_phase = any(b.active_in_hierarchy and b.active_and_enabled
                           for b in self._matches(button_state, 'meta/current/reward'))
        control_ids = (('meta/current/detail/list', 'meta/current/reward') if reward_phase
                       else ('meta/current/detail/list', 'meta/current/help', 'meta/current/start'))
        controls = tuple(
            self._unique(button_state, semantic_id)
            for semantic_id in control_ids
        )
        if not all(
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            for target in controls
        ):
            raise SemanticGateClosed("META current detail identity is absent")
        if any(
            self._blocking_rules(button_state, semantic_id)
            for semantic_id in control_ids
        ):
            raise SemanticGateClosed("META current detail is obstructed")
        ui_state = self.read_ui_state()
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed("META current detail snapshots are not coherent")
        root = "WorldBossUI(Clone)/pages/CurrentWorldBossDetailUI(Clone)/"

        def exact(path: str) -> str:
            matches = tuple(
                text.text.strip()
                for text in ui_state.texts
                if text.path.endswith(root + path)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
            )
            if len(matches) != 1:
                raise SemanticGateClosed("META current detail text is ambiguous")
            return matches[0]

        progress = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", exact("progress/value"))
        attempts = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", exact("point/Text"))
        hp = re.fullmatch(
            r"([0-9]+)/<color=#[0-9A-Fa-f]{6}>([1-9][0-9]*)</color>",
            exact("hp/Text"),
        )
        level = exact("hp/level/Text")
        if progress is None or attempts is None or hp is None or not level.isdigit():
            raise SemanticGateClosed("META current detail summary is malformed")
        current_points, point_capacity = map(int, progress.groups())
        remaining_attempts, attempt_capacity = map(int, attempts.groups())
        current_hp, max_hp = map(int, hp.groups())
        if reward_phase:
            target = controls[1]
            images = [i for i in ui_state.images if i.path == target.path
                      and i.active_in_hierarchy and i.active_and_enabled]
            if (current_hp != 0 or len(images) != 1 or images[0].truncated
                    or images[0].sprite != 'btn_get'):
                raise SemanticGateClosed('META completed beacon reward identity is unsupported')
        if (
            current_points > point_capacity
            or remaining_attempts > attempt_capacity
            or current_hp > max_hp
        ):
            raise SemanticGateClosed("META current detail summary is inconsistent")
        return MetaCurrentDetailState(
            current_points=current_points,
            point_capacity=point_capacity,
            remaining_attempts=remaining_attempts,
            attempt_capacity=attempt_capacity,
            level=int(level),
            current_hp=current_hp,
            max_hp=max_hp,
        )

    def _click_meta_current_detail_control(self, semantic_id: str) -> ActionReceipt:
        self._retry_transition_read(self.meta_current_detail_state)
        state = self.read_state()
        target = self._unique(state, semantic_id)
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, semantic_id)
        ):
            raise SemanticGateClosed("META current detail control is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META detail input')
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id=semantic_id,
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_meta_current_help(self) -> ActionReceipt:
        return self._click_meta_current_detail_control("meta/current/help")

    def meta_current_reward_visible(self) -> bool:
        if not self._matches(self.read_state(), 'meta/current/reward'):
            return False
        return self.meta_current_detail_state().current_hp == 0

    def click_meta_current_reward(self) -> ActionReceipt:
        if not self.meta_current_reward_visible():
            raise SemanticGateClosed('META completed beacon reward is absent')
        return self._click_meta_current_detail_control('meta/current/reward')

    def click_meta_current_start(self) -> ActionReceipt:
        return self._click_meta_current_detail_control("meta/current/start")

    def click_meta_current_detail_list(self) -> ActionReceipt:
        return self._click_meta_current_detail_control("meta/current/detail/list")

    def meta_current_empty_points(self, *, require_create: bool = False) -> Tuple[int, int]:
        """Read current-beacon points from the exact empty-beacon page."""

        return self._meta_empty_points('current', require_create=require_create)

    def meta_dossier_empty_points(self, *, require_create: bool = False) -> Tuple[int, int]:
        """Read archive points from the mounted empty dossier page."""

        return self._meta_empty_points('dossier', require_create=require_create)

    def meta_dossier_sync_points(self) -> int:
        return self.meta_dossier_progress()[0]

    def meta_dossier_progress(self) -> Tuple[int, int]:
        state = self.read_state()
        back = self._unique(state, 'meta/dossier/sync/back')
        ui = self.read_ui_state()
        if (not back.active_in_hierarchy or not back.active_and_enabled
                or not back.interactable or back.raycast_top is not None
                or not state.generation <= ui.generation <= state.generation + 2
                or self._blocking_rules(state, 'ui/absence-probe')):
            raise SemanticGateClosed('META dossier sync page is not coherent or unobscured')
        return self._meta_dossier_progress_in_ui(ui)

    def _meta_dossier_progress_in_ui(self, ui):
        root = 'WorldBossUI(Clone)/pages/ArchivesWorldBossListUI(Clone)/'
        values = [t.text.strip() for t in ui.texts if t.path.endswith(root+'main/award/pt/Text')
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        selected = [t.text.strip() for t in ui.texts
                    if re.search(re.escape(root)+r'main/list/scrollrect/content/[0-9]+/underway/label$', t.path)
                    and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if len(values) != 1 or not values[0].isdecimal() or len(selected) != 1:
            raise SemanticGateClosed('META dossier sync point identity is ambiguous')
        label = r'Sync Pt\s?' if self.fingerprint.package == 'com.YoStarEN.AzurLane' else '同步值'
        match = re.fullmatch(label + r'\(([0-9]+)/([1-9][0-9]*)\)', selected[0])
        if match is None or int(match[1]) != int(values[0]) or int(match[1]) > int(match[2]):
            raise SemanticGateClosed('META dossier sync point identity is inconsistent')
        return int(match[1]), int(match[2])

    def meta_dossier_sync_page_visible(self) -> bool:
        if not self.observation_target_present('meta/dossier/sync/back'):
            return False
        self._retry_transition_read(self.meta_dossier_sync_points)
        return True

    def meta_dossier_sync_reward_available(self) -> bool:
        """Read the game's explicit eligibility marker, including inactive state."""
        return self._retry_transition_read(self._meta_dossier_sync_reward_available)

    def _meta_dossier_sync_reward_available(self) -> bool:
        if self.meta_dossier_sync_page_visible():
            suffix = 'WorldBossUI(Clone)/pages/ArchivesWorldBossListUI(Clone)/main/award/get_all'
        elif self.meta_dossier_detail_visible():
            self.meta_dossier_detail_state()
            suffix = 'WorldBossUI(Clone)/pages/ArchivesWorldBossDetailUI(Clone)/archives_btn/tip'
        else:
            self.meta_dossier_empty_points()
            suffix = 'WorldBossUI(Clone)/pages/ArchivesWorldBossEmptyUI(Clone)/archives_btn/tip'
        state = self.read_state()
        ui = self.read_ui_state()
        markers = [i for i in ui.images if i.path.endswith(suffix)]
        if (not state.generation <= ui.generation <= state.generation + 2
                or self._blocking_rules(state, 'ui/absence-probe')
                or len(markers) != 1 or markers[0].truncated
                or markers[0].active_in_hierarchy != markers[0].active_and_enabled):
            raise SemanticGateClosed('META dossier reward eligibility marker is incomplete or incoherent')
        return markers[0].active_in_hierarchy

    def click_meta_dossier_sync_rewards(self, *, observe_after=None) -> ActionReceipt:
        self.meta_dossier_sync_points()
        if not self.meta_dossier_sync_reward_available():
            raise SemanticGateClosed('META dossier synchronization has no claimable rewards')
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/sync/rewards')
        ui = self.read_ui_state()
        images = [i for i in ui.images if i.path == target.path]
        if (not state.generation <= ui.generation <= state.generation + 2
                or len(images) != 1 or images[0].truncated
                or not images[0].active_in_hierarchy or not images[0].active_and_enabled
                or images[0].bounds != target.bounds
                or not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is False
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/sync/rewards')):
            raise SemanticGateClosed('META dossier synchronization reward target is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier synchronization claim')
        self._tap(round(target.point.x), round(target.point.y))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed after META dossier synchronization claim')
        receipt = ActionReceipt(semantic_id='meta/dossier/sync/rewards', generation=state.generation,
                                path=target.path, point=target.point, bounds=target.bounds)
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            try:
                after = observe_after() if observe_after is not None else self
                if after.read_state().generation > state.generation:
                    if after.award_info_page_visible():
                        return receipt
                    if after.meta_dossier_sync_page_visible() and not after.meta_dossier_sync_reward_available():
                        return receipt
            except SemanticGateClosed:
                pass  # Read the server transition; never repeat its input.
            self._sleep(.2)
        raise SemanticGateClosed('META dossier synchronization claim did not reach its reward postcondition')

    def meta_dossier_sync_entry(self):
        """Bind the archive progress button and both counters to one observation."""
        self.meta_dossier_empty_points()
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/sync/open')
        ui = self.read_ui_state()
        if (state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get('text_truncated') is not False):
            raise SemanticGateClosed('META dossier sync entry snapshots are not coherent')
        images = [i for i in ui.images if i.path == target.path
                  and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        values = [t.text.strip() for t in ui.texts if t.path == target.path+'/Text'
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if (len(images) != 1 or images[0].sprite != 'btn' or len(values) != 1
                or re.fullmatch(r'[0-9]+/[1-9][0-9]*', values[0]) is None):
            raise SemanticGateClosed('META dossier sync entry identity is unsupported')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/sync/open')):
            raise SemanticGateClosed('META dossier sync entry is not actionable')
        current, total = map(int, values[0].split('/'))
        if current > total:
            raise SemanticGateClosed('META dossier entry progress exceeds total')
        return state, target, (current, total)

    def click_meta_dossier_sync_open(self) -> ActionReceipt:
        return self.open_meta_dossier_progress()[0]

    def open_meta_dossier_progress(self):
        """Expose the source value alongside the actual entry receipt."""
        state, target, progress = self.meta_dossier_sync_entry()
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier sync entry')
        self._tap(round(target.point.x), round(target.point.y))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed after META dossier sync entry')
        return ActionReceipt(semantic_id='meta/dossier/sync/open', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds), progress

    def _meta_empty_points(self, category, *, require_create):
        list_id = ('meta/dossier/empty/list' if category == 'dossier' else 'meta/current/list')
        create_id = 'meta/' + category + '/create'

        button_state = self.read_state()
        controls = tuple(
            self._unique(button_state, semantic_id)
            for semantic_id in ((list_id, create_id) if require_create else (list_id,))
        )
        if not all(
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            for target in controls
        ):
            raise SemanticGateClosed("META empty-beacon page identity is absent")
        ui_state = self.read_ui_state()
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed("META empty-beacon snapshots are not coherent")
        page = ('ArchivesWorldBossEmptyUI' if category == 'dossier' else 'CurrentWorldBossEmptyUI')
        root = 'WorldBossUI(Clone)/pages/' + page + '(Clone)/'
        suffix = root + 'progress/value'
        if category == 'dossier':
            for target, sprite in zip(controls, ('archives_list_btn', 'useitem')):
                images = [i for i in ui_state.images if i.path == target.path
                          and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
                if len(images) != 1 or images[0].sprite != sprite:
                    raise SemanticGateClosed('META empty dossier control identity is unsupported')
        values = tuple(
            text.text.strip()
            for text in ui_state.texts
            if text.path.endswith(suffix)
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
        )
        if len(values) != 1:
            raise SemanticGateClosed("META empty-beacon point counter is ambiguous")
        match = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", values[0])
        if match is None:
            raise SemanticGateClosed("META empty-beacon point counter is malformed")
        current, capacity = map(int, match.groups())
        if current > capacity:
            raise SemanticGateClosed("META empty-beacon points are inconsistent")
        return current, capacity

    def click_meta_dossier_create(self) -> ActionReceipt:
        self._retry_transition_read(lambda: self.meta_dossier_empty_points(require_create=True))
        state = self.read_state()
        target = self._unique(state, 'meta/dossier/create')
        if (not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, 'meta/dossier/create')):
            raise SemanticGateClosed('META dossier create control is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META dossier create')
        self._tap(round(target.point.x), round(target.point.y))
        deadline = time.monotonic() + 12.0
        while True:
            after = self.read_state()
            if after.generation > state.generation and self.meta_dossier_detail_visible():
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META dossier create did not reach its detail postcondition')
            self._sleep(.2)
        return ActionReceipt(semantic_id='meta/dossier/create', generation=state.generation,
                             path=target.path, point=target.point, bounds=target.bounds)

    def click_meta_current_create(self) -> ActionReceipt:
        """Create a current beacon from the exact empty-beacon control."""

        self.meta_current_empty_points(require_create=True)
        state = self.read_state()
        target = self._unique(state, "meta/current/create")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "meta/current/create")
        ):
            raise SemanticGateClosed("META beacon create control is not actionable")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="meta/current/create",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_meta_current_list(self) -> ActionReceipt:
        """Open the exact current-beacon assist list without selecting combat."""

        state = self.read_state()
        target = self._unique(state, "meta/current/list")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "meta/current/list")
        ):
            raise SemanticGateClosed("META assist list is not actionable")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="meta/current/list",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def en_meta_empty_assist_list(self) -> bool:
        """Recognize the list only. Empty slots never supply a start target."""
        if self.fingerprint.package != "com.YoStarEN.AzurLane":
            return False
        root = "UICamera/Canvas/UIMain/WorldBossUI(Clone)/pages/CurrentWorldBossChallengeUI(Clone)/"
        state = self.read_state()
        if self._matches(state, "meta/assist/start"):
            return False
        ui = self.read_ui_state()
        if (not state.generation <= ui.generation <= state.generation + 2
                or ui.skipped_count or ui.image_truncated):
            return False
        counts = [t for t in ui.texts if t.path == root + "point/Text"
                  and t.active_in_hierarchy and t.active_and_enabled]
        slots = root + "list_panel/mask/bg/container/"
        empty = [i.path for i in ui.images if i.path.startswith(slots) and i.path.endswith("/empty")
                 and i.active_in_hierarchy and i.active_and_enabled and not i.truncated and i.bounds]
        return bool(len(counts) == 1 and counts[0].bounds and not counts[0].truncated
                    and re.fullmatch("[0-3]/3", counts[0].text)
                    and sorted(empty) == [slots + str(i) + "/empty" for i in range(1, 9)])

    def meta_assist_state(self) -> MetaAssistState:
        """Read the selected assist beacon and remaining daily attempts."""

        button_state = self.read_state()
        start = self._unique(button_state, "meta/assist/start")
        root = "WorldBossUI(Clone)/pages/CurrentWorldBossChallengeUI(Clone)/"
        candidate_pattern = re.compile(
            r".*/" + re.escape(root) + r"list_panel/mask/bg/container/[1-9][0-9]*$"
        )
        candidates = tuple(
            button
            for button in button_state.buttons
            if candidate_pattern.fullmatch(button.path) is not None
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.point is not None
            and button.bounds is not None
        )
        if not (
            start.active_in_hierarchy
            and start.active_and_enabled
            and start.point is not None
            and start.bounds is not None
            and candidates
        ):
            raise SemanticGateClosed("META assist page identity is absent")
        ui_state = self.read_ui_state()
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed("META assist snapshots are not coherent")
        selected_pattern = re.compile(
            r".*/"
            + re.escape(root)
            + r"list_panel/mask/bg/container/([1-9][0-9]*)/selected(?:/.*)?$"
        )
        selected_indices = {
            int(match.group(1))
            for text in ui_state.texts
            if text.active_in_hierarchy
            and text.active_and_enabled
            and (match := selected_pattern.fullmatch(text.path)) is not None
        }
        if len(selected_indices) != 1:
            raise SemanticGateClosed("META selected assist candidate is ambiguous")

        def exact(path: str) -> str:
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(root + path)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "META assist text is absent or ambiguous: " + path
                )
            return text_value(matches[0])

        def text_value(text: TextState) -> str:
            return re.sub(r"<[^>]*>", "", text.text).strip()

        attempts_match = re.fullmatch(r"([0-9]+)/([1-9][0-9]*)", exact("point/Text"))
        hp_match = re.fullmatch(r"HP:([1-9][0-9]*)", exact("main/hp/Text"))
        level = exact("main/hp/level/Text")
        if (
            attempts_match is None
            or hp_match is None
            or re.fullmatch(r"[1-9][0-9]*", level) is None
        ):
            raise SemanticGateClosed("META assist summary is malformed")
        attempts, capacity = map(int, attempts_match.groups())
        selected_candidate_index = next(iter(selected_indices))
        candidate_indices = {int(candidate.name) for candidate in candidates}
        if attempts > capacity:
            raise SemanticGateClosed("META assist attempts are inconsistent")
        if selected_candidate_index not in candidate_indices:
            raise SemanticGateClosed("META selected assist candidate is inconsistent")
        return MetaAssistState(
            remaining_attempts=attempts,
            attempt_capacity=capacity,
            selected_level=int(level),
            selected_hp=int(hp_match.group(1)),
            candidate_count=len(candidates),
            selected_candidate_index=selected_candidate_index,
        )

    def click_meta_assist_next_candidate(
        self,
        *,
        expected_index: int,
        expected_level: int,
    ) -> ActionReceipt:
        """Select the next mounted assist candidate with exact stale-state guards."""

        if (
            isinstance(expected_index, bool)
            or not isinstance(expected_index, int)
            or expected_index < 1
            or isinstance(expected_level, bool)
            or not isinstance(expected_level, int)
            or expected_level < 1
        ):
            raise SemanticGateClosed("META assist candidate expectation is invalid")
        summary = self.meta_assist_state()
        if (
            summary.selected_candidate_index != expected_index
            or summary.selected_level != expected_level
        ):
            raise SemanticGateClosed("META assist candidate changed before selection")

        state = self.read_state()
        root = "WorldBossUI(Clone)/pages/CurrentWorldBossChallengeUI(Clone)/"
        candidate_pattern = re.compile(
            r".*/" + re.escape(root) + r"list_panel/mask/bg/container/([1-9][0-9]*)$"
        )
        candidates = []
        for button in state.buttons:
            match = candidate_pattern.fullmatch(button.path)
            if match is None or button.name != match.group(1):
                continue
            candidates.append((int(match.group(1)), button))
        candidates.sort(key=lambda item: item[0])
        indices = tuple(index for index, _button in candidates)
        if len(candidates) < 2 or expected_index not in indices:
            raise SemanticGateClosed("META next assist candidate is absent")
        selected_position = indices.index(expected_index)
        next_index, target = candidates[(selected_position + 1) % len(candidates)]
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and 0 <= target.point.x < self.fingerprint.width
            and 0 <= target.point.y < self.fingerprint.height
            and not self._blocking_rules(state, "meta/assist/start")
        ):
            raise SemanticGateClosed("META next assist candidate is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before META candidate input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="meta/assist/candidate/{0}".format(next_index),
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_meta_assist_start(self) -> ActionReceipt:
        """Start the currently proven META assist target."""

        summary = self.meta_assist_state()
        if summary.remaining_attempts < 1:
            raise SemanticGateClosed("META assist attempts are exhausted")
        state = self.read_state()
        target = self._unique(state, "meta/assist/start")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and 0 <= target.point.x < self.fingerprint.width
            and 0 <= target.point.y < self.fingerprint.height
        ):
            raise SemanticGateClosed("META assist start is not actionable")
        blockers = tuple(b.blocker_id for b in self._blocking_rules(state, "meta/assist/start"))
        if blockers:
            if blockers == ('loading',) or (blockers == ('daily-precombat',)
                                            and self._daily_precombat_visible(state)):
                raise SemanticInputBlocked("meta/assist/start", state.generation, blockers, observed_state=state)
            raise SemanticGateClosed("META assist start is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before META assist entry")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="meta/assist/start",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def meta_assist_sortie_prompt_visible(self) -> bool:
        state = self.read_state()
        ui_state = self.read_ui_state()
        prompt = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("Msgbox(Clone)/window/msg_panel/content")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and text.text.strip() == "保存当前编队并出击？"
        )
        return bool(
            len(prompt) == 1
            and len(self._matches(state, "os/exit/confirm")) == 1
            and len(self._matches(state, "os/exit/cancel")) == 1
        )

    def click_meta_precombat_empty_vanguard(self) -> ActionReceipt:
        """Open one proven empty formation slot for task-scoped manual setup."""

        return self._click_meta_precombat_empty_slot('vanguard')

    def click_meta_precombat_empty_main(self, expected_vanguard_sprite: str) -> ActionReceipt:
        return self._click_meta_precombat_empty_slot('main', expected_vanguard_sprite)

    def _click_meta_precombat_empty_slot(self, role, expected_vanguard_sprite=None):
        if not self.daily_precombat_visible():
            raise SemanticGateClosed('META formation preparation is absent')
        state = self.read_state()
        semantic_id = 'meta/precombat/'+role+'/add'
        target = self._unique(state, semantic_id)
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation+2:
            raise SemanticGateClosed('META formation frames are incoherent')
        root = 'OverlayCamera/Overlay/UIMain/PreCombatUI(Clone)/'
        dossier = [b for b in self._matches(state, 'meta/dossier/list')
                   if b.active_in_hierarchy and b.active_and_enabled]
        if len(dossier) != 1:
            raise SemanticGateClosed('META dossier owner is absent or ambiguous behind preparation')
        for side in ('main', 'vanguard'):
            powers = [t for t in ui.texts if t.path == root+'adapt/middle/gear_score/'+side+'/Text'
                      and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
            expected_empty = role == 'vanguard' or side == 'main'
            if (len(powers) != 1 or (expected_empty and powers[0].text.strip() != '0')
                    or (not expected_empty and re.fullmatch(r'[1-9][0-9]*', powers[0].text.strip()) is None)):
                raise SemanticGateClosed('META initial formation slots do not match the requested setup')
        if role == 'main':
            heroes = [i for i in ui.images if i.path.startswith(root+'adapt/middle/HeroContainer/')
                      and i.path.endswith('/'+str(expected_vanguard_sprite)+'_root/mouseChild')
                      and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
            if not expected_vanguard_sprite or len(heroes) != 1:
                raise SemanticGateClosed('META existing vanguard changed before main setup')
        images = [i for i in ui.images if i.path == target.path and i.active_in_hierarchy
                  and i.active_and_enabled and not i.truncated]
        if (len(images) != 1 or images[0].sprite != 'add_icon'
                or not target.active_in_hierarchy or not target.active_and_enabled
                or not target.interactable or target.raycast_top is not None
                or target.point is None or target.bounds is None
                or not target.bounds.contains(target.point)
                or self._blocking_rules(state, semantic_id)):
            raise SemanticGateClosed('META empty vanguard slot is not actionable')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before META formation input')
        receipt = self._click_exact_image(state, images[0], semantic_id)
        self._retry_transition_read(self._enhancement_dock_records)
        return receipt

    def meta_precombat_fleet_ready(self) -> bool:
        """Require non-zero main and vanguard power on the shared META formation."""

        if not self.daily_precombat_visible():
            return False
        ui_state = self.read_ui_state()

        def exact_power(side: str) -> Optional[int]:
            suffix = f"PreCombatUI(Clone)/adapt/middle/gear_score/{side}/Text"
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(suffix)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
                and re.fullmatch(r"[0-9]+", text.text.strip()) is not None
            )
            return int(matches[0].text.strip()) if len(matches) == 1 else None

        main = exact_power("main")
        vanguard = exact_power("vanguard")
        return bool(main is not None and main > 0 and vanguard is not None and vanguard > 0)

    def click_meta_formation_ship(self, candidate, expected_sprite: str) -> ActionReceipt:
        """Select an immutable formation candidate without unrelated morale fields."""
        from .contracts import EnhancementDockCandidate
        if not isinstance(candidate, EnhancementDockCandidate) or not expected_sprite:
            raise TypeError('META formation candidate is invalid')
        current = self.enhancement_dock_candidates()
        matches = [c for c in current if (c.ship_id, c.ship_name, c.level) ==
                   (candidate.ship_id, candidate.ship_name, candidate.level)]
        if len(matches) != 1:
            raise SemanticGateClosed('META formation ship changed or became ambiguous')
        state, ui = self._enhancement_dock_records()
        target = matches[0].button
        controls = [b for b in state.buttons if b.path == target.path and b.name == target.name
                    and b.actionable and b.bounds == target.bounds]
        portraits = [i for i in ui.images if i.path == target.path+'/content/ship_icon'
                     and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        count_path = 'OverlayCamera/Overlay/UIMain/blur_panel/select_panel/bottom_info/bg_input/count'
        counts = [t for t in ui.texts if t.path == count_path and t.active_in_hierarchy
                  and t.active_and_enabled and not t.truncated]
        names = [t.text.strip() for t in ui.texts if t.path == target.path+'/content/info/name_mask/name'
                 and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        levels = [t.text.strip() for t in ui.texts if t.path == target.path+'/content/dockyard/lv/Text'
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if (len(controls) != 1 or len(portraits) != 1 or portraits[0].sprite != expected_sprite
                or names != [candidate.ship_name] or levels != [str(candidate.level)]
                or len(counts) != 1 or re.sub(r'<[^>]*>', '', counts[0].text).strip() != '0/1'):
            raise SemanticGateClosed('META formation ship or empty selection identity is incomplete')
        receipt = self._gems_equipment_click_button(state, controls[0], 'tactical/dock/ship', require_raycast_top=True)
        deadline = time.monotonic()+8.0
        while True:
            after = self.read_text_state()
            counts = [t for t in after.texts if t.path == count_path and t.active_in_hierarchy
                      and t.active_and_enabled and not t.truncated]
            if (after.generation > state.generation and len(counts) == 1
                    and re.sub(r'<[^>]*>', '', counts[0].text).strip() == '1/1'):
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META formation candidate did not reach one selected ship')
            self._sleep(.1)

    def meta_precombat_ship_visible(self, expected_sprite: str, role: str) -> bool:
        if role not in ('main', 'vanguard'):
            raise ValueError('META formation role is invalid')
        if not self.daily_precombat_visible():
            return False
        state = self.read_state()
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation+2:
            raise SemanticGateClosed('META mounted formation frames are incoherent')
        root = 'OverlayCamera/Overlay/UIMain/PreCombatUI(Clone)/adapt/middle/'
        powers = [t for t in ui.texts if t.path == root+'gear_score/'+role+'/Text'
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        portraits = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled
                     and not i.truncated and i.bounds is not None and (
                         (i.path.startswith(root+'HeroContainer/')
                          and i.path.endswith('/'+expected_sprite+'_root/mouseChild'))
                         or (i.path.startswith(root+'fleet/'+role+'/')
                             and i.path.endswith('/icon_bg/icon') and i.sprite == expected_sprite))]
        return (len(powers) == 1 and re.fullmatch(r'[1-9][0-9]*', powers[0].text.strip()) is not None
                and len(portraits) == 1)

    def confirm_meta_formation_ship(self, ship_id: int, expected_sprite: str, role: str) -> ActionReceipt:
        if role not in ('main', 'vanguard'):
            raise ValueError('META formation role is invalid')
        state, ui = self._enhancement_dock_records()
        prefix = 'UICamera/Canvas/UIMain/DockyardUI(Clone)/main/ship_container/ships/'
        root = prefix+str(ship_id)+'/content/'
        selected = [i for i in ui.images if i.path.startswith(prefix)
                    and i.path.endswith('/content/front/selected/text')
                    and i.active_in_hierarchy and i.active_and_enabled and not i.truncated
                    and i.sprite == 'status_select']
        portraits = [i for i in ui.images if i.path == root+'ship_icon'
                     and i.active_in_hierarchy and i.active_and_enabled and not i.truncated]
        counts = [t for t in ui.texts if t.path == 'OverlayCamera/Overlay/UIMain/blur_panel/select_panel/bottom_info/bg_input/count'
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        if (len(selected) != 1 or selected[0].path != root+'front/selected/text'
                or len(portraits) != 1 or portraits[0].sprite != expected_sprite
                or len(counts) != 1 or re.sub(r'<[^>]*>', '', counts[0].text).strip() != '1/1'):
            raise SemanticGateClosed('META selected formation ship is absent or ambiguous')
        receipt = self.click('tactical/dock/confirm')
        deadline = time.monotonic()+12.0
        while True:
            after = self.read_state()
            if after.generation > state.generation and self.meta_precombat_ship_visible(expected_sprite, role):
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed('META formation ship did not mount in the requested role')
            self._sleep(.1)

    def meta_simulation_prompt_visible(self) -> bool:
        """Recognize the optional Lv15 simulation prompt without accepting it."""

        state = self.read_state()
        ui_state = self.read_ui_state()
        prompts = tuple(
            text.text.strip()
            for text in ui_state.texts
            if text.path.endswith("Msgbox(Clone)/window/msg_panel/content")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
        )
        return bool(
            len(prompts) == 1
            and re.fullmatch(
                r"是否进入当前信标META的模拟战斗？\n战斗强度：Lv15\n"
                r"\*该战斗不消耗石油，不会获得任何奖励",
                prompts[0],
            )
            is not None
            and len(self._matches(state, "os/exit/confirm")) == 1
            and len(self._matches(state, "os/exit/cancel")) == 1
        )

    def _meta_help_texts(self) -> Tuple[int, Mapping[str, TextState]]:
        ui_state = self.read_ui_state()
        expected = {
            "confirm": (
                "WorldBossHelpUI(Clone)/confirm_btn/Text",
                "确定",
            ),
            "cancel": (
                "WorldBossHelpUI(Clone)/cancel_btn/Text",
                "取消",
            ),
            "world": (
                "WorldBossHelpUI(Clone)/window/sliders/content/world/Text",
                "世界",
            ),
            "guild": (
                "WorldBossHelpUI(Clone)/window/sliders/content/guild/Text",
                "大舰队",
            ),
            "friend": (
                "WorldBossHelpUI(Clone)/window/sliders/content/friend/Text",
                "好友",
            ),
        }
        result: Dict[str, TextState] = {}
        for key, (suffix, value) in expected.items():
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(suffix)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
                and text.text.strip() == value
            )
            if len(matches) != 1:
                raise SemanticGateClosed("META help popup identity is absent")
            result[key] = matches[0]
        return ui_state.generation, result

    def meta_help_visible(self) -> bool:
        try:
            self._meta_help_texts()
            return True
        except SemanticGateClosed:
            return False

    def click_meta_help_control(self, control: str) -> ActionReceipt:
        generation, controls = self._meta_help_texts()
        if control not in ("confirm", "cancel", "world", "guild", "friend"):
            raise ValueError("unknown META help control")
        target = controls[control]
        assert target.bounds is not None
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="meta/help/{0}".format(control),
            generation=generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_meta_simulation_cancel(self) -> ActionReceipt:
        if not self.meta_simulation_prompt_visible():
            raise SemanticGateClosed("META simulation prompt is absent")
        state = self.read_state()
        target = self._unique(state, "os/exit/cancel")
        if not (
            target.actionable
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
        ):
            raise SemanticGateClosed("META simulation cancel is not actionable")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="meta/simulation/cancel",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_meta_assist_sortie(self, confirm: bool) -> ActionReceipt:
        if not self.meta_assist_sortie_prompt_visible():
            raise SemanticGateClosed("META assist sortie prompt is absent")
        state = self.read_state()
        semantic_id = "os/exit/confirm" if confirm else "os/exit/cancel"
        target = self._unique(state, semantic_id)
        # This overlay's label Graphic is the top raycast target, so Unity
        # reports the owning Button itself as raycast_top=False.  The exact,
        # unique prompt and both exact choices above prove the modal identity;
        # retain every other Button actionability invariant here.
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top in (True, False)
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
        ):
            raise SemanticGateClosed("META assist sortie choice is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id=(
                "meta/assist/sortie/confirm" if confirm else "meta/assist/sortie/cancel"
            ),
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )
