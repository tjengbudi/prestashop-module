# Several phases at once from one session

Read this only when Budi asks this session to build several phases (or functions) of one module at the
same time: "do phases 16 to 20 in parallel". You become the **coordinator**: one agent per phase works in
its own worktree, you merge, and one validation covers the merged result. Without that request, one phase
at a time stays the normal way, and `parallel.md` covers sessions that Budi opens by hand. Headless:
not available (`butuh intervensi`, reason `paralel: fase serentak butuh operator`).

Where this comes from: carousel built phases 16 to 20 with five agents, prestawp phases 8 to 14 with seven
(31 Dec 2026 to 1 Jan 2027). Both coordinators wrote nearly the same brief by hand, and both ended with a
`ready` verdict on the merged code. The rules below are what they had to learn on the way.

`parallel.md` still holds for everything it describes (`start`, `check`, `merge`, what each output field
means). This file says what differs when one session runs all of it. `scripts/…` resolves from the
psm-develop folder.

## Before you promise it

1. **Agents.** You need background agents that can start agents of their own: each phase has its review
   loop and its four lenses. Not available → say so and offer separate sessions (`parallel.md` > Memulai
   sesi paralel).
2. **Phases that can run together.** `ps-roadmap.py status`: a phase whose `Depends:` names another phase
   of the group waits for its merge. The release phase always comes last, alone.
3. **The machine.** Planning and building run side by side; browser runs mostly take turns, because all
   sessions on the machine share `psm_e2e_slots`. Look at free memory (a slot uses about 1.5 GB, and a run
   was once killed when memory ran out) and at what else is running. Raising the slots is Budi's decision;
   it belongs in `_bmad/custom/config.user.toml`, and slots used by another project count too.
4. **What the request leaves open**, asked once and together: does Budi want to approve each plan, or are
   the phases applied as soon as their plan is reviewed and repaired? The request itself covers commits on
   the phase branches and merges into the integration branch. It never covers the main line, a push or a tag.

## Prepare

1. An integration branch from the main line, for example `phases-16-20`. Commit the roadmap and any plans
   there: a worktree only has what is committed.
2. Per phase: `uv run scripts/ps-parallel.py start <module-path> --name <slug> --function "<name>"`, with
   one `--function` per function of the phase. More than three worktrees need `--over-limit`; naming the
   phases was Budi's answer to that. Read `ignored_not_copied` (a `vendor/` that has to be installed again)
   and `context_in_git`.
3. Hand out whatever two phases would otherwise both pick: test ports, number ranges of test data, compose
   project names. Keep the list; the briefs name them.
4. Copy `phase-brief.md` (next to this file) to `{project-root}/_bmad-output/phase-brief.md` and fill in
   every `<…>`. It holds what is the same for all agents. The prompt of each agent names the brief, its
   worktree, its phase and functions, its share of step 3, and what is special about this phase: nothing
   that the plan or the roadmap already says.
5. Start all agents together, in the background.
6. One memlog line: `phases <list> built in parallel; plan approval: <per plan|none, on Budi's word of <date>>`.

## While they work

- Wait for their messages. Do not do their work, and do not read their logs in a loop.
- An agent that reports while a job of its own still runs is not finished, whatever the message calls it.
  Finished = the report of the brief, a clean `git status` in its worktree, and a fresh verdict there.
- `QUESTION` → answer it when the answer lies inside the approved scope; otherwise ask Budi. Collect
  questions that arrive close together.
- A rule that changes for everybody goes into the brief first, then to each running agent.
- Tell Budi when a phase is done, and when something changes the plan. Asked "how far is it?" → one table:
  phase, state (planning, building, which test is running, waiting for what, merged), then what is left.
- Budi wants it faster → offer this, with its price: a branch runs only the browser specs it added or
  changed, and the full browser run happens once, on the merged code. A clash between phases then shows up
  only at the end. Tell each agent which of the two holds.

## Merge, one finished branch at a time

1. Read the report, then the diff of the source yourself.
2. `git merge --no-ff --no-commit <branch>`, then `uv run scripts/ps-parallel.py merge <module-path>`, and
   work through its output as in `parallel.md` > Menggabung.
3. Generated files are built again, never merged by hand: minified scripts, class maps, search indexes.
4. Adjust what names the old number when the script renumbered an upgrade: README, expected versions in
   specs. Recount what both sides changed: numbers of hooks, tables and settings in specs.
5. `--pair-check`, `--reconcile`, `ps-spec-lint.py`; duplicate ids in translation files; `php -l`.
6. `context_in_git` was false → run the phase's `_bmad-output/context-commands.sh` here, with the new
   upgrade number.
7. Run the scenarios that either side touched: `ps-scenario-run.py --only-file a,b,c`. A quick look, not a verdict.
8. Commit the merge. This is the one difference from `parallel.md`, which validates before the commit: the
   integration branch is not the main line, and `check` lists the branch under `merged_unvalidated` until
   the closing validation.

The warnings of a phase come along in the plan's `Warning validate` section. Note beside the release phase
in the roadmap which of them that phase should repair.

## Close

1. After the last merge, one full psm-validate on the integration branch. The next phase is the release
   phase → do its repairs first and validate once, in release mode, instead of twice.
2. Specs that were green in their branch and fail now usually relied on what another spec left behind:
   give them their own `given` (`acceptance.md` > Saat menerapkan).
3. `ready` → `pasca-merge <branch>: ready` for every merged branch, and the rest of `parallel.md` >
   Sesudah merge. Roadmap phases are set to `done` by their branch; check them with `status`.
4. One report for Budi: per phase what a shopper or merchant sees, the assumptions the agents made that Budi
   would notice, known limits, what was not tested. Then one closing question for the main line, push and tag.
5. Name the worktrees and branches Budi may delete. You never delete them.

Interrupted? Roadmap, branches, memlog and brief hold the state: `ps-parallel.py check` on the integration
branch shows who is still `active` and what is `merged_unvalidated`. Go on from there.
