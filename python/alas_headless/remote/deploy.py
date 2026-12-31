"""Transfer only public runtime files and explicitly selected installation media."""
from __future__ import annotations

import json
import re
import secrets
import shlex
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from ..console.files import ConsoleError, check
from ..console.service import ROOT
from ..instances import install, sources

PROBE = r"""
printf 'os=%s\narch=%s\n' "$(uname -s)" "$(uname -m)"
printf 'cpus=%s\n' "$(getconf _NPROCESSORS_ONLN || echo 0)"
awk '/MemTotal:/{print "memory=" int($2/1024)}' /proc/meminfo
df -Pk "$HOME" | awk 'END{print "free=" int($4/1024)}'
if [ -c /dev/kvm ]; then
  echo kvmDevice=1
  if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then echo kvm=1
  elif [ -x /usr/bin/setpriv ] && [ "$(stat -c %G /dev/kvm)" = kvm ]; then echo kvmGroup=1; fi
fi
if grep -qw binder /proc/filesystems; then echo binder=1
elif modinfo binder_linux >/dev/null 2>&1; then echo binderModule=1
elif grep -q '^ID=ubuntu$' /etc/os-release && grep -q '^CONFIG_ANDROID_BINDER_IPC=m$' "/boot/config-$(uname -r)" 2>/dev/null; then
  printf 'binderPackage=linux-modules-extra-%s\n' "$(uname -r)"
fi
if [ -c /dev/binderfs/binder ] && [ -c /dev/binderfs/hwbinder ] && [ -c /dev/binderfs/vndbinder ]; then echo mounted=1; fi
[ ! -e "$base/enable-redroid" ] || echo enabledRedroid=1
[ ! -e "$base/enable-kvm" ] || echo enabledKvm=1
if [ -S /var/run/docker.sock ] && [ -x /usr/bin/setpriv ] && [ "$(stat -c %G /var/run/docker.sock)" = docker ]; then echo dockerGroup=1; fi
if command -v ldconfig >/dev/null; then
  libs="$(ldconfig -p 2>/dev/null)"
  ok=1
  for dep in libnss3 libX11 libXcomposite libXdamage libXfixes libXi libXtst libXrandr libpulse libGLU libxkbcommon; do
    case "$libs" in *"$dep.so"*) ;; *) ok=0;; esac
  done
  [ "$ok" = 0 ] || echo libraries=1
fi
for cmd in python3 docker adb uv curl; do command -v "$cmd" >/dev/null && echo "$cmd=1" || true; done
[ ! -x "$base/runtime/platform-tools/adb" ] || echo adb=1
[ ! -x "$base/runtime/linux-sdk/platform-tools/adb" ] || echo adb=1
[ ! -x "$base/web/bin/python" ] || echo web=1
if [ -f "$base/control.lock" ] && command -v python3 >/dev/null; then
  python3 -IB - "$base/control.lock" <<'PY'
import fcntl, sys
with open(sys.argv[1]) as guard:
    try:
        fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        print("control=" + guard.read(64).strip())
PY
fi
[ ! -f "$base/current/scripts/python/linux_host.py" ] || echo installed=1
[ ! -f "$base/runtime/alas/config/template.json" ] || echo alas=1
[ ! -f "$base/runtime/AngleLibraries.apk" ] || echo observer=1
[ ! -f "$base/runtime/redroid/redroid-x86_64.oci-build.json" ] || echo image=1
[ ! -f "$base/runtime/translated/redroid-x86_64.oci-build.json" ] || echo translated=1
if command -v docker >/dev/null && timeout 6 docker --host unix:///var/run/docker.sock info >/dev/null 2>&1; then
  echo engine=1
  docker --host unix:///var/run/docker.sock ps -a --format '{{.Image}} {{.Names}}' |
    awk 'tolower($0) ~ /redroid/{count++} END{print "containers=" count+0}'
fi
if [ "$(id -u)" = 0 ] || sudo -n true 2>/dev/null; then echo admin=1; fi
command -v apt-get >/dev/null && echo apt=1 || true
"""
SYSTEM = r"""
root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo -n "$@"; fi; }
if [ "$packages" != "" ]; then
  root env DEBIAN_FRONTEND=noninteractive apt-get update -qq >"$base/apt.log" 2>&1
  root env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends $packages >>"$base/apt.log" 2>&1
fi
if [ "$docker" = yes ]; then
  if ! grep -qw binder /proc/filesystems; then root modprobe binder_linux devices=binder,hwbinder,vndbinder; fi
  if ! systemctl is-active --quiet docker && [ ! -S /var/run/docker.sock ]; then root systemctl start docker; fi
  if ! mountpoint -q /dev/binderfs; then
    root install -d -m 0755 /dev/binderfs
    root mount -t binder binder /dev/binderfs
  fi
fi
"""


