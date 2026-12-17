# Android development and recovery reference

Use the section for the backend or incident at hand. Paths, device names,
hardware inventory and network observations describe a particular setup.
Check them against the current host. Paths inside this guide start at the
repository root. The [repository instructions](../AGENTS.md) cover live input,
authorization and data protection.

## Mac connectivity for explicitly requested HVF work

The Apple Silicon Mac used for macOS/HVF adaptation is reached over the local
network with:

```powershell
ssh ryanliang@Ryans-MacBook-Air.local
```

Prefer this mDNS hostname over a DHCP address. If it does not resolve, confirm
the Mac is online and on the same LAN before using a currently verified LAN IP
as a temporary fallback. Do not persist credentials, account data, or a stale
DHCP address in the repository.

## Local Android builds and Redroid lifecycle

Local Windows/WSL is the only active development and image-build environment.
Use it for repository work, adapter and observer development, focused tests,
Redroid runtime debugging, source synchronization, and Android image builds.
The validated local Redroid workflow is documented in
`docs/local-wsl-redroid-dev.zh-CN.md`.

The local Project runtime uses the common `redroid` backend with
`container_engine: wsl-docker`. Export its configuration with the Windows
manager's `Config` action; keep container operations in that manager and
game/ADB/observer recovery in the shared runtime lifecycle. Do not introduce
another ALAS task or login state machine in the WSL host adapter. A native SDK
empty login page is an account-input boundary, never Unity observer readiness.
Preserve Android's existing userdata-root mode on repeated Start; Android init
owns `/data` permissions. Launch the WSL keepalive detached and hidden so it
cannot hold a caller's captured output streams open.

### Rollback rehearsal

Local image rollback rehearsals use a stopped Project userdata directory as
the read-only lower layer of temporary overlay mounts. Stop and remove the
trial container, then unmount its overlays, before restarting Project. Never
restore a trial by deleting or overwriting Project userdata. Keep controlled
fixture rollback evidence separate from real release-version compatibility;
retired FBE/block-device images are not compatible host-directory candidates.

### Host and mount preflight

The local machine now has the 64 GB memory upgrade installed, but the full
Android build environment is not qualified by the hardware installation alone.
Before a full AOSP sync or image build, re-run the documented host preflight
against the actual WSL memory allocation, physical-disk and VHD free space,
toolchain, source roots, and backend-owned output paths. Until that preflight
passes, use the local machine for the already validated development/runtime
surface and do not claim local clean-build, provenance, or reproducibility
capability.

The synchronized KVM and Redroid source trees live on independent VHDX
filesystems, not on the WSL distribution root. Every `wsl --shutdown`, Windows
restart, distribution restart, or build-host reconfiguration invalidates the
assumption that those filesystems are still mounted. Before inspecting source
state or running `repo init`, `repo sync`, patching, or a build, run:

```powershell
& 'D:\Runtime\ALAS\Mount-ALASBuildDisks.ps1'
```

Then verify with `findmnt` and `blkid` that `/srv/android-build/kvm` is UUID
`7febc493-864e-4e35-a01c-3090515de95e` and
`/srv/android-build/redroid` is UUID
`fd5ab68a-32b8-4fd7-987c-3b1c0575a12f`. Inspect each checkout as its owning
`alas-kvm-build` or `alas-redroid-build` account and confirm the locked manifest,
project inventory, and retained sync receipt. An empty or small directory at a
mount point is not evidence that the source is missing. If either UUID is not
mounted, stop: do not write into the underlying WSL root directory and do not
start a replacement source sync.

### Build ownership and isolation

External build machines are retired and out of scope. Do not search for,
connect to, renew, or request credentials or endpoint details for an external
build machine. Use only the local Windows/WSL build domains and retained local
artifacts. A local WSL result does not automatically qualify native-Linux
Redroid behavior; when local evidence cannot establish a support property,
leave that property explicitly unqualified instead of seeking an external host.

Keep normal build work unprivileged. Never start an entire build with `sudo`,
`sudo -i`, or a root-owned `HOME`/`OUT_DIR`. Elevate only the exact command that
inherently needs root, such as installing a host package, managing a loop device
or mount, changing a system service, or running a root-required OCI/userdata
packaging step. Afterward, verify that retained source, output, cache, archive,
and evidence files remain owned and writable by the correct local build user.

Redroid and KVM have separate source trees, build users, caches, scratch
directories, output, runtime state, evidence and archives. Keep each backend
within its own build domain. They can run concurrently with disjoint storage.
They still share CPU, physical memory and I/O bandwidth. A shared build lock
cannot protect an incorrectly mounted disk or correct a path collision.

### Image development and qualification

Incremental builds and retained artifacts can shorten local iterations.
Diagnose build failures before discarding logs, caches or usable outputs.
For image qualification, check the claimed path through boot, ADB, ANGLE
NULL, observer readiness, installation or upgrade, userdata persistence,
recovery and rollback. A clean build, second build or another ABI provides
evidence only for the corresponding reproducibility or support claim.

## Headless and screenshot rules

The primary local AVD is currently:

`D:\Runtime\AndroidAVD\alas_game_api32_x64.avd`

