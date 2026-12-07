- source_spec: `_bmad-output/implementation-artifacts/spec-psm-validate-docker-cleanup-own-run.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Force-killed compose runs leave `/tmp/psm-fl-*` mkdtemp directories that no cleanup path reclaims.
  evidence: `ps-flashlight-run.py` creates the dir at bring-up and removes it only on the normal teardown path; `--cleanup-orphans` covers containers and networks only. Pre-existing leak, not introduced by this change; small files under OS tmp reaping. Naming the dir with the owner PID would make it reclaimable by the same ownership rule.
- source_spec: `_bmad-output/implementation-artifacts/spec-psm-validate-docker-cleanup-own-run.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — `_teardown()`'s manual (non-compose) path removes containers without `-v`, leaking anonymous DB volumes.
  evidence: The compose path uses `down -v` and the new orphan cleaner now uses `rm -f -v`, but `_teardown()`'s manual branch still uses plain `docker rm -f`. Left alone deliberately — this spec froze `_teardown()` semantics as unchanged. Each force-killed manual run strands a multi-hundred-MB anonymous volume.
- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — ps-run-layer cannot tell `uv run`'s own exit 2 (resolve/cache/permission failure) from ps-e2e-run's input-error exit 2, so an infra hiccup can end the E2E loop for the session.
  evidence: children start as `uv run ps-e2e-run.py` (PEP 723 dep playwright); uv exits 2 on its own failures; the runner treats any rc 2 as child-originated input error (spec Runner interim). Fix needs a child sentinel (e.g. a marker in its -o file) or a distinct exit code — a contract change.
- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — On `--stop-job`, ps-run-layer's worker threads still block in `subprocess.run`; a child still in uv env sync is not yet registered and can survive as an orphan.
  evidence: pre-existing ThreadPoolExecutor + subprocess.run pattern (kept in history mode); stop relies on the job registry, which a child joins only after uv finishes resolving. Popen handles + process-group SIGTERM would close it.
- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: Per-cell E2E histories are append-only and never compacted, so plan/aggregate parse cost grows across sessions.
  evidence: `read_history` reads every line under LOCK_SH on each plan and aggregate call; the contract forbids rewriting lines, so compaction needs a contract-level rotation rule.
- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED before 2026-11-30, commit `11766c1` (see the resolution entry at the end) — Plan, ps-run-layer and ps-aggregate silently fall back to the script-default configured cells when `--config` is omitted, which can narrow the required set without an error.
  evidence: `configured_cells(None)` returns DEFAULT_TARGET_VERSIONS × DEFAULT_E2E_BROWSERS; a project with extra target versions that forgets `--config` on the aggregate gets `ready` over fewer versions. Contract sanctions the defaults; a warning or exit 2 when `<reports>/psm-config.json` exists would guard it.

