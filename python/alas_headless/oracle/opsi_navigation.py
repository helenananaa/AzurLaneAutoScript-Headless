"""Opsi navigation for the typed ALAS boundary."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Optional, Tuple
from .contracts import (
    ActionReceipt,
    ImageState,
    OperationSirenDaemonTarget,
    OperationSirenGlobeSwipeReceipt,
    Point,
    UiState,
)
from .errors import SemanticGateClosed
from .opsi_zones import en_special_title


def _native_grid_projection_point(item):
    raw = item.raw.get("adb_point")
    if not isinstance(raw, Mapping):
        raise SemanticGateClosed("operation siren native grid projection is absent")
    values = (raw.get("x"), raw.get("y"))
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise SemanticGateClosed("operation siren native grid projection is malformed")
    point = Point(*values)
    if item.bounds is None or not item.bounds.contains(point):
        raise SemanticGateClosed("operation siren native grid projection is outside bounds")
    return point


@dataclass(frozen=True)
class MonthBossRoute:
    generation: int
    map_id: int
    fleet: int
    row: int
    column: int
    boss: Optional[Tuple[int, int]]
    switch: Optional[Tuple[int, int]]
    buoy: Optional[Tuple[int, int]]
    exit_portal: Optional[Tuple[int, int]] = None
    difficulty: str = "normal"


class OpsiNavigationOracle:
    """Opsi navigation operations sharing the oracle frame and input boundary."""

    def operation_siren_clear_port_transport(self) -> bool:
        """A normal port transport control alone is not evidence of a stuck fog layer."""
        if self.fingerprint.package != "com.bilibili.azurlane" or not self.enabled("os/port/enter"):
            return False
        state = self.read_state()
        ui = self.read_ui_state()
        if ui.generation != state.generation or ui.skipped_count or ui.image_truncated:
            return False
        transport = self._unique(state, "os/map/globe")
        icons = [v for v in ui.images if v.path == transport.path
                 and v.active_in_hierarchy and v.active_and_enabled]
        if (len(icons) != 1 or icons[0].sprite != "btn_trans" or icons[0].truncated
                or icons[0].color[3] != 1 or not icons[0].bounds):
            return False
        root = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/fogs/fog/"
        layers = [v for v in ui.images if v.path == root + "sairen_fog"
                  and v.active_in_hierarchy and v.active_and_enabled]
        return bool(layers) and all(not v.truncated and v.color[3] == 0 for v in layers)

    def operation_siren_radar_targets(
        self, target_kind: str
    ) -> Tuple[Tuple[int, int], ...]:
        """Read exact relative grid positions from the Operation Siren radar."""

        if target_kind not in {
            "port",
            "task",
            "guidepost",
            "question",
            "switch",
            "boss",
        }:
            raise SemanticGateClosed(
                "operation siren radar target kind is not reviewed"
            )
        if not self.operation_siren_local_map_visible():
            raise SemanticGateClosed("operation siren local-map identity is absent")
        state = self.read_ui_state()
        # Local maps routinely exceed the observer's bounded Image slice.
        # These radar targets are positive, exact hierarchy/sprite matches;
        # truncation may make an absent target unknowable, but it does not
        # invalidate a target that is present in the typed slice.
        radar_root = (
            "top/adapt/right_stage/compass_panel/ring/compass/range/"
        )
        path = radar_root + "mark"
        sprite_kind = (
            "guidepost" if target_kind in {"question", "switch"} else target_kind
        )
        join_event_ids = None
        if target_kind in {"question", "switch"}:
            # Original RadarGrid.predict_question() is a white ``?`` on the
            # radar, not a world-model classifier.  The observer groups those
            # white radar icons as sprite ``guidepost``.  The monthly-boss
            # compass can show two: the upper wormhole is the same entrance
            # normal uses, and the right buoy is not.  Join radar ids to the
            # world model ALAS actually walks onto.  Taban plates remain the
            # adjacent hard-room switch, not a second question class.
            # Identity join does not need clickable bounds; a truncated
            # wormhole still names the radar icon that is the entrance.
            if target_kind == "question":
                model_pattern = re.compile(
                    r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
                    r"cell_[0-9]+_[0-9]+/attachments/event_([0-9]+)/icon/model/"
                    r"chongdong02\(Clone\)$"
                )
                model_name = "chongdong02(Clone)"
                model_sprite = "chongdong42"
            else:
                model_pattern = re.compile(
                    r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
                    r"cell_[0-9]+_[0-9]+/attachments/event_([0-9]+)/icon/model/"
                    r"taban_jinzhi\(Clone\)/taban$"
                )
                model_name = "taban"
                model_sprite = "taban01"
            join_event_ids = {
                match.group(1)
                for item in state.images
                if (match := model_pattern.fullmatch(item.path)) is not None
                and item.name == model_name
                and item.sprite == model_sprite
                and item.active_in_hierarchy
                and item.active_and_enabled
            }
            # Inside the monthly-boss room there is no wormhole.  Original
            # ALAS still walks the remaining white ``?`` waypoints, so fall
            # back to every radar guidepost when no chongdong join exists.
            if target_kind == "question" and not join_event_ids:
                join_event_ids = None
        if target_kind in {"guidepost", "question", "switch", "task", "boss"}:
            event_pattern = re.compile(r"[0-9]+$")
            matches = tuple(
                item
                for item in state.images
                if (
                    (
                        item.path.endswith(radar_root + item.name)
                        and event_pattern.fullmatch(item.name)
                    )
                    or (target_kind == "task" and item.path.endswith(path))
                )
                and item.sprite == sprite_kind
                and (
                    join_event_ids is None
                    or item.name in join_event_ids
                )
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
        else:
            matches = tuple(
                item
                for item in state.images
                if item.name == "mark"
                and item.path.endswith(path)
                and item.sprite == target_kind
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
        targets = []
        for item in matches:
            assert item.bounds is not None
            center_x = (item.bounds.left + item.bounds.right) / 2.0
            center_y = (item.bounds.top + item.bounds.bottom) / 2.0
            raw_x = (center_x - 1140.0) / 11.7
            raw_y = (center_y - 226.0) / 11.7
            grid_x = int(round(raw_x))
            grid_y = int(round(raw_y))
            if (
                abs(raw_x - grid_x) > 0.35
                or abs(raw_y - grid_y) > 0.35
                or max(abs(grid_x), abs(grid_y)) > 7
            ):
                raise SemanticGateClosed(
                    "operation siren radar target is not grid-aligned"
                )
            targets.append((grid_x, grid_y))
        if len(set(targets)) != len(targets):
            raise SemanticGateClosed("operation siren radar targets are ambiguous")
        # Radar.select() iterates its x-major grid dictionary.  Preserve that
        # ordering because original task code deliberately addresses index 0
        # and index 1 for multi-waypoint rooms.
        return tuple(sorted(targets))

    def operation_siren_month_boss_route(self, difficulty="normal") -> MonthBossRoute:
        """Join Arbiter compass markers to map cells on the selected difficulty."""
        state = self.read_state()
        ui = self.read_ui_state()
        if (difficulty not in ("normal", "hard") or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot["text_truncated"] or not self.operation_siren_local_map_visible()
                or self.operation_siren_map_overlay_present() or self.award_info_page_visible()):
            raise SemanticGateClosed("selected Arbiter map is not fully visible")
        actual, room_id = self._arbiter_room(ui)
        model = self._operation_siren_selected_fleet_model(ui)
        if not model or (model.get("moving_known") is True and model.get("moving") is not False):
            raise SemanticGateClosed("Arbiter fleet position is not stable")
        applicable = (43000, 43001, 43002) if difficulty == "normal" else (43010, 43011, 43012)
        if (actual != difficulty or model["map_id"] not in applicable
                or (room_id is not None and room_id != model["map_id"])
                or (self.fingerprint.package == "com.YoStarEN.AzurLane" and model.get("moving_known") is not True)):
            raise SemanticGateClosed("Arbiter room title and native map do not match")
        row, column = model["row"], model["column"]
        radar = "OverlayCamera/Overlay/UIMain/top/adapt/right_stage/compass_panel/ring/compass/range/"
        cells = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
        root = re.compile(re.escape(cells) + r"cell_([0-9]+)_([0-9]+)/attachments/event_([0-9]+)/(.+)")
        live_enemy = re.compile(re.escape(cells) + r"cell_([0-9]+)_([0-9]+)/attachments/"
                                r"enemy_[0-9]+/live/char/shadow")
        active = [i for i in ui.images if i.active_and_enabled and i.active_in_hierarchy]
        markers = [i for i in active if i.path == radar + i.name and i.name.isdecimal()
                   and i.sprite in ("boss", "guidepost")]
        if (any(i.truncated or i.bounds is None for i in markers)
                or len({i.name for i in markers}) != len(markers)):
            raise SemanticGateClosed("Arbiter marker is ambiguous")
        actors = {}
        rings = {}
        live = []
        for image in active:
            mounted = live_enemy.fullmatch(image.path)
            if mounted:
                if image.truncated or image.sprite != "shadow" or image.bounds is None:
                    raise SemanticGateClosed("Arbiter live enemy is incomplete")
                live.append((int(mounted[2]) - column, int(mounted[1]) - row))
                continue
            match = root.fullmatch(image.path)
            if not match:
                continue
            y, x, event, role = match.groups()
            ring = re.fullmatch(r"icon/model/chuansong01\(Clone\)/Xyz/Ring(0[12])/01", role)
            if ring:
                if image.truncated or image.sprite != "chuansong" + ring[1]:
                    raise SemanticGateClosed("Arbiter exit ring is incomplete")
                rings.setdefault((event, int(x), int(y)), []).append(ring[1])
                continue
            kind = {
                ("icon/model/taban_jinzhi(Clone)/taban", "taban01"): "switch",
                ("icon/model/fubiao3(Clone)", "fubiao3"): "buoy",
                ("char/shadow", "shadow"): "boss",
            }.get((role, image.sprite))
            if kind is None:
                continue
            if image.truncated or event in actors:
                raise SemanticGateClosed("Arbiter event is ambiguous")
            actors[event] = (kind, (int(x) - column, int(y) - row))
        for (event, x, y), parts in rings.items():
            if sorted(parts) != ["01", "02"] or event in actors:
                raise SemanticGateClosed("Arbiter exit is ambiguous")
            actors[event] = ("exit", (x - column, y - row))
        targets = {}
        bosses = self.operation_siren_radar_targets("boss")
        questions = self.operation_siren_radar_targets("question")
        switches = self.operation_siren_radar_targets("switch")
        # After the first defeat Unity replaces the event shadow with a live
        # enemy. Its id belongs to a different namespace. Require one marker
        # and one live model at the exact cell relative to the selected fleet.
        if live and (len(live) != 1 or bosses != tuple(live) or any(v[0] == "boss" for v in actors.values())):
            raise SemanticGateClosed("Arbiter live enemy and compass disagree")
        for marker in markers:
            action = actors.get(marker.name)
            if action is None and marker.sprite == "boss" and live:
                action = ("boss", live[0])
            if action is None and marker.sprite == "boss" and len(bosses) == 1:
                # The model is culled outside the local viewport and can be
                # hidden under the defeated fleet. The compass still proves
                # presence. The battle input port must prove its own event.
                x, y = bosses[0]
                if (x, y) == (0, 0) or not (-4 <= x <= 3 and -2 <= y <= 2):
                    action = ("boss", (x, y))
            if action is None:
                raise SemanticGateClosed("Arbiter marker has no matching model")
            kind, offset = action
            if (kind in targets or (kind == "boss") != (marker.sprite == "boss")
                    or offset not in (bosses if kind == "boss" else questions)
                    or (kind == "switch" and switches != (offset,))):
                raise SemanticGateClosed("Arbiter radar and map cells disagree")
            targets[kind] = offset
        if len(bosses) + len(questions) != len(targets):
            raise SemanticGateClosed("Arbiter markers are incomplete")
        if "exit" in targets and ("switch" in targets or "boss" in targets):
            raise SemanticGateClosed("Arbiter exit conflicts with an active target")
        return MonthBossRoute(state.generation, model["map_id"], model["fleet_index"], row, column,
                              targets.get("boss"), targets.get("switch"), targets.get("buoy"),
                              targets.get("exit"), difficulty)

    def operation_siren_nearest_daemon_target(
        self,
    ) -> Optional[OperationSirenDaemonTarget]:
        """Select the nearest reviewed non-port radar object without pixels.

        Original ``Radar.nearest_object()`` considers enemies, resources,
        meowfficers, exclamation marks, questions, and archives.  Current
        semantic evidence has exact Unity sprite identities for enemies,
        resource boxes, exclamation marks, and questions. Any other direct
        radar-object sprite therefore closes the gate. Targets
        outside the direct radius require a reviewed actor, fleet and status
        panel. ALAS alone chooses the intermediate step.
        """

        if not self.operation_siren_local_map_visible():
            raise SemanticGateClosed("operation siren local-map identity is absent")
        state = self.read_ui_state()
        page = self.read_state()
        if (page.generation != state.generation or state.image_truncated or state.skipped_count
                or state.snapshot["text_truncated"]
                or any(rule.blocker_id != "operation-siren-map"
                       for rule in self._blocking_rules(page, "ui/absence-probe"))):
            raise SemanticGateClosed("operation siren daemon map is incomplete or obscured")
        radar_root = (
            "top/adapt/right_stage/compass_panel/ring/compass/range/"
        )
        event_name = re.compile(r"(?:mark|[0-9]+)$")
        reviewed = {
            "battle": "enemy",
            "boss": "enemy",
            "task": "event",
            "guidepost": "question",
            "exp": "resource",
        }
        objects = []
        ports = set()
        identities = {}
        for item in state.images:
            if not (
                item.path.endswith(radar_root + item.name)
                and event_name.fullmatch(item.name)
                and item.active_in_hierarchy
                and item.active_and_enabled
            ):
                continue
            if item.truncated or item.bounds is None:
                raise SemanticGateClosed("operation siren daemon radar object is incomplete")
            center_x = (item.bounds.left + item.bounds.right) / 2.0
            center_y = (item.bounds.top + item.bounds.bottom) / 2.0
            raw_x = (center_x - 1140.0) / 11.7
            raw_y = (center_y - 226.0) / 11.7
            grid_x = int(round(raw_x))
            grid_y = int(round(raw_y))
            if (
                abs(raw_x - grid_x) > 0.35
                or abs(raw_y - grid_y) > 0.35
                or max(abs(grid_x), abs(grid_y)) > 5
            ):
                raise SemanticGateClosed(
                    "operation siren daemon radar target is not grid-aligned"
                )
            position = (grid_x, grid_y)
            # Unity also lists objects clipped by the compass mask. ALAS
            # Radar.__init__ constructs only the disk of radius 5.15.
            if math.hypot(*position) > 5.15:
                continue
            # RadarGrid.predict() skips is_fleet before classifying pixels.
            # Unity can retain the consumed event's icon beneath the fleet;
            # it is not a zero-distance target for the original daemon.
            if position == (0, 0):
                continue
            if item.sprite == "port":
                ports.add(position)
                continue
            kind = reviewed.get(item.sprite)
            if kind is None:
                raise SemanticGateClosed(
                    "operation siren daemon radar target kind is not reviewed: "
                    + item.sprite
                )
            objects.append((position, kind))
            identities[position] = (item.path, item.sprite)

        # Mirror Radar.predict(): a white question directly beside a port is
        # the port glyph's edge, not an independent object.
        objects = [
            (position, kind)
            for position, kind in objects
            if not (
                kind == "question"
                and any(
                    abs(position[0] - port[0])
                    + abs(position[1] - port[1])
                    == 1
                    for port in ports
                )
            )
        ]
        positions = [position for position, _ in objects]
        if len(set(positions)) != len(positions):
            raise SemanticGateClosed(
                "operation siren daemon radar targets are ambiguous"
            )
        if not objects:
            return None

        distance = min(abs(x) + abs(y) for (x, y), _ in objects)
        nearest = [
            (position, kind)
            for position, kind in objects
            if abs(position[0]) + abs(position[1]) == distance
        ]
        if len(nearest) != 1:
            raise SemanticGateClosed(
                "operation siren nearest daemon target is ambiguous"
            )
        source_position, target_kind = nearest[0]
        model = self._operation_siren_selected_fleet_model(state)
        origin = None
        if model is not None:
            if model.get("moving_known") is True and model.get("moving") is not False:
                raise SemanticGateClosed("operation siren daemon fleet is moving")
            origin = (model["map_id"], model["fleet_index"], model["row"], model["column"])
        features = "OverlayCamera/Overlay/UIMain/top/adapt/top_stage/features/"
        rows = [item for items in (page.buttons, state.images, state.texts) for item in items
                if item.active_in_hierarchy and item.path.startswith(features)]
        if any(item.path.startswith((features + "fleet_field/fleet_buffs/",
                                     features + "status_field/move_limit")) for item in rows):
            raise SemanticGateClosed("operation siren daemon fleet has an unreviewed movement status")
        distant = math.hypot(*source_position) > 3.0
        actor = None
        if distant or (model and model["map_id"] == 1022 and target_kind == "enemy"):
            # On this reviewed regular CN map the selected fleet's command
            # skills and all three global adjustments are mounted together.
            # Their absence cannot prove that movement is unrestricted.
            if (not model or model["map_id"] != 1022 or model.get("damage_known") is not True
                    or model.get("damage_level") != 0 or self.fingerprint.package != "com.bilibili.azurlane"
                    or identities[source_position][1] != "battle"):
                raise SemanticGateClosed("operation siren daemon move requires typed EMP step state")
            self._daemon_regular_features(page, state, features)
            actor = self._daemon_enemy_actor(state, origin, source_position)
        return OperationSirenDaemonTarget(
            generation=state.generation,
            target_kind=target_kind,
            source_position=source_position,
            relative_position=source_position,
            pid=page.snapshot["pid"],
            radar_identity=identities[source_position],
            map_origin=origin,
            approach_range=3 if distant else 0,
            actor=actor,
        )

    @staticmethod
    def _daemon_regular_features(page, ui, root):
        """Require complete WSMapTop fleet and global controls on the reviewed safe map."""
        titles = [t for t in ui.texts if t.active_in_hierarchy and t.path.endswith("top_stage/title/name")]
        if (len(titles) != 1 or titles[0].truncated or not titles[0].active_and_enabled
                or titles[0].text != "NA海域西南B-安全海域"):
            raise SemanticGateClosed("operation siren daemon approach map is not identified")
        for items, suffix in ((page.buttons, ""), (ui.images, "/icon"), (ui.texts, "/floor")):
            matches = [item for item in items if item.active_in_hierarchy and item.path.startswith(root)]
            if any(not i.active_and_enabled or i.bounds is None or getattr(i, "truncated", False) for i in matches):
                raise SemanticGateClosed("operation siren daemon status controls are incomplete")
            paths = Counter(i.path[len(root):] for i in matches)
            if paths != Counter({"status_field/global_buffs/buff" + suffix: 1,
                                 "status_field/global_buffs/buff(Clone)" + suffix: 2,
                                 "fleet_field/cmd_skills/buff" + suffix: 1,
                                 "fleet_field/cmd_skills/buff(Clone)" + suffix: 1}):
                raise SemanticGateClosed("operation siren daemon status layout changed")
            if suffix == "/icon":
                global_icons = [i.sprite for i in matches if i.path.startswith(root + "status_field/")]
                if (any(not re.fullmatch(r"[0-9]+", i.sprite) for i in matches)
                        or sorted(global_icons) != ["4010", "4020", "4030"]):
                    raise SemanticGateClosed("operation siren daemon global effects changed")
            if suffix == "/floor":
                if any(not re.fullmatch(r"Lv\.[1-9][0-9]*" if i.path.startswith(root + "fleet_field/")
                                        else r"[0-9]+", i.text) for i in matches):
                    raise SemanticGateClosed("operation siren daemon status values are incomplete")

    @staticmethod
    def _daemon_enemy_actor(ui, origin, position):
        _, _, row, column = origin
        cell = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
        cell += f"cell_{row + position[1]}_{column + position[0]}/attachments/"
        actors = [i for i in ui.images if i.active_in_hierarchy and i.path.startswith(cell)
                  and re.fullmatch(r"enemy_[0-9]+/live/icon/pic", i.path[len(cell):])]
        if (len(actors) != 1 or actors[0].truncated or not actors[0].active_and_enabled
                or not actors[0].sprite or actors[0].bounds is None):
            raise SemanticGateClosed("operation siren daemon radar has no unique enemy on the indicated cell")
        return actors[0].path, actors[0].sprite

    def click_operation_siren_daemon_target(
        self, expected: OperationSirenDaemonTarget, *, step=None
    ) -> ActionReceipt:
        """Recheck one daemon target identity immediately before its click."""

        if not isinstance(expected, OperationSirenDaemonTarget):
            raise TypeError("operation siren daemon target is not typed")
        current = self.operation_siren_nearest_daemon_target()
        if (current is None or current.generation < expected.generation
                or current != replace(expected, generation=current.generation)):
            raise SemanticGateClosed(
                "operation siren daemon target changed before input"
            )
        expected_path = None
        if current.approach_range:
            if (not isinstance(step, tuple) or len(step) != 2 or any(type(n) is not int for n in step)
                    or tuple(sorted(map(abs, step))) not in ((0, 3), (2, 2))
                    or any(s * d < 0 for s, d in zip(step, current.source_position))
                    or math.hypot(*step) > current.approach_range
                    or math.dist(step, current.source_position) >= math.hypot(*current.source_position)
                    or not current.map_origin or not current.actor):
                raise SemanticGateClosed("operation siren daemon approach does not advance toward the selected enemy")
            _, _, row, column = current.map_origin
            grid = f"{row + step[1]}_{column + step[0]}"
            plane = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/"
            if any(i.active_in_hierarchy and i.path.startswith(plane + f"cells/cell_{grid}/attachments/")
                   for i in self.read_ui_state().images):
                raise SemanticGateClosed("operation siren daemon approach cell is occupied")
            expected_path = plane + f"quads/world_quad_{grid}/walk_quad"
        elif step is not None:
            raise SemanticGateClosed("operation siren daemon direct selection cannot change cells")
        elif current.actor and current.map_origin:
            _, _, row, column = current.map_origin
            dx, dy = current.source_position
            expected_path = ("LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/quads/"
                             f"world_quad_{row + dy}_{column + dx}/walk_quad")
        # Match native convert_radar_to_local(), including an off-center
        # camera. A missing fleet origin cannot authorize a camera fallback.
        return self.click_operation_siren_relative_grid(
            step or expected.relative_position, fleet_relative=True, expected_path=expected_path
        )

    def operation_siren_obscure_exit_passage_position(
        self,
    ) -> Optional[Tuple[int, int]]:
        """Return the exact absolute grid of an obscure-zone exit passage."""

        if not self.operation_siren_local_map_visible():
            raise SemanticGateClosed("operation siren local-map identity is absent")
        state = self.read_ui_state()
        titles = tuple(
            item
            for item in state.texts
            if item.path.endswith("top/adapt/top_stage/title/name")
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
            and item.text.endswith("-隐秘海域")
        )
        tips = tuple(
            item
            for item in state.texts
            if item.path.endswith("top/adapt/right_stage/tip_word/Text")
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
            and item.text == "从塞壬特殊通行装置离开隐秘海域"
        )
        portal_pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            r"cell_([0-9]+)_([0-9]+)/attachments/event_1000034/icon/model/"
            r"chuansong01\(Clone\)/Xyz/Ring01/01$"
        )
        portals = tuple(
            item
            for item in state.images
            if portal_pattern.fullmatch(item.path)
            and item.name == "01"
            and item.sprite == "chuansong01"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        # The title and exit hint are present throughout an uncleared obscure
        # zone. The passage model itself is the transition-ready marker.
        if not portals:
            return None
        evidence = (titles, tips, portals)
        if any(len(items) != 1 for items in evidence):
            raise SemanticGateClosed(
                "operation siren obscure exit passage is incomplete or ambiguous"
            )
        match = portal_pattern.fullmatch(portals[0].path)
        assert match is not None
        return (int(match.group(1)), int(match.group(2)))

    def operation_siren_post_search_loot_visible(self) -> bool:
        """Recognize the loot inventory that can cover a cleared special map."""

        state = self.read_state()
        ui_state = self.read_ui_state()
        back_suffix = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/title/"
            "back_button"
        )
        backs = tuple(
            button
            for button in state.buttons
            if button.name == "back_button"
            and button.path.endswith(back_suffix)
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.point is not None
            and button.bounds is not None
            and button.bounds.contains(button.point)
        )
        item_pattern = re.compile(
            r".*OverlayCamera/Overlay/UIMain/blur_panel/adapt/shop/frame/"
            r"scrollview/view/item_tpl(?:\(Clone\))?$"
        )
        items = tuple(
            button
            for button in state.buttons
            if item_pattern.fullmatch(button.path)
            and button.name in {"item_tpl", "item_tpl(Clone)"}
            and button.active_in_hierarchy
            and button.active_and_enabled
        )
        titles = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("top/adapt/top_stage/title/name")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        if len(backs) != 1 or not items or len(titles) != 1:
            return False
        if self.fingerprint.package == 'com.YoStarEN.AzurLane':
            return en_special_title(titles[0].text)
        return titles[0].text.endswith(("-隐秘海域", "-深渊海域", "-塞壬要塞海域"))

    def click_operation_siren_post_search_loot_back(self) -> ActionReceipt:
        """Dismiss the exact post-search loot inventory through its back button."""

        if not self.operation_siren_post_search_loot_visible():
            raise SemanticGateClosed(
                "operation siren post-search loot overlay is absent"
            )
        state = self.read_state()
        suffix = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/title/"
            "back_button"
        )
        matches = tuple(
            button
            for button in state.buttons
            if button.name == "back_button"
            and button.path.endswith(suffix)
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.point is not None
            and button.bounds is not None
            and button.bounds.contains(button.point)
        )
        if len(matches) != 1:
            raise SemanticGateClosed(
                "operation siren post-search loot back is ambiguous"
            )
        target = matches[0]
        assert target.point is not None and target.bounds is not None
        if target.raycast_top is False:
            raise SemanticGateClosed("operation siren post-search loot back is obscured")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed(
                "foreground changed before post-search loot dismissal"
            )
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="os/auto-search/loot/back",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def operation_siren_obscure_exit_camera_swipe(
        self,
    ) -> OperationSirenGlobeSwipeReceipt:
        """Move the proven obscure exit object toward the safe viewport."""

        if self._swipe is None:
            raise SemanticGateClosed("operation siren swipe backend is absent")
        if self.operation_siren_obscure_exit_passage_position() is None:
            raise SemanticGateClosed("operation siren obscure exit passage is absent")
        pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            r"cell_[0-9]+_[0-9]+/attachments/event_1000034/icon/model/"
            r"chuansong01\(Clone\)/Xyz/Ring01/01$"
        )

        def portal(state: UiState) -> ImageState:
            matches = tuple(
                item
                for item in state.images
                if pattern.fullmatch(item.path)
                and item.name == "01"
                and item.sprite == "chuansong01"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "operation siren obscure exit object is ambiguous"
                )
            return matches[0]

        state = self.read_ui_state()
        target = portal(state)
        bounds = target.bounds
        assert bounds is not None
        center = Point(
            (bounds.left + bounds.right) / 2.0,
            (bounds.top + bounds.bottom) / 2.0,
        )
        delta_x = max(-280, min(280, int(round(640.0 - center.x))))
        delta_y = max(-240, min(240, int(round(360.0 - center.y))))
        if abs(delta_x) < 24 and abs(delta_y) < 24:
            raise SemanticGateClosed(
                "operation siren obscure exit object is already in view"
            )
        # Keep the gesture origin away from the selected fleet chibi and leave
        # enough room in the requested direction for the bounded drag.
        start = (
            360 if delta_x >= 0 else 640,
            300 if delta_y >= 0 else 500,
        )
        end = (start[0] + delta_x, start[1] + delta_y)
        if not (
            160 <= end[0] <= 840
            and 140 <= end[1] <= 620
            and self._foreground_component() == self.fingerprint.component
        ):
            raise SemanticGateClosed(
                "operation siren obscure exit camera swipe is not safe"
            )
        before_distance = math.hypot(center.x - 640.0, center.y - 360.0)
        pre_generation = state.generation
        self._swipe(start[0], start[1], end[0], end[1], 450)
        post_generation = None
        last_center = center
        for _ in range(80):
            self._sleep(0.25)
            candidate = self.read_ui_state()
            moved = portal(candidate)
            moved_bounds = moved.bounds
            assert moved_bounds is not None
            moved_center = Point(
                (moved_bounds.left + moved_bounds.right) / 2.0,
                (moved_bounds.top + moved_bounds.bottom) / 2.0,
            )
            last_center = moved_center
            if (
                candidate.generation > pre_generation
                and math.hypot(
                    moved_center.x - 640.0, moved_center.y - 360.0
                )
                < before_distance - 20.0
            ):
                post_generation = candidate.generation
                break
        if post_generation is None:
            raise SemanticGateClosed(
                "operation siren obscure exit camera did not approach passage "
                f"({center.x:.1f},{center.y:.1f})->"
                f"({last_center.x:.1f},{last_center.y:.1f})"
            )
        return OperationSirenGlobeSwipeReceipt(
            semantic_id="os/map/obscure-exit/swipe",
            pre_generation=pre_generation,
            post_generation=post_generation,
            start=start,
            end=end,
            duration_ms=450,
        )

    def click_operation_siren_obscure_exit_passage(self) -> ActionReceipt:
        """Click the exact obscure exit object after it enters safe view."""

        if self.operation_siren_obscure_exit_passage_position() is None:
            raise SemanticGateClosed("operation siren obscure exit passage is absent")
        state = self.read_ui_state()
        pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            r"cell_[0-9]+_[0-9]+/attachments/event_1000034/icon/model/"
            r"chuansong01\(Clone\)/Xyz/Ring01/01$"
        )
        matches = tuple(
            item
            for item in state.images
            if pattern.fullmatch(item.path)
            and item.name == "01"
            and item.sprite == "chuansong01"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if len(matches) != 1:
            raise SemanticGateClosed(
                "operation siren obscure exit object is ambiguous"
            )
        bounds = matches[0].bounds
        assert bounds is not None
        point = Point(
            (bounds.left + bounds.right) / 2.0,
            (bounds.top + bounds.bottom) / 2.0,
        )
        if (
            not 80.0 <= point.x <= 960.0
            or not 100.0 <= point.y <= 620.0
            or self._foreground_component() != self.fingerprint.component
        ):
            raise SemanticGateClosed(
                "operation siren obscure exit object is outside safe view"
            )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="os/map/obscure-exit/passage",
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=matches[0].path,
        )

    def click_operation_siren_relative_grid(
        self,
        relative_position: Tuple[int, int],
        *,
        prefer_adjacent_event: bool = False,
        expected_path: Optional[str] = None,
        fleet_relative: bool = False,
        previous_question: Optional[ActionReceipt] = None,
    ) -> ActionReceipt:
        """Click a typed world grid in the caller's explicit reference frame."""

        if (
            not isinstance(relative_position, tuple)
            or len(relative_position) != 2
            or any(type(value) is not int for value in relative_position)
            or any(abs(value) > 4 for value in relative_position)
        ):
            raise SemanticGateClosed(
                "operation siren relative grid position is malformed"
            )
        if not self.operation_siren_local_map_visible():
            raise SemanticGateClosed("operation siren local-map identity is absent")
        state = self.read_ui_state()
        # As above, world-grid navigation relies only on positive exact paths.
        # The map Image slice can be truncated while the center and requested
        # grid are both fully represented.
        pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/quads/"
            r"world_quad_([0-9]+)_([0-9]+)/walk_quad$"
        )
        grids = []
        for item in state.images:
            match = pattern.fullmatch(item.path)
            if (
                match is None
                or item.name != "walk_quad"
                or item.sprite != "cell_white"
                or not item.active_in_hierarchy
                or not item.active_and_enabled
                or item.truncated
                or item.bounds is None
            ):
                continue
            grids.append((int(match.group(1)), int(match.group(2)), item))
        if fleet_relative:
            fleet = self._operation_siren_current_fleet_from_ui_state(state)
            fleet_path = f'/LevelGrid/DragLayer/plane/cells/fleet_{fleet}/shadow'
            fleet_anchors = [item for item in state.images
                if item.path.endswith(fleet_path) and item.name == 'shadow'
                and item.sprite == 'shadow' and item.active_in_hierarchy
                and item.active_and_enabled and not item.truncated
                and item.bounds is not None]
            if len(fleet_anchors) > 1:
                raise SemanticGateClosed('operation siren relative-grid fleet anchor is absent or ambiguous')
            if fleet_anchors:
                fleet_point = _native_grid_projection_point(fleet_anchors[0])
                centers = tuple((row, column, item) for row, column, item in grids
                    if item.bounds.contains(fleet_point)
                    and math.hypot(_native_grid_projection_point(item).x-fleet_point.x,
                                  _native_grid_projection_point(item).y-fleet_point.y) <= .05)
            else:
                model = self._operation_siren_selected_fleet_model(state)
                if model is None:
                    raise SemanticGateClosed('operation siren relative-grid fleet anchor is absent or ambiguous')
                if model.get('moving_known') is True and model.get('moving') is not False:
                    raise SemanticGateClosed('operation siren selected fleet model is moving')
                centers = tuple((row, column, item) for row, column, item in grids
                                if (row, column) == (model['row'], model['column']))
        else:
            centers = tuple(
                (row, column, item)
                for row, column, item in grids
                if item.bounds is not None
                and item.bounds.contains(Point(640.0, 360.0))
            )
        if not centers and not fleet_relative:
            occupied_center_pattern = re.compile(
                r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
                r"cell_([0-9]+)_([0-9]+)/attachments/event_[0-9]+/"
                r"icon/model/taban\(Clone\)/taban$"
            )
            centers = tuple(
                (int(match.group(1)), int(match.group(2)), item)
                for item in state.images
                if (match := occupied_center_pattern.fullmatch(item.path)) is not None
                and item.name == "taban"
                and item.sprite == "taban01"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
                and item.bounds.contains(Point(640.0, 360.0))
            )
        if len(centers) != 1:
            raise SemanticGateClosed(
                "operation siren camera center grid is absent or ambiguous"
            )
        center_row, center_column, _ = centers[0]
        target_row = center_row + relative_position[1]
        target_column = center_column + relative_position[0]
        targets = tuple(
            item
            for row, column, item in grids
            if row == target_row and column == target_column
        )
        click_bounds = None
        click_path = None
        if len(targets) == 1 and targets[0].bounds is not None:
            click_bounds = targets[0].bounds
            click_path = targets[0].path
        if prefer_adjacent_event and abs(relative_position[0]) + abs(relative_position[1]) <= 3:
            event_pattern = re.compile(
                r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
                rf"cell_{target_row}_{target_column}/attachments/event_[0-9]+/"
                r"(?:icon/model/(?:fubiao3|taban_jinzhi|chongdong02)\(Clone\)"
                r"(?:/taban)?|"
                r"char/shadow)$"
            )
            events = tuple(
                item
                for item in state.images
                if event_pattern.fullmatch(item.path)
                and (
                    (item.name == "fubiao3(Clone)" and item.sprite == "fubiao3")
                    or (
                        item.name == "chongdong02(Clone)"
                        and item.sprite == "chongdong42"
                    )
                    or (item.name == "taban" and item.sprite == "taban01")
                    or (item.name == "shadow" and item.sprite == "shadow")
                )
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(events) > 1:
                raise SemanticGateClosed(
                    "operation siren adjacent event target is ambiguous"
                )
            if len(events) == 1:
                assert events[0].bounds is not None
                click_bounds = events[0].bounds
                click_path = events[0].path
        if click_bounds is None or click_path is None:
            raise SemanticGateClosed(
                "operation siren relative target grid is absent or ambiguous"
            )
        if expected_path is not None and click_path != expected_path:
            raise SemanticGateClosed('operation siren camera target changed before input')
        if previous_question is not None and (
            not isinstance(previous_question, ActionReceipt)
            or not previous_question.semantic_id.startswith("os/map/grid/relative/")
            or state.generation <= previous_question.generation
            or click_path == previous_question.path
        ):
            raise SemanticGateClosed("Operation Siren question unchanged after walk")
        button_state = self.read_state()
        if (not state.generation <= button_state.generation <= state.generation + 2
                or self._blocking_rules(button_state, 'os/map/guidepost/relative')):
            raise SemanticGateClosed('operation siren relative grid is incoherent or covered')
        point = Point(
            (click_bounds.left + click_bounds.right) / 2.0,
            (click_bounds.top + click_bounds.bottom) / 2.0,
        )
        if (
            not click_bounds.contains(point)
            or not 80.0 <= point.x <= 960.0
            or not 100.0 <= point.y <= 620.0
            or self._foreground_component() != self.fingerprint.component
        ):
            raise SemanticGateClosed(
                "operation siren relative target click is not safe"
            )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id=(
                "os/map/grid/relative/"
                f"{relative_position[0]}/{relative_position[1]}"
            ),
            generation=state.generation,
            point=point,
            bounds=click_bounds,
            path=click_path,
        )

    def click_operation_siren_radar_guidepost(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        """Click an adjacent guidepost from exact radar and fleet anchors."""

        if (
            not isinstance(relative_position, tuple)
            or len(relative_position) != 2
            or any(type(value) is not int for value in relative_position)
            or relative_position not in {
                (0, 1), (-1, 0), (1, 0), (0, -1), (0, -2), (0, -3)
            }
        ):
            raise SemanticGateClosed(
                "operation siren guidepost position is malformed"
            )
        if relative_position not in self.operation_siren_radar_targets("guidepost"):
            raise SemanticGateClosed(
                "operation siren guidepost changed before input"
            )
        before = self.read_state()
        state = self.read_ui_state()
        if not before.generation <= state.generation <= before.generation + 2:
            raise SemanticGateClosed("operation siren guidepost frame is incoherent")
        fleet = self._operation_siren_current_fleet_from_ui_state(state)
        fleet_path = (
            f"/LevelGrid/DragLayer/plane/cells/fleet_{fleet}/shadow"
        )
        fleet_anchors = tuple(
            item
            for item in state.images
            if item.name == "shadow"
            and item.sprite == "shadow"
            and item.path.endswith(fleet_path)
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if len(fleet_anchors) != 1:
            raise SemanticGateClosed(
                "operation siren selected-fleet guidepost anchor is ambiguous"
            )
        native_point = _native_grid_projection_point

        # Unity's own grid projections join the selected fleet to one cell.
        # WSMapCell hides attachment models in fog; a positive radar target
        # still identifies the adjacent native walk cell used by ALAS.
        fleet_point = native_point(fleet_anchors[0])
        grid_pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/quads/"
            r"world_quad_([0-9]+)_([0-9]+)/walk_quad$"
        )
        grids = []
        for item in state.images:
            match = grid_pattern.fullmatch(item.path)
            if (match is not None and item.name == "walk_quad"
                    and item.sprite == "cell_white" and item.active_in_hierarchy
                    and item.active_and_enabled and not item.truncated
                    and item.bounds is not None):
                grids.append((int(match[1]), int(match[2]), item, native_point(item)))
        anchors = [(r, c) for r, c, _, p in grids
                   if math.hypot(p.x-fleet_point.x, p.y-fleet_point.y) <= 0.05]
        if len(anchors) != 1:
            raise SemanticGateClosed("operation siren guidepost fleet cell is absent or ambiguous")
        row = anchors[0][0] + relative_position[1]
        column = anchors[0][1] + relative_position[0]
        cells = [(item, p) for r, c, item, p in grids if (r, c) == (row, column)]
        if len(cells) != 1:
            raise SemanticGateClosed("operation siren guidepost target cell is absent or ambiguous")
        guidepost_pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            rf"cell_{row}_{column}/attachments/event_[0-9]+/char/shadow$"
        )
        candidates = [item for item in state.images
                      if guidepost_pattern.fullmatch(item.path)
                      and item.name == "shadow" and item.sprite == "shadow"
                      and item.active_in_hierarchy and item.active_and_enabled
                      and not item.truncated and item.bounds is not None]
        if len(candidates) > 1:
            raise SemanticGateClosed("operation siren adjacent guidepost is absent or ambiguous")
        target, point = (candidates[0], native_point(candidates[0])) if candidates else cells[0]
        assert target.bounds is not None
        if self._blocking_rules(self.read_state(), "os/map/guidepost/relative"):
            raise SemanticGateClosed("operation siren guidepost is obscured before input")
        if (
            not target.bounds.contains(point)
            or not 80.0 <= point.x <= 960.0
            or not 100.0 <= point.y <= 620.0
            or self._foreground_component() != self.fingerprint.component
        ):
            raise SemanticGateClosed(
                "operation siren adjacent guidepost click is not safe"
            )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id=(
                "os/map/guidepost/relative/"
                f"{relative_position[0]}/{relative_position[1]}"
            ),
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_operation_siren_radar_boss(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        """Click the exact boss shadow relative to the selected fleet anchor."""

        if (
            not isinstance(relative_position, tuple)
            or len(relative_position) != 2
            or any(type(value) is not int for value in relative_position)
            or max(abs(value) for value in relative_position) > 4
        ):
            raise SemanticGateClosed(
                "operation siren boss position is malformed"
            )
        if relative_position not in self.operation_siren_radar_targets("boss"):
            raise SemanticGateClosed(
                "operation siren boss target changed before input"
            )
        state = self.read_ui_state()
        fleet = self._operation_siren_current_fleet_from_ui_state(state)
        fleet_path = f"/LevelGrid/DragLayer/plane/cells/fleet_{fleet}/shadow"
        anchors = tuple(
            item
            for item in state.images
            if item.name == "shadow"
            and item.sprite == "shadow"
            and item.path.endswith(fleet_path)
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if len(anchors) > 1 or (not anchors and relative_position != (0, 0)):
            raise SemanticGateClosed(
                "operation siren selected-fleet boss anchor is ambiguous"
            )
        expected_x = None
        expected_y = None
        if anchors:
            fleet_bounds = anchors[0].bounds
            assert fleet_bounds is not None
            fleet_x = (fleet_bounds.left + fleet_bounds.right) / 2.0
            fleet_y = (fleet_bounds.top + fleet_bounds.bottom) / 2.0
            expected_x = fleet_x + relative_position[0] * 99.0
            expected_y = fleet_y + relative_position[1] * 70.0
        enemy_pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            r"cell_[0-9]+_[0-9]+/attachments/enemy_[0-9]+/live/char/shadow$"
        )
        event_pattern = re.compile(
            r"LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"
            r"cell_[0-9]+_[0-9]+/attachments/event_([0-9]+)/char/shadow$"
        )
        radar_root = "top/adapt/right_stage/compass_panel/ring/compass/range/"
        exact_boss_event_ids = {
            item.name
            for item in state.images
            if item.path.endswith(radar_root + item.name)
            and re.fullmatch(r"[0-9]+", item.name)
            and item.sprite == "boss"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        }
        candidates = []
        for item in state.images:
            event_match = event_pattern.fullmatch(item.path)
            exact_event = (
                event_match is not None
                and event_match.group(1) in exact_boss_event_ids
            )
            if (
                not (
                    enemy_pattern.fullmatch(item.path)
                    or exact_event
                )
                or item.name != "shadow"
                or item.sprite != "shadow"
                or not item.active_in_hierarchy
                or not item.active_and_enabled
                or item.truncated
                or item.bounds is None
            ):
                continue
            point = Point(
                (item.bounds.left + item.bounds.right) / 2.0,
                (item.bounds.top + item.bounds.bottom) / 2.0,
            )
            if exact_event or expected_x is None or (
                abs(point.x - expected_x) <= 24.0
                and abs(point.y - expected_y) <= 24.0
            ):
                candidates.append((item, point))
        if len(candidates) != 1:
            raise SemanticGateClosed(
                "operation siren exact boss shadow is absent or ambiguous"
            )
        target, point = candidates[0]
        assert target.bounds is not None
        if (
            not target.bounds.contains(point)
            or not 80.0 <= point.x <= 960.0
            or not 100.0 <= point.y <= 620.0
            or self._foreground_component() != self.fingerprint.component
        ):
            raise SemanticGateClosed(
                "operation siren exact boss click is not safe"
            )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id=(
                "os/map/boss/relative/"
                f"{relative_position[0]}/{relative_position[1]}"
            ),
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )
