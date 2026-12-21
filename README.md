# AzurLaneAutoScript Headless

**简体中文** · [English](README.en.md)

让 [ALAS](https://github.com/LmeSzinc/AzurLaneAutoScript) 在黑屏下跑《碧蓝航线》。游戏照常运行，ANGLE NULL 跳过画面绘制，ALAS 直接从 Unity 读取按钮、文字、地图和战斗状态。选任务、走地图、战斗和重试都沿用 ALAS 的原有逻辑。

即使机器一次只能跑一个实例，也可以让多个账号轮流用。比如账号 A 派完委托，下一项任务还要等半小时。这时队列可以让 A 休眠，确认容器退出后再启动 B。快到 A 的任务时间时，队列会提前安排它启动。

[先看演示](#先看演示) · [本机运行](docs/local-runtime-entry.zh-CN.md) · [多账号队列](docs/operator-agent.zh-CN.md) · [任务支持表](docs/alas-config-support-matrix.md) · [验证记录](docs/status.md)

## 现在能跑什么

实机日常验证主要在 **Windows + WSL2 + Redroid** 上进行。已有运行包的用户可以直接从[日用入口](docs/local-runtime-entry.zh-CN.md#日用入口)开始。第一次接触项目，建议先试下面的模拟队列。

| 场景 | 最近的结果 |
| --- | --- |
| 国服日常 | 12 月 21 日的配置启用了 24 类日常，其中 13 类属于大世界。实测中断后接着完成了同一个科研项目，最后一段在 22:30 到点后 3 秒退出。[日用接续记录](docs/managed-opsi-20261221.zh-CN.md) |
| 美服日常 | Washington 服使用独立的配置、计时和运行锁。实测完成了委托派遣、科研入队、战术学院开课和困难 12-2 三次出击。[日常任务](docs/en-daily-20261220.zh-CN.md) · [出击与科研](docs/en-commission-research-guild-hard-20261220.zh-CN.md) · [战术学院与仓库](docs/en-capacity-tactical-20261220.zh-CN.md) |
| 大世界 | 国服分段完成了深渊、要塞和普通仲裁。困难仲裁单独测试。美服验证了重启后继续探索、档案战斗和港口兑换。[国服进展](docs/managed-opsi-20261221.zh-CN.md#大世界与原有日常) · [美服进展](docs/en-opsi-20261220.zh-CN.md) |
| 主线出击 | Windows AVD 和 WSL Redroid 都用同一套适配代码跑完了普通 12-4，路线由 ALAS 原生地图逻辑决定。[查看过程](docs/campaign-camera-refresh-20261022.zh-CN.md) |
| 多账号排队 | 支持常驻、弹性和轮换三种模式。离线测试模拟了 10 个实例运行 24 小时，期间重启节点 23 次。[查看规则](docs/operator-agent.zh-CN.md) |
| 统一工作台 | AutoScriptCore 的 Web 和终端可以查看任务、额度、运行记录和实例状态。固定模板下有 50 个调度任务、60 个配置面板、861 个可见字段，其中 19 个允许编辑。[查看接入说明](docs/autoscript-host-v2.zh-CN.md) |

实机记录来自分段测试。国服的 24 类任务是当天启用的范围，美服也只执行了当时到期的任务。完整日程、失败和恢复过程见[验证记录](docs/status.md#december-2026-field-notes)。

## 先看演示

准备 Windows、PowerShell 7、Python 3.11 和 [uv](https://github.com/astral-sh/uv)。把本仓库和 [AutoScriptCore](https://github.com/helenananaa/AutoScriptCore) 放在同一个新目录下，保留两个仓库的原名。以下命令从 **AutoScriptCore 目录**执行，使用支持 `-Games alas` 的宿主版本。

```powershell
uv build --wheel --out-dir dist
pwsh -File tools/setup-local.ps1 -Games alas
.\AutoScript.cmd --demo --sdk-v2 alas --open
```

打开[本机工作台](http://127.0.0.1:25570/)，选择「碧蓝航线 · 日用」。先看「运行额度」里的出击上限，再打开「执行记录」看模拟任务。另开一个终端运行 `.\AutoScript-TUI.cmd`，可以看到同一个队列。演示全程使用模拟数据，无需游戏账号或 Android 设备。

只想看账号怎么轮换？完成上面的环境准备后，在本仓库根目录执行下面的命令。

```powershell
..\.venv\Scripts\python.exe scripts/python/run_alas_agent.py --demo --slots 1 --seconds 210
```

模拟时钟会快进。第 22 秒，A 休眠、B 启动。第 76 秒，三个实例都在等待，槽位占用降到 `0/1`。第 190 秒，A 再次启动。

## 接入已有运行包

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 查看一个账号的排期和最近一次运行 | [独立终端](docs/operator-tui.zh-CN.md) 或 [独立 Web 控制台](docs/operator-webui.zh-CN.md)，默认只读 |
| 配置美服独立实例 | 从 [Washington 登录与重启验证](docs/en-restart-20261220.zh-CN.md)开始。切换到日常配置前，先核对区服、任务和资源额度。 |
| 调整日常任务和收取偏好 | 在工作台暂停托管，等当前任务交接完成，再修改并保存。[可编辑项](docs/operator-tui.zh-CN.md#可编辑范围) |
| 让多个账号共用一台机器 | 给每个账号准备独立的运行包、配置和用户数据，先用 `--plan` 检查冲突。[节点配置与恢复](docs/operator-agent.zh-CN.md) |
| 从头准备 Android 环境 | [WSL2 Redroid 教程](docs/local-wsl-redroid-dev.zh-CN.md) · [镜像构建与回滚](docs/android-image-foundation-runbook.zh-CN.md) · [ALAS 集成](integration/alas/README.md) |

实机启动前，请核对账号、区服、关卡、动作额度和本地截止时间。日用配置里的额度是每个任务可执行的上限。到达截止时间后，ALAS 会在安全位置退出，正在进行的战斗可能需要多等一会儿。确认容器已经退出、`project.cleanup_completed` 为真后，再把设备交给其他实例。

### 黑屏时怎么看进度

黑屏是 ANGLE NULL 的正常表现。看工作台中的当前任务、日志和执行记录就能跟踪进度。排查卡顿时，先看 Unity 快照的 `generation` 是否持续递增，再检查当前页面有没有弹窗挡住目标。

例如领取委托奖励时，适配层会核对前台进程、页面、按钮是否可用，以及实际接收点击的对象。点击后再读一份新快照确认结果。目标有歧义、快照过期或结果无法确认时，这一步会停下，避免重复领取。整个过程无需截图、OCR 或预设坐标。

## 平台与任务覆盖

- **Windows / WSL2 Redroid** 是目前多账号托管使用的环境。Windows AVD 也有主线出击记录。
- **Linux KVM、原生 Redroid、QEMU TCG 和 ARM 设备**的验证进度各有差异，选型时可按设备架构查[运行环境支持表](docs/runtime-support-matrix.md)。
- **Apple Silicon Mac** 已在 M1 上验证登录页、游戏恢复、Android 重启和实例清理。[Mac / HVF 报告](docs/mac-apple-silicon-hvf-login-validation-report.md)

在 60 个配置面板中，9 个已完成全部验证，31 个已跑通实机主要流程。其余 20 个面板的进展和待测条件见[字段支持表](docs/alas-config-support-matrix.md)。长期跨日运行和真实多账号并发仍在验证中。

## 参与开发

| 模块 | 代码与文档 |
| --- | --- |
| Android 渲染与 Unity 状态读取 | [ANGLE 补丁](patches/angle) · [观察器源码](overlays/angle-g3) · [Unity 验证项目](unity/HeadlessContract) · [验证步骤](docs/g3-validation-report.md) |
| ALAS 适配 | [Python 源码](python/alas_headless) · [锁定的上游版本](integration/alas/upstream-lock.json) · [架构](docs/architecture.md) · [适配任务表](docs/alas-adaptation-task-board.zh-CN.md) |
| 宿主与测试 | [SDK v2 入口](python/alas_headless/core_plugin_v2.py) · [插件测试](tests/test_core_plugin_v2.py) · [离线验收](docs/autoscript-host-v2.zh-CN.md#独立离线验收) · [验收标准](docs/acceptance-gates.md) |

## 许可

本项目是独立的研究项目，与《碧蓝航线》权利方、ALAS 维护者、Google/ANGLE 和 Unity 均无隶属或背书关系。

除单独标注的文件外，项目采用 [GPL-3.0-only](LICENSE)。ALAS 集成补丁沿用 GPL，ANGLE 补丁及新增源码保留其 BSD 风格许可。仓库仅分发源码和文档，游戏资源、APK、Android 镜像和账号数据由使用者自行准备。分发二进制文件前请查阅[第三方许可与署名](THIRD_PARTY_NOTICES.md)。
