---
title: 'psm: ask multistore support at setup (global default + per-module decision)'
type: 'feature'
created: '2026-12-04'
status: 'done'
review_loop_iteration: 0
baseline_commit: '9b8b48758996e1b5bac599696055c550a030a00e'
context:
  - '{project-root}/.claude/skills/psm-module-context/SKILL.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** No psm workflow asks whether a module must support multistore. The knowledge base only says "always store `id_shop`" as passive advice, so the choice is never made explicitly and never recorded.

**Approach:** Two levels. (B) psm-setup asks a global default `psm_multistore_default` (`ya`/`tidak`, default `tidak`). (A) psm-scaffold asks per module, pre-filled with that default, and records the answer as a decision line in `psm:keputusan`. psm-develop and psm-plan ask once when a module has no decision, and design by the effective value. How psm-validate Lapis 3 judges the decision is a separate deferred spec (deferred-work.md).

## Boundaries & Constraints

**Always:**
- Decision line: `- YYYY-MM-DD — multistore=<ya|tidak>: <reason>`, appended as the last line of the `psm:keputusan` section. The token `multistore=ya|tidak` is a machine token (never translated). Older lines are never edited or removed; a change appends a new dated line.
- Reading: only lines of exactly that form in `psm:keputusan` count (section located as `ps-module-context.py` does). The latest date wins (same date: last line). No counted line = no decision.
- Effective value = module decision, else `psm_multistore_default` from `resolve-psm-config.py` (skills never parse `config.yaml`).
- Answer parsing: the leading word of the multistore part, trailing punctuation stripped, decides, the rest is the reason: `ya`/`iya`/`yes`/`y` → `ya`; `tidak`/`nggak`/`gak`/`no`/`n` → `tidak` (any case). Anything else is a skip, including a hedge (`tidak yakin`, `nggak tahu`), both values, silently accepting the pre-filled value, or ignoring the multistore part of a combined question.
- Reason: Budi's own reason rendered faithfully in `document_output_language`, else `confirmed by Budi at <skill>, no reason given`. Never invented, never asked as a follow-up. The fixed texts quoted in this spec (reasons, journal and memlog texts, `Multistore:` plan lines) are literals, never translated.
- Skip (interactive): use the effective value for that run and write no decision line. When the module has no decision, also write a separate journal entry right after the skip (scaffold: after generator success): `ps-module-context.py note … --by <skill> --type note --text "multistore skipped, default <x> used"`. The question returns next run.
- Headless: never ask. An existing decision is used silently. With none, use the global default and log `--type assumption --text "assumed psm_multistore_default=<x> (headless), no decision recorded"` to `<module-path>/.memlog.md` (via `memlog.py`, `init` first if absent; scaffold: only after generator success); never write `psm:keputusan`. Exception: headless psm-scaffold given the skill argument `multistore=` (not a script flag) parses its value by the answer-parsing rule above; `ya`/`tidak` appends that value with the reason `given by the caller as a headless argument to psm-scaffold` and logs no assumption, while a value that parses as a skip is malformed and counts as no argument.
- Asked at most once per run. The existing-data conflict choice (Tasks) is a separate gate, not a second ask.

**Ask First:**
- Any change to `ps-scaffold.py` or other generator/scan scripts. This design needs none.

**Never:**
- A `--multistore` generator flag (the bare skeleton has no data layer).
- Asking in psm-cross-version, psm-optimize, or psm-ideate.
- Backfilling decisions into existing `projects/*.md`.
- Changing psm-validate in this spec.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Resolver, key absent | no `psm_multistore_default` | `"tidak"` | N/A |
| Resolver, odd value | `Ya`, YAML bool, `'yes'`, `maybe` | `ya` / bool→`ya`/`tidak` / `ya` / `tidak` | `maybe`: one stderr warning, exit 0 |
| scaffold, answer `ya` | interactive | decision line `multistore=ya` after generator success | N/A |
| scaffold, skip | no explicit yes/no, no decision | default used, journal note, no line | N/A |
| scaffold, stops before generation | folder exists / generator error | nothing written, answer discarded | N/A |
| scaffold headless | with / without `multistore=` argument | value parsed as an answer: line with caller reason / memlog assumption only | value parsing as a skip = malformed = no argument |
| scaffold, reused name | `projects/<nama>.md` already has a decision | pre-filled with it; a skip keeps it with no note | N/A |
| develop/plan, no decision | target gate passed | ask once; `init` if file missing; answer → append line, skip → note | N/A |
| develop/plan, target fails gate | folder missing / not a module | not asked, nothing created | N/A |
| develop/plan, `ya` on unscoped existing data | tables/config keys without shop scope, no planned retrofit item | existing-data conflict: retrofit per shop vs record `multistore=tidak` (no new-data-only option) | headless: `butuh intervensi` |

