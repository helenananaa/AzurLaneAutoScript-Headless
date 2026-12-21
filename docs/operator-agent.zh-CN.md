# 一台机器托管多个账号

> **统一入口**　此分支使用 [AutoScriptCore 0.1.0](../requirements-core.txt)。先在同级 AutoScriptCore 工作树运行 `pwsh -File tools/setup-local.ps1`，安装固定版本并构建两个前端。运行该工作树的 `AutoScript.cmd` 与 `AutoScript-TUI.cmd` 可共用一个本机节点与 25570 端口。旧版独立入口继续可用。原生调度器仍使用自己的 Python，统一安装脚本会在 ALAS 工作树的 Python 模块目录单独放置已核验的公共库。

目标是在同一台机器上为多个游戏实例分配有限的并发位置。把 `slots` 设为 1，两个账号可以轮流使用一个位置。设为 2，就允许两个独立实例同时运行。浏览器或连接到服务的终端断开后，主机上的服务继续管理队列。

这版实现 P0 到 P3 的本机部分。Web 服务只监听主机回环地址。远程手机接入、跨主机账号互斥和生产 Linux 游戏执行器仍待实现。当前 ALAS 执行器使用 Windows 上已配置好的 WSL Redroid Project。排队器不能开通新的游戏任务或授权消费。

## 从演示开始

在仓库根目录使用独立的控制台 Python 环境。已有 [Web 控制台](operator-webui.zh-CN.md) 和 [终端控制台](operator-tui.zh-CN.md) 环境可以直接复用。

```powershell
py -3.11 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-webui.txt -r requirements-tui.txt
npm ci --prefix webui
npm run build --prefix webui
```

**只看排队策略**可以直接运行下面两条命令。演示使用标准库、独立临时目录和加速时钟，无需安装游戏、连接 ADB 或构建前端。

```powershell
python scripts/python/run_alas_agent.py --demo --slots 1
python scripts/python/run_alas_agent.py --demo --slots 2 --seconds 600 --json
```

A、B 模拟同一游戏的两个账号，C 模拟另一种游戏接入同一个节点。单槽下，A 在第 20 秒请求退出，第 22 秒交给 B。第 76 秒三个实例都在休眠，位置全部空闲。第 190 秒 A 开始预热，原生计划在第 200 秒到期。

**看两个前端联动**可以双击 [ALAS-Queue-Demo.cmd](../scripts/windows/ALAS-Queue-Demo.cmd)，也可以在第一个终端启动服务，在第二个终端连接。

```powershell
.\.venv\Scripts\python.exe scripts/python/run_alas_webui.py --queue-demo --open
.\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --connect 25552
```

在网页中选中 B 后点击“暂停托管”。在终端里按 `2` 选中 B，按 `S` 并确认即可重新排队。网页会显示 B 的位置。此演示使用真实时间和临时状态，所有游戏与任务都是模拟数据。独立终端演示使用 `run_alas_tui.py --queue-demo`。

## 配置真实节点

1. 先为每个账号准备独立、已验证的托管运行包和已登录的保留容器。保留原始 userdata。队列不会复制账号、创建容器、登录新账号或切换账号。
2. 每个实例都要有自己的运行包目录、ALAS 可写运行目录、持久配置、日志、设备端口、Project 实例、容器和 userdata。允许共享同一个只读镜像、宿主 Python、ADB 服务和适配代码仓库。每个项目必须启用退出时停容器，保留 `-force-gfx-st` 和 ANGLE NULL。
3. 把 [单槽双账号示例](examples/agent.single-slot.json) 复制到仓库外，调整两个 `options.bundle` 绝对路径。用稳定的简短别名填写 `account`，同一游戏的同一账号始终使用同一个别名。不要填密码、令牌、UID 或真实昵称。`id` 会显示给前端。
4. 逐个核对目标设备、游戏区服、账号、关卡、预算和本机截止时间。停止使用这些运行包的独立脚本，并确认设备当前空闲。已有其他会话在用的项目不要加入节点。

```powershell
$py = '.\.venv\Scripts\python.exe'
$node = 'D:\GameNodes\node.json'
$repo = (Get-Location).Path
& $py scripts/python/run_alas_agent.py --node $node --repo $repo --plan
```

省略 `--plan` 时仍只做预检。它核对资源是否重用、运行包和已有日用限制，调用原生启动器的 `-Plan`，不会运行游戏。预检会静态检查调度入口和原生等待方法。容器可用性和实际登录账号需要单独核实。`--repo` 需要指向受信任的适配仓库，可以与控制台工作树不同。子进程按该仓库的启动计划使用其原生调度器和运行时。

保留控制台已有的授权边界。带独立购买清单、超出日用范围的任务或未经确认的额度会被拒绝。请继续用原来已获授权的专用入口处理这些运行包。不要让两个入口同时管理同一个实例。

## 选一个入口托管节点

**共用 Web 和 TUI**。下面第一条命令显式启用控制。第二条在另一个终端执行，去掉它的 `--control` 就是只读客户端。

```powershell
& $py scripts/python/run_alas_webui.py --node $node --repo $repo --control --port 25553 --open
.\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --connect 25553 --control
```

**只用终端或无界面运行**。以下是两个独立入口，每次只选一个。

```powershell
& $py scripts/python/run_alas_tui.py --node $node --repo $repo --control
& $py scripts/python/run_alas_agent.py --node $node --repo $repo --run --resume Blue-A --resume Blue-B
```

示例的 `enabled` 默认是 `false`。节点首次运行时实例暂停，需要手动加入队列。保留 `false` 时，下次启动节点仍会暂停该账号。设为 `true` 允许首次入队并恢复尚未完成的托管计划。已手动暂停、到达截止时间或异常退出的账号仍需在界面上重新加入或使用 `--resume ID`。节点配置在服务启动时读取。

