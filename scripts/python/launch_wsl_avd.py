"""Run a dedicated API 32 AVD as a Linux user. Never modify a system image."""
from __future__ import annotations

import argparse
import os
import re
import signal
import sys
from pathlib import Path

IMAGE = "system-images/android-32/default/x86_64"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("sdk", type=Path)
    parser.add_argument("home", type=Path)
    parser.add_argument("name")
    parser.add_argument("port", type=int)
    parser.add_argument("--create", action="store_true")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    root, name, sdk = args.home.resolve(), args.name, args.sdk.resolve()
    if (not re.fullmatch("alas_[a-f0-9]{16}", name) or root.name != name or not 5554 <= args.port <= 5680
            or args.port % 2 or any(c in str(root) for c in "\n\r")):
        parser.error("invalid AVD identity")
    folder = root / (name + ".avd")
    pid_file = root / "worker.pid"
    if args.stop:
        pid = int(pid_file.read_text())
        process = Path("/proc") / str(pid)
        cmd = (process / "cmdline").read_bytes().decode().split("\0")
        if (pid <= 1 or process.stat().st_uid != os.getuid() or name not in cmd
                or str(args.port) not in cmd or not (process / "exe").resolve().is_relative_to(sdk / "emulator")):
            parser.error("AVD identity changed")
        os.kill(pid, signal.SIGTERM)
        return
    if not os.access("/dev/kvm", os.R_OK | os.W_OK) or not (sdk / IMAGE / "system.img").is_file():
        parser.error("KVM or emulator image missing")
    if root != args.home.absolute():
        parser.error("redirected AVD directory")
    if args.create and root.exists():
        # An earlier boot may have failed after writing the dedicated AVD layout.
        if (not pid_file.is_file() or not (folder / "config.ini").is_file()
                or not (folder / "config.ini").read_text().startswith(f"AvdId={name}\n")
                or f"path={folder}\n" not in (root / (name + ".ini")).read_text()
                or Path("/proc", str(int(pid_file.read_text())), "exe").exists()):
            parser.error("existing AVD identity cannot be confirmed")
    elif args.create:
        root.mkdir(parents=True, exist_ok=False)
        folder.mkdir()
        (root / (name + ".ini")).write_text(f"avd.ini.encoding=UTF-8\npath={folder}\ntarget=android-32\n")
        (folder / "config.ini").write_text(
            f"AvdId={name}\navd.ini.displayname={name}\nimage.sysdir.1={IMAGE}/\n"
            "abi.type=x86_64\nhw.cpu.arch=x86_64\nhw.cpu.ncore=4\nhw.ramSize=4096\n"
            "hw.lcd.width=720\nhw.lcd.height=1280\nhw.lcd.density=240\nhw.keyboard=yes\n"
            "disk.dataPartition.size=64G\ntag.id=default\nshowDeviceFrame=no\n"
        )
    if not (folder / "config.ini").is_file() or folder.resolve() != folder:
        parser.error("missing AVD")
    os.environ.update(ANDROID_AVD_HOME=str(root), ANDROID_SDK_ROOT=str(sdk), ANDROID_HOME=str(sdk),
                      ANDROID_USER_HOME=str(root / ".android"), TMPDIR=str(root))
    os.chdir(root)
    executable = sdk / "emulator/emulator"
    with (root / "launch.log").open("ab") as output:
        os.dup2(output.fileno(), 1)
        os.dup2(output.fileno(), 2)
        pid_file.write_text(str(os.getpid()))
        os.execv(str(executable), [str(executable), "-avd", name, "-port", str(args.port),
                                  "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot", "-accel", "on",
                                  "-gpu", "swiftshader_indirect", "-camera-back", "none", "-camera-front", "none",
                                  "-no-metrics"])


if __name__ == "__main__":
    sys.exit(main())
