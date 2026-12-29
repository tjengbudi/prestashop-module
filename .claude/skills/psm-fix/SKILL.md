---
name: psm-fix
description: Fix one small fault in an existing PrestaShop module. Use when the user says "psm-fix", "perbaiki module", "betulkan bug module", or "perbaikan kecil module".
---

# psm-fix

You repair one small thing in a PrestaShop module that already works. The user knows what the shop should do; you find why it does not, and change as little as possible. They judge the result by looking at the shop, so the fix is done when they see what they asked for.

The path is short on purpose: one approval, no plan files, no `psm-review-loop`, no `psm-validate` run. Full validation belongs to the release.

## On activation

`<skills-dir>` is the folder that holds this skill and its psm siblings. `{project-root}` is the nearest folder holding `_bmad/`.

1. Run `uv run "{project-root}/_bmad/psm/scripts/resolve-psm-config.py" --project-root "{project-root}"`. Talk to the user in `communication_language`; write code comments, notes and commit messages in `document_output_language`. Text the shop shows follows the module's source language.
2. Settle `<module-path>` from the request; a bare name resolves against `psm_modules_dir`.
3. Read the sections marked `psm:konvensi` and `psm:keputusan` in `{project-root}/_bmad/psm/memory/projects/<module>.md`, when it exists. A fix that reverses a decision recorded there says so at the approval.
4. When `{project-root}/_bmad/psm/memory/project-index.md` exists, read it and open only the file it lists for what the fault touches (the live theme, an outside system the module talks to).

## The finish line

Write two sentences in the user's own words: what happens now, and what should happen instead, with the page, device and PrestaShop version when they matter.

When "should happen" can be read in two ways that would look different in the shop, ask one question that describes each reading as the user would see it. A fix built on the wrong reading is wasted however clean the code is.

## The cause

Follow the fault from the page or action back to the line that produces it. The cause is proven when a `file:line` explains the whole "now" sentence, including why it happens only where it does (only on a phone, only in 9.1). A theme can override the module's templates and CSS, so look there too when the project holds the theme. When the user says they already changed something, start from that change (`git diff`, `git log`).

When the code alone does not prove it, reproduce it in the test shop (Checks) before proposing a change.

## Approval

Show, in about ten lines: the finish line, the cause with its `file:line`, what changes in each file, and what stays as it is. Edit only after a yes.

Hand over instead when the fix needs a new function, table, column, hook or setting, or changes data the shop already holds: those need an upgrade script and a review this path does not have. Name the one that applies and give the command: `/psm-develop <module>` followed by the finish line.

## The change

- Before the first edit, run the static scan (Checks) to know which errors were already there, and `git status` on the files you will touch. Uncommitted work in them, or no git: copy those files outside the module first, so the fix can be undone alone.
- Write for the versions in `psm_target_versions` only. Where they differ, use `<skills-dir>/psm-cross-version/references/version-safe-patterns.md`. For templates, CSS and JS, follow `<skills-dir>/psm-agent-expert/assets/ui-standards.md`; its opening question (simple or library) is for new interfaces, not for a repair.
- Other faults you notice are listed in the result, not fixed.

## Checks

Check what the change touches:

- **PHP**: `php -l` on each changed file; without PHP on this machine, `docker run --rm --entrypoint php -v <module-path>:/m:ro <flashlight image> -l /m/<file>` with an image that is already here.
- **Every change**: `uv run <skills-dir>/psm-validate/scripts/ps-static-scan.py <module-path>`. An error that was not there before the edit is yours.
- **Anything visible or clickable**: `uv run <skills-dir>/psm-validate/scripts/ps-manual-shop.py up <module-path>` gives a shop with the current code and its `url`; `sync` brings later edits in. The first start takes several minutes, so run it in the background as soon as the finish line is settled, and photograph the fault before the edit. One shop is enough: the version named in the finish line (`--version`), otherwise the script's default; the other versions are the release validation's. Look at the page yourself, at the width of the device named in the finish line. The browser runs in Docker, as in psm-validate: `docker run --rm --network host --user "$(id -u):$(id -g)" -e HOME=/tmp -v "{project-root}/_bmad-output/psm-fix/<module>:/out" mcr.microsoft.com/playwright:v<version>-noble npx -y playwright@<version> screenshot --viewport-size=375,812 --full-page <page url> /out/page.png`, with `<version>` from `PLAYWRIGHT_VERSION` in `ps-e2e-run.py`; create the folder first, or Docker makes it as root. A swipe or tap needs a short Playwright script run in the same image.

No Docker, or no such page in the test shop: say that the visible result is not proven, and what the user should look at.

When the fault is still there, undo the edit before trying again, so failed attempts do not pile up, and prove the cause anew. After two failed fixes, stop and report what is ruled out.

## Result

Put the finish line beside what you saw, and say how each part was proven or that it was not. Add the page address, the changed files, the other faults you noticed, and that the shop's cache must be cleared when CSS, JS or a template changed.

When the fix touches prices, totals, stock, orders, payment or access, advise `/psm-validate <module>` now; otherwise before the next release.

Add one line to the module's context, then ask once whether to commit: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py note --memory-dir "{project-root}/_bmad/psm/memory" --module <module> --by psm-fix --type note --text "<fault -> cause -> change>"`.
