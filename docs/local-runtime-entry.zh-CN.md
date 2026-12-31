# 本机运行入口

这里记录 Windows / WSL2 Redroid 国服实例的运行方式和实测结果，更新于 2026-12-21。
已有运行包可以直接看[日用入口](#日用入口)。接入公共工作台请看 [SDK v2 指南](autoscript-host-v2.zh-CN.md)。

美服使用独立运行包、配置和设备锁。从 [Washington 登录验证](en-restart-20261220.zh-CN.md)开始，
按需查看[日常配置](en-daily-20261220.zh-CN.md)、[委托与困难图](en-commission-research-guild-hard-20261220.zh-CN.md)、
[战术学院与容量恢复](en-capacity-tactical-20261220.zh-CN.md)和[大型作战](en-opsi-20261220.zh-CN.md)。
带独立购买或拆解额度的配置使用各自的专用入口，公共控制台沿用原有日用权限。

## 2026-12-21 日用接续

跨日运行、同轮科研项目交接及后续大世界实机情况见[周一日用接续记录](managed-opsi-20261221.zh-CN.md)。
本机当前启用 24 类日用任务，其中 13 类属于大世界。另启用原生 Restart。
已在国服分段核对总览中的 11 条任务，其中 10 条为普通执行、1 条需特殊兑换。
东北航道 B 的深渊、NA 海域东南 C 的要塞、普通和困难仲裁均已分段完成战斗和回港验证。
困难仲裁仅做了单独实战，日用仍只开普通。隐秘海域本轮验证到行动力不足时延期。
深渊和要塞还验证了重启后额度不重复发放。整套日用仍在实机验证。

## 2026-12-20 大世界日常

12 月 20 日曾启用 20 类日用任务，其中 9 类属于大世界。原生 Restart 单独启用。
日用任务、限额与接续证据见[大世界混合调度](managed-opsi-20261220.zh-CN.md)。
最初接入的 OpsiDaily 沿用第一舰队，不呼叫潜艇，不使用调律样本，不购买或补充行动力。
探索有独立的原生样本处理逻辑，低侵蚀练级按原任务规则重扫。
本机已验证任务总览、排除月度仲裁机关、无普通任务时退出和返回主页。
22 区的单独实战已扩展为有限次的日用刷图及低侵蚀练级。
本次日用接续还验证了 S9 E-315-MI 的开箱拆解和入队，未遇到满仓。
修复 S8 E-164-MI 的伯鲁克科技箱 T3 费用识别后，该项目也已入队。
详见[大世界验证记录](opsi-daily-20261220.zh-CN.md)。
后续以独立配置检查了 15 个大世界任务入口，其中部分仅验证了条件不足时的延期。
实战、购买凭证和中断范围见[大世界分项实机记录](opsi-live-scope-20261220.zh-CN.md)。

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

新电脑的依赖、路径和 9.8.3 客户端启动/资源更新检查见
[2026-12-11 恢复记录](new-host-runtime-recovery-20261211.zh-CN.md)。后续更新、原 ALAS 登录、
主界面和船坞往返已经通过，见[实机联调记录](new-host-login-main-validation-20261211.zh-CN.md)。
五项日常、容器重启与 12-4 测试见[分段运行记录](campus-scheduler-20261212.zh-CN.md)。
同日后续的 24 轮主线、自然满船坞恢复及日常交接见[白天调度记录](campus-daytime-20261212.zh-CN.md)。
隔夜接续、满船坞中断和单进程 6 小时混合运行见[次日验证记录](campus-daytime-20261213.zh-CN.md)。
船坞满后强化续战、装备超容量和普通装备拆解见[当晚容量恢复记录](campus-capacity-20261213.zh-CN.md)。
战斗中自然满船坞续战、连续 8 小时日常与科研项目筛选见[12 月 14 日验证记录](campus-daytime-20261214.zh-CN.md)。
战术学院连续弹窗、科研与超容量仓库往返、E 类入队额度见[12 月 15 日晚间验证记录](campus-evening-20261215.zh-CN.md)。
资源更新、新舰展示和科研上下文中的满仓拆解见[12 月 16 日晚间验证记录](campus-evening-20261216.zh-CN.md)。
科研每日刷新、observer 更新与到期补队见[12 月 17 日晚间验证记录](campus-evening-20261217.zh-CN.md)。
日用配置、自动启动容器、扩展日常和停止测试见[同日晚间的接续记录](managed-daily-20261217.zh-CN.md)。
11 项混合运行、两次 E-031 满仓入队和委托、战术学院的异常恢复见
[12 月 18 日长跑记录](daily-soak-20261218.zh-CN.md)。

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
本机国服运行包启用了 `scheduler_cn_login_server`，只有区服名与本地配置相符才进入游戏。
SDK 阶段区服名暂时为空时，原 ALAS 等待下一帧。区服不符时停止，不自动切服。
当前运行包按本机时间 **22:30** 请求停止，为 23:00 断电预留半小时。已经过点会拒绝当日启动。
截止时间触发的是原 ALAS 的停止事件。战斗、登录和其他长任务可能继续，不能保证到秒退出。
请求停止后保持窗口打开，在另一窗口运行 `ALAS.cmd status`，查看 `session_state`。
这个字段描述最近一轮调度和清理的结果，无法判断其他程序是否能安全断电。

| 状态 | 含义 |
|---|---|
| `running`、`stopping` | 仍在运行或等待原生任务退出。保持窗口打开，等待收据更新 |
| `stopped` | 本轮启动的实例已清理。收据已终结，`project_cleanup_completed=true` |
| `released` | 本轮使用已有实例，退出时将其保留。需要另查该实例是否仍在运行 |
| `finished` | 收据确认清理完成，但缺少实例归属信息 |
| `interrupted`、`cleanup_unconfirmed` | 未取得终结收据的进程已经消失，或未确认清理完成。检查实例、最后任务和收据，特别是尚未证实结果的输入 |
| `unknown`、`idle` | 前者表示无法核对会话和收据，检查 `session_error`。后者表示没有最近会话记录 |

`passed` 单独表示整轮任务是否成功。进程号被复用时，启动器不会把新进程当作旧调度器。
不要用关闭窗口代替协作停止。启动脚本不会补发操作或补记成功。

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
| 大世界日常、探索 | OpsiDaily、OpsiExplore。区域进度持久化，按原任务优先级和资源条件切换。港口修理每轮最多 2 次 |
| 特殊任务兑换 | OpsiDaily 只支持海域探索·III 的 50 张特别兑换凭证。每个本机自然日最多 1 笔，须与标题、奖励、提交框及前后库存核对 |
| 深渊海域 | OpsiAbyssal 关闭强制执行及潜艇。新进图要求当前行动力至少 100，单日最多激活 1 个塞壬坐标记录仪、使用 1 个深渊坐标。已在深渊时优先接续 |
| 隐秘海域 | OpsiObscure 使用第 3 舰队，关闭强制执行、潜艇和记录仪。新开图要求当前行动力至少 100，单日最多使用 1 个独立坐标。已经在隐秘海域时优先接续，出口已出现时直接离场。首次选中任务便登记当日额度，即使延期也不重发 |
| 塞壬要塞 | OpsiStronghold 每个本机自然日最多新选 1 处，当前行动力须达到 200，关闭强制执行、潜艇及补给箱。若仍在要塞内，先核对海域和进度再接续。通关需核对 0% 和回港结果 |
| 月度普通仲裁 | OpsiMonthBoss 只开普通难度，按 2、3、1、4 队顺序轮换。启用适应性检查，不强制执行，不呼叫潜艇，不买样本。每天最多新开 1 轮，完成后核对作战情报已转困难 |
| META | OpsiAshAssist 每轮最多 3 次支援，OpsiAshBeacon 只打当期信标，每轮最多 2 次，不请求援助 |
| 港口、凭证和档案 | OpsiShop、OpsiVoucher、OpsiArchive 各有独立的单日一笔上限。具体商品、价格和原任务计时见混合调度记录 |
| 大世界刷图和练级 | OpsiMeowfficerFarming 每次最多 1 轮。OpsiHazard1Leveling 最多 1 轮，第 2 场开始时请求原生中断。首次检查当前行动力低于 90 时跳过刷图和练级 |

普通主线、建造、觉醒及大世界以外的商店采购未开启。配置与实机覆盖范围不同，
完整结果见[接续记录](managed-daily-20261217.zh-CN.md)。

## 持久配置与运行归属

当前运行包为 `D:\Runtime\ALAS\redroid-x86_64-local-20261023`。目录名是最初制品日期。
`manifest.json` 中的 `scheduler_config` 指向 ALAS 运行树的
`config/semantic_daily_local.json`。首次使用 12 月 17 日晚间 r2 的最终状态建立独立副本，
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
  Windows/WSL 正常冷启动前如发现已停止的实例仍有唯一的同端口 `offline` 连接，
  先单独断开它并确认记录消失。不会重置 ADB 服务或断开其他设备。若该端口正在使用、
  出现重复记录或无法确认断开，先核对实例和其他运行进程。
  启动前已运行的容器会保留。日常调度优先接管前台游戏，未运行时才冷启动。显式指定 `-RestartBeforeLoop` 仍会要求原生重启。本轮自行启动的容器会在运行器退出时清理，
  保留 userdata。仅在没有其他受管容器运行时关闭 WSL 保活。不关闭 Windows。
- `operator-current.json` 是当前或最近一次托管进程的记录，包含收据和停止请求路径。
  JSON 收据默认写到运行包，按运行区分。任务计时、选择、重试和结果判断均由原 ALAS 负责。
  配置中的 Enable 和运行包中的 `scheduler_budgets` 分别控制启用项和动作额度。
  持续模式按原生任务恢复额度，有界模式按进程计算。跨进程的同一有界验证需扣除已用额度。
  保持 Main 关闭，RunCount 为 0 时仅重新开启会变成无限次。高油耗委托、科研魔方和部件关闭。
  购买额度仅限上表的港口、凭证、档案和指定的日常特殊任务兑换。禁止钻石消费、凭据修改或重置。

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

开发验证使用项目 Python 和独立的临时目录。在本机 Windows 上运行以下命令。

```powershell
$env:PYTHONPATH = 'python'
& 'D:\Runtime\ALAS\venv-host\Scripts\python.exe' "$HOME\.codex\run-pytest.py" -q tests
```

上游版本见 [upstream-lock.json](../integration/alas/upstream-lock.json)。原生方法测试优先读取
`ALAS_PINNED_ROOT` 指定的干净 Git 工作树，再查找仓库内的 `artifacts/alas-upstream/<提交号>`
和相邻的 `AzurLaneAutoScript-upstream-readonly`。默认在临时工作树应用补丁并于进程结束时清理。
完整回归还应将 `ALAS_TEST_ROOT` 设为已核验的当前补丁树，`ALAS_V2_UPSTREAM` 指向同版干净上游。
历史运行包可能包含旧版补丁，避免直接用作当前测试源码。
详见[重建及回归步骤](alas-upstream-20261223.zh-CN.md)。限定收集范围为 `tests`，避免收集历史运行树。
