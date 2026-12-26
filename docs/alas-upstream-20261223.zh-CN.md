# ALAS 上游同步与双服验证 · 2026-12-23

[固定版本](../integration/alas/upstream-lock.json)从 8 月 7 日的 `81ccf63b` 升至 [12 月 22 日的 master 提交 `d6b0e87e`](https://github.com/LmeSzinc/AzurLaneAutoScript/commit/d6b0e87e0ae7783231e72d7b3a283f951fc37928)。12 月 23 日核对远端时，该提交仍是最新版本。完整版本号、构建摘要与分轮实机结果见[脱敏验证记录](../integration/alas/upstream-20261223/verification.json)。

现有 50 个调度任务的国服、美服入口均已逐项核对。新版菜单有 58 个调度入口，新增 7 个海岛任务和活动商店。本次保留上游元数据，未适配海岛玩法。活动商店也没有实机操作验证。实机范围以下表为准。

## 双服实机结果

使用 Windows 管理的本地 WSL Redroid，ANGLE NULL，启动参数 `-force-gfx-st`。在独立目录从锁定上游装入补丁，核对服务器配置和设备绑定，复制原有配置后仅调整验证任务及其到期时间，使用有界的 ALAS 调度流程。账号中的战斗、领取、派遣会实际生效。原日用配置、运行包、设备绑定和 MuMu 实例均保留。两台 Redroid 验证前后均为停止状态，未残留对应 ADB 转发。

| 验证轮次 | 国服 | 美服 | 补丁范围 |
| --- | --- | --- | --- |
| 首轮日常 | 登录、奖励、免费领取、每日任务均返回，2 条快速执行回执 | 同一流程，4 条快速执行回执 | `920be46c`，后来修改了每日卡片识别与功勋商店保护 |
| 困难出击 | 12-4 完成 3 轮，续战 2 次，结算退出 | 12-2 完成 3 轮，续战 2 次，结算退出 | `59038719`，与最终版仅 `module/shop/shop_merit.py` 不同 |
| 最终版 | 登录、委托、奖励、免费领取、每日任务均正常返回。收取 4 个完成委托，派遣 4 个新委托并确认进行中 | 登录、奖励、免费领取、每日任务均正常返回 | `72317de1`，149 个目标文件与交付补丁逐一相符 |

困难任务的下一次执行时间分别为 12 月 24 日 00:00 和 15:00，均为本机时间。当天后续每日任务只验证卡片遍历、占位卡跳过和下次调度，不重复计入快速执行。免费领取以原生任务正常返回为准，未假定每轮都有可领取物品。

早期国服诊断中，验证配置未包含委托领取额度。原调度器连续三次选中委托并返回，未执行收取或派遣。该轮保留在记录中，未计为委托通过。最终版按已有委托设置单独核验收取、派遣和下一次执行时间。

这些结果不覆盖全部任务的实机流程、跨日无人值守、其他模拟器或新版活动。大型作战本次仅复核离线行为。历史支持等级和本轮实机范围分别见[配置支持矩阵](alas-config-support-matrix.md)与[验证记录](../integration/alas/upstream-20261223/verification.json)。

## 适配变化

- 保留 ALAS 的任务选择、重试、活动入口、地图与编队决策。接入新版活动剧情基类、出击准备、清图模式、自动寻敌开关和潜艇编队选项。旧活动 `event_20260813_cn` 的 13 张地图已与上游一致，不再重复打补丁。
- 适配美服战术教室、困难准备页和团队活动的新版资源名称。新出现的输入法、剪贴板和未映射的拖动操作在语义输入边界停止。没有新增截图、像素 OCR 或坐标兜底。
- 每日任务只跳过已确认的 `101` 号“敬请期待”卡片。卡片类型未知、状态不一致或数据截断时保留错误。国服和美服均验证了该占位卡。
- 舰船退役使用新版 ALAS 的保留航母选项，按未启用、任意或具体舰名处理。通过离线方法测试核验保护分支，未进行实机退役。
- 新功勋商店选项 `MeritShop.BuyUnobtainedShip` 默认关闭。启用后如无法读取舰船持有标记，会在购买前停止并说明原因。关闭该选项可继续使用原有筛选，不能按价格推断持有状态。

## 补丁目录

旧版 287 个顺序补丁修改了 162 个文件，同一文件可能被反复修改。新版 [modules.json](../integration/alas/series/modules.json) 将每个目标文件分配给一个成员，[series.json](../integration/alas/series/series.json) 固定 35 个成员的拼接次序和 SHA-256。原补丁可从迁移前的 Headless 提交 `8f9dc1e` 查阅。

| 目录 | 成员数 | 目标文件数 | 内容 |
| --- | ---: | ---: | --- |
| [runtime](../integration/alas/series/runtime/) | 5 | 22 | 设备、登录、导航、调度和工具 |
| [sortie](../integration/alas/series/sortie/) | 6 | 33 | 档案、出击、战斗、每日、弹窗和地图 |
| [base](../integration/alas/series/base/) | 9 | 41 | 委托、后宅、舰队、科研、奖励、商店等 |
| [dock](../integration/alas/series/dock/) | 3 | 9 | 装备、退役、舰船 |
| [activities](../integration/alas/series/activities/) | 4 | 12 | 联合作战、活动与剧情、小游戏、共斗 |
| [opsi](../integration/alas/series/opsi/) | 8 | 32 | 大型作战地图、战斗、资源、商店和任务 |

干净构建、全新安装、逆序逐成员应用均得到相同的 149 个文件。反向撤销后 149 个文件均与上游原文逐字节一致。安装和构建核对完整 Git 文件标识，原生运行仍按能力和协议判断兼容性。

## 离线结果

| 检查 | 结果 |
| --- | --- |
| Windows 游戏执行环境，收集 `tests` | 9,908 通过，222 跳过，0 失败 |
| 独立宿主环境 | 155 通过，覆盖 SDK、桌面实例、Web、TUI 和控制台 |
| 自动创建临时工作树，使用默认源码定位 | 144 通过 |
| 专项离线校验 | 52 个脚本全部通过，清单见验证记录 |
| 双服 Web 任务配置 | 每服 69 个可见面板、58 个调度入口、2,191 个取值检查通过 |

各组测试有重叠，不合并计数。跳过项主要依赖未保留的历史实机样本、其他平台、符号链接权限或可选依赖。像素清单中未分类访问为 0，历史 G28 防御分支保留 1 个已分类的停止点。没有将该历史记录重新标为新版实机证据。

[Web 核验](web-task-validation.zh-CN.md)统计可见配置。支持台账另外包含隐藏面板，共 70 个面板、319 个非 Storage 字段、1,306 个面板字段实例。用两份实际配置的副本逐项绑定旧任务，原启用开关和设备绑定均保持，新增调度任务均未自动启用。美服 12 个未启用面板中的 `campaign_main` 占位值由配置同步层按服务器解析，原配置文件未变。

## 重建和复核

使用与 [upstream-lock.json](../integration/alas/upstream-lock.json) 同一提交的干净 Git 工作树 `$clean`，另备已应用当前补丁的 Git 工作树 `$edited`。用 LF 检出并在独立目录开发。不要直接编辑日用运行包。下列 PowerShell 示例在仓库根目录执行，`$py` 为项目 Python，`$scratch` 为本轮独占的临时目录。Windows 本机使用 `D:\CodexTemp` 下的新子目录，环境变量仅设置在验证进程内。

```powershell
$env:TEMP = $env:TMP = $env:TMPDIR = $scratch
$env:PYTHONPATH = 'python'
$env:ALAS_PINNED_ROOT = $env:ALAS_V2_UPSTREAM = $clean
$env:ALAS_TEST_ROOT = $edited
$patch = 'integration/alas/0001-semantic-oracle-hooks.patch'
& $py scripts/python/export_alas_modules.py --source $edited
& $py scripts/python/build_alas_patch_series.py --check $patch
& $py scripts/python/verify_alas_patch_tree.py --upstream $clean --patch $patch --execute --output "$scratch/tree"
& $py scripts/python/verify_alas_login_flow_replay.py --patched-upstream $edited --output "$scratch/login.json"
& $py scripts/python/verify_alas_screenshot_frame_clock.py --patched-upstream $edited --output "$scratch/frame.json"
& $py scripts/python/verify_alas_pixel_inventory.py --patched-upstream $edited --login-replay "$scratch/login.json" --frame-clock-replay "$scratch/frame.json"
& $py scripts/python/verify_alas_support_matrix.py --upstream-repository $clean
& $py scripts/python/verify_alas_web_tasks.py --upstream $clean --check
& $py "$HOME\.codex\run-pytest.py" -q tests
```

修改补丁时先更新 `modules.json` 中的文件归属，在 `export_alas_modules.py` 加 `--write` 重建成员、清单和合并补丁。核查已移除的成员，检查受影响的回放和证据范围，更新 `pixel-access-inventory.json` 的绑定信息。运行 `verify_alas_support_matrix.py --refresh-patch-series` 同步台账和生成文档，运行 `verify_alas_web_tasks.py --upstream $clean --write` 刷新 Web 结果，再执行上面的只读复核。若更换上游提交，还要检查菜单、配置、支持分类及所有依赖源码标识的回放。
