#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""Write the psm language rule into the project's agent instruction files.

Why: skills load `communication_language` once, at activation. A long session gets its context
compacted, the summary drops the rule, and the model drifts into another language or dialect
(seen 2026-12-08 on a local model in omp, six minutes after a compaction). `AGENTS.md` (omp, opencode, Codex, ...) and `CLAUDE.md` (Claude Code) are
re-loaded as standing instructions, so a rule written there survives compaction.

The rule lives in one marked block; everything else in the file is left untouched:

  <!-- psm:agent-rules:start ... -->
  ...
  <!-- psm:agent-rules:end -->

- file absent           -> created with the block
- block present (once)  -> block replaced (no write if identical)
- no block              -> block appended after the existing content
- malformed markers     -> file left as is, reported as error (exit 1)

Values come from resolve-psm-config.py (same resolution every psm skill uses).

Usage:
  uv run write-agent-rules.py --project-root /abs/path [--files AGENTS.md,CLAUDE.md] [--dry-run]

Output: JSON {"status": "ok"|"error", "communication_language", "document_output_language",
              "files": [{"path", "action": created|updated|appended|unchanged|error, "error"?}]}
Exit: 0 ok, 1 a file had malformed markers, 2 input error.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

START = "<!-- psm:agent-rules:start (managed by psm-setup; change it by re-running psm-setup) -->"
START_PREFIX = "<!-- psm:agent-rules:start"
END = "<!-- psm:agent-rules:end -->"
DEFAULT_FILES = ("AGENTS.md", "CLAUDE.md")


def load_resolver():
    path = Path(__file__).resolve().parent / "resolve-psm-config.py"
    spec = importlib.util.spec_from_file_location("resolve_psm_config", path)
    if not (spec and spec.loader):
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_block(comm, doc):
    """Return the managed block (no trailing newline).

    The language values are copied verbatim from psm-setup's answers — no per-language rules
    here; what to allow or exclude belongs in the configured value itself.
    """
    lines = [
        START,
        "## Language",
        "",
        f"- Talk to the user in: {comm}",
        f"- Write documents and artifacts in: {doc}",
        "- These hold for the whole session, including after the context is compacted or"
        " summarized. Check them again before every message to the user.",
        "- Never drift into another language or dialect unless the user asks.",
        "- Machine tokens (code, file names, config keys, JSON fields, `<!-- psm:… -->` markers)"
        " stay as they are.",
        END,
    ]
    return "\n".join(lines)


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
    ap = argparse.ArgumentParser(description="Write the psm language rule into AGENTS.md/CLAUDE.md.",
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
    if not (root / "_bmad" / "config.yaml").is_file():
        print(f"error: no _bmad/config.yaml under {root} — run the merge step first", file=sys.stderr)
        return 2
    names = [n.strip() for n in args.files.split(",") if n.strip()]
    if not names:
        print("error: --files is empty", file=sys.stderr)
        return 2

    cfg = load_resolver().resolve(root, warn_ms_default=False)
    comm, doc = cfg["communication_language"], cfg["document_output_language"]
    block = build_block(comm, doc)

    results, failed = [], False
    for name in names:
        path = root / name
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
            path.write_text(new, encoding="utf-8")
        results.append({"path": str(path), "action": action})

    print(json.dumps({"status": "error" if failed else "ok", "dry_run": args.dry_run,
                      "communication_language": comm, "document_output_language": doc,
                      "files": results}, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
