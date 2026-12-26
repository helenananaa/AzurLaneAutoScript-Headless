"""Trusted local picker for desktop configuration and device management. File paths never originate in WebUI requests."""

import sys
import tkinter as tk
from tkinter import filedialog, messagebox

LABELS = {
    "sshKey": "选择本机 SSH 私钥（仅供本次认证）",
    "image": "选择 Redroid x86_64 镜像目录（含 .oci.tar 与 .oci-build.json）",
    "bundle": "选择可信的 ALAS Headless 运行包目录（含 manifest.json）",
    "observer": "选择 ANGLE NULL 组件",
    "config": "选择 ALAS 任务配置（.json）",
    "game": "选择国服安装包", "enGame": "选择美服安装包", "obb": "选择美服数据包",
    "sdk": "选择 Android SDK 根目录", "folder": "选择实例数据存放目录",
    "mumuGuest": "选择 MuMu 美服 ARM64 组件（libEGL.so）",
    "mumu": "选择 MuMuManager.exe", "kvm": "选择适用于 Linux 的 Android SDK 目录",
    "enImage": "选择已适配美服的 Redroid 镜像目录",
    "adb": "选择 Android SDK 的 adb.exe",
    "mirror": "选择 scrcpy.exe",
}


def main(kind):
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    title = LABELS[kind]
    if kind in ("bundle", "image", "folder", "sdk", "kvm", "enImage"):
        value = filedialog.askdirectory(title=title, mustexist=True, parent=root)
    else:
        pattern = {"sshKey": "*", "mumuGuest": "*.so", "adb": "adb.exe", "mirror": "scrcpy.exe", "config": "*.json", "mumu": "MuMuManager.exe",
                   "obb": "*.obb", "game": "*.apk *.xapk *.apks", "enGame": "*.apk *.xapk *.apks"}.get(kind, "*.apk")
        value = filedialog.askopenfilename(title=title, parent=root, filetypes=[(pattern, pattern)])
    if value and kind in ("bundle", "adb", "mirror", "image", "enImage", "sdk", "kvm", "mumu"):
        trusted = messagebox.askokcancel(
            title, "请选择你信任的本机来源。运行包包含可执行程序，镜像将在本机 WSL 中运行。\n\n" + value,
            parent=root, icon="info",
        )
        if not trusted:
            value = ""
    root.destroy()
    sys.stdout.buffer.write(value.encode("utf-8"))


if __name__ == "__main__":
    main(sys.argv[1])
