"""Trusted, host-side sources. No executable or local path comes from HTTP."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from ..console.files import Bundle, ConsoleError, check, read_json
from ..console.service import ROOT
from ..console.settings import Schema

CN = "com.bilibili.azurlane"
EN = "com.YoStarEN.AzurLane"
ANGLE = "org.chromium.angle"
OCI = "redroid-x86_64.oci"
MANAGER = ROOT / "scripts/windows/manage-redroid-wsl-local-dev.ps1"


def home_path() -> Path:
    if path := os.environ.get("ALAS_HOME"):
        return Path(path).expanduser().resolve()
    if sys.platform == "linux":
        return Path.home() / ".local/share/alas-headless"
    return (Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "ALAS-Headless").resolve()


def first_file(*values):
    for value in values:
        if value and Path(value).is_file():
            return Path(value).absolute()
    return None


def installed(root: Path):
    return all((root / item).is_file() for item in (
        "alas.py", "module/device/device.py", "config/template.json", "module/config/argument/args.json",
        "module/config/argument/menu.json", "module/config/i18n/zh-CN.json",
    )) and "semantic_adapter" in (root / "module/device/device.py").read_text(encoding="utf-8-sig")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def observer_identity(apk: Path):
    """Read the driver revision from the selected observer, never guess the base ANGLE revision."""
    try:
        with ZipFile(apk) as archive:
            for name in ("lib/x86_64/libGLESv2_angle.so", "lib/x86_64/libGLESv2_alasx.so"):
                if name not in archive.namelist() or archive.getinfo(name).file_size > 180 << 20:
                    continue
                binary = archive.read(name)
                if b"alas-headless.observer/v1" not in binary or b"alas.g3." not in binary:
                    continue
                revisions = set(re.findall(rb"(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])", binary))
                if len(revisions) == 1:
                    return {"revision": revisions.pop().decode("ascii"), "sha256": digest(apk)}
    except (BadZipFile, OSError, RuntimeError):
        pass
    raise ConsoleError("无法识别无渲染组件。请选择带 Unity 状态读取能力的 x86_64 AngleLibraries APK。")


def image_identity(directory):
    metadata, _ = read_json(directory / (OCI + "-build.json"), "Redroid 镜像说明")
    archive = directory / (OCI + ".tar")
    check(metadata.get("schema") == "alas-headless.redroid-oci-build/v1"
          and metadata.get("abi") == "x86_64" and metadata.get("architecture") == "amd64"
          and metadata.get("game_artifact_included") is False and metadata.get("game_delivery") == "external-install"
          and re.fullmatch(r"sha256:[0-9a-f]{64}", str(metadata.get("manifest_digest")))
          and isinstance(metadata.get("archive"), dict)
          and re.fullmatch(r"[0-9a-f]{64}", str(metadata["archive"].get("sha256")))
          and archive.is_file() and archive.stat().st_size == metadata["archive"].get("bytes"),
          "镜像不完整。请在同一文件夹中提供 x86_64 OCI 归档和对应的构建说明。")
    return metadata


def server_choices(root: Path | None, client="cn"):
    choices = [{"id": "disabled", "label": "沿用游戏当前区服"}]
    if root:
        schema = Schema.load(root)
        ids = schema.args.get("Alas", {}).get("Emulator", {}).get("ServerName", {}).get("option", [])
        labels = schema.translations.get("Emulator", {}).get("ServerName", {})
        for key in ids:
            prefixes = ("en-",) if client == "en" else ("cn_android-", "cn_ios-", "cn_channel-")
            if not isinstance(key, str) or not key.startswith(prefixes):
                continue
            label = labels.get(key)
            if isinstance(label, str) and label.strip():
                choices.append({"id": key, "label": label.strip()})
    return choices


def server_label(label):
    return re.sub(r"^\[[^]]+\]\s*", "", label).strip()


def local_pick(kind):
    """Run on the desktop hosting the loopback service. Only report opaque selection to the page."""
    import subprocess

    # A short-lived child keeps GUI resources off the ASGI pool, particularly on Windows.
    worker = ROOT / "scripts/python/choose_alas_source.py"
    result = subprocess.run([sys.executable, "-B", str(worker), kind], cwd=ROOT,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=300,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    check(result.returncode == 0, "无法打开本机选择窗口，请检查本机图形桌面及 Python 的 Tk 组件。")
    text = result.stdout.decode("utf-8").strip()
    if not text:
        return None
    path = Path(text)
    portable = str(path).replace("\\", "/")
    wsl = kind in ("kvm", "folder") and portable.casefold().startswith(("//wsl.localhost/", "//wsl$/"))
    check(path.is_absolute() and (wsl or not portable.startswith("//")), "请选择本机路径")
    return path.resolve()


@dataclass
class Sources:
    home: Path
    choices: dict
    root: Path | None = None
    python: Path | None = None
    adb: Path | None = None
    artifact: Path | None = None
    observer: Path | None = None
    driver: str = ""
    observer_sha: str = ""
    game: Path | None = None
    mirror: Path | None = None

    @classmethod
    def discover(cls, home, choices, seed=None, *, desktop=None):
        resources = home / "runtime"
        if sys.platform == "linux" and (resources / "translated" / (OCI + "-build.json")).is_file():
            choices = {"enImage": str(resources / "translated"), **choices}
        bundled = ROOT / "runtime"
        obj = cls(home, choices)
        manifest, runtime = {}, {}
        if seed:
            try:
                bundle, _ = Bundle.load(seed)
                manifest = read_json(seed / "manifest.json", "实例")[0]
                runtime = read_json(bundle.runtime_path, "运行时配置")[0]
                info = manifest.get("observer", {})
                if re.fullmatch(r"[a-z0-9A-Z._-]+\.apk", info.get("file") or ""):
                    obj.observer = first_file(seed / info["file"])
                    obj.observer_sha = info.get("sha256", "")
                obj.driver = info.get("revision", "")
            except (OSError, ValueError, TypeError, KeyError):
                pass
        for path in (resources / "alas", bundled / "alas", manifest.get("alas_root")):
            if path and installed(Path(path)):
                obj.root = Path(path).resolve()
                break
        obj.python = first_file(resources / ("python/bin/python" if sys.platform == "linux" else "python/Scripts/python.exe"), bundled / "python/python.exe",
                                bundled / "python/Scripts/python.exe", manifest.get("python"))
        if desktop:
            obj.python = first_file(resources / "worker/python.exe")
        candidates = [choices.get("adb"), runtime.get("adb"), resources / "linux-sdk/platform-tools/adb",
                      resources / "platform-tools/adb", bundled / "platform-tools/adb.exe"]
        if choices.get("sdk"):
            candidates.insert(1, Path(choices["sdk"]) / "platform-tools/adb.exe")
        for env in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
            if os.environ.get(env):
                candidates.append(Path(os.environ[env]) / ("platform-tools/adb" if sys.platform == "linux" else "platform-tools/adb.exe"))
        if sys.platform == "linux":
            for folder in (Path.home() / "Android/Sdk", Path.home() / "Android/sdk", Path("/opt/android-sdk")):
                candidates.append(folder / "platform-tools/adb")
        if os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk/platform-tools/adb.exe")
        if obj.python:
            candidates.append(obj.python.parent.parent / "Lib/site-packages/adbutils/binaries/adb.exe")
        obj.adb = first_file(*candidates, shutil.which("adb"))
        if not obj.adb:
            from .emulators import mumu_manager
            if manager := mumu_manager(obj):
                obj.adb = first_file(manager.parent / "adb.exe")
        for raw in (choices.get("image"), runtime.get("project_artifact_directory"), resources / "redroid",
                    bundled / "redroid", ROOT.parent / "AzurLaneAutoScript-Headless-localdata/redroid-x86_64-candidates/current"):
            if raw and (Path(raw) / (OCI + "-build.json")).is_file():
                obj.artifact = Path(raw).resolve()
                break
        manual = first_file(choices.get("observer"))
        if desktop:
            row = desktop["android"]["angle-null-x86_64.apk"]
            obj.observer = first_file(bundled / row["file"])
            obj.driver, obj.observer_sha = desktop["driver"], row["sha256"]
        elif manual:
            obj.observer = manual
            obj.driver, obj.observer_sha = choices["driver"], choices["observer_sha"]
        elif not obj.observer:
            obj.observer = first_file(resources / "AngleLibraries.apk", bundled / "AngleLibraries.apk")
            if obj.observer:
                identity = observer_identity(obj.observer)
                obj.driver, obj.observer_sha = identity["revision"], identity["sha256"]
        obj.game = first_file(choices.get("game"), resources / "AzurLane.apk", bundled / "AzurLane.apk")
        winget = Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft/WinGet/Packages"
        obj.mirror = first_file(choices.get("mirror"), resources / "scrcpy-win64-v5.1/scrcpy.exe",
                                bundled / "scrcpy/scrcpy.exe", shutil.which("scrcpy"),
                                *winget.glob("Genymobile.scrcpy*/**/scrcpy.exe"))
        return obj

    def public(self):
        image = False
        if self.artifact:
            try:
                image_identity(self.artifact)
                image = True
            except (OSError, ValueError):
                pass
        return {
            "linux": sys.platform == "linux", "alas": bool(self.root), "python": bool(self.python), "adb": bool(self.adb),
            "image": image, "observer": bool(self.observer and self.driver),
            "game": bool(self.game), "mirror": bool(self.mirror),
            "servers": server_choices(self.root),
            "enServers": server_choices(self.root, "en"),
            "powershell": bool(shutil.which("pwsh.exe")),
            "files": {key: value.name for key, value in (
                ("game", self.game), ("image", self.artifact), ("observer", self.observer),
                ("adb", self.adb), ("mirror", self.mirror),
            ) if value},
        }
