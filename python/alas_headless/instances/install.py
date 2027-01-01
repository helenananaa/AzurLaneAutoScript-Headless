"""Prepare the native ALAS runtime in user data, without touching the upstream checkout."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ..console.files import ConsoleError, check
from ..console.service import ROOT
from .sources import installed

UPSTREAM_URL = "https://github.com/LmeSzinc/AzurLaneAutoScript.git"
ALAS_FILES = ("alas.py", "module", "campaign", "config", "deploy", "assets")
NATIVE_IMPORTS = (
    "import numpy, cv2, yaml, PIL, scipy, rich, cached_property, inflection, psutil, "
    "adbutils, onepush, uiautomator2, apkutils2, autoscript_core, alas_headless"
)


def run(args, cwd, message, timeout=600, env=None, *, capture=False):
    try:
        result = subprocess.run(
            [str(x) for x in args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConsoleError(message) from exc
    check(result.returncode == 0, message)
    return result.stdout if capture else None


def checked_patch(*, installed_source=None):
    root = ROOT / "integration/alas"
    spec = importlib.util.spec_from_file_location("build_alas_patch_series", ROOT / "scripts/python/build_alas_patch_series.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    patch = root / "0001-semantic-oracle-hooks.patch"
    try:
        result = builder.check_generated_patch(root / "series/series.json", patch)
        if installed_source is not None:
            builder.check_materialized_blobs(installed_source, patch)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ConsoleError("ALAS 适配补丁校验失败，请修复本项目安装。") from exc
    return patch, result["upstream_commit"]


def prepare_alas(target, progress, *, upstream=None):
    progress("核对 ALAS 版本和本项目的适配补丁")
    patch, commit = checked_patch()
    git = shutil.which("git")
    check(git, "未找到 Git。请安装 Git，或选择已有的可信 Headless 运行包。")
    target.parent.mkdir(parents=True, exist_ok=True)
    check(not target.exists(), "基础目录已有不完整的 ALAS，请选择其他运行包，或检查环境目录。")
    with TemporaryDirectory(prefix=".source-", dir=target.parent) as tmp:
        temp = Path(tmp)
        repo = upstream or ROOT / "artifacts/alas-upstream" / commit
        if not (repo / ".git").exists():
            repo = ROOT.parent / "AzurLaneAutoScript-upstream-readonly"
        try:
            run([git, "cat-file", "-e", commit + "^{commit}"], repo, "缺少本地上游", 15,
                env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
        except ConsoleError:
            progress("正在下载 ALAS 固定版本")
            repo = temp / "git"
            run([git, "init", "-q", repo], temp, "无法创建 ALAS 下载目录")
            run([git, "fetch", "--no-tags", "--depth=1", UPSTREAM_URL, commit], repo,
                "无法获取 ALAS 固定版本。请检查网络后重试，或导入已有运行包。",
                env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        progress("生成独立的 ALAS 基础目录")
        archive, stage = temp / "alas.zip", temp / "base"
        run([git, "archive", "--format=zip", "-o", archive, commit, *ALAS_FILES], repo,
            "提取 ALAS 文件失败，请检查磁盘剩余空间")
        # Only files from the pinned Git object are extracted, never uploaded archives.
        with ZipFile(archive) as z:
            z.extractall(stage)
        run([git, "-c", "core.autocrlf=false", "apply", "--whitespace=error", patch], stage, "应用无渲染补丁失败，请核对安装完整性。")
        checked_patch(installed_source=stage)
        check(installed(stage), "未找到 ALAS 无渲染入口")
        stage.rename(target)


def check_worker(python):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "python"), PYTHONUTF8="1", PYTHONNOUSERSITE="1")
    env.pop("PYTHONHOME", None)
    run([python, "-B", "-c", NATIVE_IMPORTS], ROOT, "ALAS 运行依赖不完整，请在软件设置中准备运行环境。", 55, env)


def prepare_worker(target: Path, progress):
    progress("创建独立的 Python 3.11 运行环境")
    target.parent.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv")
    python = target / ("bin/python" if sys.platform == "linux" else "Scripts/python.exe")
    if not python.is_file():
        if uv:
            run([uv, "venv", "--python", "3.11", target], ROOT, "无法创建 Python 3.11 环境，请检查 uv 和网络。")
        else:
            check(sys.version_info[:2] == (3, 11), "请安装 Python 3.11 或 uv 后重试。")
            run([sys.executable, "-m", "venv", target], ROOT, "无法创建独立运行环境，请检查 Python 3.11。")
    progress("正在安装 ALAS 运行依赖，首次安装可能需要几分钟")
    command = [uv, "pip", "install", "--python", python] if uv else [python, "-m", "pip", "install"]
    run([*command, "-r", ROOT / "requirements-runtime.txt"], ROOT,
        "安装 ALAS 依赖失败。请检查网络、Python 3.11 与磁盘空间后重试。", 1200)
    check_worker(python)


def prepare(sources, progress):
    runtime = sources.home / "runtime"
    if not sources.root:
        prepare_alas(runtime / "alas", progress)
    if sources.python:
        try:
            check_worker(sources.python)
            return
        except ConsoleError:
            pass
    prepare_worker(runtime / "python", progress)
