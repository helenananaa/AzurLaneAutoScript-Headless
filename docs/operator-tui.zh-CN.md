# ALAS Headless 终端控制台

控制台读本机托管运行包，默认只读。调度、战斗、重试和任务结果继续由原 ALAS 决定。使用独立运行包模式时，关闭控制台不会主动停止调度器。独立验证脚本、调试进程和其他账号不由本控制台接管。

[多账号队列](operator-agent.zh-CN.md)提供独立的 `--queue-demo` 和 `--node` 入口。作为客户端使用 `--connect` 时，关闭终端不影响节点。终端本身托管节点时，退出会请求安全交接。

## 安装与试用

已安装[统一工作台](../README.md#先看演示)时，可直接在本仓库运行 `..\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --demo`。独立安装时，先在相邻的 AutoScriptCore 仓库运行 `uv build --wheel --out-dir dist`，再回到本仓库根目录。终端和游戏对 Rich 的版本要求不同，请分别使用独立环境。推荐 UTF-8、中文等宽字体和 100×30 的终端窗口。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --find-links ..\AutoScriptCore\dist -r requirements-core.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-tui.txt
.\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --demo
```

演示提供两个内存实例。按 `2` 切到已停止的实例，选中困难图，按回车进入配置，按 Tab 切到开关，按空格修改，再按 Ctrl+S 核对差异。退出后所有演示变更都会丢弃。演示不会连接游戏。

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

可重复指定 `--bundle 标签=目录`，最多九个本机实例。某一个运行包损坏时，其余实例仍可查看。SSH 使用时登录目标主机后运行终端，主机上需要具备对应运行包和文件权限。尚未实现跨主机聚合、远程 API 和自动发现。SSH 退出时主机的会话或作业管理策略仍可能结束进程。

`--snapshot` 输出 JSON 后退出，适合检查读取链路。输出包含标签、配置名、计划、收据摘要和可用操作，不输出原始配置、日志、设备地址或进程命令行。读取失败或无法核实进程时返回 1，参数错误返回 2。调度失败请另外检查 `report.state`、`report.passed` 和 `report.cleanup`。

| 键 | 功能 |
| --- | --- |
| ↑ / ↓、Enter、E 或 C | 查看选中任务，顶部下拉框可切换到其他面板 |
| Tab、空格、Ctrl+S | 切换焦点、修改开关、查看改动并确认保存 |
| 1–9、I | 切换实例、查看实例列表 |
| H、B | 最近一次运行的调用记录、日用计划和每个原生任务的额度 |
| P、L、R | 切换日志跟随、清空界面日志、刷新 |
| S、X | 启动日用、请求协作停止，均有二次确认 |
| Esc、?、Q | 返回、帮助、退出界面 |

状态栏中的“已到期”只表示配置的 `NextRun` 时间已到。实际执行顺序由原调度器选择。原生调用成功返回也可能表示本轮无事可做。收据只在任务边界发布，不能据此判断战斗是否卡住。日志读取所选配置的 `log/YYYY-MM-DD_<配置名>.txt` 尾部，按原生记录格式过滤并限长，不显示多行堆栈。日志过滤无法覆盖所有自定义内容，请勿公开原始终端输出。

## 控制模式

只在已核对的 Windows / WSL Redroid 本机日用环境下启用，要求 PowerShell 7。请先确认账号、区服、设备、任务、关卡、资源额度以及是否还有其他验证或手动操作。运行包可以指定 Python 和管理脚本，只使用自己信任的运行包与仓库。

```powershell
& $python $ui --bundle "日用=$bundle" --control
```

如果控制台与日用调度器位于不同工作树，显式传入 `--repo <日用调度器仓库目录>`。默认使用控制台所在工作树。该目录决定生成计划的 PowerShell 脚本、调度器脚本以及停止前核对的进程路径。

- 启动沿用 [Windows 启动器](../scripts/windows/run-alas-local-scheduler.ps1) 的 `-Continuous -Plan` 输出，保留日用额度、截止时间与原生 Restart。启动会重启游戏。控制台没有单任务执行、无限刷图或新增消费授权入口。
- 收到启动请求后，先等待新会话的收据。上次成功记录不代表新会话已就绪。启动未生成收据时检查原启动器及运行包，再重新打开控制台。
- 停止只对当前配置、目标设备、调度器脚本、PID、原生参数和停止文件都匹配的会话开放。只创建对应的 `operator-*.json.stop`，不结束进程，不删除文件，不重启设备。等待上次调度已退出且清理已确认。独立验证收据、路径不匹配、身份不明或进程已更换时请回原运行入口处理。
- 启动和保存前检查同一运行树和回环端口的原生归属锁，并检查可见的同环境 ALAS 实机脚本。无法覆盖其他机器、隐藏的进程、自定义工具和同账号异地登录。不能把锁文件存在当作设备正在使用，也不要删除归属锁。
- 保存只在调度未运行、记录可核实、元数据完整且配置未变化时开放。写入前复核持久文件、运行包和会话，使用同目录临时文件原子替换。ALAS 自己维护的计时、心情、存储及未编辑字段保持原值。不要与其他编辑器同时写入。

### 可编辑范围

| 类型 | 允许修改 |
| --- | --- |
| 日用任务开关 | 战术学院、后宅、指挥喵、大舰队、每日副本、困难图、演习、白嫖奖励、大世界每日 |
| 收取偏好 | 收获中的石油、物资、经验、任务和周常，后宅收取，通行证与档案钥匙收取 |
| 演习 | 选敌方式、演习策略 |

当前共 19 项。实际可写集合还取决于安装版本中的控件类型、支持台账和当前状态。委托、科研、收获和 Restart 的调度开关由 ALAS 管理。运行环境、账户、凭据、购买、预算、队伍、关卡、下次到期时间和未审阅选项保持只读或隐藏。字段旁的实机记录来自[已有支持台账](../integration/alas/support-matrix-ledger.json)，不会因终端能够显示该字段而提升支持等级。

已由日用配置启用的其他大世界任务，可以在原版菜单、调度命令及支持台账一致时沿用。控制台要求商店购买、坐标兑换、行动力补充的额度和购买行动力上限都明确为零。指挥喵刷图、低练度练级和跨月循环仍需先核对限额。控制台不改变这些任务的开关，也不会赋予交易权限。

## 实现与验证

- [控制台服务](../python/alas_headless/console/) 只读取本机文件和进程信息。控制模式通过原运行器执行，未引入第二套调度逻辑。详见[本机日用说明](local-runtime-entry.zh-CN.md)。
- [Textual 界面](../python/alas_headless/tui/) 改编自 AzurPilot。复用原版 ALAS 的 `args.json`、`menu.json`、`i18n/zh-CN.json`。源版本和修改范围见[第三方说明](../THIRD_PARTY_NOTICES.md)。
- 在安装了终端依赖、pytest 和 setuptools 的独立测试环境运行 `tests/test_operator_console.py`、`tests/test_headless_tui.py`。本机依照 [AGENTS.md](../AGENTS.md) 使用隔离启动器。用例通过模拟运行包和替身调度器验证原生计划、互斥、重新连接与停止文件，不会启动 Android 或游戏。
