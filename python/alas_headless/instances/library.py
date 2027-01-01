"""Local device inventory. ALAS profiles only keep a selected device ID."""
from __future__ import annotations

import copy
import hashlib
import re
import secrets
from dataclasses import replace
from pathlib import Path

from ..config_sync import profile_lock
from ..console.files import Bundle, check, read_json
from . import emulators, host, profiles, mumu_angle
from .sources import CN, EN, image_identity

VERSION = "alas-headless.android-library/v2"
PREVIOUS = "alas-headless.android-library/v1"
PACKAGES = {"cn": CN, "en": EN}
CLIENT_FIELDS = ("report", "original", "null", "driver_refusal", "installed")
EN_IMAGE = "sha256:22f52838d6adc545eb9cd396a0b66372532315550f1fcd83aa7ff0a78809bfbc"
# Identity of the retained translated Redroid image and its qualified components.
# Keep this separate from the stock x86_64 image and from user task configurations.
EN_HASHES = {
    "apk": "fe203986f023ac6bebf5523a4d762e284ca07fff012508b440bc0f8c255c53f7",
    "angle": "5c62b5837fc3a4f3bf73adcd00e1224358303028de23941cd40a3f4a02a93680",
    "il2cpp": "51c31d162f82844bac08a7c667ce06c29f3cdece6cf8219f3eb85ccda480f88b",
    "bridge": "a2086fbc807f697f9b91222065c9d9000ca9727748699c0d9b751319258cbb3e",
    "guest_egl": "47bc70a24e200dc9b6e40f518dffe608c1be7dac708072a9cd014032119d6a97",
}


def observer(sources):
    if not (sources.observer and sources.driver and sources.observer_sha):
        return {}
    return {"revision": sources.driver, "sha256": sources.observer_sha}


def en_profile(runtime, driver):
    if runtime["package"] == EN and runtime.get("image_manifest_digest") == EN_IMAGE:
        return {"serial": runtime["serial"], "instance": runtime["project_instance"],
                "image": EN_IMAGE, "server": "", "hashes": EN_HASHES, "driver_revision": driver}
    return None


def guest_profile(item, revision):
    runtime = item["runtime"]
    if mumu_angle.supported(item) and runtime["package"] == EN:
        return {"serial": runtime["serial"], "server": "", "driver_revision": revision,
                "mumu": {"index": item["index"], "created": item["created"]},
                "hashes": dict(EN_HASHES, angle=mumu_angle.HOST_SHA, guest_egl=mumu_angle.GUEST_SHA, bridge=mumu_angle.BRIDGE_SHA,
                               platform_egl=mumu_angle.PLATFORM_SHA)}
    return en_profile(runtime, revision)


def client_id(package):
    check(package in (CN, EN), "未知游戏客户端。")
    return "en" if package == EN else "cn"


def device_record(item):
    """Store hardware once. Package and activity exist only in a scoped runtime."""
    record = copy.deepcopy(item)
    runtime = record["runtime"]
    clients = record.setdefault("clients", {"cn": {}, "en": {}})
    package = runtime.pop("package", None)
    runtime.pop("component", None)
    record.pop("enProfile", None)
    if package is not None:
        key = client_id(package)
        record.setdefault("lastClient", key)
        fields = clients[key]
        for field in CLIENT_FIELDS:
            fields.pop(field, None)
            if field in record:
                fields[field] = record.pop(field)
        report = fields.get("report") or {}
        if "installed" not in fields and "installed" in report:
            fields["installed"] = report["installed"]
        if fields.get("original") and "angleBaseline" not in record:
            record["angleBaseline"] = fields["original"]
        if record.get("login"):
            record["login"].setdefault("client", key)
    return record


def scoped(record, client=None):
    """Construct the short-lived game view used by an operation or ALAS binding."""
    view = copy.deepcopy(record)
    client = client or view.get("lastClient", "cn")
    check(client in PACKAGES, "请选择国服或美服。")
    package = PACKAGES[client]
    runtime = view["runtime"]
    runtime.update(package=package, component=package + "/com.manjuu.azurlane.MainActivity")
    view.update(copy.deepcopy(view["clients"][client]))
    view["enProfile"] = guest_profile(view, view.get("observer", {}).get("revision"))
    return view


