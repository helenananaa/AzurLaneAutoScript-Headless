"""Opt-in translated EN observation and input boundary for native ALAS Restart.

ALAS owns the task, timing and login decisions. An explicit daily scope can
use the shared task ports only after the same process has reached EN home.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Optional

import alas_headless.angle_routes as angle_routes
from ..oracle.errors import SemanticGateClosed, SemanticInputBlocked, SemanticSnapshotStale
from ..oracle.opsi_file_selector import StrongholdPin
from ..oracle.transport import AdbObserverBridge
from ..semantic_oracle import OracleFingerprint, SemanticOracle

PACKAGE = "com.YoStarEN.AzurLane"
COMPONENT = PACKAGE + "/com.manjuu.azurlane.MainActivity"
ROOT = "UICamera/Canvas/UIMain/LoginUI2(Clone)"
SERVER_PATH = ROOT + "/adapt/current_server/server_name"
GUILD_CLOSE = "OverlayCamera/Overlay/UIMain/GuildMsgBoxUI(Clone)/frame/close"
BULLETIN_CLOSE = "OverlayCamera/Overlay/UIMain/NewBulletinBoardUI(Clone)/bg/close_btn"
ACTIVITY_ROOT = "UICamera/Canvas/UIMain/ActivityMainUI(Clone)/"
ACTIVITY_BACK = ACTIVITY_ROOT + "adapt/blur_panel/adapt/top/btnBack"
LOGIN_DISMISSALS = (
    ("overlay/bulletin/close", "bulletin_close", BULLETIN_CLOSE),
    ("login/return-info/back", "manuals_back", "OverlayCamera/Overlay/UIMain/ManualsUI(Clone)/top/left/back"),
    ("overlay/guild-message/close", "guild_close", GUILD_CLOSE),
    ("reward/award-info/close", "login_award_close", None),
    ("reward/award-info1/close", "login_award1_close", None),
)
MARKERS = ("main/battle", "main/formation", "main/dock")
current_profile: ContextVar[Optional["EnRestart"]] = ContextVar("en_restart", default=None)


@contextmanager
def restart_only_config(config_class, daily_tasks=frozenset()):
    """Preserve upstream overrides except automatic enabling of unrelated tasks."""
    original = config_class.config_override

    def limited(config, **kwargs):
        original(config, **kwargs)
        # The native argument schema also resets locked switches on read,
        # before override() runs. Limit both the loaded view and pending writes.
        for task, panel in config.data.items():
            if task != "Restart" and task not in daily_tasks and isinstance(panel, dict) and "Scheduler" in panel:
                panel["Scheduler"]["Enable"] = False
                config.modified.pop(task + ".Scheduler.Enable", None)

    config_class.config_override = limited
    try:
        yield
    finally:
        config_class.config_override = original


def require(ok, reason):
    if not ok:
        raise SemanticGateClosed("EN Restart: " + reason)


def home_ready(oracle, state):
    # LoginHandler must still get to its own guild-popup handler while the
    # home hierarchy is present underneath a blocking modal or loading layer.
    return (oracle.main_page_visible() and not oracle._blocking_rules(state, "main/battle")
            and all(oracle.enabled(k) for k in MARKERS))


def bulletin_button(oracle, state, ui):
    """Identify the unique EN announcement close button in a single projection."""
    tag = "overlay/bulletin/close"
    require(state.snapshot["package"] == PACKAGE and state.snapshot["pid"] == oracle.fingerprint.expected_pid
            and state.generation == ui.generation and not ui.image_truncated and not ui.skipped_count
            and ui.snapshot.get('text_truncated') is False and ui.snapshot.get('toggle_truncated') is False,
            "incomplete announcement")
    target = oracle._unique(state, tag)
    images = [image for image in ui.images if image.path == BULLETIN_CLOSE and image.active_in_hierarchy]
    require(target.path == BULLETIN_CLOSE and target.actionable and target.raw.get('instance_id') is not None
            and not oracle._blocking_rules(state, tag) and len(images) == 1
            and images[0].active_and_enabled and images[0].raycast_target and images[0].raycast_top is not False
            and not images[0].truncated and images[0].sprite == 'close' and images[0].bounds == target.bounds,
            "announcement is covered or incomplete")
    return target


def inherited_snack_lobby(pair):
    """Unstarted EN snack screen. Only a restart can reclaim it, never a play."""
    reader, state, ui = pair
    if (reader is None or ui is None or state.generation != ui.generation
            or state.snapshot.get('package') != PACKAGE or ui.snapshot.get('package') != PACKAGE
            or state.snapshot.get('pid') != ui.snapshot.get('pid')
            or ui.image_truncated or ui.skipped_count
            or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False
            or reader._blocking_rules(state, 'ui/absence-probe')):
        return None
    game = 'UICamera/Canvas/UIMain/GameRoomSnackUI(Clone)/'
    coins = 'UICamera/Canvas/UIMain/GameRoomCoinUI(Clone)/ad/window/'
    counter = [t for t in ui.texts if t.active_in_hierarchy and t.path == coins + 'text']
    if (len(counter) != 1 or counter[0].truncated or not counter[0].active_and_enabled
            or not counter[0].bounds or not re.fullmatch(r'0/(?:[1-9]|[1-3][0-9]|40)', counter[0].text.strip())):
        return None
    ids = []
    for path in (game + 'ForNotch/BackBtn', game + 'GameContent/StartBtn',
                 game + 'GameContent/RuleBtn', coins + 'add', coins + 'sub'):
        buttons = [b for b in state.buttons if b.active_in_hierarchy and b.path == path]
        if (len(buttons) != 1 or not buttons[0].active_and_enabled or not buttons[0].interactable
                or not buttons[0].bounds or buttons[0].raycast_top is False):
            return None
        ids.append(buttons[0].raw.get('instance_id'))
    if not all(type(i) is int and i for i in ids) or len(set(ids)) != len(ids):
        return None
    for suffix, sprite in (('ForNotch/BackBtn', 'top_backbtn'), ('GameContent/StartBtn/img', 'startGame'),
                           ('GameContent/RuleBtn/img', 'ruleGame')):
        images = [i for i in ui.images if i.active_in_hierarchy and i.path == game + suffix]
        if (len(images) != 1 or images[0].truncated or not images[0].active_and_enabled
                or images[0].sprite != sprite):
            return None
    return state.scene_handle, counter[0].text.strip(), tuple(ids)


def inherited_research_page(pair):
    """Match only the base list. Never inherit a card choice or payment."""
    reader, state, ui = pair
    if reader is None or ui is None or state.generation != ui.generation:
        return None
    pid = reader.fingerprint.expected_pid
    if (not pid or reader.fingerprint.package != PACKAGE
            or any(p.get('package') != PACKAGE or p.get('pid') != pid
                   for p in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or state.buttons_snapshot.get('truncated') is not False
            or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
            or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
            or ui.snapshot.get("toggle_truncated") is not False):
        return None
    base = 'UICamera/Canvas/UIMain/TechnologyUI(Clone)/'
    resources = 'OverlayCamera/Overlay/UIMain/ResPanel(Clone)/'
    if (any(b.active_in_hierarchy and (not b.path.startswith((base, resources))
             or b.path.startswith((base + 'main/base_page/selecte_panel/', base + 'main/queue_page/')))
            for b in state.buttons)
            or any(i.active_in_hierarchy and (i.truncated or
                   i.path.startswith('OverlayCamera/Overlay/') and not i.path.startswith(resources))
                   for i in ui.images)):
        return None
    if not reader.research_page_visible():
        return None
    controls = []
    for target in ('research/page/back', 'research/queue/enter'):
        matches = reader._matches(state, target)
        if (len(matches) != 1 or not matches[0].actionable or reader._blocking_rules(state, target)):
            return None
        controls.append(matches[0])
    cards = reader._research_projects_once()
    controls.extend(c.button for c in cards)
    ids = tuple(b.raw.get('instance_id') for b in controls)
    if len(ids) != 7 or len(set(ids)) != 7 or any(type(v) is not int or not v for v in ids):
        return None
    return (pid, state.scene_handle, ids, reader.research_queue_indicator_empty_slots(),
            tuple((p.slot, p.unity_index, p.code, p.series, p.status) for p in cards))


def inherited_main_chapter(pair):
    """A settled main chapter can be left for server verification, never played from this proof."""
    reader, state, ui = pair
    if (reader is None or ui is None or ui.generation != state.generation
            or state.snapshot.get('package') != PACKAGE or ui.snapshot.get('package') != PACKAGE
            or ui.snapshot.get('pid') != state.snapshot.get('pid') or ui.skipped_count or ui.image_truncated
            or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False):
        return None
    root = 'UICamera/Canvas/UIMain/LevelMainScene(Clone)/'
    try:
        back = reader._unique(state, 'campaign-menu/page/back')
        if (back.path != root + 'top/top_chapter/back_button' or not back.actionable
                or reader._blocking_rules(state, 'campaign-menu/page/back')
                or reader.exists('reward/campaign-total/exit')):
            return None
        page = reader.campaign_page_state()
        destination = reader.campaign_mode_switch_state()
    except SemanticGateClosed:
        return None
    switch = 'btn_elite' if destination == 'hard' else 'btn_normal'
    if (page.generation != state.generation or not any(item.button.actionable for item in page.stages)
            or not any(b.path == root + 'main/left_chapter/buttons/' + switch
                       and b.active_in_hierarchy and b.active_and_enabled for b in state.buttons)):
        return None
    # The mode switch names the destination. The stage IDs identify the
    # current mode. Event and archive selectors do not prove a main chapter.
    stages = []
    for item in page.stages:
        match = re.fullmatch(r'([1-9][0-9]*)-([1-9][0-9]*)', item.stage_code)
        if not match:
            return None
        chapter, stage = map(int, match.groups())
        if item.stage_id != chapter * 100 + stage + (10000 if destination == 'normal' else 0):
            return None
        stages.append((chapter, item.stage_id, item.title))
    if len({s[0] for s in stages}) != 1:
        return None
    return state.scene_handle, page.chapter_name, destination, tuple(stages)


def inherited_main_formation(pair, stage):
    """Identify a pre-sortie panel for re-login only. No selection is inherited."""
    reader, state, ui = pair
    if (reader is None or ui is None or not isinstance(stage, str)
            or not re.fullmatch(r'[1-9][0-9]*-[1-9][0-9]*', stage)
            or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
            or ui.snapshot.get('text_truncated') is not False
            or ui.snapshot.get('toggle_truncated') is not False
            or ui.snapshot.get('package') != PACKAGE or ui.snapshot.get('pid') != state.snapshot['pid']):
        return None
    try:
        selection = reader.campaign_fleet_selection_state(stage)
    except SemanticGateClosed:
        return None
    if (selection.hard_mode or selection.generation != state.generation
            or selection.stage_code != stage or not selection.sortie_button.actionable):
        return None
    return (state.scene_handle, stage, selection.title, selection.surface_fleets,
            selection.submarine_fleets, selection.mob_oil_cost, selection.boss_oil_cost,
            selection.submarine_oil_cost,
            tuple((r.row_key, r.selected_fleet, r.ship_levels) for r in selection.rows))


def inherited_home_bulletin(oracle, state, ui):
    """Allow native re-login only. Never click a popup inherited by a new worker."""
    bulletin_button(oracle, state, ui)
    prefix = BULLETIN_CLOSE.split('/bg/')[0] + '/'
    return (oracle.main_page_visible()
            and all(len(oracle._matches(state, tag)) == 1
                    and [r.blocker_id for r in oracle._blocking_rules(state, tag)] == ['bulletin']
                    for tag in MARKERS)
            and all(not button.actionable or button.path.startswith(prefix) for button in state.buttons))


def activity_page(state, ui):
    """Identify the active page inside the shared ActivityMainUI container."""
    prefix = ACTIVITY_ROOT + "adapt/pages/"
    pages = {item.path[len(prefix):].split("/", 1)[0]
             for group in (state.buttons, getattr(ui, "images", ()), getattr(ui, "texts", ()))
             for item in group if item.path.startswith(prefix) and item.active_in_hierarchy}
    require(len(pages) <= 1, "ambiguous activity pages")
    return next(iter(pages), "")


def sdk_ready(state, ui):
    """LoginUI2 can receive input before the SDK has mounted its prompt."""
    buttons = state.buttons
    return (state.generation == ui.generation and len(buttons) == 6
            and all(x.path == ROOT or x.path.startswith(ROOT + "/") for x in buttons)
            and {x.name for x in buttons} == {"LoginUI2(Clone)", "repair_button", "background",
                                              "yostar_logout", "yostar_trans", "airi_login"}
            and any(x.path == ROOT + "/background/press_to_login/press_to_login_bg"
                    and x.active_in_hierarchy for x in ui.images))


def login_surface(state, ui, expected_server):
    """Distinguish the SDK landing and the server entry sharing one button."""
    require(state.generation == ui.generation, "mixed login frames")
    buttons = state.buttons
    require(all(x.path == ROOT or x.path.startswith(ROOT + "/") for x in buttons),
            "unexpected overlay on login")
    names = {x.name for x in buttons}
    servers = [t for t in ui.texts if t.path == SERVER_PATH]
    if servers:
        require(len(servers) == 1 and not servers[0].truncated
                and servers[0].active_in_hierarchy and servers[0].active_and_enabled
                and servers[0].text.strip() and (servers[0].text.strip() == expected_server or expected_server == ""),
                "server mismatch or unreadable")
        require(len(buttons) == 5 and names == {"LoginUI2(Clone)", "repair_button",
                "opBtn", "current_server", "background"}, "unreviewed server controls")
        return "server"
    require(sdk_ready(state, ui), "unreviewed SDK screen")
    return "sdk"


@dataclass
class EnRestart:
    serial: str
    server: str
    revision: str
    hashes: dict
    events: list = field(default_factory=list)
    bridge: Optional["EnBridge"] = None
    daily_tasks: frozenset = frozenset()
    native_schedule: bool = False
    verified_pid: Optional[int] = None
    active_command: Optional[str] = None
    verify_dock: bool = False
    verify_storage: bool = False
    capacity_recovery: bool = False
    pending_file_pin: Optional[tuple[str, int] | StrongholdPin] = None

    @classmethod
    def from_config(cls, profile, runtime, source, revision, budgets=None, *, native_schedule=False):
        from .en_daily import daily_scope
        daily = frozenset() if native_schedule else daily_scope(profile, source, budgets or {})
        emulator = source["Alas"]["Emulator"]
        expected_server = "Washington"
        if native_schedule and "server_id" in profile:
            from pathlib import Path
            from ..instances.sources import server_choices, server_label
            root = Path(runtime.local_profile["alas_root"])
            choices = {row["id"]: server_label(row["label"]) for row in server_choices(root, "en")}
            server = emulator.get("ServerName")
            if server not in choices or profile["server_id"] != server:
                raise ValueError("EN server and ALAS configuration differ")
            expected_server = "" if server == "disabled" else choices[server]
        enabled = [name for name, panel in source.items()
                   if isinstance(panel, dict) and panel.get("Scheduler", {}).get("Enable")]
        if "mumu" in profile:
            from ..instances import library, mumu_angle
            machine = getattr(runtime, "local_profile", {}).get("machine", {})
            target = profile["mumu"]
            expected_hashes = dict(library.EN_HASHES, angle=mumu_angle.HOST_SHA, guest_egl=mumu_angle.GUEST_SHA,
                                   bridge=mumu_angle.BRIDGE_SHA, platform_egl=mumu_angle.PLATFORM_SHA)
            matches = (native_schedule and machine.get("kind") == "mumu" and bool(machine.get("created"))
                       and target == {"created": machine["created"], "index": machine.get("index")}
                       and profile["hashes"] == expected_hashes)
        else:
            matches = (getattr(runtime.config, "project_instance", None) == profile["instance"]
                       and runtime.config.container_id == getattr(runtime, "container_prefix", "alas-redroid-wsl-") + profile["instance"]
                       and runtime.config.image_manifest_digest == profile["image"])
        if (runtime.package != PACKAGE or runtime.component != COMPONENT
                or runtime.serial != profile["serial"] or not matches
                or emulator["PackageName"] != PACKAGE or emulator["Serial"] != runtime.serial
                or emulator.get("AdbRestart") is not False
                or (not native_schedule and set(enabled) != daily | {"Restart"})
                or (not native_schedule and source["Alas"]["Optimization"]["WhenTaskQueueEmpty"] != "stay_there")
                or source["Restart"]["Scheduler"]["Command"] != "Restart"
                or profile["server"] != expected_server or revision != profile["driver_revision"]
                or any(not re.fullmatch("[a-f0-9]{64}", profile["hashes"][k])
                       for k in ("apk", "il2cpp", "angle", "guest_egl", "bridge"))):
            raise ValueError("EN Restart configuration, device, server or task scope mismatch")
        return cls(runtime.serial, profile["server"], revision, profile["hashes"], daily_tasks=daily,
                   native_schedule=native_schedule,
                   capacity_recovery=not native_schedule and profile.get("capacity_recovery") == "full_only")

    @contextmanager
    def bind(self):
        token = current_profile.set(self)
        try:
            yield self
        finally:
            current_profile.reset(token)

    def session_arguments(self, serial, arguments):
        require(serial == self.serial and arguments["driver_revision"] == self.revision,
                "session identity mismatch")
        return dict(package=PACKAGE, component=COMPONENT, required_primary_abi="arm64-v8a",
                    bridge_factory=self.make_bridge)

    def make_bridge(self, serial, package, **kwargs):
        require(serial == self.serial and package == PACKAGE, "bridge identity mismatch")
        self.bridge = EnBridge(serial, package, profile=self, **kwargs)
        return self.bridge

    @contextmanager
    def daily_command(self, name, command, panel=None):
        from .en_daily import validate_daily_settings
        require(self.bridge is not None and self.verified_pid and self.verified_pid == self.bridge.pid
                and self.active_command is None, "daily requires verified EN login")
        if command == "dock_probe":
            require(self.verify_dock and name == "DockProbe", "dock probe not requested")
        elif command == "storage_probe":
            require(self.verify_storage and name == "StorageProbe", "storage probe not requested")
        elif command == "storage_capacity":
            require(self.capacity_recovery and name == "StorageCapacity", "storage recovery not requested")
        elif self.native_schedule:
            require(panel and panel.get("Scheduler", {}).get("Command") == name,
                    "native scheduler command changed")
        else:
            from .en_opsi import COMMANDS
            require(name in self.daily_tasks and command == COMMANDS.get(name, name.lower()), "daily scope mismatch")
            validate_daily_settings(name, panel)
        self.active_command = command
        try:
            if command == "commission":
                from module.commission.project import Commission
                from .en_daily import commission_names
                with commission_names(Commission):
                    yield
            elif command == "opsi_voucher" and not self.native_schedule:
                from module.os.operation_siren import OperationSiren
                from .en_opsi import voucher_without_loggers
                with voucher_without_loggers(OperationSiren):
                    yield
            else:
                yield
        finally:
            self.pending_file_pin = None
            self.active_command = None

    def verify_home(self):
        self.verified_pid = None
        bridge = self.bridge
        require(bridge is not None and any(e["surface"] == "server" and
                e["pid"] == bridge.pid for e in self.events), "no verified server entry")
        pid = bridge.pid
        log = bridge._run(("logcat", "-d", "--pid=" + str(pid), "-s", "ALAS_ARM:I"))
        renderer = "ANGLE (NULL, NULL, )"
        require("vendor=Google Inc. (NULL) renderer=" + renderer in log, "missing NULL renderer evidence")
        samples = []
        # ALAS can see the home hierarchy before a returning page releases
        # its raycast blockers. Only wait on a live, advancing projection.
        previous = previous_stamp = previous_ready = None
        repeated = 0
        expired = 0
        for attempt in range(18):
            if attempt:
                time.sleep(0.2)
            try:
                oracle, state, ui = bridge.frame()
            except SemanticSnapshotStale as exc:
                # Only discard read-only samples. Never repeat server selection
                # or carry a partial home proof across an expired observation.
                if exc.input_outcome_uncertain or expired >= 4:
                    raise
                require(bridge is self.bridge and bridge.pid == pid, "home process changed")
                samples.clear()
                expired += 1
                continue
            require(bridge is self.bridge and bridge.pid == pid, "home process changed")
            ready = home_ready(oracle, state)
            stamp = ui.snapshot.get("snapshot_monotonic_ns")
            if previous is not None and state.generation <= previous:
                # Two polls may read one published Unity generation. Count
                # it once only, with identical publication and home status.
                require(state.generation == previous and type(stamp) is int and stamp > 0
                        and stamp == previous_stamp and ready == previous_ready,
                        f"frozen home ({previous} -> {state.generation})")
                repeated += 1
                continue
            previous, previous_stamp, previous_ready = state.generation, stamp, ready
            if not ready:
                samples.clear()
                continue
            samples.append(dict(generation=state.generation, age_ms=ui.snapshot["age_ms"],
                                buttons=len(state.buttons), images=len(ui.images)))
            if len(samples) == 3:
                break
        require(len(samples) == 3, f"frozen home ({previous})" if repeated else "home is absent or blocked")
        self.verified_pid = pid
        return dict(pid=pid, server=self.server, renderer=renderer,
                    frames=samples, targets=list(MARKERS), repeated_samples=repeated, expired_samples=expired)


class EnBridge(AdbObserverBridge):
    _SOCKET_PREFIX = "localabstract:alas.g3.arm64."

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile

    def verify_environment(self):
        expected = {angle_routes.DRIVER: "org.chromium.angle", angle_routes.PACKAGES: PACKAGE,
                    angle_routes.VALUES: "angle", angle_routes.DIALOG: "0"}
        actual = {key: self._run(("shell", "settings", "get", "global", key)) for key in expected}
        require(angle_routes.matches(actual, expected), "ANGLE routing changed")
        app = self.package_fingerprint()
        hashes = self.profile.hashes
        require(app.primary_abi == "arm64-v8a" and app.base_apk_sha256 == hashes["apk"]
                and app.il2cpp_sha256 == hashes["il2cpp"], "unverified EN APK")
        driver = self._run(("shell", "pm", "path", "org.chromium.angle"))
        require(driver.startswith("package:"), "ANGLE package missing")
        for path, key in ((self._device_path(driver[8:], "ANGLE"), "angle"),
                          ("/system/lib64/arm64/libEGL.so", "guest_egl"),
                          ("/system/lib64/libnb.so", "bridge")):
            require(self._run(("shell", "sha256sum", path)).split()[0] == hashes[key],
                    key + " changed")
        if "platform_egl" in hashes:
            from ..instances.mumu_angle import PLATFORM
            require(self._run(("shell", "sha256sum", PLATFORM)).split()[0] == hashes["platform_egl"],
                    "MuMu platform EGL changed")

    def restart_game(self, component, **kwargs):
        self.profile.verified_pid = None
        require(component == COMPONENT and kwargs.get("required_primary_abi") == "arm64-v8a",
                "incorrect launch target")
        self.verify_environment()
        previous = self.pid
        if previous is not None:
            require(self.package_pid() == previous and self.foreground_component() == COMPONENT,
                    "game identity changed before restart")
        super().restart_game(component, **kwargs)
        self.profile.events.append(dict(surface="launch", pid=self.pid, previous=previous))

    def request(self, line):
        if line.startswith("GET /v1/storage-scrollbar-input "):
            # The shared native material/equipment reader queries Unity's
            # pointer receiver before planning a drag. This GET sends no
            # input. The actual drag still needs its own proof and preflight.
            point = re.fullmatch(r"GET /v1/storage-scrollbar-input ([0-9]{1,4}\.[0-9]{3}) ([0-9]{1,4}\.[0-9]{3})\n", line)
            require(self.profile.native_schedule and point
                    and float(point[1]) < OracleFingerprint.width
                    and float(point[2]) < OracleFingerprint.height,
                    "invalid native storage scrollbar observation")
            self._native_input()
            return super().request(line)
        if line not in ("GET /v1/state\n", "GET /v1/ui\n", "GET /v1/snapshot\n", "GET /v1/buttons\n"):
            # Only the native OS globe/map geometry readers may ask for these
            # read-only projections. TcpObserverTransport validates all arguments.
            from .en_opsi import COMMANDS
            from .task_lifecycle import current_semantic_task
            command = self.profile.active_command
            require((command in COMMANDS.values() or (self.profile.native_schedule and command and command.startswith("opsi_")))
                    and current_semantic_task() == command
                    and self.pid and self.profile.verified_pid == self.pid
                    and line.startswith(("GET /v1/globe-projection ", "GET /v1/globe-port-input ",
                                         "GET /v1/globe-map-drag ", "GET /v1/os-map-drag ")),
                    "unsupported observer operation")
        return super().request(line)

    def startup_frame(self):
        """Recognize an inherited map or command for native restart only, never for input."""
        return self._paired_frame(startup=True)

    def frame(self):
        """Pair the two independent read-only endpoints before admitting an input."""
        return self._paired_frame(startup=False)

    def _paired_frame(self, *, startup):
        require(self.pid and self.package_pid() == self.pid, "process changed")
        with ThreadPoolExecutor(max_workers=1) as pool:
            for _ in range(8):
                started = time.monotonic()
                # Do not let two simultaneous reads each recreate a missing forward.
                transport = self.transport
                require(transport is not None, "observer unavailable")
                future = pool.submit(transport.request, "GET /v1/state\n")
                ui = transport.request("GET /v1/ui\n")
                raw = future.result()
                if raw.get("snapshot", {}).get("generation") != ui.get("generation"):
                    continue
                pair = {"GET /v1/state\n": raw, "GET /v1/ui\n": ui}
                fp = OracleFingerprint(PACKAGE, COMPONENT, self.profile.revision,
                                       expected_pid=self.pid, max_age_ms=1200)
                oracle = SemanticOracle(pair.__getitem__, self.foreground_component, None, fp)
                state = oracle.read_state()
                parsed = oracle.read_ui_state(check_foreground=False)
                require(state.snapshot["abi"] == "arm64-v8a" and ui["error_count"] == 0
                        and state.snapshot["uid"] == state.buttons_snapshot["uid"] == ui["uid"]
                        and not parsed.skipped_count
                        and not ui["text_truncated"] and not ui["toggle_truncated"]
                        and state.snapshot["snapshot_monotonic_ns"] == ui["snapshot_monotonic_ns"]
                        == state.buttons_snapshot["snapshot_monotonic_ns"],
                        "incomplete or inconsistent projection")
                if parsed.image_truncated:
                    require(startup and any('/WorldResPanel(Clone)/' in b.path and b.active_in_hierarchy
                                            for b in state.buttons), "incomplete image projection")
                    from ..oracle.opsi_order import en_order_prompt, inherited_idle_map
                    if any('/SVOrderPanel(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons):
                        en_order_prompt(oracle, state, parsed, inherited=True)
                    else:
                        inherited_idle_map(oracle, state, parsed)
                age = (max(state.snapshot["age_ms"], state.buttons_snapshot["age_ms"], ui["age_ms"])
                       + (time.monotonic() - started) * 1000)
                if age >= fp.max_age_ms:
                    raise SemanticSnapshotStale(int(age), fp.max_age_ms)
                return oracle, state, parsed
        raise SemanticGateClosed("EN Restart: no same-generation observation")

    def _native_input(self):
        # Targets, raycasts, frame leases and resource grants are owned by
        # the same SemanticOracle/session that validates the CN task.
        from .task_lifecycle import current_semantic_task
        require(self.profile.active_command and current_semantic_task() == self.profile.active_command
                and self.profile.verified_pid == self.pid and self.pid
                and self.package_pid() == self.pid and self.foreground_component() == COMPONENT,
                "daily task or process changed")

    def tap(self, x, y):
        from .en_signin import admission
        ship = admission(self, x, y)
        if ship is not None:
            require(self.package_pid() == self.pid and self.foreground_component() == COMPONENT,
                    'identity changed before monthly acquisition')
            self.profile.events.append(dict(pid=self.pid, surface='monthly_ship', generation=ship))
            return super().tap(x, y)
        if self.profile.active_command:
            self._native_input()
            if self.profile.active_command == "dock_probe":
                self._check_dock_probe(x, y)
            elif self.profile.active_command == "storage_probe":
                self._check_storage_probe(x, y)
            return super().tap(x, y)
        oracle, state, ui = self.frame()
        # A late acquisition belongs to ALAS' GET_SHIP handler. An earlier
        # activity Back must not become a login tap or close the new layer.
        if any('/NewShipUI(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons):
            raise SemanticInputBlocked('event-list/page/back', state.generation, ('new-ship',))
        dismissals = [(key, event, expected) for key, event, expected in LOGIN_DISMISSALS
                      if oracle._matches(state, key) and oracle.enabled(key)]
        # ALAS GOTO_MAIN after the sign-in award. The underlying event page
        # can already exist while the award is still covering its controls.
        if (not dismissals and state.buttons
                and all(button.path.startswith(ACTIVITY_ROOT) for button in state.buttons)
                and oracle.enabled("event-list/page/back")):
            dismissals.append(("event-list/page/back", "activity_back", ACTIVITY_BACK))
        if dismissals:
            require(len(dismissals) == 1, "ambiguous login modal")
            require(any(e["pid"] == self.pid and e["surface"] == "server"
                        for e in self.profile.events), "modal before server entry")
            tag, surface, path = dismissals[0]
            if surface == "guild_close":
                require(oracle.main_page_visible(), "guild overlay outside home")
        else:
            tag, path = "login/enter", ROOT
            surface = login_surface(state, ui, self.profile.server)
            if surface == "server" and not self.profile.server:
                # “Use the current server” pins the unique displayed choice for this session.
                self.profile.server = next(t.text.strip() for t in ui.texts if t.path == SERVER_PATH)
        target = oracle._unique(state, tag)
        # Use the same event-page actionability check as the shared ALAS
        # oracle, including bounds, hit-test rejection and blockers.
        actionable = oracle.enabled(tag) if surface == "activity_back" else target.actionable
        require(actionable and (path is None or target.path == path) and not oracle._blocking_rules(state, tag)
                and (x, y) == (round(target.point.x), round(target.point.y)), "target changed")
        previous = [e for e in self.profile.events if e["pid"] == self.pid and e["surface"] == surface]
        event = dict(pid=self.pid, surface=surface, generation=state.generation)
        if surface == "activity_back":
            page = activity_page(state, ui)
            event["page"] = page
            if previous:
                # The monthly sign-in and an event can appear successively
                # at reset. A new frame alone is not a change of page.
                require(page and all(e.get("page") and e["page"] != page
                                     and e["generation"] < state.generation for e in previous),
                        "duplicate login input")
        else:
            require(not previous, "duplicate login input")
        require(self.package_pid() == self.pid and self.foreground_component() == COMPONENT,
                "identity changed before input")
        self.profile.events.append(event)
        super().tap(x, y)

    def _check_storage_probe(self, x, y):
        from .en_capacity import INSPECTION
        oracle, state, _ = self.frame()
        seen = [e for e in self.profile.events if e["pid"] == self.pid
                and e["surface"] in ("main/storage", "storage/tab/weapon", "storage/page/back", *INSPECTION)]
        if not seen:
            tag = "main/storage"
            require(home_ready(oracle, state), "storage probe requires home")
            target = oracle._unique(state, tag)
        else:
            require(state.generation > seen[-1]["generation"], "stale EN storage transition")
            checked = [e["surface"] for e in seen if e["surface"] in INSPECTION]
            if len(checked) < len(INSPECTION):
                tag = INSPECTION[len(checked)]
                mode = oracle.storage_equipment_mode()
                if mode and tag in mode[2]:
                    target = mode[2][tag]
                    require(target.actionable and (x, y) == (round(target.point.x), round(target.point.y)),
                            "unverified EN inspection control")
                    self.profile.events.append(dict(pid=self.pid, surface=tag, generation=state.generation))
                    return
            _, tabs = oracle._storage_page_snapshot()
            require(tabs and seen[-1]["surface"] != "storage/page/back"
                    and state.generation > seen[-1]["generation"], "unexpected EN storage page")
            if not tabs["weapon"].checked:
                require(len(seen) == 1, "duplicate equipment tab input")
                tag, target = "storage/tab/weapon", tabs["weapon"]
            else:
                tag = "storage/page/back"
                buttons = [b for b in state.buttons
                           if b.path == "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back_btn"]
                require(len(buttons) == 1, "ambiguous EN storage exit")
                target = buttons[0]
        require(target.actionable and not oracle._blocking_rules(state, tag)
                and (x, y) == (round(target.point.x), round(target.point.y)), "storage probe target changed")
        self.profile.events.append(dict(pid=self.pid, surface=tag, generation=state.generation))

    def _check_dock_probe(self, x, y):
        """Only page links and an optional open/cancel pair for the filter."""
        oracle, state, _ = self.frame()
        seen = [e for e in self.profile.events if e["pid"] == self.pid
                and e["surface"] in ("main/dock", "dock/page/back", "enhancement/dock/filter/open",
                                    "gems-farming/dock/filter/cancel")]
        if not seen:
            tag = "main/dock"
            require(home_ready(oracle, state), "dock probe requires home")
            target = oracle._unique(state, tag)
        elif self.profile.verify_storage and len(seen) in (1, 2):
            from .en_capacity import filter_control
            _, image, tag = filter_control(oracle, cancel=len(seen) == 2)
            box = image.bounds
            require(state.generation > seen[-1]["generation"] and (x, y) == (
                round((box.left + box.right) / 2), round((box.top + box.bottom) / 2)),
                "dock filter changed")
            self.profile.events.append(dict(pid=self.pid, surface=tag, generation=state.generation))
            return
        else:
            tag = "dock/page/back"
            require(len(seen) == (3 if self.profile.verify_storage else 1) and state.generation > seen[-1]["generation"]
                    and oracle.enhancement_dock_visible(), "unexpected dock transition")
            buttons = [b for b in state.buttons
                       if b.path == "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back"]
            require(len(buttons) == 1, "ambiguous dock exit")
            target = buttons[0]
        require(target.actionable and not oracle._blocking_rules(state, tag)
                and (x, y) == (round(target.point.x), round(target.point.y)), "dock target changed")
        self.profile.events.append(dict(pid=self.pid, surface=tag, generation=state.generation))

    def swipe(self, *args, **kwargs):
        self._native_input()
        from .en_opsi import COMMANDS
        require(self.profile.native_schedule or self.profile.active_command in ("daily", "commission", "guild", "tactical")
                or self.profile.active_command in COMMANDS.values(), "swipe outside supported task")
        return super().swipe(*args, **kwargs)
