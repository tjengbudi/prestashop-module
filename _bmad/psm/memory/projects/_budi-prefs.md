# Budi — working preferences

Personal preferences that repeat across modules. Owned by `psm-agent-expert`; never seeded, grown one dated line at a time. Module-specific conventions belong in `projects/<module>.md`, not here.

- 2026-11-18 — Communication: Indonesian, brief, simple, to the point. No preamble, no restating the question, no ceremony. (Stated when configuring `communication_language` in `_bmad/config.user.yaml`.)

## Additions

- (add one bullet per explicitly stated preference, prefixed with the date it was stated)
- 2026-11-30 — Interfaces (FO and BO): HTML5 by default and follow the active theme (FO) / PrestaShop admin UI (BO) until a specific request says otherwise. Rule lives in `tech/ui-standards.md`; read by psm-scaffold, psm-develop, psm-plan, psm-cross-version, psm-optimize, psm-ideate and checked in psm-validate Lapis 3.
- 2026-12-04 — Multistore: asked at setup as the global default `psm_multistore_default` (shipped default `tidak`, changeable by re-running setup); psm-scaffold asks per module and psm-develop/psm-plan ask once when a module has none, recorded as a dated `multistore=` line in `psm:keputusan`. The module decision always wins over the global default.
- 2026-12-23 — Multistore and target versions follow the project settings, without asking: the effective multistore value is the module decision, otherwise `psm_multistore_default`; no skill asks any more (this replaces the "asks per module / asks once" part of the 2026-12-04 line), and a decision line is written only when Budi states a value. Under `tidak` new code carries no shop dimension; data that is already per shop stays per shop. `psm_target_versions` is the only source of versions for every skill; only psm-cross-version needs at least two versions and confirms them when the setting has one. (Stated 2026-12-23 after skills kept treating multistore as active and validating three versions in projects set to `tidak` and `9.1`.)
