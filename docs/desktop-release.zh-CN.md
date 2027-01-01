# ALAS Headless 桌面版

## 从 0.2.0 开始使用

到 [GitHub Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) 选择 Windows x64 文件。普通用户只需要下面两种文件中的一种。

| 文件 | 使用方法 |
| --- | --- |
| `ALAS-Headless-版本号-x64.exe` | 安装后打开 ALAS Headless。推荐日常使用。 |
| `ALAS-Headless-版本号-x64-portable.zip` | 完整解压到有写入权限的独立目录，运行里面的 `ALAS Headless.exe`。不要只取出 EXE 或混入其他文件。 |

两种版本都包含正式 WebUI、本机控制服务、Python 3.11、AutoScriptCore、带适配补丁的 ALAS、x86_64 ANGLE NULL 和 MuMu Android 15 美服用 ARM64 EGL 组件。首次启动会在用户目录校验和解压运行环境。这个步骤可离线完成，使用已安装的 MuMu 无需手动安装 Git、uv、Python、Node.js 或 PowerShell 7。Windows 上的 WSL、Redroid、AVD 和 Linux 执行端仍有各自的前置条件，详见[控制台指南](operator-webui.zh-CN.md)和[远端主机](remote-linux.zh-CN.md)。

1. 准备 MuMu Android 15 实例和相应游戏客户端，正常登录，核对账号和区服。模拟器、游戏、游戏资源、账号和第三方系统镜像不随包分发。首次启用无渲染需要为该实例开启 Root 并按 MuMu 提示重启。
2. 在「实例管理」检测或添加对应实例。程序会尝试定位多开器及其自带 ADB。检测不到时可在「软件设置」选择 MuMu 多开器。启用无渲染前先关闭同实例的其他应用，启用时会关闭游戏，可能重启这个模拟器。保留原始图形库和系统盘恢复信息。
3. 在实例卡片选择对应的国服或美服，点「启用无渲染」。黑屏正常，以游戏状态连续推进的检测结果为准。遇到登录授权或协议页面按官方流程完成，空登录页不代表已进入母港。
4. 创建或导入任务模板，在「ALAS 设置」绑定模拟器和区服。核对原版 ALAS 的任务、购买和停止条件后点「启动」。未连接设备时也能编辑模板。不同实例可分别运行多个模板。
5. 启动和停止各点一次即可。报错自动停用单个任务默认开启。未核实的扣费、输入结果或设备身份等情况仍可能停止模板，先看日志和离线回放，不要直接重复交易。

## 更新、数据和恢复

- 运行中的本机控制台使用 `127.0.0.1:25551`。默认数据目录为 `%LOCALAPPDATA%\ALAS-Headless`，支持独立的 `ALAS_HOME`。安装版和免安装版共用这份数据。请勿把数据目录放进程序目录。升级和卸载保留单独的数据目录。
- 程序启动和每隔 6 小时检查 GitHub 稳定版。右上角「…」、`Alt+M` 或托盘可手动检查。下载完成后，停止任务再退出会应用更新。选择「安装并重启」会先要求确认，随后重新打开应用。仍有任务、临时登录、远端管理或状态不明时，保留控制台和当前版本。复用独立 Web 服务时，先关闭外部服务再重新打开桌面版。
- 0.1.53 安装版沿用原有更新器，第一次升级请在应用菜单确认「安装并重启」。从旧版解压目录启动的用户请首次手动下载新的完整 ZIP。0.2.0 起免安装版会自动下载核验 ZIP，退出后替换整个程序目录，并在同级保留上一版本。目录中有其他文件、空间不足、无写权限或文件被占用时，请手动下载到新的空目录。
- 桌面程序与调度组件按同一个版本交付。校验安装包或 ZIP 的 SHA-512，再校验内置清单、SHA-256、上游提交及组合补丁。每次启动核对已部署目录，缺失或变化的文件可从本地发行包恢复。首次迁移会保留旧运行代码，任务配置、启动记录、日志和外部运行包分开保存。「软件设置 → ALAS 运行环境 → 修复环境」可强制重新部署。更新中断后再次打开会按事务记录恢复。
- 新版包含不同的观察组件时，已经由本程序管理的 MuMu 实例会在下次手动启动相应模板时核验。只有旧版文件、设备创建标识、路由和独立系统盘等均匹配，游戏已退出且模拟器回到桌面时才自动替换。未知组件、复用的设备编号和用户另装的驱动不会被覆盖。需要时在实例管理选择「恢复正常渲染」。桌面更新不会替用户更新游戏、模拟器、系统镜像或远程 Linux 主机。
- 要回退，先停止所有模板、退出程序并备份独立数据目录，再使用已保留的可信版本。若是系统盘组件不匹配，请先用当前管理它的版本恢复正常渲染。自动更新器不自动降级。

