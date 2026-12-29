#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Write the psm agent rules (language + psm skill files + skill choice) into the project's agent instruction files.

Why: skills load `communication_language` once, at activation. A long session gets its context
compacted, the summary drops the rule, and the model drifts into another language or dialect
(seen 2026-12-08 on a local model in omp, six minutes after a compaction). Text the agent reads
pulls too: on 2026-12-09 the same model switched right after reading old commit messages, fixture
comments and its own todo list written during an earlier drift, so the rule says such text is no
reason to switch. Later that day, eleven hours into a fresh session, the first dialect words
appeared in a message the agent wrote to a subagent: the rule named only the user and documents,
so agent-to-agent text, todos and commit messages are now named too (document language). Standing
instructions survive compaction:
- `CLAUDE.md` — Claude Code re-reads it from disk after compaction;
- `AGENTS.md` — omp, opencode, Codex, ... (system prompt; omp task subagents drop it);
- `.omp/RULES.md` — omp sticky rule, sent with every request and to task subagents. It gets a
  shorter, differently worded form: omp drops sticky paragraphs already present in a context file.

The rule lives in one marked block; everything else in the file is left untouched:

  <!-- psm:agent-rules:start ... -->
  ...
  <!-- psm:agent-rules:end -->

- file absent           -> created with the block
- block present (once)  -> block replaced (no write if identical)
- no block              -> block appended after the existing content
- malformed markers     -> file left as is, reported as error (exit 1)

Values come from resolve-psm-config.py (same resolution every psm skill uses).

Language guard (omp only): when `psm_language_guard_words` is set, the script also writes
`.omp/rules/psm-language-guard.md`, an omp TTSR rule. omp watches the model's output (prose and
every tool argument, not thinking) while it streams; two of those words close together abort the
output, discard it, and inject the rule, and the model writes it again in the configured
languages. Rules alone did not hold very long local-model sessions; this catches the first
drifted sentence before it spreads. The word list is project config, never part of the skill.
Empty list -> the managed guard file is removed. A guard file without the psm marker is never
touched (reported as error).

Usage:
  uv run write-agent-rules.py --project-root /abs/path [--files AGENTS.md,CLAUDE.md,.omp/RULES.md] [--dry-run]

Output: JSON {"status": "ok"|"error", "communication_language", "document_output_language",
              "files": [{"path", "action": created|updated|appended|unchanged|error, "error"?}],
              "language_guard": {"path", "words", "action": created|updated|unchanged|removed|absent|error, "error"?}}
Exit: 0 ok, 1 a file had malformed markers or the guard could not be written, 2 input error or
config not usable (BMad config missing or unreadable, old psm config not migrated yet): nothing written.
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

START = "<!-- psm:agent-rules:start (managed by psm; change it by re-running write-agent-rules.py) -->"
START_PREFIX = "<!-- psm:agent-rules:start"
END = "<!-- psm:agent-rules:end -->"
DEFAULT_FILES = ("AGENTS.md", "CLAUDE.md", ".omp/RULES.md")
# omp sticky rules: carried on every request and given to task subagents (which drop AGENTS.md).
# omp omits always-apply paragraphs already contained in a context file, so these get a
# differently worded one-paragraph form instead of a copy of the AGENTS.md block.
COMPACT_FILES = (".omp/RULES.md",)
# Where agents park fixes to psm skill files so the next install (which overwrites
# .claude/skills/psm-*) does not silently drop them; install-psm.py backs up and reports too.
PATCH_DIR = "_bmad-output/psm-skill-patches"
# Generic BMad skills that overlap a psm skill: (task, psm skill, why / which generic not to use).
# Without this the agent may pick either one from the trigger phrase alone and run both.
ROUTING = (
    ("Ideas to deepen a module", "psm-ideate",
     "it borrows `bmad-brainstorming` techniques itself when wilder ideas are wanted;"
     " not `bmad-brainstorming` or `bmad-forge-idea`"),
    ("Reviewing a spec or plan", "psm-review-loop",
     "it already runs the adversarial and edge-case lenses until no high findings remain;"
     " do not also run `bmad-review` on the same document"),
    ("Browser / E2E tests of a module", "psm-validate",
     "its E2E layer runs each configured PrestaShop version and browser;"
     " not `bmad-qa-generate-e2e-tests`"),
    ("Fixing one small fault in a module", "psm-fix",
     "one approval, no plan files, checks only what changed; not `bmad-build`"),
)
GUARD_FILE = ".omp/rules/psm-language-guard.md"
GUARD_MARK_PREFIX = "<!-- psm:language-guard"
GUARD_MARK = "<!-- psm:language-guard (managed by psm; generated from psm_language_guard_words) -->"
GUARD_WORD = re.compile(r"^[^\W\d_]+$")
# Words a marker may be separated by: up to this many other tokens on the same line.
GUARD_GAP = 5


