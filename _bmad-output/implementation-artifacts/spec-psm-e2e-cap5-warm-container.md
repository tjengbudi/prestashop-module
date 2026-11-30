---
title: 'psm-validate E2E: warm fix-loop keeper container — keeper, lease/attach, per-iteration reset, idle TTL (CAP-5)'
type: 'feature'
created: '2026-11-29'
status: 'done'
baseline_commit: '9867e85'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/SPEC.md'
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/cell-contract.md'
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/tier-matrix.md'
  - '{project-root}/_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Every fix-loop iteration on the focus cell cold-boots PS+DB (`pull`, `bring-up`, `wait-healthy` ≤180 s), even though the plan already emits `e2e_warm: true` once the focus cell has a recorded failure. The docs still say "`e2e_warm` ignored until CAP-5".

**Approach:** This is the last slice of `SPEC-psm-e2e-tiered-gate` (CAP-5). `cell-contract.md` > Warm container (CAP-5) is authoritative for every rule named here:
- Chain, Owner, Attach, Idle TTL, Pre-iteration check, Reset per iteration and Teardown.
- Phase timings, for `baseline`, the warm `boot_id` and `keeper_boot`.
- Evidence record, for the reasons `keeper-start`, `warm-reset` and `stopped`.
- Config keys > `psm_e2e_warm_ttl`.

The plan (`e2e_warm`, `WARM_BLOCK_REASONS`, `warm-only`, `diverges`) and the aggregate (`keeper_boot` in `e2e_phase_durations`) already exist and are not changed. This spec only fixes the slice boundary and the interim decisions.

## Boundaries & Constraints

**Always:**
- **Child `ps-e2e-run.py` gains `--keep-warm`, `--use-warm <warm-id>`, `--warm-owner <token>` and `--warm-ttl <minutes>`.** Input errors exit 2:
  - `--keep-warm` without exactly one version, `--job-id`, `--warm-owner`, `-o`, or a `--warm-ttl` integer ≥ 1.
  - `--keep-warm` together with `--engines`, `--scenarios`, `--progress-append` or `--sequential-browsers`.
  - `--use-warm` without exactly one version and exactly one engine.
  - `--use-warm` together with `--keep-warm`, `--sequential-browsers` or `--slot-cost`.
  - A `--use-warm` value that fails `fl.JOB_RE`.
  - `--warm-owner` or `--warm-ttl` without `--keep-warm`, or a `--warm-owner` that is not a session token (`[a-z0-9]{16}`).
- **Keeper (`--keep-warm`).**
  - It registers under its own warm Job ID and runs `pull`, `bring-up` (stamping `--slot-cost` verbatim, 1 when absent) and `wait-healthy`.
  - It then runs `baseline`: CAP-7's `snapshot_db_sh` unchanged (Tasks).
  - It creates `lease`, writes `session.json` (fields: Design Notes) and holds the container in the never-SLOW wait phase `idle` through `fl.wait_phase`, with the remaining TTL as its `ALIVE` detail.
  - Every keeper exit once `session.json` exists (SIGTERM, TTL expiry per Design Notes > Lease and idle clock, or any exception in the idle hold) goes through one `finally`: delete `<WARM_DIR>/<warm-id>/`, then tear down; `-o` is never written there. Once that path starts, further SIGTERMs are ignored (`SIG_IGN`, like `_worker_on_sigterm`). Whether `session.json` exists is read from disk once when the `finally` starts (before anything is deleted), never from an in-memory flag. Before that, the keeper never deletes the directory (Design Notes > Warm directory).
  - It writes its `-o` result (`errors`, `boot_phases`) only on an exit where `session.json` does not exist.
  - It drives no browser and needs no Playwright: its branch runs before the `playwright_available()` check.
