"""Independent managed ALAS channels with one selected editor per desktop."""
from __future__ import annotations

import os
import re
import secrets
import subprocess
import threading
import time
from pathlib import Path
from dataclasses import replace

from ..config_sync import endpoint_lock, profile_lock
from ..console import control
from ..console.files import Bundle, ConsoleError, check, local_path, read_json
from ..console.hub import Channel, ConsoleHub
from ..console.service import IDLE, READ_ERRORS, ROOT, ManagedInstance, diagnostic
from . import device, emulators, host, install, profiles, sources, templates, operations, packages
from .library import Library, client_id
from .diagnostics import Diagnostics
from .sources import Sources

VERSION = "alas-headless.profiles/v1"
DEVICE_ACTIONS = {"check", "benchmark", "initialize", "startDevice", "stopDevice", "launch", "login", "enterGame"}
ACTIVE_ACTIONS = {"bind", "template", "edit", "import", "create", "switch", "deleteProfile"} | DEVICE_ACTIONS
RUNNING = {"starting", "running", "stopping"}


def released(report):
    return report.state in IDLE or (report.state == "failed" and report.cleanup is True)


def _start_check(bundle):
    manifest = read_json(bundle.directory / "manifest.json", "运行包")[0]
    check(not manifest.get("create_project"), "请先在实例管理中启动模拟器。")
    if manifest.get("schema") == templates.SCHEMA:
        check(bundle.backend != "unbound", "请在 ALAS 设置中选择模拟器。")
        check(bundle.package != sources.EN or manifest.get("scheduler_en_restart_profile"),
              "美服请使用已适配的 MuMu Android 15 或 ARM64 转译版 Redroid。")
        identity = manifest.get("observer") or {}
        check(re.fullmatch("[0-9a-f]{40}", identity.get("revision") or "")
              and re.fullmatch("[0-9a-f]{64}", identity.get("sha256") or ""),
              "请在实例管理中启用无渲染组件。")
    if manifest.get("schema") in ("alas-headless.local-profile/v1", templates.SCHEMA):
        check(Path(manifest["python"]).is_file(), "ALAS Python 环境不可用，请检查运行环境。")


