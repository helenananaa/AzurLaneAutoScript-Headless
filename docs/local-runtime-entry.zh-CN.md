# 本机运行入口

本机入口更新于 2026-12-18。下列任务资格记录仍按各自历史日期解释。主仓库已经整合公共 ALAS 适配、Windows/WSL Redroid、
本地 KVM 与 Mac/HVF 的已有实现。各平台的实机资格仍分别记录；本页操作对象是
已验证的本机 Redroid `gameplay` 实例，不创建新 userdata，也不安装或重建镜像。

## 2026-12-18 日常验证

在 Windows/WSL Redroid、国服 9.8.3、ANGLE NULL 下，11 类日常任务都至少成功返回过一次。
当日分三段运行，83 次原生调用中 79 次成功。扣除 Restart 和空闲回主页后，日常调用成功 44/47 次。
任务在没有可执行操作时也可能成功返回。此次仍有中断，不能据此认定整日无人值守通过。

| 路径 | 实机观察与限制 |
|---|---|
| 科研与仓库 | 两次 S9 E-031-MI 从满仓提示经普通装备拆解返回科研，确认同一运行中项目后入队。E-315 尚待验证。 |
| 委托 | 一次切页在派发前遇到过期帧。另一次领取缺少奖励弹窗证据，按未证实结果延迟，未重复领取。 |
| 战术学院 | 选船与另一门课结束相邻，随后回主页遇到续课弹窗。重启接续后派课成功，同进程恢复仍待验证。 |
| 定时停止 | 最后一段 20 次调用全部成功。截止时间到达后约 5 秒退出等待，已确认容器退出、用户数据保留。 |

委托切页现在仅在能证明未派发输入时交还原生循环重新观察。战术学院在已有课程即将结束的
5 秒内暂缓选船。这两个边界有离线回归覆盖，仍需自然复现。没有调整支持等级。
本次未验证整机突然断电恢复或跨夜运行。

## 日用入口

以下路径仅为已部署主机上的示例。快捷命令和运行包由本机提供，未随仓库分发。
本机双击 `D:\Runtime\ALAS\ALAS.cmd` 即可接续。也可在 PowerShell 中使用同一个入口。

| 操作 | 命令 |
|---|---|
| 检查配置、启用项、计时、预算和截止时间 | `D:\Runtime\ALAS\ALAS.cmd plan` |
| 启动并按原 ALAS 计时持续运行 | `D:\Runtime\ALAS\ALAS.cmd start` |
| 在另一窗口查看当前进程、收据、最后命令和任务计时 | `D:\Runtime\ALAS\ALAS.cmd status` |
| 请求在原任务边界或等待循环退出 | `D:\Runtime\ALAS\ALAS.cmd stop` |

本机快捷命令只转交给仓库中的 [PowerShell 启动器](../scripts/windows/run-alas-local-scheduler.ps1)。
重启 Windows 后仍需启动一次。无需先手动打开模拟器或游戏。启动器没有注册系统开机任务。
示例运行包按本机时间 **22:30** 请求停止。已经过点会拒绝当日启动。
截止时间触发的是原 ALAS 的停止事件。战斗、登录和其他长任务可能继续，不能保证到秒退出。
请求停止后保持窗口打开，等 `running=false` 并检查 `terminal`、`passed` 和收据中的
`project.cleanup_completed`。不要用关闭窗口代替协作停止。异常退出后先检查上次收据和
容器状态，特别是尚未证实结果的输入。启动脚本不会补发操作或补记成功。

### 本机日用范围

| 功能 | 当前设置 |
|---|---|
| 原有日常 | 委托、战术学院、科研、后宅、任务奖励，沿用 12 月 17 日的策略 |
| 每日副本 | 沿用各类第一档和快速挑战设置，原 ALAS 根据当天开放情况与剩余次数执行 |
| 演习 | 原有经验优先策略，每轮最多 5 次执行和 1 次对手刷新。原调度可在稍后再次唤醒 |
| 指挥喵 | 只开猫屋事务，关闭购买、训练与强化 |
| 大舰队 | 大厅报告和既有行动，关闭物资交换、发起新行动及 Boss 攻击 |
| 免费领取 | 通行证普通奖励和档案钥匙，关闭强制领取、邮件处理及补给包 |
| 困难 | 12-4，第一舰队，每轮上限 3 次，实际次数取游戏剩余额度 |

原生 Restart 单独启用。普通主线、建造、觉醒和商店采购未开启。配置与实机覆盖范围不同，
本次覆盖范围见上方日常验证。

## 持久配置与运行归属

当前运行包为 `D:\Runtime\ALAS\redroid-x86_64-local-20261023`。目录名是最初制品日期。
`manifest.json` 中的 `scheduler_config` 指向 ALAS 运行树的
`config/semantic_daily_local.json`。首次从已核对的最终配置建立独立副本，
保留原五项日常计时、科研排序、舰队心情及其他进度。后续日常和接续均使用这一份。
不再按日期新建默认配置。10 月配置和 12 月分段收据只供回查。另开验证副本前应先停止日用
调度并从当前持久配置取得最新状态，避免用旧收据覆盖实际进度。