</frozen-after-approval>

## Code Map

- `.claude/skills/psm-setup/assets/module.yaml` -- module variables; setup asks each one with a `prompt`.
- `.claude/skills/psm-setup/scripts/resolve-psm-config.py` + `tests/test-resolve-psm-config.py` -- `PSM_DEFAULTS`, single source of defaults.
- `.claude/skills/psm-scaffold/SKILL.md` -- On Activation #1 (machine tokens), #2 (questions), "Bangkitkan kerangka" (context seed), "Tawarkan fungsi e-commerce", "Mode headless".
- `.claude/skills/psm-develop/SKILL.md`, `.claude/skills/psm-plan/SKILL.md` -- #1, #5 "Konteks module", `reconcile` in "Pahami module existing", start of "Rancang fungsi & rencana", conflict rule "Bedakan dua jenis konflik", the "Satu entri per run" sentence, "Mode headless". `psm-develop/references/ecommerce-function-catalog.md` stays unchanged.
- `docs/psm/README.md` -- config table; every new key lands there too.
- `.claude/skills/psm-module-context/SKILL.md` -- #1 machine tokens, "Kurasi konvensi & keputusan".
- `.claude/skills/psm-agent-expert/references/maintain-knowledge.md` -- curation limits for `psm:keputusan`.
- `_bmad/psm/memory/projects/_budi-prefs.md` -- dated preference line (pattern of commit a818844).

## Tasks & Acceptance

