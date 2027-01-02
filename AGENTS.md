# Repository instructions

## Runtime ownership

Use upstream ALAS as the baseline for game decisions. Reuse its task state
machines, scheduler, priorities, navigation, combat and completion criteria
by default. Preserve the user's ALAS configuration for purchases, filters,
resource allocation and stop conditions. Keep one implementation of each
game workflow. Do not build a parallel task engine in the adapter.

Run the Azur Lane Unity client with ANGLE NULL. Headless adapts observation,
OCR, template and input ports to typed Unity state. A semantic screenshot
refreshes an immutable frame. Never synthesize pixels or use screenshot, OCR,
approximate coordinate or generic input fallbacks.

When behavior diverges, check observation, timing and input mappings first.
If a verified runtime difference or upstream defect requires a state-machine
change, make the smallest change in the ALAS integration. Explain the
divergence and cover the affected path with a regression test or replay.
Never bypass a missing mapping by changing the task's goal or declaring
success.

Headless owns instance management, remote connections, diagnostics and
offline replay. It may extend ALAS retries, recovery and scheduling to
improve reliability. Respect the user's error-handling settings. Isolate,
defer or disable a failing task when safe so independent tasks can continue.
Stop the template if failures are widespread or safe continuation cannot
be verified. Log the affected task, cause and recovery decision, including
any automatic disablement. Never repeat an action whose effects are uncertain.

## Live operations

- Discover the device and verify the intended account, server, task and stage.
  Every game launch or restart requires the Unity extra `-force-gfx-st`.
  A black game frame is expected with ANGLE NULL. Verify readiness through
  advancing semantic state. A socket or an empty SDK login page is insufficient.
- Before input, check the exact package, foreground activity and PID, a fresh
  coherent generation and a unique, actionable target with a reviewed mapping.
  Check blockers and verify the resulting state. If state is ambiguous, stale,
  truncated, malformed or unchanged, stop the affected action and diagnose it
  before retrying. Report unsupported pixel access explicitly.
- A requested live task covers normal recoverable actions within that task,
  including navigation, combat, ordinary rewards and necessary restarts.
  Confirm the instance is available before restarting it.
- The user configures tasks and in-game spending in ALAS. In normal operation
  use the installed ALAS menu, argument metadata, scheduler, filters and stop
  conditions, including unlimited runs where ALAS supports them. Do not add
  task or setting allowlists, approval prompts, independent resource budgets
  or per-day purchase quotas. Record actions and verify their effects.
- Keep bounded qualification runs and diagnostic fixtures separate from normal
  operation. Evidence labels describe testing coverage only. A missing input
  mapping stops that action and must explain the missing capability.
- Keep credentials private and preserve device bindings. Account binding,
  credential changes, destructive resets, reinstalls that risk losing state
  and unrelated account mutations require separate explicit authorization.
- Keep ANGLE NULL unless a separate rendered investigation was requested.
  Preserve system proxy, DNS and routing settings during guest troubleshooting.

## Android images and local data

Use local Windows/WSL for Android development and builds. External build
machines are retired. For image work, consult the [Android operations
guide](docs/android-operations.md) before accessing build trees. Verify the
VHDX mount identities, resources and ownership before sync or build. Stop if a
mount is missing. Keep KVM and Redroid build users, trees, caches, artifacts
and runtime data separate. Elevate only operations that require it.

Preserve userdata and permissions. Rehearse rollback against read-only base
data with temporary overlays. Keep container management in the Windows manager
and game recovery in the shared runtime. See the same guide for AVD launch,
guest DNS recovery and Mac connectivity for requested HVF work. Keep secrets
and account data out of the repository.

## Compatibility and evidence

`integration/alas/upstream-lock.json` identifies the reproducible baseline.
Use capability and protocol checks for newer releases. Tolerate harmless
additions and ordering changes. If a capability cannot safely run, explain
what is missing and how to recover. Keep independent tasks available.

Preserve unrelated edits, runtime locks, artifacts and evidence. Maintain
exact identities for reproducible builds, patch application and qualification.
When changing a patch member, update and verify its hash, combined patch,
manifest and dependent evidence. Keep generated support documentation in sync
with `integration/alas/support-matrix-ledger.json`. Distinguish best-effort
compatibility from qualified support and offline evidence from live results.
Limit claims to the tested platform, task and conditions.

## Validation

Choose checks according to the change, risk and cost. Verify changes to live
input, spending, destructive operations, patch integrity or support status
before relying on them. See the [integration checks](docs/android-operations.md#integration-and-validation-references)
for patch and compatibility work.

Use the project Python with `PYTHONPATH=python` and select `tests` or a specific
test path. Root discovery can collect retained upstream and evidence trees.
On this Windows host, run the following in a test-only PowerShell process.

```powershell
$env:PYTHONPATH = 'python'
python "$HOME\.codex\run-pytest.py" -q tests
```

On hosts without that launcher, use `python -m pytest -q tests` with the
same import path and the host's test isolation settings.
