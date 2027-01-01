"""Stage the redistributable Windows controller from clean, pinned sources."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bootstrap_alas_webui import ROOT, shared_library

STAGE = ROOT / "desktop/stage"
VERSION = "3.11.18"


def assemble(uv, cache):
    subprocess.run([uv, "python", "install", "--no-bin", "--no-registry", "--install-dir", cache,
                    VERSION], check=True)
    source = cache / f"cpython-{VERSION}-windows-x86_64-none"
    if not (source / "python.exe").is_file():
        raise RuntimeError("Windows x64 Python required")
    if STAGE.exists():
        if STAGE.resolve() != STAGE:
            raise RuntimeError("Refusing redirected staging directory")
        shutil.rmtree(STAGE)
    host = STAGE / "host"
    host.mkdir(parents=True)
    for item in [source / "python.exe", source / "LICENSE.txt", *source.glob("*.dll")]:
        shutil.copy2(item, host)
    for name in ("DLLs", "Lib", "tcl"):
        shutil.copytree(source / name, host / name,
                        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "*.pyc", "test", "tests"))
    python = host / "python.exe"
    subprocess.run([uv, "pip", "install", "--python", python, "--target", host / "Lib/site-packages",
                    "--link-mode", "copy", "--only-binary", ":all:", "--require-hashes",
                    "-r", ROOT / "desktop/requirements-webui-win.lock"], check=True)
    shared_library(uv, STAGE / "python")
    # uv's CLI wrappers contain absolute build paths. The controller imports packages directly.
    packages = host / "Lib/site-packages"
    if (packages / "bin").is_dir():
        shutil.rmtree(packages / "bin")
    for directory in (packages, STAGE / "python"):
        (directory / ".lock").unlink(missing_ok=True)
    # Import in the clean runtime, including the wheel verified against requirements-core.txt.
    subprocess.run([python, "-IB", Path(__file__).resolve(), "--copy"], check=True)
    subprocess.run([python, "-IB", "-c",
                    "import sys, tkinter, uvicorn, paramiko; sys.path.insert(0,'python'); "
                    "from alas_headless.remote.deploy import application; "
                    "from alas_headless.webui.server import create_app; "
                    "import tempfile; "
                    "d=tempfile.TemporaryDirectory(); application(d.name+'/verify.zip'); d.cleanup()"],
                   cwd=STAGE, check=True)


def copy_files():
    sys.path[:0] = [str(STAGE / "python"), str(ROOT / "python")]
    from alas_headless.remote.deploy import application_files

    files = application_files(include_core=False)
    files.append(ROOT / "scripts/python/portable_update.py")
    files.extend(ROOT / "scripts/windows" / (script + ".ps1") for script in (
        "manage-redroid-wsl-local-dev", "run-alas-local-scheduler",
        "start-android-image-foundation-avd", "whpx-clock",
    ))
    for path in files:
        target = STAGE / path.relative_to(ROOT)
        if path.resolve() != path or not path.is_file():
            raise RuntimeError(f"Missing or redirected runtime file: {path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


if __name__ == "__main__":
    if sys.argv[1:] == ["--copy"]:
        copy_files()
    else:
        with tempfile.TemporaryDirectory(prefix="alas-python-") as tmp:
            assemble(shutil.which("uv") or "uv", Path(os.getenv("ALAS_DESKTOP_PYTHON_CACHE", tmp)))
