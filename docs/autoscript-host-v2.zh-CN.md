# ALAS 接入 AutoScript Host SDK 2.0.0

[插件入口](../python/alas_headless/core_plugin_v2.py) 导出游戏 ID 为 `alas` 的 GamePlugin。宿主协议基线为 AutoScriptCore 的 `host-sdk-v2.0.0`（`3078780`）。启动公共宿主时加 `--sdk-v2 alas` 选择新入口，去掉该参数继续使用 v1。原生 WebUI、TUI 和单独运行的队列仍使用原入口。

## 数据和权限

公共宿主管理设备、账号、容量、表单与组件。插件复用 ConsoleHub 和 QueuedInstance，按原生调度快照提供任务顺序。任务的 name 对应配置面板的 name，标题和分类取自安装目录的菜单与翻译。缺少某个任务的元数据时，该任务仍有只读调度面板。字段 editable 表示原生字段允许编辑，实际保存还需要实例 writable、当前版本和完整的原生校验。托管配置只允许暂停后保存。详见[原生日用编辑范围](operator-tui.zh-CN.md)。

| 页面 | 数据来源和含义 |
| --- | --- |
| budgets | 运行包中的本地截止时间、困难关卡、每任务动作上限和大世界限制。收据中最近一项已结束的调用如有 campaign.sortie 余额，则单独展示。 |
| records | 同一配置最近一次调度的调用、未成功次数、清理和退出结果。最多保留最后 100 条记录，按时间倒序展示。没有可信时间的记录使用表格。 |
| instance | 公开设备别名、原生状态、当前任务、托管阶段、槽位占用和节点策略。别名只用于本组展示，不作为控制依据。 |

未收到可核对的收据时，统计标为 unavailable。空收据可以真实记录 0 次调用。进程身份未确认时，已有记录标为 stale。收据未提供通用石油、物资余额，这两项显示 unavailable。额度不代表消费量，也不授予交易权限。

- 演示使用宿主时钟和模拟驱动。resume 和 pause 均禁用，排队由公共宿主的模拟接口处理。
- 观测只提供读取，省略 save 与 control。
- 托管的 resume 和 pause 使用各自的操作版本，经 channel.execute 映射到 start 和 stop。恢复只加入共享队列，暂停等待原生安全交接。驱动继续执行[原有资源锁、启动预检和异常恢复](operator-agent.zh-CN.md)。切换运行包绑定后需要重新核对并绑定。
- SDK 2.0.0 只预留 Python 控制回调，没有公共 HTTP 控制接口。插件不挂载原生服务。公共组件渲染、操作确认入口和多游戏联调由宿主负责。

## 独立离线验收

在此工作树根目录用一次性 PowerShell 进程执行。公共脚本依据 AutoScript.python.local 选择共享解释器。下方第二组测试使用仓库锁定的原生模板和三份配置元数据，仅从本地 Git 对象读取，不导入原生客户端。若将上游只读仓库存放在别处，调整 ALAS_V2_UPSTREAM。

```powershell
pwsh -File D:\projects\AutoScriptCore\tools\test-plugin-v2.ps1 -Game alas -ClientRoot .
$env:PYTHONPATH = 'python;D:\projects\AutoScriptCore'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
$env:ALAS_V2_UPSTREAM = 'D:\projects\AzurLaneAutoScript-upstream-readonly'
& ..\.venv\Scripts\python.exe "$HOME\.codex\run-pytest.py" -q -p no:cacheprovider -ra tests/test_core_plugin_v2.py
```

固定模板验收检查 50 个调度任务、60 个面板、861 个可见字段和 19 个允许编辑的字段。实际数量随原生配置和元数据变化。另有双实例单槽模拟、过期与跨实例版本拒绝、并发确认、收据缺失、脱敏、公共 HTTP 读写和 v1 回归。测试使用独立注册表与临时运行包，不验证实机账号、容器可用性或真实任务结果。