## 维护者构建

在 Windows x64 使用 Node.js、npm、Git、Python 和 uv。构建会使用 `desktop/requirements-*-win.lock`、两份 npm 锁文件及固定的 AutoScriptCore 和 ALAS。可令 `ALAS_PINNED_ROOT` 指向有对应 Git 对象的本地只读上游。安装包仅接收锁定的 Android 输入文件，统一放在 `runtime/inputs` 或进程环境变量 `ALAS_COMPONENTS_DIR` 指定的目录。修改组件时同步更新受信任哈希、可迁移版本、来源说明、许可文本和验证记录。

```powershell
gh release download v0.2.0 --dir runtime/inputs --pattern angle-null-x86_64.apk --pattern mumu-arm64-egl.so
npm ci --prefix webui
npm ci --prefix desktop
node desktop/node_modules/electron/install.js
npm test --prefix desktop
npm run build --prefix desktop
npm run smoke --prefix desktop
python -Bu desktop/test/qualify.py desktop/release/0.2.0
```

上面的下载步骤供已有 0.2.0 发行版后复用。首次构建使用本机已核验的 ANGLE 构建和 `scripts/python/build_mumu_egl.py` 生成的 ARM64 文件。[第三方说明](../THIRD_PARTY_NOTICES.md)记录了来源和边界。打包版本默认来自 `desktop/package.json`，可通过进程变量 `ALAS_DESKTOP_VERSION` 指定稳定版。产物目录为 `desktop/release/<版本号>/`，electron-builder 本身不会直接发布。

## 发布前检查

[Windows desktop release](../.github/workflows/desktop-release.yml) 有三种入口。

- 手动执行且不填草稿参数时，仅打包、检查和上传工作流产物。
- 验证未发布的完整候选包时，在目标提交上手动执行并填写 `draft_id` 和本地 `SHA256SUMS` 文件自身的 SHA-256。工作流会检查目标提交、标签、附件集合和哈希，在独立的 GitHub Windows 环境中安装 NSIS 并启动，测试免安装更新、无开发工具的运行环境、旧配置迁移和损坏修复。该流程不会发布。
- 后续版本推送正式 `vX.Y.Z` 标签时构建、验证并发布完整附件。发布作业不覆盖同版本和更新的版本。首个完整版本从已验证的草稿转为正式发布，确保验证过的文件与下载文件一致。

附件还包括 `.exe.blockmap`、`latest.yml`、`components.json`、`runtime-windows-x64.zip`、`angle-null-x86_64.apk`、`mumu-arm64-egl.so`、`THIRD-PARTY-NOTICES.txt` 和 `SHA256SUMS`。不要自行把 APK 或动态库复制进模拟器系统盘。使用 `Get-FileHash` 可对照校验文件。未配置签名证书的安装包可能触发 Windows 未知发布者提示，文件哈希只可核对传输完整性。标签构建可以使用 `WIN_CSC_LINK` 和 `WIN_CSC_KEY_PASSWORD`，本机使用 `CSC_LINK` 和 `CSC_KEY_PASSWORD`。
