---
title: 'psm-validate E2E: failed-only rerun and scenario prerequisites `requires` (CAP-4)'
type: 'feature'
created: '2026-11-28'
status: 'done'
baseline_commit: '07e43ffc467796e944f675dca868f4cb64ebc122'
review_loop_iteration: 0
context:
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/SPEC.md'
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/cell-contract.md'
  - '{project-root}/_bmad-output/specs/spec-psm-e2e-tiered-gate/tier-matrix.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** In the fix loop, every focus-cell run re-drives the full scenario set, even when the plan already emits `e2e_scenarios: failed-only`, because neither the runner nor the child can narrow the scenarios. Docs say "until CAP-4/5, ignore `failed-only`". Specs also cannot declare which earlier specs set up the state they rely on, so a subset run cannot be made safe.

**Approach:** CAP-4 slice of `SPEC-psm-e2e-tiered-gate`. `cell-contract.md` is authoritative for: Failed-only rerun (CAP-4); Scenario prerequisites (`requires`); Runner > `--scenarios`, Input errors, `RESERVED_PASSTHROUGH`. The plan side (`e2e_scenarios`, `failed_set`, `diverges`) already exists and is not changed. This spec fixes only the slice boundary and interim decisions.

## Boundaries & Constraints

**Always:**
- `discover_scenarios` (`ps-e2e-run.py`) stays the single owner of spec validity. It applies these checks in order: (1) a spec whose effective name (`name`, else the file stem) equals another spec's name or `psm-universal-smoke` is skipped, with one note naming every file that shares the name; (2) `requires` that is not a list of strings, names a missing spec, or names the spec itself → skipped with a note; (3) every spec in a cycle is skipped, with a note naming the cycle; (4) a spec whose prerequisite was skipped is skipped too (transitively, with a note). `psm-universal-smoke` inside `requires` is a valid no-op. It returns authored specs in run order: Kahn's algorithm, always taking the ready spec with the smallest file name.
- Child `ps-e2e-run.py --scenarios <name,...>` is a seed. The child selects the seed, plus transitive `requires`, plus the universal smoke. A seed spec without a `requires` key pulls in every valid spec whose file name sorts before it, plus their prerequisites; `"requires": []` pulls in nothing. This absent-key rule applies only to a seed spec (a pulled-in prerequisite without the key contributes nothing beyond itself) and affects selection only, never run order. The selection is driven in run order: the `discover_scenarios` order (Kahn over declared `requires` only), so a pulled-in spec may run after the seed. If the seed is empty, or any seed name other than `psm-universal-smoke` matches no valid spec, the child runs the full set and writes one progress-log line saying why. Every emitted cell whose `scenario_set` is not null gets `partial`, or `full` when the driven set equals the full set (`[smoke] + every valid spec`).
- `ps-run-layer.py --scenarios-from-failed`: layer `e2e` only, never with `--merge-only`. It needs exactly one cell (`--cells` or `--versions` resolving to more or fewer = exit 2). Before admission it reads that cell's history (`pl.read_history`, valid records only), picks the latest record with `scenario_set: full` (any boot or freshness), and passes `pl.failed_set` of it, sorted, as `--scenarios`. If there is no such record, its failed set is empty, or any name in the failed set contains `,` or has leading or trailing whitespace (such a name cannot round-trip through the comma-separated seed), it passes no `--scenarios` (full run) and logs why on stderr.
- `RESERVED_PASSTHROUGH` gains `--scenarios`, with a minimum prefix of `--sce`, so `--scr…` still reaches `--screenshot-dir`.
- Bankwire specs (`modules/bankwire/tests/e2e/`) get `requires` exactly as in cell-contract.md > Scenario prerequisites.
- Interactive orchestration honours `e2e_scenarios: failed-only` by adding `--scenarios-from-failed`. `e2e_warm` is still ignored until CAP-5. Headless never passes the flag.

**Ask First:** changing any cell-contract.md rule instead of deferring it; changing plan derivation.