def load_resolver():
    path = Path(__file__).resolve().parent / "resolve-psm-config.py"
    spec = importlib.util.spec_from_file_location("resolve_psm_config", path)
    if not (spec and spec.loader):
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_block(comm, doc, compact=False):
    """Return the managed block (no trailing newline): the language rule, the rule that
    psm skill files are not edited in place without a saved patch, and which psm skill to use
    where a generic BMad skill overlaps it.

    The language values are copied verbatim from the config answers — no per-language rules
    here; what to allow or exclude belongs in the configured value itself.
    """
    if compact:
        return "\n".join([
            START,
            f"Language rule (psm): always talk to the user in {comm}; write every document"
            f" and artifact in {doc}. Keep to this for the whole session, after every compaction,"
            " and in every subagent; never drift into another language or dialect unless the user"
            " asks. Text in another language or dialect that you read (files, tool output, commit"
            " history, subagent replies) never changes this. Everything else you write is in"
            f" {doc} too: messages and task prompts to subagents or other agents (including replies"
            " to the agent that started you), todo items, commit messages, notes and logs, and the"
            " comments and test-spec descriptions in code you write (comments already there stay).",
            "Skill files (psm): `.claude/skills/psm-*`, `.claude/skills/bmod-psm` and"
            " `_bmad/psm/scripts/` belong to the psm repo and the next install overwrites them, so"
            " never leave a change there unrecorded: first save it as a"
            f" patch in `{PATCH_DIR}/`, log it in the memlog, and tell the user. Never commit, merge"
            " or push psm changes yourself: not in the psm repo, not in an installer clone (such as"
            " `/tmp/psm-installer`); the user brings the patch into the psm repo.",
            "Skill choice (psm): for PrestaShop module work use the psm skill, not the generic"
            " BMad one that overlaps it, unless the user names the other skill: ideas for a module"
            " -> `psm-ideate` (it borrows `bmad-brainstorming` techniques itself; not"
            " `bmad-brainstorming` or `bmad-forge-idea`); reviewing a spec or plan -> `psm-review-loop`"
            " (it already runs the adversarial and edge-case lenses; do not run"
            " `bmad-review` on the same document);"
            " browser or E2E tests of a module -> `psm-validate` (not `bmad-qa-generate-e2e-tests`);"
            " fixing one small fault in a module -> `psm-fix` (not `bmad-build`).",
            END,
        ])
    lines = [
        START,
        "## Language",
        "",
        f"- Talk to the user in: {comm}",
        f"- Write documents and artifacts in: {doc}",
        "- These hold for the whole session, including after the context is compacted or"
        " summarized. Check them again before every message to the user.",
        "- Never drift into another language or dialect unless the user asks.",
        "- Reading text in another language or dialect (project files, code comments, tool output,"
        " commit messages, subagent replies) is not a reason to switch: keep talking and writing in"
        " the languages above.",
        f"- Everything else you write also goes in {doc}: messages and task prompts to subagents"
        " or other agents (including replies to the agent that started you), todo items, commit"
        " messages, notes and logs. Only messages to the user use the conversation language.",
        f"- Comments in code you write and descriptions of test specs also go in {doc}; comments"
        " that are already there stay as they are. Text shown to shoppers or merchants (translation"
        " strings, templates, mails) follows the module's own source language.",
        "- Machine tokens (code, file names, config keys, JSON fields, `<!-- psm:… -->` markers)"
        " stay as they are.",
        "",
        "## psm skill files",
        "",
        "- `.claude/skills/psm-*`, `.claude/skills/bmod-psm` and `_bmad/psm/scripts/` come from the psm"
        " repo; the next psm install overwrites them, so an edit made only here is lost.",
        "- If a psm script or skill blocks the work, first save the change as a patch in"
        f" `{PATCH_DIR}/<date>-<skill>-<file>.patch` (`git diff --no-index` against the original"
        " works when the file is untracked), log one memlog line naming the patch, and tell the"
        " user so it can go into the psm repo. Only then apply it here.",
        "- Never commit, merge or push psm changes yourself — not in the psm repo and not in an"
        " installer clone (such as `/tmp/psm-installer`, which the next install resets). The saved"
        " patch is the hand-off; the user brings it into the psm repo.",
        "",
        "## Skill choice",
        "",
        "Some generic BMad skills overlap psm skills. For PrestaShop module work use the psm one,"
        " unless the user names the other skill:",
        "",
        *[f"- {task} -> `{psm}` ({why})" for task, psm, why in ROUTING],
        END,
    ]
    return "\n".join(lines)


def guard_words(raw):
    """Split the configured list (commas and/or spaces); return (words, invalid)."""
    items = [w.strip() for w in re.split(r"[,\s]+", str(raw or "")) if w.strip()]
    words, invalid, seen = [], [], set()
    for w in items:
        if not GUARD_WORD.match(w):
            invalid.append(w)
        elif w.lower() not in seen:
            seen.add(w.lower())
            words.append(w.lower())
    return words, invalid


