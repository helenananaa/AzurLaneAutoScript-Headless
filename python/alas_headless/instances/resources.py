"""Transfer public Azur Lane resources between two matching local installs."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from uuid import uuid4

from ..console.files import ConsoleError, check
from . import device
from .packages import version
from .sources import CN, EN

METADATA = re.compile(r"(?:hashes[-\w]*\.csv|version[-\w]*\.txt)")
TREES = ("AssetBundles", "il2cpp")


def inspect_archive(path, *, include_manifest=False):
    """Verify the exact data subset before letting the guest unpack it."""
    roots, seen, size = set(), set(), 0
    files = []
    with tarfile.open(path, mode="r:") as source:
        for member in source:
            p = PurePosixPath(member.name)
            check(not p.is_absolute() and p.parts and ".." not in p.parts and "\\" not in member.name
                  and member.name.rstrip("/") == str(p) and (member.isfile() or member.isdir())
                  and not any(ord(ch) < 32 for ch in member.name)
                  and (p.parts[0] in TREES or (len(p.parts) == 1 and METADATA.fullmatch(p.name)))
                  and p not in seen, "资源包包含非公共文件、重复路径或链接，未导入。")
            seen.add(p)
            roots.add(p.parts[0])
            size += member.size
            if include_manifest and member.isfile():
                files.append(f"{member.size} {member.name}".encode("utf-8"))
    check({"AssetBundles", "hashes.csv", "version.txt"} <= roots, "来源资源不完整，请先更新游戏。")
    if include_manifest:
        return sorted(roots), size, hashlib.sha256(b"\n".join(sorted(files)) + b"\n").hexdigest()
    return sorted(roots), size


def _identity(backend):
    apk = device.package_path(backend, backend.package)
    check(apk, "请先在两个实例中安装相同版本的游戏。")
    sha = backend._adb("resource-apk", ("shell", "sha256sum", apk), timeout_seconds=150)
    app = backend._adb("resource-abi", ("shell", "dumpsys", "package", backend.package))
    abi = re.search(r"\bprimaryCpuAbi=(\S+)", app.stdout)
    check(sha.succeeded and app.succeeded and abi and re.match("[a-f0-9]{64} ", sha.stdout),
          "无法确认游戏包或架构。")
    return backend.package, version(backend), abi[1], sha.stdout.split()[0]


def _shell(backend, command, timeout=60):
    output = backend._adb("resource-files", ("shell", command), timeout_seconds=timeout, mutating=True)
    check(output.succeeded, "无法访问游戏公共资源，检查设备存储权限、剩余空间和下载进度。")
    return output.stdout.strip()


def _stream(backend, argv, *, progress, size, **kwargs):
    command = [str(backend.adb), "-P", str(backend.adb_server_port), "-s", backend.serial, *argv]
    file = kwargs["stdout"]
    # Read progress from the inherited file offset. Avoid buffering archives
    # in memory or relaying binary game data through the WebUI.
    with subprocess.Popen(command, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kwargs) as process:
        last, changed = 0, time.monotonic()
        try:
            while process.poll() is None:
                try:
                    process.wait(1.5)
                    break
                except subprocess.TimeoutExpired:
                    offset = Path(file.name).stat().st_size
                    if offset > last:
                        last, changed = offset, time.monotonic()
                        progress(f"导出公共资源 · {offset / (1 << 30):.1f} / {size / (1 << 30):.1f} GB")
                    check(time.monotonic() - changed < 300, "文件传输长时间没有进展，请检查设备后再试。")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        check(not process.returncode, "传输中断，请检查设备连接和存储空间。原有游戏数据保持不变。")


def _owner(backend):
    package = backend.package
    rows = _shell(backend, f"pm list packages -U {package}")
    identity = re.search(r"(?m)^package:" + re.escape(package) + r" uid:(1[0-9]{4})$", rows)
    check(identity, "无法确认目标游戏的应用身份。")
    if _shell(backend, "id -u") == "0":
        return "", identity[1]
    check(_shell(backend, "su 0 id -u 2>/dev/null || echo missing") == "0",
          "目标实例需要 Android Root 权限来设置公共资源的属主。请先打开 Root 并重启。")
    return "su 0 ", identity[1]


def _apply_owner(backend, prefix, uid, internal):
    # Android 12L toybox find -exec ... + exceeds ARG_MAX on a full game.
    # Use NUL-delimited, bounded batches for arbitrary public asset names.
    _shell(backend, f"set -o pipefail && {prefix}chown -R {uid}:1078 {internal}"
                    f" && {prefix}find {internal} -type d -print0 | {prefix}xargs -0 -n 96 chmod 2770"
                    f" && {prefix}find {internal} -type f -print0 | {prefix}xargs -0 -n 96 chmod 0660", timeout=300)


def _verify_files(backend, folder, expected):
    # Check every relative path and byte count, without printing the user's
    # directory tree, streaming it to the WebUI or reading account files.
    command = (f"cd {folder} && set -o pipefail"
               " && find AssetBundles il2cpp hashes*.csv version*.txt -type f -print0"
               " | xargs -0 -n 96 stat -c '%s %n' | LC_ALL=C sort | sha256sum")
    result = _shell(backend, command, timeout=300)
    check(result.split() == [expected, "-"], "目标资源文件名或大小与来源不符，原有游戏数据未切换。")


def _blocks(archive, limit=384 << 20):
    """Group complete tar members so each Android extraction can acknowledge success."""
    start = end = 0
    with tarfile.open(archive, mode="r:") as source:
        for entry in source:
            next_end = entry.offset_data + ((entry.size + 511) // 512) * 512
            if entry.offset > start and next_end - start > limit:
                yield start, entry.offset
                start = entry.offset
            end = next_end
    if end > start:
        yield start, end


def _send_block(backend, folder, path, checksum, scratch, progress, upload=None):
    """Only retry the current, private stage. Never retry the final resource switch."""
    remote = scratch + "/block.tar"
    for attempt in range(3):
        if attempt:
            time.sleep(attempt)
            check(not device.current_pid(backend), "目标游戏已启动，已停止导入。")
            # Both directories have the same fresh random nonce. A different
            # guest on this ADB port must never receive a retry.
            _shell(backend, f"test -d {folder} && test -d {scratch} && test ! -L {remote}")
            progress(f"重新传输当前分段 · 第 {attempt} 次")
        sent = (upload(path, remote) if upload else backend._adb(
            "resource-chunk", ("push", str(path), remote), timeout_seconds=180, mutating=True).succeeded)
        # A timeout can also mean the host missed the final acknowledgement.
        # Verify the bytes already on the guest before retransmitting them.
        result = backend._adb("resource-verify", ("shell", "sha256sum", remote), timeout_seconds=120)
        if not result.succeeded or result.stdout.split() != [checksum, remote]:
            failure = ("无法校验目标分段。请检查目标的存储权限和剩余空间。" if sent else
                       "ADB 传输中断，请检查目标设备和存储空间。")
            continue
        result = backend._adb("resource-expand", ("shell", f"cd {folder} && tar -xomf {remote}"),
                              timeout_seconds=300, mutating=True)
        if result.succeeded:
            return
        failure = "目标解包失败，请检查 Android 空间和公共目录权限。"
    raise ConsoleError(failure)


def _discard_stage(backend, path):
    """Remove only transfer scratch, never a backup or an existing game directory."""
    allowed = (r"(?:/sdcard/Android/data/" + re.escape(backend.package)
               + r"/files/\.alas-new-|/data/local/tmp/alas-assets-)[a-f0-9]{32}")
    check(backend.package in (CN, EN) and re.fullmatch(allowed, path), "无法核对待清理的传输目录。")
    # Large trees can outlive a single ADB request. Recheck the exact
    # generated directory before attempting another cleanup.
    for _ in range(2):
        result = backend._adb("resource-cleanup", ("shell", f"test ! -L {path} && rm -rf {path} && test ! -e {path}"),
                              timeout_seconds=180, mutating=True)
        if result.succeeded:
            return
        status = backend._adb("resource-scratch-status",
                              ("shell", f"if test -d {path} && test ! -L {path}; then echo present; "
                                        f"elif test ! -e {path}; then echo removed; fi"))
        if status.succeeded and status.stdout.strip() == "removed":
            return
        if not status.succeeded or status.stdout.strip() != "present":
            break
    raise ConsoleError(f"临时目录清理未确认，请检查 Android 空间。目录为 {path}。")


def _receive(backend, archive, folder, owner, progress, expected, upload=None):
    # Windows adb shell treats 0x1a as EOF. On newer adbd, exec-in may also
    # finish without delivering the last bytes. Use the binary sync service
    # and require verification and a remote exit code for every tar block.
    check(re.fullmatch(r"/sdcard/Android/data/" + re.escape(backend.package)
                       + r"/files/\.alas-new-[a-f0-9]{32}", folder), "资源暂存位置无效。")
    size = archive.stat().st_size
    block = archive.parent / "block.tar"
    # ADB sync can fail to relabel a large file on emulated app storage.
    # Use shell-owned temporary storage for the block, never an app directory.
    scratch = "/data/local/tmp/alas-assets-" + folder[-32:]
    _shell(backend, "mkdir " + scratch)
    try:
        with archive.open("rb") as stream:
            for start, end in _blocks(archive):
                progress(f"导入公共资源 · {start / (1 << 30):.1f} / {size / (1 << 30):.1f} GB")
                sha = hashlib.sha256()
                stream.seek(start)
                with block.open("wb") as out:
                    while stream.tell() < end:
                        chunk = stream.read(min(1 << 20, end - stream.tell()))
                        check(chunk, "导出的资源数据不完整。")
                        sha.update(chunk)
                        out.write(chunk)
                    sha.update(bytes(1024))
                    out.write(bytes(1024))
                _send_block(backend, folder, block, sha.hexdigest(), scratch, progress, upload)
    finally:
        _discard_stage(backend, scratch)
    progress("核对全部公共文件的名称和大小")
    _verify_files(backend, folder, expected)
    check(owner == _owner(backend), "目标应用已变化，未写入游戏资源。")
    prefix, uid = owner
    internal = "/data/media/0" + folder.removeprefix("/sdcard")
    check(_shell(backend, f"{prefix}realpath {internal}") == internal, "无法确认资源路径。")
    # Android grants the app, not the shell that ran tar, access to this tree.
    # Change only the verified new staging directory, never the existing userdata.
    progress("检查游戏资源完整性与应用权限")
    _apply_owner(backend, prefix, uid, internal)
    check(_shell(backend, f"{prefix}stat -c '%u:%g:%a' {internal}/hashes.csv") == f"{uid}:1078:660",
          "游戏无法访问导入的资源，请检查 Android 文件权限。")


def copy_resources(origin, target, progress, *, upload=None):
    check(origin.serial != target.serial and origin.package == target.package and target.package in (CN, EN),
          "请从另一台设备选择相同的游戏客户端。")
    check(not device.current_pid(target), "请先关闭目标设备中的游戏。")
    progress("核对两个游戏客户端的版本、签名和架构")
    identity = _identity(origin)
    check(identity == _identity(target), "两个实例的游戏包、版本或架构不一致，请先从来源设备安装游戏。")
    owner = _owner(target)
    root = f"/sdcard/Android/data/{target.package}/files"
    metadata = "sha256sum hashes*.csv version*.txt"
    before = _shell(origin, f"cd {root} && {metadata}")
    check(before and all(re.fullmatch(r"\w{64}\s+(hashes[-\w]*\.csv|version[-\w]*\.txt)", row)
                         for row in before.splitlines()), "资源清单格式不完整。")
    amount = _shell(origin, f"cd {root} && du -sk AssetBundles il2cpp", 180)
    needed = sum(int(line.split()[0]) for line in amount.splitlines()) * 1024
    check(needed > 0, "没有可复制的资源。")
    free = _shell(target, "df -k /data | tail -n 1").split()
    check(len(free) > 3 and free[3].isdigit() and int(free[3]) * 1024 > needed + (1 << 30),
          "目标实例空间不足，请先清理磁盘或重新选择设备。")
    with tempfile.TemporaryDirectory(prefix="alas-assets-") as folder:
        check(shutil.disk_usage(folder).free > needed + (2 << 30), "本机临时磁盘空间不足。")
        progress(f"导出公共资源 · 约 {needed / (1 << 30):.1f} GB，不含账号数据")
        archive = Path(folder) / "resources.tar"
        with archive.open("xb") as stream:
            _stream(origin, ["exec-out", f"cd {root} && tar -cf - AssetBundles il2cpp hashes*.csv version*.txt"],
                    stdin=subprocess.DEVNULL, stdout=stream, progress=progress, size=needed)
        check(before == _shell(origin, f"cd {root} && {metadata}"), "来源正在更新游戏，完成后请重试。")
        progress("检查资源目录和文件清单")
        try:
            names, total, file_list = inspect_archive(archive, include_manifest=True)
        except tarfile.TarError as exc:
            raise ConsoleError("资源归档不完整，请检查来源设备权限。") from exc
        check(total > 0 and identity == _identity(target) and not device.current_pid(target), "目标设备发生变化。")
        nonce = uuid4().hex
        stage, backup = f".alas-new-{nonce}", f".alas-before-{nonce}"
        prefix, uid = owner
        # On a fresh install Android may not have created the external app
        # directory yet. Only initialise a missing directory, never chown the
        # user's existing data or recurse through any existing resource tree.
        for path in (root.removesuffix("/files"), root):
            if _shell(target, f"if test -d {path}; then echo exists; fi") != "exists":
                internal = "/data/media/0" + path.removeprefix("/sdcard")
                _shell(target, f"mkdir {path}")
                check(_shell(target, f"{prefix}realpath {internal}") == internal, "游戏目录异常。")
                _shell(target, f"{prefix}chown {uid}:1078 {internal} && {prefix}chmod 2770 {internal}")
        _shell(target, f"cd {root} && mkdir {stage} {backup}")
        progress(f"导入 {total / (1 << 30):.1f} GB 公共资源")
        internal = "/data/media/0" + root.removeprefix("/sdcard")
        check(_shell(target, f"{prefix}realpath {internal}") == internal, "无法确认目标游戏资源目录。")
        committed, moved = [], []

        def move(source, folder):
            # A game-created il2cpp directory can be 2750. Moving it changes
            # its parent link, which the Android shell group cannot update.
            _shell(target, f"{prefix}mv {internal}/{source} {internal}/{folder}")

        try:
            _receive(target, archive, f"{root}/{stage}", owner, progress, file_list, upload)
            check(before == _shell(target, f"cd {root}/{stage} && {metadata}"), "目标资源校验不一致。")
            check(not device.current_pid(target), "目标游戏已启动，未切换资源。")
            progress("保存原资源并切换新版本")
            existing = _shell(target, f"cd {root} && for n in AssetBundles il2cpp hashes*.csv version*.txt; "
                                      'do if test -e "$n"; then echo "$n"; fi; done')
            previous = existing.splitlines()
            check(all(name in TREES or METADATA.fullmatch(name) for name in previous),
                  "旧资源文件名无法核对，未替换。")
            check(_owner(target) == owner and not device.current_pid(target), "目标游戏发生变化，未替换。")
            for name in previous:
                move(name, backup + "/")
                moved.append(name)
            for name in names:
                move(f"{stage}/{name}", "")
                committed.append(name)
            check(before == _shell(target, f"cd {root} && {metadata}"), "公共资源校验失败。")
        except BaseException:
            for name in reversed(committed):
                move(name, stage + "/")
            for name in reversed(moved):
                move(f"{backup}/{name}", "")
            raise
        finally:
            try:
                _discard_stage(target, f"{root}/{stage}")
            finally:
                if not moved:
                    target._adb("resource-empty-backup", ("shell", "rmdir", f"{root}/{backup}"), mutating=True)
        return f"已复用 {total / (1 << 30):.1f} GB 公共资源。" + (f"已保留原资源备份 {backup}。" if moved else "")