**Execution:**
- [x] `tests/test-resolve-psm-config.py` -- TDD first: absent → `tidak`; `ya` passes; `Ya` → `ya`; YAML true/false and quoted `'yes'`/`'no'` → `ya`/`tidak`; `maybe` → `tidak` + stderr warning, exit 0; same via `--key`.
- [x] `resolve-psm-config.py` -- add `"psm_multistore_default": "tidak"` to `PSM_DEFAULTS` with a comment; normalize this key before emitting (bool → `ya`/`tidak`; trimmed, lowercased `ya|iya|yes|y|true` → `ya`, `tidak|no|n|false` → `tidak`; else `tidak` + one stderr line). Merge-config stores the answer as a quoted string, so the resolver is the only guard.
- [x] `module.yaml` -- add `psm_multistore_default` after `psm_target_versions`: prompt "Default dukungan multistore untuk module yang belum punya keputusan? (ya/tidak)", default `tidak`, result `{value}`.
- [x] `psm-scaffold/SKILL.md` -- #1 add the token. #2 always ask "Module ini mendukung multistore? (ya/tidak, default `<x>`)" inside the one combined question, even if everything else is clear; `<x>` is the reused module's decision when known (lookup in `projects/<nama>.md` with `<nama>` trimmed and lowercased, as the generator does), else the global default. "Bangkitkan kerangka": only after generator success, with `--module` = the `module` field of `ps-scaffold.py`'s success JSON (the lowercased name) for every `ps-module-context.py` call (interactive and headless): `init` (rc=2 with the file present = reused, continue), the existing `claim`, then append the line or write the skip note. Headless per Boundaries, with `<module-path>` = the `path` field of the same JSON. "Tawarkan fungsi e-commerce": functions follow the effective value by the design rule in `psm-develop/SKILL.md`, including its KB override and scope-changing conflict (referenced, not copied).
- [x] `psm-develop/SKILL.md`, `psm-plan/SKILL.md` -- #1 add the token and the `Multistore:` line. #5 reads the decision and creates nothing; `reconcile` is skipped when `projects/<module>.md` is missing. At the start of "Rancang fungsi & rencana" (after the target gate; also on every resume, before any approval or apply; a resume that only reruns Verifikasi, all items `diterapkan`, skips the ask and the plan-line check): no decision → ask once, then `ps-module-context.py init … --source "psm-develop"` (psm-plan: `"psm-plan"`) if the file is missing, and append the line or write the skip note (`--by psm-develop|psm-plan`), the one exception to "Satu entri per run". Design rule: `ya` → data and config meaningful per shop keyed per shop (`[[persistence]]`), while deliberately global data (API credentials/licence keys via `Configuration::updateGlobalValue`, log/queue tables not tied to a shop) stays global; `tidak` → new data has no shop dimension (no `id_shop` column or `_shop` table, no explicit shop arguments: plain `Configuration::updateValue`), while shop-scoped data that predates the plan keeps its scoping and new code touching it follows it (extend, never strip; no gate); the effective value overrides the unconditional `id_shop`/multistore advice in the KB and in `ecommerce-function-catalog.md`. A requested function that needs the other value (e.g. per-shop prices under `tidak`) is a scope-changing conflict ("Bedakan dua jenis konflik"): adjust the function, or Budi answers the other value (appended line); headless: `butuh intervensi`. Existing-data conflict (matrix): fires on `ya` with unscoped data no `direncanakan` retrofit item covers, deliberately global data (design rule) counting as scoped; unscoped is judged from the final schema across install and upgrade code (`sql/`, `install()` and the methods it calls, `upgrade/` scripts), classes' `$definition` and `Configuration` write calls, a stated exception to "jangan parse PHP mentah": a table with none of `id_shop`/`id_shop_group`, a `_shop` association, a key to `id_order`/`id_cart`, or a key to one of the module's own scoped tables (e.g. its `_lang` child); `id_product`, `id_category`, `id_customer`, `id_lang` or `id_currency` alone do not scope; config written via `updateGlobalValue` or explicit global (`0`) shop/group arguments (plain `updateValue` follows the shop context = scoped). The choice is an explicit answer, appended when it differs from the latest decision or none exists, and sets the effective value for the rest of the run (plan line source `keputusan`, items designed by it). Plan line, in the preamble before the first `##`: `Multistore: <ya|tidak> (source: <s>)`, `<s>` exactly `keputusan`, `default, skipped` or `default, headless`; other forms count as missing. Resume compares the value only: a change is a substantive revision (existing rule) that rewrites the line and redesigns every `direncanakan` item by the design rule for the new value in both plan artifacts; a source-only change, or a missing line (pre-feature plan) when no `direncanakan` item stores data/config, is a wording-only revision: before writing the line run `uv run .claude/skills/psm-review-loop/scripts/review-round.py reviewed --doc <plan> --memlog <module-path>/.memlog.md`; if `clean` and that line is the only change, after writing append `review-loop result: selesai (carried over) for <plan> sha256=<new hash>` (the form `close` emits and `reviewed` checks) with `memlog.py append --type event` to that memlog, so the Review loop skips itself now and on later resumes; if not clean, the Review loop runs as usual. Else substantive, with the same redesign. `diterapkan` items: under `ya` (after a change, or with no recorded value) their unscoped data goes only through the existing-data conflict; a change to `tidak` over per-shop `diterapkan` items is a scope-changing conflict whose choices are: keep them as built (new items follow `tidak`), add a `direncanakan` de-scoping item, or answer `ya` (appended line); headless: `butuh intervensi`. Headless per Boundaries.
- [x] `psm-module-context/SKILL.md` -- #1 add the token; Keputusan bullet: `multistore=` is revised by appending a dated line, the latest wins.
- [x] `maintain-knowledge.md` -- a `multistore=` line in `psm:keputusan` is never edited or removed during curation.
- [x] `docs/psm/README.md` -- config table row `psm_multistore_default` (`ya`/`tidak`, default `tidak`; the module decision in `psm:keputusan` wins).
- [x] `_budi-prefs.md` -- 2026-12-04 line: multistore asked at setup, global default `tidak`, module decision wins.

