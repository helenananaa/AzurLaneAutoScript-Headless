"""First-run bootstrap for source distributions. A prepared distribution skips this entirely."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv/Scripts/python.exe"
CORE_REV = "4764d715ea7c6b9477c1c26c55e13f2fe94009a2"
CORE_URL = "https://github.com/helenananaa/AutoScriptCore.git"


def run(*args, cwd=ROOT):
    subprocess.run([str(x) for x in args], cwd=cwd, check=True,
                   env=dict(os.environ, GIT_TERMINAL_PROMPT="0", PYTHONUTF8="1"))


def shared_library(uv, target):
    if (target / "autoscript_core/runtime_command.py").is_file():
        return
    print("Preparing the shared runtime library ...", flush=True)
    with TemporaryDirectory(prefix="alas-core-") as tmp:
        dest = Path(tmp)
        wheels = ROOT / "runtime/wheels"
        if not any(wheels.glob("autoscript_core-*.whl")):
            repo = ROOT.parent / "AutoScriptCore"
            git = shutil.which("git")
            if not git:
                raise RuntimeError("Install Git for Windows or use a package with a runtime/wheels directory.")
            if not repo.is_dir() or subprocess.run(
                [git, "-C", repo, "cat-file", "-e", CORE_REV + "^{commit}"], stderr=subprocess.DEVNULL,
                env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
            ).returncode:
                repo = dest / "checkout"
                run(git, "init", "-q", repo)
                run(git, "fetch", "--no-tags", "--depth=1", CORE_URL, CORE_REV, cwd=repo)
            archive = dest / "core.zip"
            run(git, "archive", "--format=zip", "--output", archive, CORE_REV, cwd=repo)
            with ZipFile(archive) as z:
                z.extractall(dest / "core")
            wheels = dest / "wheels"
            run(uv, "build", "--wheel", "--offline", "--out-dir", wheels, dest / "core")
        run(uv, "pip", "install", "--target", target, "--require-hashes", "--find-links", wheels,
            "-r", ROOT / "requirements-core.txt")


def main():
    uv = shutil.which("uv")
    if not PYTHON.is_file():
        if uv:
            run(uv, "venv", "--python", "3.11", PYTHON.parents[1])
        else:
            if sys.version_info < (3, 11):
                raise RuntimeError("Please install uv or Python 3.11+.")
            run(sys.executable, "-m", "venv", PYTHON.parents[1])
    if not uv:
        local = PYTHON.parent / "uv.exe"
        if not local.is_file():
            run(PYTHON, "-m", "pip", "install", "uv==0.13.12")
        uv = local
    shared_library(uv, ROOT / "python")
    run(uv, "pip", "install", "--python", PYTHON, "-r", ROOT / "requirements-webui.txt")
    if not (ROOT / "webui/dist/index.html").is_file():
        npm = shutil.which("npm.cmd")
        if not npm:
            raise RuntimeError("Please install Node.js 22.12+ or use a package with the prebuilt WebUI.")
        run(npm, "ci", "--prefix", "webui", "--no-audit", "--no-fund")
        run(npm, "run", "build", "--prefix", "webui")


if __name__ == "__main__":
    main()
