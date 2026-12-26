# ALAS integration overlay

The current [locked ALAS revision](upstream-lock.json) is
[`d6b0e87e`](https://github.com/LmeSzinc/AzurLaneAutoScript/commit/d6b0e87e0ae7783231e72d7b3a283f951fc37928).
Its [module inventory](series/modules.json) assigns each of 149 Python files to
one of 35 patch members. The [migration report](../../docs/alas-upstream-20261223.zh-CN.md)
records the clean build, offline checks, and the specific tasks run on CN and
EN Redroid. Island automation is outside this migration. Existing installed
ALAS directories and account configurations are not overwritten.

## Historical checks through 2026-10-30

The earlier upstream commit was `81ccf63b4540f00241628c82a58c02c7a2bb11af`.

The 2026-10-30 patch series had 253 ordered members, shared by the Windows
AVD and local WSL Redroid task paths. KVM and Mac/HVF lifecycle implementations
are also integrated without extending their account/task qualification.
Use the [mainline local entry](../../docs/local-runtime-entry.zh-CN.md) for the
retained local instance and the [integration record](../../docs/main-integration-20261023.zh-CN.md)
for the earlier integration regression results. The local
[Daily/CL1 evidence](../../artifacts/goal-live-20261029/daily-to-cl1-live-milestone-r1.json)
records successful native Daily return, defeat recovery, and the restored native
AP recovery rule separately from incomplete game quotas and overall soak status.
The [2026-10-30 pre-push review](prepush-review-20261030/result.json)
passed that offline regression: 8944 passed, 254 skipped, exit0.
All 253 patch members applied to the clean pinned source and 160 patched
Python files compiled; task/configuration and support-matrix checks passed.
The retained R7/R8 failures and subsequent focused fixes remain separate;
see the [R8 assessment](../../artifacts/goal-live-20261029/current-full-regression-assessment-r5.json).
An AST-preserving newline cleanup after the full run passed 83 affected tests.
This offline result does not extend live-device or unattended qualification.
The capability ledger remains the
support authority.

## Runtime compatibility and validation

For bounded long-running qualification, the optional
`ALAS_SEMANTIC_TACTICAL_REWARD_BUDGET` sets the initial tactical reward count.
The existing Boolean opt-in still grants one; using both takes the larger
initial count rather than adding them. Counts are consumed by the existing
shared ledger and are not renewed per task. Closed-run balances remain sealed.

ALAS owns task selection, scheduling, recovery and task state machines. The
adapter replaces observation and reviewed input boundaries. The baseline
commit, source hashes and exact patch series describe reproducible
qualification; they are not a global runtime allowlist for installed ALAS or
game updates. Existing typed capabilities may run on newer revisions as
best-effort compatibility, without promoting their support status.

Optional page readers must establish their own page before consuming its
fields. Inactive configuration branches must not stop unrelated active work.
The original ALAS scheduler handles its queue without a second whole-config
semantic preflight. Scope missing capabilities to the affected task or branch;
package/PID, foreground, freshness, coherence, blockers, unambiguous targets
and action postconditions remain mandatory.

The support authority is [support-matrix-ledger.json](support-matrix-ledger.json)
and its [generated matrix](../../docs/alas-config-support-matrix.md). The
[robustness audit](../../docs/alas-robustness-audit-20261002.zh-CN.md) separates
current fixes, remaining restrictions and qualification-only checks.
Run focused tests during development. Patch changes also need member hashes,
combined-patch and patch-tree verification plus a support-metadata refresh;
full device matrices belong at support promotion or release milestones.

## Patch series

Edit an isolated checkout at the locked revision with the current overlay
applied. Assign any new paths in `series/modules.json`. Run
`python scripts/python/export_alas_modules.py --source <checkout> --write`
to regenerate the members, their hashes, the manifest and combined patch.
Omit `--write` to check reproducibility. File moves between modules require
an explicit inventory change. Review any obsolete members before removal.
The clean build checks every resulting Git blob against the full-index diff.
Refresh the support ledger, pixel inventory and Web task data as described
in the [migration report](../../docs/alas-upstream-20261223.zh-CN.md).


The ordered integration source is `series/series.json`; it is the authority
for the current member inventory. Build its deterministic combined patch with:

```powershell
$env:PYTHONPATH = 'python'
python scripts/python/build_alas_patch_series.py `
  --output artifacts/alas-semantic-oracle-hooks.generated.patch
```

The builder requires consecutive order, the pinned upstream lock, safe
repository-relative member paths, exact SHA-256 values and LF-terminated
bytes. The checked-in `0001-semantic-oracle-hooks.patch` must match the
generated output. These are patch integrity checks, not per-action runtime
version checks.

## Historical qualification notes

Member `1569-opsi-native-rest-ap-policy.patch` restores the original
`check_rest_ap` decision in the typed AP branch: current AP plus the remaining
ten-minute regeneration periods today can skip the existing preserve check.
The native threshold, caller flag, purchase policy and typed input boundaries
remain unchanged. Both sides of the threshold and the original pixel branch
are covered by `test_opsi_ap_rest_native_policy.py`. Clean pinned application,
compile and configuration checks are under `ap-rest-policy-20261029`; these
offline results do not establish strategic live qualification.

Member `1568-research-inherited-queue-cancel.patch` lets the native Research
entry cancel an inherited, unsubmitted queue confirmation before its existing
detail-quit and task flow. The typed port admits only the exact queue-cancel
dialog with no current selected-project transaction; it never confirms an
unknown project. Patch and focused offline checks are separate from the
continuing live qualification and do not promote support classifications.

The following notes record successive G/H/I milestones and bounded live
experiments. Statements such as "production stops at G18", "claim disabled by
default", old resource counts and a second environment-variable opt-in
describe the respective experiment, not the current global runtime policy.
They are retained to explain the linked historical receipts. Use the current
ledger and runtime policy for present support and grants; do not replay this
entire history as a gate after an ordinary development edit.

Member `1564-native-common-cv-preservation-ports.patch` supplies the typed
preconfirmation, scrollbar and scanner boundaries used by the original ALAS
common-carrier policy. The old shortcut's compatibility guard remains closed;
the new functional entry invokes original ALAS preservation before submission.
Real-device preservation and scrollbar/cancel checks passed without resource
consumption. A protected one-click transaction subsequently retired 12 ships
after preserving one carrier and disassembled 20 equipment items. Its enclosing
test helper failed while saving the following scanner observation; a separate
resume proved the original abandoned-carrier keep-one boundary and return to
Main. These processes are not an uninterrupted full-handler proof. Protected
old retirement stopped at a level warning whose native popup condition matches
the pinned upstream source; the additional warning and abandoned-carrier
resource paths remain unqualified. The SDK244 full offline regression passed
8457 tests with 254 skips. See the [scoped record](common-cv-ports-20261026/result.json);
these checks do not promote the support ledger or establish unattended stability.

Member `1565-native-os-back-loading-handoff.patch` lets the original OS search
interruption and shared navigation loops take their next screenshot when
`os/page/back` was refused before input by loading alone. Foreign or compound
blockers and other targets still escape. Both native owners had failing
regressions before the change; the final focused group passed 73 tests with
5 skips, followed by patch/hash/tree and support checks. Original zero-resource
interruption returned the running game to Main; a naturally scheduled repeat
of the full task handoff remains under observation. The SDK244 full result
above predates this narrow native change. The current245 integration plus
diagnostic SDK then passed one coherent full Python regression: 8473 tests,
254 skips, exit0, with 2950 repository and five actual native source hashes
unchanged at completion. The prior R10 failed test receipt remains intact; its
Windows CtrlBreak readiness fix changed only the test fixture. See the
[current full result](diagnostic-full-regression-20261026/result.json), which
also records a pytest exit-time global temporary-directory cleanup permission
error. No global directory or permissions were changed. This is offline
evidence; exact loading-race repetition and broader task stability remain
separate live qualifications.

The subsequent SDK strategic-search ownership repair records an accepted
strategic ON until its native task ends, independently of local auto-search
OFF. The original ALAS interruption/result handlers then keep using their
existing typed ports. Eight focused cases and the subsequent coherent full
regression passed: 8481 tests, 254 skips, exit0, with 2954 repository and five
actual native file hashes unchanged at completion. See the
[repair scope](strategic-search-combat-owner-20261026/result.json) and
[ownership-fix full snapshot](strategic-owner-full-regression-20261026/result.json).
The failed prior mixed case and its original restart remain recorded; natural
post-fix interruption repetition is still a separate live qualification.

A later single-file SDK repair lets a committed Operation Siren battle treat
its exact covered statistics control as absent during a passive poll, using
the same screenshot oracle. Original ALAS retains polling; all typed input
checks remain unchanged. The related regression passed 97 tests with one skip, including
nine new cases; see the [passive observation repair](opsi-statistics-passive-poll-20261026/result.json).
The full snapshot above predates this repair. Its current full regression and
live statistics-path repetition remain separate pending qualifications.

The patch adds opt-in observation and action ports without changing default
ALAS behavior:

- `ModuleBase.appear()` routes named resources to the semantic adapter.
- `ModuleBase.match_template_color()` and `image_color_count()` route the
  remaining reward-state observations to the same adapter.
- `Control.click()` routes mapped clicks to the observer-derived ADB point.
- `Ocr.ocr()` resolves reviewed OCR rectangles from typed Unity text while a
  semantic session is active; it never silently uses pixels in semantic mode.
- Raw multi-click, long-click, swipe, drag, and low-level click dispatch are
  rejected while semantic mode is active.
- `Reward.reward_mission()` only brackets one adapter context. The original
  ALAS reward state machine, including its timers, retries, collection loop,
  popup receive loop, and daily/weekly branch ordering, remains the owner.

The adapter is deliberately incomplete. Reviewed main-page aliases and the
explicit task virtual resources are accepted. The widely reused `BACK_ARROW`
is contextual only inside reviewed commission/tactical flows and remains
unmapped elsewhere. `GOTO_MAIN` resolves only when one reviewed campaign-menu,
construction, or research page identity supplies a unique exact back target.
During a task context, unrelated presence checks may return false only while
an independently proven task surface exists; otherwise they also raise. The
adapter never falls back to a black screenshot or an asset's old rectangle.

Mapped presence/clicks also require the observer's top EventSystem raycast
result to belong to the mapped Button. Active/interactable state and bounds
alone are insufficient.

The generic ALAS `POPUP_CONFIRM` path is not broadly enabled. It resolves only
when the typed Msgbox content exactly matches the pinned Chinese
`服务器连接失败，是否重新连接？ [NetworkDown]` prompt, both button labels are
the reviewed cancel/confirm pair, and the chosen confirm Button is the top
EventSystem raycast target. Other confirmation dialogs remain closed.

Campaign combat `GET_SHIP` is translated separately from the incomplete combat
manifest. The adapter requires one topmost full-screen
`NewShipUI(Clone)/shake_panel/click` Button and coherent non-empty display name,
dialogue name, ship type, and dialogue; both name fields must agree. This lets
the original ALAS `handle_get_ship()` close ordinary acquisition pages without
depending on the event stage or ship identity. A covered page is absent, not
clickable. `NEW_SHIP`, which means the narrower first-acquisition marker, remains
unqualified, and the blank manifest entries are intentionally not promoted
without a complete uncovered raw live frame.

The mission input provider is narrower than normal ALAS reward handling. It
translates ALAS's `MISSION_MULTI`, `MISSION_SINGLE`, `MISSION_UNFINISH`, page,
reward-popup, and default-navbar observations from typed Unity snapshots. It
requires the same mission signature across two increasing generations before
reporting a claimable or unfinished state. The provider maps the exact
`GetAllButton` and reviewed `AwardInfoUI` close actions back into ALAS's normal
claim/click/receive loop. Claim input remains disabled by default even when
`GetAllButton` is present.

One controlled claim-all per `reward_mission()` invocation is available only
with a second explicit opt-in:

```powershell
$env:ALAS_SEMANTIC_ALLOW_MISSION_CLAIM_ONCE = '1'
```

The adapter resets a one-input claim budget when ALAS enters
`Reward.reward_mission()` and discards it in `finally`. The claim action still
requires the unique actionable `GetAllButton`; ALAS then owns the popup receive
loop while `GET_ITEMS_1`/`GET_ITEMS_2` are translated to exactly one reviewed
`AwardInfoUI`/`AwardInfoUI1` close target. Without this variable, ALAS may
observe the claimable state but the first claim action fails closed before ADB
input.

The typed observer exposes the six mission sidebar Images with exact selected
and unselected sprite pairs. ALAS's existing Navbar remains the state-machine
owner; reads and clicks are translated to those reviewed Images. A live adapter
loop selected weekly, proved the selected sprite, returned to all, and exited
the task page. Positive mission red-dot behavior is not yet proven. Weekly-only
full reward runs, numeric-row claiming, ship-reward popups, and empty-page
inference remain closed.

Additional typed readers cover reward summary counts, commission rows and
empty state, tactical slots/books/skills, research cards/detail/queue,
construction pool/cost/submit confirmation, dorm summary/feed inventory, and
visible campaign chapter/stage labels. The pinned patch changes those ALAS
observation and input ports while leaving ALAS responsible for filtering,
selection, retry loops, queue filling, popup loops, and scheduling.

The three normal-campaign entries also share a strict pre-navigation config
boundary. `Main`, `Main2`, and `Main3` have the same nine groups and 54 fields;
only their required `Scheduler.Command` identities differ. After the existing
normal-route check, all six StopCondition values are validated before any
semantic scope or navigation is opened. This classifies configuration only:
the original ALAS stop-condition methods still own oil/level comparisons,
run-count decrement and persistence, map progression, and scheduling. Other
campaign families are not constrained by this Main-only boundary.

Event entry has a parallel task-family boundary. Event/Event2, EventA-D, and
EventSp share the same nine groups and 54 base fields; A-D retain their two
EventDaily rotation fields. Before any semantic scope, daily directory
enumeration, or SP path probe, the runtime validates an exact event folder,
the task-specific stage family (including the pinned T/HT aliases), and the
allowed entry mode. The existing EventDaily validator still owns filter and
cursor semantics, including server-day reset ordering. This gate classifies
entry configuration only and does not by itself claim live battle coverage.

EventSp's pinned main path is live-qualified by
`eventsp-sp-auto-search-live-validation-receipt-20260825-r11.json`. The original
task proved the exact SP attempt and `(1,2,0)` fleet tuple, handed the map and
combat to official auto-search without combat/grid/viewport input, captured the
Boss total-reward exit, returned to the event page, persisted RunCount `1 -> 0`,
and scheduled the next server update. This is panel-level `L` evidence for the
reviewed default path, not full coverage of every shared campaign field.

When ALAS is already on a normal or reviewed shared event campaign map, the
patch passes ALAS's own map shape, land cells, and enabled fleet count to the
read-only semantic map model. Event C/D reuse the same model in their effective
hard mode instead of falling into the unrelated 11-4-only boundary. The
returned stable cells, fleets, enemies, and pickups are validated
against a deep copy of ALAS's native `CampaignMap`, initialized through
`map_data_init()`, and planned through ALAS's existing path methods. The
projection also follows ALAS's own `MAP_HAS_MOVABLE_ENEMY` and
`MAP_HAS_MOVABLE_NORMAL_ENEMY` capabilities: a typed siren or normal enemy may
leave its static spawn cell only when the corresponding campaign config says
that enemy family moves. Boss placement, land topology, unrelated hard maps,
and the opposite movable-enemy family remain fail-closed. The invocation logs
immutable per-marker reachability summaries and returns before
ALAS's existing retreat branch. A semantic marker is assigned to the displayed
fleet only when its suffix uniquely matches one typed ship sprite in the exact
top-stage roster across stable generations. The displayed `1|2` number is then
translated with ALAS's existing reversed-fleet rule before native indexed
locations are populated. G33 separately qualifies one ALAS-requested typed
viewport swipe. G34 then lets original `Camera.update()` consume a typed Unity
`View` and lets original `_goto()` recheck the target, but no grid Button,
fleet movement, combat, retreat, or map reward input is production-enabled.

The indexed projection is now also passed to a decision-only executor. It
calls ALAS's original `find_path_initial()` and `battle_function()` on an
isolated shell, keeps campaign-file `RoadGrids` attached to transactionally
overlaid native grid identities, and intercepts the first public `goto()`.
The runner logs ALAS's branch, logical fleet, target, expected result, cost,
full route, and optimized goto nodes, then returns. Any Device access, fleet
switch, `_goto()`, combat, retreat, timed emotion wait, unknown target, stale
projection, or route disagreement fails closed.

Campaign viewport movement has a separate canonical integer budget and remains
closed by default:

```powershell
$env:ALAS_SEMANTIC_CAMPAIGN_VIEWPORT_SWIPE_BUDGET = '1'
```

G33 uses one unit only at ALAS's existing `device.swipe_vector()` boundary.
The original `focus_to -> map_swipe -> _map_swipe` path owns the request; the
adapter validates the requested target and turns only the final vector into a
typed semantic gesture. A fresh same-PID map must preserve its logical
signature and all visible cells under a coherent planar projective transform,
with the requested target ending exact top-raycast. The qualification proof
stops before any grid click and keeps production enablement false.

G34 patches only ALAS's existing `Camera._update_view()` semantic-session
input. A normalized projective model turns fresh Unity grid geometry into the
`View` fields consumed by original `Camera.update()`; ALAS still owns its wait,
swipe prediction, camera coordinate, centering, and global-to-local logic. The
qualification continues through original `_goto()` and captures its final
`device.click(grid)` statement without delegating it. On the live F6 case,
`grid_input_injected=false`. Because that target was already within
`_walk_sight`, the harness used original `focus_to(F6)` as a bounded prelude;
G35 separately closes the organically out-of-sight branch. A qualification-
only empty-cell setup places the camera at F3 and closes; after a fresh typed
map and unchanged ALAS decision, original `_goto(F6)` itself requests the
single `(0,1)` camera gesture to F4. Its final grid click remains intercepted.

The camera setup budget is explicit-constructor-only, defaults to zero, and
has no environment-variable production opt-in. It accepts only an exact empty
sea cell and at most two correction gestures from the same original
`focus_to()` invocation. Completion requires the final typed target camera
state and clears any unused setup budget before the combat-decision context is
opened.

Campaign combat has a separate canonical integer budget and remains closed by
default:

```powershell
$env:ALAS_SEMANTIC_CAMPAIGN_COMBAT_BUDGET = '1'
```

G17 uses this value to prepare one decision-bound, zero-distance
fighting-enemy admission. It revalidates the exact Unity cell path, geometry,
top raycast, foreground, and blockers. G18 then runs ALAS's original `_goto()`
on an isolated shell through the low-HP check, original fleet ensure,
visibility/focus/centering, global-to-local conversion, color initialization,
and its own `device.click(grid)` statement. That call is captured and aborted;
the dynamic adapter input port is not invoked, the budget is not consumed, and
no grid tap is injected. The runner logs the eight-call prefix and raises
`ScriptEnd`. Do not treat a positive budget as live combat enablement until
the post-click ALAS combat observation chain is also qualified.

G19 supplies a separate qualification-only replay for that post-click chain.
Six complete typed phase tokens drive the original ALAS combat preparation,
execution, status, enemy-searching, arrival, native-map mutation, and path
rebuild on an isolated shell. Its D6, preparation, S-result, and experience
actions are virtual records only. The canonical ALAS patch deliberately does
not import or invoke this synthetic replay; the production runner remains at
the G18 capture boundary until every phase has an exact live Unity mapping.

G36 freezes that replay against
`profiles/g36-12-4-normal-one-battle.zero-input.json`. The normal replay
evidence records observation primitives, direct typed-state reads, Device
methods, pixel entrances, actions, sleeps, and timer boundaries while unknown
Device access remains rejecting. `g36-capability-surface.json` compares the
result with G19 and the exact G28 defensive scenarios. Rebuild it with:

```powershell
$env:PYTHONPATH = 'python'
python scripts/python/build_g36_capability_surface.py `
  --normal integration/alas/g36-normal-replay-surface.json `
  --output integration/alas/g36-capability-surface.json
```

The H02 surface is an inventory, not authority: every defensive root remains
`requires-h04-review`, capability promotion is false, and production readiness
is false.

H03 replaces the synthetic phase tokens on the normal path with the reviewed
G24 raw observer fixture. `g36-normal-observer.receipt.json` binds its seven
source-frame hashes to the pinned game, task profile, H02 surface, and current
observer manifest. The records infer preparation, executing, result S,
optional item receipt, experience S, enemy searching, stable map, six HP
values, and six levels. Stage the immutable reviewed artifact with:

```powershell
python scripts/python/stage_g36_normal_combat_evidence.py `
  --source H:\program\AzurLaneAutoScript-Headless\artifacts\g24-controlled-battle.fixture.json
```

The normal-only builder evaluates qualified positive mappings and never treats
an empty unqualified selector list as present. The typed combat flow resolves
the pinned ALAS queries, including mutually exclusive negative result grades,
and replaces the two color-count entrances with typed zero results. A pinned,
patched ALAS checkout can reproduce `g36-normal-observer-replay.json` with:

```powershell
python scripts/python/qualify_alas_combat_state_replay.py `
  --alas-root H:\program\AzurLaneAutoScript-g36-h03-patchcheck `
  --observer-fixture integration/alas/g36-normal-observer.fixture.json `
  --semantic-combat-flow `
  --output integration/alas/g36-normal-observer-replay.json
```

The original ALAS state machine selects the reviewed same-cell J3 branch and
completes its virtual one-battle replay with no framebuffer reads and no input.
J3 is evidence reuse for screen semantics, not a prediction of the later G36
live target. Defensive/recovery closure remains H04 work; both capability
promotion and production readiness remain false.

H04 materializes every H02 defensive root in
`g36-defensive-preflight.json`. Automation has complete reviewed observation
and action evidence. Alternate grades, ambush, guild/mission popups,
mis-click, the unqualified network-white variant, retirement, and story each
carry an explicit `qualification-stop` recovery before the original grid
click. Rebuild the report with:

```powershell
python scripts/python/build_g36_defensive_preflight.py
```

`closure_complete=true` means there is no implicit unknown row; it does not
mean execution is allowed. Because eight rows still require pre-grid recovery,
`grid_click_allowed=false`, all policy grants remain zero, and both capability
promotion and production readiness remain false. H05 may therefore run only
the input-free preflight and must stop at the original grid-click boundary.

H05's rendered live qualification is frozen in `g36-live-preflight.json` and
documented in `docs/g36-live-preflight-validation-report.md`. On PID `3094`,
two unchanged-map runs selected original ALAS `battle_0` route
`F5,F4,F3,E3`, rechecked the same exact top-raycast E3 geometry, and stopped at
the original `device.click(grid)` boundary. Bundle
`a8dfdb91c41da228b49dc706c0f6496ef3bb94e10b875ad08a541779af10a240`
has zero unknown calls and all Android/grid/camera input flags false. It does
not promote capability or production readiness.

G20 adds that replacement input boundary without changing the ALAS patch or
state machine. It accepts six complete, hash-bound raw observer snapshots only
when all 38 resource queries, blockers, three post-grid action Buttons, and
fleet HP/levels have reviewed exact Unity mappings. Fixture-provided phase
tokens are rejected. The G20 baseline was deliberately `0/38`, so the boundary
was testable but could not run production combat or spend the campaign-combat
budget.

G21 made the remaining evidence work reproducible. At that gate the sole
durable mapping source, `combat-observer-manifest.json`, retained exactly 38
entries; later gates expand and version that surface explicitly.
The package-verified trace recorder stores only raw, hash-bound observer
triples with `input_injected=false`:

```powershell
python scripts/python/capture_alas_combat_observer_trace.py `
  --serial 127.0.0.1:5581 `
  --output artifacts/g21-combat-trace.json
```

After review chooses six exact increasing generations, the fixture compiler
emits phase-local candidates and reconstructs the two map frames offline using
the pinned 12-4 topology. Neither tool imports or changes ALAS state-machine
logic, writes mappings automatically, or enables D6.

G22 adds a separate evidence-review promotion boundary. A review names exact
generations and exact all-of selectors; the promoter reparses the raw trace,
requires every selector in every chosen frame, computes evidence hashes, and
emits a manifest plus a source-frame receipt. The receipt verifier binds those
selectors back to the current manifest and raw frame hashes.

The first review promotes only `IN_MAP` from three complete blocked-surface
frames (`1/38`). It also records the exact `network_down` blocker as one
three-selector all-of rule. Blocker rules are now named and grouped, so a
generic cancel Button alone cannot trigger the rule. The separately explicit
`blocker_review_complete=false`, the remaining `37/38`, and unqualified fleet
stats keep `production_ready=false`:

```powershell
python scripts/python/verify_alas_combat_mapping_receipt.py `
  --trace artifacts/g21-current-blocked-trace.json `
  --receipt integration/alas/combat-observer-reviews/g22-in-map-network-down.receipt.json
```

This is still an observer-input change only. The canonical ALAS patch, G19
state machine, G18 production stop, D6 input, and combat budget are unchanged.

G23 uses the same separation for a qualification-only live combat chain. The
grid acquisition tool lets original `_goto()` spend one admitted exact map
input while an independent recorder remains read-only. Result-page actions
require two stable generations, exact foreground/PID/path/geometry continuity,
and an explicit one-use action budget.

The observed post-battle sequence may include AwardInfo and an urgent
commission dialog. G19/G20 therefore accept only four bounded 6-8 phase
sequences, with `GET_ITEMS_1` and `GET_MISSION` in fixed positions. Original
`handle_get_items()` and `handle_urgent_commission()` still own those clicks.
The union query surface is now 40 resources because the urgent-commission path
also reaches `EXP_INFO_A` and `EXP_INFO_B` fallbacks.

The checked-in manifest is currently `6/40`: `IN_MAP`, `PAUSE`,
`BATTLE_STATUS_S`, `GET_ITEMS_1`, `EXP_INFO_S`, and `GET_MISSION`. Blocker
review and fleet stats remain incomplete, so production replay and the G18
runner stop remain fail-closed. See
`docs/g23-alas-controlled-combat-acquisition-validation-report.md`.

G24 adds only observer inputs and qualification tooling; it does not change the
canonical ALAS patch or move the production stop. The bounded replay can place
an optional automation-confirm phase before preparation, so original
`handle_combat_automation_confirm()` owns the exact `知道了` action. The union
query surface is now 41 resources.

`AUTOMATION_ON` is an exact typed Toggle state (`checked=true`), while
`AUTOMATION_CONFIRM` and `BATTLE_PREPARATION` remain exact top-raycast Button
actions. Three reviewed receipts raise checked-in coverage to `10/41`.
Adjacent same-PID read-only traces can be identity-checked and merged by the
fixture compiler, which produced a seven-frame J3 evidence fixture. Blocker
review and fleet stats are still incomplete; `AUTOMATION_OFF`, automation
switching, `MAP_ENEMY_SEARCHING`, and the remaining defensive resources remain
unqualified. Therefore `production_ready=false` and the G18 runner stop is
unchanged. See
`docs/g24-alas-combat-preparation-observer-validation-report.md`.

G25 closes automation switching, radar searching, and ordered fleet statistics
without moving the G18 production stop. G26 then corrects the readiness model:
the canonical all-false replay still asks 41 names, while its pinned defensive
allowlist contains 52 possible queries and their original handlers can select
37 distinct click targets. Manifest v2 stores observations and actions
separately and adds an independent branch-review gate.

A reversible live retreat dialog promotes generic `POPUP_CANCEL`, the
true-branch-only `POPUP_CONFIRM`, and both exact top-raycast targets. The
headless boundary accepts a contextual target only when it is one of the
targets the original query may drive; ALAS still chooses confirm versus cancel.
Current coverage is canonical `13/41`, defensive `14/52`, actions `9/37`, with
branch and blocker review incomplete and `production_ready=false`. See
`docs/g26-alas-defensive-input-surface-validation-report.md`.

G27 upgrades the manifest/review/receipt schemas to v3. An action target now
contains named, evidence-bound variants; the observer accepts a target only
when exactly one complete variant is visible. This is required for
`MAP_PREPARATION_CANCEL`, whose stage-information and fleet-selection pages
have different Unity back buttons even though original ALAS uses the same
target name. The action commit binds and rechecks the selected variant; the
adapter still does not decide which ALAS branch should run.

The exact defensive surface is now 54 queries and 38 actions after adding the
source-reachable `EXERCISE_CHECK` and `STORY_LETTERS_ONLY` paths. Ambush,
retirement, and story roots are reported separately and their blocker reviews
remain open. Repeated historical frames qualify campaign, map-preparation,
fleet-preparation, and battle-preparation-under-overlay inputs. Current coverage
is canonical `16/41`, defensive `18/54`, actions `12/38`, and blockers `1/4`;
fleet stats are qualified, but `production_ready=false` and G18 remains the
production stop. See
`docs/g27-alas-action-variant-and-nested-branch-validation-report.md`.

G28 adds a separate Device-free defensive-branch replay. It instantiates the
pinned real `Campaign`, copies it per scenario, and invokes the original ALAS
methods for alternate result/experience grades, guild and mission popups,
retirement, story, and ambush evasion. The virtual boundary rejects unknown
queries, extra or reordered actions, unowned targets, unexpected Device access,
and changed source method owners. The checked record binds the ALAS commit and
the four participating source files:

```powershell
python scripts/python/verify_alas_combat_defensive_branch_replay.py `
  --alas-root H:\program\AzurLaneAutoScript-patchcheck
```

All 16 scenarios pass with source restoration and zero input. This record does
not contain Unity selectors and explicitly reports
`live_mapping_promoted=false`; manifest coverage stays canonical `16/41`,
defensive `18/54`, actions `12/38`, and blockers `1/4`. See
`docs/g28-alas-defensive-branch-replay-validation-report.md`.

G29 adds a dedicated read-only acquisition boundary for the contextual guild
and mission dialog pairs. It requires three adjacent coherent frames with both
controls simultaneously top-raycast actionable, exact stable paths/names, and
stable geometry. A success writes only a G27 review draft; it never edits the
manifest or performs input:

```powershell
python scripts/python/watch_alas_combat_rare_surface.py `
  --serial 127.0.0.1:5581 `
  --profile guild-popup `
  --trace-output artifacts/g29-guild.trace.json `
  --evidence-output artifacts/g29-guild.evidence.json

python scripts/python/analyze_alas_combat_rare_surface.py `
  --trace artifacts/g29-guild.trace.json `
  --profile mission-popup `
  --output artifacts/g29-mission.evidence.json
```

The first restored-game run saw neither dialog in 25 complete map samples, so
both rare profiles and all four resource/action pairs remain unqualified. See
`docs/g29-alas-rare-surface-acquisition-validation-report.md`.

G30 adds six passive result profiles to the same watcher:

```powershell
python scripts/python/watch_alas_combat_rare_surface.py `
  --serial 127.0.0.1:5581 `
  --profile battle-status-a `
  --trace-output artifacts/g30-result.trace.json `
  --evidence-output artifacts/g30-battle-status-a.evidence.json
```

Available profile names are `battle-status-a` through `battle-status-d` and
`exp-info-a` / `exp-info-b`. Each one verifies the qualified S mapping has not
changed, then requires three repeated exact grade pages and a stable
top-raycast action Button. The current map trace is negative for all six, so
none is promoted. See
`docs/g30-alas-passive-result-surface-validation-report.md`.

G31 removes profile prediction during acquisition. `all` captures one raw
trace and checks all two dialog plus six passive-result profiles:

```powershell
python scripts/python/watch_alas_combat_rare_surface.py `
  --serial 127.0.0.1:5581 `
  --profile all `
  --trace-output artifacts/g31-all.trace.json `
  --evidence-output artifacts/g31-all.evidence.json
```

Exactly one completed child profile exposes one review draft. Multiple matches
are ambiguous and expose none. The prefilter skips only repeated analysis, not
raw samples, and final verification always reruns all eight profiles. See
`docs/g31-alas-combat-surface-multiplex-validation-report.md`.

Commission start has a separate integer budget and remains closed by default:

```powershell
$env:ALAS_SEMANTIC_COMMISSION_START_BUDGET = '1'
```

Each commission invocation receives the configured budget and decrements it
only for an exact start input. The selected row/detail signature, assigned ship
count, zero oil cost, and typed transition to `tag_ongoing` are required. The
live qualified value is `1`; larger budgets are parsing-compatible but are not
live-qualified. Once that single start is proven and its budget is exhausted,
the patch returns through the reviewed detail back target and skips ALAS's
otherwise redundant tab reset.

ALAS also retains ownership of its original multipage commission scan. Only
the exact typed commission scrollbar handle has a gesture adapter: it requires
the reviewed track/handle paths, complete Image state, handle top-raycast,
foreground continuity, newer generation, directional position movement, and a
stable actionable-row viewport change before another page is scanned.
Returning to the top instead requires the exact top position, using at most six
individually proven steps. Countdown and status changes cannot prove a new
page. The exact absence of both track and handle is a single-page state;
partial pairs fail closed. Typed rows use `(daily|urgent, row_index)` as their
merge identity, so overlapping viewports do not duplicate a ticking running
row. No generic ALAS swipe or drag is enabled.

Commission reward receipt uses its own integer budget and remains closed by
default:

```powershell
$env:ALAS_SEMANTIC_COMMISSION_REWARD_BUDGET = '1'
```

The finish input is admitted only when the exact typed commission counter is
`1`, and that counter is re-read immediately before input. One budget unit is
consumed on the exact finish click. ALAS retains ownership of its existing
reward-popup loop; the adapter records only reviewed popup close targets, then
returns to the reward dashboard and requires the finished counter to become
`0`. The removed boolean `ALAS_SEMANTIC_ALLOW_COMMISSION_REWARDS` is rejected so
it cannot accidentally authorize an unbounded claim loop. Tactical reward
handling is separately scoped by `ALAS_SEMANTIC_ALLOW_TACTICAL_REWARDS=1`.

The following newer mutations are also default-closed integer budgets. Each
unit admits one exact mutation, not an entire task invocation. These minimal
examples admit one unit each:

```powershell
$env:ALAS_SEMANTIC_TACTICAL_ASSIGN_BUDGET = '1'
$env:ALAS_SEMANTIC_RESEARCH_REWARD_BUDGET = '1'
$env:ALAS_SEMANTIC_RESEARCH_START_BUDGET = '1'
$env:ALAS_SEMANTIC_DORM_COLLECT_BUDGET = '1'
$env:ALAS_SEMANTIC_DORM_FEED_BUDGET = '1'
$env:ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET = '1'
$env:ALAS_SEMANTIC_BUILD_SUBMIT_BUDGET = '1'
$env:ALAS_SEMANTIC_CAMPAIGN_STAGE_ENTRY_BUDGET = '1'
$env:ALAS_SEMANTIC_CAMPAIGN_FLEET_MUTATION_BUDGET = '3'
```

Tactical assignment reuses ALAS's original ship, skill, book-filter, and
course-start state machine. The budget is consumed only by the exact final
course confirmation. Research keeps ALAS's project filter, queue/reward loops,
and scheduler; visual card positions are dynamically revalidated and the
start budget is consumed only when the exact resource prompt matches the
selected project. Member `0402-research-six-field-runtime.patch` additionally
validates all six public Research selector/delay values at their original
runtime boundaries. Read-only retries may wait for a coherent five-card or
delegated queue-add view, but the final snapshot must still satisfy every
exact identity check and no retry injects input. Dorm keeps ALAS's food filter and count choice, but clicks
the exact food-card Image rather than the adjacent purchase `+`, and proves
inventory `-1` plus food `+value` per budget unit. Construction admits only one
order and cross-checks typed cube/coin costs before the final confirmation.
ALAS's original side and bottom `Navbar` objects consume exact Toggle state;
the queue-empty input additionally requires the selected queue tab, capacity
`2`, and either the exact two-entry empty layout or exact three-entry nonempty
layout. A pre-existing nonempty queue is refused before the bounded submit
instead of being accelerated or collected. The ALAS `GACHA_PREP` warning alias
and `GACHA_ORDER` final-confirm alias are disjoint and reject each other's
dialog.

Tactical assignment, a single research start/reward chain, corrected dorm
food-card input, and final one-order construction submit have live passes.
Dorm quick collect also has a live exact-click pass. The dorm proof observed
inventory `17783 -> 17782` and food `0 -> 1000`; the construction proof opened
the heavy pool with `3662` cubes and `84908` coins, cross-checked a `2` cube +
`1500` coin cost, submitted one order, and observed the queue countdown. The
research invocation admitted six reward units (five queued completions and one
finished card) followed by one exact `G-412` start. Qualified maxima are
therefore tactical assignment `1`, research reward `6`, research start `1`,
dorm collect `1`, dorm feed `1`, and construction submit `1`; larger values
remain unqualified. Campaign stage entry is separately qualified only at `1`
for the exact reversible `12-4 -> map preparation -> fleet preparation ->
cancel` pre-sortie flow. Fleet preparation has a second independent budget
that defaults to zero. Before its first fleet input, the adapter simulates
ALAS's exact normal-mode branch order and requires budget for the complete
ordered mutation plan. The qualified request `(1, 2, 0)` from live
`(1, 2, 1)` consumed exactly three units: clear fleet 2, clear submarine 1,
then select fleet option 2. ALAS's original `FleetPreparation` and
`FleetOperator` loops remained the owners, and its cancel loop restored the
original selection. Hard 11-4 is separately qualified both for the exact
fleet-1-mob/fleet-2-boss manual-map clear profile and, once exact progress is
greater than 95%, the official map-auto profile `fleet1=all/fleet2=standby`.
The restored duty tab is read from fresh immutable frames and its selected
postcondition must settle before its rows are trusted. The live official-auto
receipt proves passive map/combat ownership and the exact total-reward exit;
other Hard stages and HardFleet=2 stay closed. One separately budgeted
normal-mode sortie is qualified, and the
resulting map is consumed only through the read-only model described above;
formation-layout, map movement, and battle input remain unauthorized. Complete
patched commands return success for Tactical, Research, Dorm, and the bounded
campaign slice. A
full Gacha attempt submitted one exact Light order but returned
false after exposing the now-fixed warning/order phase alias; its corrected
full replay remains gated by the resulting natural nonempty queue.

Ordinary reward-shop mutation uses one shared `shop.purchase` unit per exact
single-item purchase or GuildShop refresh. Before dispatch, the adapter requires
the selected tab, card index, canonical item, currency, price, available stock,
exact balance, and quantity-one dialog to agree. After dispatch it requires the
balance decrement and, when exposed, the stock decrement; a reward overlay is
closed once before re-reading. GuildShop refresh additionally requires the exact
50-GuildCoins prompt, changed inventory, and refresh availability to become
false. The live qualification purchased one MedalShop2 `DR` (`3626 -> 3606`,
`4/5 -> 3/5`) and refreshed GuildShop once (`110600 -> 110550`). The current
GeneralShop positive probe failed closed before click when the exact balance was
temporarily ambiguous, so General refresh, gem purchases, and custom-item
consumption remain unqualified.

Daily execution is separately bounded by
`ALAS_SEMANTIC_DAILY_EXECUTE_BUDGET`. The adapter identifies the centered
challenge by its reviewed title sprite, selects an exact stage row and fleet
label, and spends one grant only at the pre-combat start button. The live
validation runner configures Tactical Training second/fleet 2 and Fierce
Assault first/fleet 1 with `UseDailySkip=false`, leaves combat to the game's official auto mode, and
requires both typed result stacks to return to the Daily page. Its receipt is
`daily-tactical2-fleet2-fierce1-fleet1-live-validation-receipt.json`.
The acceptance runner caps the observer-reported repeat count to one per type;
production does not apply this cap, and separate live recovery runs exercised
all three Tactical Training repeats through the same loop.
The expanded-stage observer distinguishes normal, one-time quick, and
bulk-quick actions. The original `UseDailySkip=true` branch maps to a bounded
bulk-quick mutation, but that state-changing branch remains live-unqualified.

RaidDaily now has a task-local typed remaining-count port for the pinned
`raid_20260212` BossRush surface. It accepts only one reviewed Raid root and a
unique coherent counter for the requested `easy`/`normal`/`hard`/`ex` node;
the original ALAS loop remains the owner. Member
`0450-raid-daily-remain-port.patch` preserves the pixel path outside semantic
mode and deliberately bypasses the unsupported optional Raid reward-dot probe
in semantic mode. The current 9.7.10 client did not expose a live Raid surface,
so entry, combat, return, and reward actions are not promoted by this change.

Freebies now has typed task-local ports for the ordinary BattlePass claim,
DataKey full-capacity prompt, Shop home recovery, and the unique zero-price
weekly-pack card. Live evidence includes one ordinary BattlePass claim with no
paid-control input, a safe cancel of the `300/300` DataKey warning, and an
actual forced full-capacity DataKey confirmation. The latter produced the exact
claim/confirm/award-close sequence; an independent original-task rerun proved
`state_after`, `300/300`, and zero repeated mutations. A fresh combined run also
completed with BattlePass empty, DataKey already collected, oil `4477`, and no
free pack or purchase action. The irreversible daily transition prevented one
uninterrupted evidence receipt, and a natural free-pack confirmation remains
unqualified, so the panel stays partial.

To stage this against a compatible ALAS checkout:

```powershell
$env:PYTHONPATH = 'python'
python scripts/python/build_alas_patch_series.py --check integration/alas/0001-semantic-oracle-hooks.patch
git apply --check H:\program\AzurLaneAutoScript-Headless\integration\alas\0001-semantic-oracle-hooks.patch
git apply H:\program\AzurLaneAutoScript-Headless\integration\alas\0001-semantic-oracle-hooks.patch
$env:PYTHONPATH = 'H:\program\AzurLaneAutoScript-Headless\python'
$env:ALAS_SEMANTIC_MODE = '1'
$env:ALAS_SEMANTIC_DRIVER_REVISION = (Get-Content H:\program\AzurLaneAutoScript-Headless\ANGLE_REVISION -Raw).Trim()
```

The `0001-semantic-oracle-hooks.patch` path above is a checked-in compatibility
output, not an editable source. Edit the ordered `series/*.patch` members and
their manifest, regenerate the combined file, and require `--check` before
validation or release use.

Do not enable unattended ALAS operation yet. The ALAS-owned reward flow has a
fresh live zero-claim double run. Commission has two separately bounded live
zero-oil start proofs plus a later one-hour start used to create a natural
completion. The first bounded reward remains recovery-qualified after an old
64-record observer-capacity failure. The later event cleanly produced an
in-context `CommissionRewardProof` from exact counter `1 -> 0`, completed the
reviewed popup chain, and passed a full dual-budget-zero replay. Reward budget
`1` is therefore live-qualified; larger budgets are not. The five-row daily
list also passed exact-handle multipage scanning and stable row-index merging.
Nonzero-oil rows, cancellation, repeated unattended starts, and multi-order
construction are not live-qualified. Numeric-row claiming, campaign hard-mode
fleet restrictions, formation-layout changes, original-ALAS post-swipe view
update and grid recheck, fleet movement, and battle input,
Lua/game-state access, other reward popups,
gestures outside the exact commission handle, and full unattended task flows
remain fail-closed.

The I01 G36 one-click artifact is deliberately an inert generator input, not
a checked-in live/default policy. It binds the accepted H05 bundle and exact
E3 target identity, and can emit only one 30-second
`campaign.grid_click` qualification envelope with `qualification-stop` and
`production_enabled=false`. See
`docs/g36-one-click-qualification-policy.md`; live mutation remains
disconnected until I02 adds independent dual arming.

I02 adds `scripts/python/qualify_g36_controlled_input.py`. It is plan-only by
default and requires both `--execute` and `--allow-semantic-input` plus a new
evidence directory before the I03 operational gate can be reached. Either
switch alone and any pre-existing output directory fail before device access.


2026-10-27 current batch: [TCP read recovery](tcp-read-recovery-20261026/result.json) is applied, focused 56 passed plus a controlled live zero-input recovery with same game PID. [Old level warning](old-level-warning-20261026/result.json) is root applied, focused 69 passed/1 skipped; its level-warning live branch remains unverified. These and the passive statistics change postdate R12. One R13 offline full batch is pending; no support promotion or uninterrupted soak claim. Original r4 ended without terminal receipt across a host reboot; exact exit cause/time are unknown. All changes remain local.


2026-10-27 [current three-SDK batch full regression](current-batch-full-regression-20261027/result.json): 8527 passed, 254 skipped, 138 warnings, exit0; 2963 repository and 5 actual native files unchanged at end. This supersedes the pending full-batch status above. Pytest1051.66s, execution/end verification1066.407s exclude initial snapshot preparation. Host pytest-current cleanup PermissionError is retained; global paths/permissions unchanged. Live branch repeats and continuous-soak claims remain separate; no support promotion. Only post-run reports/documentation are updated afterward.


Member `1566-storage-native-observation-ports.patch` replaces only native
Storage stability sampling and equipment ItemGrid observation. The original
wait timers, screenshot loop, whole-stack counting and confirmation decisions
remain in ALAS. Native source and patch-tree checks passed; a separate original
common-filter/restore/Main unit completed in 20.581 seconds with zero resource
delta. Slot selection and final equipment disassembly remain unavailable. See
[the scoped record](native-storage-seams-20261027/result.json). This is not a
complete Research, warehouse-recovery or unattended-stability qualification.
