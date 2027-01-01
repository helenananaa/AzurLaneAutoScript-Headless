# ALAS Headless · AI 安装与排障指南

[English](#english) · [返回 README](../README.md#让-ai-帮你安装)

这份指南供能使用终端和浏览器的 AI 助手执行。目标是在用户指定的设备上读到游戏主页，保留现有配置，交给用户决定启动哪些任务。如果用户只要求排障，直接从[排查现有安装](#排查现有安装)开始。

## 先检查现状

1. 优先使用用户指定的目录和版本。没有本地副本时，从[项目 Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) 选择匹配的平台包。没有合适的包时，将[源码](https://github.com/helenananaa/AzurLaneAutoScript-Headless)放到新目录。记录版本，按该版本的 [AGENTS.md](../AGENTS.md) 和使用指南操作。保留现有安装、数据和本地改动。
2. 区分操作桌面与实际运行游戏的主机。先检查系统、CPU 架构、可用空间、已有控制台、Android 实例和游戏客户端。已有服务时核对版本与主机，避免重复启动。不要中断运行中的任务或占用中的模拟器。
3. 能从环境确认的项目直接检查。设备或区服不明确时，列出候选，一次问清目标实例、国服或美服、是否导入已有 ALAS 配置。用户已有可用环境时优先复用。需要新建大容量磁盘、复制用户数据或更改系统设置时，先说明影响，让用户决定。

## 启动与配置

| 场景 | 操作 |
| --- | --- |
| Windows x64 桌面版 | 优先选择 [完整安装包或免安装 ZIP](desktop-release.zh-CN.md)。0.2.0 起内置 ALAS、Python、ANGLE NULL 和美服 ARM64 组件。使用已有 MuMu Android 15 时由多开器提供 ADB。 |
| Windows 本机源码版 | 在项目根目录运行 `.\ALAS-Web.cmd`。源码版检查 Git、PowerShell 7、uv 或 Python 3.11。缺少预构建 WebUI 时还需 Node.js 22.12+ 和 npm。[首次使用](operator-webui.zh-CN.md#第一次使用) |
| x86_64 Linux 本机 | 检查 Bash、Git、Python 3、uv 和前端构建依赖，在项目根目录运行 `bash ALAS-Linux.sh`。本地交互登录需要桌面和 scrcpy。[独立启动](remote-linux.zh-CN.md#独立在-linux-上启动) |
| Windows 管理 WSL 或远程 Linux | 用「实例管理 → 添加主机」，选择本机 WSL 或用户指定的 SSH 主机。由用户核对指纹，在本机完成认证。使用现有服务或按[部署指南](remote-linux.zh-CN.md)准备执行端。不要把控制台和 ADB 暴露到公网。 |

1. 在启动器报告的地址打开控制台（本机默认 `http://127.0.0.1:25551/`）。确认可以进入实例管理。演示模式只用于预览，不能验证真实设备。
2. 复用用户指定的配置，或新建独立配置。只导入用户选定的 ALAS JSON，保留原文件。到「软件设置」检查 ALAS 运行环境、ADB 和配套无渲染组件。源码不含游戏、无渲染组件或 Redroid 镜像。缺件时明确列出缺少的文件、架构和配置入口。
3. 在「实例管理」检查已有设备，或打开「新建模拟器 → 查看环境检测结果」。按[运行环境](../README.md#选择运行环境)选择可行方案。MuMu 看 Android 版本和 Root，AVD 看 WHPX 或 KVM，Redroid 看 Binder、Docker 和镜像。x86_64 Redroid 运行实测美服客户端还需 ARM64 转译。遇到 MuMu Android 12 不兼容时先看[双服实测](mumu-system-angle-20261223.zh-CN.md)，不要直接覆盖原机。
4. 按[安装和复用游戏](operator-webui.zh-CN.md#安装和复用游戏)准备指定客户端。在「ALAS 设置」选择设备、客户端与区服并保存连接。切换无渲染可能关闭游戏、重启模拟器或改动系统盘，操作前确认实例空闲且用户接受影响。通过控制台「启用无渲染」和「启动游戏」，由项目启动器传入 `-force-gfx-st`。不要手工猜坐标操作游戏。
5. 遇到协议、登录或验证码时交给用户通过[临时登录](operator-webui.zh-CN.md#连接和登录)在官方客户端完成。不要索取密码、验证码或会话文件。用户结束临时登录后，确认已恢复无渲染，按需使用「ALAS 继续登录」。

## 如何验收

在「ALAS 设置」点「测试连接」，核对目标包、前台进程、ANGLE NULL 和连续更新的 Unity 状态。再看「运行总览 → 游戏状态」的本次检测时间及页面。**只有确认当前页面是「游戏主页」才能报告已进入母港。** 能读到登录页时，报告“状态可读，等待登录”。单次检测标为「上次检测」，无需启动调度来获得「持续更新」。[状态说明](operator-webui.zh-CN.md#游戏状态与统计)

交付时列出启动入口、版本、所选环境、已做改动、实测通过的步骤和剩余问题。安装验收不启动调度、不修改任务或消费偏好。不能操作浏览器或无法取得实际状态时，说明未验证的步骤，给出用户需要完成的最小操作。

## 排查现有安装

从最早失败的一步开始，先记录现场。不要通过重装、清空数据或改绑来尝试恢复。

- **控制台打不开**　查启动窗口首条报错、依赖和端口占用。Linux 默认日志在 `~/.local/share/alas-headless/` 下的 `install.log` 和 `agent.log`。
- **实例或游戏不可用**　查运行主机、环境检测结果、设备授权、客户端版本和组件架构。黑屏本身符合预期。检查前台游戏和状态序号，区分尚未登录、资源更新和状态读取失败。
- **任务异常**　从「运行总览 → 日志」提取第一条错误前后的少量记录，对照[任务支持表](alas-config-support-matrix.md)。不要为了复现而自动重跑可能消费资源的任务。

每次只改与故障有关的一项，复测原失败步骤。保留系统代理、DNS、路由和已有设备绑定。仍未解决时，按[中文故障表单](../.github/ISSUE_TEMPLATE/01-bug-zh.yml)整理草稿，区分事实与推测，删除账号、设备标识、主机地址和密钥。不要自动发布。

## English

[Back to the README](../README.en.md#set-up-with-an-ai-assistant)

Use a local terminal and browser. The goal is to verify the port screen on the intended device and leave task selection to the user. For an existing problem, skip to [Troubleshoot](#troubleshoot).

### Inspect first

1. Prefer the user's existing directory and version. Otherwise choose a matching [release](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) or put the [source](https://github.com/helenananaa/AzurLaneAutoScript-Headless) in a new directory. Record the version and follow its [AGENTS.md](../AGENTS.md) and operator guides. Preserve local changes and data.
2. Identify the desktop and the host running the game. Check the OS, CPU architecture, free space, existing services, Android instances and clients. Reuse a matching console. Leave active tasks and busy devices alone.
3. Ask only for choices you cannot infer. List any plausible devices and clarify the instance, CN or EN client, server and profile to import together. Explain the impact and get the user's decision before allocating large disks, copying user data or changing the system.

### Set up

| Target | Entry point |
| --- | --- |
| Windows | Run `.\ALAS-Web.cmd` from the project root. For source installs, check Git, PowerShell 7 and either uv or Python 3.11. Building the WebUI requires Node.js 22.12+ and npm. [First run](operator-webui.zh-CN.md#第一次使用) |
| Local x86_64 Linux | Check Bash, Git, Python 3, uv and frontend dependencies. Run `bash ALAS-Linux.sh` from the root. Interactive login needs a desktop and scrcpy. [Local setup](remote-linux.zh-CN.md#独立在-linux-上启动) |
| WSL or remote Linux from Windows | Select **实例管理 → 添加主机**. Choose local WSL or the designated SSH host. Let the user verify the fingerprint and authenticate locally. Reuse a service or follow the [deployment guide](remote-linux.zh-CN.md). Keep ADB and the console off the public internet. |

1. Open the launcher's URL (local default `http://127.0.0.1:25551/`) and verify access to **实例管理** (Instances). Demo mode cannot validate a device.
2. Use the selected profile or create a separate one. Import only a user-selected ALAS JSON file and keep the original. Check **软件设置** (Software settings) for ALAS, ADB and matching headless components. The source tree excludes the game, drivers and Redroid images. Identify missing files, the required architecture and where to select them.
3. Check existing devices or use **新建模拟器 → 查看环境检测结果**. Choose a [compatible runtime](../README.en.md#choose-a-runtime). Check Android version and root for MuMu, WHPX or KVM for AVD, and Binder, Docker and image compatibility for Redroid. The tested EN client on x86_64 Redroid needs ARM64 translation. For MuMu Android 12, review the [test report](mumu-system-angle-20261223.zh-CN.md) and preserve the original instance.
4. [Install or reuse the selected client](operator-webui.zh-CN.md#安装和复用游戏). Save the device, client and server in **ALAS 设置**. Switching modes may close the game, restart Android or modify the system disk. Check that the device is idle and the user accepts the impact. Use **启用无渲染** and **启动游戏** so the launcher passes `-force-gfx-st`. Do not automate the game with guessed coordinates.
5. Hand agreements, sign-in and codes to the user through [临时登录](operator-webui.zh-CN.md#连接和登录) in the official client. Never request credentials or session files. Once the user ends temporary login, check that headless mode is restored. Use **ALAS 继续登录** if needed.

### Verify

Use **ALAS 设置 → 测试连接**. Check the target package, foreground process, ANGLE NULL and advancing Unity state. In **运行总览 → 游戏状态**, verify the time and page from this check. Only report reaching port when the page is **游戏主页**. A readable login screen still needs sign-in. A one-time check shows **上次检测**. Do not start scheduling to get **持续更新**. [Status details](operator-webui.zh-CN.md#游戏状态与统计)

Report the entry point, version, environment, changes, verified steps and remaining blockers. Leave the scheduler stopped and task and spending preferences unchanged. If browser access or state is unavailable, explain what remains unverified and the smallest action the user needs to take.

### Troubleshoot

Record the first failing step. Preserve the installation, data and bindings.

- **Console** — Check the first launcher error, dependencies and port conflicts. Default Linux logs are `install.log` and `agent.log` under `~/.local/share/alas-headless/`.
- **Device or game** — Check the execution host, environment report, device authorization, client version and component architecture. A black window is expected. Check the foreground game and state number to distinguish sign-in, resource updates and stalled reads.
- **Task** — Check a short excerpt around the first error under **运行总览 → 日志** against the [task matrix](alas-config-support-matrix.md). Do not replay a task that may spend resources just to reproduce the error.

Change one relevant setting at a time and retest the failing step. Preserve proxy, DNS and routing settings. If unresolved, draft an [English bug report](../.github/ISSUE_TEMPLATE/02-bug-en.yml). Separate observations from hypotheses and remove account details, device IDs, host addresses and secrets. Do not post it automatically.
