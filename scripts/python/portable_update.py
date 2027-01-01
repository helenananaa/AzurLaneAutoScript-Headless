"""Standalone portable update helper. Runs from the managed worker outside the app."""
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

ENTRY = "ALAS Headless.exe"
MARKER = "resources/portable.json"
VERSION = r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}"


def require(ok):
    if not ok:
        raise ValueError("Portable package identity or directory validation failed")


def version(value):
    require(isinstance(value, str) and re.fullmatch(VERSION, value))
    return tuple(map(int, value.split(".")))


def marker(root):
    path = root / MARKER
    require(path.resolve() == path and (root / ENTRY).is_file())
    doc = json.loads(path.read_bytes())
    require(doc["schema"] == "alas-headless.portable/v1")
    version(doc["version"])
    return doc


def extract(source, sha512, stage, wanted):
    seen = set()
    with source.open("rb") as stream:
        require(base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode() == sha512)
        stream.seek(0)
        with ZipFile(stream) as archive:
            require(len(archive.infolist()) <= 50000 and sum(f.file_size for f in archive.infolist()) < 3 << 30)
            for entry in archive.infolist():
                parts = entry.filename.split("/")
                require(entry.filename == entry.orig_filename and parts[0] == "ALAS-Headless" and len(parts) > 1
                        and not entry.is_dir() and entry.external_attr >> 28 in (0, 8)
                        and all(p and p not in {".", ".."} and not p.endswith((" ", "."))
                                and ":" not in p and "\\" not in p and not PureWindowsPath(p).is_reserved()
                                for p in parts))
                require(entry.filename.casefold() not in seen)
                seen.add(entry.filename.casefold())
                path = stage.joinpath(*parts[1:])
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, path.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=1 << 20)
    require(marker(stage)["version"] == wanted and (stage / "resources/app.asar").is_file())
    runtime = stage / "resources/controller/runtime"
    manifest = json.loads((runtime / "components.json").read_bytes())
    require(manifest["version"] == wanted)
    for row in (manifest["runtime"], *manifest["android"].values()):
        component = runtime / row["file"]
        require(component.resolve().is_relative_to(runtime) and component.stat().st_size == row["size"])
        with component.open("rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == row["sha256"])


def prepare(root, source, sha512, wanted):
    require(root.is_absolute() and root.resolve() == root and root.parent != root)
    old = marker(root)
    require(version(wanted) > version(old["version"]))
    # Never move a folder into which someone merged unrelated files or an instance library.
    require(sorted(p.name for p in root.iterdir()) == old["entries"])
    require(not source.resolve().is_relative_to(root) and not Path(sys.executable).resolve().is_relative_to(root))
    stage = Path(tempfile.mkdtemp(dir=root.parent, prefix=".alas-new-"))
    try:
        extract(source, sha512, stage, wanted)
        return stage
    except BaseException:
        shutil.rmtree(stage)
        raise


def replace(root, stage):
    old = marker(root)
    require(root.parent == stage.parent and version(marker(stage)["version"]) > version(old["version"]))
    require(sorted(p.name for p in root.iterdir()) == old["entries"])
    backup = root.with_name(root.name + "-backup-" + old["version"] + "-" + stage.name[-8:])
    require(not backup.exists())
    root.rename(backup)
    try:
        stage.rename(root)
    except BaseException:
        backup.rename(root)
        raise
    return backup


def main(args):
    folder, package, sha512, wanted, parent, restart = args
    root, source = Path(folder), Path(package)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    process = kernel.OpenProcess(0x00100000, False, int(parent))
    require(process)
    stage = None
    try:
        stage = prepare(root, source, sha512, wanted)
        print("READY", flush=True)
        require(sys.stdin.readline().strip() == "install")
        require(kernel.WaitForSingleObject(ctypes.c_void_p(process), 60000) == 0)
        replace(root, stage)
        if restart == "1":
            subprocess.Popen([root / ENTRY], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True)
        source.unlink(missing_ok=True)
    finally:
        kernel.CloseHandle(ctypes.c_void_p(process))
        if stage and stage.exists():
            shutil.rmtree(stage)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as error:
        print(type(error).__name__, file=sys.stderr, flush=True)
        sys.exit(1)
