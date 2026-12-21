# 新电脑运行环境恢复（2026-12-11）

同日后续已从 MuMu 国服复用公共资源并完成补更新，原 ALAS 登录和主界面/船坞
往返验证通过。最新状态见[实机联调记录](new-host-login-main-validation-20261211.zh-CN.md)；
资源来源见[MuMu 国服资源复用记录](mumu-cn-resource-reuse-20261211.zh-CN.md)。下文保留恢复时的分阶段状态。

本轮恢复现有 Redroid `gameplay` 实例的本地入口，并验证游戏启动、observer 和原
ALAS 资源更新链路。用户要求先交付环境、保留后台下载，主界面联调稍后继续。
因此本记录不声明 9.8.3 的账号登录、主界面导航或任务资格已经通过。

## 环境与路径恢复

- WSL 使用保留的 `6.18.33.2-microsoft-standard-WSL2-alas-redroid+` 内核及匹配模块盘，
  安装于 `6.18.33.2-alas-redroid`。
  两个文件的源/目标 SHA-256 一致；`.wslconfig` 指向该目录。BinderFS、Docker、
  Android 开机和 manager 的隐藏独立 keepalive 均已实际验证。
- 恢复了失效的 Docker 默认 context。项目 manager 仍显式使用专用 Docker 配置和
  本机 Unix socket，不依赖默认 context。
- WSL 重启后重新运行 `Mount-ALASBuildDisks.ps1`，通过 `findmnt`
  和 `blkid` 核对 KVM/Redroid 原 UUID；没有同步或重建 Android 镜像，也没有因此
  宣称新主机已经通过完整镜像构建资格。
- 新建独立 Python 3.11.18 环境 `venv-host`，安装项目测试和原 ALAS
  运行时导入所需依赖。依赖快照保存在下述恢复目录的 `requirements-host.txt`。
  没有修改普通 ALAS 的 Python 安装。
- ADB 使用
  `Android SDK platform-tools/adb.exe`。
- 更新运行包 `redroid-x86_64-local-20261023` 的活动入口、Python、
  ADB、ALAS 和 OCI 路径，以及实际 ALAS 运行树的 `config/deploy.yaml`。
  两份 runtime-config 由主仓库 Windows manager 的 `Config` 动作重新导出。
  原制品、历史资格提交和历史证据身份保留；运行包新增本轮 observer 文件及范围说明。

本轮所有备份、日志和实机观察位于：
`host-recovery-20261211`。没有重置 userdata，也没有卸载游戏。

## 游戏启动与联调检查

实测使用本机 Redroid 实例，容器 `alas-redroid-wsl-gameplay`，userdata 为原来的
`~/.local/share/alas-redroid/gameplay-data`。沿用 OCI
`sha256:2e6e03e3ef33c08acf91a13b1cd9cc4a6a5d33d2d579511760c85ea7bb6c8e5a`。

原 9.7.10 启动后，类型化文本要求手动更新 APK。使用客户端日志提供的
[B 站官方更新包](https://pkg.biligame.com/games/blhx_9.8.3_202611161705_20261126_043553_abcf8.apk)
原位升级到 9.8.3 / 9803；确认包名、x86_64 ABI 和新旧签名一致，`adb install -r`
成功。下载包 SHA-256：
`0530e2188fba8402fd912333245e7f6507d413c47e1ea5df06e2161ad33a7e5e`。

每次启动均携带 Unity `-force-gfx-st`。ANGLE 路由保留，未使用游戏截图诊断或输入。
9.8.3 新增的 `SplitPackPrefsPanel` 能被读取，但原 observer 没有对其 Confirm
导出顶层射线命中证明；本轮仅为该完整路径增加观察映射，增量构建 15 步成功。
实机 Confirm 的 `raycast_top=True` 后，沿用既有 Max 选择，仅确认一次，generation
615→622，面板消失。这个一次性环境设置由独立检查脚本执行，没有增加 ALAS 任务状态机。

随后适配了下载提示中的精确 Wi-Fi 前缀；原 LoginHandler 自己确认更新并进入下载。
同时修复原下载意图在共享 DialogPanel 内容变更后仍可能点击的问题：确认动作现在
复用已有的新鲜内容分类，未知/购买提示在该动作边界拒绝，重新出现已审阅更新提示
才可继续。这一局部检查不影响其他任务，也不新增网络请求或全局准入条件。

当前 observer APK SHA-256：
`5c9bc04933e30e1e787c876c9296f626740ea6585da96df70a11ff066c1a9aca`。
运行包保存为 `AngleLibraries-x86_64-host-20261211.apk`；安装前 observer 与原运行包
APK 都留存，没有覆盖历史资格证据。

验证结果：Windows 上 141 项定向检查通过、1 项跳过；WSL 中 3 项原生选择器编译
检查通过，覆盖旧面板、新路径及相似但未审阅路径。登录检查涵盖正常更新确认、
同按钮的购买提示拒绝和既有输入边界。未修改 ALAS 补丁系列或支持台账。

## 后台更新与后续验证

客户端声明需要下载 24 GB / 53,532 文件。停止本轮 ALAS 检查脚本后，再次观察同一
PID 3262、精确 MainActivity，generation 6758→6801，状态年龄 7/37 ms；下载从
406.5 MB→408.8 MB，完成 911→917 文件、失败 0。该进度只是交接时采样。

本轮仅执行两次设置/更新确认，没有战斗、领奖、购买、钻石消费或凭据输入。
游戏与隐藏 keepalive 保持运行；没有留下 ALAS 调度器或自动登录检查脚本。
用户确认普通 ALAS 使用另一账号，本轮没有停止或配置它。

更新完成后，先重新发现设备、核对当前版本/包/前台/PID 和新鲜语义状态，再通过原
LoginHandler 验证登录，以及原 UI 导航的主界面→船坞→主界面。本轮保存的
`smoke-original-alas.py` 可用于这个有界检查，输出必须使用新文件名。
这些步骤尚未完成，不等同于原基线任务已在新客户端重新取得资格。

日常 manager 和调度入口见[本机运行入口](local-runtime-entry.zh-CN.md)。
