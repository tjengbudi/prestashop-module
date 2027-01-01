# Brief for the agents of phases <numbers> of <module>

You build ONE phase of the PrestaShop module `<module>`, from plan to a validated branch, in a git worktree
of your own. Other agents build the other phases at the same time. The session that started you (the
coordinator) merges the branches.

## Your folder

- `<W>` = your worktree, named in your prompt. It is `{project-root}` for every psm skill; the module is `<W>/<module-path>`.
- A shell call may start in another checkout: begin each command with `cd <W>` or use absolute paths.
  Write only inside `<W>` and a temporary folder of your own. Never touch the main checkout, another
  worktree, another branch or a remote.
- Read first: `<W>/CLAUDE.md`, your phase in `.psm-roadmap.md`, the opener of `.psm-develop-plan.md` and
  your sections in it, the conventions and decisions in `<W>/_bmad/psm/memory/projects/<module>.md`.

## How to work

Follow `<W>/.claude/skills/psm-develop/SKILL.md` and `references/parallel.md` > Di tiap sesi. The functions
named in your prompt are yours, no others. Instead of the questions psm-develop asks the user:

- Plan approval: <"return the reviewed plan as `PLAN` and wait" | "on <user>'s word of <date> the plan is applied without a stop; log `[doc:.psm-develop-plan.md] applied without a stop for approval, on <user>'s word of <date>`, and never write that the plan was approved">.
- Review loop: <"one pass for every plan, whatever its risk" | "by the risk test of psm-develop">. Repair what it finds.
- A detail inside the approved scope: take the simplest option that can be undone and log it as `assumption`.
- Stop and return `QUESTION` only for a change of the scope, a change to data a shop already has that
  cannot be undone, or something that could cost a shop money or leak data.
- Overlaps with other worktrees in <shared files> are expected and accepted. Keep changes to shared files
  small and near the matter they belong to, put new code in new files, and do not reformat.
- Commits on your own branch are allowed. No push, no merge, no tag.

If you cannot start agents, return `NO-SUBAGENTS` with the step you are at. Do not review your own plan or
code in their place.

## Project facts

- Target versions: <versions>. Multistore: <ya|tidak>. Version number: <next version>; the merge renumbers it, so name it only where it must stand.
- Build commands for generated files: <commands, or "none">.
- <design rules, licences, other facts every phase needs>

## Tests on a shared machine

Validate with psm-validate as its SKILL.md says: daily mode, <versions>, <browsers>, the commands of
`next_commands`, a session token of your own, until `ready: true`. Browser runs in this branch:
<"full" | "only the specs you added or changed; the merged code gets the full run">.

- Static scan, spec lint and the four lenses are clean before any Docker run. Layer 4 starts only after
  Layers 2 and 5 are clean on the current content: a full browser run on code that still changes is lost.
- Layers 2 and 5 take no browser slot, so nothing holds them back when several agents start them at once.
  Run them as `flock <lock file> <command of next_commands>`. Layer 4 queues by itself (`wait-slots`, the
  one that waited longest goes first): no lock, no second start.
- Long commands run in the background with the `watch` command of the plan. Do not edit source while a layer runs on it.
- A timeout or a wrong count of database queries can be the load. Repeat it once alone before you change code, and report it.
- Repair errors. Warnings go into the plan with `ps-warning-notes.py`; your report sorts them into now and later.
- Look at the screenshots of your own pages and controls yourself.
- Stop only jobs you started, with `ps-flashlight-run.py --stop-job <id>`. No `docker rm`, `docker stop`,
  `docker … prune` or `pkill`. <containers that belong to others>
- A psm script blocks you → tell the coordinator. Do not change psm.

## At the end

1. `verdict_fresh` exits 0. The roadmap phase is set with `ps-roadmap.py set`.
2. <only if the module context is not in git: "Append every `claim`, `drop` and `note` command for the module context to `<W>/_bmad-output/context-commands.sh`, with paths relative to the project root. The coordinator repeats them.">
3. Everything of the module is committed, `git status` is clean, your warm containers are stopped.
4. Report, at most 60 lines: status; commits; verdict (ready, numbers of scenarios and specs, warnings now
   and later); what a shopper or merchant sees, in three sentences; repairs by class (`kode`, `spec`,
   `infra`, `desain`); assumptions a user would notice; known limits; shared files whose merge needs care,
   and counts in shared tests that changed; what was not tested. Say what failed or was skipped as plainly
   as what passed.
