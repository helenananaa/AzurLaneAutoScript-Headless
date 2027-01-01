"""Offline desktop runtime, with a recoverable swap of application-owned files only."""
from __future__ import annotations

import json
import os
import re
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import mkdtemp
from zipfile import BadZipFile, ZipFile

from ..config_sync import lock_scheduler
from ..console.files import ConsoleError, check, read_json
from ..console.service import ROOT
from . import install, mumu_angle, profiles, sources

ARCHIVE = "runtime-windows-x64.zip"
RECEIPT = "desktop-runtime.json"
JOURNAL = "desktop-transaction.json"
# No profile, log, deploy.yaml, scheduler lock, receipt or account folder is swapped.
UNITS = ("worker", "alas/module", "alas/campaign", "alas/deploy", "alas/alas.py", "alas/LICENSE",
         "alas/config/template.json", "alas/config/deploy.template.yaml")
ANDROID = {"angle-null-x86_64.apk": ("AngleLibraries.apk", mumu_angle.HOST_SHA),
           "mumu-arm64-egl.so": (mumu_angle.GUEST_FILE, mumu_angle.GUEST_SHA)}


def _safe(base: Path, relative: str):
    path = base / relative
    check(path.resolve() == path, "运行环境目录已重定向，未执行更新。")
    return path


def _verified(path, row):
    check(path.is_file() and path.stat().st_size == row["size"] and sources.digest(path) == row["sha256"],
          f"内置组件 {path.name} 校验失败，请重新下载完整桌面版。")


def verify(payload, expected):
    manifest = _safe(payload, "components.json")
    check(manifest.is_file() and sources.digest(manifest) == expected, "内置组件清单已变化，请重新安装桌面版。")
    doc = read_json(manifest, "内置组件清单")[0]
    check(doc["schema"] == "alas-headless.components/v1" and doc["platform"] == "windows-x64"
          and re.fullmatch(r"\d+\.\d+\.\d+", doc["version"]) and re.fullmatch("[a-f0-9]{40}", doc["driver"])
          and doc["runtime"]["file"] == ARCHIVE and doc["android"].keys() == ANDROID.keys(),
          "桌面组件版本不匹配。")
    for asset, (relative, sha) in ANDROID.items():
        row = doc["android"][asset]
        check(row["file"] == relative and row["sha256"] == sha, "内置 Android 组件版本不匹配。")
        _verified(_safe(payload, relative), row)
    check(sources.digest(_safe(payload, "THIRD-PARTY-NOTICES.txt")) == doc["noticesSha256"],
          "桌面组件许可文件校验失败，请重新安装。")
    patch, commit = install.checked_patch()
    check(doc["runtime"]["upstream"] == commit and doc["runtime"]["patchSha256"] == sources.digest(patch),
          "运行环境与适配补丁版本不一致。")
    _verified(_safe(payload, ARCHIVE), doc["runtime"])
    return doc


def unpack(archive, target):
    """Read only a verified runtime. Reject aliases, redirects and unowned destinations."""
    seen = set()
    with ZipFile(archive) as z:
        for entry in z.infolist():
            name = entry.filename
            parts = PurePosixPath(name).parts
            check(name == entry.orig_filename and name.casefold() not in seen and "\\" not in name
                  and not entry.is_dir() and (entry.external_attr >> 28) in (0, 8)
                  and all(part not in {"", ".", ".."} and not part.endswith((" ", ".")) and ":" not in part
                          and not PureWindowsPath(part).is_reserved() for part in name.split("/"))
                  and any(name == unit or name.startswith(unit + "/") for unit in UNITS),
                  "运行包包含无效路径，未安装。")
            seen.add(name.casefold())
            path = target.joinpath(*parts)
            path.parent.mkdir(exist_ok=True, parents=True)
            with z.open(entry) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, length=1 << 20)


