<div align="center">

<img src="webui/public/observer-zero.png" width="148" height="148" alt="闭眼抱着玩偶的观察者零">

# ALAS Headless

**无需睁眼，亦能观测一切。**

干掉图像渲染，让《碧蓝航线》跑到更多设备上。

[![ANGLE NULL](https://img.shields.io/badge/ANGLE-NULL-0078D4?style=flat-square)](docs/architecture.md)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square)
[![GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-2452A3?style=flat-square)](LICENSE)

**简体中文** · [English](README.en.md)

[快速开始](#快速开始) · [版本下载](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) · [任务支持](#任务支持) · [使用指南](docs/operator-webui.zh-CN.md) · [常见问题](#常见问题) · [贡献指南](#贡献指南)

</div>

ALAS Headless 通过 ANGLE NULL 跳过画面绘制，让《碧蓝航线》客户端在黑屏下照常运行。[AzurLaneAutoScript（ALAS）](https://github.com/LmeSzinc/AzurLaneAutoScript) 直接从 Unity 读取按钮、文字、地图和战斗状态，沿用原有的任务调度、导航和战斗逻辑。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/overview-dark.png">
  <img src="docs/images/readme/overview-light.png" width="100%" alt="ALAS 运行总览，左侧是任务计划，右侧显示科研队列剩余时间、资源和 ANGLE NULL 运行模式">
</picture>

*上图用留存数据回放「运行总览 → 游戏状态」中的科研倒计时和资源读数。下方截图来自离线配置、模拟设备和终端演示，均未连接真实账号。*

## 控制台里能做什么

| [实例管理](docs/operator-webui.zh-CN.md#第一次使用) | [任务管理](docs/operator-webui.zh-CN.md#使用真实任务) |
| :--- | :--- |
| [![实例管理中的 MuMu 和 WSL Redroid 设备](docs/images/readme/instances.png)](docs/images/readme/instances.png) | [![按分类、启用状态和到期时间筛选 ALAS 任务](docs/images/readme/tasks.png)](docs/images/readme/tasks.png) |
| 连接已有模拟器，或新建独立 Android 实例。国服和美服分别管理安装与无渲染状态。 | 导入 ALAS 配置，查看下次运行时间，调整优先级，或让一批任务立即到期。 |
| **[科研与任务设置](docs/web-task-validation.zh-CN.md)** | **[终端控制台](docs/operator-tui.zh-CN.md)** |
| [![科研资源开关和自定义过滤器](docs/images/readme/research.png)](docs/images/readme/research.png) | [![终端里的模拟任务、排期和战斗日志](docs/images/readme/terminal.png)](docs/images/readme/terminal.png) |
| 沿用 ALAS 的科研过滤器、舰队和出击条件。Web 自动保存任务参数，ALAS 下次读取时生效。 | 用键盘查看任务队列和日志。终端可以独立运行，也可以连接本机 Web 服务。 |

## 快速开始

**Windows x64 桌面版**可在 [GitHub Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) 下载。0.2.0 起，选安装包 `ALAS-Headless-版本号-x64.exe` 或完整解压 `-portable.zip` 即可使用。桌面版内置控制台、ALAS、Python、ANGLE NULL 和美服 ARM64 组件，无需单独下载这些附件。使用 MuMu Android 15 时，在实例管理中连接已有实例、启用无渲染，再选择模板和区服。停止任务并退出后自动应用已下载的稳定更新。[安装、更新与回退说明](docs/desktop-release.zh-CN.md)

> [!IMPORTANT]
> **一键安装能简化部署，但不能保证游戏在每台设备上都能跑起来。** 我们在同一台电脑上测试 MuMu 6.8.21.0 时，Android 12 实例无法持续读取游戏状态，换到 Android 15 副本后就能进入母港、收取奖励。[查看实测记录](docs/mumu-system-angle-20261223.zh-CN.md)
>
> 如果你的环境和[已测试的组合](#选择运行环境)不同，请预留一些时间看日志、查文档，必要时调整配置。已经装过但跑不起来？可以[让 AI 帮你排障](#排障与反馈)。

### 让 AI 帮你安装

把下面这段话复制给能操作本机终端和浏览器的 AI 助手。已有下载包就把目录告诉它，知道要用哪个模拟器和区服也可以一起说。登录时请自己在游戏里操作。

```text
请按以下指南在这台电脑上安装并配置 ALAS Headless。
https://github.com/helenananaa/AzurLaneAutoScript-Headless/blob/main/docs/ai-setup.md
先检查环境，优先复用已有安装并保留数据。需要登录时让我接手。
请验证无渲染模式下能否读到母港状态，不要启动调度。如果失败，请排查原因并说明还缺什么。
```

[查看 AI 安装指南](docs/ai-setup.md) · [不接设备先试用](#不接设备先试用) · [连接游戏](#连接游戏) · [Linux 与远程主机](#linux-与远程主机)

手动安装可在 [Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) 选择版本，或在仓库首页点 **Code → Download ZIP** 获取源码并解压。

### 不接设备先试用

Windows 源码版需要 Git、PowerShell 7、[uv](https://docs.astral.sh/uv/) 和 Node.js 22.12+（含 npm）。在仓库根目录打开 PowerShell，运行下面两条命令。首次运行需要联网。

```powershell
uv run --no-project --python 3.11 scripts/python/bootstrap_alas_webui.py
.\.venv\Scripts\python.exe scripts/python/run_alas_webui.py --demo --open
```

浏览器会打开[本机演示](http://127.0.0.1:25550/)。可以试着停止调度、编辑任务，再重新启动。演示无需游戏、模拟器或账号，关闭演示服务后修改即丢弃。也可以[只试用终端](docs/operator-tui.zh-CN.md#安装与试用)。

### 连接游戏

Windows 启动器需要 Git、PowerShell 7、uv 或 Python 3.11。构建前端需要 Node.js 22.12+ 和 npm，已有预构建 WebUI 时可跳过。

**源码不含游戏、无渲染组件或 Redroid 镜像。** 实机运行前，在「软件设置」中检查与设备架构和客户端匹配的组件。

1. **打开控制台。** 双击 [ALAS-Web.cmd](ALAS-Web.cmd)，等待[本机控制台](http://127.0.0.1:25551/)打开。新建配置或导入原有的 ALAS `config/*.json`。打开控制台不会启动任务。
2. **准备设备。** 在「实例管理」连接已有模拟器，或按环境检测结果新建实例。选择目标客户端，安装或复用游戏，再点「启用无渲染」。切换过程中可能重启模拟器。
3. **选择区服。** 在「ALAS 设置」选好模拟器、客户端和区服，点击「保存连接」。需要登录时，用「实例管理 → 临时登录」在官方客户端完成授权，结束后恢复无渲染。
4. **测试连接。** 在「实例管理」启动游戏，必要时点击「ALAS 继续登录」。核对账号和区服，回到「ALAS 设置」点「测试连接」。此时「游戏状态」显示的是单次读数，标为「上次检测」。
5. **启动调度。** 在「任务管理」核对已启用的任务、关卡和停止条件，点击「启动」。任务运行时查看「游戏状态」是否显示「持续更新」。要结束运行，点击「请求停止」并等待当前任务交接。

> [!WARNING]
> 启动前请检查购买和资源消耗设置。ALAS 会按配置自动消费游戏资源。支持不限次数的任务设为 `RunCount=0` 时不会按次数停止。

[完整安装与登录步骤](docs/operator-webui.zh-CN.md) · [接入已有运行包](docs/local-runtime-entry.zh-CN.md#日用入口) · [配置美服](docs/en-restart-20261220.zh-CN.md)

### 选择运行环境

| 环境 | 准备条件与实测范围 |
| --- | --- |
| MuMu | Android 15 需要 Root，美服另需 ARM64 转发组件。国服、美服分别在独立副本上验证了启动、收取奖励、返回母港和恢复渲染。[双服记录](docs/mumu-system-angle-20261223.zh-CN.md) |
| Windows AVD | 需要 WHPX 和匹配的 Android 镜像。已跑通[国服普通 12-4](docs/campaign-camera-refresh-20261022.zh-CN.md)。 |
| WSL2 Redroid | 需要支持 Binder 的内核、Docker 和匹配镜像。在 x86_64 上运行实测的美服客户端还需要 ARM64 转译。这是国服、美服日常和大世界的主要实测环境。[环境准备](docs/local-wsl-redroid-dev.zh-CN.md) |
| Linux / WSL KVM | 主机需可读写 `/dev/kvm`。按[运行环境支持表](docs/runtime-support-matrix.md)检查主机和镜像兼容性。 |
| Apple Silicon | [M1 验证](docs/mac-apple-silicon-hvf-login-validation-report.md)仅覆盖登录页、游戏恢复、Android 重启和实例清理。 |

### Linux 与远程主机

在 x86_64 主机上准备 Bash、Git、Python 3、uv、Node.js 22.12+ 和 npm。在仓库根目录执行 `bash ALAS-Linux.sh`。本机交互登录需要图形桌面和 scrcpy。

无桌面的服务器可从 Windows「实例管理 → 添加主机」通过 SSH 连接，先核对主机指纹。断开桌面连接不会向远端调度器发送停止请求。[Linux、WSL 与远程部署](docs/remote-linux.zh-CN.md)

## 任务支持

下面是不同实机测试中完成过的操作。具体结果取决于客户端版本、设备和任务分支。

| 场景 | 已验证的例子 |
| --- | --- |
| 国服日常 | [科研中断后接续同一项目、港口商店兑换](docs/managed-opsi-20261221.zh-CN.md) |
| 美服日常 | Washington 服的[委托派遣、科研入队、困难 12-2](docs/en-commission-research-guild-hard-20261220.zh-CN.md)和[战术学院开课](docs/en-capacity-tactical-20261220.zh-CN.md) |
| 主线出击 | [Windows AVD 与 WSL Redroid 普通 12-4](docs/campaign-camera-refresh-20261022.zh-CN.md)，由 ALAS 选择路线和处理战斗 |
| 大世界 | [国服深渊、要塞、普通仲裁](docs/managed-opsi-20261221.zh-CN.md)及[美服探索、档案战斗、港口兑换](docs/en-opsi-20261220.zh-CN.md) |

菜单和字段来自已安装的 ALAS。能编辑某项配置，只能说明控制台能读写它。判断某个任务能否在游戏里完成，请查[配置项支持表](docs/alas-config-support-matrix.md)和[实机记录](docs/status.md#december-2026-field-notes)。长期无人值守和真实多账号并发仍在验证中。

## 常见问题

**黑屏是卡死了吗？**

启用 ANGLE NULL 后黑屏是正常现象。先看「游戏状态」是否显示「持续更新」，再看任务日志。如果只显示「上次观测」或序号不再变化，请检查前台游戏、登录状态及无渲染组件，重新检测连接。

**已有 MuMu Android 12，能直接用吗？**

实测的 MuMu 6.8.21.0 Android 12 未能持续读取游戏状态。可以在设备卡上选择「复制到 Android 15」，验证副本后再切换配置。副本可能包含登录数据，请勿同时运行同一角色。[迁移与恢复](docs/operator-webui.zh-CN.md#mumu-原地切换)

**能管理多个账号吗？**

独立 Web 控制台可在不同设备上并行运行多份模板。切换标签后，已启动的调度继续在后台运行。每个模板单独启停，同一设备同时只能由一个调度器使用。需要自动轮换时，将各账号的运行包接入 [AutoScriptCore](docs/autoscript-host-v2.zh-CN.md)。

**一个任务报错，其他任务还能继续吗？**

「任务管理」顶部的「报错自动停用单个任务」默认开启，需要同时开启 ALAS 的错误处理。调度器会记录重读、延后、重启请求和自动停用。遇到输入结果不明、设备身份变化等情况会保留现场。详见[长时间运行、自动接续和离线回放](docs/long-running-recovery.zh-CN.md)。

**使用自动化有账号风险吗？**

有。请自行评估账号风险，遵守游戏服务条款。登录凭据只在官方客户端输入，反馈问题时请隐去账号、设备标识和密钥。

## 工作原理

```mermaid
flowchart LR
    U["Unity 游戏状态"] --> S["读取页面与可用控件"]
    S --> A["ALAS 选择操作"]
    A --> T["核对目标并操作"]
    T --> U
```

| 环节 | 常规 ALAS | ALAS Headless |
| --- | --- | --- |
| 获取画面信息 | 从游戏截图识别按钮、文字和地图 | ANGLE NULL 跳过场景绘制，从 Unity 读取结构化状态 |
| 领取委托奖励 | 从画面定位领取按钮，操作后再次识别 | 核对当前页面、遮挡和实际接收点击的控件，操作后读取新状态确认结果 |
| 决定下一步 | ALAS 调度、导航、战斗和重试 | 仍由 ALAS 执行相同的任务逻辑 |

如果状态过期、目标不唯一或操作结果无法确认，适配层会停下这一步。没有截图、OCR 或猜坐标的后备路径。

## 排障与反馈

已有安装遇到问题时，把失败步骤和下面这段话一起发给 AI 助手。

```text
请按以下指南排查我现有的 ALAS Headless 安装。
https://github.com/helenananaa/AzurLaneAutoScript-Headless/blob/main/docs/ai-setup.md
从最早失败的步骤查起，对照本机环境、项目文档和脱敏日志。
先保留现场，不要重装、重置、改绑或启动调度。修复后复测原问题。
如果仍未解决，请按仓库的中文故障表单整理一份脱敏 Issue 草稿，不要代发。
```

我们在 [docs](docs/) 里保留了不同设备的实测记录、失败原因和修复过程。排查时，先按 CPU 架构、系统版本和日志里的第一条报错缩小范围。例如，同样是 Redroid，两次测试遇到的问题就很不同。

- 在 [x86_64 上运行美服客户端](docs/en-opsi-20261220.zh-CN.md)时，镜像需要支持 ARM64 转译。
- 在一台 [ARM64 服务器](docs/arm64-redroid-end-to-end-runbook.zh-CN.md#48-bit-va-与旧-luajit)上，系统把游戏库映射到了内置旧版 LuaJIT 无法表示的高地址，游戏报 `bad light userdata pointer` 后退出。

**欢迎[提交 Issue](https://github.com/helenananaa/AzurLaneAutoScript-Headless/issues/new/choose)，即使还没有找到解决办法。** 可以先[搜索已有问题](https://github.com/helenananaa/AzurLaneAutoScript-Headless/issues)。报告故障时，请按表单填写环境和复现步骤，从「运行总览 → 日志 → 导出」中摘取首条错误及前后几行。若控制台打不开，贴启动窗口的报错即可。请移除账号信息、设备标识、主机地址和密钥。

维护者手头的设备有限，有些问题只能在特定环境下复现，无法承诺修复时间。如果你在自己的设备上解决了问题，尤其欢迎提交关联该 Issue 的 [Pull Request](https://github.com/helenananaa/AzurLaneAutoScript-Headless/pulls)，说明改了什么、如何验证。暂时无法复现的问题可能会标记为 `help wanted`，欢迎有相同环境的用户帮忙复测、补充文档或修复代码。

## 贡献指南

ALAS Headless 以 [AzurLaneAutoScript（ALAS）](https://github.com/LmeSzinc/AzurLaneAutoScript) 为上游，主要适配无渲染环境下的感知层和输入层，复用原版 ALAS 的游戏决策逻辑。我们通过跟踪上游更新引入新功能和通用修复。

### 开发原则

- 优先复用原版 ALAS 的任务状态机、调度、导航和战斗逻辑，避免在适配层独立维护另一套游戏状态机。
- 欢迎改进无渲染适配、运行环境兼容性、性能、异常恢复、调度可靠性和用户体验。
- 如果确实需要调整游戏控制流程，请在 PR 中说明 Headless 的具体适配需求，尽量缩小与上游的差异，并提供回归测试或离线回放。详见[开发规范](AGENTS.md#runtime-ownership)。

### Issue 和 Pull Request 应该提交到哪里？

- 如果游戏决策或任务流程的问题**在原版 ALAS 中也能复现**，请将 Issue 或修复 PR 提交到[上游仓库](https://github.com/LmeSzinc/AzurLaneAutoScript)。本仓库原则上不独立维护此类通用修复或功能更新。
- 如果问题**仅在 Headless 中出现**，请向[本仓库提交 Issue](https://github.com/helenananaa/AzurLaneAutoScript-Headless/issues/new/choose) 或修复 PR，并附上运行环境、复现步骤和脱敏日志。
- 如果**暂时无法判断问题来源**，欢迎先在本仓库反馈，我们一起排查。向本仓库反馈无需先在原版中复现。

ALAS Headless 是独立维护的衍生项目。上游维护者没有为 Headless 提供适配、兼容性保障或技术支持的义务。**向上游报告故障前，请先在未经 Headless 修改的原版 ALAS 中确认能够复现。请勿向上游提交 Headless 特有的问题或适配请求。**

### 参与开发

- [架构](docs/architecture.md) · [Python 适配层](python/alas_headless) · [ANGLE 补丁](patches/angle) · [Unity 观察器](overlays/angle-g3) · [验证项目](unity/HeadlessContract)
- [ALAS 接入](integration/alas/README.md) · [上游版本](integration/alas/upstream-lock.json) · [适配任务表](docs/alas-adaptation-task-board.zh-CN.md) · [Web 配置核验](docs/web-task-validation.zh-CN.md)
- [WebUI 构建和测试](docs/operator-webui.zh-CN.md#开发验证) · [Core 插件](python/alas_headless/core_plugin_v2.py) · [验收标准](docs/acceptance-gates.md)

## 致谢与许可

感谢 [ALAS](https://github.com/LmeSzinc/AzurLaneAutoScript) 提供任务与调度逻辑，[AzurPilot](https://github.com/wess09/AzurPilot) 提供 Web 和终端界面基础，以及 [ANGLE](https://chromium.googlesource.com/angle/angle) 提供图形后端。

本项目为独立研究项目，与《碧蓝航线》权利方、ALAS 维护者、Google/ANGLE 和 Unity 均无隶属或背书关系。除另有标注外，项目采用 [GPL-3.0-only](LICENSE)。ANGLE 相关文件保留原有 BSD 风格许可。观察者零为非官方同人形象。分发前请查阅[第三方许可与署名](THIRD_PARTY_NOTICES.md)。

<div align="center">

**观测结束，实验仍在继续。**

[返回顶部](#alas-headless) · [Star History](https://www.star-history.com/#helenananaa/AzurLaneAutoScript-Headless&Date)

</div>
