# AzurLaneAutoScript Headless

**English** · [简体中文](README.md)

Run [ALAS](https://github.com/LmeSzinc/AzurLaneAutoScript) with a black game window. The Azur Lane client keeps running while ANGLE NULL skips drawing the scene. ALAS reads buttons, text, maps and combat state directly from Unity. Its native scheduler still picks tasks, navigates maps, runs battles and handles retries.

A single computer can share one running slot across several accounts. Suppose account A sends out commissions and has half an hour to wait. Once ALAS reaches a safe handoff point, the queue verifies that A's container has stopped and starts B. It can wake A shortly before its next task is due.

[Try the demo](#try-the-demo) · [Local setup](docs/local-runtime-entry.zh-CN.md) · [Account queue](docs/operator-agent.zh-CN.md) · [Task coverage](docs/alas-config-support-matrix.md) · [Validation log](docs/status.md)

## What works today

Most live daily runs use **Windows, WSL2 and Redroid**. If you already have a managed bundle, see the [local operating guide](docs/local-runtime-entry.zh-CN.md). The demo below is a good starting point for a fresh checkout.

| Area | Results |
| --- | --- |
| CN daily tasks | The December 21 profile enabled 24 daily tasks, including 13 for Operation Siren. ALAS resumed the same research project after an interruption. The final session exited three seconds after the 22:30 cutoff. [Run log](docs/managed-opsi-20261221.zh-CN.md) |
| EN daily tasks | The Washington profile has its own configuration, timers and locks. Live runs covered commissions, research, Tactical Academy and three Hard 12-2 sorties. [Daily tasks](docs/en-daily-20261220.zh-CN.md) · [Sorties and research](docs/en-commission-research-guild-hard-20261220.zh-CN.md) · [Training and storage](docs/en-capacity-tactical-20261220.zh-CN.md) |
| Operation Siren | CN runs cleared an Abyssal Zone, a Stronghold and the normal Arbiter over several sessions. Hard Arbiter was tested separately. EN runs covered exploration after restart, archive battles and port purchases. [CN results](docs/managed-opsi-20261221.zh-CN.md#大世界与原有日常) · [EN results](docs/en-opsi-20261220.zh-CN.md) |
| Campaign | The same adapter completed normal 12-4 on both Windows AVD and WSL Redroid using the native ALAS map logic. [Report](docs/campaign-camera-refresh-20261022.zh-CN.md) |
| Account queue | Choose resident, elastic or rotating profiles. An accelerated offline test ran ten instances through a simulated day with 23 node reopens. [Queue guide](docs/operator-agent.zh-CN.md) |
| Shared workspace | AutoScriptCore presents tasks, budgets, history and instance status in its web and terminal clients. The pinned template exposes 50 scheduled tasks, 60 panels and 861 visible fields. The editor allows changes to 19 fields. [Plugin guide](docs/autoscript-host-v2.zh-CN.md) |

The live results span multiple sessions. Task counts describe the enabled schedule. Each run covered the tasks due at the time. See the [field notes](docs/status.md#december-2026-field-notes) for interruptions and recovery details.

## Try the demo

Use Windows, PowerShell 7, Python 3.11 and [uv](https://github.com/astral-sh/uv). Place this repository and [AutoScriptCore](https://github.com/helenananaa/AutoScriptCore) side by side in a fresh directory, keeping their original names. Run the following commands **in AutoScriptCore** with a host version that supports `-Games alas`.

```powershell
uv build --wheel --out-dir dist
pwsh -File tools/setup-local.ps1 -Games alas
.\AutoScript.cmd --demo --sdk-v2 alas --open
```

Open the [local dashboard](http://127.0.0.1:25570/) and select **碧蓝航线 · 日用**. Check the sortie limit under **运行额度** and the simulated tasks under **执行记录**. Run `.\AutoScript-TUI.cmd` in a second terminal to see the same queue. The demo runs entirely offline without a game account or Android device.

To watch accounts take turns, run the accelerated demo **from this repository's root** after setup.

```powershell
..\.venv\Scripts\python.exe scripts/python/run_alas_agent.py --demo --slots 1 --seconds 210
```

At second 22, A goes to sleep and B starts. At second 76, all three simulated profiles are sleeping and slot usage drops to `0/1`. At second 190, A starts again.

## Connect a managed bundle

| Goal | Guide |
| --- | --- |
| Inspect one profile's schedule and latest run | [Standalone terminal](docs/operator-tui.zh-CN.md) or [local WebUI](docs/operator-webui.zh-CN.md). Both open read-only by default. |
| Set up a separate EN instance | Start with [Washington login and restart](docs/en-restart-20261220.zh-CN.md). Check the server, tasks and budgets before switching to the daily profile. |
| Edit daily preferences | Pause the queue and wait for the current task to hand off before saving. [Editable fields](docs/operator-tui.zh-CN.md#可编辑范围) |
| Run several accounts on one host | Give each account its own bundle, configuration and user data. Check for resource conflicts with `--plan`. [Node setup and recovery](docs/operator-agent.zh-CN.md) |
| Prepare Android from scratch | [WSL2 Redroid](docs/local-wsl-redroid-dev.zh-CN.md) · [Image build and rollback](docs/android-image-foundation-runbook.zh-CN.md) · [ALAS integration](integration/alas/README.md) |

Before a live run, check the account, server, stage, per-task action limits and local cutoff time. At the cutoff, ALAS waits for a safe point to exit. A battle in progress may take a little longer. Confirm `project.cleanup_completed` and container exit before reusing the device.

### Following a run with a black window

A black window is normal with ANGLE NULL. Follow the current task, logs and run history in the workspace. If progress stalls, check whether the Unity snapshot `generation` is advancing and whether a dialog covers the target.

To collect a commission reward, for example, the adapter checks the foreground process, page, button state and which object would receive the tap. It then reads a fresh snapshot to verify the outcome. An ambiguous target, stale snapshot or missing confirmation stops that step to prevent duplicate input. This works without screenshots, OCR or preset coordinates.

## Platforms and task coverage

- **Windows with WSL2 Redroid** runs the managed queue. Windows AVD has also completed a campaign run.
- For **Linux KVM, native Redroid, QEMU TCG and ARM devices**, see the [runtime matrix](docs/runtime-support-matrix.md) for results by host and architecture.
- **Apple Silicon** testing on an M1 covered the login screen, game recovery, Android reboot and instance cleanup. [Mac / HVF report](docs/mac-apple-silicon-hvf-login-validation-report.md)

Of 60 panels, nine have full coverage and another 31 have a verified main path on a live device. The [field matrix](docs/alas-config-support-matrix.md) details the remaining 20. Overnight operation and concurrent live accounts still need longer trials.

## Development

| Component | Code and references |
| --- | --- |
| Android rendering and Unity state | [ANGLE patches](patches/angle) · [Observer](overlays/angle-g3) · [Unity contract](unity/HeadlessContract) · [Validation report](docs/g3-validation-report.md) |
| ALAS integration | [Python adapter](python/alas_headless) · [Upstream pin](integration/alas/upstream-lock.json) · [Architecture](docs/architecture.md) · [Task board](docs/alas-adaptation-task-board.zh-CN.md) |
| Host and tests | [SDK v2 entry](python/alas_headless/core_plugin_v2.py) · [Plugin tests](tests/test_core_plugin_v2.py) · [Offline checks](docs/autoscript-host-v2.zh-CN.md#独立离线验收) · [Acceptance criteria](docs/acceptance-gates.md) |

## License

This independent research project has no affiliation with or endorsement from the Azur Lane rights holders, ALAS maintainers, Google/ANGLE or Unity.

[GPL-3.0-only](LICENSE) applies unless a file carries a different notice. ALAS integration patches retain the GPL. ANGLE patches and overlays retain their BSD-style license. Game assets, APKs, Android images and account data are outside this repository. See [third-party notices](THIRD_PARTY_NOTICES.md) before distributing binaries.