**Never:** CAP-5 (keeper, `--warm`, `--use-warm`, warm reset, `keeper_boot`, warm reserved flags); `stopped` records; changes to plan or aggregate logic; a partial record that is ever gate-grade.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Bankwire seed | `--scenarios bankwire-checkout-with-bank` | smoke, bo-activate, bo-allow, checkout-empty-banks, checkout-with-bank (admin-config-reachable left out) → `partial` | — |
| Leaf seed | `--scenarios bankwire-bo-activate-indonesia` | smoke + that spec; `partial` | — |
| No `requires` | `a.json` requires `c`, `b.json` without `requires`, `c.json`; seed `b` | selection smoke + `a` + `b` + `c`; run order smoke, `b`, `c`, `a` (same as the full run's order); `full` | — |
| Reverse file order | `a.json` requires `b` | `b` runs before `a` | — |
| Unknown seed | seed `ghost` | full set, progress-log line, `full` | — |
| Smoke only seed | seed `psm-universal-smoke` | smoke only; `partial` when at least one valid authored spec exists, else `full` (the driven set then equals the full set) | — |
| Invalid `requires` | not a list / unknown name / self / cycle / duplicate name / dependent of a skipped spec | skipped, each with a note; the plan's `e2e_scenario_notes` shows it | — |
| Runner resolve | latest full record has findings in `X`, inconclusive in `Y` | child gets `--scenarios X,Y` | — |
| Runner fallback | no full record, empty failed set, or a failed name containing `,` or with leading/trailing whitespace | no `--scenarios`, stderr reason | — |
| Bad runner input | `--scenarios-from-failed` with 2 cells / 0 cells, another layer, `--merge-only`; `-- --scenarios x` / `-- --sce x` | — | exit 2 |

</frozen-after-approval>

## Code Map

- `.claude/skills/psm-validate/scripts/ps-e2e-run.py` -- `discover_scenarios` (validity, run order), new selection helper, `main` (`--scenarios`, computes the `scenario_set` value), `run_one_version` (stamps it, Design Notes > `scenario_set` stamping), module docstring (spec format)
- `.claude/skills/psm-validate/scripts/ps-run-layer.py` -- `main` flag check, `_e2e_input` (single-cell rule), `run_e2e` (failed-set resolve, Design Notes > Fallback reporting), `_SlotRun.__init__` base child cmd, `RESERVED_PASSTHROUGH`/`RESERVED_MIN_PREFIX`, docstring
- `.claude/skills/psm-validate/scripts/ps-plan-layers.py` -- reuse only: `read_history`, `history_path`, `_newest`, `failed_set`
- `modules/bankwire/tests/e2e/*.json` -- add `requires`
- `.claude/skills/psm-validate/SKILL.md` (intro paragraph's history-read exception, Lapis 4 paragraph), `references/run-phases.md` ("Run E2E = persis plan" interim, "Hasil run", "Tinjauan visual", the Fase 1 E2E command) -- drop the "ignore failed-only" interim, document `--scenarios-from-failed` and the visual-review scope
- `.claude/skills/psm-validate/references/e2e-quickstart.md` -- document `requires` (it has no interim to drop)

## Tasks & Acceptance

**Execution:**
- [x] `.claude/skills/psm-validate/scripts/ps-e2e-run.py` -- add `requires` validation and Kahn ordering to `discover_scenarios` (Design Notes), add `select_scenarios(authored, seed)` (shape in Design Notes > Selection), add `--scenarios`, stamp `scenario_set`, update the docstring -- the single owner of validity, so the plan's pre-pass notes stay correct
- [x] `.claude/skills/psm-validate/scripts/ps-run-layer.py` -- add `--scenarios-from-failed` (input errors, resolve from history, append `--scenarios=<joined>` as one token to the base cmd), reserve `--scenarios`, update the docstring -- the runner owns history reads; the child never reads history
- [x] `modules/bankwire/tests/e2e/*.json` -- add `requires` per contract; in the `description` text, replace the file-name-order sentences ("Nama file diawali 'bo-' supaya urut sebelum skenario checkout-* (skenario dijalankan berurutan nama file dalam satu browser context)." in `bo-setup-country.json`; "Nama file urut sesudah bo-setup-country dan sebelum checkout-*." in `bo-setup-payment-country.json`) with one sentence each saying the order now comes from `requires` (file name only breaks ties); no step changes -- live-test fixture; the old sentences would lie once `requires` decides order
- [x] `.claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py`, `tests/test-ps-run-layer.py`, `tests/test-ps-plan-layers.py` -- cover every matrix row and every rule in Design Notes; existing assertions are not modified.
  - **Invalid requires** — The "Invalid requires" row's notes are tested on `discover_scenarios` in test-ps-e2e-run.py; its plan half is one test-ps-plan-layers.py CLI case, like the existing `typo.json` case, where a two-spec cycle's notes appear in the pre-pass `e2e_scenario_notes`.
  - **Plan (AC c)** — test-ps-plan-layers.py also gets the AC (c) cases: the non-canary step is already checked by "promote: partial pass juga mempromosikan (cold-version)"; add one new check beside it on the same history asserting `cold-version` with `e2e_scenarios: full` and `e2e_warm` false; add the canary cold full fail then canary `partial` pass → `cold-canary`, and the canary plus another cell of the canary version failing in one run (canary the focus cell), then a canary `partial` pass → cold full `focus` on the canary.
  - **discover_scenarios / select_scenarios cases** — test-ps-e2e-run.py also covers:
    - a `not-run` cell keeps `scenario_set: null` on a partial run
    - a no-expect spec with an invalid `requires` carries only its skip note
    - a cycle member that also requires a check-(2)-skipped spec gets the cycle note
    - a spec with two skipped prerequisites names both in `requires` order
    - two interleaved cycles (`a`↔`c`, `b`↔`d`) give notes in file order `a`, `b`, `c`, `d`
    - a `requires` entry equal to another spec's stem gets the check-(2) note
    - `--scenarios=` (empty) falls back
    - `scenario_sources` on a partial run
    - a check-(1) collision between a stem-only `foo.json` and a `bar.json` with `"name": "foo"`
    - `"requires": ["psm-universal-smoke"]` while another file's effective name is `psm-universal-smoke` (dependent survives, that file gets its check-(1) note)
    - a non-object JSON file (top-level list) named in another spec's `requires` by its stem (check-(4) note, no crash)
    - one spec with two missing entries and a self entry (one check-(2) note naming all three)
    - a seed equal to the bankwire stem `bo-setup-country` (fallback, `unknown` reason, `full`)
    - an unknown fragment containing `\n` (exactly one `select-scenarios` progress call, whose detail holds the `repr()` form and no raw `\n` or `\r`)
    - seed `psm-universal-smoke,ghost` (fallback, reason names only `'ghost'`)
  - **Harnesses** — Harnesses (all in test-ps-e2e-run.py, including the bankwire real-spec and "Bankwire seed" tests): `select_scenarios` and `discover_scenarios` are called directly; stamping cases (`partial` on every `_new_cell` cell kind, `not-run` stays null) use `_rov(..., scenario_set="partial")`; `main`-level rows ("Bankwire seed", "No `requires`", "Unknown seed", "Smoke only seed", the empty seed) use `_main` extended with an optional `specs` argument (file name → JSON, written instead of the default `broken.json`; existing calls unchanged), whose `fake_rov` records the names of the `scenarios` it receives and its `scenario_set` keyword (when `specs` is given, `_main` also keeps its captured stderr text in `seen["stderr"]`, so the existing exit-2 `not seen` checks still hold; fallback cases patch `mod.fl.progress` to record its calls); that names list is the expected `scenarios_run` (`_fill_cell` copies it, already covered).
  - **Runner argv form** — The "Runner resolve" row is asserted in the single-token form `--scenarios=X,Y` (names sorted); the matrix's `--scenarios X,Y` is notation, not argv shape.
  - **Runner pick** — test-ps-run-layer.py also pins the pick: after a full fail {X}, a newer `partial` fail {Z}, a newer runner-built `crash` record (`scenario_set: null`), or a `source_fingerprint` on the full fail that differs from the current one still gives `--scenarios=X`; a newer full pass gives no `--scenarios`; a latest full fail whose failed set is {X, `a,b`}, or {X, ` a`} (leading space), or {X, `a `} (trailing space) gives no `--scenarios` and one stderr reason line.
    - Also (item 26 lock, party-mode 2026-11-29): after a full `fail` {X}, a newer full-scenario record with an empty failed set (e.g. an `inconclusive` boot failure stamped `full`) gives no `--scenarios` (full run, stderr reason) — this pins today's contract rule (latest full record, any state); see deferred-work.
  - **Exact values** — Exact values: the "Bankwire seed" row expects `scenarios_run` = `['psm-universal-smoke', 'bankwire-bo-activate-indonesia', 'bankwire-bo-allow-indonesia-payment', 'bankwire-checkout-empty-banks-safe', 'bankwire-checkout-with-bank']` (`bankwire-admin-modules-reachable`, file `admin-config-reachable.json`, left out). The "No `requires`" row (`a.json` `"requires": ["c"]`, `b.json` without the key, `c.json` `"requires": []`, seed `b`) expects `select_scenarios` to return `[b, c, a]` (by name) with no fallback reason and `scenarios_run` = `['psm-universal-smoke', 'b', 'c', 'a']`, identical to the full run's order, stamped `full`; a second case seeds `a` (with `c.json` changed to have no `requires` key) and expects `[c, a]` only, proving the absent-key rule does not apply to a pulled-in prerequisite.
  - **Bad runner input** — The "Bad runner input" row's "0 cells" is already rejected by today's empty `--cells`/`--versions` errors (no new test); the new "more than one cell" rule is tested with `--cells V:chromium+firefox` and with `--versions V` when two browsers are configured.
  - **Bankwire real spec** — Bankwire real-spec test: copy `modules/bankwire/tests/e2e` into a plain (non-git) temp module dir, as `tests/live` does, so `deleted_specs` returns nothing; assert no notes and source order `admin-config-reachable.json`, `bo-setup-country.json`, `bo-setup-payment-country.json`, `checkout-empty-banks.json`, `checkout-with-bank.json` (today's order)
- [x] `SKILL.md`, `references/run-phases.md` -- update the docs.
  - **SKILL.md Lapis 4** — SKILL.md Lapis 4: replace only the clause "sampai CAP-4/5 selalu dingin & skenario penuh, `e2e_warm`/`failed-only` diabaikan" with: always cold (`e2e_warm` ignored until CAP-5), full scenarios unless `e2e_scenarios: failed-only`, which adds `--scenarios-from-failed` (when: run-phases.md); no CAP-7 or consequence text is copied there.
  - **run-phases.md interim** — run-phases.md: rewrite the whole interim paragraph ("Interim sampai CAP-4/5 …"): keep "`e2e_warm` ignored until CAP-5, every run cold" and the CAP-7 clause ("satu boot per versi — browser paralel … biaya 1 (Slot sedaemon, di bawah)"); qualify "skenario penuh" as "unless `e2e_scenarios: failed-only`"; drop "`failed-only` diabaikan"; narrow its consequence ("pass dingin penuh di loop perbaikan sudah membersihkan sel gagal: `cold-version` terlewati …") to cold `full` passes (no failed-only, or a failed-only call stamped `full`), which still behave so; and say that `e2e_scenarios: failed-only` adds `--scenarios-from-failed`: the Fase 1 E2E command in run-phases.md and the `ps-run-layer.py --layer e2e` command in SKILL.md Lapis 4 gain `[--scenarios-from-failed]` (only when the plan's `e2e_scenarios` is `failed-only`, interactive only; it is a ps-run-layer flag, so always before `--`); after a failed-only `partial` pass the plan never derives `done`, `gate` or `failed-only` for that cell; unless a `blocked-*` step applies (`blocked-infra`, `blocked-by-scope`, which take precedence as today), the next step is a cold full run: `cold-version` (focus cell not the canary), `cold-canary` (focus cell is the canary, no other cell failing), or a cold full `focus` on the canary (another cell still failing).
  - **Visual review** — Visual review (SKILL.md Lapis 4, run-phases.md "Tinjauan visual"): this is SPEC.md's Constraint "only cold full-scenario runs" (today's docs already read tier-matrix.md > Visual review this way, `focus` runs included). `--screenshot-dir` is still passed on every interactive call, but only appended driven cells whose newest record has `boot: cold` and `scenario_set: full` are reviewed; `partial` cells are never reviewed, and a `--scenarios-from-failed` call stamped `full` (fallback, or a selection equal to the full set) is an ordinary cold full run and is reviewed.
  - **History-read exception** — Widen the history-read exception everywhere it is stated (SKILL.md intro paragraph "kecuali satu pengecualian sah" and Lapis 4 "satu-satunya baca histori yang sah"; run-phases.md "Hasil run" and "Tinjauan visual") from the newest line's `screenshots` to its `screenshots`, `boot` and `scenario_set`
- [x] `references/e2e-quickstart.md` -- it has no failed-only interim; document the `requires` field (format, the absent-key and `[]` rules, run order) in its section "Format spec skenario (`<module>/tests/e2e/*.json`)", with bankwire `checkout-with-bank.json` as the example (cell-contract.md > Docs to update). Also extend both skip-reason lists ("Spec tak valid (JSON rusak / tanpa `steps` / aksi tak dikenal) dilewati dengan catatan" and the "Jangan percaya `overall pass` saja" check (2) "isi = spec dilewati: …") with the new reasons: duplicate or reserved name (`psm-universal-smoke`), invalid `requires`, cycle, skipped prerequisite; and qualify check (1) there (`scenario_sources` lists every expected scenario) as applying to full runs, since a `--scenarios` run lists only the driven specs

**Acceptance Criteria:**
- Given a focus cell whose latest full record failed scenario X, and X's selection is not the full set, when the orchestrator runs `--cells V:b --tier 0 --scenarios-from-failed`, then: (a) in `test-ps-run-layer.py`, the fake child's argv has exactly one element starting with `--scenarios`, and it equals `--scenarios=X` (read with a new helper for `--flag=value` tokens; `E2EChild.arg` reads only the token after a flag); without `--scenarios-from-failed`, and on the no-full-record fallback, no argv element starts with `--scenarios`; the appended record's `scenario_set` is copied verbatim from the child (pass-through check: the fake child emits `partial` when its argv has a `--scenarios=` token); (b) in `test-ps-e2e-run.py`, with an X that declares `requires`, `select_scenarios` returns exactly X plus its transitive declared `requires`, filtered from the run order (so every prerequisite precedes X), and a cell stamped from it has `scenario_set: partial` and `scenarios_run` = smoke + that list; (c) in `test-ps-plan-layers.py`, with that `partial` pass appended after the cold full fail, the next plan's step is a cold full run with `e2e_scenarios: full`, never `done`, `gate` or `failed-only`: `cold-version` when the focus cell is not the canary; `cold-canary` when it is the canary and no other cell is failing; a cold full `focus` on the canary (`e2e_warm` false, `e2e_focus_recorded_failure` false) when it is the canary and another cell is still failing.
- Given every existing test suite (the Verification commands), when it is run after the change, then all pass unchanged.

## Spec Change Log

## Design Notes

Kahn ordering with a smallest-file-name tie-break: keep a heap of `(file_name, spec)` for ready specs (indegree 0), pop the smallest, then decrement its dependents. Cycle detection reuses the same pass: the specs left with indegree > 0 are in a cycle or depend on one.

- **File name** (tie-break and "sorts before"): the full basename including `.json`, compared as a Python `str`, the same order as today's `sorted(e2e_dir.glob("*.json"))`.
- **Check universe**: today's per-file checks (parse, `steps` list, unknown action) run first; only specs that pass them take part in checks (1)-(4). Effective name, the same rule for dropped and surviving files: `name` when the file's content is a JSON object whose `name` is a non-empty string, else the file stem (a file that could not be read or parsed, or whose content is not a JSON object, has its stem). Check (1) compares effective names on both sides, among the specs that passed the per-file checks: stem-only `foo.json` and `bar.json` with `"name": "foo"` share the name `foo`. Each `requires` list is cleaned (Field values) before any entry is resolved, so a `psm-universal-smoke` entry is always a no-op, even when a file claims that name (that file still gets its check-(1) note). Entries are resolved once, before checks (2)-(4), against the specs that passed the per-file checks and check (1) ("surviving"; every other file is "dropped"); a target later skipped by (2)-(4) only removes the edge, and its dependent is handled by check (3) or (4). A cleaned entry resolves to the surviving spec with that effective name. If it matches only a dropped file's effective name, the spec gets the check-(4) "prerequisite skipped" note. If it matches no file's effective name, it gets the check-(2) "names a missing spec" note. Resolution is by effective name only: an entry equal to the file stem of a spec whose `name` differs matches nothing and gets the check-(2) note. Edges to skipped specs never enter the Kahn graph; their dependents are skipped by check (4).
- **Precedence**: each skipped spec gets exactly one note, from the first check that skips it, in the order per-file, (1), (2), (3), (4). Kahn and Tarjan run over the specs that survive checks (1) and (2), with edges only between them, so a cycle member is skipped by check (3) even when it also requires a spec skipped earlier. Check (4) then skips, transitively, every remaining spec with a direct prerequisite skipped by any check (including a `requires` entry that matches only a dropped file). The returned run order is the Kahn order with every skipped spec removed (the same as Kahn over the survivors alone, because a skipped spec never unblocks a survivor).
- **Field values**: a `name` that is present but not a non-empty string counts as absent (effective name = file stem). An absent `requires` is detected with `'requires' not in data`; a present `requires` with any value other than a list of strings (including `null`) fails check (2). Before any entry is resolved and before the graph is built, `psm-universal-smoke` entries are removed and duplicate entries collapsed, keeping the first occurrence (this is the "cleaned list", in declaration order); `""` is "names a missing spec".
- **Cycles**: split the Kahn leftovers into strongly connected components (Tarjan) over the leftover subgraph. Every member of a component with two or more specs gets a cycle note naming the component's files in file-name order; every other leftover gets the "prerequisite skipped" note (self-reference is already check (2)).
- **Notes**: one note per skipped spec, except check (1), which writes one note per shared name listing its files in file-name order. Order: deleted-spec notes, today's per-file notes in file order, then the notes of checks (1), (2), (3), (4) in that order. Within each group the notes are sorted by file name: check (1) by the first file of the shared name, checks (2)-(4) by the skipped spec's own file (so interleaved cycles interleave their member notes). Wording follows today's style, `<file>: <reason> — dilewati`; a check-(1) note starts with all its files joined by `, `. A check-(4) note names every skipped direct prerequisite by effective name, in the spec's cleaned `requires` order, joined with `, ` (never iterate a set). A check-(2) note gives one reason: when `requires` is not a list of strings, `requires bukan list string`; otherwise it names every offending entry (missing, `""` or self), each rendered with `repr()`, in the spec's cleaned `requires` order, joined with `, `, e.g. `<file>: requires menyebut spec yang tak ada atau dirinya sendiri ('ghost1', 'self', 'ghost2') — dilewati`. Today's "tak ada aksi expect_* … (tetap dijalankan)" note is kept only for a spec that survives checks (1)-(4), in its file-order slot among the per-file notes; a spec that one of them skips carries only its skip note.
- **Selection**: found dicts gain `requires` (`None` when the key is absent, else the cleaned list). `select_scenarios(authored, seed: str)` takes the raw `--scenarios` value and owns the parsing and the fallback reasons; `main` calls it only when `--scenarios` was given (`args.scenarios is not None`), so an absent flag selects nothing and logs nothing, while `--scenarios=` (empty string) is the empty-seed fallback. It returns `(selected authored specs in run order, None)`, filtering `authored` (already in run order) and never reordering it; only a seed spec's `requires is None` triggers the earlier-file-name rule, while a pulled-in spec contributes only its declared `requires`, or `(authored, "<reason>")` on a fallback; the smoke is not in the list, `main` prepends it as today. Seed parsing: split on `,`, strip each fragment, drop empty fragments, dedupe; nothing left = empty seed (fallback). A `psm-universal-smoke` fragment counts toward a non-empty seed, matches the smoke `main` always prepends, and is never unmatched or named in the reason: seed `psm-universal-smoke` alone returns `([], None)`; `psm-universal-smoke,ghost` falls back with `unknown: 'ghost'`. A fragment matches only a valid spec's effective name, as `requires` entries do: a file stem whose spec has a different `name` (bankwire `bo-setup-country`) matches nothing and triggers the fallback. A failed spec `name` containing `,` or leading or trailing whitespace never reaches the child: the runner falls back to a full run instead (Fallback reporting), so the child's seed parsing only ever sees names that round-trip. The runner passes the value as one argv token, `--scenarios=<joined>`, so a name starting with `-` reaches the child intact.
- **`scenario_set` stamping**: "driven set" means the set selected for the run (the same for every version), not what a cell actually ran. Plumbing: `run_one_version(..., scenario_set="full")` takes it as a keyword (default `full`, so existing `_rov` and `_main` calls are unchanged; `main` passes the computed value) and, after `_run_one_version_inner` returns, sets it on every cell whose `scenario_set` is not null; `_new_cell` is unchanged. Every cell built from `_new_cell` (driven, boot or install failure, launch error, `crash`, `sequential-reset` and `parallel-unconfirmed` cells) carries `partial` or `full` from it. `not-run` cells from `_not_run_cell` keep `scenario_set: null` as today, so they never become the runner's or the plan's "latest full record"; confirmation passes (`rerun-seq`, BO-login fallback) and the sequential fallback drive the same selected list.
- **`scenario_sources`** (child result): `["builtin:psm-universal-smoke"]` plus the `source` of every spec in the driven list (the selection, or every valid spec when there is no `--scenarios` or on a fallback), in run order. The partial-run test asserts it.
- **Fallback reporting**: the child writes, once per process right after discovery, one progress line `fl.progress("END", "select-scenarios", "fallback-full: <reason>")` (version `-`; token grammar unchanged) and the same reason once on stderr. `<reason>` is `empty seed`, or `unknown: <frag>, <frag>` naming every unmatched fragment in seed order, each rendered with `repr()` so a newline or control character never splits the line. The reason never goes into `scenario_notes`, `browser_notes`, `errors` or any other record or result field, because a non-empty `scenario_notes` would make the fallback full pass not passing. Runner: the resolve runs in `run_e2e` after the `docker_available()` skip and before `_SlotRun` is built, using `run_e2e`'s `module_name` (`Path(args.module).resolve().name`) for `pl.history_path`; `_e2e_input` only adds the single-cell input error, so a run that exits 2 or is skipped never reads history and writes no fallback line. A failed set holding a name that contains `,` or has leading or trailing whitespace is a fallback: one stderr line naming every such name with `repr()`. `pl.PlanInputError` from `read_history` is a fallback too (no `--scenarios`, one stderr line naming the path and the reason, like `_SlotRun._unconfirmed_versions`); a corrupt tail changes nothing (valid records only, as the plan reads them).

## Verification

**Commands:**
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-run-layer.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-plan-layers.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-aggregate.py` -- expected: `SEMUA TEST LOLOS` (reads `discover_scenarios` notes; partial records stay not `ready`)
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-flashlight-run.py` -- expected: `SEMUA TEST LOLOS` (parses the `RESERVED_PASSTHROUGH` source text)
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-scenario-run.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/test-ps-static-scan.py` -- expected: `SEMUA TEST LOLOS`
- `uv run .claude/skills/psm-validate/scripts/tests/live/test-cap7-live.py` -- expected: exit 0 (prints `SKIPPED: <reason>` without Docker, both browsers and the local images; the bankwire fixture now declares `requires`)

## Suggested Review Order

**Validity and run order (entry point)**

- Single owner of validity: per-file, then checks (1)–(4), then Kahn ordering.
  [`ps-e2e-run.py:503`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L503)

- Kahn heap with file name as the tie-break, so specs without `requires` keep the old order.
  [`ps-e2e-run.py:625`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L625)

- Iterative Tarjan over the Kahn leftovers marks only real cycle members; dependents become check (4).
  [`ps-e2e-run.py:459`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L459)

**Seed selection in the child**

- Seed + transitive requires + smoke; absent-key rule only for the seed (r1-q1).
  [`ps-e2e-run.py:681`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L681)

- `main` resolves `--scenarios`; fallback-full writes one progress line plus stderr.
  [`ps-e2e-run.py:2446`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2446)

- `scenario_set` stamped after the inner run; `not-run` cells stay null.
  [`ps-e2e-run.py:2076`](../../.claude/skills/psm-validate/scripts/ps-e2e-run.py#L2076)

**Runner: failed set from history**

- Latest `full` record → sorted failed set; every fallback logs exactly one reason.
  [`ps-run-layer.py:992`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L992)

- One `--scenarios=<seed>` token, so names starting with `-` reach the child intact.
  [`ps-run-layer.py:1068`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L1068)

- Single-cell rule: more or fewer than one cell = exit 2.
  [`ps-run-layer.py:957`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L957)

- `--scenarios` reserved from `--sce` so passthrough cannot inject a seed.
  [`ps-run-layer.py:170`](../../.claude/skills/psm-validate/scripts/ps-run-layer.py#L170)

**Fixtures and docs**

- Bankwire declares prerequisites per the contract; order no longer depends on file names.
  [`checkout-with-bank.json:3`](../../modules/bankwire/tests/e2e/checkout-with-bank.json#L3)

- Format and rules for `requires`, plus the new skip reasons.
  [`e2e-quickstart.md:130`](../../.claude/skills/psm-validate/references/e2e-quickstart.md#L130)

- When the orchestrator adds `--scenarios-from-failed`; visual review only on cold full runs.
  [`run-phases.md:159`](../../.claude/skills/psm-validate/references/run-phases.md#L159)

- Lapis 4: the flag, and the history-read exception widened to `boot`/`scenario_set`.
  [`SKILL.md:47`](../../.claude/skills/psm-validate/SKILL.md#L47)

- Contract clarification from decision r1-q1 (absent key = seed only, selection only).
  [`cell-contract.md:86`](../specs/spec-psm-e2e-tiered-gate/cell-contract.md#L86)

**Tests**

- Discover: matrix of checks (1)–(4), Kahn order, non-UTF-8 file (step-04 patch).
  [`test-ps-e2e-run.py:1674`](../../.claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py#L1674)

- Selection, `main` fallback, and stamping.
  [`test-ps-e2e-run.py:1825`](../../.claude/skills/psm-validate/scripts/tests/test-ps-e2e-run.py#L1825)

- Runner pick (item-26 lock), argv form, comma/whitespace fallback.
  [`test-ps-run-layer.py:2633`](../../.claude/skills/psm-validate/scripts/tests/test-ps-run-layer.py#L2633)

- AC (c): a partial pass after a cold full fail never closes the gate.
  [`test-ps-plan-layers.py:737`](../../.claude/skills/psm-validate/scripts/tests/test-ps-plan-layers.py#L737)
