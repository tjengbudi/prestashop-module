# Review: psm knowledge-base seed (commit 673b76e)

Targets: `.claude/skills/psm-agent-expert` (five lenses), `.claude/skills/bmod-psm` (architecture and determinism lenses), and an independent code read of `seed-kb.py`, `install-psm.py` and their tests. Advice, not a gate. Nothing below has been applied.

## Verdict per lens

- **psm-agent-expert / architecture**: routes carved well, every named file and script resolves, including the new seed route. Debt is pre-existing: references read sibling skills through `<skills-dir>`.
- **psm-agent-expert / determinism**: mostly sound; five places where prose claims or redoes script work, two of them new.
- **psm-agent-expert / leanness**: trim advised; `maintain-knowledge.md` is larger than the entry and carries manual-seeding residue.
- **psm-agent-expert / customization**: fails the lens bar on pre-existing wiring (`customize.toml` never resolved); nothing from this commit.
- **psm-agent-expert / trigger**: description well-formed; three of four capabilities have no phrase (pre-existing).
- **bmod-psm / architecture**: record structure sound, including the seed shipped through `scripts`; two findings in seed content.
- **bmod-psm / determinism**: boundary sound; four places report a known-bad state as exit 0 (one new).
- **Code read**: classify-and-copy logic holds and never destroys user content without a backup; installer ordering and non-atomic writes are real defects.

## Findings introduced or touched by 673b76e

### High

1. **A stale placed seed downgrades the knowledge base** — `seed-kb.py:73-74`, `install-psm.py:435-439`. The installer seeds from the repo checkout; `_bmad/psm/scripts/kb-seed/` is refreshed only when setup runs. If setup did not run (pending question, failed migration), the hinted `_bmad/psm/scripts/seed-kb.py` sees untouched files as `updated` and overwrites them with the older seed. Reproduced.
   Fix: let `updated` only move forward (keep earlier seed hashes in the manifest and skip a seed that matches one), and seed after setup.
2. **Prose offers a per-file `--replace` the script does not have** — `maintain-knowledge.md:42`. `--replace` overwrites every `local` file, so consent for one file replaces all of them.
   Fix: add `--only <rel>` (repeatable, exit 2 on a path outside the seed) with a test, and name it in the prose.
3. **The seed ships one machine's state and a stale tag map** — `kb-seed/tech/flashlight.md:5-13,31,33,35`, `kb-seed/tech/cross-version-patterns.md:36,52`. "Status lokal: Docker terpasang, image lokal tersedia", a pull date and digest, and `9.1=9.1.4-nginx` while `bmod.toml` defaults say `9.1=9.1.5-nginx,9.2=9.2.1-nginx`. Every project would read this as true of itself.
   Fix: keep only what holds for every project (tag scheme, ENV keys, measured PHP runtimes, BO-token trap); point at config key `psm_flashlight_tag_map`; drop local status and the note about psm-validate's own docs.
4. **Seeding pre-creates `_bmad/`, so BMad no longer sees a first install** — `install-psm.py:436`, `seed-kb.py:98,120-123`. On a fresh project with questions pending, setup later reports `repaired` instead of `created` and the first-run close is skipped. Standalone, any existing folder is seeded and reported as success. Reproduced.
   Fix: seed after setup and exit 2 when `<root>/_bmad` is absent; on a first install the agent fills the knowledge base from the placed seed.
5. **An interrupted write leaves a truncated file that is then treated as a user edit** — `seed-kb.py:119-128`. `write_bytes` truncates in place and the manifest is written last; the rerun reports the file as `local` forever. Reproduced.
   Fix: write to a temp file and rename.
6. **Seed files carry paths into member skills** — `kb-seed/tech/cross-version-patterns.md:3`, `validator-rules.md:3`, `flashlight.md:25,33`. Hardcoded `{project-root}/.claude/skills/psm-…` and a bare `scripts/ps-flashlight-run.py`. (Lens: high. The installer always installs to `.claude/skills`, so these resolve today.)
   Fix: name the owning skill instead of a path; optionally fail `test_shipped_seed` on `.claude/skills/` in seed text.
7. **Entry knowledge-base paragraph mixes five topics and two different exceptions** — `SKILL.md:47`. Reach of "Isi `projects/` dikecualikan" is ambiguous; the one activation action sits after "Lalu buka percakapan".
   Fix: one sentence on lazy loading that points at the reference, and a separate activation line for the prefs read.

### Medium

8. **An unreadable manifest is swallowed and pristine files are reported as locally edited** — `seed-kb.py:48-53`. Exit 0, no field says the manifest could not be read; the installer blames the user's edits.
   Fix: return `{}` only when the file is absent; otherwise exit 1 or add `"manifest": "unreadable"` with the reason.
9. **Exit 1 does not mean nothing was written; an unreadable destination raises a traceback** — `seed-kb.py:24` vs `:126-128`, `:70`. The docstring holds only for the plan-time path.
   Fix: reword or split the exit code; catch `OSError` in the plan phase.
