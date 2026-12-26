# Web 任务配置与 ALAS 调度核验

本表由 `scripts/python/verify_alas_web_tasks.py` 从隔离运行的 ALAS 生成。
上游版本为 `d6b0e87e0ae7783231e72d7b3a283f951fc37928`，使用项目的 35 个补丁。
完整版本信息见[核验数据](../integration/alas/web-task-validation.json)。

## 覆盖范围

| 客户端配置 | 面板 | 调度任务 | 可见字段 | 可编辑字段 | 取值检查 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 国服 | 69 | 58 | 895 | 848 | 2191 |
| 国际服 | 69 | 58 | 895 | 848 | 2191 |

每次检查从模板生成配置，经 Web 使用的校验和原子写入保存，再用 ALAS 的 `ConfigUpdater` 加载并逐项检查 `bind` 后的属性、类型和来源路径。每个下拉选项、每个开关的两种状态都要通过，文本、数字和日期各检查一个不同于原值的输入。各面板重复出现的字段分别计数。

验证调度时，先比对全部任务同时到期时的默认排序、自定义排序和重置，再让每个任务单独到期，检查运行中重新加载、原生选择、任务入口、配置和关卡传参。禁用普通任务后，检查它们是否退出队列。没有调度开关的面板只检查其配置。

离线运行到 ALAS 业务类的构造入口就用测试替身接手，核对实际方法签名。未连接 Android，没有登录、战斗或消费。游戏中的执行情况需另查[配置支持矩阵](alas-config-support-matrix.md)和实机记录。两个客户端的配置通过核验，不代表支持对应区服的全部登录、活动与任务分支。

## 上游处理的特殊情况

- 新模板的活动目录占位值按客户端的 ALAS 选项补全，保留指定的非默认目录。目录存在与活动当前开放是两件事。
- 活动图和作战档案的关卡名填入 `7-2` 或 `12-4` 时，ALAS 载入时采用 `D3`。
- 开启侵蚀 1 练级时，ALAS 同时启用短猫相接。其余依赖及运行时重排交给 ALAS。

## 分任务结果

下表的两组数字分别对应国服和国际服。横线表示没有调度入口。

