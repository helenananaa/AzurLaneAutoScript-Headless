# 在 AutoScriptCore 中使用 ALAS

[ALAS 插件](../python/alas_headless/core_plugin_v2.py) 的游戏 ID 是 `alas`。Core 持有节点、账号、设备和槽位，决定谁运行、何时让位和唤醒。ALAS 保留原生任务选择、战斗、重试、延期和进度保存。独立运行一个账号请使用 [TUI](operator-tui.zh-CN.md) 或 [WebUI](operator-webui.zh-CN.md)。

## Linux 执行端

[独立 Linux 部署](remote-linux.zh-CN.md)可生成自己的设备库和任务配置。Core 的 ALAS 驱动可识别原生 Linux 的 `linux-docker` 托管 Redroid 运行包，核对设备地址、容器、数据目录、镜像与关闭策略。外部 ADB 和 KVM 仍采用独立控制台运行。使用 Core 时应在执行主机单独配置本机插件、节点和账号归属，并在交接前停止对应独立任务。桌面添加 SSH 主机不会代替 Core 配对或迁移账号。

## 打开工作台

把本仓库和 [AutoScriptCore](https://github.com/helenananaa/AutoScriptCore) 放在同一父目录，保留原名。使用支持独立客户端的 Core 安装脚本，从 **AutoScriptCore 目录** 执行以下命令。

```powershell
uv build --wheel --out-dir dist
pwsh -File tools/setup-local.ps1 -Games alas
.\AutoScript.cmd --demo --sdk-v2 alas --open
```

演示使用内存数据。另开终端运行 `.\AutoScript-TUI.cmd` 可以连接同一工作台。省略 `--sdk-v2 alas` 会使用 [v1 入口](../python/alas_headless/core_plugin.py)。

## 原有节点迁移

独立 WebUI 和 TUI 已移除 `--node` 和 `--queue-demo`，旧的排队命令行也已撤下。先停止旧节点，核对进程退出和容器清理记录。保留原来的 `alas-headless.node/v1` 文件、实例 ID、节点名称、账号别名和运行目录。不要删除旧状态或锁文件。每个实例应有独立的运行包、配置、登录数据和设备。详细策略和示例见 Core 仓库的 `LOCAL_HOST.zh-CN.md` 和 `examples/alas.single-slot.json`。

仍在 Core 目录执行。第一条命令只做预检。核对账号、区服、任务、消费设置和可选截止时间后再执行第二条，已启用的计划会开始运行。

```powershell
$node = 'D:\GameNodes\alas.json'
.\AutoScript.cmd --sdk-v2 alas --node $node
.\AutoScript.cmd --sdk-v2 alas --node $node --run --open
```

## 查看 ALAS 任务

| 想了解什么 | 打开哪里 |
| --- | --- |
| 查看当前关卡及任务设置 | **运行计划**（兼容旧页面标识 `budgets`）。显示困难关卡。出击次数、资源使用和消费规则见各任务的 ALAS 设置。 |
| 哪个任务失败了、容器清理完了吗 | **执行记录**（`records`）。统计覆盖当前或最近一次调度，列表保留最后 100 次调用，最新的排在前面。时间可靠时显示时间线，缺少时间时显示表格。 |
| 哪个实例正在运行、什么时候让位 | **实例状态**（`instance`）。查看设备别名、原生状态、当前任务和最近命令。容量和排位在 Core 总览中查看。 |

看到 `0` 表示有记录可查，值确实为零。`unavailable` 表示缺少可用数据，例如当前收据没有石油或物资余额。`stale` 表示暂时无法确认进程身份，页面保留上一次收据供排查。

## 修改日常配置

1. 在托管节点中选中账号。新版 ALAS 进程运行时可以直接修改，暂停或休眠时也可保存。启动和交接期间等待状态同步。
2. 从任务分类进入设置面板。任务和面板用原生 `name` 关联，标题和说明来自已安装的 ALAS。缺少元数据的新任务仍能查看开关与到期时间。
3. 核对变更并保存。每次可提交 1 至 32 项。字段的 `editable` 表示该项已开放，实例的 `writable` 表示当前可以写入。具体项目见[可编辑范围](operator-tui.zh-CN.md#可编辑范围)。
4. 如果另一个窗口修改过配置，或队列状态发生变化，请刷新后核对差异。保存前 ALAS 会重新检查版本、运行包、字段权限和原生任务限制，整批通过后一次写入。

## 谁可以控制队列

| 模式 | 允许的操作 |
| --- | --- |
| 演示 | 通过宿主的模拟队列练习切换实例。插件的恢复和暂停按钮均禁用，配置变更只保存在内存里。 |
| 观测 | 查看状态和设置。插件只注册读取回调。 |
| 托管 | 在已经授权的节点上申请恢复或暂停。恢复会加入共享队列，暂停会等待原生任务交接。 |

SDK 2.0.0 的冻结提交 `3078780` 定义了 Python 控制回调。AutoScriptCore 从 `9fe3e62` 起提供本机托管确认流程。使用 `--node` 和 `--run` 启动的宿主会在可操作的实例上标记 `queue_control`。宿主向 `GET /api/instance/{key}/control` 申请一次性确认，用户确认后通过 `POST /api/control` 提交。确认有效期为 90 秒，绑定实例、动作和队列状态。

[插件通道](../python/alas_headless/core_instance.py) 将 `resume` 和 `pause` 转发给 Core。操作前重新校验实例绑定、权限、原生状态和会话版本。[单实例驱动](../python/alas_headless/core_driver.py) 启动原生调度器，报告空闲时间，按请求在任务边界或原生等待期间退出。`run_alas_agent_live.py` 是此驱动使用的子进程桥接脚本。进程身份、终态或容器清理无法确认时，Core 保留占用。

## 独立离线验收

在 Windows 上使用带 `-TestDependencies` 的宿主安装环境。以下示例假定 AutoScriptCore、AzurLaneAutoScript-Headless 和只读的 AzurLaneAutoScript-upstream-readonly 位于同一个父目录。上游仓库只用于读取[锁定提交](../integration/alas/upstream-lock.json)里的模板和配置元数据。

在 ALAS 仓库根目录打开一次性 PowerShell 窗口。下面的命令使用本机 Codex 的隔离测试启动器。

```powershell
$python = (Resolve-Path ..\.venv\Scripts\python.exe).Path
$core = (Resolve-Path ..\AutoScriptCore).Path
pwsh -File "$core\tools\test-plugin-v2.ps1" -Game alas -ClientRoot . -Python $python

$env:PYTHONPATH = "python;$core"
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:ALAS_V2_UPSTREAM = (Resolve-Path ..\AzurLaneAutoScript-upstream-readonly).Path
& $python "$HOME\.codex\run-pytest.py" -q -p no:cacheprovider -ra tests/test_core_plugin_v2.py
```

[插件测试](../tests/test_core_plugin_v2.py)按安装版本核对原生模板。当前基线有 58 个调度任务、69 个面板、895 个可见字段和 54 个原生可切换任务。保留的旧版模板有 50 个任务、59 个面板和 838 个可见字段。模拟托管测试还会检查双实例单槽、并发确认、过期版本、跨实例操作、日志脱敏、配置保存与 v1 回归。冻结宿主会跳过新版专有的 HTTP 托管确认测试。[分版本结果](status.md#december-2026-field-notes)
