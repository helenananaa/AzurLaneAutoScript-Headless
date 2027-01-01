# Third-party notices and distribution boundary

This file records the license boundary of the source repository. It is not a
complete notice bundle for binary artifacts built from external projects.

## Repository license scope

Except where a file or directory carries a different license notice, original
source and documentation in this repository are distributed under the GNU
General Public License, version 3 only (`GPL-3.0-only`), in [LICENSE](LICENSE).
Copyright remains with the respective contributors.

## AzurLaneAutoScript (ALAS)

- Upstream: <https://github.com/LmeSzinc/AzurLaneAutoScript>
- Pinned integration commit: `d6b0e87e0ae7783231e72d7b3a283f951fc37928`
- Upstream license: GNU General Public License v3.0
- Editable integration surface: `integration/alas/series/*.patch` ordered by
  `integration/alas/series/series.json`
- Generated compatibility output:
  `integration/alas/0001-semantic-oracle-hooks.patch`

The integration patch series modifies and contains context from GPL-covered ALAS
source. It is distributed under `GPL-3.0-only`. This repository does not
contain a complete ALAS checkout. Desktop releases starting at 0.2.0 include
the patched scheduler source, campaigns, configuration metadata and deployment
templates. They omit the upstream game artwork and runtime accounts. The
release tag supplies the controller, build scripts, patches and dependency locks.

## AzurPilot terminal UI

- Upstream: <https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/module/tui>
- Copyright remains with the AzurPilot contributors. Upstream
  [GPL v3 license](https://github.com/wess09/AzurPilot/blob/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/LICENSE)
  is included here in [LICENSE](LICENSE).
- Modified 2026-12-20. The files in `python/alas_headless/tui/widgets/`
  adapt the corresponding `module/tui/widgets/` files. The TUI app adapts
  `module/tui/app.py`, and `python/alas_headless/console/settings.py` adapts
  schema and translation helpers from `module/tui/backend.py`. Changes include
  compact layouts, explicit confirmation, read-only fields and the managed
  ALAS bundle interface in place of AzurPilot's process manager and database.
  No AzurPilot game runtime, account storage or game assets are bundled.

## AzurPilot WebUI

The [web frontend](webui/) includes selected React components, utilities, styles and
adaptations of [wess09/AzurPilot frontend](https://github.com/wess09/AzurPilot/tree/c8ddc0c6f06b55f054742f5deb782e45a4aec0ea/frontend)
at the same revision as the terminal UI. Copyright remains with its contributors.
The upstream GNU GPL v3 text is included in [LICENSE](LICENSE). See the
[source inventory](webui/UPSTREAM.md) for file-level provenance and changes
made on 2026-12-20 and 2026-12-22. The standalone profile dialog adapts AP’s
application shell, creation dialog, tabs and shared form controls. Adaptations also include
the CodeMirror filter editor, Radix menus, queue actions, fleet tabs and task
priority editor. The default-neighbor insertion function in
`python/alas_headless/task_priority.py` is from the same revision of
`module/config/task_priority.py`. ALAS owns task execution and scheduling.
The original game assets and account-management code are excluded.
Third-party npm dependencies, including CodeMirror and Radix UI, retain
their own licenses.

## ANGLE

- Upstream: <https://chromium.googlesource.com/angle/angle>
- Public mirror: <https://github.com/google/angle>
- Pinned revision: `be80ce591a481c12d60c50d6040d40c035b40a2b`
- License: ANGLE BSD-style three-clause license, reproduced in
  [LICENSES/ANGLE-BSD-3-Clause.txt](LICENSES/ANGLE-BSD-3-Clause.txt)
- Local surfaces: `patches/angle/`, `patches/angle-g3/`, and
  `overlays/angle-g3/`

Those directories contain patches for, or source intended to be placed into,
ANGLE and retain ANGLE's BSD license and copyright notices. The root GPL
license does not replace those file-specific terms.

The source tree does not track compiled Android binaries. Windows 0.2.0
distributes the x86_64 ANGLE NULL APK and the ARM64 EGL observer built with
Android NDK 23.1.7779620. The exact input hashes and observer revision are in
[ANGLE notices](LICENSES/desktop/ANGLE-NULL.txt) along with notices from the
pinned GN build graph. See also the [NDK notices](LICENSES/desktop/Android-NDK-NOTICE.txt).
The ARM64 implementation is in `overlays/mumu/GuestEgl.cpp` and
`overlays/angle-g3/`, built by `scripts/python/build_mumu_egl.py`. No MuMu
system libraries, game code or installation-specific device disk is distributed.

## Windows desktop packages

The installer, portable archive and runtime archive include a generated
`THIRD-PARTY-NOTICES.txt` for the packaged dependencies. Electron and Chromium
license files are also in the application directory. Additional license files
remain in Python package metadata. The supplemental notices for wheels and npm
packages that omit license text are kept in `LICENSES/desktop/`. The desktop
build uses the CPython 3.11.18 standalone distribution, the AutoScriptCore
revision pinned in `scripts/python/bootstrap_alas_webui.py` and the locked
desktop and WebUI dependencies. The emulator supplies ADB. The build removes
bundled third-party device agents, ADB binaries and unused video capture codecs.

## Unity

`unity/HeadlessContract/` contains project source and configuration, but does
not contain the Unity Editor or Unity package source/binaries. Unity software
and built-in packages are obtained separately and remain governed by Unity's
applicable engine, package, and companion-license terms. The repository's GPL
license does not relicense Unity software.

## Android, AOSP/Cuttlefish, QEMU, Gradle, and build tools

Scripts may invoke or download separately obtained Android SDK components,
Chromium depot_tools, AOSP/Cuttlefish images, QEMU/Android Emulator binaries,
Gradle components, or platform toolchains. They are not included in the Git
history of this source repository and remain under their own licenses. If any
of them are later distributed as release assets, their exact source, license,
NOTICE, source-offer, and attribution requirements must be reviewed for that
artifact.

## Azur Lane game, accounts, and trademarks

This repository does not distribute the Azur Lane APK, game resource packs,
account data, original game images, audio, or proprietary game binaries. Local `artifacts/`
and `evidence/` directories are ignored and are not part of the open-source
distribution. Users must obtain and use the game and any account data under
the terms that apply to them.

The README and WebUI use two unofficial, AI-generated illustrations of
Observer Zero. The icon (`webui/public/mark.png` and `favicon.ico`) and
pixel mascot (`webui/public/observer-zero.png`) reference the character
[artwork catalogued on BWiki](https://wiki.biligame.com/blhx/织梦者).
The reference artwork is not included. The project claims no rights to
the underlying Azur Lane character design.

Azur Lane and the names and marks of its publishers and developers belong to
their respective owners. This is an unofficial research project and is not
affiliated with or endorsed by the Azur Lane rights holders, ALAS maintainers,
Google/ANGLE, or Unity.

## Release-asset gate

Do not attach APKs, Android images, toolchains, game resources, userdata, or
captured account evidence to a public release merely because the source tree
is publishable. Every binary release needs an artifact-specific provenance and
license review, complete third-party notices, required corresponding source or
source offer, integrity hashes, and a privacy check.
