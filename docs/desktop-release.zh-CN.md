# ALAS Headless 桌面版

## 安装与运行

从 [GitHub Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) 选择 Windows x64 的 `ALAS-Headless-版本号-x64.exe`。安装前可用 `Get-FileHash` 与同一版本的 `SHA256SUMS` 比对。安装包包含 Electron、正式 WebUI、独立 Python 3.11 控制服务及平台脚本。打开控制台无需另装 Node.js 或 Python。

- 桌面版默认监听 `127.0.0.1:25551`，沿用 `%LOCALAPPDATA%\ALAS-Headless`，也支持 `ALAS_HOME`。不要把实例库放在安装目录内。升级和卸载会保留独立实例库。
- 拖动顶栏空白区域或页面标题可以移动窗口，双击可最大化或还原。右上角「…」或 `Alt+M` 打开应用菜单，提供版本、更新、编辑、视图和退出操作。
- 已启动兼容的本机控制台时，应用菜单标明“复用本机 Web 服务”。退出桌面版会保留该服务。指定独立实例库时需先腾出默认端口，以免打开别的实例库。
- 游戏、账号、设备镜像、观察组件和 ALAS 运行环境由用户单独管理。首次配置见[控制台指南](operator-webui.zh-CN.md)。从网络准备 ALAS 需要 Git 和网络连接，本机 Windows 调度需要 PowerShell 7。远端运行方式见[远程主机](remote-linux.zh-CN.md)。
- 桌面版自己启动服务时，关窗会先检查所有本机模板、登录和主机操作。若仍忙碌或无法确认安全退出，服务和窗口留在托盘。任务结束后可从托盘退出。远程服务器独立运行的调度器按原有机制管理。

## 自动更新

启动及每隔 6 小时检查一次 GitHub 稳定版。「应用」菜单和托盘也能手动检查。更新下载完成并通过校验后，选择「安装并重启」并确认。关闭窗口不会触发安装。安装前会阻止新任务提交并等待内置控制服务退出。如在复用外部 Web 服务，请先停止任务并关闭外部服务，再重新启动桌面版更新。

从 0.1.53 开始，「报错自动停用单个任务」默认开启。旧模板没有保存这一字段时同样按开启处理，可在「任务管理」中关闭。网络不可用时仍可使用本机控制台。若下载失败，可在菜单重试或手动下载完整安装包。需回退时先退出所有任务，备份实例库，再安装之前保留的可信版本。自动更新不主动降级。

## 本地构建

在 Windows x64 仓库根目录使用 Git、Node.js 24、Python 3.11 和 uv 0.13.12。首次构建需要联网获取依赖和固定版本的 Python。AutoScriptCore 由现有引导脚本按指定提交构建并核对 wheel 哈希。

```powershell
npm ci --prefix webui
npm ci --prefix desktop
node desktop/node_modules/electron/install.js
npm test --prefix desktop
npm run build --prefix desktop
npm run smoke --prefix desktop
```

默认版本来自 `desktop/package.json`。设置进程变量 `ALAS_DESKTOP_VERSION` 可覆盖为稳定版 `X.Y.Z`。构建始终禁用 electron-builder 直接发布。发布文件在 `desktop/release/<版本号>/`，该目录内的 `win-unpacked/ALAS Headless.exe` 可直接试用。打包测试会在隔离目录启动正式控制台、检查三种窗口宽度下的标题栏布局和正常退出，再通过本地 HTTP 服务检查损坏文件拒绝与真实安装包下载，不运行安装器。

## GitHub 发布

1. 将需要交付的源码、两份 npm 锁文件及[工作流](../.github/workflows/desktop-release.yml)提交到发布分支。可先在 Actions 手动执行 **Windows desktop release**，下载 `windows-x64` 构建产物验证。手动执行不会发布。
2. 确定正式版本高于当前最新版。在目标提交上创建并推送稳定版标签，例如 `git tag v0.1.1` 和 `git push origin v0.1.1`。版本号由标签注入，已有相同版本的客户端只接收更高版本。
3. Windows 作业构建并测试，发布作业核对版本和 SHA-256，再用仓库自带的 `GITHUB_TOKEN` [创建 GitHub Release 并上传附件](https://cli.github.com/manual/gh_release_create)。只有发布作业有仓库写权限。若上次失败留下草稿，请先核对该草稿及其附件，再处理并重跑。不要覆盖已发布版本。
4. 保持 `.exe`、`.exe.blockmap`、`latest.yml`、`SHA256SUMS` 的原文件名，并确保用户可以公开访问。用上一版客户端检查更新、确认安装、重启后核对版本与模板。构建包内的 `app-update.yml` 指向本仓库，详见 [electron-updater 说明](https://www.electron.build/v26/docs/features/auto-update/)。

可选的 Actions Secrets 为 `WIN_CSC_LINK`（Base64 编码的 PFX）和 `WIN_CSC_KEY_PASSWORD`。正式标签构建会将其传给 electron-builder。本机构建使用 `CSC_LINK` 和 `CSC_KEY_PASSWORD`。未配置证书时安装包不带 Authenticode 签名，Windows 可能提示未知发布者。文件哈希可校验传输完整性，无法独立证明发布者身份。请限制版本标签推送权限并保护签名凭据。
