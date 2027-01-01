<div align="center">

<img src="webui/public/observer-zero.png" width="148" height="148" alt="Observer Zero holding a plush toy with her eyes closed">

# ALAS Headless

**Eyes closed. Still observing.**

Skip rendering. Run Azur Lane on more devices.

[![ANGLE NULL](https://img.shields.io/badge/ANGLE-NULL-0078D4?style=flat-square)](docs/architecture.md)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square)
[![GPL-3.0-only](https://img.shields.io/badge/License-GPL--3.0--only-2452A3?style=flat-square)](LICENSE)

**English** · [简体中文](README.md)

[Quick start](#quick-start) · [Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) · [Task coverage](#task-coverage) · [User guide (中文)](docs/operator-webui.zh-CN.md) · [FAQ](#faq)

</div>

ALAS Headless uses ANGLE NULL to skip scene rendering while the Azur Lane client keeps running with a black game window. [AzurLaneAutoScript (ALAS)](https://github.com/LmeSzinc/AzurLaneAutoScript) reads buttons, text, maps and combat state directly from Unity and keeps its existing scheduling, navigation and combat logic.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/overview-dark.png">
  <img src="docs/images/readme/overview-light.png" width="100%" alt="ALAS overview with the schedule on the left and the research timer, resources and ANGLE NULL status on the right">
</picture>

*The research timer and resource totals in Overview → Game status come from a recorded session. The gallery below uses offline profiles, simulated devices and a terminal demo. No live account was connected for these screenshots.*

## Inside the console

| [Instances](docs/operator-webui.zh-CN.md#第一次使用) | [Task manager](docs/operator-webui.zh-CN.md#使用真实任务) |
| :--- | :--- |
| [![MuMu and WSL Redroid in the device list](docs/images/readme/instances.png)](docs/images/readme/instances.png) | [![ALAS tasks listed by category, status and next run](docs/images/readme/tasks.png)](docs/images/readme/tasks.png) |
| Connect an emulator or create an Android instance. Manage installation and rendering separately for the CN and EN clients. | Import an ALAS profile, check the next run, reorder tasks or make several tasks due at once. |
| **[Research and task settings](docs/web-task-validation.zh-CN.md)** | **[Terminal console](docs/operator-tui.zh-CN.md)** |
| [![Research spending options and a custom filter](docs/images/readme/research.png)](docs/images/readme/research.png) | [![Simulated schedule and combat log in the terminal](docs/images/readme/terminal.png)](docs/images/readme/terminal.png) |
| Keep your ALAS filters, fleets and stop conditions. The WebUI saves task edits automatically. ALAS picks them up the next time it reads the settings. | Inspect schedules and logs with the keyboard. Run the terminal on its own or connect it to the local web service. |

## Quick start

**Windows x64 desktop** builds are available from [GitHub Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases). Starting with 0.2.0, choose the installer or extract the full portable ZIP. Both include the controller, ALAS, Python, ANGLE NULL, and the ARM64 observer for the EN client. Connect your MuMu Android 15 instance, enable headless mode, and select the intended profile and server. Stable updates apply after tasks stop and you exit. [Installation and update guide (Chinese)](docs/desktop-release.zh-CN.md)

> [!IMPORTANT]
> **One-click setup simplifies installation, but it cannot guarantee that the game will run on your device.** In our MuMu 6.8.21.0 tests, the Android 12 instances could not provide continuous game state. After copying them to Android 15 on the same PC, we could reach port and collect rewards. [Test report](docs/mumu-system-angle-20261223.zh-CN.md)
>
> If your setup differs from the [tested configurations](#choose-a-runtime), allow time to read logs, check the docs and adjust settings. Already installed but stuck? [Ask an AI assistant to troubleshoot](#troubleshooting-and-feedback).

### Set up with an AI assistant

Paste this into an assistant that can use your local terminal and browser. If you already downloaded the project, include the folder path. You can also name your emulator and game region. Sign in yourself in the game client.

```text
Please install and configure ALAS Headless on this computer using this guide.
https://github.com/helenananaa/AzurLaneAutoScript-Headless/blob/main/docs/ai-setup.md#english
Check the host first. Reuse any existing installation, preserve my data and let me handle sign-in.
Verify that you can read the port screen in headless mode. Do not start the scheduler.
If blocked, diagnose the failure and tell me what worked and what is still missing.
```

[AI setup guide](docs/ai-setup.md#english) · [Try the demo](#try-it-without-a-device) · [Connect the game](#connect-the-game) · [Linux and remote hosts](#linux-and-remote-hosts)

For manual installation, choose a version on [Releases](https://github.com/helenananaa/AzurLaneAutoScript-Headless/releases) or select **Code → Download ZIP** on the repository page and extract the source.

### Try it without a device

On Windows, install Git, PowerShell 7, [uv](https://docs.astral.sh/uv/) and Node.js 22.12+ with npm. Open PowerShell in the repository root and run the following commands. The first run needs internet access.

```powershell
uv run --no-project --python 3.11 scripts/python/bootstrap_alas_webui.py
.\.venv\Scripts\python.exe scripts/python/run_alas_webui.py --demo --open
```

The [local demo](http://127.0.0.1:25550/) opens in your browser. Stop the simulated scheduler, edit a task and start it again. The demo needs no game or emulator. All changes disappear when the service exits. A [terminal-only demo](docs/operator-tui.zh-CN.md#安装与试用) is also available.

### Connect the game

The Windows launcher needs Git, PowerShell 7 and either uv or Python 3.11. Building the frontend requires Node.js 22.12+ with npm. Skip that dependency if you have a prebuilt WebUI.

**The source tree does not include the game, headless drivers or Redroid images.** Check **软件设置** (Software settings) for components matching your Android architecture and game client. The WebUI and most detailed guides are in Chinese.

1. **Open the console.** Double-click [ALAS-Web.cmd](ALAS-Web.cmd). In the [local console](http://127.0.0.1:25551/), create a profile or import an ALAS `config/*.json` file. Opening the console leaves tasks stopped.
2. **Prepare Android.** Under **实例管理** (Instances), connect an emulator or create one of the available instance types. Select the game client, install or reuse its files and click **启用无渲染** (Enable headless mode). The emulator may restart.
3. **Choose a server.** Under **ALAS 设置** (ALAS settings), select the emulator, client and server, then click **保存连接** (Save connection). To sign in, use **临时登录** (Temporary login) in Instances. Complete authorization in the official client and end temporary login to restore headless mode.
4. **Verify the connection.** Launch the game from Instances. Use **ALAS 继续登录** (Continue login) if needed. Check the account and server, then click **测试连接** (Test connection) in ALAS settings. **游戏状态** (Game status) shows a single reading labeled **上次检测** (Last check).
5. **Start the scheduler.** In **任务管理** (Task manager), review enabled tasks, stages and stop conditions. Click **启动** (Start). Look for **持续更新** (Updating) in Game status during a task. To end a run, use **请求停止** (Request stop) and wait for the task to hand back control.

> [!WARNING]
> Review purchase and resource settings before you start. ALAS can spend in-game resources automatically. For tasks that support unlimited runs, `RunCount=0` removes the run-count limit.

[Installation and login](docs/operator-webui.zh-CN.md) · [Existing bundles](docs/local-runtime-entry.zh-CN.md#日用入口) · [EN setup](docs/en-restart-20261220.zh-CN.md)

### Choose a runtime

| Runtime | Requirements and test results |
| --- | --- |
| MuMu | Android 15 requires root. EN also needs the ARM64 forwarding library. [Separate CN and EN tests](docs/mumu-system-angle-20261223.zh-CN.md) covered startup, claiming rewards, returning to port and restoring normal rendering. |
| Windows AVD | Requires WHPX and a compatible Android image. Tested on [Normal 12-4 on CN](docs/campaign-camera-refresh-20261022.zh-CN.md). |
| WSL2 Redroid | Requires Binder support, Docker and a matching image. The tested EN client also needs ARM64 translation on x86_64. This is the primary test environment for CN and EN daily tasks and Operation Siren. [Setup guide](docs/local-wsl-redroid-dev.zh-CN.md) |
| Linux / WSL KVM | Requires read and write access to `/dev/kvm`. Check host and image compatibility in the [runtime matrix](docs/runtime-support-matrix.md). |
| Apple Silicon | [M1 tests](docs/mac-apple-silicon-hvf-login-validation-report.md) covered only the login screen, game recovery, Android reboot and instance cleanup. |

### Linux and remote hosts

On x86_64 Linux, install Bash, Git, Python 3, uv, Node.js 22.12+ and npm. Run `bash ALAS-Linux.sh` from the repository root. Local interactive login requires a graphical desktop and scrcpy.

For a server without a desktop, use **实例管理 → 添加主机** (Instances → Add host) on Windows. Verify the host fingerprint before connecting over SSH. Disconnecting the desktop leaves the remote scheduler running if the service stays up. [Linux, WSL and remote setup](docs/remote-linux.zh-CN.md)

## Task coverage

These examples come from separate live runs. Results depend on the client version, device and task path.

| Area | Examples verified in the game |
| --- | --- |
| CN daily tasks | [Resuming the same research project after an interruption and redeeming items at the port shop](docs/managed-opsi-20261221.zh-CN.md) |
| EN daily tasks | On Washington, [dispatching commissions, queuing research, clearing Hard 12-2](docs/en-commission-research-guild-hard-20261220.zh-CN.md) and [starting Tactical Class training](docs/en-capacity-tactical-20261220.zh-CN.md) |
| Campaign | [Normal 12-4 on Windows AVD and WSL Redroid](docs/campaign-camera-refresh-20261022.zh-CN.md), with ALAS handling routing and combat |
| Operation Siren | [Abyssal zones, strongholds and Normal Arbiter on CN](docs/managed-opsi-20261221.zh-CN.md), plus [exploration, File Missions and port exchanges on EN](docs/en-opsi-20261220.zh-CN.md) |

Menus and fields come from the installed ALAS version. An editable setting confirms that the console can read and write it. For in-game results, check the [field matrix](docs/alas-config-support-matrix.md) and [field notes](docs/status.md#december-2026-field-notes). Long unattended runs and simultaneous live accounts still need further testing.

## FAQ

**Is the game frozen if the screen is black?**

A black screen is expected with ANGLE NULL. Look for **持续更新** (Updating) under Game status and check the task log. If the page shows only **上次观测** (Last observation) or the state number stops advancing, check the foreground app, login state and headless components before testing again.

**Can I use an existing MuMu Android 12 instance?**

The tested Android 12 build of MuMu 6.8.21.0 could not supply continuous game state. Use **复制到 Android 15** (Copy to Android 15) on the device card. Verify the copy before switching the profile. It may retain login data. Avoid running the same character on both devices at once. [Migration and recovery](docs/operator-webui.zh-CN.md#mumu-原地切换)

**Can I manage several accounts?**

The standalone WebUI can run profiles concurrently on separate devices. Switching tabs leaves existing schedules running. Start and stop each profile independently. Only one scheduler can use a device at a time. For automatic rotation, register each account's bundle with [AutoScriptCore](docs/autoscript-host-v2.zh-CN.md).

**Is there any risk to my account?**

Yes. Consider the risks of automation and follow the game's terms of service. Enter credentials only in the official client. Remove account details, device identifiers and secrets from issue reports.

## How it works

```mermaid
flowchart LR
    U["Unity state"] --> S["Read page and controls"]
    S --> A["ALAS chooses an action"]
    A --> T["Check target and act"]
    T --> U
```

| Step | Standard ALAS | ALAS Headless |
| --- | --- | --- |
| Observe the game | Recognize buttons, text and maps in screenshots | Skip scene rendering with ANGLE NULL and read structured state from Unity |
| Claim a commission reward | Locate the button on screen and check the next image | Check the page, blockers and actual tap target, then verify the result in a fresh snapshot |
| Decide what comes next | ALAS handles scheduling, navigation, combat and retries | ALAS keeps the same task logic |

The adapter stops the step if state is stale, the target is ambiguous or the result cannot be confirmed. It has no fallback to screenshots, OCR or guessed coordinates.

## Troubleshooting and feedback

If you already installed the project, describe the step that failed and paste this into your assistant.

```text
Please troubleshoot my existing ALAS Headless installation using this guide.
https://github.com/helenananaa/AzurLaneAutoScript-Headless/blob/main/docs/ai-setup.md#troubleshoot
Start at the first failing step. Check the host, project docs and redacted logs.
Do not reinstall, reset, rebind devices or start the scheduler. Retest the failing step after a fix.
If it still fails, draft a redacted report using the English bug form. Do not post it.
```

The [docs directory](docs/) includes device tests, failures and the fixes we tried. Start with your CPU architecture, OS version and the first error in the log. Two Redroid tests illustrate why those details matter.

- The [EN client on x86_64](docs/en-opsi-20261220.zh-CN.md) required a Redroid image with ARM64 translation.
- On one [ARM64 server](docs/arm64-redroid-end-to-end-runbook.zh-CN.md#48-bit-va-与旧-luajit), the kernel mapped a game library at a high address that the game's older LuaJIT could not represent. The game exited with `bad light userdata pointer`.

**Please [open an issue](https://github.com/helenananaa/AzurLaneAutoScript-Headless/issues/new/choose) even if you don't have a fix.** Check [existing reports](https://github.com/helenananaa/AzurLaneAutoScript-Headless/issues) first. For bugs, fill in the environment and reproduction steps. Use Overview → Logs → Export to copy the first error and a few surrounding lines. If the console never opens, include the launcher error instead. Remove account details, device identifiers, host addresses and secrets before posting.

Maintainers have access to a limited range of devices. Some problems only reproduce on specific setups, so we can't promise a timeline for a fix. If you resolve the problem on your device, we especially welcome a [pull request](https://github.com/helenananaa/AzurLaneAutoScript-Headless/pulls) linked to the issue. Explain what you changed and how you tested it. We may label issues we can't reproduce as `help wanted`. If you have a matching setup, you can help by testing, documenting a workaround or contributing a fix.

## Development

- [Architecture](docs/architecture.md) · [Python adapter](python/alas_headless) · [ANGLE patches](patches/angle) · [Unity observer](overlays/angle-g3) · [Validation project](unity/HeadlessContract)
- [ALAS integration](integration/alas/README.md) · [Upstream pin](integration/alas/upstream-lock.json) · [Task board](docs/alas-adaptation-task-board.zh-CN.md) · [Web configuration checks](docs/web-task-validation.zh-CN.md)
- [WebUI build and tests](docs/operator-webui.zh-CN.md#开发验证) · [Core plugin](python/alas_headless/core_plugin_v2.py) · [Acceptance criteria](docs/acceptance-gates.md)

## Credits and license

Thanks to [ALAS](https://github.com/LmeSzinc/AzurLaneAutoScript) for the scheduler and task logic, [AzurPilot](https://github.com/wess09/AzurPilot) for the web and terminal UI foundations, and [ANGLE](https://chromium.googlesource.com/angle/angle) for the graphics backend.

This independent research project has no affiliation with or endorsement from the Azur Lane rights holders, ALAS maintainers, Google/ANGLE or Unity. [GPL-3.0-only](LICENSE) applies unless otherwise noted. ANGLE files retain their BSD-style terms. The Observer Zero artwork is unofficial fan art. Review the [third-party notices](THIRD_PARTY_NOTICES.md) before redistribution.

<div align="center">

**Observation complete. The experiment continues.**

[Back to top](#alas-headless) · [Star History](https://www.star-history.com/#helenananaa/AzurLaneAutoScript-Headless&Date)

</div>