def inspect(link):
    raw = link.run(PROBE, error="无法检测 Linux，请确认 SSH 账号可执行 bash，或直接连接已运行的 ALAS 控制台。")
    values = dict(row.split("=", 1) for row in raw.splitlines() if "=" in row)
    check(values.get("os") == "Linux", "新部署需要 Linux。已有控制台请指定其服务端口。")
    fields = "libraries kvm binder mounted docker engine python3 adb uv curl admin apt web installed alas observer image translated"
    fields += " kvmDevice kvmGroup binderModule enabledKvm enabledRedroid dockerGroup dockerAccess"
    result = {key: values.get(key) == "1" for key in fields.split()}
    package = values.get("binderPackage", "")
    if result["apt"] and re.fullmatch(r"linux-modules-extra-[0-9][0-9a-z.+-]{1,80}", package):
        result["binderPackage"] = package
    result["engine"] = result["engine"] or (result["dockerAccess"] and result["dockerGroup"])
    result["canKvm"] = result["kvm"] or (result["admin"] and result["kvmGroup"])
    result["canRedroid"] = result["binder"] or (result["admin"] and (result["binderModule"] or bool(result.get("binderPackage"))))
    result.update({key: int(values.get(key, "0")) for key in ("memory", "cpus", "free", "containers")})
    result["arch"] = values.get("arch", "")[:30]
    if "control" in values:
        active = re.fullmatch(r"([1-9][0-9]{3,4}) (agent|standalone)", values["control"])
        check(active and 1024 <= int(active[1]) <= 65535 and int(active[1]) != 5037, "运行服务正在启动，请稍后重连。")
        result.update(controlPort=int(active[1]), managed=active[2] == "agent")
    return result


def connect(link):
    """An existing standalone console can be adopted without installing or restarting anything."""
    try:
        if link.client is not None:
            info = link.attach()
            return {"ready": True, "native": bool(info.get("linux"))}
    except Exception:
        pass
    info = inspect(link)
    active = info.get("controlPort")
    if active or info["installed"]:
        try:
            if active:
                link.port = active
            if info.get("managed", True):
                read_secret(link)
            else:
                link.secret = ""
            link.attach()
            info["ready"] = True
        except Exception:
            link.ready = False
            check(not active, f"已有独立服务占用数据目录，请核对端口 {active} 的转发权限，稍后重连。")
    return info


def read_secret(link):
    token = link.run('cat "$base/agent.key"', error="请先部署或启动 Linux 执行端。")
    check(re.fullmatch("[0-9a-f]{64}", token), "无法验证 Linux 执行端。")
    link.secret = token


def start(link, progress):
    check(not link.ready, "已连接，无需重复启动。")
    info = inspect(link)
    if info["enabledRedroid"] and (not info["mounted"] or not info["engine"] and not info["dockerGroup"]):
        try:
            link.run('packages=""; docker=yes; ' + SYSTEM, timeout=60)
        except ConsoleError:
            progress("Redroid 所需服务未就绪，仍可连接其他模拟器。")
    progress("启动 Linux 独立运行服务")
    link.run('cd "$base/current"; python3 -Bu scripts/python/linux_host.py start --home "$base" --port '
             + str(link.port), timeout=60, error="远程服务启动失败，请检查 agent.log。")
    read_secret(link)
    for attempt in range(8):
        try:
            link.attach()
            return
        except Exception:
            if attempt == 7:
                raise ConsoleError("远端服务已启动，请检查 SSH 端口转发权限后重连。") from None
            time.sleep(.5)


def application_files(*, include_core=True):
    """No device data, .git, local profiles, keys, account logs or build trees."""
    install.checked_patch()
    files = [ROOT / name for name in (
        "requirements-runtime.txt", "requirements-webui.txt", "requirements-core.txt",
        "LICENSE", "THIRD_PARTY_NOTICES.md", "ALAS-Linux.sh", "scripts/wsl/manage-redroid-local-dev.sh",
        "integration/alas/upstream-lock.json", "integration/alas/support-matrix-ledger.json",
        "integration/alas/combat-observer-manifest.json",
        "integration/alas/0001-semantic-oracle-hooks.patch", "integration/alas/series/series.json",
    )]
    manifest = json.loads((ROOT / "integration/alas/series/series.json").read_text(encoding="utf8"))
    files.extend(ROOT / row["path"] for row in manifest["members"])
    modules = ROOT / "integration/alas/series/modules.json"
    if modules.is_file():
        files.append(modules)
    files.extend(ROOT / "scripts/python" / (name + ".py") for name in (
        "linux_host", "run_alas_webui", "run_alas_configured_scheduler_live",
        "run_alas_configured_task_live", "run_alas_agent_live", "run_alas_setup_login",
        "launch_wsl_avd", "build_alas_patch_series", "bootstrap_alas_webui", "choose_alas_source",
    ))
    for directory, extensions in (
        ("python/alas_headless", {".py", ".tcss"}), ("python/autoscript_core", {".py"}),
        ("webui/dist", {".css", ".js", ".svg", ".woff2", ".html", ".png", ".ico"}),
    ):
        if directory != "python/autoscript_core" or include_core:
            files.extend(f for f in (ROOT / directory).rglob("*") if f.suffix in extensions and f.is_file())
    check(ROOT / "webui/dist/index.html" in files and
          (not include_core or ROOT / "python/autoscript_core/runtime_command.py" in files),
          "请先在本机运行 ALAS-Web.cmd 准备运行库和前端。")
    return files