- source_spec: none
  summary: RESOLVED `00603de` (see the resolution entry at the end) — Implement CAP-1 of SPEC-psm-e2e-tiered-gate (tiered E2E plan — canary tier 0, release gate tier 1, loop-back steps, focus cell, phase1_reuse/clean, run scope, psm_e2e_canary, runner --tier, aggregate reached, headless stop-at-first-unclean-step, orchestration docs).
  evidence: Split from the combined CAP-1 + CAP-3 request on 2026-11-26 (multi-goal check); Budi chose CAP-3 first so CAP-1's orchestration docs can use --slots directly.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — Orphan cleanup runs once per E2E run (inside wait-slots before the first count); containers that leak later in the run are only reaped by the next run.
  evidence: Medium/low review finding (r2 edge-case-2); fixing it needs a change to cell-contract.md > Config keys > psm_e2e_slots.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — Slot claims of a ps-run-layer that dies while its child is still booting stop counting until the child's container runs, so another run can briefly exceed the cap.
  evidence: Medium/low review finding (r2 edge-case-9); the contract counts slot_claims only for live ps-run-layer registry entries.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — Slot admission has no cross-run FIFO, so one run can repeatedly lose the race for freed slots (starvation).
  evidence: Medium/low review finding (r3 adversarial-1); adding fairness is a contract change and scope expansion.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — A child-emitted `not-run` cell's wall_clock spans the whole version run, because started_at is the admission time per Evidence record > Fields.
  evidence: Medium/low review finding (r5 adversarial-3); changing it is a contract change.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — Slot admission holds `slots.lock` (blocking flock, no timeout) across the daemon `docker ps` count (up to 120 s), so a slow daemon serialises every session's admission and claim release.
  evidence: Code review 2026-11-26 (Edge Case Hunter + Blind Hunter); the contract mandates count-then-claim under the lock, so moving the count out or adding a lock timeout is a contract change.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (group B, see the resolution entry at the end) — `daemon_slot_usage` counts only running containers; a direct `ps-e2e-run.py` compose boot (no claim) whose `ps` container sits in `created` while waiting for DB health is not counted, so ps-run-layer can over-admit briefly.
  evidence: Code review 2026-11-26 (Blind Hunter); contract wording is "every running container", so counting created/restarting states needs a contract amendment.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — When ps-run-layer itself raises while children run, `shutdown(wait=False)` leaves the children running unsupervised and the temp dir holding their `-o` outputs is removed.
  evidence: Code review 2026-11-26 (Edge Case Hunter); same pattern as the pre-CAP-3 runner (run_children + rmtree in finally), not introduced by this change.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Produce `stopped` records in ps-run-layer (cell-contract.md > Evidence record > Storage) for admitted cells of a SIGTERM'd child and of children in flight when the run is stopped.
  evidence: Deferred from CAP-1 on Budi's request (2026-11-27) while slimming the spec; review rounds showed it needs its own SIGTERM handler with critical sections (reap vs stop races). Readers (plan blocked-infra, aggregate reached) already handle `stopped` records; until then a stopped job's cells keep their earlier records, never a pass.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Produce the SPEC success-signal bankwire timing report (before/after tiered gate), with commit `c460e10` as the "before" baseline.
  evidence: CAP-1 keeps the timing report out of scope (Never list); review-loop round 5 noted it had no deferred-work entry or baseline.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — Decide in cell-contract.md whether a corrupt-tail cell whose last record is a smoke-only pass should stay `not-gradeable` (literal contract) or be rerun so the tail gets repaired.
  evidence: Review-loop round 5 found the literal not-gradeable rule leaves such a tail unrepaired forever; changing it is a contract rule change (Ask First), so CAP-1 keeps the literal reading.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — Pin one meaning of "newest record" in the plan predicates (append order vs `started_at`) and test histories where the two disagree.
  evidence: CAP-1 step-04 review — `_focus_cell` picks each cell's failing record by append order (`_newest`, inherited from CAP-2/6) but ranks cells by `started_at`; with daemon-wide slots (CAP-3) concurrent jobs for one cell can append out of `started_at` order, so the focus cell could point at an older run.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — Decide in cell-contract.md whether a parallel finding may move to non-blocking `parallel_only` when the `rerun-seq` pass left that same step inconclusive (failed BO login, aborted scenario) instead of running it conclusively.
  evidence: CAP-7 step-04 review — per the contract the rerun is judged like a cold single-engine run, so a BO finding demoted by a rerun whose BO login failed leaves the cell `pass` (BO steps only in `inconclusive`); this matches today's single-engine semantics but lets a real defect pass when the rerun's login flakes.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — Decide whether engines that hit `launch_error`/`crash` in the parallel pass (or whose `rerun-seq` cannot launch) should get a sequential retry in the same run and/or force cost-1 sequential admission next run, like `parallel-unconfirmed`.
  evidence: CAP-7 step-04 review — launch failures caused by two browsers starting at once (RAM) are never retried sequentially and `_unconfirmed_versions` reacts only to `parallel-unconfirmed`, so such a cell can stay inconclusive run after run.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Make `reset-files` restore the module directory as it was at snapshot time (e.g. tar it in `snapshot-db`) instead of copying fresh source from `/ps-module-src`.
  evidence: CAP-7 step-04 review — files a module's install() writes inside its own directory are lost by the reset while the DB still says installed, so confirmation and sequential-fallback passes can see a state no cold boot produces (bankwire is unaffected).

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Make the shared reset routine fail on a post-reset 5xx that the first boot did not have, and retry the single health check briefly, so a reset-broken shop maps to `parallel-unconfirmed`/`sequential-reset` instead of confirmed findings.
  evidence: CAP-7 step-04 review — the contract keeps 5xx best-effort and health checked once; a reset that breaks the shop would turn into a blocking `fail` blamed on the module, and a transient `unknown` health forces an unneeded sequential next run.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Harden lockstep setup/teardown against filesystem errors — `mkdtemp`/mkdir OSError in `run_parallel_workers` and swallowed marker writes on a full /tmp that leave `barrier_wait` (no deadline) waiting forever.
  evidence: CAP-7 step-04 review — both paths are unhandled; unlikely on a healthy host but they crash the version or hang until `--stop-job`.

