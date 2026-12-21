# 新电脑更新、登录与 ALAS 联调验证（2026-12-11）

本机 Redroid 已完成资源更新，并在客户端 9.8.3 / 资源 9.8.160、国服“巴巴罗萨”
验证原 ALAS 登录和“主界面→船坞→主界面”导航。最终运行 `run-r4.json` 为
`passed=true`，游戏保留在主界面，没有后台 ALAS 调度器。

本次是这个账号、当前客户端和这些路径的实机兼容性结果；没有提升支持台账，
不等同于全部 ALAS 任务或长期无人值守已在新客户端重新资格化。

## 剩余更新检查

MuMu 公共资源复用后的 1.4 GB 补更新已经完成。游戏日志在 guest 时间
2026-12-11 03:28:30 出现 `BGDownload all task end:0,all task end`，对应北京时间
11:28:30；随后观察到新鲜、连续的 `LoginUI2` 及版本文字 `ver 9.8.160`。

用户确认 MuMu 国服和 Headless 使用同一账号，允许先关闭 MuMu 国服。实际检查时
MuMu 国服 index 0 已经完全停止，旧 ADB 连接为 offline；没有重新启动它。
MuMu 美服 index 1 保持运行。Headless 仍使用原 userdata 和现有 Project 镜像。

## 登录与主界面检查

使用原 `LoginHandler.handle_app_login()`，保留 ALAS 的状态判断、重试和成功判定。
没有输入凭据、切换服务器或使用截图/通用坐标。

本次发现 9.8.3 的回归指挥官页面为
`ManualsUI(Clone)/pages/RefluxSummaryUI(Clone)`，现有 `LOGIN_RETURN_INFO` 没有语义
映射。已将这一别名接到原登录分支，输入只在明确挂载的回归摘要上下文中可用；
同一个 ManualsUI 的其他页面、重复目标、缺失/遮挡的命中均不授予该输入。
缺少这一可选页面不影响独立的主界面导航观察。

返回 Button 的锚点为 `(-0.207, 25.217)`，略落在屏幕左边界外，第一次增加观察
映射后，真实 Unity 顶层命中仍是 false，未绕过它。最终复用已有的可见矩形中心
投射逻辑：当前点 `(51.896, 45.717)` 重新取得 Unity 顶层命中证明，由 ALAS 原分支
执行一次 `login/return-info/back`，generation 1762 后返回主界面。

仅调整 Python 语义观察/输入边界和原生 observer；未修改原 ALAS 登录状态机或补丁
成员。observer 使用保留 ANGLE 树做 x86_64 增量构建，15 步完成，没有重编 AOSP 镜像。
每次游戏冷启动都携带 `-force-gfx-st`，ANGLE NULL 始终保留。

最终 PID 5848，前台为精确 `com.bilibili.azurlane/com.manjuu.azurlane.MainActivity`。
原 LoginHandler 在北京时间 11:43:22 返回；随后三次主界面观察 generation
1860→1881→1902，均为同一 PID 且 `main_visible=true`。

## ALAS 导航联调

继续使用原 `UI.ui_goto(page_dock)` 和 `UI.ui_goto(page_main)`：

- `main/dock` 在 generation 1918 发出，原 UI 在 11:43:27 确认到达船坞。
- `dock/page/back` 在 generation 1967 发出，原 UI 在 11:43:30 确认回到主界面。
- 最终额外只读采样 generation 4183→4202，状态年龄 65/28 ms；主界面可见，船坞
  导航目标可用，PID 和精确前台保持一致。

最终完整检查记录六次真实输入：两次原登录入口（含 SDK 返回后的原循环重入）、
公告关闭、回归页返回、进入船坞、船坞返回。没有战斗、领奖、购买、钻石消费或
凭据修改。没有扩大日常任务的资源额度，也没有启动连续调度。

## 离线验证与制品

- 101 项 Python 登录、输入边界、冷启动及作用域定向检查通过；3 项原生选择器
  编译检查通过。包含旧登录基线、缺少回归页、相似但未审阅页面、重复目标、
  false/unknown 射线命中和登录外输入拒绝。
- 253 成员补丁系列校验通过，原补丁 SHA-256 仍为
  `75eb6911b0d01328192b28a307ee326dd0820319ebb5638d5af7720d5af620b5`。
- 锁定 upstream 的完整补丁应用和 Python 编译检查通过；当前运行树的支持矩阵
  校验、32 条确定性配置交互序列及 18 项 scheduler pairwise 检查通过。
- 运行包 observer APK 更新为 `AngleLibraries-x86_64-host-login-20261211.apk`，SHA-256：
  `2357a4b2a403ddf07424161bfb1683ca8d1850b4bc7e21470a70615251a4b884`。
  旧 APK、旧 manifest 和中间观察/失败日志保留，没有改写或提升历史证据。

实际检查资料位于：
`host-recovery-20261211\login-main-alas-validation`。
主要结果为 `run-r4.json`、`run-r4.log`、`final-handoff.json`，其余保存定向测试、
构建、补丁、配置和中间观察记录。`run-r1/r2/r3` 是未完成的中间检查，不能作为
最终成功证据。

日常使用入口见[本机运行入口](local-runtime-entry.zh-CN.md)。
