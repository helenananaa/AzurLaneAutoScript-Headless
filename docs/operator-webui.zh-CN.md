# ALAS Headless Web 控制台

默认只读。浏览器和 [TUI](operator-tui.zh-CN.md) 都使用本机 [console](../python/alas_headless/console/) 服务，不单独控制容器、ADB 或游戏。已安装 ALAS 继续决定任务顺序、资源消耗、重试、结果和退出。在独立运行包模式下，关闭网页、终端或 Web 服务不会发送停止调度请求。

[多账号队列](operator-agent.zh-CN.md)提供独立的 `--queue-demo` 和 `--node` 入口。关闭浏览器不影响节点。使用 `--node` 托管节点时，关闭服务会请求安全交接。

## 快速试用

使用[统一工作台](../README.md#先看演示)可以直接查看 ALAS。以下是独立 WebUI 的安装方法，需要 Python 3.11 和 Node.js 22.12 以上。先在相邻的 AutoScriptCore 目录运行 `uv build --wheel --out-dir dist`，再回到本仓库根目录。控制台与游戏运行器各用一套 Python 环境。

```powershell
py -3.11 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --find-links ..\AutoScriptCore\dist -r requirements-core.txt
& $python -m pip install -r requirements-webui.txt -r requirements-tui.txt
npm ci --prefix webui
npm run build --prefix webui
& $python scripts/python/run_alas_webui.py --demo --open
```

[演示模式](http://127.0.0.1:25550/) 的两个实例都在内存中，允许模拟启停和修改。退出服务后丢弃演示数据。需要确认终端与网页是否连接同一份状态时，在第二个窗口运行以下命令。

```powershell
.\.venv\Scripts\python.exe scripts/python/run_alas_tui.py --connect 25550
```

在终端按 2，选择困难图，按 Enter 查看配置。浏览器切到“验证”实例，修改任务开关并保存。重新打开终端的配置面板即可读回。若另一端已写入，正在编辑的旧版本会被拒绝，网页提供保留草稿和重载选项。

## 连接本机托管运行包

示例中的目录指向含 `manifest.json` 的可信运行包。可以重复传入 `--bundle 标签=目录`，最多 9 个实例。只读模式不调用启动器，打开页面不登录游戏。使用 `--repo` 指向实际托管调度器所在的仓库，默认是当前工作树。端口可以用 `--port` 修改。

```powershell
$python = '.\.venv\Scripts\python.exe'
$web = 'scripts/python/run_alas_webui.py'
$bundle = 'D:\example\managed-bundle'
& $python $web --bundle "日用=$bundle" --open
```

| 服务 | 本机地址 | TUI 参数 |
| --- | --- | --- |
| 默认只读 | [127.0.0.1:25549](http://127.0.0.1:25549/) | `--connect 25549` |
| 内存演示 | [127.0.0.1:25550](http://127.0.0.1:25550/) | `--connect 25550` |
| 显式控制 | [127.0.0.1:25551](http://127.0.0.1:25551/) | `--connect 25551 --control` |

`--connect` 只连接本机回环地址，实际控制服务还需要在终端显式开启 `--control` 才能提交修改。原有的 TUI 单独运行方式保留。单独的演示进程各有自己的内存数据。

服务只绑定 IPv4 回环地址，浏览器需使用表中地址。它不会自动开放局域网、设置防火墙或创建远程隧道。通过已有 SSH 访问时，可在受信设备上使用同端口转发，例如 `ssh -N -L 127.0.0.1:25549:127.0.0.1:25549 user@host`，再在该设备打开只读地址。跨设备 SSH 和手机真机访问需在对应环境自行验证。同主机上可访问端口的其他程序也能发起请求，服务没有多用户登录，不要公开端口或通过公网反代控制模式。

## 操作

- **总览**显示启用任务与到期时间。到期不等于原生调度器一定选择该任务。顶部卡片展示当前任务或最近命令、原生调用数、未成功数与截止时间。运行收据只在任务边界更新，不能证明游戏实时就绪。
- **日志**跟随所选实例的 ALAS 日志，支持搜索、按级别筛选、排序、暂停跟随、清空视图与导出。清屏保留原日志。每个会话有独立游标，服务最多保留近期 1,000 条过滤后的记录，导出仅含当前筛选结果。日志过滤可能漏掉自定义内容，请勿公开日志。
- **实例详情、运行记录与运行额度**展示当前或最近一次收据、最近 100 次原生调用以及日用包中的额度。大世界专项限额单列。没有伪造游戏资源或截图。
- **任务配置**支持按中文名或任务代码搜索。列表由原版 ALAS 的菜单、参数和中文翻译生成。字段旁的实机证据标记来自本工作树的支持台账，不表示当前主机已经验证全部路径。
- **布局**在桌面上可拖动侧栏与调度栏边缘，双击恢复宽度；顶部按钮可切换调度栏位置与明暗主题。窄屏从左上角打开任务树，点击“展开任务计划”显示队列。

## 控制模式与限制

仅在确认目标环境空闲，并核实账号、区服、关卡和预算后，才在可信的 Windows / WSL Redroid 环境启动控制服务。

```powershell
& $python $web --bundle "日用=$bundle" --control --open
```

1. 打开控制服务本身不发起运行。保存、启动和请求停止都要另行确认。启动日用会按原生计划重启游戏。停止请求仅面向与当前运行包匹配的托管会话，需等待清理回执。
2. 控制台沿用 [TUI 的可编辑范围](operator-tui.zh-CN.md#可编辑范围)，保留原始任务计时、进度和隐藏字段。正在运行、身份不明或未完成清理时不开放编辑。只读字段无法通过提交额外路径修改。
3. 控制台不提供单任务强制执行、清空计时、购买授权或提升额度的入口。原运行包如包含大世界独立购买授权、未核实的循环任务或无法保留的限额，启动需回到原日用入口。不会自动改写或剥除原计划。
4. 失去连接后，页面保留最后结果，禁用提交并尝试重连。变更以版本号绑定服务端快照。配置、进程、运行状态或会话改变后，旧确认失效。提交请求没有收到回执时，请先检查实际状态，不要重复提交。

前台运行时按 Ctrl+C 停止 Web 服务。可选 `--web-stop-file` 仅供本地启动器指定独立的退出信号文件，服务在该文件修改时间变化时退出，不会写入或删除该文件。请勿和调度器的停止文件共用。

## 开发验证

前端来源与改造见 [UPSTREAM.md](../webui/UPSTREAM.md)。浏览器从同源的 FastAPI 读取当前状态及配置表单，通过 WebSocket 接收增量日志和状态。服务端只对启动时指定的实例开放操作，不接受浏览器传入的运行包、脚本路径或命令行。静态资源由本机提供。改动前端后重新构建，改动 Python 服务后重启对应服务。

```powershell
& $python -m pip install pytest==7.4.4 setuptools==75.1.0 httpx==0.29.0
npm run build --prefix webui
$env:PYTHONPATH = 'python'
& $python "$HOME\.codex\run-pytest.py" -q tests/test_operator_console.py tests/test_headless_tui.py tests/test_operator_webui.py
& $python webui/e2e/run.py
```

没有本机隔离启动器时按 [AGENTS.md](../AGENTS.md) 执行同样的测试路径。浏览器用例自行选择临时回环端口，在内存演示实例上运行。Windows 默认使用已安装的 Chrome；其他主机可安装 Playwright 的 Chromium 或设置 `ALAS_BROWSER` 指定已安装浏览器通道。测试环境需要有可写的独立临时目录。本机 Codex 测试进程按主机规则将临时目录隔离在 D 盘的 CodexTemp 子目录。
