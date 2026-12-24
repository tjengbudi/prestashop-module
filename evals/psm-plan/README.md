# psm-plan evals

One quality case for `psm-plan`, run headless with the `bmad-eval` skill: plan a small front-office
function (a "copy account number" button) for the `bankwire` module, which already carries a plan
with eight applied functions.

- The staged project is the same client project as in `evals/psm-agent-expert/` (targets
  `1.7.8,8.1,9.1`, multistore `tidak`, conversation in Indonesian, documents in English), plus
  `modules/bankwire/` and its module context.
- The sibling psm skills are staged beside `psm-plan` because it calls their scripts and references.
- The skill may run `ps-fact-probe.py`, which starts short-lived flashlight containers when the
  images are present locally. Allow a long timeout.

Run:

```
uv run .claude/skills/bmad-eval/scripts/run_evals.py \
  --cases evals/psm-plan/cases.json --skill-path .claude/skills/psm-plan \
  --output-dir .claude/skills/psm-plan/.eval-results --mode quality \
  --label psm-plan-quality --timeout 3600
```

After the run, check the plan pair deterministically from the case's `cwd/`:

```
uv run .claude/skills/psm-develop/scripts/ps-module-inventory.py <cwd>/modules/bankwire --pair-check
uv run .claude/skills/psm-develop/scripts/ps-module-inventory.py <cwd>/modules/bankwire \
  --validate-plan <cwd>/modules/bankwire/.psm-develop-plan.json
```