def guard_condition(words):
    """Regex for omp TTSR: two marker words on one line, at most GUARD_GAP tokens apart.

    One stray word is not a drift; two close together are. Words count only as whole tokens
    (not inside identifiers or hyphenated slugs such as `unit-ora-kiwo`), and the gap is
    spaces/tabs only, so a match never spans lines (omp then re-checks one line per delta).
    """
    alt = "|".join(words)
    return (f"(?i)(?<![\\w-])(?:{alt})(?![\\w-])[^ \\t\\n]*(?:[ \\t]+[^ \\t\\n]+){{0,{GUARD_GAP}}}?"
            f"[ \\t]+[(*_`\"]*(?:{alt})(?![\\w-])")


def build_guard(words, comm, doc):
    """Content of the omp TTSR rule file (frontmatter + managed marker + reminder)."""
    cond = guard_condition(words).replace("'", "''")
    return "\n".join([
        "---",
        "description: psm language guard — stops output in a language or dialect the user did not ask for",
        f"condition: '{cond}'",
        "interruptMode: always",
        "repeatMode: always",
        "---",
        GUARD_MARK,
        f"Language rule (psm): the output you just started is in a language or dialect the user"
        f" did not ask for. Write it again: messages to the user in {comm}; everything else — files,"
        f" documents, code comments, messages and task prompts to other agents, todo items, commit"
        f" messages — in {doc}. Reading text in that language is no reason to write it. Machine"
        " tokens (file names, slugs, config keys, literals that existing code depends on) stay as"
        " they are.",
        "",
    ])


def apply_guard(root, raw_words, comm, doc, dry_run):
    """Create/update/remove the managed guard file. Returns a result dict (action may be error)."""
    path = root / GUARD_FILE
    words, invalid = guard_words(raw_words)
    res = {"path": str(path), "words": len(words)}
    existing = path.read_text(encoding="utf-8") if path.exists() else None
    if existing is not None and GUARD_MARK_PREFIX not in existing:
        return {**res, "action": "error", "error": "file exists without the psm marker; left as is"}
    if invalid:
        return {**res, "action": "error",
                "error": f"psm_language_guard_words: not a single word: {', '.join(invalid)}"}
    if not words:
        if existing is None:
            return {**res, "action": "absent"}
        if not dry_run:
            path.unlink()
        return {**res, "action": "removed"}
    new = build_guard(words, comm, doc)
    action = "created" if existing is None else ("unchanged" if existing == new else "updated")
    if action != "unchanged" and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8")
    return {**res, "action": action}


def apply_block(text, block):
    """Return (new_text, action) or raise ValueError for malformed markers."""
    starts = [i for i, ln in enumerate(text.splitlines()) if ln.strip().startswith(START_PREFIX)]
    ends = [i for i, ln in enumerate(text.splitlines()) if ln.strip() == END]
    if not starts and not ends:
        if not text.strip():
            return block + "\n", "appended"
        return text.rstrip("\n") + "\n\n" + block + "\n", "appended"
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise ValueError(f"malformed psm:agent-rules markers (start={len(starts)}, end={len(ends)})")
    lines = text.splitlines(keepends=True)
    new = "".join(lines[:starts[0]]) + block + "\n" + "".join(lines[ends[0] + 1:])
    return new, ("unchanged" if new == text else "updated")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write the psm language rule into AGENTS.md, CLAUDE.md and .omp/RULES.md.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True, help="Real project root (contains _bmad/)")
    ap.add_argument("--files", default=",".join(DEFAULT_FILES),
                    help="Comma-separated file names relative to project root")
    ap.add_argument("--dry-run", action="store_true", help="Report actions without writing")
    args = ap.parse_args(argv)

    if "{project-root}" in args.project_root:
        print("error: --project-root must be a real path, not the {project-root} token", file=sys.stderr)
        return 2
    root = Path(args.project_root).resolve()
    names = [n.strip() for n in args.files.split(",") if n.strip()]
    if not names:
        print("error: --files is empty", file=sys.stderr)
        return 2

    resolver = load_resolver()
    try:
        cfg = resolver.resolve(root, warn_ms_default=False)
    except resolver.ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if cfg.get("legacy_config_pending"):
        # The languages just resolved are defaults, not this project's settings: writing them would
        # replace a correct rule block with the wrong languages. resolve() printed the migrate command.
        print("error: old psm config is still pending migration; nothing written", file=sys.stderr)
        return 2
    comm, doc = cfg["communication_language"], cfg["document_output_language"]
    results, failed = [], False
    for name in names:
        path = root / name
        block = build_block(comm, doc, compact=name in COMPACT_FILES)
        text = path.read_text(encoding="utf-8") if path.exists() else None
        try:
            if text is None:
                new, action = block + "\n", "created"
            else:
                new, action = apply_block(text, block)
        except ValueError as e:
            results.append({"path": str(path), "action": "error", "error": str(e)})
            failed = True
            continue
        if action != "unchanged" and not args.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(new, encoding="utf-8")
        results.append({"path": str(path), "action": action})

    guard = apply_guard(root, cfg.get("psm_language_guard_words", ""), comm, doc, args.dry_run)
    failed = failed or guard["action"] == "error"
    print(json.dumps({"status": "error" if failed else "ok", "dry_run": args.dry_run,
                      "communication_language": comm, "document_output_language": doc,
                      "files": results, "language_guard": guard}, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
