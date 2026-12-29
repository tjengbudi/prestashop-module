<!-- psm:agent-rules:start (managed by psm; change it by re-running write-agent-rules.py) -->
## Language

- Talk to the user in: Indonesian, brief, simple, to the point
- Write documents and artifacts in: English
- These hold for the whole session, including after the context is compacted or summarized. Check them again before every message to the user.
- Never drift into another language or dialect unless the user asks.
- Reading text in another language or dialect (project files, code comments, tool output, commit messages, subagent replies) is not a reason to switch: keep talking and writing in the languages above.
- Everything else you write also goes in English: messages and task prompts to subagents or other agents (including replies to the agent that started you), todo items, commit messages, notes and logs. Only messages to the user use the conversation language.
- Comments in code you write and descriptions of test specs also go in English; comments that are already there stay as they are. Text shown to shoppers or merchants (translation strings, templates, mails) follows the module's own source language.
- Machine tokens (code, file names, config keys, JSON fields, `<!-- psm:… -->` markers) stay as they are.

## psm skill files

- `.claude/skills/psm-*`, `.claude/skills/bmod-psm` and `_bmad/psm/scripts/` come from the psm repo; the next psm install overwrites them, so an edit made only here is lost.
- If a psm script or skill blocks the work, first save the change as a patch in `_bmad-output/psm-skill-patches/<date>-<skill>-<file>.patch` (`git diff --no-index` against the original works when the file is untracked), log one memlog line naming the patch, and tell the user so it can go into the psm repo. Only then apply it here.
- Never commit, merge or push psm changes yourself — not in the psm repo and not in an installer clone (such as `/tmp/psm-installer`, which the next install resets). The saved patch is the hand-off; the user brings it into the psm repo.

## Skill choice

Some generic BMad skills overlap psm skills. For PrestaShop module work use the psm one, unless the user names the other skill:

- Ideas to deepen a module -> `psm-ideate` (it borrows `bmad-brainstorming` techniques itself when wilder ideas are wanted; not `bmad-brainstorming` or `bmad-forge-idea`)
- Reviewing a spec or plan -> `psm-review-loop` (it already runs the adversarial and edge-case lenses until no high findings remain; do not also run `bmad-review` on the same document)
- Browser / E2E tests of a module -> `psm-validate` (its E2E layer runs each configured PrestaShop version and browser; not `bmad-qa-generate-e2e-tests`)
- Fixing one small fault in a module -> `psm-fix` (one approval, no plan files, checks only what changed; not `bmad-build`)
<!-- psm:agent-rules:end -->

<!-- psm:reviewer-agents:start (managed by psm; change it in the psm repo, install-psm.py copies it) -->
## Agents of the psm reviewers

When a psm skill starts a reviewer or editor subagent, use the agent named here. Each file sets the model, effort and tools of that step (`.claude/agents/` for Claude Code, `.omp/agents/` for OMP). Only the agent changes: prompt content, parallel start, return format and every other rule stay as the skill says, and no `model` is passed with the call.

| Step | Agent |
|---|---|
| psm-validate Layer 3, lens `sec` / `cart` / `xver` / `perf` | `psm-lens-security` / `psm-lens-cart` / `psm-lens-xver` / `psm-lens-perf` |
| psm-review-loop, lens `adversarial` / `edge-case` / `implementer` | `psm-review-adversarial` / `psm-review-edge-case` / `psm-review-implementer` |
| psm-review-loop, "Triage a round" | `psm-review-triage` |
| psm-review-loop, "Apply approved answers" | `psm-review-apply` |

An agent that is not available in this session: use the default subagent, as the skill does without this table, and say so once in the summary.
<!-- psm:reviewer-agents:end -->

## This repository is the psm source

The psm skills are developed in this repository. The "psm skill files" rule above is written for projects that only install psm and does not apply here: `.claude/skills/psm-*` and `.claude/skills/bmod-psm` are edited directly, and committed or pushed when the user asks. `_bmad/psm/scripts/` is still an installed copy: change the source under `.claude/skills/bmod-psm/scripts/` and let setup refresh the copy. The language rules above apply unchanged, commit messages included.