def _notification(bundle, value):
    """Parse via the same validator as the native runtime, with no secret in argv or output."""
    manifest = read_json(bundle.directory / "manifest.json", "运行包")[0]
    worker = ("import sys; from alas_headless.alas_onepush_config_contract import validate_alas_onepush_config; "
              "validate_alas_onepush_config(sys.stdin.buffer.read().decode('utf-8'))")
    check(subprocess.run([manifest["python"], "-B", "-c", worker],
                         env=dict(os.environ, PYTHONPATH=str(ROOT / "python"), PYTHONUTF8="1"),
                         cwd=ROOT, input=value.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0,
          "OnePush 配置无效，请检查 YAML 和 provider。")


class Workspace:
    def __init__(self, home, seed=None, *, repo=ROOT, fallback=False, desktop=None):
        self.desktop = desktop
        self.home = Path(home).resolve()
        self.diagnostics = Diagnostics(self)
        self.repo = repo
        self.file = self.home / "profiles.json"
        self.hub = ConsoleHub([])
        self.channels = {}
        self.hub.mode = "control"
        self.lock = threading.RLock()
        self.revision = secrets.token_urlsafe(18)
        self.stop_login = threading.Event()
        self.login_windows = {}
        self.updating = False
        self.handoff = None
        self.job = None
        self.devices = []
        self.host = None
        self.report = None
        self.imported = None
        self.import_id = ""
        self.import_name = ""
        self.entries = {}
        self.active = ""
        self.choices = {}
        self.version = None
        self.problem = ""
        self.hidden_default = ""
        if self.file.exists():
            doc, self.version = read_json(self.file, "本机实例列表")
            self.hidden_default = doc.get("hiddenDefault", "")
            check(doc.get("schema") == VERSION, "本机实例列表版本不兼容。")
            self.choices = doc["choices"]
            for key, item in doc["profiles"].items():
                check(re.fullmatch("[a-f0-9]{16}", key), "实例标识无效。")
                self.entries[key] = (profiles.label(item["name"]), local_path(item["directory"], "实例路径").resolve())
            self.active = doc["active"]
            check(not self.active or self.active in self.entries, "未找到上次使用的实例。")
        if seed and not (fallback and self.hidden_default == str(seed.directory)):
            key = self._find(seed.directory)
            if not key and seed.directory.is_dir():
                key = secrets.token_hex(8)
                self.entries[key] = (seed.label, seed.directory)
            if key and (not self.active or not fallback):
                self.active = key
        self.library = Library(self.home)
        self.remote_hosts = None
        self.seed_directory = seed.directory if seed else None
        for name, directory in self.entries.values():
            try:
                self.library.legacy(directory, name)
            except READ_ERRORS:
                continue  # A moved legacy bundle must not hide the device manager.
        self._bind()
        self.assets = {}
        self._asset_views = {}
        self.panel_cache = {}
        self._refresh()

    def _find(self, directory):
        return next((k for k, (_, path) in self.entries.items() if path == directory), "")

    def _bind(self):
        previous = self.hub.channels[0] if self.hub.channels else None
        old_label = previous.instance.label if previous else None
        channels = {}
        for key, (label, path) in self.entries.items():
            channel = self.channels.get(key)
            if not channel or channel.instance.directory != path:
                instance = ManagedInstance(label, path, control_enabled=True, repo=self.repo)
                instance.start_check = self._start_check
                instance.resume_guard = self._resume_worker
                channel = Channel(instance, 0)
            channel.instance.label = label
            channels[key] = channel
        self.channels = channels
        if previous and channels.get(self.active) is previous and previous.instance.label == old_label:
            return
        self.report = None
        if self.active:
            channel = channels[self.active]
            channel.refocus()
            self.hub.channels = [channel]
        else:
            self.hub.channels = []

    def _resume_worker(self, instance, watch, proof, restarts):
        # Use the same lock order as a manual launch, even on a background tab.
        with self.lock:
            check(not self.updating and not self.handing_off() and not (self.job and self.job["busy"])
                  and any(channel.instance is instance for channel in self.channels.values()),
                  "当前模板不可自动接续")
            instance._resume(watch, proof, restarts)

    def _activities(self, view=None):
        for key, channel in self.channels.items():
            if view and key == self.active:
                yield key, view.bundle, view.report
            else:
                yield key, *channel.instance.activity()

    def profile_states(self, view=None):
        return {key: {"status": report.state, "currentTask": report.current_task}
                for key, _, report in self._activities(view)}

    def device_idle(self, serial, *, starting=None):
        if serial == "auto":
            return
        for key, channel in self.channels.items():
            if starting and channel.instance.directory == starting.directory:
                continue
            bundle, report = channel.instance.activity()
            if not bundle or released(report):
                continue
            conflict = bundle.serial == serial or (starting and (
                bundle.config_path == starting.config_path or bundle.session_path == starting.session_path))
            check(not conflict, f"模板「{channel.instance.label}」正在使用该设备或配置，请先停止该模板。")

    def _start_check(self, bundle):
        _start_check(bundle)
        self.device_idle(bundle.serial, starting=bundle)
        manifest = read_json(bundle.directory / "manifest.json", "配置清单")[0]
        key = manifest.get("device_id")
        item = self.library.get(key) if key else self.library.by_address(bundle.serial)
        if not item:
            return
        self._check_tunnel(item)
        check(not item.get("login"), "请在实例管理中结束临时登录，再启动调度。")
        check(not item.get("pending"), "请在实例管理中先完成模拟器启动。")
        check(bundle.serial == item["runtime"]["serial"], "当前设备地址已变化，请刷新实例管理再启动。")

    def _check_tunnel(self, item):
        if item and item.get("tunnel"):
            check(self.remote_hosts, "SSH 实例需要本机 Web 控制台。")
            self.remote_hosts.check_tunnel(item)

    def _refresh_addresses(self):
        # MuMu can allocate a new loopback port on start. Its index alone can
        # be reused after a deletion, so also require an unchanged creation ID.
        occupied = {b.serial for _, b, report in self._activities() if b and not released(report)}
        for old in list(self.library.items.values()):
            if (old["kind"] != "mumu" or not old.get("created") or old.get("login")
                    or old["runtime"]["serial"] in occupied):
                continue
            row = next((m for m in self.library.mumu if m["index"] == old["index"]
                        and m["created"] == old["created"]), None)
            if not row:
                continue
            if row.get("version") and row["version"] != old.get("androidVersion"):
                old = dict(old, androidVersion=row["version"])
                self.library.save(old)
            # A powered-off MuMu still reports its Android version. Its ADB
            # endpoint may change on launch, so only rebind live instances.
            if not row["online"] or not row["serial"] or row["serial"] == old["runtime"]["serial"]:
                continue
            address = host.endpoint(row["serial"])
            if address in occupied:
                continue
            check(not self.library.by_address(address), "新的 MuMu 地址已被占用，请检查设备列表。")
            item = self.library.get(old["id"])
            item["runtime"]["serial"] = address
            item.pop("report", None)
            for client in item["clients"].values():
                client.pop("report", None)
            self.library.save(item)

    def _inspect_clients(self):
        # Only query already connected Android devices. No boot, app launch or driver writes.
        attached = {d["serial"] for d in self.devices if d["state"] == "device"}
        for key, record in list(self.library.items.items()):
            serial = record["runtime"]["serial"]
            if serial not in attached or record.get("login") or record.get("pending"):
                continue
            item = self.library.get(key)
            if not Path(item["runtime"].get("adb", "")).is_file():
                continue
            try:
                with endpoint_lock(serial):
                    self._check_tunnel(item)
                    operations.check_target(item)
                    status = operations.inventory(device.backend_for(item["runtime"]))
            except (device.RuntimeBackendError, *READ_ERRORS, subprocess.SubprocessError):
                continue
            for name, observed in status.items():
                state = record["clients"][name]
                if any(k in state and state[k] != v for k, v in observed.items()):
                    state.pop("report", None)
                state.update(observed)

    def _sync_connection(self):
        """Refresh the selected profile's cached launch plan after device changes."""
        from .commands import Bind
        if not self.active:
            return
        view = self.hub.at(0).instance.snapshot()
        if not view.bundle or not view.can_edit or view.report.state not in IDLE:
            return
        directory = self.entries[self.active][1]
        manifest = read_json(directory / "manifest.json", "配置")[0]
        key = manifest.get("device_id")
        if manifest.get("schema") != templates.SCHEMA or not key:
            return
        bundle = view.bundle
        item = self.library.get(key, client_id(bundle.package))
        en_profile = item.get("enProfile")
        en_file = manifest.get("scheduler_en_restart_profile")
        if item.get("login"):
            return
        profile_matches = bool(en_profile) == bool(en_file)
        if en_profile and en_profile.get("mumu") and en_file == "en-profile.json":
            saved = read_json(directory / en_file, "美服启动配置")[0]
            profile_matches = saved.get("hashes") == en_profile["hashes"]
        if (bundle.serial == item["runtime"]["serial"]
                and bool(item.get("pending")) == bool(manifest.get("create_project"))
                and item.get("observer", {}) == manifest.get("observer", {})
                and (bundle.package != sources.EN or profile_matches)):
            return
        with control.native_owner(bundle):
            fresh, config = Bundle.load(directory)
            check(fresh == bundle, "配置刚刚发生变化，请刷新设备。")
            details = profiles.details(bundle, config)
            spec = Bind(action="bind", revision=self.revision, server=details["server"],
                        device=key, client=client_id(bundle.package), autoStart=details["autoStart"], cleanup=details["cleanup"])
            templates.bind(directory, spec, item, self._discover())

    def _discover(self):
        seed = self.entries[self.active][1] if self.active else None
        options = {"desktop": self.desktop} if self.desktop else {}
        selected = Sources.discover(self.home, self.choices, seed, **options)
        # A seed can supply desktop dependencies even after switching to an
        # unbound template. It never supplies the new profile's device identity.
        if self.seed_directory and self.seed_directory != seed:
            base = Sources.discover(self.home, self.choices, self.seed_directory, **options)
            for field in ("root", "python", "artifact", "observer", "observer_sha", "driver", "game", "mirror"):
                if not getattr(selected, field):
                    setattr(selected, field, getattr(base, field))
            if not self.choices.get("adb") and base.adb:
                selected.adb = base.adb
        return selected

    def _refresh(self, *, switching=False):
        # This is only the public installation summary. Device actions still
        # discover and verify their actual sources, paths and identities.
        identity = self.entries.get(self.active)
        if not switching:
            self._asset_views.clear()
        cached = self._asset_views.get(identity)
        if cached and time.monotonic() - cached[0] < 30:
            with self.lock:
                self.assets, self.problem = cached[1], ""
            return
        try:
            selected = self._discover()
            from .mumu_angle import guest_file
            assets = selected.public()
            if self.desktop:
                assets["desktopVersion"] = self.desktop["version"]
            guest = guest_file(self.home, selected.choices.get("mumuGuest"))
            assets["mumuGuest"] = guest is not None
            if guest:
                assets["files"]["mumuGuest"] = guest.name
            problem = ""
        except READ_ERRORS as exc:
            assets = Sources(self.home, {}).public()
            problem = diagnostic(exc)
        for key in ("sdk", "kvm", "mumu", "enGame", "obb", "enImage"):
            choice = (selected.choices if not problem else self.choices).get(key)
            assets[key] = bool(choice and Path(choice).exists())
            if assets[key]:
                assets["files"][key] = Path(choice).name
        if not problem:
            locations = (("kvm", emulators.native_sdk(selected)),) if host.NATIVE else (
                ("sdk", emulators.sdk_root(selected)), ("mumu", emulators.mumu_manager(selected)))
            for key, location in locations:
                if host.NATIVE and not location:
                    assets[key] = False
                    assets["files"].pop(key, None)
                if location:
                    assets[key] = True
                    assets["files"][key] = location.name
        with self.lock:
            self.assets = assets
            self.problem = problem
            if not problem and identity:
                if len(self._asset_views) >= 8:
                    self._asset_views.pop(next(iter(self._asset_views)))
                self._asset_views[identity] = (time.monotonic(), assets)

    def _persist(self, *, active=None, entries=None, choices=None, hidden_default=None):
        active = self.active if active is None else active
        entries = entries if entries is not None else self.entries
        choices = choices if choices is not None else self.choices
        hidden_default = self.hidden_default if hidden_default is None else hidden_default
        self.home.mkdir(parents=True, exist_ok=True)
        with profile_lock(self.file):
            current = read_json(self.file, "本机实例列表")[1] if self.file.exists() else None
            check(current == self.version, "其他窗口已更新实例库，请重新打开 Web 服务。")
            profiles.write_json(self.file, {"schema": VERSION, "active": active, "choices": choices,
                                            "hiddenDefault": hidden_default,
                                            "profiles": {key: {"name": name, "directory": str(path)}
                                                         for key, (name, path) in entries.items()}})
            self.version = read_json(self.file, "本机实例列表")[1]
        with self.lock:
            changed = self.active != active or self.entries != entries
            self.entries, self.active, self.choices = entries, active, choices
            self.hidden_default = hidden_default
            if changed:
                self._bind()

    def state(self, *, view=None, document=None):
        with self.lock:
            data = {**self.library.public(), "profileView": 1, "revision": self.revision, "active": self.active, "assets": self.assets,
                    "problem": self.problem, "devices": self.devices, "host": self.host, "report": self.report,
                    "job": self.job, "imported": {"id": self.import_id, "name": self.import_name},
                    "profiles": [{"id": k, "name": name} for k, (name, _) in self.entries.items()],
                    "connection": None, "running": False}
            if self.remote_hosts:
                for machine in data["machines"]:
                    if machine.get("sshPort"):
                        tunnel = self.remote_hosts.tunnels.get(machine["id"])
                        machine["online"] = bool(tunnel and tunnel.online)
                        machine["sshStatus"] = tunnel.status if tunnel else "请在管理主机中连接 SSH"
            if self.active:
                view = view or self.hub.at(0).instance.snapshot()
                data["running"] = view.report.state in RUNNING
                try:
                    if document is not None:
                        bundle, config = view.bundle, document.data
                    else:
                        bundle, config = Bundle.load(self.entries[self.active][1])
                    data["connection"] = profiles.details(bundle, config)
                    data["profileVersion"] = bundle.revision
                    if not data["connection"]["device"]:
                        legacy = self.library.by_address(bundle.serial)
                        if legacy:
                            data["connection"]["device"] = legacy["id"]
                except READ_ERRORS as exc:
                    data["problem"] = diagnostic(exc)
            activities = list(self._activities(view))
            data["profileStates"] = {key: {"status": r.state, "currentTask": r.current_task}
                                     for key, _, r in activities}
            data["anyRunning"] = any(r.state in RUNNING for _, _, r in activities)
            occupied = {b.serial: self.entries[k][0] for k, b, r in activities if b and not released(r)}
            for machine in data["machines"]:
                if machine["serial"] in occupied:
                    machine["occupiedBy"] = occupied[machine["serial"]]
            return data

    def handing_off(self):
        return bool(self.handoff and self.handoff["until"] > time.monotonic())

    def begin_update(self):
        """Recheck under the submission lock. A busy service ignores this stop signal."""
        with self.lock:
            if self.remote_hosts and self.remote_hosts.job and self.remote_hosts.job["busy"]:
                return False
            if (self.handing_off() or (self.job and self.job["busy"]) or self.login_windows
                    or any(item.get("login") for item in self.library.items.values())):
                return False
            try:
                self._idle()
                for key in self.channels:
                    if key != self.active:
                        self._idle(key)
            except READ_ERRORS:
                return False
            self.updating = True
            return True

    def execute(self, index, revision, action, changes):
        with self.lock:
            check(not self.updating, "执行端正在更新，请重新连接。")
            check(not self.handing_off(), "正在切换此配置的运行主机，请稍后重试。")
            if self.job and self.job["busy"]:
                current = self.job["action"]
                check(action == "stop" or (action == "save" and current not in ACTIVE_ACTIONS),
                      "正在更新实例连接，请稍后再试。")
            return self.hub.at(index).execute(revision, action, changes)

    def _idle(self, key=None):
        key = key or self.active
        if not key:
            return
        if key == self.active:
            view = self.hub.at(0).instance.snapshot()
            bundle, report = view.bundle, view.report
        else:
            check(key in self.channels, "配置不存在，请刷新。")
            bundle, report = self.channels[key].instance.activity()
        if bundle:
            check(released(report), "请先停止当前 ALAS，等待调度器退出后再操作实例。")

    def submit(self, spec):
        with self.lock:
            check(not self.updating, "执行端正在更新，请重新连接。")
            check(not self.handing_off(), "正在切换此配置的运行主机，请稍后重试。")
            check(spec.revision == self.revision, "此页面的实例信息已变化，请刷新后重试。")
            if spec.action == "cancelLogin":
                check(self.job and self.job["busy"] and self.job["id"] == spec.id and (self.job.get("operation") or self.job["action"]) == "enterGame",
                      "此次登录已经结束。")
                self.stop_login.set()
                self._progress("已请求停止登录，等待 ALAS 完成当前操作")
                return {"id": self.job["id"]}
            check(not self.job or not self.job["busy"], "已有操作正在进行。")
            self.stop_login.clear()
            if spec.action in DEVICE_ACTIONS | {"bind", "edit"}:
                self._idle()
            if spec.action in DEVICE_ACTIONS | {"edit", "notify", "bind"}:
                check(self.active, "请先创建或选择实例。")
            key = secrets.token_hex(8)
            self.job = {"id": key, "action": spec.action, "busy": True, "success": False, "message": "正在处理…"}
            if spec.action == "manage":
                self.job.update(operation=spec.operation, target=spec.target)
            self.revision = secrets.token_urlsafe(18)
            if spec.action != "switch":
                threading.Thread(target=self._run, args=(spec,), name="alas-setup-" + spec.action, daemon=True).start()
                return {"id": key}
        # The HTTP handler already runs in a worker. Finish a tab switch before
        # replying so the first state request sees the final connection.
        self._run(spec)
        return {"id": key}

    def _progress(self, message):
        with self.lock:
            self.job = dict(self.job, message=message)

    def _run(self, spec):
        success = False
        failure = None
        message = "操作未完成，请检查本机环境后重试。"
        try:
            message = self._perform(spec)
            if spec.action in ("switch", "inventory", "scan", "manage", "machine"):
                self._sync_connection()
            success = True
        except (*READ_ERRORS, subprocess.SubprocessError) as exc:
            failure = exc
            message = diagnostic(exc)
        except Exception as exc:
            failure = exc
            # Do not publish worker exceptions, paths or setup input to clients.
            message = "本机环境操作失败，请检查运行环境和文件权限。"
        finally:
            try:
                if spec.action not in ("switch", "deleteProfile"):
                    self.diagnostics.record("device", getattr(spec, "operation", None) or spec.action, failure)
                self._refresh(switching=spec.action == "switch")
            finally:
                with self.lock:
                    self.job = dict(self.job, busy=False, success=success, message=message)
                    self.revision = secrets.token_urlsafe(18)

    def _pick(self, kind):
        self._progress("请在本机文件选择窗口中选择文件或目录")
        path = sources.local_pick(kind)
        if not path:
            return "已取消选择"
        return self._accept_file(kind, path)

    def _accept_file(self, kind, path):
        choices = dict(self.choices)
        if kind == "config":
            data = read_json(path, "ALAS 配置")[0]
            check(isinstance(data.get("Alas"), dict) and isinstance(data["Alas"].get("Emulator"), dict),
                  "请选择 ALAS 的 config 目录中的任务 JSON。")
            self.imported = data
            self.import_name = path.name
            self.import_id = secrets.token_urlsafe(18)
            return "已读取 ALAS 任务配置"
        if kind == "folder":
            check(path.is_dir(), "请选择可用的目录。")
            self.library.storage, self.library.storage_id = path, secrets.token_hex(8)
            return "已选择存储位置"
        if kind in ("image", "enImage"):
            sources.image_identity(path)
        elif kind in ("sdk", "kvm"):
            check(path.is_dir(), "请选择 Android SDK 目录。")
        elif kind == "mumuGuest":
            from .mumu_angle import GUEST_SHA
            check(path.is_file() and sources.digest(path) == GUEST_SHA, "请选择本版本配套的 MuMu ARM64 图形组件。")
        elif kind == "mumu":
            check(path.is_file() and path.name.lower() == "mumumanager.exe", "请选择 MuMuManager.exe。")
        elif kind == "obb":
            check(path.is_file() and path.suffix.lower() == ".obb", "请选择 OBB 文件。")
        elif kind == "observer":
            info = sources.observer_identity(path)
            choices.update(driver=info["revision"], observer_sha=info["sha256"])
        elif kind in ("game", "enGame"):
            check(path.is_file() and path.suffix.lower() in (".apk", ".xapk", ".apks"), "请选择 APK 或分包。")
            python = self._discover().python
            if python and path.suffix.lower() == ".apk":
                device.validate_apk(python, path, sources.CN if kind == "game" else sources.EN)
        else:
            check(path.is_file() and path.name.lower() == ({"adb":"adb", "mirror":"scrcpy"} if host.NATIVE else {"adb":"adb.exe", "mirror":"scrcpy.exe"})[kind],
                  "请选择对应的工具。")
        choices[kind] = str(path)
        self._persist(choices=choices)
        if kind in ("sdk", "kvm", "image", "enImage", "mumu", "adb"):
            self.library.capabilities = None
        return "已更新本机文件"

    def _available_name(self, value, ignore=None):
        name = profiles.label(value)
        check(all(key == ignore or old.casefold() != name.casefold() for key, (old, _) in self.entries.items()),
              "此实例名称已使用，请换一个名称。")
        return name

    def _reserved(self, ignore=""):
        ports = set()
        for item in self.library.items.values():
            if item["id"] != ignore:
                ports.add(int(re.split(r"[:-]", item["runtime"]["serial"])[-1]))
                if item.get("port"):
                    ports.update((item["port"], item["port"] + 1))
        for key, (_, path) in self.entries.items():
            if key != ignore:
                try:
                    ports.add(int(Bundle.load(path)[0].serial.rsplit(":", 1)[1]))
                except READ_ERRORS:
                    pass
        return ports

    def _device(self, action):
        bundle, _ = Bundle.load(self.entries[self.active][1])
        self.device_idle(bundle.serial)
        self._check_tunnel(self.library.by_address(bundle.serial))
        with control.native_owner(bundle):
            self._idle()
            check(Bundle.load(bundle.directory)[0] == bundle, "实例配置已变化，请重试。")
            result = device.operate(bundle, self._discover(), action, self._progress, self.stop_login)
        with self.lock:
            self.hub.at(0).record_device_check(bundle, result.pop("observation", None))
            self.report = result
        if result["state"] == "error":
            raise ConsoleError(result["message"])
        return result["message"]

    def _template(self, spec):
        name = self._available_name(spec.name)
        data = None
        retained = {}
        if spec.mode == "copy":
            check(spec.source in self.entries, "请选择要复制的配置。")
            data = Bundle.load(self.entries[spec.source][1])[1]
            retained = templates.include_retained(self.entries[spec.source][1], data)
        elif spec.mode == "import":
            check(spec.importId and self.import_id == spec.importId and self.imported, "请重新选择 ALAS 配置文件。")
            data = self.imported
            # Keep newer task fields in the same sidecar used by profile exchange.
            # Machine settings and notification credentials stay on the original host.
            retained = {
                task: {group: {k: v for k, v in fields.items() if k != "OnePushConfig"}
                       for group, fields in groups.items() if isinstance(fields, dict)}
                for task, groups in data.items()
                if task not in ("Alas", "Benchmark") and isinstance(groups, dict)
            }
        selected = self._discover()
        if not selected.root or not selected.python:
            install.prepare(selected, self._progress)
            selected = self._discover()
        key = secrets.token_hex(8)
        directory = templates.create(selected, key, self._progress, data)
        if retained:
            templates.retain_missing(directory, Bundle.load(directory)[1], retained)
        self._persist(active=key, entries={**self.entries, key: (name, directory)})
        self.imported, self.import_id, self.import_name = None, "", ""
        return "已创建配置，随时可在 ALAS 设置中选择设备。"

    def _delete_profile(self, key):
        check(key in self.entries, "该配置已不存在，请刷新。")
        target, report = self.channels[key].instance.activity()
        if target and target.backend != "unbound":
            check(released(report), "请先停止该模板的调度，等待退出后再删除。")
        _, directory = self.entries[key]
        remaining = self.entries.copy()
        del remaining[key]
        active = self.active
        if key == active:
            position = list(self.entries).index(key)
            active = list(remaining)[min(position, len(remaining) - 1)] if remaining else ""
        hidden = str(directory) if directory == self.seed_directory else self.hidden_default

        def remove():
            self._persist(active=active, entries=remaining, hidden_default=hidden)
            with self.lock:
                for identity in list(self.panel_cache):
                    if identity[0] == directory:
                        del self.panel_cache[identity]

        # Imported bundles and legacy installations own their own files.
        # A migrated template can have a directory ID different from its tab ID.
        if (directory.parent != self.home / "config" or not re.fullmatch("[a-f0-9]{16}", directory.name)
                or not directory.is_dir() or directory.resolve() != directory
                or any(path == directory for _, path in remaining.values())):
            remove()
            return "已从列表移除配置，原运行包保留。"
        bundle, _ = Bundle.load(directory)
        native = self.home / "runtime/alas/config" / ("alas_" + directory.name + ".json")
        if (bundle.config_path != native or native.resolve() != native or bundle.runtime_path != directory / "runtime.json"
                or read_json(directory / "manifest.json", "配置清单")[0].get("schema") != templates.SCHEMA):
            remove()
            return "已从列表移除配置，原运行包保留。"
        # An imported launcher can reference the same native ALAS config even
        # when its manifest lives in a different directory.
        for _, other in remaining.values():
            try:
                manifest = read_json(other / "manifest.json", "配置清单")[0]
                if manifest.get("scheduler_config") != bundle.name:
                    continue
                shared = local_path(manifest.get("alas_root"), "ALAS 运行目录").resolve() == bundle.root
            except READ_ERRORS:
                continue
            if shared:
                remove()
                return "已从列表移除配置，其他运行包共用的配置和日志已保留。"
        # A setup poll or live heartbeat must not open a file mid-rename
        # (Windows sharing violation) or see the old index with files missing.
        with self.lock, control.native_owner(bundle):
            if bundle.backend != "unbound":
                self._idle(key)
            check(Bundle.load(directory)[0] == bundle, "配置已变化，请刷新后重试。")
            templates.delete_files(bundle, remove)
        return "已永久删除模板配置、运行记录和专属日志。模拟器和游戏数据保留。"

    def connection_item(self, spec, selected):
        from .commands import AddDevice
        item = None
        if spec.device:
            item = self.library.get(spec.device)
            check(not spec.serial or item["runtime"]["serial"] == spec.serial, "设备地址已更新，请重新选择。")
        elif spec.serial:
            address = host.endpoint(spec.serial)
            item = self.library.by_address(address)
            if not item:
                match = next((r for r in self.library.mumu if r["serial"] == address), None)
                client = spec.client
                check(selected.adb, "请先安装 ADB。")
                if client == "auto":
                    client = operations.detect_client(selected, address)
                new = AddDevice(action="machine", kind="mumu" if match else "adb", revision=spec.revision,
                                client=client, name=address, serial=address, index=match["index"] if match else None)
                item = self.library.build(new, selected, self._reserved(), self._progress)
                self.library.save(item)
        if item:
            check(not item.get("login"), "请先完成该设备上的登录。")
            client = spec.client
            if client == "auto":
                installed = [k for k, v in item["clients"].items() if v.get("installed")]
                check(len(installed) < 2, "两个客户端都已安装，请在 ALAS 设置中选择国服或美服。")
                client = installed[0] if installed else item.get("lastClient", "cn")
            item = self.library.get(item["id"], client)
            if self.desktop:
                from . import library, mumu_update
                if mumu_update.owned(item, item["runtime"]["package"]):
                    item["observer"] = library.observer(selected)
                    item["enProfile"] = library.guest_profile(item, selected.driver)
        return item

    def _set_connection(self, spec):
        selected = self._discover()
        item = self.connection_item(spec, selected)
        label, old = self.entries[self.active]
        old_bundle, data = Bundle.load(old)
        directory = old
        with control.native_owner(old_bundle):
            self._idle()
            check(Bundle.load(old)[0] == old_bundle, "当前配置已变化，请刷新。")
            if read_json(old / "manifest.json", "运行包")[0].get("schema") != templates.SCHEMA:
                # Detach by copying this profile; do not rewrite a user's legacy launcher or device.
                directory = templates.create(selected, secrets.token_hex(8), self._progress, data, preserve=True)
            templates.bind(directory, spec, item, selected)
            if directory != old:
                self._persist(entries={**self.entries, self.active: (label, directory)})
            # A Channel notices native identity changes in its next snapshot.
            # Keep browser focus and any unsaved form text on the same profile.
            self.report = None
        return "模拟器和区服已保存。" if item else "已解除连接，设备和任务配置均保留。"

    def _add_machine(self, spec):
        if host.NATIVE and spec.kind in ("kvm", "project", "redroid"):
            spec = spec.model_copy(update={"distro": "Linux"})
        if spec.downloadSdk and not host.NATIVE:
            from .commands import Download
            check(spec.kind in ("avd", "kvm"), "仅 AVD 或 KVM 需要准备 Android SDK。")
            self._perform(Download(action="download", kind="sdk", revision=self.revision))
        selected = self._discover()
        if not selected.adb:
            self._progress("正在准备本机 ADB")
            if host.NATIVE:
                from .linux import prepare_adb
                prepare_adb(self.home, self._progress)
            else:
                install.prepare_worker(self.home / "runtime/python", self._progress)
            selected = self._discover()
        if spec.client == "auto":
            check(spec.kind in ("adb", "mumu"), "请明确选择要安装的游戏客户端。")
            # A new device may be empty or have both games. The first check inventories both.
            spec = spec.model_copy(update={"client": "cn"})
        if spec.source:
            origin = self.library.get(spec.source, spec.client)
            self._check_tunnel(origin)
            check(spec.kind in ("avd", "kvm", "redroid") and spec.game,
                  "从已有游戏安装需要新建模拟器。")
            check(origin.get("installed") is not False, "来源设备没有安装所选客户端。")
            check(not origin.get("login"), "请先完成来源设备的登录。")
            if origin["kind"] == "mumu":
                operations.check_target(origin)
        check(not spec.reuse or spec.source, "请选择复用游戏资源的来源设备。")
        if spec.kind == "kvm":
            selected = replace(selected, choices=dict(self.choices))
        self._progress("检查设备和可用端口")
        item = self.library.build(spec, selected, self._reserved(), self._progress)
        if spec.kind == "kvm" and selected.choices != self.choices:
            self._persist(choices=selected.choices)
        self.library.save(item)
        self.library.storage, self.library.storage_id = None, ""
        if item.get("pending") or (item["kind"] == "mumu" and not emulators.running(item)):
            self._manage(item["id"], "start")
        if spec.source:
            self._manage(item["id"], "importGame", spec.source, spec.client)
            if spec.reuse:
                self._manage(item["id"], "resources", spec.source, spec.client)
            if spec.null:
                return self._manage(item["id"], "enable", client=spec.client)
            return "已创建模拟器并从来源设备安装游戏。可通过临时登录进入官方客户端。"
        if spec.game or spec.null:
            operation = "prepare" if spec.game and spec.null else "installGame" if spec.game else "enable"
            return self._manage(item["id"], operation, client=spec.client)
        if spec.kind in ("adb", "mumu", "project"):
            if spec.kind == "project":
                projects = (self.library.capabilities or {}).get("projects", [])
                if any(row["name"] == spec.project and row["state"] != "running" for row in projects):
                    self.library.online[item["runtime"]["serial"]] = False
                    return "已连接现有 Redroid，可按需启动。"
            message = self._manage(item["id"], "check", client=spec.client)
            status = self.library.items[item["id"]]["clients"]
            if (spec.client == "cn" and status["cn"].get("installed") is False
                    and status["en"].get("installed")):
                return self._manage(item["id"], "check", client="en")
            return message
        return "已创建独立模拟器。"

    def _watch_login(self, item, process):
        """Only finish the same temporary login, never a later session on the same device."""
        from .commands import Manage
        key, ticket = item["id"], item["login"]["id"]
        with self.lock:
            self.login_windows[ticket] = process

        def on_exit():
            process.wait()
            with self.lock:
                self.login_windows.pop(ticket, None)
            while True:
                with self.lock:
                    selected = self.library.items.get(key, {})
                    if selected.get("login", {}).get("id") != ticket:
                        return
                    if not self.job or not self.job["busy"]:
                        try:
                            self.submit(Manage(action="manage", target=key, operation="finishLogin", revision=self.revision))
                        except ConsoleError:
                            pass  # Explicit recovery remains available on the device card.
                        return
                time.sleep(.4)
        threading.Thread(target=on_exit, daemon=True, name="alas-login-return").start()

    def _manage(self, key, operation, source=None, client=None):
        from contextlib import ExitStack
        from .commands import Download
        item = self.library.get(key, client)
        login = item.get("login")
        if client is None and operation not in ("start", "stop", "restart", "mirror", "forget", "finishLogin"):
            check(not all(row.get("installed") for row in item["clients"].values()),
                  "两个客户端都已安装，请选择要操作的游戏客户端。")
        if login and operation == "finishLogin":
            check(not client or client == login.get("client"), "请结束对应客户端的临时登录。")
            item = self.library.get(key, login.get("client"))
        runtime = item["runtime"]
        client = client_id(runtime["package"])
        if operation not in ("start", "stop", "restart", "mirror", "forget"):
            item["lastClient"] = client
        original_serial = runtime["serial"]
        origin = None
        if operation in ("resources", "importGame"):
            check(source and source != key, "请选择另一个来源实例。")
            origin = self.library.get(source, client)
            self._check_tunnel(origin)
            check(not origin.get("login"), "请先关闭来源设备的临时登录窗口。")
        if operation == "forget":
            check(not item.get("systemAngle"), "请先恢复此设备各客户端的正常渲染。")
            check(not item.get("login") and not item.get("legacy"), "请先完成登录或保留原运行包连接。")
            for _, path in self.entries.values():
                check(read_json(path / "manifest.json", "配置")[0].get("device_id") != key,
                      "该设备仍被配置选用，请在 ALAS 设置中先解除连接。")
            self.library.save(item, remove=True)
            if self.remote_hosts and item.get("tunnel"):
                self.remote_hosts.release(key)
            return "已从列表移除。磁盘和游戏数据未删除。"
        self._check_tunnel(item)
        selected = self._discover()
        if operation in ("installGame", "importGame", "prepare", "enable") and not selected.python:
            install.prepare_worker(self.home / "runtime/python", self._progress)
            selected = self._discover()
        if operation in ("login", "mirror") and not selected.mirror and not host.NATIVE:
            self._perform(Download(action="download", kind="mirror", revision=self.revision))
            selected = self._discover()

        def game_sources():
            installer = "enGame" if runtime["package"] == sources.EN else "game"
            if not (Path(selected.choices.get("enGame") or "").is_file() if installer == "enGame" else selected.game):
                self._perform(Download(action="download", kind=installer, revision=self.revision))
                return self._discover()
            return selected

        if operation == "installGame":
            selected = game_sources()
        with ExitStack() as stack:
            for address in sorted({original_serial} | ({origin["runtime"]["serial"]} if origin else set())):
                stack.enter_context(endpoint_lock(address))
            self.device_idle(original_serial)
            if origin:
                self.device_idle(origin["runtime"]["serial"])
            if operation == "copyUpgrade":
                from .commands import AddDevice
                from .mumu_angle import copy_upgrade
                index, address, created = copy_upgrade(item, self._progress)
                self.library.online[original_serial] = False
                self.library.mumu = emulators.mumu_list(Path(item["manager"]))
                check(any(row["index"] == index and row["created"] == created and row["serial"] == address
                          for row in self.library.mumu), "副本身份已变化，请重新连接。")
                spec = AddDevice(action="machine", revision=self.revision, kind="mumu", index=index, serial=address,
                                 client=client, name=item["name"][:19] + f" · 安卓15 #{index}")
                self._add_machine(spec)
                return "已保留原模拟器并添加 Android 15 副本。请在副本中核对游戏和登录状态。"
            try:
                if operation == "finishLogin" and item.get("login"):
                    with self.lock:
                        window = self.login_windows.get(item["login"]["id"])
                    if window is not None and window.poll() is None:
                        window.terminate()
                        window.wait(timeout=8)
                if operation == "enterGame":
                    check(self.active, "请先在 ALAS 设置中选择该设备。")
                    bundle, _ = Bundle.load(self.entries[self.active][1])
                    check(bundle.serial == original_serial and bundle.package == runtime["package"],
                          "ALAS 继续登录需要在当前 ALAS 设置中选择此设备。")
                    result = operations.continue_login(item, bundle, self._progress, self.stop_login)
                else:
                    result = operations.operate(item, operation, selected, self._progress, self.library.save,
                                                origin=origin, watch=self._watch_login,
                                                **({"game_sources": game_sources} if operation == "prepare" else {}))
            except (device.RuntimeBackendError, device.ObserverTransportError, *READ_ERRORS, subprocess.SubprocessError) as exc:
                if isinstance(exc, device.RuntimeBackendError):
                    message = device.MESSAGES.get(exc.code, "设备操作未完成。") + f"（{exc.code}）"
                else:
                    message = diagnostic(exc)
                refusal = isinstance(exc, operations.UnsupportedDriver)
                if refusal:
                    item["driver_refusal"] = True
                    self.library.online[original_serial] = True
                item["report"] = {"action": operation, "state": "incompatible" if refusal else "error",
                                  "ready": False, "steps": [], "message": message}
                self.library.save(item)
                raise ConsoleError(message) from exc
            observation = result.pop("observation", None)
            item["report"] = result
            self.library.save(item)
            self.library.online[original_serial] = result["state"] != "stopped"
            if item["kind"] == "redroid" and self.library.capabilities:
                project = item["runtime"]["project_instance"]
                for row in self.library.capabilities["projects"]:
                    if row["name"] == project:
                        row["state"] = "exited" if result["state"] == "stopped" else "running"
            if self.active:
                current = self.hub.at(0).instance.snapshot()
                if current.bundle and current.bundle.serial == original_serial and current.bundle.package == runtime["package"]:
                    self.hub.at(0).record_device_check(current.bundle, observation)
                    self.report = result
            if result["state"] in ("error", "incompatible"):
                raise ConsoleError(result["message"])
            return result["message"]

    def _perform(self, spec):
        action = spec.action
        if action == "template":
            return self._template(spec)
        if action == "deleteProfile":
            return self._delete_profile(spec.id)
        if action == "bind":
            return self._set_connection(spec)
        if action == "inventory":
            self._progress("检测模拟器、虚拟化和本机设备")
            self.devices = self.library.inventory(self._discover(), spec.distro, self._reserved())
            self._refresh_addresses()
            self._inspect_clients()
            return "设备列表已刷新"
        if action == "machine":
            return self._add_machine(spec)
        if action == "manage":
            return self._manage(spec.target, spec.operation, spec.source, spec.client)
        if action == "download":
            if host.NATIVE and spec.kind == "sdk":
                from .linux import prepare_sdk
                file = prepare_sdk(self._discover(), self._progress)
                self._persist(choices={**self.choices, "kvm": str(file)})
                self.library.capabilities = None
                return "Linux KVM 已准备。"
            check(not host.NATIVE or spec.kind != "mirror", "请在 Linux 安装 scrcpy，或通过桌面端远程登录。")
            file = packages.download(self._discover(), spec.kind, self._progress)
            self._persist(choices={**self.choices, spec.kind: str(file)})
            if spec.kind == "sdk":
                self.library.capabilities = None
            return "下载和校验已完成。"
        if action == "incoming":
            check(host.NATIVE and os.getenv("ALAS_NODE_FILE"), "请连接已部署的 Linux 服务。")
            path = self.home / "imports" / spec.token
            check(path.is_dir() and path.resolve() == path, "请重新上传文件。")
            files = list(path.iterdir())
            check(all(f.is_file() and f.resolve() == f for f in files), "上传文件状态已变化。")
            image = spec.kind in ("image", "enImage")
            check(len(files) == (2 if image else 1), "请检查上传文件。")
            return self._accept_file(spec.kind, path if image else files[0])
        if action == "uploadConfig":
            check(isinstance(spec.data.get("Alas"), dict) and isinstance(spec.data["Alas"].get("Emulator"), dict),
                  "请使用 ALAS 的任务配置。")
            self.imported = spec.data
            self.import_name = spec.name
            self.import_id = secrets.token_urlsafe(18)
            return "已读取 ALAS 任务配置"
        if action == "pick":
            return self._pick(spec.kind)
        if action == "scan":
            self._progress("扫描本机 ADB 设备")
            self.devices = self.library.scan(self._discover())
            self._refresh_addresses()
            self._inspect_clients()
            return f"发现 {len(self.devices)} 个本机设备" if self.devices else "尚未发现本机设备，也可以手动输入地址。"
        if action == "detect":
            self._progress("检查 WSL、Docker、Binder 和保留端口")
            self.host = None
            self.host = host.inspect_host(spec.distro, self._reserved())
            check(not self.host["error"], self.host["error"])
            return "WSL 运行环境可用"
        if action == "prepare":
            if self.desktop:
                from .components import activate
                for key in self.channels:
                    self._idle(key)
                self._progress("正在校验并重新部署内置 ALAS 运行环境")
                self.desktop = activate(self.home, repair=True)
            else:
                install.prepare(self._discover(), self._progress)
            return "ALAS 运行环境已就绪"
        if action == "switch":
            check(spec.id in self.entries, "未找到所选实例。")
            profiles.validate_existing(self.entries[spec.id][1])
            self._persist(active=spec.id)
            return "已切换实例"
        if action == "import":
            name = self._available_name(spec.name)
            self._progress("请在本机窗口中选择可信的 Headless 运行包目录")
            directory = sources.local_pick("bundle")
            check(directory, "已取消导入。")
            profiles.validate_existing(directory)
            check(not self._find(directory), "运行包已在实例列表中，请直接切换。")
            key = secrets.token_hex(8)
            self._persist(active=key, entries={**self.entries, key: (name, directory)})
            self.library.legacy(directory, name)
            return "已接入运行包"
        if action == "create":
            name = self._available_name(spec.name)
            check(not spec.importId or spec.importId == self.import_id, "导入源已变化，请重新选择配置。")
            if spec.mode == "new":
                check(spec.port not in self._reserved(), "该端口已分配给其他实例，请重新检测。")
            key = secrets.token_hex(8)
            directory = profiles.create(self._discover(), key, spec, self._progress,
                                        self.imported if spec.importId else None)
            self._persist(active=key, entries={**self.entries, key: (name, directory)})
            self.imported, self.import_id, self.import_name = None, "", ""
            self.host = None
            if spec.connect:
                try:
                    message = self._device("initialize" if spec.mode == "new" else "check")
                except (*READ_ERRORS, subprocess.SubprocessError) as exc:
                    message = diagnostic(exc)
                    if not self.report:
                        self.report = {"message": message, "state": "error", "steps": [], "ready": False, "action": "check"}
                return "已创建实例。" + message
            return "已创建实例"
        if action in DEVICE_ACTIONS:
            return self._device(action)
        bundle, data = Bundle.load(self.entries[self.active][1])
        if action == "notify":
            value = spec.value if spec.value.strip() else "provider: null"
            _notification(bundle, value)
            current = self.hub.at(0).instance.snapshot()
            check(current.can_edit and current.bundle, "当前无法保存通知配置，请稍后重试。")
            guard = (profile_lock(bundle.config_path) if current.report.state == "running"
                     else control.native_owner(bundle))
            with guard:
                fresh, data = Bundle.load(bundle.directory)
                check(fresh.config_path == bundle.config_path, "配置已变化，请刷新。")
                data["Alas"]["Error"]["OnePushConfig"] = value
                control.save_config(fresh, data)
            return "通知设置已保存"
        if action == "edit":
            name = self._available_name(spec.name, self.active) if spec.name is not None else None
            if spec.port is not None:
                check(spec.port not in self._reserved(self.active), "端口已分配给其他实例。")
            if spec.model_fields_set - {"action", "revision", "name"}:
                with control.native_owner(bundle):
                    profiles.reconnect_settings(bundle, data, spec)
                self.hub.at(0).record_device_check(bundle, None)
                self.report = None
            if name:
                self._persist(entries={**self.entries, self.active: (name, bundle.directory)})
            return "实例设置已保存"
        raise ConsoleError("未知实例操作。")