10. **"After the finding enters the seed" is not something a session can check** — `maintain-knowledge.md:42`. The marker is free text and the script reports only `local`.
    Fix: state the observable condition (the placed seed copy already contains the marked finding), or have `--dry-run` return a per-file comparison.
11. **"Bukan bagian bibit" passages are residue of manual seeding** — `maintain-knowledge.md:29-36,48`. The script copies only `kb-seed/`, so these no longer prevent an action.
    Fix: one sentence listing what the agent leaves alone and why.
12. **`<skills-dir>` lost its hint and contradicts its use** — `maintain-knowledge.md:29`. Defined as "direktori install skill ini", used as the parent folder.
    Fix: write the skill's own assets as bare paths (`assets/ui-standards.md`).
13. **Test gaps** — `test-seed-kb.py`, `tests/test-install-psm.py`. Removing the symlink guards, the write-failure handler, or manifest retention leaves every test passing; no installer case starts without `_bmad/` or covers setup not running after a seed update.
    Fix: add those cases together with the fixes above.

### Low

14. **A file the user deleted on purpose comes back on every run** — `seed-kb.py:67-69`. Matches the docstring; the manifest could tell "deleted" from "never seeded".
    Fix: skip and report files that have a manifest entry but are gone, or document it.
15. **A seed file removed or renamed in a later release is orphaned** — `seed-kb.py:60,110`. Never reported.
    Fix: report files whose manifest hash still matches but which left the seed.
16. **Success reported as failure when stdout cannot encode the project path** — `seed-kb.py:129-131`. Files are written, then `print` raises on a non-ANSI path (Windows pipe).
    Fix: `ensure_ascii=True` for the JSON (also `migrate-config.py:242`).
17. **Seed-script mechanics restated from its help text** — `maintain-knowledge.md:25`.
    Fix: keep the two judgment clauses (tell Budi about `local`; `--replace` only with consent).
18. **`--dry-run --replace` prints a backup path that is never created** — `seed-kb.py`. Cosmetic.
    Fix: return `null` on a dry run.

## Pre-existing findings (not touched by 673b76e)

### High

19. **References read files inside sibling skills through `<skills-dir>`** — `answer-technical.md:5`, `brainstorm-ecommerce.md:5`, `route-workflow.md:17`, `maintain-knowledge.md:32`. Fix: read shared knowledge from a module location (`_bmad/psm/scripts/` or the seeded KB).
20. **`customize.toml` advertises overrides that activation never resolves** — `psm-agent-expert/SKILL.md:14-36`, `customize.toml`. Fix: wire `resolve_customization.py` and `{agent.*}`, or say in the file that only the roster reads name, title and icon.
21. **`[agent]` carries unlisted keys nothing reads** (`code`, `description`, `agent_type`) — `customize.toml:14,18,19`. Fix: delete them.
22. **`--graceful` turns an unreadable config into `config_missing: true` and drops the reason** — `resolve-psm-config.py:99-100,173-178`. Fix: exit 1 with the resolver's stderr, or emit `config_error`.
23. **Unmigrated legacy config is a stderr warning with exit 0 and defaults on stdout** — `resolve-psm-config.py:179-182`, reached from `write-agent-rules.py:280`. Fix: make the state machine-visible and have `write-agent-rules.py` refuse.
24. **Unrecognized `psm_multistore_default` is coerced to `tidak` with exit 0** — `resolve-psm-config.py:116-133`, `migrate-config.py:167-168`. Fix: exit 1 naming the accepted words, or return a `warnings` field.

### Medium

25. **Module-wide standards live in one member's `assets/`** — `assets/ui-standards.md`, `assets/js-libraries.md`. Fix: ship them in the `bmod-psm` `scripts` list.
26. **`safe-stop.md` names job flags without the command that takes them** — `bmod-psm/scripts/safe-stop.md`. Fix: name the `psm-validate` skill's job rules.
27. **Every activation scans `AGENTS.md` for a marker `write-agent-rules.py` already evaluates** — `SKILL.md:36`. Fix: read the state from a script field.
28. **Q&A reads the raw 19 KB ruleset and applies `affects` by hand** — `answer-technical.md:5`. Fix: a lookup mode beside the existing matcher.
29. **Second code path when `_bmad/` is not set up** — `SKILL.md:36-40`. Fix: offer `/bmad setup psm`, or take defaults only from the `--graceful` JSON.
30. **Agent description has no phrase for three of four capabilities** — `SKILL.md` frontmatter. Fix: add one phrase each and confirm with a trigger eval.
31. **`migrate-config.py` deletes the v6 config without reporting its unknown keys** — `migrate-config.py:161-202`. Fix: compute `unknown` over both sources.
32. **`memlog.py` has no test and declares `>=3.8`** — `bmod-psm/scripts/memlog.py`. Fix: add `test-memlog.py`; raise the floor.
33. **Leanness, medium**: activation paragraph carries three topics (`SKILL.md:36`); directory tree copies a folder listing (`maintain-knowledge.md:5-17`); JS-library procedure in three files; handoff paragraph holds five topics (`route-workflow.md:17`); routing table restates sibling descriptions and is incomplete (`route-workflow.md:5-15`, variant eval before cutting); append-only `multistore=` rule has no reason (`maintain-knowledge.md:50`).