Verify that the path still exists before using it. Do not assume an emulator
serial from documentation examples; discover and bind the exact device.

The Headless Unity runtime has a mandatory cold-start contract. Every game
launch or restart, including update and recovery restarts, must pass the Unity
extra `-force-gfx-st`; do not use a plain `am start` for this package. The
equivalent explicit ADB launch is:

```powershell
adb -s <discovered-serial> shell am start -W --es unity '-force-gfx-st' -n com.bilibili.azurlane/com.manjuu.azurlane.MainActivity
```

An observer socket existing after a plain launch is not runtime-health
evidence: without this Unity argument the socket may exist while main-thread
semantic export remains unavailable. When that symptom appears, first verify
the actual launch contract. Recover by force-stopping the exact package and
cold-starting it with the required Unity extra, then re-validate the exact
package, foreground activity/PID, fresh coherent generation, and required
typed semantic surface before continuing. Do not diagnose this condition from
the framebuffer or work around it with screenshot or coordinate input.

When the game is routed through ANGLE NULL:

- a black emulator/ADB screenshot of the game is expected;
- do not use screenshots for visual QA, navigation, state diagnosis, or task
  acceptance;
- do not disable ANGLE NULL merely to inspect the game visually unless the task
  explicitly requires a separate rendered-mode investigation;
- use typed observer state, semantic traces, generations, action receipts, and
  postconditions instead.

System UI or other non-game surfaces may have different behavior. A visible or
black framebuffer alone is not evidence that the semantic runtime is healthy
or broken.

## Emulator DNS and TUN troubleshooting

If the game reports `最新版本获取失败（请检查网络连接情况）` or login/update
stalls while the observer remains healthy, check guest DNS before repeatedly
clicking retry or rebuilding/reinstalling anything. Windows TUN/proxy software
can expose a virtual DNS resolver that the emulator's automatically selected
DNS path cannot use. Treat this as a possible cause, not a proven diagnosis
from TUN being enabled alone.

- First wait for `adb -s <discovered-serial> shell getprop sys.boot_completed`
  to return `1`; DNS failures during Android startup are not conclusive.
- Compare Windows `Resolve-DnsName <relevant-hostname>` with guest resolution,
  for example `adb -s <discovered-serial> shell ping -c 1 -W 2 <relevant-hostname>`.
  `unknown host` indicates a resolution failure; a hostname resolving to an IP
  followed by lost ICMP packets does not establish that DNS or HTTPS is broken.
- Inspect `Get-DnsClientServerAddress -AddressFamily IPv4`, guest
  `dumpsys connectivity`, `ip route show table all`, and proxy/private-DNS
  settings as needed. Android may keep the default route in a policy table;
  an empty default route in the main table alone does not prove disconnection.
- If host resolution works but guest resolution fails, test a currently
  reachable resolver explicitly with
  `Resolve-DnsName <relevant-hostname> -Server <resolver-IP> -DnsOnly`.
  Prefer a verified resolver appropriate to the current network and intended
  DNS/privacy routing; do not hardcode an old LAN address or silently bypass
  an explicitly required proxy-only route.
- A localized recovery is to restart only the task-owned AVD with its existing
  launch arguments plus `-dns-server <verified-resolver-IP>`. Confirm no other
  task is actively using that instance before restarting it. Preserve the AVD,
  userdata, image, renderer and other launch settings. This is a launch-time
  override, not a permanent fix for future launches.
- Do not disable the system TUN/proxy, change system-wide DNS, reset userdata,
  reinstall the game, or switch away from ANGLE NULL as the default DNS fix.
  If the resolver override does not help, inspect guest connectivity and the
  actual failure instead of assuming another DNS address will solve it.
- After recovery, recheck guest resolution and actual game login/update, launch
  the game with `-force-gfx-st`, and verify package/foreground/PID, advancing
  coherent semantic frames and the intended usable page. DNS success alone is
  not evidence that the game is ready for development.

Observed on 2026-09-09: Windows `xray_tun` advertised DNS `172.18.0.1`, while
WLAN advertised `192.168.5.1`. The emulator's default DNS path failed to resolve
names. After verifying the LAN resolver, restarting the same AVD with
`-dns-server 192.168.5.1` restored resolution; subsequent game startup/login
recovery reached the main page with fresh semantic state while TUN remained
enabled. These addresses are historical examples, not defaults or allowlists;
the result supports a DNS-path compatibility issue, not proof that all TUN
configurations break emulator networking.

## Integration and validation references

- When changing an ALAS patch-series member, update and verify the member hash,
  combined patch, manifest, and dependent evidence.
- Do not relax hashes, support classifications, fail-closed assertions, or
  expected evidence merely to make a verifier pass.
- For ALAS integration or support metadata changes, consult the relevant
  patch-series, patch-tree, support-matrix and configuration verifiers in
  `integration/alas` and `scripts/python`. The test entry point is in the
  [repository instructions](../AGENTS.md).
- When changing compatibility handling, cover the pinned baseline, a
  representative upstream change and isolation of unrelated tasks.
- In support reports distinguish configuration, observation, input, recovery,
  offline checks and live-device results. Record unresolved blockers and
  conditions for resuming the work.