**Acceptance Criteria:**
- Given a pre-feature config, when `merge-config.py --show-defaults` runs, then `module_defaults.psm_multistore_default` is `{"value": "tidak", "source": "default"}`, and any psm skill loading config gets `"tidak"` without re-running setup.
- Given an interactive scaffold of a throwaway module answered `ya`, when it finishes, then `projects/<m>.md` ends `psm:keputusan` with one `- <date> — multistore=ya: …` line (manual).
- Given a skip in scaffold/develop/plan on a module without a decision and no existing-data conflict choice in the run, when the run ends, then there is no new `multistore=` line and the journal has `multistore skipped, default <x> used` (manual).
- Given headless scaffold with `multistore=tidak`, when it finishes, then the line carries the caller reason and the module memlog has no multistore assumption (manual).
- Given develop/plan on a target failing the gate, when it stops, then nothing was asked or created (manual).

## Design Notes

The skip rule leaves `psm:keputusan` empty on purpose: recording a skipped default would turn an unconsidered choice into a decision that later workflows enforce. The journal note keeps the trail.

Example: `- 2026-12-04 — multistore=tidak: single-shop merchant, no shop dimension needed`

## Verification

**Commands:**
- `uv run .claude/skills/psm-setup/scripts/tests/test-resolve-psm-config.py` -- all pass, incl. new cases.
- `uv run .claude/skills/psm-setup/scripts/tests/test-merge-config.py` -- all pass.
- `grep -rhoE 'multistore=[a-zA-Z<]+' .claude/skills/psm-*/ | sort -u` -- only `multistore=<ya`, `multistore=tidak`, `multistore=ya`.
- `grep -rn -- '--multistore' .claude/skills/` -- no output.

## Suggested Review Order

**Decision rules (single source, used by develop, plan and scaffold)**

- Entry point: full multistore rule block — decision line, ask/parse, skip, headless.
  [`psm-develop/SKILL.md:44`](../../.claude/skills/psm-develop/SKILL.md#L44)

- Existing-data conflict under `ya`; deliberately global data counts as scoped.
  [`psm-develop/SKILL.md:49`](../../.claude/skills/psm-develop/SKILL.md#L49)

- Plan `Multistore:` line, resume revision and carried-over review result.
  [`psm-develop/SKILL.md:50`](../../.claude/skills/psm-develop/SKILL.md#L50)

- psm-plan delegates to the develop block with its own `--source`/`--by`.
  [`psm-plan/SKILL.md:43`](../../.claude/skills/psm-plan/SKILL.md#L43)

**Per-module question at scaffold**

- Always asked inside the one combined question, pre-filled from reused decision or default.
  [`psm-scaffold/SKILL.md:21`](../../.claude/skills/psm-scaffold/SKILL.md#L21)

- Written only after generator success, init and claim; skip writes a journal note.
  [`psm-scaffold/SKILL.md:31`](../../.claude/skills/psm-scaffold/SKILL.md#L31)

- Headless `multistore=` skill argument, parsed with the same answer rule.
  [`psm-scaffold/SKILL.md:45`](../../.claude/skills/psm-scaffold/SKILL.md#L45)

**Global default (setup + resolver)**

- Resolver normalizes to `ya`/`tidak`; warns only when the value is requested.
  [`resolve-psm-config.py:112`](../../.claude/skills/psm-setup/scripts/resolve-psm-config.py#L112)

- Canonical default `tidak` in `PSM_DEFAULTS`.
  [`resolve-psm-config.py:71`](../../.claude/skills/psm-setup/scripts/resolve-psm-config.py#L71)

- Setup prompt for the global default.
  [`module.yaml:24`](../../.claude/skills/psm-setup/assets/module.yaml#L24)

**Append-only decision log**

- Keputusan bullet: revise by appending a dated line, latest wins.
  [`psm-module-context/SKILL.md:41`](../../.claude/skills/psm-module-context/SKILL.md#L41)

- Curation never edits or removes `multistore=` lines.
  [`maintain-knowledge.md:37`](../../.claude/skills/psm-agent-expert/references/maintain-knowledge.md#L37)

**Peripherals**

- Resolver tests: YAML shapes, punctuation, nggak/gak, unrelated `--key` stays quiet.
  [`test-resolve-psm-config.py:204`](../../.claude/skills/psm-setup/scripts/tests/test-resolve-psm-config.py#L204)

- Config table row.
  [`README.md:51`](../../docs/psm/README.md#L51)

- Dated preference line.
  [`_budi-prefs.md:11`](../../_bmad/psm/memory/projects/_budi-prefs.md#L11)
