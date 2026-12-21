# MuMu 国服公共资源复用（2026-12-11）

后续 1.4 GB 补更新已经完成，登录、主界面和原 ALAS 船坞往返验证通过，见
[实机联调记录](new-host-login-main-validation-20261211.zh-CN.md)。下文保留导入时的交接状态。

已将本机 MuMu 国服的公共资源导出并导入现有 Headless `gameplay` 实例。
客户端识别了资源版本 9.8.160，原 24 GB 更新提示缩减为 1.4 GB：大部分资源可以
直接复用，但仍有需要客户端补下载的内容，不能把导出成功等同于全部资源齐全。

## 来源与兼容性检查

- 先用 MuMu Manager 核对国服和美服的实例与端口。已有连接指向美服，本次从国服实例导出。
- 源和目标均为 `com.bilibili.azurlane`、9.8.3 / 9803、x86_64。
- 两端 base APK SHA-256 相同：
  `0530e2188fba8402fd912333245e7f6507d413c47e1ea5df06e2161ad33a7e5e`。
- 两端 `il2cpp/unity.ver` 均为 `79449029-145c-4573-8b78-ec64e870d7c7`。
- MuMu 的 `version.txt=9.8.160`、`version-s.txt=66`；导入前目标为 9.7.416 / 64。

这些检查支持本次同客户端、同 ABI 的资源复用，不是跨 ABI 或任意版本迁移的资格。

## 导出与导入

导出目录：`mumu-cn-resource-export-20261211`。
归档 `resources.tar` 为 30,286,273,536 字节，约 28.2 GiB；SHA-256 为：
`89baa25e9b64fa15dd13da923f6208771c6239c0e4dc144aff4113cb883bd655`。

只读导出 `/sdcard/Android/data/com.bilibili.azurlane/files` 下的 `AssetBundles`、
`il2cpp`、`hashes*.csv` 和 `version*.txt`，没有复制账号配置、`/data/user/0`、
Unity 私有偏好、图片缓存或崩溃记录。没有停止或修改源 MuMu 游戏；导出前后的
版本/哈希清单完全一致，tar 导出退出码为 0。

先 force-stop 精确目标包，再通过 Windows manager 停止目标 `gameplay` 容器，保留
原 userdata。目标公共版本清单另存为 `target-public-metadata-before.tar`。导入只
覆盖所选公共资源，保留目标的其他文件及账号数据；恢复 Android `10067:1078` 属主、
目录 2770 / 文件 0660，确认 files 根目录原模式没有变化，18 份元数据校验值与源一致。
`import-receipt.json` 为实际导入结果，未重新构建或替换 Android 镜像。

首次导入检查遗漏允许文件名中的数字，在读取 `hashes-live2d.csv` 时拒绝，尚未写入
目标资源；修正后完整导入成功。原失败日志 `import.log` 和成功日志 `import-r2.log`
都保留，没有改写失败结果。

## 实际启动结果

通过同一 manager 重启原容器，Android `boot_completed=1`；游戏始终带
`-force-gfx-st` 冷启动。目标为国服实例，已核对 MainActivity 和游戏进程。
observer 主线程状态持续前进，导入后的资源版本为 9.8.160。

实际类型化文本报告：

> 您当前处于Wi-Fi下载环境下
> 本次更新需要下载1.4GB的文件，是否继续更新？

因此本次验证证明公共资源已被客户端采用，未证明登录或主界面导航已经完成。
继续沿用此前交接安排，由原 ALAS 确认剩余更新后保留游戏后台下载；账号登录、
主界面和任务联调留待后续验证。没有为资源导入增加另一套登录或任务状态机。

原 LoginHandler 实际产生一次 `login/update/download` 回执。停止检查脚本后，同一
PID 1534、精确 MainActivity，generation 4756→4800、状态年龄 20/8 ms；下载从
229.5 MB→238.2 MB、完成 319→326 文件，失败 0。`background-update-handoff.json`
记录这次交接；没有留下 ALAS 调度器或自动登录检查脚本。这里的进度是交接时采样。

实际观察保存在 `startup-observation.json`、`latest-state.json`、`latest-ui.json`；
导出身份在 `manifest.json` 和 `compatibility.json`，所有内容位于上述导出目录。