def application(target):
    files = application_files()
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for path in sorted(files, key=lambda member: member.relative_to(ROOT).as_posix()):
            check(path.is_file() and path.resolve() == path, "安装文件缺失或已重定向。")
            # Keep source timestamps and desktop filesystem metadata out of the archive.
            entry = zipfile.ZipInfo(path.relative_to(ROOT).as_posix())
            entry.create_system = 3
            contents = path.read_bytes()
            archive.writestr(entry, contents.replace(b"\r\n", b"\n") if path.suffix == ".sh" else contents,
                             compress_type=zipfile.ZIP_DEFLATED, compresslevel=3)


def _system(link, info, docker, kvm, progress, *, download_en=False):
    packages = []
    if not info["python3"]:
        packages += ["python3", "ca-certificates"]
    if docker and not info["binder"] and info.get("binderPackage"):
        packages.append(info["binderPackage"])
    if docker and not info["docker"]:
        packages += ["docker.io"]
    if download_en and info["apt"] and info["admin"] and not info.get("curl"):
        packages.append("curl")
    if kvm and info["apt"] and info["admin"] and not info.get("libraries"):
        packages += ["libnss3", "libx11-6", "libxcomposite1", "libxdamage1", "libxfixes3",
                     "libxi6", "libxtst6", "libxrandr2", "libpulse0", "libglu1-mesa", "libxkbcommon0"]
    prepare = docker and (not info["engine"] or not info["mounted"])
    if packages or prepare:
        check(info["admin"] and (not packages or info["apt"]),
              "安装系统依赖需要 Debian/Ubuntu 的 root 或免密 sudo。也可先安装依赖再连接。")
        progress("准备 Linux 系统依赖" + ("及 Binder、Docker" if docker else ""))
        link.run("mkdir -p \"$base\"; packages=" + shlex.quote(" ".join(packages))
                 + "; docker=" + ("yes" if prepare else "no") + "; " + SYSTEM,
                 timeout=1200, error="系统依赖准备失败，请检查 Linux 数据目录的 apt.log 和内核支持。")
    if docker:
        updated = inspect(link)
        check(updated["mounted"], "Binder 设备尚未就绪，请核对当前内核的 binder_linux 模块和 binderfs。")
        check(updated["engine"] or updated["admin"] and updated["dockerGroup"],
              "请检查 Docker 服务和当前用户对 Docker 的访问权限，重新登录 SSH 后重试。")