| 面板 | ALAS 命令 | 可编辑项 | 取值检查 | 原生业务入口 |
| --- | --- | ---: | ---: | --- |
| Alas设置 | `Alas` | 6 / 6 | 10 / 10 | — |
| 通用设置 | `General` | 10 / 10 | 19 / 19 | — |
| 重启设置 | `Restart` | 1 / 1 | 1 / 1 | `LoginHandler.app_restart` |
| 主线图 | `Main` | 46 / 46 | 120 / 120 | `CampaignRun.run` |
| 主线图-2 | `Main2` | 46 / 46 | 120 / 120 | `CampaignRun.run` |
| 主线图-3 | `Main3` | 46 / 46 | 120 / 120 | `CampaignRun.run` |
| 刷紧急委托 | `GemsFarming` | 24 / 24 | 72 / 72 | `GemsFarming.run` |
| 活动通用设置 | `EventGeneral` | 5 / 5 | 8 / 8 | — |
| 活动图 | `Event` | 44 / 44 | 116 / 116 | `CampaignRun.run` |
| 活动图-2 | `Event2` | 44 / 44 | 116 / 116 | `CampaignRun.run` |
| 共斗活动 | `Raid` | 11 / 11 | 24 / 24 | `RaidRun.run` |
| 深谷来信 | `Hospital` | 6 / 6 | 10 / 10 | `Hospital.run` |
| 真理学院的转校生 | `Coalition` | 11 / 11 | 24 / 24 | `Coalition.run` |
| 活动商店 | `EventShop` | 6 / 6 | 11 / 11 | `EventShop.run` |
| 作战档案 | `WarArchives` | 45 / 45 | 167 / 167 | `CampaignWarArchives.run` |
| 活动每日A图 | `EventA` | 39 / 39 | 104 / 104 | `CampaignABCD.run` |
| 活动每日B图 | `EventB` | 39 / 39 | 104 / 104 | `CampaignABCD.run` |
| 活动每日C图 | `EventC` | 39 / 39 | 104 / 104 | `CampaignABCD.run` |
| 活动每日D图 | `EventD` | 39 / 39 | 104 / 104 | `CampaignABCD.run` |
| 活动每日SP图 | `EventSp` | 36 / 36 | 100 / 100 | `CampaignSP.run` |
| 共斗活动每日 | `RaidDaily` | 9 / 9 | 18 / 18 | `RaidDaily.run` |
| 真理学院的转校生每日SP | `CoalitionSp` | 10 / 10 | 20 / 20 | `CoalitionSP.run` |
| 委托 | `Commission` | 4 / 4 | 10 / 10 | `RewardCommission.run` |
| 战术学院 | `Tactical` | 12 / 12 | 20 / 20 | `RewardTacticalClass.run` |
| 科研 | `Research` | 7 / 7 | 42 / 42 | `RewardResearch.run` |
| 后宅 | `Dorm` | 8 / 8 | 13 / 13 | `RewardDorm.run` |
| 指挥喵 | `Meowfficer` | 11 / 11 | 17 / 17 | `RewardMeowfficer.run` |
| 大舰队 | `Guild` | 11 / 11 | 18 / 18 | `RewardGuild.run` |
| 收获 | `Reward` | 6 / 6 | 11 / 11 | `Reward.run` |
| 认知觉醒 | `Awaken` | 4 / 4 | 7 / 7 | `Awaken.run` |
| 每日任务 | `Daily` | 16 / 16 | 67 / 67 | `Daily.run` |
| 困难图 | `Hard` | 4 / 4 | 6 / 6 | `CampaignHard.run` |
| 演习 | `Exercise` | 9 / 9 | 20 / 20 | `Exercise.run` |
| 通用商店 | `ShopFrequent` | 7 / 7 | 12 / 12 | `RewardShop.run_frequent` |
| 其他商店 | `ShopOnce` | 27 / 27 | 91 / 91 | `RewardShop.run_once` |
| 开发船坞 | `Shipyard` | 10 / 10 | 31 / 31 | `RewardShipyard.run` |
| 每日抽卡 | `Gacha` | 6 / 6 | 22 / 22 | `RewardGacha.run` |
| 白嫖奖励 | `Freebies` | 11 / 11 | 26 / 26 | `Freebies.run` |
| 小游戏 | `Minigame` | 2 / 2 | 3 / 3 | `Minigame.run` |
| 宿舍计划 | `PrivateQuarters` | 6 / 6 | 17 / 17 | `PrivateQuarters.run` |
| 通用设置 | `OpsiGeneral` | 6 / 6 | 13 / 13 | — |
| META作战 | `OpsiAshBeacon` | 7 / 7 | 13 / 13 | `OpsiAshBeacon.run` |
| META支援 | `OpsiAshAssist` | 3 / 3 | 4 / 4 | `AshBeaconAssist.run` |
| 每月开荒 | `OpsiExplore` | 7 / 7 | 14 / 14 | `OSCampaignRun.opsi_explore` |
| 大世界商店 | `OpsiShop` | 4 / 4 | 9 / 9 | `OSCampaignRun.opsi_shop` |
| 兑换商店 | `OpsiVoucher` | 3 / 3 | 4 / 4 | `OSCampaignRun.opsi_voucher` |
| 大世界每日 | `OpsiDaily` | 6 / 6 | 13 / 13 | `OSCampaignRun.opsi_daily` |
| 隐秘海域 | `OpsiObscure` | 5 / 5 | 11 / 11 | `OSCampaignRun.opsi_obscure` |
| 深渊海域 | `OpsiAbyssal` | 4 / 4 | 6 / 6 | `OSCampaignRun.opsi_abyssal` |
| 档案坐标 | `OpsiArchive` | 4 / 4 | 9 / 9 | `OSCampaignRun.opsi_archive` |
| 塞壬要塞 | `OpsiStronghold` | 4 / 4 | 6 / 6 | `OSCampaignRun.opsi_stronghold` |
| 月度Boss | `OpsiMonthBoss` | 6 / 6 | 10 / 10 | `OSCampaignRun.opsi_month_boss` |
| 短猫相接 | `OpsiMeowfficerFarming` | 7 / 7 | 16 / 16 | `OSCampaignRun.opsi_meowfficer_farming` |
| 侵蚀1练级 | `OpsiHazard1Leveling` | 4 / 4 | 10 / 10 | `OSCampaignRun.opsi_hazard1_leveling` |
| 跨月每日 | `OpsiCrossMonth` | 2 / 2 | 3 / 3 | `OSCampaignRun.opsi_cross_month` |
| 岛屿通用设置 | `IslandGeneral` | 0 / 0 | 0 / 0 | — |
| 岛屿生产 | `IslandProduction` | 8 / 8 | 11 / 11 | `IslandProduction.run` |
| 岛屿订单 | `IslandOrder` | 3 / 3 | 4 / 4 | `IslandOrder.run` |
| 货运委托 | `IslandTransport` | 2 / 2 | 3 / 3 | `IslandTransport.run` |
| 日常补给 | `IslandFreebie` | 3 / 3 | 5 / 5 | `IslandFreebie.run` |
| 资源采集 | `IslandCollect` | 2 / 2 | 3 / 3 | `IslandCollect.run` |
| 开发计划 | `IslandSeasonTask` | 3 / 3 | 4 / 4 | `IslandSeasonTask.run` |
| 店铺经营 | `IslandBusiness` | 22 / 22 | 74 / 74 | `IslandBusiness.run` |
| 半自动点击 | `Daemon` | 1 / 1 | 2 / 2 | — |
| 大世界半自动 | `OpsiDaemon` | 2 / 2 | 4 / 4 | — |
| 活动剧情 | `EventStory` | 0 / 0 | 0 / 0 | — |
| 岛屿生产规划器 | `IslandProductionPlanner` | 6 / 6 | 13 / 13 | — |
| 反和谐 | `AzurLaneUncensored` | 0 / 0 | 0 / 0 | — |
| 游戏管理器(未完成) | `GameManager` | 1 / 1 | 2 / 2 | — |

## 复现

使用安装了 ALAS 运行依赖的 Python，设置 `PYTHONPATH=python`，并按本机约定隔离临时目录。在项目根目录执行以下命令。上游仓库需要包含锁定的提交，工作区内容不会被修改。

```powershell
python scripts/python/verify_alas_web_tasks.py --upstream ../AzurLaneAutoScript-upstream-readonly --check
```

更新锁定版本后用 `--write` 重建本表和核验数据。用 `--alas-root <已适配的 ALAS 目录>` 可另外核对已安装版本，仅复制代码和模板，不复制账号配置。