- `scheduler_managed=true` 启用本机托管。运行器直接读取已保存配置。配置丢失或设备、包名
  与目标不符时会在启动前报错。先核对所选运行包、配置文件和最近完整的 `final_config`，
  不会静默从旧 seed 初始化。未启用托管的历史运行包沿用手动管理和首次从 seed 初始化的方式。
- 同一 Windows ALAS 运行树的同一回环端口只能有一个原调度器。退出后操作系统释放占用，
  保留的 `.scheduler-*.owner` 文件无需删除。独立诊断工具、其他运行树和模拟器不受这个检查保护，
  使用前仍须确认没有其他输入进程或同一账号在线。
- 容器由现有 Windows manager 管理。公共 Redroid backend 核对实例、挂载和回环端口并等待
  ADB 和 Android 就绪。原 Restart/LoginHandler 负责带 `-force-gfx-st` 的冷启动与登录。
  启动前已运行的容器会保留，游戏仍会重启。本轮自行启动的容器会在运行器退出时清理，
  保留 userdata。仅在没有其他受管容器运行时关闭 WSL 保活。不关闭 Windows。
- `operator-current.json` 是当前或最近一次托管进程的记录，包含收据和停止请求路径。
  JSON 收据默认写到运行包，按运行区分。任务计时、选择、重试和结果判断均由原 ALAS 负责。
  配置中的 Enable 和运行包中的 `scheduler_budgets` 分别控制启用项和动作额度。
  持续模式按原生任务恢复额度，有界模式按进程计算。跨进程的同一有界验证需扣除已用额度。
  保持 Main 关闭，RunCount 为 0 时仅重新开启会变成无限次。高油耗委托、科研魔方和部件关闭。
  不开启购买、钻石消费、凭据修改或重置。

## 在主仓库中直接运行

以下命令分别用于预览、限制为三个原生调用、查询和请求停止。
`-Plan` 只读，不运行 Python、WSL 或游戏。托管模式自动请求原生 Restart，计入调用上限。
空闲导航也可能占用一次调用。可用 `-ContinueAfterFailure` 保留原任务失败间隔并继续有界验证。

```powershell
$bundle = 'D:\Runtime\ALAS\redroid-x86_64-local-20261023'
$entry = '.\scripts\windows\run-alas-local-scheduler.ps1'
& $entry -BundleDirectory $bundle -Continuous -Plan
& $entry -BundleDirectory $bundle -MaxTasks 3
& $entry -BundleDirectory $bundle -Status
& $entry -BundleDirectory $bundle -RequestStop
```

可用 `-StopAt` 指定本轮带时区的 ISO 时间，优先于运行包的 `scheduler_stop_local`。
未配置这两项的运行包没有默认截止时间。可用 `-StopFile` 和 `-Output` 指定新的独立路径。
`cooperative_stop_request.reason` 区分 `deadline` 和 `stop-file`。仅凭 `native_stop_exit`
不能区分停机原因，达到 MaxTasks 也会设置同一事件。

```powershell
$deadline = (Get-Date -Format 'yyyy-MM-dd') + 'T21:30:00+08:00'
& $entry -BundleDirectory $bundle -Continuous -StopAt $deadline -Plan
```

独立检查实例时可使用下面两条命令。端口取自本机 manager 导出的 `runtime-config.json`。
切换实例前重新通过 manager 的 Config 导出，并核对实际设备、包名及 userdata。

```powershell
& .\scripts\windows\manage-redroid-wsl-local-dev.ps1 -Action Status -Profile Project -ProjectInstance gameplay -ProjectAdbPort 5558
adb devices -l
```

原 10 月记录见[任务调度](scheduler-live-20261023.zh-CN.md)和[实例连续性](redroid-continuity-20261023.zh-CN.md)。
运行包依赖本机路径，游戏 APK、资源和账号数据保留在原位置。

## 其他平台与开发验证

- Windows AVD：[启动器](../scripts/windows/start-alas-avd.ps1)保留 WHPX 时钟处理；
  [双端 Main 记录](campaign-camera-refresh-20261022.zh-CN.md)覆盖当前一次完整手动地图任务。
- 本地 KVM：[开发入口](local-wsl-kvm-dev.zh-CN.md)与[生命周期记录](kvm-local-lifecycle-20260907.zh-CN.md)。
- Mac/HVF：[登录前与恢复验证](mac-apple-silicon-hvf-login-validation-report.md)。

离线回归请遵循[仓库测试说明](../AGENTS.md#validation)。
新电脑使用独立 Python 环境；进入仓库后先运行
`& 'D:\Runtime\ALAS\venv-host\Scripts\Activate.ps1'`，再设置 `$env:PYTHONPATH = 'python'`。
运行包入口会自行使用 manifest 中的同一 Python，不需要修改系统默认 Python。
需要原 ALAS 的测试使用相邻只读 checkout `AzurLaneAutoScript-upstream-readonly`，
锁定提交见 `integration/alas/upstream-lock.json`。原生方法测试自动创建临时 checkout，
应用当前正式补丁，并在进程结束时清理该临时树。也可以设置 `ALAS_TEST_ROOT` 复用
已验证的 patched ALAS 运行树，本机为 `D:/Runtime/ALAS/redroid-live-20261022`。
不要用裸仓库根目录 `pytest -q` 收集 artifacts 中的保留树。