def _intact(runtime, archive):
    # The index comes from the already verified package, never from a writable receipt.
    with ZipFile(archive) as z:
        index = json.loads(z.read("worker/desktop-index.json"))
        check(set(index) | {"worker/desktop-index.json"} == set(z.namelist()), "运行包目录不完整。")
        sizes = {e.filename: e.file_size for e in z.infolist()}
    # Windows antivirus may take minutes to re-open every worker module. The
    # archive is always hashed. Check installed names and sizes by enumeration,
    # then rehash changed files and the entry points before allowing execution.
    installed_at = (runtime / RECEIPT).stat().st_mtime_ns

    def check_tree(name):
        with os.scandir(runtime / name) as files:
            for entry in files:
                relative = name + "/" + entry.name
                stat = entry.stat(follow_symlinks=False)
                check(not getattr(stat, "st_file_attributes", 0) & 1024 and not entry.is_symlink(),
                      "组件路径被重定向，请先移出重定向目录。")
                if entry.is_dir(follow_symlinks=False):
                    if not check_tree(relative):
                        return False
                elif relative in index:
                    if not valid(relative, stat):
                        return False
                elif entry.name.lower().endswith((".py", ".pyd", ".pyw", ".dll", ".pth", ".exe")):
                    return False
        return True

    def valid(name, stat):
        expected = index.pop(name)
        return (stat.st_size == sizes[name] and
                (stat.st_mtime_ns <= installed_at and name not in {"worker/python.exe", "alas/alas.py"}
                 or sources.digest(runtime / name) == expected))

    for unit in UNITS:
        path = _safe(runtime, unit)
        if unit in index:
            if not valid(unit, path.stat()):
                return False
        elif not check_tree(unit):
            return False
    return not index


def _validate(root):
    check(sources.installed(root / "alas"), "内置 ALAS 文件不完整。")
    install.checked_patch(installed_source=root / "alas")
    install.check_worker(root / "worker/python.exe")


@contextmanager
def _exclusive(runtime):
    with ExitStack() as stack:
        # Existing workers take these same owner locks, including after a UI crash.
        paths = [_safe(runtime, ".desktop-owner"), *sorted((runtime / "alas").glob(".scheduler-*.owner"))]
        for path in paths:
            try:
                check(path.resolve() == path, "调度锁目录异常。")
                lock_scheduler(stack.enter_context(path.open("a+b")))
            except OSError as exc:
                raise ConsoleError("调度器或另一桌面版正在使用此运行环境，请停止后重试。") from exc
        yield


def _manifests(home):
    config = _safe(home, "config")
    for path in sorted(config.glob("*/manifest.json")):
        key = path.parent.name
        if not re.fullmatch("[0-9a-f]{16}", key):
            continue
        check(path.resolve() == path, "模板目录已重定向，未迁移。")
        try:
            data = read_json(path, "模板清单")[0]
        except ConsoleError:
            # Workspace reports this particular template independently.
            continue
        if (data.get("schema") == "alas-headless.task-profile/v2" and data.get("scheduler_config") == "alas_" + key
                and Path(data.get("alas_root", "")) == home / "runtime/alas"):
            yield key, data


def _migrations(home, doc):
    """Refresh owned launch metadata, keeping the selected device and server intact."""
    from . import mumu_update
    worker = str(home / "runtime/worker/python.exe")
    current = {"revision": doc["driver"], "sha256": mumu_angle.HOST_SHA}
    changes = {}
    for key, data in _manifests(home):
        base = f"config/{key}/"
        updated = dict(data, python=worker)
        old = data.get("observer") or {}
        if (isinstance(data.get("machine"), dict) and data["machine"].get("kind") == "mumu"
                and old.get("sha256") in mumu_update.HOSTS | {mumu_angle.HOST_SHA}):
            try:
                runtime = read_json(_safe(home, base + "runtime.json"), "设备配置")[0]
                record = mumu_update.target(home, data, runtime)
            except ConsoleError:
                # An offline, moved or incomplete device must not block other profiles.
                record = None
            if record:
                if runtime.get("package") == sources.CN:
                    updated["observer"] = current
                elif data.get("scheduler_en_restart_profile") == "en-profile.json":
                    path = _safe(home, base + "en-profile.json")
                    if path.is_file():
                        en = read_json(path, "美服启动配置")[0]
                        hashes = en.get("hashes", {})
                        if (en.get("mumu") == {k: record[k] for k in ("index", "created")}
                                and en.get("serial") == runtime["serial"] and en.get("config") == data["scheduler_config"]
                                and en.get("driver_revision") == old.get("revision") and hashes.get("angle") == old["sha256"]
                                and hashes.get("guest_egl") in mumu_update.GUESTS | {
                                    mumu_angle.RESTORE_ONLY_SHA, mumu_angle.GUEST_SHA}):
                            updated["observer"] = current
                            new = dict(en, driver_revision=doc["driver"], hashes=dict(
                                hashes, angle=mumu_angle.HOST_SHA, guest_egl=mumu_angle.GUEST_SHA))
                            if new != en:
                                changes[base + "en-profile.json"] = new
        if updated != data:
            changes[base + "manifest.json"] = updated
    return changes


