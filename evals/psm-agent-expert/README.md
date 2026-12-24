# psm-agent-expert evals

Five quality cases for `psm-agent-expert`, run with the `bmad-eval` skill.

- Each case stages a client project: `files/config.toml` as `_bmad/config.toml`
  (targets `1.7.8,8.1,9.1`, multistore `tidak`, conversation in Indonesian, documents in English),
  the agent rule files, the installed psm scripts and the knowledge base under `_bmad/psm/memory/`
  (including `project-index.md` and `tech/live-store.md`).
- `psm-cross-version`, `psm-validate` and `psm-module-context` are staged beside the skill because
  its answer route reads their catalogs.
- `record-project-fact` writes to the knowledge base; the other four must leave the workspace
  untouched.

Run:

```
uv run .claude/skills/bmad-eval/scripts/run_evals.py \
  --cases evals/psm-agent-expert/cases.json --skill-path .claude/skills/psm-agent-expert \
  --output-dir .claude/skills/psm-agent-expert/.eval-results --mode quality \
  --label psm-agent-expert-quality --runs 3
```

Grade each case folder with the grader in `bmad-eval/references/grader.md`. For
`record-project-fact` give the grader `_bmad/psm/memory/` as the fixture to diff against.
