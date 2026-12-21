# 在 AutoScriptCore 中使用 ALAS

[ALAS 插件](../python/alas_headless/core_plugin_v2.py) 的游戏 ID 是 `alas`。AutoScriptCore 管理账号切换、运行名额和界面，ALAS 负责选任务、操作游戏、重试和保存进度。两边使用同一个本机队列。

## 打开工作台

初次安装请按 [README](../README.md#先看演示) 准备相邻的两个仓库。环境就绪后，在 AutoScriptCore 目录运行 `.\AutoScript.cmd --demo --sdk-v2 alas --open`。在另一个窗口运行 `.\AutoScript-TUI.cmd` 就能用终端查看同一批实例。

`--sdk-v2 alas` 只对本次启动生效。省略这个选项会使用 [v1 入口](../python/alas_headless/core_plugin.py)。独立 WebUI 和 TUI 仍可单独运行，v2 界面由公共宿主渲染。

| 想了解什么 | 打开哪里 |
| --- | --- |
| 今天什么时候停、每个任务最多能出击几次 | **运行额度**（`budgets`）。运行包给出上限和大世界专项限制。最近一次任务结束时的出击余量来自该任务的执行记录。 |
| 哪个任务失败了、容器清理完了吗 | **执行记录**（`records`）。统计覆盖当前或最近一次调度，列表保留最后 100 次调用，最新的排在前面。时间可靠时显示时间线，缺少时间时显示表格。 |
| 哪个实例正在运行、什么时候让位 | **实例状态**（`instance`）。查看设备别名、当前任务、队列阶段、槽位占用、空闲让位阈值和提前唤醒时间。 |

看到 `0` 表示有记录可查，值确实为零。`unavailable` 表示缺少可用数据，例如当前收据没有石油或物资余额。`stale` 表示暂时无法确认进程身份，页面保留上一次收据供排查。

## 修改日常配置

1. 在托管节点中选中账号，申请暂停。等当前任务完成交接，确认实例进入暂停状态。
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

ALAS 分别把 `resume` 和 `pause` 映射到原生通道的 `start` 和 `stop`。操作版本与配置版本各自校验。设备和账号的归属锁、日用额度、启动预检及异常恢复仍由[托管驱动](operator-agent.zh-CN.md)执行。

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

[插件测试](../tests/test_core_plugin_v2.py)覆盖原生模板中的 50 个调度任务、60 个面板、861 个可见字段和 19 个可编辑项。模拟托管测试还会检查双实例单槽、并发确认、过期版本、跨实例操作、日志脱敏、配置保存与 v1 回归。冻结宿主会跳过新版专有的 HTTP 托管确认测试。[分版本结果](status.md#december-2026-field-notes)