关闭浏览器或断开 `--connect` 不会影响托管。退出承载节点的服务、终端或命令行会请求协作退出，并等待清理证明。需要修改日用设置时，请先暂停对应实例并等待退出完成。原来的 `--bundle` 界面保持独立，在节点持有运行包期间无法从这个入口重复启动。

## 什么决定轮到谁

| 参数 | 示例值 | 作用 |
| --- | ---: | --- |
| `slots` | 1 | 节点最大同时占用数量。启动、运行、交接和待核实都占用位置 |
| `priority` | 50 | 每个实例的基础优先级，取值 0 到 100，数值越高越先 |
| `aging` | 60 | 每排队这么多秒加一分，避免低优先级长期等不到 |
| `min_session` | 120 | 自动让位前最短运行秒数，手动暂停、截止和关闭服务优先 |
| `max_session` | 1800 | 有人排队时，运行这么多秒后请求轮换。正在执行的任务可以超过这个时长 |
| `idle_release` | 300 | ALAS 进入较长的原生等待时释放位置，须大于 `prewarm` |
| `prewarm` | 60 | 在原生计划到期前多少秒重新排队，实际启动时间仍受容量限制 |
| `urgent_window` | 60 | 即将到期的唤醒按最早期限优先，必要时请求其他实例让位 |
| `start_timeout` | 180 | 启动超过此秒数仍未核实，标记为待核实 |
| `drain_timeout` | 300 | 请求交接后超过此秒数仍无证明，保留位置并报告异常 |

- 常驻 `resident` 使用固定位置，直到人工暂停、日用截止或运行结束。为有轮换需求的实例至少留一个位置。
- 弹性 `elastic` 在较长的原生等待中释放位置。短等待可保留实例。排队竞争过久或其他账号有紧急任务时可以请求交接。
- 轮换 `queued` 在弹性策略上增加一种情况。有人等待且当前原生等待时间仍大于预热提前量时，即使不足长等待阈值也可以让位。

队列先满足已经承诺的交接，再看常驻、临近期限、优先级与等待时长。同分时等得更久的在前，最后按实例 ID 排序。位置只有在子进程退出、原生终态和清理回执匹配，且具名容器已确认停止后才能重新分配。

## 状态、退出与恢复

```powershell
& $py scripts/python/run_alas_agent.py --node $node --repo $repo --status
```

`--status` 显示上次持久化的队列状态，不能证明进程还活着。Windows 状态目录为 `%LOCALAPPDATA%\ALAS-Headless\agent`，其他平台默认在 `~/.local/state/alas-headless/agent`。状态包含会话标识、时间、资源摘要与交接意图。游戏配置、账号凭据和完整运行收据不写入状态文件。状态校验失败会停止分配，请保留现场。

- 离线重启时用同一节点名和相同资源启动。仍在运行的账号会按会话标识、命令行、PID 和原生收据重新核实。已休眠的账号保留下次唤醒时间。持久配置变更会使等待时间失效，下一次选择仍交给 ALAS。
- 看到“待核实”时先查原生进程和项目容器。不要删除锁、状态、收据或强杀进程。局部故障不影响其他已确认空闲的位置。原生日用截止后，旧队列不能跨过午夜自动续跑。
- 如果启动或清理期间突然断电，原服务退出后可显式运行下面的核验。它只允许读取项目状态，要求原生归属锁可用、没有相关进程、容器身份匹配且已停止。通过后释放占用，账号转为待检查，仍需人工恢复。它不会伪造缺失的原生终态收据。若原日用入口仍报告不完整，请先核查该运行包。

```powershell
& $py scripts/python/run_alas_agent.py --node $node --repo $repo --reconcile Blue-A
```

## 验证范围

- Windows 上用真实 PowerShell 启动计划与两个隔离 Python 子进程验证单槽和双槽、交接时序、收据和日志归属。游戏、容器和任务执行由替身模拟。锁定版本的原生等待方法单独进行了无输入验证。
- 在 WSL Ubuntu 22.04 x86-64 上用标准库演示验证单槽、三槽、跨进程互斥和节点重开。尚未在远端 Linux 上启动实际游戏。
- [队列回归](../tests/test_agent_queue.py)包含加速的 24 小时、10 个实例和 23 次节点重开。它验证调度决策，不能替代实机的功耗、内存或长时间稳定性测量。

## 接入其他游戏

- P0 的 [ConsoleHub](../python/alas_headless/console/hub.py) 面向 Web 和 TUI。它通过 [AgentEndpoint](../python/alas_headless/console/agent.py) 提供实例、快照、配置、日志和操作。前端不提供进程参数。
- P1 的 [ALAS 驱动](../python/alas_headless/agent/alas.py) 声明每个实例独占的资源，复用原有运行包、计划、归属锁和设备管理器。
- P2 的 [LocalAgent](../python/alas_headless/agent/node.py) 只处理容量、时间和实例交接。实现 [GameDriver](../python/alas_headless/agent/model.py) 并在 [受信任工厂表](../python/alas_headless/agent/config.py) 注册即可接入其他游戏。新游戏负责提供资源标识、配置版本、截止时间、启动、观察和协作让位。接入控制台时另提供对应的实例视图。JSON 不能导入模块或指定任意执行命令。
- P3 的 [ALAS 子进程入口](../scripts/python/run_alas_agent_live.py) 在独立进程中观察原生 `wait_until`。只有原生等待或任务边界才响应队列让位。队列不扫描任务表猜测下一项任务，不改写 ALAS 的任务选择、战斗、重试或结果。

本机互斥作用于同一用户的状态目录与同一托管运行包。不同主机之间暂时没有全局锁，勿在两台机器上登记同一账号。