def public(item, online=None):
    runtime = item["runtime"]
    client = item.get("lastClient", "cn")
    clients = {}
    for key, state in item["clients"].items():
        clients[key] = {
            "installed": state.get("installed"), "report": state.get("report"),
            "driverRefused": bool(state.get("driver_refusal")), "routingKnown": "null" in state,
            "null": bool(state.get("null")),
            "supported": key == "cn" or runtime.get("image_manifest_digest") == EN_IMAGE or mumu_angle.supported(item),
            "recover": PACKAGES[key] in item.get("systemAngle", {}).get("clients", []),
        }
    # The flat fields are a compatibility snapshot for already open v1 tabs.
    return {"id": item["id"], "kind": item["kind"], "name": item["name"],
            **({"sshPort": item["tunnel"]["port"]} if item.get("tunnel") else {}),
            "serial": runtime["serial"], "client": client, "clients": clients, **clients[client],
            "androidVersion": item.get("androidVersion", ""),
            "project": runtime.get("project_instance", ""), "distro": item.get("distro") or runtime.get("distro", ""),
            "pending": bool(item.get("pending")), "canBoot": item["kind"] != "adb",
            "online": online, "index": item.get("index"),
            "login": bool(item.get("login")), "loginClient": (item.get("login") or {}).get("client"),
            "managed": item.get("legacy") is not True}


