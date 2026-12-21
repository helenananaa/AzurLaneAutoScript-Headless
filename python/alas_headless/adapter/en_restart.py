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

from ..oracle.errors import SemanticGateClosed
from ..oracle.transport import AdbObserverBridge
from ..semantic_oracle import OracleFingerprint, SemanticOracle

PACKAGE = "com.YoStarEN.AzurLane"
COMPONENT = PACKAGE + "/com.manjuu.azurlane.MainActivity"
ROOT = "UICamera/Canvas/UIMain/LoginUI2(Clone)"
SERVER_PATH = ROOT + "/adapt/current_server/server_name"
GUILD_CLOSE = "OverlayCamera/Overlay/UIMain/GuildMsgBoxUI(Clone)/frame/close"
BULLETIN_CLOSE = "OverlayCamera/Overlay/UIMain/NewBulletinBoardUI(Clone)/bg/close_btn"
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
                and servers[0].text.strip() == expected_server, "server mismatch or unreadable")
        require(len(buttons) == 5 and names == {"LoginUI2(Clone)", "repair_button",
                "opBtn", "current_server", "background"}, "unreviewed server controls")
        return "server"
    require(len(buttons) == 6 and names == {"LoginUI2(Clone)", "repair_button", "background",
            "yostar_logout", "yostar_trans", "airi_login"}
            and any(x.path == ROOT + "/background/press_to_login/press_to_login_bg"
                    and x.active_in_hierarchy for x in ui.images), "unreviewed SDK screen")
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
    verified_pid: Optional[int] = None
    active_command: Optional[str] = None
    verify_dock: bool = False
    verify_storage: bool = False
    capacity_recovery: bool = False
    pending_file_pin: Optional[tuple[str, int]] = None

    @classmethod
    def from_config(cls, profile, runtime, source, revision, budgets=None):
        from .en_daily import daily_scope
        daily = daily_scope(profile, source, budgets or {})
        emulator = source["Alas"]["Emulator"]
        enabled = [name for name, panel in source.items()
                   if isinstance(panel, dict) and panel.get("Scheduler", {}).get("Enable")]
        if (runtime.package != PACKAGE or runtime.component != COMPONENT
                or runtime.serial != profile["serial"] or runtime.config.project_instance != profile["instance"]
                or runtime.config.container_id != "alas-redroid-wsl-" + profile["instance"]
                or runtime.config.image_manifest_digest != profile["image"]
                or emulator["PackageName"] != PACKAGE or emulator["Serial"] != runtime.serial
                or emulator.get("AdbRestart") is not False or set(enabled) != daily | {"Restart"}
                or source["Alas"]["Optimization"]["WhenTaskQueueEmpty"] != "stay_there"
                or source["Restart"]["Scheduler"]["Command"] != "Restart"
                or profile["server"] != "Washington" or revision != profile["driver_revision"]
                or any(not re.fullmatch("[a-f0-9]{64}", profile["hashes"][k])
                       for k in ("apk", "il2cpp", "angle", "guest_egl", "bridge"))):
            raise ValueError("EN Restart configuration, device, server or task scope mismatch")
        return cls(runtime.serial, profile["server"], revision, profile["hashes"], daily_tasks=daily,
                   capacity_recovery=profile.get("capacity_recovery") == "full_only")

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
            elif command == "opsi_voucher":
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
        bridge = self.bridge
        require(bridge is not None and any(e["surface"] == "server" and
                e["pid"] == bridge.pid for e in self.events), "no verified server entry")
        log = bridge._run(("logcat", "-d", "--pid=" + str(bridge.pid), "-s", "ALAS_ARM:I"))
        renderer = "ANGLE (NULL, NULL, )"
        require("vendor=Google Inc. (NULL) renderer=" + renderer in log, "missing NULL renderer evidence")
        samples = []
        # ALAS can see the home hierarchy before a returning page releases
        # its raycast blockers. Only wait on a live, advancing projection.
        previous = None
        for _ in range(18):
            oracle, state, ui = bridge.frame()
            require(previous is None or state.generation > previous, "frozen home")
            previous = state.generation
            if not home_ready(oracle, state):
                samples.clear()
                time.sleep(0.2)
                continue
            samples.append(dict(generation=state.generation, age_ms=ui.snapshot["age_ms"],
                                buttons=len(state.buttons), images=len(ui.images)))
            if len(samples) == 3:
                break
        require(len(samples) == 3, "home is absent or blocked")
        self.verified_pid = bridge.pid
        return dict(pid=bridge.pid, server=self.server, renderer=renderer,
                    frames=samples, targets=list(MARKERS))


