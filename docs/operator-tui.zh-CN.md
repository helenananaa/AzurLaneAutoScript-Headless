# ALAS Headless 终端控制台

控制台读本机托管运行包，默认只读。调度、战斗、重试和任务结果继续由原 ALAS 决定。使用独立运行包模式时，关闭控制台不会主动停止调度器。独立验证脚本、调试进程和其他账号不由本控制台接管。

独立模式一次打开一个运行包。多个账号的管理和排队请使用 [AutoScriptCore](autoscript-host-v2.zh-CN.md)。

## 安装与试用

演示只需 `requirements-tui.txt`。实机控制还需要 [AutoScriptCore](https://github.com/helenananaa/AutoScriptCore) 提供的共享设备、命令执行和归属锁库，无需启动宿主。在相邻的 AutoScriptCore 仓库运行 `uv build --wheel --out-dir dist`，再回到本仓库根目录。终端和游戏对 Rich 的版本要求不同，请分别使用独立环境。推荐 UTF-8、中文等宽字体和 100×30 的终端窗口。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --find-links ..\AutoScriptCore\dist -r requirements-core.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-tui.txt
.\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --demo
```

演示提供一个内存实例。按 `X` 并确认停止后，选中困难图，按回车进入配置，按 Tab 切到开关，按空格修改，再按 Ctrl+S 核对差异。退出后所有演示变更都会丢弃。演示不会连接游戏。

实机启动器使用运行包指定的 Python。如果该环境尚未安装共享库，在干净的检出目录执行以下命令，将校验过的库放到启动器使用的模块目录。已有统一工作台安装可以跳过。

```powershell
.\.venv\Scripts\python.exe -m pip install --no-deps --target python --find-links ..\AutoScriptCore\dist -r requirements-core.txt
```

## 查看真实运行包

如 [Web 控制台](operator-webui.zh-CN.md) 已经启动，可直接用 `python scripts/python/run_alas_tui.py --connect 25549` 连接同一个只读服务。演示端口为 25550。连接控制服务需要同时指定 `--connect 25551 --control` 才能提交操作。原有独立模式仍可使用。

把示例目录替换为包含 `manifest.json` 的本机可信目录。运行包需要 `scheduler_managed=true`，并指向已有的 ALAS 安装、持久配置和运行时配置。控制台不初始化种子、不升级 ALAS，也不读取账号保险库。

```powershell
$python = '.\.venv\Scripts\python.exe'
$ui = 'scripts/python/run_alas_tui.py'
$bundle = 'D:\example\managed-bundle'
& $python $ui --bundle "日用=$bundle"
& $python $ui --bundle "日用=$bundle" --snapshot
```

`--bundle 标签=目录` 只能指定一次。SSH 使用时登录目标主机后运行终端，主机上需要具备对应运行包和文件权限。尚未实现跨主机聚合、远程 API 和自动发现。SSH 退出时主机的会话或作业管理策略仍可能结束进程。

`--snapshot` 输出 JSON 后退出，适合检查读取链路。输出包含标签、配置名、计划、收据摘要和可用操作，不输出原始配置、日志、设备地址或进程命令行。读取失败或无法核实进程时返回 1，参数错误返回 2。调度失败请另外检查 `report.state`、`report.passed` 和 `report.cleanup`。

| 键 | 功能 |
| --- | --- |
| ↑ / ↓、Enter、E 或 C | 查看选中任务，顶部下拉框可切换到其他面板 |
| Tab、空格、Ctrl+S | 切换焦点、修改开关、查看改动并确认保存 |
| H、B | 最近一次运行的调用记录与日用计划 |
| P、L、R | 切换日志跟随、清空界面日志、刷新 |
| S、X | 启动日用、请求协作停止，均有二次确认 |
| Esc、?、Q | 返回、帮助、退出界面 |

状态栏中的“已到期”只表示配置的 `NextRun` 时间已到。实际执行顺序由原调度器选择。原生调用成功返回也可能表示本轮无事可做。收据只在任务边界发布，不能据此判断战斗是否卡住。日志读取所选配置的 `log/YYYY-MM-DD_<配置名>.txt` 尾部，按原生记录格式过滤并限长，不显示多行堆栈。日志过滤无法覆盖所有自定义内容，请勿公开原始终端输出。

## 控制模式

只在已核对的 Windows / WSL Redroid 本机日用环境下启用，要求 PowerShell 7。请先确认账号、区服、设备、任务、关卡、消费设置以及是否还有其他验证或手动操作。运行包可以指定 Python 和管理脚本，只使用自己信任的运行包与仓库。

```powershell
& $python $ui --bundle "日用=$bundle" --control
```

如果控制台与日用调度器位于不同工作树，显式传入 `--repo <日用调度器仓库目录>`。默认使用控制台所在工作树。该目录决定生成计划的 PowerShell 脚本、调度器脚本以及停止前核对的进程路径。

- 启动沿用 [Windows 启动器](../scripts/windows/run-alas-local-scheduler.ps1) 的 `-Continuous -Plan` 输出，保留可选的截止时间与原生 Restart。已在前台运行的游戏通过进程和语义验证后直接接管。
- 收到启动请求后，先等待新会话的收据。上次成功记录不代表新会话已就绪。启动未生成收据时检查原启动器及运行包，再重新打开控制台。
- 停止只对当前配置、目标设备、调度器脚本、PID、原生参数和停止文件都匹配的会话开放。只创建对应的 `operator-*.json.stop`，不结束进程，不删除文件，不重启设备。等待上次调度已退出且清理已确认。独立验证收据、路径不匹配、身份不明或进程已更换时请回原运行入口处理。
- 启动和停机保存前检查同一运行树和回环端口的原生归属锁，并检查可见的同环境 ALAS 实机脚本。无法覆盖其他机器、隐藏的进程、自定义工具和同账号异地登录。不能把锁文件存在当作设备正在使用，也不要删除归属锁。
- 已核实的新版持续调度器运行期间也可以保存。终端用 Ctrl+S，Web 端自动保存。写入时只锁当前配置，ALAS 在下次读取时应用。写入前复核持久文件、运行包和会话，使用同目录临时文件原子替换。ALAS 自己维护的计时、心情、存储及未编辑字段保持原值。不要与其他编辑器同时写入。

### 可编辑范围

Web、终端和 Core 插件共用[原生参数解析](../python/alas_headless/console/task_fields.py)。调度开关、下次运行时间、关卡、数量、队伍和筛选器遵循 ALAS 自己的参数类型与区服选项。固定项、原生状态、运行包绑定和敏感信息不开放写入。未知任务只要有可识别的原生字段就可以编辑，无需登记白名单。

持续运行遵循任务配置，包括购买和消耗。原生动作计数保存在运行收据中，显式限额留给验证流程。详见[Web 任务管理](operator-webui.zh-CN.md#配置与消费)。

## 实现与验证

- [控制台服务](../python/alas_headless/console/) 只读取本机文件和进程信息。控制模式通过原运行器执行，未引入第二套调度逻辑。详见[本机日用说明](local-runtime-entry.zh-CN.md)。
- [Textual 界面](../python/alas_headless/tui/) 改编自 AzurPilot。复用原版 ALAS 的 `args.json`、`menu.json`、`i18n/zh-CN.json`。源版本和修改范围见[第三方说明](../THIRD_PARTY_NOTICES.md)。
- 在安装了终端依赖、pytest 和 setuptools 的独立测试环境运行 `tests/test_operator_console.py`、`tests/test_headless_tui.py`。本机依照 [AGENTS.md](../AGENTS.md) 使用隔离启动器。用例通过模拟运行包和替身调度器验证原生计划、互斥、重新连接与停止文件，不会启动 Android 或游戏。