def _unit(home, relative):
    check(relative in ("runtime/" + unit for unit in (*UNITS, RECEIPT)) or
          re.fullmatch(r"config/[a-f0-9]{16}/(manifest|en-profile)\.json", relative), "运行环境恢复记录异常。")
    return _safe(home, relative)


def _rollback(home):
    journal = _safe(home, "runtime/" + JOURNAL)
    if not journal.exists():
        return
    tx = read_json(journal, "运行环境恢复记录")[0]
    check(re.fullmatch(r"\.update-[a-z0-9_]{8}", tx["stage"]), "更新暂存目录异常。")
    stage = _safe(home, "runtime/" + tx["stage"])
    check(stage.is_dir(), "无法定位更新备份，请保留实例库并修复安装。")
    for relative in reversed(tx["units"]):
        dst = _unit(home, relative)
        new, old = _safe(stage / "next", relative), _safe(stage / "old", relative)
        if not new.exists() and dst.exists():
            dst.rename(new)
        if old.exists():
            old.rename(dst)
    journal.unlink()


def _swap(home, stage, units):
    journal = home / "runtime" / JOURNAL
    profiles.write_json(journal, {"stage": stage.name, "units": units})
    try:
        for relative in units:
            dst, old = _unit(home, relative), stage / "old" / relative
            if dst.exists():
                old.parent.mkdir(parents=True, exist_ok=True)
                dst.rename(old)
            dst.parent.mkdir(parents=True, exist_ok=True)
            (stage / "next" / relative).rename(dst)
        _validate(home / "runtime")
        journal.unlink()
    except BaseException:
        _rollback(home)
        raise


def deploy(home, payload, expected, *, repair=False):
    home = home.resolve()
    runtime = _safe(home, "runtime")
    runtime.mkdir(parents=True, exist_ok=True)
    doc = verify(payload, expected)
    with _exclusive(runtime):
        _rollback(home)
        receipt = _safe(runtime, RECEIPT)
        worker = _safe(runtime, "worker")
        alas = _safe(runtime, "alas")
        before = read_json(receipt, "桌面运行环境")[0] if receipt.exists() else {}
        check(not worker.exists() or before.get("schema") == "alas-headless.desktop-runtime/v1",
              "已有非托管 worker 目录，请移出后重试。")
        check(before or not alas.exists() or sources.installed(alas) or not any(alas.iterdir()),
              "已有未识别的 ALAS 目录，未替换，请先备份并移出。")
        wanted = {"schema": "alas-headless.desktop-runtime/v1", "version": doc["version"], "manifest": expected}
        changed = _migrations(home, doc)
        if not repair and wanted == before and not changed:
            try:
                if _intact(runtime, payload / ARCHIVE):
                    return doc
            except OSError:
                pass  # Restore a missing interpreter or damaged ALAS from the verified local payload.
        stage = Path(mkdtemp(prefix=".update-", dir=runtime))
        try:
            next_root = stage / "next"
            unpack(payload / ARCHIVE, next_root / "runtime")
            _validate(next_root / "runtime")
            _safe(alas, "assets").mkdir(parents=True, exist_ok=True)
            units = ["runtime/" + name for name in UNITS]
            for name, data in changed.items():
                (next_root / name).parent.mkdir(parents=True, exist_ok=True)
                profiles.write_json(next_root / name, data)
                units.append(name)
            profiles.write_json(next_root / "runtime" / RECEIPT, wanted)
            _swap(home, stage, [*units, "runtime/" + RECEIPT])
            # Preserve a pre-0.2 installation or custom files on the first migration.
            if not before and (stage / "old").is_dir():
                (stage / "old").rename(runtime / ("pre-desktop-" + stage.name[8:]))
            return doc
        finally:
            if not (runtime / JOURNAL).exists():
                shutil.rmtree(stage, ignore_errors=True)


def activate(home, *, repair=False):
    anchor = ROOT / "python/alas_headless/_desktop_build.py"
    check(anchor.is_file(), "缺少完整桌面组件，请重新安装。")
    from .._desktop_build import COMPONENTS_SHA256
    try:
        return deploy(home, ROOT / "runtime", COMPONENTS_SHA256, repair=repair)
    except (OSError, KeyError, BadZipFile, TypeError, ValueError) as exc:
        raise ConsoleError(f"部署运行组件失败，请检查磁盘空间和文件占用，再重新启动。{exc}") from exc