### Low

34. Wikilinks in the assets have no resolution rule; `answer-technical.md` hands off without naming the file; `required_skills` names two of eight skills; no `triggers.json`; documented exit codes of `migrate-config.py` and `resolve-psm-config.py` do not match behaviour; Docker pre-check done in prose (`route-workflow.md:17`).
35. Leanness, low: workflow enumerations disagree (`SKILL.md:10,55`); "no opener" said in three files; persona points repeated; language hardcoded twice in the persona; catalog contents listed inline; prohibition tails after positive sentences; misnumbered shipping list (`assets/js-libraries.md:22-28`); shipping and component rules repeated across the two assets.

## Counts

18 findings from this commit (7 high, 6 medium, 5 low) and 17 pre-existing groups. No finding loses user-authored content without a backup.

## Status after the fix pass (2026-12-23)

Findings 1-18 were addressed in the working tree; findings 19-35 (pre-existing) were not touched.

- 1, 4: `seed-kb.py` records every seed hash a project has received and never moves backward (`stale`); the installer seeds after setup and only when `_bmad/` exists; the script exits 2 on a root without `_bmad/`.
- 2, 10, 17: `--only <rel>` added; the prose names it and states the observable condition.
- 3, 6: machine state, the copied tag map and skill-folder paths removed from the seed; a test fails if they return.
- 5, 9: atomic writes; plan-phase read errors exit 1 with nothing written; the docstring states both exit-1 cases.
- 8: an unreadable manifest exits 1 with the reason.
- 7, 11, 12: entry paragraph split; "bukan bagian bibit" passages reduced to one sentence; bare asset paths.
- 13: tests for symlinks, write failure, manifest retention, stale seed, first install without `_bmad/`.
- 15, 16, 18: `orphaned` reported; ASCII-safe JSON; no backup path on a dry run.
- 14: kept by design and documented: a seed file deleted in the project is copied again.

Not done: `migrate-config.py:242` has the same stdout-encoding pattern as finding 16 (pre-existing script).

## Status after the second pass (2026-12-23, pre-existing findings)

First install: the config resolver now seeds the knowledge base once per project. `resolve-psm-config.py` runs `seed-kb.py` when `_bmad/psm/memory/.seed-manifest.json` is absent and reports the result as `kb_seed`; existing files are never overwritten, and a failed seed does not fail the resolve. The installer still does not create `_bmad/`.

Addressed:

- 20, 21: `customize.toml` keeps `name`, `title`, `icon` and says that only the roster reads it.
- 22: a config that exists but cannot be read exits 1 with the reason, with or without `--graceful`; `config_missing` now means only that BMad is not set up.
- 23: a pending 1.x config is `legacy_config_pending: true` in the JSON; `--key` exits 1; `write-agent-rules.py` writes nothing and exits 2.
- 24: an unrecognized `psm_multistore_default` still resolves to `tidak` (kept by decision) and is listed in `warnings`; `migrate-config.py` reports it under `invalid` instead of dropping it.
- 26: `safe-stop.md` names the script and skill that own the job flags.
- 31: `unknown` covers the v6 installer file as well as the `psm` section.
- 32: `test-memlog.py` added; `memlog.py` declares `>=3.11`.
- 19 (partly): `<skills-dir>` is defined once, as the parent of the skill folder; the skill's own assets are read by bare path. Reads into sibling skills remain.
- 33 (partly): activation and handoff paragraphs split by topic; directory tree replaced by one sentence; JS-library procedure kept only in `assets/js-libraries.md`.
- 34 (partly): wikilinks converted to paths; hand-off names `references/maintain-knowledge.md`; `required_skills` lists the eight skills the agent routes to or reads; exit codes documented as implemented (`migrate-config.py` also catches unreadable files and write failures); Docker pre-check removed.
- 35: enumerations removed; "no opener" stated once; hardcoded language and two persona repeats removed; shipping list renumbered; shipping detail in `ui-standards.md` §2 replaced by a pointer.
- Carried over from the first pass: `migrate-config.py` prints ASCII-safe JSON.

Left open:

- 25: shared standards still live in `psm-agent-expert/assets/` (five sibling skills read them; a move is its own change).
- 27, 28: no script field for the agent-rules marker, no ruleset lookup mode.
- 29: the entry still carries defaults for a project without `_bmad/`.
- 30: description unchanged and no `triggers.json`; needs a trigger eval.
- 33: routing table unchanged (needs a variant eval); the append-only `multistore=` rule still has no stated reason (the owner's to give).
