"""Build desktop payloads from the pinned ALAS archive and verified Android inputs."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "desktop/stage"
sys.path.insert(0, str(STAGE / "python"))

from alas_headless.instances import install, mumu_angle, sources

RUNTIME = STAGE / "runtime"
RUNTIME_NAME = "runtime-windows-x64.zip"
INPUTS = (
    ("angle-null-x86_64.apk", "AngleLibraries.apk", mumu_angle.HOST_SHA),
    ("mumu-arm64-egl.so", mumu_angle.GUEST_FILE, mumu_angle.GUEST_SHA),
)


def version():
    package = json.loads((ROOT / "desktop/package.json").read_text(encoding="utf8"))
    value = os.getenv("ALAS_DESKTOP_VERSION") or package["version"]
    if not re.fullmatch(r"(0|[1-9]\d*)(\.(0|[1-9]\d*)){2}", value):
        raise ValueError("Expected a stable version")
    return value


def copy_verified(source, target, sha):
    if not source.is_file() or sources.digest(source) != sha:
        raise ValueError(f"Missing or mismatched release input: {source.name} ({sha})")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    if sources.digest(target) != sha:
        raise ValueError("Component copy changed")


def add_file(archive, path, name):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Redirected or missing file: {path.name}")
    entry = ZipInfo(name)
    entry.compress_type = ZIP_DEFLATED
    entry.external_attr = 0o100644 << 16
    checksum = hashlib.sha256()
    with path.open("rb") as src, archive.open(entry, "w") as dst:
        while chunk := src.read(1 << 20):
            checksum.update(chunk)
            dst.write(chunk)
    return checksum.hexdigest()


def worker_files(worker):
    # Exclude host-specific launchers and optional Android agents. The typed
    # adapter uses the emulator's ADB and does not install UI automation APKs.
    excluded = ("Lib/site-packages/cv2/opencv_videoio_ffmpeg", "Lib/site-packages/adbutils/binaries/", "Lib/site-packages/uiautomator2cache/cache/",
                "Lib/site-packages/uiautomator2/assets/", "Lib/site-packages/bin/",
                "Lib/site-packages/pythonwin/", "Lib/site-packages/pywebio/html/",
                "Lib/site-packages/pywebio/static/")
    for path in sorted(worker.rglob("*")):
        rel = path.relative_to(worker)
        if (not path.is_file() or {"test", "tests", "__pycache__"}.intersection(rel.parts)
                or rel.as_posix().startswith(excluded) or path.name in {".lock", "direct_url.json", "uv_cache.json"}
                or path.suffix.lower() in {".pyc", ".whl", ".pyo"}):
            continue
        if path.suffix.lower() in {".apk", ".so", ".vhdx"} or path.name.lower() == "adb.exe":
            raise ValueError(f"Unexpected Android binary: {rel}")
        yield path, "worker/" + rel.as_posix()


def alas_files(alas):
    for relative in ["alas.py", "config/template.json", "config/deploy.template.yaml"]:
        yield alas / relative, "alas/" + relative
    for folder in ["module", "campaign", "deploy"]:
        for path in sorted((alas / folder).rglob("*")):
            if path.is_file() and path.suffix in {".py", ".pyi", ".json", ".yaml"}:
                yield path, "alas/" + path.relative_to(alas).as_posix()


def collect_notices(worker):
    """Ship license texts even for distributions whose wheels omit them."""
    from importlib.metadata import distributions
    extras = ROOT / "LICENSES/desktop"
    notices = {}
    index = []

    def add(label, files):
        rows = []
        for source in files:
            if not source.is_file():
                continue
            raw = source.read_bytes()
            key = hashlib.sha256(raw).hexdigest()
            notices[key] = raw.decode("utf-8-sig", errors="replace").strip()
            rows.append(key)
        if not rows:
            raise ValueError("Missing distribution notices for " + label)
        index.append((label, rows))

    add("ALAS Headless and AzurLaneAutoScript", [ROOT / "LICENSE", ROOT / "THIRD_PARTY_NOTICES.md"])
    add("CPython " + sys.version.split()[0], [worker / "LICENSE.txt"])
    add("ANGLE NULL and MuMu ARM64 EGL", [extras / "ANGLE-NULL.txt", extras / "Android-NDK-NOTICE.txt"])
    for label, packages in [("Controller", STAGE / "host/Lib/site-packages"), ("Core", STAGE / "python"),
                            ("Worker", worker / "Lib/site-packages")]:
        for dist in sorted(distributions(path=[str(packages)]), key=lambda d: d.name.lower()):
            name = dist.name + "-" + dist.version
            files = [packages / f for f in dist.files or [] if ".dist-info/" in str(f) and
                     re.match("license|licence|copying|notice|authors", f.name, re.I)]
            add(label + " / " + name, [*sorted(files), extras / (name + ".txt")])
    for folder in ["desktop", "webui"]:
        project = ROOT / folder
        lock = json.loads((project / "package-lock.json").read_bytes())
        for name, row in sorted(lock["packages"].items()):
            if not name or row.get("dev") or (row.get("optional") and not (project / name).exists()):
                continue
            identity = name.split("node_modules/")[-1] + "-" + row["version"]
            add(folder + " / " + identity, [*sorted(f for f in (project / name).glob("*")
                if re.match("licen[cs]e|copying|notice", f.name, re.I)), extras / (identity + ".txt")])
    path = RUNTIME / "THIRD-PARTY-NOTICES.txt"
    with path.open("w", encoding="utf8", newline="\n") as out:
        out.write("ALAS Headless " + version() + " / Windows x64\n")
        out.write("Electron and Chromium notices are in LICENSE.electron.txt and LICENSES.chromium.html.\n")
        out.write("Additional package-specific notices are retained in the distribution.\n\n")
        for label, entries in index:
            out.write(label + " / " + ", ".join(k[:16] for k in entries) + "\n")
        for key, text in notices.items():
            out.write("\n" + "=" * 72 + "\n" + key[:16] + "\n\n" + text + "\n")
    return path


def build_runtime(uv, folder):
    worker, alas = folder / "worker", folder / "alas"
    shutil.copytree(STAGE / "host", worker, ignore=shutil.ignore_patterns("site-packages", "__pycache__"))
    lock = ROOT / "desktop/requirements-runtime-win.lock"
    subprocess.run([uv, "pip", "install", "--python", worker / "python.exe", "--target", worker / "Lib/site-packages",
                    "--link-mode", "copy", "--require-hashes", "-r", lock], check=True)
    upstream = os.environ.get("ALAS_PINNED_ROOT")
    install.prepare_alas(alas, print, upstream=Path(upstream) if upstream else None)
    patch, commit = install.checked_patch(installed_source=alas)
    archive = RUNTIME / RUNTIME_NAME
    notices = collect_notices(worker)
    with ZipFile(archive, "w") as z:
        files = [*alas_files(alas), *worker_files(worker), (ROOT / "LICENSE", "alas/LICENSE"),
                 (lock, "worker/requirements.lock"), (notices, "worker/THIRD-PARTY-NOTICES.txt"),
                 (ROOT / "THIRD_PARTY_NOTICES.md", "worker/THIRD_PARTY_NOTICES.md")]
        index = {name: add_file(z, path, name) for path, name in files}
        if len(index) != len(files):
            raise ValueError("Duplicate bundled runtime input")
        z.writestr(ZipInfo("worker/desktop-index.json"), json.dumps(index, sort_keys=True),
                   compress_type=ZIP_DEFLATED)
    return {"file": RUNTIME_NAME, "sha256": sources.digest(archive), "size": archive.stat().st_size,
            "python": sys.version.split()[0], "upstream": commit, "patchSha256": sources.digest(patch),
            "lockSha256": sources.digest(lock)}


def build():
    RUNTIME.mkdir()
    payload = Path(os.environ.get("ALAS_COMPONENTS_DIR") or ROOT / "runtime/inputs").resolve()
    components = {}
    for asset, name, sha in INPUTS:
        target = RUNTIME / name
        copy_verified(payload / asset, target, sha)
        components[asset] = {"file": name, "sha256": sha, "size": target.stat().st_size}
    apk = sources.observer_identity(RUNTIME / "AngleLibraries.apk")
    with tempfile.TemporaryDirectory(prefix="alas-build-") as tmp:
        runtime = build_runtime(shutil.which("uv") or "uv", Path(tmp))
    doc = {"schema": "alas-headless.components/v1", "version": version(), "platform": "windows-x64",
           "runtime": runtime, "android": components, "driver": apk["revision"],
           "angleCommit": "be80ce591a481c12d60c50d6040d40c035b40a2b",
           "noticesSha256": sources.digest(RUNTIME / "THIRD-PARTY-NOTICES.txt")}
    manifest = RUNTIME / "components.json"
    manifest.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf8", newline="\n")
    # Keep the trust anchor in the controller, separate from downloadable assets.
    (STAGE / "python/alas_headless/_desktop_build.py").write_text(
        f'COMPONENTS_SHA256 = "{sources.digest(manifest)}"\n', encoding="ascii")
    print("Built desktop runtime", runtime["sha256"], flush=True)


def export():
    release = ROOT / "desktop/release" / version()
    unpacked = release / "win-unpacked"
    packaged = unpacked / "resources/controller/runtime"
    manifest = json.loads((packaged / "components.json").read_bytes())
    copy_verified(packaged / "components.json", release / "components.json", sources.digest(RUNTIME / "components.json"))
    for asset, row in {**manifest["android"], RUNTIME_NAME: manifest["runtime"]}.items():
        copy_verified(packaged / row["file"], release / asset, row["sha256"])
    notices = "THIRD-PARTY-NOTICES.txt"
    copy_verified(packaged / notices, release / notices, manifest["noticesSha256"])
    portable = f"ALAS-Headless-{version()}-x64-portable.zip"
    with ZipFile(release / portable, "w") as z:
        marker = {"schema": "alas-headless.portable/v1", "version": version(),
                  "entries": sorted(p.name for p in unpacked.iterdir())}
        z.writestr(ZipInfo("ALAS-Headless/resources/portable.json"), json.dumps(marker, sort_keys=True))
        for path in sorted(unpacked.rglob("*")):
            if path.is_file():
                add_file(z, path, "ALAS-Headless/" + path.relative_to(unpacked).as_posix())
    exe = f"ALAS-Headless-{version()}-x64.exe"
    names = [exe, exe + ".blockmap", "latest.yml", portable, "components.json", notices, RUNTIME_NAME, *manifest["android"]]
    with (release / "SHA256SUMS").open("w", encoding="ascii", newline="\n") as checksums:
        for name in names:
            checksums.write(sources.digest(release / name) + "  " + name + "\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--export"]:
        export()
    else:
        build()