class EnBridge(AdbObserverBridge):
    _SOCKET_PREFIX = "localabstract:alas.g3.arm64."

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile

    def restart_game(self, component, **kwargs):
        self.profile.verified_pid = None
        require(component == COMPONENT and kwargs.get("required_primary_abi") == "arm64-v8a",
                "incorrect launch target")
        for key, want in (("angle_debug_package", "org.chromium.angle"),
                          ("angle_gl_driver_selection_pkgs", PACKAGE),
                          ("angle_gl_driver_selection_values", "angle"),
                          ("show_angle_in_use_dialog_box", "0")):
            require(self._run(("shell", "settings", "get", "global", key)) == want,
                    "ANGLE routing changed")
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
        previous = self.pid
        if previous is not None:
            require(self.package_pid() == previous and self.foreground_component() == COMPONENT,
                    "game identity changed before restart")
        super().restart_game(component, **kwargs)
        self.profile.events.append(dict(surface="launch", pid=self.pid, previous=previous))

    def request(self, line):
        if line not in ("GET /v1/state\n", "GET /v1/ui\n", "GET /v1/snapshot\n", "GET /v1/buttons\n"):
            # Only the native OS globe/map geometry readers may ask for these
            # read-only projections. TcpObserverTransport validates all arguments.
            from .en_opsi import COMMANDS
            from .task_lifecycle import current_semantic_task
            command = self.profile.active_command
            require(command in COMMANDS.values() and current_semantic_task() == command
                    and self.pid and self.profile.verified_pid == self.pid
                    and line.startswith(("GET /v1/globe-projection ", "GET /v1/globe-port-input ",
                                         "GET /v1/globe-map-drag ", "GET /v1/os-map-drag ")),
                    "unsupported observer operation")
        return super().request(line)

    def frame(self):
        """Pair the two independent read-only endpoints before admitting an input."""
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
                        and not parsed.skipped_count and not parsed.image_truncated
                        and not ui["text_truncated"] and not ui["toggle_truncated"]
                        and state.snapshot["snapshot_monotonic_ns"] == ui["snapshot_monotonic_ns"]
                        == state.buttons_snapshot["snapshot_monotonic_ns"]
                        and max(state.snapshot["age_ms"], state.buttons_snapshot["age_ms"], ui["age_ms"])
                        + (time.monotonic() - started) * 1000 < fp.max_age_ms,
                        "incomplete or expired projection")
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
        if self.profile.active_command:
            self._native_input()
            if self.profile.active_command == "dock_probe":
                self._check_dock_probe(x, y)
            elif self.profile.active_command == "storage_probe":
                self._check_storage_probe(x, y)
            return super().tap(x, y)
        oracle, state, ui = self.frame()
        dismissals = [(key, event, expected) for key, event, expected in LOGIN_DISMISSALS
                      if oracle._matches(state, key) and oracle.enabled(key)]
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
        target = oracle._unique(state, tag)
        require(target.actionable and (path is None or target.path == path) and not oracle._blocking_rules(state, tag)
                and (x, y) == (round(target.point.x), round(target.point.y)), "target changed")
        require(not any(e["pid"] == self.pid and e["surface"] == surface
                        for e in self.profile.events), "duplicate login input")
        require(self.package_pid() == self.pid and self.foreground_component() == COMPONENT,
                "identity changed before input")
        self.profile.events.append(dict(pid=self.pid, surface=surface, generation=state.generation))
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
        require(self.profile.active_command in ("daily", "commission", "guild", "tactical")
                or self.profile.active_command in COMMANDS.values(), "swipe outside supported task")
        return super().swipe(*args, **kwargs)