class Library:
    def __init__(self, home):
        self.path = home / "devices.json"
        self.items = {}
        self.version = None
        self.mumu = []
        self.online = {}
        self.capabilities = None
        self.storage = None
        self.storage_id = ""
        if self.path.is_file():
            data, self.version = read_json(self.path, "设备库")
            check(data.get("schema") in (PREVIOUS, VERSION), "不支持此设备库版本。")
            for key, item in data["devices"].items():
                check(re.fullmatch("[0-9a-f]{16}", key) and item["id"] == key, "设备标识无效。")
                host.endpoint(item["runtime"]["serial"])
                self.items[key] = device_record(item)

    def save(self, item, *, remove=False):
        result = dict(self.items)
        if remove:
            result.pop(item["id"], None)
        else:
            result[item["id"]] = device_record(item)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with profile_lock(self.path):
            version = read_json(self.path, "设备库")[1] if self.path.exists() else None
            check(self.version == version, "设备库已被另一进程修改，请重新打开服务。")
            profiles.write_json(self.path, {"schema": VERSION, "devices": result})
            self.version = read_json(self.path, "设备库")[1]
        self.items = result

    def get(self, key, client=None):
        check(key in self.items, "没有找到所选模拟器，请重新选择。")
        return scoped(self.items[key], client)

    def by_address(self, address):
        return next((x for x in self.items.values() if x["runtime"]["serial"] == address), None)

    def legacy(self, directory, name):
        """Adopt the connection, never a legacy config's tasks, user data or account."""
        bundle, _ = Bundle.load(directory)
        manifest = read_json(directory / "manifest.json", "运行包")[0]
        if (bundle.backend == "unbound" or manifest.get("device_id")
                or self.by_address(bundle.serial) or bundle.backend not in ("redroid", "external-adb")):
            return
        runtime = read_json(bundle.runtime_path, "设备")[0]
        host.endpoint(bundle.serial)
        if bundle.backend == "redroid" and not runtime.get("project_instance"):
            return
        key = hashlib.sha256(str(directory).encode()).hexdigest()[:16]
        if key in self.items:
            return
        self.items[key] = device_record({
            "id": key, "name": runtime.get("project_instance") or name, "kind": "redroid" if bundle.backend == "redroid" else "adb",
            "runtime": runtime, "observer": manifest.get("observer", {}), "legacy": True,
            "pending": manifest.get("create_project", False),
        })

    def inventory(self, sources, distro="", reserved=()):
        self.capabilities = emulators.capabilities(sources, distro, reserved)
        return self.scan(sources)

    def scan(self, sources):
        try:
            self.mumu = emulators.mumu_list(emulators.mumu_manager(sources))
        except (ValueError, OSError):
            self.mumu = []
        devices = host.devices(sources.adb) if sources.adb else []
        self.online = {d["serial"]: d["state"] == "device" for d in devices}
        if self.capabilities:
            current = {p["name"]: p["state"] == "running" for p in self.capabilities["projects"]}
            for item in self.items.values():
                runtime = item["runtime"]
                if (item["kind"] == "redroid" and runtime.get("distro") == self.capabilities["distro"]
                        and runtime["project_instance"] in current):
                    self.online[runtime["serial"]] = current[runtime["project_instance"]]
        for record in self.mumu:
            if record["serial"]:
                self.online[record["serial"]] = record["online"]
        # A stopped MuMu normally omits adb_port. Match the saved machine
        # identity so its last successful check cannot make it look online.
        stopped = {(row["index"], row["created"]) for row in self.mumu
                   if not row["online"] and row.get("created")}
        for item in self.items.values():
            if host.NATIVE and item["kind"] == "kvm":
                serial = item["runtime"]["serial"]
                if serial not in self.online and serial.startswith("emulator-") and serial[9:].isdigit():
                    port = int(serial[9:])
                    if host.port_free(port) and host.port_free(port + 1):
                        self.online[serial] = False
            if item["kind"] == "mumu" and (item["index"], item.get("created")) in stopped:
                self.online[item["runtime"]["serial"]] = False
        known = {row["serial"] for row in devices}
        for serial in (self.capabilities or {}).get("published", []):
            if serial not in known:
                devices.append({"serial": serial, "state": "published"})
        return devices

    def public(self):
        keys = {x.get("index") for x in self.items.values() if x["kind"] == "mumu"}
        return {
            "machines": [public(x, self.online.get(x["runtime"]["serial"])) for x in self.items.values()],
            "candidates": [{key: row[key] for key in ("index", "name", "online", "serial", "version")}
                           for row in self.mumu if row["index"] not in keys and row["serial"]
                           and not self.by_address(row["serial"])],
            "platforms": self.capabilities,
            "storage": {"id": self.storage_id, "name": str(self.storage) if self.storage else ""},
        }

    def build(self, spec, sources, reserved, progress):
        check(sources.adb, "请先选择 ADB，或在软件设置中准备运行环境。")
        key = secrets.token_hex(8)
        storage = None
        if spec.folder and host.NATIVE:
            from .linux import locations
            storage = locations(sources.home).get(spec.folder)
            check(storage, "数据盘已变化，请重新检测。")
            storage.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif spec.folder:
            check(spec.folder == self.storage_id and self.storage, "目录已变化，请重新选择。")
            storage = self.storage
        name = profiles.label(spec.name)
        check(all(x["name"].casefold() != name.casefold() for x in self.items.values()), "设备名称已使用。")
        package = EN if spec.client == "en" else CN
        kind = spec.kind
        item = {"id": key, "name": name, "kind": kind, "observer": observer(sources)}
        if kind in ("adb", "mumu"):
            address = host.endpoint(spec.serial)
            if kind == "mumu":
                manager = emulators.mumu_manager(sources)
                row = next((r for r in emulators.mumu_list(manager) if r["index"] == spec.index), None)
                check(row and row["serial"] == address, "MuMu 端口已变化，请刷新后重新选择。")
                item.update(manager=str(manager), index=spec.index, created=row["created"], androidVersion=row.get("version", ""))
            runtime = host.external_config(address, sources.adb, package)
        elif kind in ("avd", "kvm"):
            check(package == CN or not (spec.game or spec.null), "当前 AVD 镜像缺少美服 ARM64 转译，请选转译镜像。")
            if kind == "kvm":
                if host.NATIVE:
                    import shutil
                    check(shutil.disk_usage(storage or sources.home).free >= 76800 << 20,
                          "64 GB 的 Android 用户磁盘初始化需要至少 75 GB 可用空间，请选择容量更大的数据盘。")
                emulators.prepare_kvm(sources, spec.distro, progress)
            item.update(emulators.avd_spec(sources, spec, key, reserved, storage))
            port = item["port"]
            address = f"emulator-{port}" if host.NATIVE or kind == "avd" else f"127.0.0.1:{port+1}"
            runtime = host.external_config(address, sources.adb, package)
            item["pending"] = True
        else:
            fresh = kind == "redroid"
            project = "alas-" + key if fresh else spec.project
            port = spec.port
            if fresh and not port:
                info = host.inspect_host(spec.distro, reserved)
                check(not info["error"], info["error"])
                port = info["port"]
            check(port and (not fresh or port not in reserved), "请检查设备端口是否已占用。")
            existing_native = None
            if host.NATIVE and not fresh:
                existing_native = next((row.get("dockerDigest") for row in
                                        (self.capabilities or {}).get("projects", []) if row["name"] == project), None)
            if not existing_native and (spec.image == "translated" or (spec.image == "auto" and package == EN)):
                check(sources.choices.get("enImage"), "请先选择美服 ARM64 转译镜像。")
                sources = replace(sources, artifact=Path(sources.choices["enImage"]))
                check(image_identity(sources.artifact)["manifest_digest"] == EN_IMAGE,
                      "此镜像缺少匹配的美服运行组件。")
            data_root = emulators.wsl_path(storage, spec.distro) if fresh and storage else None
            if host.NATIVE and fresh and not data_root:
                base = sources.home / "disks"
                base.mkdir(exist_ok=True, parents=True)
                data_root = str(base)
            runtime = host.project_config(sources, spec.distro, project, port, True,
                                          create=fresh, data_root=data_root)
            if existing_native:
                check(runtime.get("image_manifest_digest") == existing_native
                      and runtime.get("project_artifact_directory") is None,
                      "所选项目的镜像已变化，请重新检测。")
            runtime.update(package=package, component=package + "/com.manjuu.azurlane.MainActivity")
            item.update(kind="redroid", pending=fresh)
        check(not self.by_address(runtime["serial"]), "设备地址已存在，直接选择已有实例即可。")
        item["runtime"] = runtime
        return scoped(device_record(item))