- source_spec: none
  summary: RESOLVED `1cd6014` (see the resolution entry at the end) — Implement CAP-5 of SPEC-psm-e2e-tiered-gate (warm fix-loop keeper container — keeper process under a warm Job ID, lease/attach, pre-iteration check, per-iteration reset-db/reset-files/reset-opcache, idle TTL, keeper_boot timings, teardown, --list-jobs owner, docs).
  evidence: Split from the combined CAP-4 + CAP-5 request on 2026-11-28 (multi-goal check); Budi chose CAP-4 first — the plan already emits e2e_warm and e2e_scenarios independently.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap4-failed-only.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — Decide in cell-contract.md whether the failed set should come from the latest *conclusive* full-scenario record instead of the latest full record of any state.
  evidence: Party-mode review 2026-11-29 (medium/low item 26) — a full `inconclusive` record (boot failure stamped `full`) after a conclusive `fail` empties the failed set, so plan and runner fall back to a full run: safe but slower. Plan and runner share the rule; CAP-4 pins today's behaviour with a test.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap4-failed-only.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — `ps-run-layer.py` argparse keeps `allow_abbrev`, so a `--scenarios …` typed before `--` silently enables `--scenarios-from-failed`.
  evidence: Party-mode review 2026-11-29 (medium/low item 3) — the orchestrator passes exact flags, so impact is low; disabling abbreviations changes CLI behaviour for every layer, out of the CAP-4 slice.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 (reset-opcache verification, the JobStopped-in-Popen window, warm block per version, `starting` OSError, then the cosmetic items; see the end) — CAP-5 review leftovers not promoted into the spec — reset-opcache reload not verified (post-reset 5xx family), JobStopped-in-Popen orphan keeper window (TTL-bounded), warm block not cross-browser, cosmetic items (ALIVE idle past TTL, stale warm dirs of other owners, log trimming, Code Map line drift); full list in `_bmad-output/psm-review-loop/spec-psm-e2e-cap5-warm-container-20261129-180959/medium-low.json`. (The "keeper -9 recorded as keeper-start" item was fixed by step-04 review patch #3.)
  evidence: Party-mode code review (2026-11-29) judged them non-blocking: warm evidence is never gate-grade, each worst case costs a warm iteration or falls back to cold.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 (group C, see the resolution entry at the end) — `fl.WARM_DIR` is one fixed path (`<tmp>/psm-warm`) trusted only when the current uid owns it, so on a multi-user host every other uid (or anyone who pre-creates it) always falls back to cold (`warm-dir-untrusted`); consider a per-uid path (`psm-warm-<euid>`), which needs a cell-contract.md change.
  evidence: Step-04 code review (Blind Hunter) of CAP-5; the contract fixes the path and the spec chose cold fallback, so warm mode silently never engages for a second uid.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — `/tmp/psm-jobs` holds ~1120 dead registry entries (modules mymod/moda/modb, 2026-11-26) leaked by older unit tests, and `--list-jobs` makes two docker calls per entry (~25 min on this host); find the leaking tests, prune dead entries (or make `--list-jobs` skip dead ones cheaply), because SKILL.md On Activation now lists foreign keepers through `--list-jobs`.
  evidence: Found while running `test-cap5-live.py` (it redirects TMPDIR to avoid it); Blind Hunter flagged the activation stall.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 — the `/tmp/psm-jobs` stale-registry entry above: `--list-jobs` now makes two docker calls in total (`_labelled_artifacts`), `--cleanup-orphans` (and so every `wait-slots`) prunes `dead` registry entries (`registry_pruned`), and the run-layer/e2e/flashlight suites redirect TMPDIR before loading the scripts so they never touch the real `<tmp>/psm-jobs|psm-locks|psm-warm`. The CAP-5 leftovers entry's "keeper -9 … recorded as keeper-start" item was already fixed by step-04 review patch #3.
  evidence: 1120 dead entries (all pid-gone, test-ps-run-layer.py of 2026-11-26) were pruned; `--list-jobs` on this host 3.8 s; a dead canary entry in the real registry survived all eight unit suites and was then pruned by the real `--cleanup-orphans`.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-validate-docker-cleanup-own-run.md`
  summary: RESOLVED 2026-11-30 — `_teardown()`'s manual path now removes containers with `-v` (through `_rm_command`, the same command `--cleanup-orphans` uses), so manual runs no longer leak anonymous DB volumes. Volumes already leaked stay: they carry no owner label, so they cannot be proven psm's and `prune` is forbidden — 191 dangling volumes (~36 GB reclaimable) on this host left for Budi to review by hand.
  evidence: test "teardown manual: container dibongkar dgn -v" pins the exact command sequence; the earlier freeze of `_teardown()` semantics belonged to the docker-cleanup spec only.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-validate-docker-cleanup-own-run.md`
  summary: RESOLVED 2026-11-30 (part 1 of 2; part 2 in the next entry) — the `/tmp/psm-fl-*` entry: most of the 336 leftover dirs came from `test-ps-scenario-run.py` (it stubs `_teardown`), which now redirects TMPDIR like the other suites; the dirs were deleted. Force-killed real compose runs can still leave one dir each (open: name the dir with the owner PID so `--cleanup-orphans` can reclaim it).
  evidence: before the guard one suite run added one dir; after it all eight suites add zero `psm-fl-*` and leave no `psm-unit-*`.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-validate-docker-cleanup-own-run.md`
  summary: RESOLVED 2026-11-30 — the rest of the `/tmp/psm-fl-*` entry: the compose bring-up writes `psm-owner.json` (`owner_labels()`) into its mkdtemp dir before `docker compose up`, and `--cleanup-orphans` (so every `wait-slots`) removes `<tmp>/psm-fl-*` dirs whose labels `cleanup_decision` judges dead (`tmpdirs_pruned`). Dirs without the file, symlinked/corrupt owner files, non-dirs and other uids' dirs are skipped.
  evidence: Unit test `test_compose_dir_and_sigterm`; live: a real compose run SIGKILLed mid-boot left 2 containers + 1 network + its dir, and one `--cleanup-orphans` removed all of them (owner-dead, tmpdirs_pruned 1) without a new dangling volume.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED 2026-11-30 — `--stop-job` orphan window (child still in uv env sync) and the CAP-3 "ps-run-layer raises while children run" entry: `_spawn` now tracks each `uv run` child (Popen under a lock); on JobStopped or crash (`run_e2e` and the Lapis 2/5 `execute`) the runner SIGTERMs every live child (uv forwards it to the interpreter; uv in sync dies before the interpreter starts) and spawns none afterwards; `run_e2e` waits up to 45 s for them before removing its `-o` dir (keeps it if they are still alive). KeyboardInterrupt does not signal (the terminal already sent SIGINT to the process group). `fl._on_sigterm` now sets SIG_IGN before raising JobStopped, so the second SIGTERM (stop-job + runner) cannot cut `_teardown` short.
  evidence: Verified that uv 0.12 spawns (not execs) the interpreter, forwards SIGTERM, and exits 143 on SIGTERM during sync; unit test `test_group_a_children` uses real child processes.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 — lockstep filesystem errors: setup OSError (mkdtemp, LOCK_DIR, holders/step dirs) gives every engine `spawn_error` (cells `crash`) instead of crashing the version; a step marker that cannot be written raises `LockstepBroken` (worker exits 1 without a result) instead of deadlocking the barrier; a `.done` that cannot be written while other workers live makes the version process reap them.
  evidence: Unit test `test_lockstep_fs_errors` (the `.done` case uses real worker processes; without the fix it waits the full 60 s sleeper).

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED (already, entry was stale) — the silent `--config` fallback: `fl.require_config` makes plan, ps-run-layer (both modes) and ps-aggregate exit 2 when `<reports>/psm-config.json` exists but `--config` is missing.
  evidence: Commit `11766c1`; call sites ps-plan-layers.py, ps-run-layer.py (2x), ps-aggregate.py; tests in test-ps-plan-layers.py / test-ps-flashlight-run.py.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap4-failed-only.md`
  summary: RESOLVED 2026-11-30 — `ps-run-layer.py` argparse now uses `allow_abbrev=False`; `--scenarios …` typed before `--` is rejected (exit 2) instead of enabling `--scenarios-from-failed`. Docs only use full flag names.
  evidence: Unit test `test_group_a_children` (5).

- source_spec: none
  summary: RESOLVED — the "Implement CAP-1" and "Implement CAP-5" entries: CAP-1 merged in `00603de`, CAP-5 merged in `1cd6014`.
  evidence: git log on main.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (contract amended with Budi's approval) — `reset-files` restores the module directory as it was at snapshot time: CAP-7 `snapshot-db` also tars `modules/<mod>` (`/tmp/psm-e2e-snapshot-module.tar`; fails when the directory is missing) and the CAP-7 `reset-files` extracts it instead of copying `/ps-module-src`; a missing archive fails the phase. The CAP-5 keeper `baseline` (before install) does not archive and the warm `reset-files` does not restore (install follows). cell-contract.md > Parallel-only failures updated.
  evidence: `test_cap7_shell` runs the real snapshot/reset-files scripts against a fake docroot (install-written file kept, post-snapshot edit reverted, missing archive/dir fail); GNU tar is present in the 1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx images.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap7-parallel-browsers.md`
  summary: RESOLVED 2026-11-30 (contract amended with Budi's approval) — the shared reset routine re-checks health `starting`/`unhealthy`/unknown every 3 s for up to 15 s (`gone`/`nohealth` fail at once), and fails the reset when the post-reset `wait-http` ends on 5xx while the first boot's `wait-http` got below 500 (`wait-http: <status> after reset (first boot < 500)`, so `parallel-unconfirmed` / `sequential-reset`); a 5xx the first boot already had stays module evidence. cell-contract.md > Parallel-only failures updated.
  evidence: `test_group_d_reset_routine` (retry to healthy, gone once, unhealthy until window, new 5xx -> parallel-unconfirmed with wait-http#2 gagal, old 5xx -> rerun still runs).

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 (the items this entry left open were closed by the cosmetic-leftovers entry below) — from the CAP-5 review leftovers: (1) `reset-opcache` now verifies the reload — after USR2 it waits up to 10 s until every worker the php-fpm master had before the signal is gone and exactly one php-fpm master is alive (PID may change — flashlight runs `php-fpm -D`, so USR2 re-exec forks a new master; found by the live run), else the phase fails (warm-reset / parallel-unconfirmed / sequential-reset); cell-contract.md > Warm container > Reset per iteration names the wait. (2) the JobStopped-in-Popen orphan keeper window: `_spawn_keeper` defers SIGTERM (`sigterm_deferred`) from mkdir until the Popen handle and `starting` are stored, so the stop path stops that keeper. Still open: warm block not cross-browser, `starting` write OSError after Popen, cosmetic items (ALIVE idle past TTL, stale warm dirs of other owners, log trimming, Code Map line drift).
  evidence: `test_cap7_shell` runs the real reset-opcache script over a fake /proc (reload completes / master re-forks under a new PID / workers stay / php-fpm gone); `test_group_d_keeper_spawn_sigterm` fails without the deferral.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 — ps-run-layer writes `stopped` records (cell-contract.md > Evidence record > Storage, wording sharpened): a child that exits 143/-15 gets `stopped` for every admitted cell it left no result for (the child's per-cell results win); when this run is stopped (`--stop-job`), every admitted version not yet settled gets its records before exit 143 without waiting for its child (`--stop-job` SIGKILLs after JOB_STOP_GRACE) — a future that already finished is reaped normally, so a child that ended just before the stop keeps its real result. Reap and admission are critical sections (`sigterm_deferred`), so a SIGTERM cannot cut a reap between appends or leave an admitted cell outside `running`. Warm: a stop during the pre-iteration check or attach also gives the admitted cell `stopped`; the keeper-wait case keeps its own record.
  evidence: `test_group_e_stopped_records` (real SIGTERM with a child in flight -> one `stopped` record with the claim run_id, no late record; SIGTERM inside the first append -> both engines keep their pass, fails without the deferral); updated `test_e2e_stopped`, warm iteration outcome and run-stopping tests.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap2-cap6-cell-evidence.md`
  summary: RESOLVED 2026-11-30 (contract amended with Budi's approval: sentinel in -o) — before exiting 2, argparse errors included, ps-e2e-run writes `{"status": "input-error"}` to its `-o`; ps-run-layer treats a child exit 2 as an input error only with that sentinel. An exit 2 without it is a `uv run` failure (resolve, cache, permission): the admitted cells get `crash` (output dir kept), queued children still start, no `not-run`, and a warm keeper is not stopped. cell-contract.md > Storage, exit codes and Output name the sentinel; run-phases.md and the ps-run-layer docstring follow.
  evidence: `test_group_e_uv_exit2` (runner), `test_input_error_sentinel` (child: return 2, argparse SystemExit 2, no -o, other exit); a real `uv run` check gave rc 2 + sentinel for a bad `--run-id` and an unknown flag, and rc 2 with no -o file for a uv option error.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap1-tiered-gate.md`
  summary: RESOLVED 2026-11-30 — the bankwire timing report is written to `<psm_reports_dir>/bankwire-e2e-timing.md` (raw data, copied progress logs and the driver/report scripts in `bankwire-e2e-timing/`; the reports dir is gitignored). "Before" ran on `8beb808`, the commit preceding the first tiered-gate script change (merge `5564d84`); the `c460e10` named in the old entry already rejects `--per-version` for layer e2e, so SPEC's before commands cannot run there. Structural criteria hold: the measured warm fix-loop iteration has no `pull`/`bring-up`/`wait-healthy` and only the canary cell; on the clean module 9.1 boots twice, 1.7.8 and 8.1 once; plan ends `done`. Numbers (one run per side): fix-loop iteration 337.6 s -> 212.7 s (-37%); release gate 812.6 s -> 721.1 s, but the before figure is inflated by a 1.7.8 firefox outlier (481 s, 11 inconclusive steps waiting out timeouts) — without it before is ~420 s and the after release gate is ~70% slower, because the cold canary run (286 s) precedes the tier-1 run (435 s) serially and 9.1 boots twice.
  evidence: report sections Ringkasan, Kriteria struktural, Catatan bacaan; per-boot and per-cell phase seconds from START/END (before) and `boot_phases`/`keeper_boot`/`phase_durations` (after).

- source_spec: `_bmad-output/specs/spec-psm-e2e-tiered-gate/SPEC.md`
  summary: RESOLVED 2026-11-30 (see the resolution entry at the end) — Set the numeric wall-clock target from the timing report (SPEC > Success signal) and decide whether the release gate's serial cold canary run + second canary-version boot is acceptable (after ~720 s vs before ~420 s without the outlier); a clean re-measure of the before release gate would firm up the comparison.
  evidence: `bankwire-e2e-timing.md` > Catatan bacaan; SPEC leaves the target open until the report exists.

- source_spec: `_bmad-output/specs/spec-psm-e2e-tiered-gate/SPEC.md`
  summary: RESOLVED 2026-11-30 — numeric wall-clock target set by Budi from the timing report (SPEC > Success signal), design accepted as is (serial cold canary run before the gate, second canary-version boot). Clean re-measure of the before release gate (8beb808, `--jobs 3`): 449.9 s, all six cells pass, 0 inconclusive — the earlier 812.6 s was the 1.7.8 firefox outlier. After release gate 721.1 s is +60% vs that; its `gate` run alone (435.4 s) matches the whole before gate, the difference being the cold canary run (285.7 s). Targets (bankwire, same host, images pulled, fault reverted): warm fix-loop iteration <= 230 s (measured 212.7), full release gate (cold-canary + tier-1 runs) <= 760 s (measured 721.1) — measured + ~5% as a regression bound. Break-even per validation: after wins from 3 fix-loop iterations (271.2 / 124.9 ≈ 2.2).
  evidence: `bankwire-e2e-timing.md` > Ukur ulang release gate before, Target; `bankwire-e2e-timing/remeasure.json`, `before-gate-r2-*.progress.log`.

- source_spec: `_bmad-output/specs/spec-psm-e2e-tiered-gate/cell-contract.md`
  summary: RESOLVED 2026-11-30 — group C, six contract decisions made by Budi one by one (cell-contract.md amended with his approval). (1) Parallel finding left unjudged by `rerun-seq` (its key in the rerun's own `inconclusive`, e.g. failed BO login, or its scenario missing from the rerun's `scenarios_run`, e.g. launch failure): when the rerun has no findings the cell is `inconclusive` `parallel-unconfirmed` (all parallel findings in `parallel_only`, one `rerun-seq: …` errors entry), so the next run is sequential; with rerun findings the cell stays `fail`. Note: `ready` was never wrong here (passing gate-grade needs empty `inconclusive`); the fix is classification — before, such a cell read as `inconclusive-steps` and two in a session ended in `blocked-infra`. (2) Failed set from the latest conclusive (pass/fail) full-scenario record (`ps-plan-layers.failed_set_record`, shared by plan and runner); an inconclusive full record no longer empties it. (3) No contract change: Evidence record > Newest already pins append order within a cell; tests added where append order and `started_at` disagree. (4) Corrupt tail + smoke-only pass stays not-gradeable (no run only to repair the tail; it heals on the next run after the module changes); contract says so. (5) Newest record with `browser_mode: parallel` and reason `crash` (worker) or `launch-error` forces cost-1 `--sequential-browsers` next run, like `parallel-unconfirmed` (`ps-run-layer.sequential_cause`); a whole-child crash (mode null) does not. (6) `WARM_DIR` = `<tmp>/psm-warm-<euid>`; `psm-jobs`/`psm-locks` stay shared (daemon-wide slots).
  evidence: test-ps-e2e-run (`Butir 1` rows, updated rerun-launch row), test-ps-plan-layers (`butir 2/3/4` rows), test-ps-run-layer (CAP-4 runner pick rows with complete records, `test_e2e_cap7_unconfirmed_history` parallel crash/launch-error rows), test-ps-flashlight-run (WARM_DIR per euid); run-phases.md and ps-e2e-run/ps-run-layer docstrings follow.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 (the items this entry left open were closed by the cosmetic-leftovers entry below) — two more CAP-5 review leftovers. (1) Warm block now per version (decided by Budi; cell-contract.md > Plan `e2e_warm` amended): a `warm-reset` or `keeper-start` record in the current session on ANY configured cell of the focus cell's version gives `e2e_warm: false`, since the keeper is per version (lookup by module, version, owner) — before, a deterministic reset failure on V:chromium was retried warm once more when the focus moved to V:firefox. (2) `starting` write failing with OSError after Popen (medium-low #20) was already handled since CAP-5 (one warning line, keeper tracked through the Popen handle, iteration runs once session.json appears); now tested. Still open, cosmetic only: ALIVE idle past TTL, stale/corrupt warm dirs of other owners never cleaned, per-keeper progress/stderr logs never pruned, Code Map line drift; plus the other medium-low items in the review file, all judged non-blocking.
  evidence: test-ps-plan-layers `blok warm per versi` rows; test-ps-run-layer `test_cap5_starting_write_oserror`; run-phases.md Container warm wording.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap5-warm-container.md`
  summary: RESOLVED 2026-11-30 — the cosmetic CAP-5 leftovers (Budi approved the two contract additions). (1) `ALIVE idle` detail: `ttl <n>s left` while the TTL runs, `ttl elapsed, waiting for lease` once it has passed with an iteration holding the lease — never a frozen 0 (`ps-e2e-run.idle_detail`). (2) Warm garbage: every e2e run's Teardown, under `slots.lock`, sweeps `<tmp>/psm-warm-<euid>/` of other sessions' dead keepers (parseable `session.json`/`starting` + `keeper_liveness` dead), and of directories with no parseable file or `<warm-id>.result.json` with no directory only when older than 24 h; `live`/`foreign` and the caller's own session (already judged by its scan) are skipped (`ps-run-layer.sweep_dead_warm`). (3) Keeper logs `<reports>/<module>-e2e-warm-*.{progress,stderr}.log` older than 7 days are deleted at the same point (`prune_keeper_logs`). (4) CAP-5 spec Code Map gets a note that its line numbers are as of writing. Remaining medium-low review items in the review file stay as judged there (non-blocking, mostly spec-wording).
  evidence: test-ps-run-layer `test_cap5_warm_garbage` (sweep matrix, own-session skip, log retention, wired into Teardown with log lines); test-ps-e2e-run `idle_detail` row; cell-contract.md > Warm container, run-phases.md Keeper warm.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-e2e-cap3-failfast-slots.md`
  summary: RESOLVED 2026-11-30 — group B, six slot/admission leftovers, all approved by Budi (cell-contract.md > psm_e2e_slots and Evidence record > Fields amended). B1: `--cleanup-orphans` re-runs at most every 300 s (`CLEANUP_REPEAT`) while a version is still queued. B2: a dead ps-run-layer's claims still count while its Job ID has a live entry (the child still booting). B3: cross-run fairness — a waiting run publishes `slot_wait_since`; a run reserves one slot per live run waiting since earlier (ties by PID; token `reserve:<job>=1`); dead waiters are ignored, so no deadlock. B4: a `not-run` record's `wall_clock` is 0. B5: the daemon count runs before taking `slots.lock`; claims are still read under it, so a stale count only errs high. B6: the count includes `created` and `restarting` containers (`docker ps --filter status=…`, verified on the real daemon that status filters list created containers without `-a`).
  evidence: test-ps-run-layer `test_group_b_slots` (B1–B5, each row fails on the old code); test-ps-flashlight-run daemon_slot_usage row (B6 status filters); run-phases.md Slot sedaemon.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-multistore-question.md`
  summary: RESOLVED 2026-12-04 (prose only: psm-validate SKILL.md #3 + Lapis 3, run-phases.md Fase 2 step 2, adversarial-lens.md > Multistore / prompt line / Gabung stamp, adversarial-checks.md) — psm-validate Lapis 3 judges multistore by the module's `multistore=` decision — lens prompt line (`multistore: ya|tidak|none`), severity (`ya`: unscoped write = error, read/display = warning; `none`: reviewed, capped at warning, message asks to record a decision; `tidak` waives only the absence of shop scoping), `reviewed.multistore` stamp in `<module>-adversarial.json` (explicit `none`; absent key = pre-feature, never matches) forcing a Lapis 3 re-spawn when the decision changes (prose only, no script change), and conditional `id_shop` lines in `_bmad/psm/memory/ecommerce/adversarial-checks.md`. All four behaviors already decided by Budi (memlog r1-q1, r1-q2, r1-q4, r2-q3); round-3 spec draft held a worked shop-scoping definition (see memlog / review run 20261204-131548).
  evidence: split at Budi's request after 3 review rounds (critical/high 23→23→19, spec ~3700 words vs 1600-token target); the validate part (reuse cap, severity, pre-feature files) drove most of the growth and is independently shippable once decision lines exist.

- source_spec: `_bmad-output/implementation-artifacts/spec-psm-multistore-question.md`
  summary: RESOLVED 2026-12-04 (Konteks module step of both skills: effective value binds, scope never changed by an optimization or port) — psm-optimize and psm-cross-version do not read the module's `multistore=` decision, so a cache key or a port can add or drop `id_shop` scoping against it (asking stays out of scope; only honoring the effective value is missing).
  evidence: code review of the implementation diff (Blind Hunter #16, Edge Case Hunter); only psm-scaffold/psm-develop/psm-plan read the decision.

- source_spec: none (party mode 2026-12-08, proposal #8)
  summary: DEFERRED — skip the E2E canary (tier 0) in psm-validate release mode (`--release`) and go straight to all cells. Saves one cold round when the release run is clean; costs a full 9-cell red run when it is not.
  evidence: Decide from real data, not guesswork. Real runs live in another project; per-cell records are already written there to `<psm_reports_dir>/<module>-e2e-<ver>-<browser>.jsonl` (`tier`, `state`, `session`, `wall_clock`, `boot_wall_clock`). Once a few release runs exist, read that folder (read-only) and count: canary fail vs pass in release sessions, minutes saved when the canary failed first, minutes spent on the canary in clean runs. Precondition: that project uses the skills from `main` at or after `042231b` so per-class `failure` lines also land in `<module-path>/.memlog.md`. No script until the count is needed more than once.

- source_spec: none (party mode 2026-12-08, proposal #6)
  summary: DEFERRED — save the page HTML next to the screenshot when an E2E step fails, so `spec`-class failures (wrong selector/route) can be fixed by reading the DOM instead of booting again just to look at the page.
  evidence: Today only PNGs are kept (`_snap` in ps-e2e-run.py). Decide from real-run data: count `class=spec` failure lines in `<module-path>/.memlog.md` of the project where runs happen, and how many needed an extra boot only to inspect the page. Worth it if spec failures are frequent; key snapshots per flashlight image tag so they do not go stale.

- source_spec: none (party mode 2026-12-08, proposal #7)
  summary: DEFERRED — one boot per version shared by Lapis 2, Lapis 5 and Lapis 4 (today each layer boots its own container; only E2E has a warm keeper).
  evidence: Biggest time saving but largest change: touches ps-flashlight-run, ps-scenario-run and ps-e2e-run plus the rule that gate-grade evidence comes from a clean cold boot (reset between layers must be proven equivalent). Decide from real-run data: per-version `boot_wall_clock` in `<psm_reports_dir>/<module>-e2e-*.jsonl` and Lapis 2/5 boot times versus total session time.