- **Iteration (`--use-warm`).**
  - The warm flags are set only by ps-run-layer: the child trusts its `--use-warm`, and ps-run-layer's lookup and pre-iteration check under the lease are the only identity guard.
  - It reads `session.json` (missing, unparseable or without `session`/`boot_id`: the vanished-container case below, with `boot_id` null) and runs, in order: `reset-db`, `reset-files`, `reset-opcache`, `install`, `wait-http`, `warmup-bo`, then the one engine.
  - It never runs `pull`, `bring-up`, `wait-healthy` or `teardown`, even when stopped.
  - `reset-files` runs without its trailing module copy, because `install` copies the module (otherwise `cp -r` would nest `modules/<mod>/ps-module-src`).
  - Cells get `boot: warm` and `boot_id: <keeper boot_id>#<RUN_ID>`, where RUN_ID is the iteration's own `--run-id` (Design Notes > Runner chain). `boot_phases` holds only the iteration's phases.
  - A failed `reset-db`, `reset-files` or `reset-opcache` gives `inconclusive` with reason `warm-reset`, the failing sub-phase in the cell's `errors`. Like a `stopped` record (below), a `warm-reset` cell has `findings`, `inconclusive`, `parallel_only` and `scenario_set` null (every other field is set as usual, `boot`, `boot_id`, `keeper_boot` and the timing fields included), so the CAP-4 failed-only seed (`latest_full` in ps-plan-layers.py) still comes from the previous valid full record. `install`, `wait-http` and `warmup-bo` run through the cold path's code and outcomes (`_run_one_version_inner`, not `reset_routine`'s tail: `warmup-bo` never fails, a responded non-200 continues), so their failures follow the cold state rules (`install`, `errors`), and ps-run-layer keeps the keeper.
  - After any failed step, and once after the engine, the child checks whether the PS container is gone. It counts as gone when `<WARM_DIR>/<warm-id>/session.json` is already missing at check time, or when `fl._health_status` of the PS container gives `gone` and `fl.docker_available()` is true (a `gone` while the daemon is unreachable does not count). Every cell then gets `inconclusive` with reason `stopped`, which overrides `warm-reset`, the cold reasons and any findings (they may come from the vanishing container). Such a cell record has `findings`, `inconclusive`, `parallel_only` and `scenario_set` null, as a `not-run` record does, so it is never the cell's latest full-scenario record and a later CAP-4 failed-only rerun is still seeded from the previous full record (cell-contract.md > Failed-only rerun). The `incomplete-record` rule does not touch it, since that rule reads only `pass`/`fail` records and this one is `inconclusive`.
  - Both reasons join `CHILD_SET_REASONS` in the child and in ps-run-layer. `warm-reset` also joins ps-run-layer's `CELL_ERROR_REASONS`, so the cell's `errors` reach the record.
- **`ps-run-layer.py --warm`.**
  - It is valid for layer `e2e` only, with exactly one cell, and never with `--merge-only`.
  - It follows the cell-contract.md chain: lookup by (module realpath, V, `--session`), start or keeper-wait, attach under a non-blocking lease, pre-iteration check, then the child with `--use-warm` (Design Notes > Lookup and liveness, Runner chain).
  - Cold-boot fallbacks are admitted like any cold cell.
  - It writes both its own Job ID and the warm Job ID in one `log` line (stderr, the only place `log` writes). Stdout carries only the output JSON line. `keeper-wait` is a `fl.wait_phase` on the version progress log whose ALIVE detail names `<reports>/<warm-id>.progress.log`.
  - `keeper_boot` and the `keeper-start` record: Design Notes > Records.
  - `psm_e2e_warm_ttl` is read in `read_e2e_config` like `psm_e2e_slots` (empty or absent = `DEFAULT_E2E_WARM_TTL` = 60) and validated on every `--layer e2e` run except `--merge-only`, warm or not: anything other than an integer ≥ 1 exits 2 and no keeper starts.
- **Teardown:** in `_SlotRun.loop`, right after `_cleanup()` inside the first `wait-slots` (ALIVE detail `stopping keepers`) and before the first slot count, so the run is registered and its version logs are reset (never in `--merge-only` or a skipped run), every `--layer e2e` run without `--warm` stops this owner's keepers for the module, live or still starting (Design Notes > Lookup and liveness), one after another (Design Notes > Keeper stop). A `--warm` run stops the ones for other versions. Layer 2 and 5 runs never stop a keeper.
- **Shared state:** `fl.WARM_DIR = <tmp>/psm-warm`, next to `JOB_REGISTRY` and `LOCK_DIR`, so tests can redirect all three. Its trust checks: Design Notes > Warm directory.
- **`--list-jobs`** adds job-level `owner` and `module` (the realpath, unlike the process-level `module` name) to every job that has a `<WARM_DIR>/<job>/` directory, read from `session.json`, else `starting` (null when neither parses). It only reads, never deletes. The docs filter on these job-level fields.
- **Reserved passthrough:** `RESERVED_PASSTHROUGH` gains `--keep-warm`, `--use-warm`, `--warm-owner`, `--warm-ttl` and `--engine-worker` where missing. The non-e2e reject tuple and the e2e `--merge-only` `given` list gain `--warm`.
- **`stopped` records:** this slice produces `stopped` only for its two cases: a run stopped during keeper-wait (keeper stopped, cell `stopped`) and the vanished-container iteration. The general producer stays deferred.

**Ask First:** changing a cell-contract.md rule instead of deferring it; any change to plan or aggregate logic; producing `stopped` records beyond the two CAP-5 cases.

**Never:**
- Warm evidence that is gate-grade (cold full only).
- A keeper killed by name, prefix or `prune`.
- A warm container in a headless run.
- Visual review of warm runs.
- The SPEC success-signal timing report (already deferred).
- Making `--cleanup-orphans` aware of keepers. It already leaves a container alone while its owner PID is alive.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Start | `--warm`, no keeper for (module, V, owner) | admitted at cost 1 → keeper spawned (`start_new_session`); `keeper-wait` until `session.json` appears; iteration runs; record `boot: warm`, `keeper_boot` set, `phase_durations.keeper-wait` | `no-slots` as for a cold cell |
| Reuse | live keeper with `session.json` | no admission, no keeper-wait; the iteration's version log has no `bring-up`/`wait-healthy`; `keeper_boot` null | — |
| Keeper start fails | keeper exits before `session.json`, except the Keeper stopped by another row and a keeper exit 2 (Design Notes > Records) | `inconclusive` `keeper-start`, `errors`/`boot_phases` from `-o`; `-o` deleted | exit 1 |
| Keeper stopped by another | the spawned keeper exits with an rc in `STOPPED_CODES` (143/-15) before `session.json` while this ps-run-layer is not being stopped (operator `--stop-job <warm-id>`, another run's Teardown of the same owner) | no `keeper-start` record (warm stays allowed for later runs); `-o` and the warm directory deleted; log `keeper-stopped`; cold-boot fallback | — |
| Starting keeper found | `starting` exists, keeper live (Design Notes > Lookup and liveness), no `session.json` | waits in `keeper-wait`; never starts a second keeper. If that keeper exits without `session.json`: cold-boot fallback, log `keeper-gone` (only the spawning run writes `keeper-start`) | — |
| Untrusted warm dir | `WARM_DIR` is a symlink, owned by another uid, or has group/other mode bits (Design Notes > Warm directory) | cold-boot fallback, log `warm-dir-untrusted`; no keeper started, no attach, no `keeper-start` record (warm stays allowed later) | — |
| Lease held | lease flock busy | cold-boot fallback, reason logged | — |
| Keeper gone | `lease` open fails with ENOENT, or `session.json` absent after the flock | cold-boot fallback, log `keeper-gone` | — |
| Keeper dead | the keeper found live at lookup is not live at the pre-iteration check, under the lease (Design Notes > Lookup and liveness) | session dir deleted, container left to `--cleanup-orphans`, cold boot, log `keeper-dead` | — |
| Mismatch | tag / requested orchestrator / requested PS_DOMAIN / DB image / admin path / module / version / module inode (`module_inode` ≠ current `[st_dev, st_ino]`: the module directory was replaced, so the bind mount still shows the old tree) differ, a compared `session.json` key is missing or of the wrong type, or container not healthy | `fl.stop_job(warm-id)`, cold boot, reason logged (except when the run itself is stopped: Keeper stop) | — |
| Reset fails | e.g. `reset-opcache` finds no php-fpm master or apachectl | `inconclusive` `warm-reset`, sub-phase in `errors`; ps-run-layer stops the keeper (except when the run itself is stopped: Keeper stop) | exit 1 |
| Stopped in keeper-wait | SIGTERM to the run during `keeper-wait` | cell `stopped` record appended first (Design Notes > Records), then the keeper stop (Design Notes > Keeper stop); the executor task attaches nothing after the stop (Design Notes > Runner chain) | exit 143 |
| Iteration lost | iteration child reaped without a parseable result (crash, rc in `STOPPED_CODES`, rc None) | the existing `crash` / no-record rule; ps-run-layer stops the keeper before releasing the lease (the container may be half-reset) (except when the run itself is stopped: Keeper stop) | as today |
| Keeper stopped mid-iteration | `--stop-job <warm-id>` during the iteration | iteration cells `inconclusive` `stopped`; the iteration does no teardown | exit 1 |
| Idle TTL | TTL elapsed since `max(session.json write, lease mtime)` | keeper takes the lease (busy → keeps waiting), deletes the session dir, tears down, exits | — |
| Other owner | live keeper of another `--session` | ignored (never attached, reset or stopped); this owner starts its own | — |
| Non-warm run | any `--layer e2e` without `--warm` | this owner's keepers for the module are stopped inside the first `wait-slots`, before the first slot count (Teardown) | — |
| Bad input | `--warm` with 2 cells or 0 cells, another layer, `--merge-only`; `-- --use-warm x`; `psm_e2e_warm_ttl=0`; child flag errors above | — | exit 2 |

</frozen-after-approval>

## Code Map

> Line numbers (`l.NNN`) are as of when this spec was written, before implementation, and drift with later changes; locate code by the function or constant name.

- `.claude/skills/psm-validate/scripts/ps-e2e-run.py`:
  - `main`: factor the parser into `build_parser()`, add the warm flags, add the keeper and iteration branches.
  - `run_one_version` / `_run_one_version_inner` (l.2047/2085): `boot` and `boot_id` are hardcoded at l.2112–2119. Split `_run_one_version_inner` after `wait-healthy` into a boot half (orchestrator `auto`, image gate with `--allow-image-pull`, port pick and retry, `wait-healthy`, `boot_log`) and a post-boot half (`install` through the drive and rollup). Cold calls both inside its existing `try`/`finally: _teardown` (byte-identical); the keeper reuses the boot half; the iteration runs its resets and the post-boot half under one timing sink like `run_one_version`'s, with no teardown.
  - CAP-7 helpers (l.1640–1811): `snapshot_db_sh`, `RESET_FILES_SH`, `reset_routine`, `container_step`.
  - `install_module`, `CHILD_SET_REASONS` (l.205).
- `.claude/skills/psm-validate/scripts/ps-flashlight-run.py`:
  - `WAIT_PHASES` (l.300) gains `idle`.
  - `WARM_DIR`; `list_jobs` (l.787); reuse `stop_job` (l.807), `_registry_entries` (l.709) and `entry_state` (l.735).
  - `wait_phase` (l.386), `_health_status` (l.888), `_teardown` (l.1209).
- `.claude/skills/psm-validate/scripts/ps-run-layer.py`:
  - `main` flag gates (l.1684–1721), `_e2e_input` (l.917; the single-cell rule at l.955), `read_e2e_config` (l.723).
  - `run_e2e` (l.1469).
  - `_SlotRun` (l.1031): `loop` (Teardown hook after `_cleanup()`), `_admit_cost`, `_pass`, `_on_reaped`, `finish`.
  - `build_record` (l.833; `keeper_boot=None` at l.864), `CHILD_SET_REASONS` and `CELL_ERROR_REASONS` (l.656–657), `RESERVED_PASSTHROUGH` (l.167), `DEFAULT_E2E_SLOTS` (l.180).
- `.claude/skills/psm-setup/scripts/resolve-psm-config.py`: add `psm_e2e_warm_ttl: "60"` to `PSM_DEFAULTS`.
- Docs: `SKILL.md`, `references/run-phases.md`, `references/headless.md`, `references/e2e-quickstart.md`, `docs/psm/README.md`.

## Tasks & Acceptance

**Execution:**
- [x] `ps-flashlight-run.py`: add `WARM_DIR`, add `idle` to the wait phases, and add `owner`/`module` to warm `list_jobs` entries. These are shared primitives that the keeper, the runner and the tests redirect.
- [x] `ps-e2e-run.py`:
  - Add `build_parser()` and the warm flags with their input errors. `psm_e2e_warm_ttl` stays out of `CONFIG_KEY_TO_DEST` (like `--engines`): the keeper gets it only as ps-run-layer's explicit `--warm-ttl`, so a cold child or iteration whose `--config` holds the key never exits 2.
  - Add a `warm_requested(argv)` function (Design Notes > Runner chain) returning `{orchestrator, ps_domain, db_image, admin_path}` as requested, i.e. before `auto` resolves or the port floats. The keeper and ps-run-layer both use it.
  - Add keeper mode (boot, `baseline`, `session.json`, the `idle` hold with TTL and lease, teardown on SIGTERM/TTL, `-o` on early exit).
  - Add iteration mode (attach from `session.json`, reset without the module copy, install, warm cell fields, `warm-reset`/`stopped`).
  - Reuse `snapshot_db_sh`, `SNAPSHOT_SQL` and `SNAPSHOT_FILES` as they are for `baseline`. `container_step` derives its sentinel from the phase name (`PSM_<PHASE>_OK`), so it gains a `sentinel=` kwarg (default: derived as today) and `baseline` passes `PSM_SNAPSHOT_DB_OK`. The only builder change: a new `reset_files_sh(copy_module=True)` builds that script, `RESET_FILES_SH = reset_files_sh()` stays the byte-identical constant CAP-7 and its tests use, and the iteration uses `reset_files_sh(copy_module=False)` (same sentinel). CAP-7 behaviour stays byte-identical.
- [x] `ps-run-layer.py`:
  - Add `--warm`, the lookup/start/keeper-wait/attach/pre-check chain inside `_SlotRun` (Design Notes > Runner chain), the keeper stop on non-warm runs and other versions, the `keeper-start` and `stopped` records, and `keeper_boot`.
  - Read `psm_e2e_warm_ttl` in `read_e2e_config` and add `DEFAULT_E2E_WARM_TTL = 60`, with a drift test against `PSM_DEFAULTS` next to the `DEFAULT_E2E_SLOTS` one.
  - Update reserved flags, `CHILD_SET_REASONS`, `CELL_ERROR_REASONS` and the docstring.
- [x] `resolve-psm-config.py`: add the `psm_e2e_warm_ttl` default (no install prompt).
- [x] Tests:
  - `tests/test-ps-e2e-run.py`, `tests/test-ps-run-layer.py`, `tests/test-ps-flashlight-run.py`: cover every matrix row. Keeper and iteration tests use `_infra` with recording stubs for `_bring_up_compose`, `_teardown` and `_exec_stub`. Runner tests patch keeper `Popen`, `fl.stop_job`, and the `WARM_DIR`/`JOB_REGISTRY`/`LOCK_DIR` redirection in `_run_full`.
  - Also in `test-ps-run-layer.py`: the keeper argv carries `--warm-ttl 60` by default and the config value when set; a `WARM_DIR` owned by another uid, a symlink, or with a loose mode gives a cold fallback with no keeper `Popen` and no `docker exec`; a failed-only seed survives a later `warm-reset` record (it still comes from the previous full record).
  - `test-resolve-psm-config.py`: assert `psm_e2e_warm_ttl == "60"` next to the `psm_e2e_slots` default check.
  - New `tests/live/test-cap5-live.py`, using the skip logic and `PSM_LIVE_VERSIONS` as `test-cap7-live.py` does: on a plain temp copy of `modules/bankwire`, as `test-cap7-live.py` does (every run and the keeper use that path), it runs a cold run, warm iteration N, then warm iteration N+1. The pre-N+1 source changes are made in place in that copy (`unlink`, rewrite of the existing file), never by re-copying the directory, which the keeper's bind mount would not see. The warm iterations use `chromium`; the test finds the warm-id to stop with `--list-jobs`, filtered by its owner token and module.
  - Existing assertions stay unmodified.
- [x] Docs: the CAP-5 items of cell-contract.md > Docs to update at implementation, plus:
  - `SKILL.md` Lapis 4 and `run-phases.md` drop "`e2e_warm` diabaikan sampai CAP-5" whole: runs are cold except an interactive `focus` step with `e2e_warm: true`, the only case that passes `--warm`. The `run-phases.md` Fase 1 E2E command gains `[--warm]`.
  - `SKILL.md` Fase 1/2: the orchestrator stops this session's keepers (`--list-jobs`, filtered as below, then `--stop-job <warm-id>`) when the hosting loop ends, on stop convergence and at session end (also after the E2E loop ended). On Activation (after step 2) lists live keepers of other owner tokens for the module with their `--stop-job` command, stopped only with Budi's OK (cell-contract.md > Owner, Teardown).
  - Every keeper filter (`--list-jobs`) compares the job-level `owner` with the token and the job-level `module` (never `processes[].module`) with the module's realpath.
  - The new phases are `keeper-wait`, `baseline`, `reset-*` and `idle`; `idle` never `SLOW` either.
  - `e2e-quickstart.md`: warm iterations run only through `ps-run-layer.py --warm`, never a direct `--use-warm`.

**Acceptance Criteria:**
- **Live (`test-cap5-live.py`).** In order:
  1. After warm iteration N completes, the test writes three artefacts via `fl._exec` with the session dict from `<WARM_DIR>/<warm-id>/session.json`: a docroot file, a row in a core table (`<prefix>configuration`), and a row in a table the module created at install (`<prefix>bankwire_account`). It verifies all three are present (positive control) and that the HTTP probe returns value A.
  2. It edits the module file in place (the constant → B) and deletes one module source file.
  3. It runs iteration N+1 on the same keeper, then asserts the three artefacts absent, the deleted file absent from `modules/<mod>`, and the probe returning B.

  The version progress log of N+1 has no `bring-up` or `wait-healthy` line. It runs on each of the three default tags (the `PSM_LIVE_VERSIONS` default), since `reset-opcache` takes different paths per image. It stops its keeper in a `finally` and also passes `psm_e2e_warm_ttl: "15"` via `--config` as a safety net (long enough for the gap between iterations, `cleanup_orphans` on a slow WSL daemon included; short enough to reap a keeper a crashed test leaked). The test skips exactly as the CAP-7 live test does.
- Given a real warm iteration record built through ps-run-layer, then it has `boot: "warm"` and ps-plan-layers' `is_gate_grade(...)` is false (warm evidence never counts for the gate).
- Given a focus cell with one cold full `fail` record in the session, so that a control plan call gives `e2e_warm` true, and a stubbed keeper that exits before `session.json` under `ps-run-layer --warm`, when the next plan is computed with the same `--session`, then `e2e_warm` is false and the appended record has reason `keeper-start`, that session and `boot: warm` (the existing plan rule, exercised end-to-end through a real appended record).
- Given every existing test suite, when it is run after the change, then all pass unchanged.

## Spec Change Log

## Design Notes

- **`session.json`** contains:
  - `owner`, `keeper_pid`, `module` (realpath), `module_inode` (`[st_dev, st_ino]` of `os.stat(module realpath)`, taken by the keeper before `bring-up`, i.e. the directory the bind mount `/ps-module-src` pins), `version` and `image_tag`;
  - `requested` (the `warm_requested` dict, the only copy of DB image and admin path; the pre-iteration check compares it with ps-run-layer's `warm_requested`) and `resolved` (`orchestrator`, `ps_domain`, `port`);
  - `session`: the flashlight session dict as-is, i.e. `mode` plus `project`/`compose_file`/`tmpdir`/`ps_container`, or `network`/`db`/`ps_container`. `fl._exec` needs it verbatim; health checks use `session.ps_container` (`_health_status` takes a container name).
  - `progress_file`, `boot_id`, `boot_phases`, and `wall_clock` (monotonic, from entering the keeper's boot to the `session.json` write; interim: the keeper's `idle` and `teardown` are never measured).

  It is written atomically (tmp + `os.replace`). The iteration builds its FO/BO URLs with `base_urls(resolved.ps_domain, requested.admin_path)`, never from its own `--ps-domain` (the keeper's port may have floated).
- **Lookup and liveness:** a keeper of this cell is a `<WARM_DIR>/<warm-id>/` whose `session.json`, else `starting`, names this owner, the module realpath and V (a directory where neither file parses names no one). `starting` = `{owner, module, version, keeper_pid}`. One ps-run-layer helper classifies a keeper for lookup and Teardown, and runner tests stub it:
  - **live**: the warm-id's registry entry is `alive` (`entry_state`), or, while it has no entry yet, `starting`'s `keeper_pid` is alive and its cmdline contains `--keep-warm` and the warm-id;
  - **foreign**: the entry is `foreign`. It is never attached, deleted or stopped, and counts as no keeper;
  - **dead** otherwise: whoever finds it deletes the directory and `<warm-id>.result.json`, and leaves the container to `--cleanup-orphans`. At lookup (or its repeat under `slots.lock`) it then counts as no keeper (kind `keeper`), with no `keeper-dead` log.

  Teardown's scan holds `slots.lock` (released around each stop), so it never sees a spawn whose `starting` is not yet written.
- **Keeper stop** (Teardown, Mismatch, Reset fails, Iteration lost, Stopped in keeper-wait): `fl.stop_job(warm-id)`. A keeper that is live only through `starting` has no registry entry for `stop_job` to signal, so ps-run-layer first SIGTERMs its `keeper_pid` (re-checked by the live rule), waits up to `fl.JOB_STOP_GRACE` for it to exit (SIGKILL after), then calls `fl.stop_job`; the spawning run signals and waits through its `Popen`, also before `starting` exists. A keeper stop at the pre-iteration check (Mismatch) runs in the executor task under the lease; one after an iteration (Reset fails, Iteration lost) runs in the executor task after it reads the child's result. Both run before the task releases the lease. Before every keeper stop it makes (Mismatch, Reset fails, Iteration lost), the task first checks the run's stop `threading.Event` (Runner chain; ps-run-layer sets it on any `JobStopped`, during the iteration too): when it is set (the run itself is being stopped), the task skips the keeper stop and only releases the lease (a Mismatch then returns without a cold fallback), so the run's own `--stop-job` still ends in exit 143 within the outer stop grace (the keeper stop's `JOB_STOP_GRACE` wait and container removal would otherwise race it). The keeper is then left to the orchestrator's keeper stop (hosting loop end, session end) or the idle TTL. That `--stop-job` signals the iteration child and ps-run-layer in one loop, so a child rc in `STOPPED_CODES` can reach the task before the Event is set: the task first waits on the Event for up to `WARM_STOP_SETTLE` (module constant, 2 s; tests shrink it) before treating the rc as Iteration lost.
- **Warm directory:** ps-run-layer creates `<WARM_DIR>/<warm-id>/` under `slots.lock` before `Popen` and writes `starting` atomically right after it. Until `session.json` exists the directory belongs to the spawning run: on any keeper exit before then (exit 2 included) that run deletes it and `<warm-id>.result.json`, after reading the `-o` result. From `session.json` on, the keeper owns it. Trust (shared `/tmp`, multi-user WSL), one `fl` helper used by ps-run-layer's lookup, Teardown's scan and `list_jobs`: a missing `fl.WARM_DIR` means no keepers, and only a `--warm` run's lookup creates it, with `os.mkdir(WARM_DIR, 0o700)` plus `os.chmod(WARM_DIR, 0o700)` only when that call created it (umask); an existing path is never chmod-ed. Then, every time, `os.lstat` must show a real directory (not a symlink) with `st_uid == os.geteuid()` and `mode & 0o077 == 0`; a failed check or an `OSError` from `mkdir`/`chmod`/`lstat` makes it untrusted. Teardown's scan then sees no keeper and `list_jobs` gives `owner`/`module` null; at a `--warm` run's lookup it is the Untrusted warm dir row: the cell is admitted as an ordinary cold cell in that same first `wait-slots` (no spawn, no `keeper-wait`, no `wait-slots#2`; found only at the repeat lookup under `slots.lock`: kind `cold`). `<warm-id>/`, `session.json`, `starting` and `lease` are read with `lstat`/`O_NOFOLLOW`; an entry not owned by the current uid, or a directory whose name fails `fl.JOB_RE`, names no one (never attached, deleted or signalled). `session.json`, `starting` and `<warm-id>.result.json` are each written atomically: a uniquely named tmp in the same directory, opened `O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW` with mode 0600, then `os.replace`d onto the final name.
- **Lease and idle clock:** the keeper creates `lease` before writing `session.json`. ps-run-layer opens it without `O_CREAT` (Keeper gone row) and `os.utime`s the open fd right after acquiring the flock (an `OSError` there: Runner chain > executor errors) and again before unlocking (an error there is logged, never fatal). The keeper polls every ≤5 s; a missing `lease` counts as the `session.json` mtime. Once `now - max(session.json mtime, lease mtime) ≥ TTL`, it tries the lease non-blocking: busy means it keeps waiting; acquired means it recomputes the idle age from the current mtimes: still ≥ TTL, it leaves the idle hold with the lease still held, and the single `finally` (Boundaries > Keeper) deletes the session directory and tears down; else it unlocks and keeps waiting. The keeper never probes the lease before TTL, so it cannot race attaches.
- **Runner chain:** the warm cell sits in `_SlotRun`'s queue with one of three kinds:
  - `keeper`: no live keeper. Admitted at cost 1. At admission, still under `slots.lock`, ps-run-layer repeats the lookup (a keeper found now turns the cell into `attach` and drops the claim), else spawns `[sys.executable, ps-e2e-run.py, …]` as in cell-contract.md > Chain (like `WORKER_CMD`, so the Popen PID is the keeper PID) with `start_new_session`, stdin and stdout `DEVNULL`, stderr appended to `<reports>/<warm-id>.stderr.log`, and writes `starting` before releasing the lock. The keeper gets the claim RUN_ID, `--slot-cost 1`, the passthrough and `--config`, but not the version's `--engines`, `--scenarios` or `--progress-append`. The claim is released when `session.json` appears or the keeper exits. A failure to create the warm directory or the stderr log, or a `Popen` `OSError`, is handled under the same lock: the directory is deleted, the claim released, and the cell gets a `keeper-start` record with `errors: ["keeper spawn failed: <error>"]`, `boot_phases: null` and no `keeper-wait`.
  - `attach`: a live keeper exists. Never admitted for slots. The first `wait-slots` runs `cleanup_orphans`, then Teardown, then the lookup that sets the kind; an `attach` cell closes `wait-slots` `ok` right after that lookup and counts as admitted at that moment for its record.
  - `cold`: a fallback, re-queued with normal admission and a new claim RUN_ID. The version log is not truncated again; the second wait is `wait-slots#2`, runs `cleanup_orphans` again before its first count, and uses the run's existing no-slots accumulator. Its record's `phase_durations` holds `wait-slots`, `keeper-wait` when it ran, and `wait-slots#2`; its admission time (the engine-less `started_at`) is the second admission.

  The iteration argv is `base_cmds[ver]` with a fresh RUN_ID in place of the claim (never written to `slot_claims`), no `--slot-cost`, plus `--use-warm <warm-id>`; the record's `run_id` is that RUN_ID. Keeper-wait, attach, pre-check and the iteration `_spawn` run as one executor task that returns a child result, a `keeper-start` result or a `fallback(reason)`. A spawned keeper that exits with an rc in `STOPPED_CODES` before `session.json` while the stop `threading.Event` below is not set returns `fallback(keeper-stopped)`, never a `keeper-start` result. The main loop re-queues a fallback as `cold`. Executor errors: any exception other than `JobStopped` before the iteration child is spawned, including an `OSError` on `open`/`flock`/`utime` of `lease` other than ENOENT (Keeper gone) and EWOULDBLOCK (Lease held), releases the lease in `finally`, logs `warm-error: <reason>` (`lease-error: <reason>` for those `OSError`s) and returns `fallback`; it stops no keeper and writes no record. If `keeper-wait` is open, the task first closes it `warm-error` under the keeper-wait lock and flags the version; the main loop releases the keeper claim before the cold re-queue takes its new one (`own_claims` holds one claim per version), and the still-starting keeper is then treated like one this run did not spawn (left to Teardown, the orchestrator's keeper stop or the TTL; an exit before `session.json` leaves a dead directory for the next lookup). An exception after the spawn is Iteration lost: the task catches it, makes the keeper stop (Keeper stop, Event check first), releases the lease in `finally` and returns rc None, so the existing `crash` path applies. A keeper-wait tick is ≤1 s and checks `session.json` before the keeper's exit, so a keeper that wrote `session.json` is never `keeper-start` (a later exit surfaces at attach or the pre-check). `keeper-wait` ends `ok` (`session.json` seen), `keeper-start`, `keeper-stopped`, `keeper-gone`, `input-error` (keeper exit 2, Records), `warm-error` (executor errors) or `stopped`; the keeper's `idle` ends `ttl` or `stopped`. The warm-id is stored on the run before `Popen`; from then until the task closes `keeper-wait`, a `JobStopped` is the Stopped in keeper-wait case, even before `keeper-wait` opens (the phase is then absent). The task closes `keeper-wait` and the main thread sets the Event under one `threading.Lock`, so exactly one wins: Event first = the Stopped in keeper-wait case, even when `session.json` is already on disk but not yet seen by the task; `keeper-wait` closed first (any outcome) = outside this slice's two `stopped` cases: the main thread closes nothing, appends nothing for the cell and makes no keeper stop (a keeper with `session.json` is left to the orchestrator's keeper stop or the idle TTL). The task never touches `own_claims` or the registry `slot_claims`: when it sees `session.json` or the keeper's exit it only flags the version, and the main loop releases the keeper claim (`_release_claim`) on its next pass, so all claim changes stay on the main thread. On `JobStopped` (at any point of the run, the iteration included), ps-run-layer sets a shared `threading.Event` before appending any `stopped` record; the task polls it every keeper-wait tick and re-checks it right before taking the lease and before `_spawn`, returning with no side effect once it is set; it also checks it right before any keeper stop it makes (Keeper stop). A run waiting on a keeper it did not spawn detects that keeper's exit through the live rule (it has no `Popen`). The requested values compared come from one `warm_requested` function in ps-e2e-run (`build_parser()` plus `fl.apply_config_file`, as `main` does) over `[module, --versions V] + passthrough + --config`, so the defaults are never duplicated. ps-run-layer computes it once in `_e2e_input`, only for `--warm`, before admission, and turns a `SystemExit` into its input error (exit 2).
- **Records:**
  - `keeper-start`: `boot: warm`, `boot_id` and `run_id` = the keeper's claim RUN_ID, `phase_durations` with `wait-slots` and `keeper-wait`, `errors` and `boot_phases` from `-o`. On any exit before `session.json` the keeper first tears down whatever it brought up (as the cold path's `finally` does), then writes `-o` atomically as a top-level `{errors, boot_phases}` object, `teardown` included. An `-o` that is missing, or is not an object with a list `errors` and a dict-or-null `boot_phases`, gives `errors: ["keeper exited rc=<rc> without result"]` and `boot_phases: null`. ps-run-layer then deletes the `-o` file and the warm directory. Only the spawning run writes it. A keeper that exits with an rc in `STOPPED_CODES` (143/-15) while this ps-run-layer is not being stopped was stopped by someone else (operator `--stop-job <warm-id>`, another run's Teardown): no `keeper-start` record; ps-run-layer deletes the `-o` file and the warm directory, logs `keeper-stopped` and falls back cold (Runner chain > `cold`). A keeper that exits 2 is a child exit 2 (cell-contract.md > Runner > Output): no record, `keeper-wait` ends `input-error`, ps-run-layer logs the keeper's `<reports>/<warm-id>.stderr.log` path (where the keeper's input error is) and exits 2.
  - `stopped` in keeper-wait: the `keeper-start` fields, with `keeper-wait` closed `stopped`, `errors: []`, `boot_phases` and `keeper_boot` null. In every such record, the spawning run's included, `boot_id` is the `run` field of the keeper's registry entry (the RUN_ID of the process that runs bring-up, cell-contract.md > Fields > `boot_id`), or null when the keeper has no registry entry yet. `run_id` is unchanged: the spawning run keeps the claim RUN_ID of the `keeper-start` fields, and a run that did not spawn the keeper uses ps-run-layer's own process RUN_ID (`fl.RUN_ID`, cell-contract.md > Fields > `run_id`). Order, all in the main thread: set the Event (under the keeper-wait lock, Runner chain; the rest only when the Event won), wait for the warm task to return (within one keeper-wait tick, no side effect; once the Event is set the task never closes `keeper-wait`), close `keeper-wait` `stopped` (`wait_phase.end` is idempotent), append the record, run the keeper stop, then drop the task from `running` so `finish("stopped")` writes the version's `DONE rc=stopped`.
  - `keeper_boot` = `{boot_id, boot_phases, wall_clock}` from `session.json`, read once at the pre-iteration check under the lease and kept in memory (the keeper deletes `session.json` when stopped mid-iteration). It goes only on the records of the warm iteration of the run that spawned the keeper, every one whatever its reason (`warm-reset`, `stopped`, `crash` and `browser-unavailable` included). A spawning run that falls back cold drops it and logs that.

## Verification

**Commands:**
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-run-layer.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-flashlight-run.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-plan-layers.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-aggregate.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-scenario-run.py` and `test-ps-static-scan.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-setup/scripts/tests/test-resolve-psm-config.py` -- expected: `semua lolos`
- `uv run .claude/skills/psm-validate/scripts/tests/live/test-cap7-live.py` (guards the CAP-7 refactor) -- expected: exit 0 (`SKIPPED: <reason>` when its prerequisites are missing)
- `uv run .claude/skills/psm-validate/scripts/tests/live/test-cap5-live.py` (all three default tags) -- expected: exit 0 (`SKIPPED: <reason>` when its prerequisites are missing)

## Suggested Review Order

**Runner chain: `--warm` in `_SlotRun` (entry point)**

- One executor task carries keeper-wait, attach, pre-check and the iteration; fallbacks re-queue cold.
  [`ps-run-layer.py:1891`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1891)

- Attach under a non-blocking lease; only a `dead` keeper's dir is deleted.
  [`ps-run-layer.py:2058`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L2058)

- Pre-iteration check: tag, requested values, module inode; transient health is not a mismatch.
  [`ps-run-layer.py:1972`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1972)

- Keeper exit classification: keeper-start vs keeper-stopped (143/-15/-9/137) vs keeper-gone.
  [`ps-run-layer.py:1904`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1904)

- Keeper admitted at cost 1 with a pre-generated run id; `starting` written before spawn.
  [`ps-run-layer.py:1823`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1823)

- Single keeper-stop rule; bounded on the run's own stop path so exit stays 143.
  [`ps-run-layer.py:1715`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1715)

- Stop and crash handling: stop or hand off a spawned keeper, keep a finished keeper-start record.
  [`ps-run-layer.py:2193`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L2193)

- Teardown of this owner's keepers before slot counting (non-warm runs, other versions).
  [`ps-run-layer.py:1694`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1694)

- One stubbable liveness classifier shared by lookup and Teardown.
  [`ps-run-layer.py:1121`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1121)

**Keeper process (`--keep-warm`)**

- Boot, baseline, `session.json`, idle hold; one `finally` deletes the dir then tears down.
  [`ps-e2e-run.py:2453`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2453)

- Idle TTL measured from `max(session.json, lease mtime)`; lease taken only after TTL.
  [`ps-e2e-run.py:2404`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2404)

- Baseline reuses the CAP-7 snapshot script unchanged, via a `sentinel=` kwarg.
  [`ps-e2e-run.py:2362`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2362)

- SIGTERM handler ignores further SIGTERMs so cleanup cannot be interrupted.
  [`ps-e2e-run.py:2446`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2446)

**Warm iteration (`--use-warm`)**

- Reset (db, files without module copy, opcache), install, one engine; no bring-up or teardown.
  [`ps-e2e-run.py:2588`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2588)

- Vanished container only when docker is reachable or `session.json` is gone (r4-q2).
  [`ps-e2e-run.py:2564`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2564)

- CAP-7 split into `_boot_container` / `_post_boot` so warm reuses the post-boot path.
  [`ps-e2e-run.py:2214`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2214)

- `reset_files_sh(copy_module=…)`; `RESET_FILES_SH` stays byte-identical for CAP-7.
  [`ps-e2e-run.py:1704`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L1704)

- Parser factored out so the runner compares requested values without duplicating defaults.
  [`ps-e2e-run.py:2725`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2725)

**Shared warm state (`ps-flashlight-run.py`)**

- Trust check: real dir, own uid, no group/other bits; untrusted means cold fallback.
  [`ps-flashlight-run.py:801`](../../.claude/skills/psm-validate/scripts/ps-flashlight-run.py#L801)

- Private JSON read/write: O_NOFOLLOW, own uid, atomic 0600.
  [`ps-flashlight-run.py:857`](../../.claude/skills/psm-validate/scripts/ps-flashlight-run.py#L857)

- `--list-jobs` adds job-level `owner`/`module` for warm entries.
  [`ps-flashlight-run.py:923`](../../.claude/skills/psm-validate/scripts/ps-flashlight-run.py#L923)

- `idle` joins the never-SLOW wait phases.
  [`ps-flashlight-run.py:302`](../../.claude/skills/psm-validate/scripts/ps-flashlight-run.py#L302)

**Config and input**

- `psm_e2e_warm_ttl` validated at config load; bad value exits 2, no keeper.
  [`ps-run-layer.py:772`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L772)

- `--warm` one-cell rule and requested values resolved once.
  [`ps-run-layer.py:987`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L987)

- Default TTL 60 minutes.
  [`resolve-psm-config.py:62`](../../.claude/skills/psm-setup/scripts/resolve-psm-config.py#L62)

**Docs**

- New run-phases section: when `--warm`, stopping keepers, logs, phases.
  [`run-phases.md:333`](../../.claude/skills/psm-validate/references/run-phases.md#L333)

- SKILL.md Lapis 4 and On Activation keeper listing.
  [`SKILL.md:21`](../../.claude/skills/psm-validate/SKILL.md#L21)

**Tests**

- Live: cold, warm N, N+1 with positive control, probe A→B, no bring-up in N+1.
  [`test-cap5-live.py:320`](../../.claude/skills/psm-validate/scripts/tests/live/test-cap5-live.py#L320)

- Runner warm matrix rows and plan-side ACs.
  [`test-ps-run-layer.py:3070`](../../.claude/skills/psm-validate/scripts/tests/test-ps-run-layer.py#L3070)

- Keeper and iteration unit tests.
  [`test-ps-e2e-run.py:2297`](../../.claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py#L2297)
