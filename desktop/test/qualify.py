"""Verify the exact Windows delivery, including portable replacement and offline startup."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/python"))
import portable_update

REPO = "helenananaa/AzurLaneAutoScript-Headless"
ANG = "angle-null-x86_64.apk"
GUEST = "mumu-arm64-egl.so"
RUNTIME = "runtime-windows-x64.zip"
NOTICES = "THIRD-PARTY-NOTICES.txt"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path, algorithm="sha256"):
    with path.open("rb") as f:
        return hashlib.file_digest(f, algorithm)


def files(version):
    base = f"ALAS-Headless-{version}-x64"
    return [base + ".exe", base + ".exe.blockmap", "latest.yml", base + "-portable.zip",
            "components.json", NOTICES, RUNTIME, ANG, GUEST]


def verify(folder, version):
    names = files(version)
    checksums = (folder / "SHA256SUMS").read_text("ascii").splitlines()
    require(len(checksums) == len(names), "Incorrect asset count")
    for name in names:
        actual = digest(folder / name).hexdigest()
        require(f"{actual}  {name}" in checksums, "Mismatched asset " + name)
    manifest = json.loads((folder / "components.json").read_bytes())
    require(manifest["version"] == version and manifest["platform"] == "windows-x64", "Component version mismatch")
    require(manifest["noticesSha256"] == digest(folder / NOTICES).hexdigest(), "Notice mismatch")
    require(manifest["runtime"]["upstream"] ==
            json.loads((ROOT / "integration/alas/upstream-lock.json").read_bytes())["commit"], "Wrong ALAS version")
    require(manifest["runtime"]["patchSha256"] ==
            digest(ROOT / "integration/alas/0001-semantic-oracle-hooks.patch").hexdigest(), "Wrong patch")
    for name, row in {**manifest["android"], RUNTIME: manifest["runtime"]}.items():
        require(name in {ANG, GUEST, RUNTIME} and digest(folder / name).hexdigest() == row["sha256"]
                and (folder / name).stat().st_size == row["size"], "Wrong component " + name)
    yml = (folder / "latest.yml").read_text("utf8")
    require(yml.startswith(f"version: {version}\n") and f"\npath: {names[0]}\n" in yml, "Wrong update version")
    binary, portable = yml.split("\nportable:\n")
    for feed, name in ((binary, names[0]), (portable, names[3])):
        encoded = base64.b64encode(digest(folder / name, "sha512").digest()).decode("ascii")
        require(f"url: {name}\n" in feed and f"sha512: {encoded}\n" in feed
                and f"size: {(folder / name).stat().st_size}\n" in feed, "Wrong update metadata " + name)
    with ZipFile(folder / RUNTIME) as z:
        for name in z.namelist():
            require(not name.startswith(("alas/assets/", "alas/log/", "worker/Lib/site-packages/adbutils/binaries/"))
                    and not name.endswith((".apk", ".whl", ".vhdx", ".pyc", ".key"))
                    and "/.git/" not in name and not re.search(r"alas/config/(?!template\.json$|deploy\.template\.yaml$)", name),
                    "Unexpected runtime data " + name)
    print("All release hashes, update metadata and component identities match", flush=True)
    return encoded


def exercise(root, tmp):
    # Executed by the shipped interpreter, with no project PYTHONPATH.
    sys.path.insert(0, str(root / "python"))
    from alas_headless.instances import components, sources, templates
    from alas_headless.console.files import Bundle
    from alas_headless.console import control

    def offline(event, args):
        if event == "socket.connect":
            raise RuntimeError("Bootstrap attempted network access")
    sys.addaudithook(offline)
    for tool in ("git", "pwsh", "uv", "node", "pip", "python"):
        require(shutil.which(tool) is None, f"Development tool on test PATH: {tool}")
    home = tmp / "桌面 数据"
    t = time.monotonic()
    doc = components.activate(home)
    print("Clean offline deployment", round(time.monotonic() - t, 2), "s", flush=True)
    src = sources.Sources.discover(home, {}, desktop=doc)
    require(src.observer and src.python and src.root and src.driver == doc["driver"], "Offline source discovery")
    require(src.python.is_relative_to(home) and src.root.is_relative_to(home), "External worker selected")
    paths = [templates.create(src, f"{i:016x}", print) for i in (1, 2)]
    for path in paths:
        bundle, _ = Bundle.load(path)
        require(bundle.backend == "unbound" and control.eligible(bundle), "Cannot use template offline")
    cfg = Bundle.load(paths[0])[0].config_path
    saved = {p: p.read_bytes() for p in (cfg, paths[0] / "manifest.json", paths[1] / "runtime.json")}
    t = time.monotonic()
    components.activate(home)
    print("Existing installation verified", round(time.monotonic() - t, 2), "s", flush=True)
    # Simulate a damaged module and an outdated worker path left by a previous installation.
    script = src.root / "alas.py"
    original = script.read_bytes()
    script.write_bytes(b"damaged")
    launch = paths[0] / "manifest.json"
    legacy = json.loads(saved[launch])
    legacy["python"] = str(tmp / "retired/python.exe")
    launch.write_text(json.dumps(legacy), encoding="utf8")
    components.activate(home)
    require(script.read_bytes() == original and all(p.read_bytes() == v for p, v in saved.items()),
            "Automatic repair or profile preservation failed")
    print("Old worker migrated, damaged code restored, two profiles intact", flush=True)


def smoke(root, env):
    result = subprocess.run([root / portable_update.ENTRY, "--smoke-test"], env=env, cwd=root,
                            capture_output=True, timeout=300, creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0 and b"ALAS_DESKTOP_SMOKE_OK " in result.stdout,
            "Packaged application failed: " + result.stderr[-600:].decode("utf8", "replace"))
    print(result.stdout.decode("utf8", "replace").strip(), flush=True)


def portable_handoff(tmp, root, source, sha512, version, env):
    """Exercise the real Windows parent/child exit. In-process ZIP tests cannot catch a job-object kill."""
    cache, previous = tmp / "cache", tmp / "old"
    cache.mkdir()
    helper = "resources/controller/scripts/python/portable_update.py"
    (previous / helper).parent.mkdir(parents=True)
    shutil.copyfile(root / helper, previous / helper)
    (previous / portable_update.ENTRY).write_bytes(b"old release")
    (previous / portable_update.MARKER).write_text(json.dumps({
        "schema": "alas-headless.portable/v1", "version": "0.1.0",
        "entries": sorted(p.name for p in previous.iterdir())}), encoding="utf8")
    dest = cache / source.name
    shutil.copyfile(source, dest)
    node = shutil.which("node")
    require(node, "The release test harness requires Node.js")
    parent = """