def deploy(link, info, selected, options, progress, *, seed=None):
    updating = getattr(options, "action", "") == "update"
    if updating:
        check(link.ready and link.secret and info.get("managed") and info.get("controlPort") == link.port
              and info.get("installed") and info.get("alas"), "仅支持更新本工具部署并连接的 Linux 执行端。")
        check(not any((options.kvm, options.image, options.translated, options.observer)),
              "在线更新只传输执行端程序，请在软件设置中管理安装包。")
    else:
        check(not link.ready, "此主机已连接，请使用当前服务。")
    check(info["arch"] == "x86_64", "当前镜像和 Linux 运行包需要 x86_64。")
    if not updating:
        check(info["free"] > 3072, "主机可用空间不足，请至少预留 3 GB 运行空间。")
    docker = options.image or options.translated
    check(not docker or info.get("canRedroid", info["binder"]), "当前内核没有 Binder，无法创建 Redroid。可使用 KVM 或接入已有设备。")
    check(not options.kvm or info.get("canKvm", info["kvm"]), "当前主机无法访问 /dev/kvm。")
    check(not options.observer or selected.observer, "请先在本机软件设置里选择无渲染组件。")
    if not updating:
        _system(link, info, docker, options.kvm, progress, download_en=options.translated)
    token = secrets.token_hex(12)
    stage = link.run('mkdir -p "$base"; cd "$base"; mkdir .stage-' + token + '; cd .stage-' + token + '; pwd -P')
    check(re.fullmatch(r"/[a-zA-Z0-9._/+-]+/\.stage-" + token, stage), "Linux 用户目录不支持该路径。")
    try:
        with tempfile.TemporaryDirectory(prefix="alas-deploy-") as temp:
            temp = Path(temp)
            progress("整理独立运行文件")
            app = temp / "app.zip"
            patch, commit = install.checked_patch()
            patch_digest = sources.digest(patch)
            application(app)
            files = {"app.zip": app}
            if not info["alas"]:
                if seed is None:
                    install.prepare_alas(temp / "alas", progress)
                    progress("准备原生 ALAS 文件")
                    seed = Path(shutil.make_archive(str(temp / "alas"), "zip", temp / "alas"))
                files["alas.zip"] = seed
            if options.observer and not info["observer"]:
                sources.observer_identity(selected.observer)
                files["AngleLibraries.apk"] = selected.observer
            for key, path in (("image", selected.artifact), ("translated", selected.choices.get("enImage"))):
                if not getattr(options, key) or info[key]:
                    continue
                check(path, "请先在本机软件设置中选择所需镜像。")
                directory = Path(path)
                meta = sources.image_identity(directory)
                archive = directory / (sources.OCI + ".tar")
                check(sources.digest(archive) == meta["archive"]["sha256"], "本地镜像校验失败。")
                files[key + ".tar"] = archive
                files[key + ".json"] = directory / (sources.OCI + "-build.json")
            check(install.checked_patch()[1] == commit and sources.digest(patch) == patch_digest,
                  "部署期间 ALAS 版本发生变化，请重新部署。")
            hashes = {}
            for name, path in files.items():
                progress("正在传输 " + name)
                hashes[name] = sources.digest(path)
                link.put(path, stage, name, progress)
            progress("核验上传文件与运行状态" if updating else "核验上传文件并安装依赖")
            installer = (Path(__file__).parent / "stage.py").read_text(encoding="utf8")
            link.run('cd "$base/.stage-' + token + '"; python3 -B -c ' + shlex.quote(installer)
                     + " " + shlex.quote(json.dumps(hashes)) + (" --kvm" if options.kvm else "")
                     + (" --redroid" if docker else "") + (" --update " + str(link.port) if updating else ""),
                     timeout=2400, progress=progress, error="安装失败，请检查服务器磁盘、网络和 install.log。")
    finally:
        # Delete only files in this private, random, directly created staging directory.
        try:
            link.run('cd "$base"; if [ -d .stage-' + token + ' ] && [ ! -L .stage-' + token
                     + ' ]; then rm -rf -- .stage-' + token + '; fi')
        except Exception:
            progress("临时文件尚未清理，请检查部署目录下的 .stage-" + token)
    if updating:
        link.attach()
    else:
        start(link, progress)


def transfer(link, kind, source, progress):
    """The sender owns the picker. Only a single installation medium crosses the link."""
    check(link.secret, "请连接通过本工具部署的 Linux 服务后传输文件。")
    token = secrets.token_hex(12)
    stage = link.run('mkdir -p "$base/imports"; cd "$base/imports"; mkdir .stage-'
                     + token + '; cd .stage-' + token + '; pwd -P')
    check(re.fullmatch(r"/[a-zA-Z0-9._/+-]+/imports/\.stage-" + token, stage), "无效的暂存目录。")
    try:
        if kind in ("image", "enImage"):
            meta = sources.image_identity(source)
            check(sources.digest(source / (sources.OCI + ".tar")) == meta["archive"]["sha256"], "镜像校验失败。")
            files = {name: source / name for name in (sources.OCI + ".tar", sources.OCI + "-build.json")}
        elif kind == "observer":
            sources.observer_identity(source)
            files = {"AngleLibraries.apk": source}
        elif kind == "obb":
            check(re.fullmatch(r"main\.[0-9]+\.com\.YoStarEN\.AzurLane\.obb", source.name), "请选用美服主 OBB。")
            files = {source.name: source}
        else:
            check(kind in ("game", "enGame") and source.suffix.lower() in (".apk", ".apks", ".xapk"),
                  "请选用游戏安装包。")
            files = {"game" + source.suffix.lower(): source}
        for name, path in files.items():
            progress("正在传输 " + name)
            expected = sources.digest(path)
            link.put(path, stage, name, progress)
            link.run('cd "$base/imports/.stage-' + token + '"; test "$(sha256sum ' + name
                     + ' | cut -d " " -f1)" = ' + expected, timeout=600, error="远端安装文件校验未通过。")
        link.run('cd "$base/imports"; test ! -e ' + token + '; mv -T -- .stage-' + token + " " + token)
        return token
    finally:
        link.run('cd "$base/imports"; if [ -d .stage-' + token + ' ] && [ ! -L .stage-' + token
                 + ' ]; then rm -rf -- .stage-' + token + '; fi')
