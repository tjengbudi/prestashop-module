# Smithy execution plan: psm-fix (approved 2026-12-30)

- **Purpose**: fix something small in an existing PrestaShop module, with the user's own words as the finish line. Consumer: the user, who must see the fault gone without reading a plan.
- **Description**: "Perbaiki hal kecil di module PrestaShop existing lewat jalur singkat." Triggers: "psm-fix", "perbaiki module", "betulkan bug module", "perbaikan kecil module".
- **Flow, one approval**: (1) finish line "now / should be", ask when the wanted result is unclear; (2) cause proven in the code, not guessed; (3) show finish line, cause and change in a few lines, edit only after a yes; (4) smallest version-safe change for `psm_target_versions`; (5) check only what changed: PHP syntax, static scan, and for a visible change the test shop plus the page address; (6) result against the finish line, unproven parts named.
- **Not run**: plan artifacts, psm-review-loop, full psm-validate (stays before a release).
- **Stops**: new function, table, column or hook, or a change to shop data -> psm-develop. Two failed fixes -> stop and report.
- **Shape**: plain skill. **Registration**: member of `bmod-psm`. **Approach**: lean, no new script.
- **Location**: `.claude/skills/psm-fix/` (`SKILL.md`, `bmod.toml`).
- **Also changed**: `bmod-psm/bmod.toml`, `bmod-psm/help/routing.toml`, `bmod-psm/scripts/write-agent-rules.py` (+ its test), `AGENTS.md`, `CLAUDE.md`, `README.md`, `docs/psm/README.md`.

## Rests on

- The user often needs small fixes; psm-plan took very long and its result missed what they wanted.
- psm-plan and psm-develop are built for adding functions; psm has no short path for a fix.
- `ps-static-scan.py` over all three target versions takes about 3 seconds on bankwire.
- Trial input from the user: carousel module, on mobile the product choices should not drop below (wrap down).

## Changes
- Trial 1 (fixture module with the user's own request, up to the approval): cause and one-approval gate correct. Added: start from the user's own change when they say they made one; the ui-standards opening question is not for repairs; one test shop is enough, and which version.
- Repo test: every psm skill that changes a module reads `project-index.md`; added as activation step 4.
- Trial 2 (approval to result, real shop on PrestaShop 9.1): fault fixed with a CSS change only, proven by phone and desktop screenshots. Added: start the shop early and in the background (first start 3 min 57 s), a picture before the edit, a fixed folder for the pictures owned by the user, the context note before the commit question.
