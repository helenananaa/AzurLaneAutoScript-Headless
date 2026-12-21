# 美服 Washington 的 ALAS Restart 验证

2026-12-20，本机 Windows / WSL2 Redroid 14，ARM64 转译，美服原签名客户端 9.4.3，资源 9.4.85，ANGLE NULL。验证范围限已登录账号的会话恢复、进入华盛顿服、回主页和 Restart。后续进展见[美服日常](en-daily-20261220.zh-CN.md)和[大世界验证](en-opsi-20261220.zh-CN.md)。

## 运行边界

本机单独部署的美服运行包含独立 ALAS 运行树、配置、计时、日志、收据、进程锁和停止文件。游戏数据、账号和镜像均不在仓库。原国服入口继续使用原运行包。不要同时在 MuMu 和 Redroid 登录同一角色。

| 本机命令 | 行为 |
|---|---|
| `ALAS-EN.cmd` 或 `ALAS-EN.cmd check` | 由调度器启动一次原生 Restart，验证后停机 |
| `ALAS-EN.cmd verify` | 第一次回到主页后，向原生队列再请求一次 Restart，检查游戏 PID 变化和第二次登录 |
| `ALAS-EN.cmd plan` | 只读检查持续运行参数、启用项和停止时刻 |
| `ALAS-EN.cmd start` | 请求启动 Restart，之后让原生调度器按 NextRun 等待，空闲策略为 stay_there |
| `ALAS-EN.cmd status` | 查看美服进程、任务计时、收据和清理结果 |
| `ALAS-EN.cmd stop` | 写入美服专属停止请求，等待原任务边界或空闲检查 |

部署沿用本机 22:30 截止规则，空闲时保持在线。退出前检查 running 为 false，terminal、passed 和 project_cleanup_completed 为 true。停机后保留登录状态。跨日需重新启动。ServerName 保持 disabled，关闭的是上游外部维护查询。实际区服由美服专用 profile 和当前 Unity 的 server_name 双重核对。

## 代码路径

1. [Windows 启动器](../scripts/windows/run-alas-local-scheduler.ps1) 只在 manifest 声明 scheduler_en_restart_profile 时增加美服参数。独立运行树从部署的 ALAS 复制程序和模板，未复制国服账号配置和计时。
2. [共享调度器](../scripts/python/run_alas_configured_scheduler_live.py) 启用受控实例，设置 en 区域，使用原生 task_call、loop、LoginHandler.app_restart 和 task_delay。双次验证只额外请求一次原生任务。未改动上游补丁系列。
3. [美服适配](../python/alas_headless/adapter/en_restart.py) 在独立进程内限制配置读回时上游强制开启的任务，调度执行前再次核对命令。只允许 Restart，不发放其他业务任务额度。运行前核对镜像、客户端、ARM64 转译库、观察器和 ANGLE 路由。启动仍由共享桥传递 `-force-gfx-st`。
4. 使用 `alas.g3.arm64.<pid>` 获取已转译游戏的类型化状态，保留国服默认端点。SDK 和选服页共用登录按钮，通过独立的控件组、英文服名和顶层射线命中区分。每次实际输入前另取同代的状态与 UI，拒绝未审阅弹窗、重复输入、错误区服和滑动。加载层或公会消息遮挡时不提前判定抵达主页。原生 ALAS 处理已审阅的公会消息关闭动作。
5. 验收要求每轮有正确服名和进程的入服记录、NULL 渲染器证据，以及连续三组递增的主页样本。出击、编队和船坞入口均需可用。没有运行战斗、消耗业务资源或变更绑定。

## 结果与限制

早期试验发现，原生 ALAS 在主页控件已挂载但仍有遮挡时可能提前报告登录成功，且配置重读会重新启用委托、科研、奖励。严格验收拒绝了遮挡状态。最终通过的队列中只出现 Restart。

最终双轮实机验证中，原生调度器在第一次抵达主页后再次启动游戏，PID 确实更换。两次均通过目标服、主界面、ANGLE NULL 与清理检查。两轮共六组主页样本，最大帧龄 51 毫秒。另行验证了持续模式在登录后按 en 时区写回本地 15:00 的下一次 Restart，进入原生空闲等待并接受 stop 文件退出。共享调度器停止时保留 userdata。在这台主机上 Docker 停止后可能返回 137，cleanup_completed 仅表示管理器已完成停机流程。验证主动发起的第二次 Restart 不代表自然跨日触发已验证。

聚焦回归共 416 项通过，22 项因历史设备帧或失败记录不在本机而跳过。未验证新账号、登录凭据过期、其他服务器、客户端升级、完整业务任务或跨夜运行。若出现未审阅的页面，应先检查语义证据和会话状态，不自动接受协议、更新、购买或账号切换。