const [modulePath, root, cache, home, dest, sha512, version] = process.argv.slice(1)
const { Portable } = require(modulePath)
const job = new Portable(root, cache, home)
job.ready = { dest, file: { sha512 }, version }
job.prepare(version, false).then(commit => commit(true)).catch(error => {
  console.error(error)
  process.exitCode = 1
})
"""
    subprocess.run([node, "-e", parent, ROOT / "desktop/portable.cjs", previous, cache, tmp / "桌面 数据",
                    dest, sha512, version], cwd=tmp, env=env, check=True, timeout=300)
    deadline = time.monotonic() + 75
    while dest.exists() and time.monotonic() < deadline:
        time.sleep(.25)
    require(not dest.exists() and portable_update.marker(previous)["version"] == version,
            "Portable updater did not survive parent exit")
    require(digest(previous / portable_update.ENTRY).digest() == digest(root / portable_update.ENTRY).digest()
            and (next(tmp.glob("old-backup-0.1.0-*")) / portable_update.ENTRY).read_bytes() == b"old release",
            "Unexpected replacement or backup")
    print("Detached Windows portable updater completed after parent exit", flush=True)


def qualify(folder, version, tmp, nsis):
    sha512 = verify(folder, version)
    exe, _, _, portable, *_ = files(version)
    root = tmp / "ALAS-Headless"
    (root / "resources").mkdir(parents=True)
    (root / portable_update.ENTRY).write_bytes(b"previous version placeholder")
    (root / portable_update.MARKER).write_text(json.dumps({
        "schema": "alas-headless.portable/v1", "version": "0.1.0",
        "entries": sorted(p.name for p in root.iterdir())}), encoding="utf8")
    source = folder / portable
    try:
        portable_update.prepare(root, source, "wrong", version)
    except ValueError:
        pass
    else:
        raise RuntimeError("Accepted corrupt portable package")
    stage = portable_update.prepare(root, source, sha512, version)
    previous = portable_update.replace(root, stage)
    require((previous / portable_update.ENTRY).read_bytes() == b"previous version placeholder", "No rollback copy")
    controller = root / "resources/controller"
    require(digest(controller / "runtime/components.json").digest() == digest(folder / "components.json").digest(),
            "Portable manifest mismatch")
    print("Portable update verified, corrupt input rejected and old version retained", flush=True)
    env = dict(os.environ, APPDATA=str(tmp / "roaming"), LOCALAPPDATA=str(tmp / "local"),
               TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), PYTHONNOUSERSITE="1", OPENBLAS_NUM_THREADS="1")
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "ALAS_HOME", "ANDROID_HOME",
                "ALAS_TEST_ROOT", "ALAS_PINNED_ROOT", "ANDROID_SDK_ROOT", "ELECTRON_RUN_AS_NODE"):
        env.pop(key, None)
    env["PATH"] = os.environ["SystemRoot"] + r"\System32;" + os.environ["SystemRoot"]
    subprocess.run([controller / "host/python.exe", "-I", "-B", "-X", "utf8", Path(__file__).resolve(),
                    "--exercise", controller, tmp], check=True, cwd=controller, env=env, timeout=480)
    smoke(root, env)
    portable_handoff(tmp, root, source, sha512, version, env)
    if nsis:
        require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("ALAS_TEST_RUNNER") == "github-hosted",
                "Use a clean GitHub-hosted Windows runner for installer tests")
        install = tmp / "installed"
        # Use an ephemeral Windows runner's real registry. Never touch a workstation's existing installation.
        subprocess.run([folder / exe, "/S", "/D=" + str(install)], check=True, timeout=330)
        require(not (install / portable_update.MARKER).exists(), "Portable marker in NSIS")
        require(digest(install / "resources/controller/runtime/components.json").digest()
                == digest(folder / "components.json").digest(), "Wrong installed components")
        smoke(install, env)
        print("Clean NSIS installation passed", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--exercise"]:
        exercise(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("directory", type=Path)
        parser.add_argument("--nsis", action="store_true")
        parser.add_argument("--version", default=os.environ.get("ALAS_DESKTOP_VERSION"))
        opts = parser.parse_args()
        ver = opts.version or json.loads((ROOT / "desktop/package.json").read_bytes())["version"]
        portable_update.version(ver)
        with tempfile.TemporaryDirectory(prefix="alas-release-") as temp:
            qualify(opts.directory.resolve(), ver, Path(temp).resolve(), opts.nsis)
