#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Move the closed part of a psm plan into an archive file, so the active plan stays small.

Why: plans grow cycle after cycle (bankwire's .psm-develop-plan.md reached 1.1 MB, larger than
the local model's whole context). Every review round, resume and validation re-reads it.
Closed items only matter when an old decision is questioned; they move to an archive next to
the plan and the active plan keeps a pointer to it.

Sections are '## <heading>' blocks; a section's status is its first 'Status: <x>' line (the
same marker ps-module-inventory --pair-check reads). Closed = diterapkan or batal.

- Plan with Status markers (.psm-develop-plan.md, written by psm-plan / psm-develop):
  archives only when NO item is open (any other status, including a misspelt one, is open
  -> exit 1, nothing written). Then every section moves except the preamble (text before the
  first '##') and the --keep sections. The companion .json (same name) moves its items the
  same way; other top-level keys (verify_attempts, ...) stay.
- Plan without markers (.psm-cross-plan.md, .psm-optimize-plan.md): pass --whole once the
  caller has decided the cycle is closed; every section except the preamble and --keep moves.

Archive files: <plan stem>.archive.md (appended, one block per run, opened by
'<!-- psm:plan-archive ... -->') and, for a companion, <plan stem>.archive.json
({"archives": [{"date", "label", "plan", "items"}]}). The active plan gets one pointer line
ending in '<!-- psm:plan-archive -->' at the end of its preamble.

The preamble stays in the active plan (it holds the machine lines `verify_attempts:` and
`Multistore:`), but its title and decisions describe the cycle that just closed. Each archive
block therefore opens with a quoted copy of the preamble as it was ('Plan opener at archive
time'), so the caller can rewrite the opener for the new cycle without losing the old one
(`preamble_copied` in the output).

Usage:
  uv run ps-plan-archive.py --plan <module-path>/.psm-develop-plan.md [--keep "<heading prefix>"]...
                            [--label "release 1.0.33"] [--whole] [--dry-run]

Output JSON: {"status": archived|nothing_to_archive|open_items|no_markers, "dry_run", "plan",
  "archive", "moved_sections", "kept_sections", "moved_items", "open_items", "unknown_status",
  "preamble_copied", "bytes_before", "bytes_after"}
Exit: 0 archived or nothing to archive, 1 refused (open items / no markers without --whole),
2 input error.
"""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

CLOSED = {"diterapkan", "batal"}
KNOWN = CLOSED | {"direncanakan"}
STATUS_RE = re.compile(r"^\s*(?:-\s+)?Status\s*:\s*(\S+)", re.IGNORECASE)
H2_RE = re.compile(r"^##\s+(.+?)\s*$")
POINTER_MARK = "<!-- psm:plan-archive -->"


def split_sections(text):
    """(preamble lines, [(heading, lines)]) — lines keep their newlines."""
    preamble, sections = [], []
    for line in text.splitlines(keepends=True):
        h = H2_RE.match(line.rstrip("\n"))
        if h:
            sections.append((h.group(1), [line]))
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
    return preamble, sections


def status_of(lines):
    for line in lines[1:]:
        m = STATUS_RE.match(line.replace("*", ""))
        if m:
            return m.group(1)
    return None


def archive_paths(plan):
    stem = plan.name[:-3] if plan.name.endswith(".md") else plan.name
    return plan.with_name(stem + ".archive.md"), plan.with_name(stem + ".archive.json"), plan.with_name(stem + ".json")


def with_pointer(preamble, archive_name):
    body = "".join(ln for ln in preamble if POINTER_MARK not in ln).rstrip("\n")
    pointer = (f"Archive: {archive_name} — closed items of earlier cycles; read it only when an old "
               f"decision matters. {POINTER_MARK}\n")
    return (body + "\n\n" if body else "") + pointer + "\n"


def quoted_preamble(preamble):
    """The plan opener as a blockquote for the archive block ('' when it holds nothing but the pointer)."""
    lines = [ln.rstrip("\n") for ln in preamble if POINTER_MARK not in ln]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    return "### Plan opener at archive time\n\n" + "\n".join(("> " + ln).rstrip() for ln in lines) + "\n\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Archive the closed part of a psm plan.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True, help="<module-path>/.psm-develop-plan.md (or another psm plan)")
    ap.add_argument("--keep", action="append", default=[],
                    help="heading prefix of a section that stays active (repeatable)")
    ap.add_argument("--label", default="cycle closed", help="names the archive block, e.g. 'release 1.0.33'")
    ap.add_argument("--whole", action="store_true", help="plan without Status markers: archive all but preamble/--keep")
    ap.add_argument("--dry-run", action="store_true", help="report without writing")
    a = ap.parse_args(argv)

    plan = Path(a.plan)
    if "{project-root}" in a.plan or not plan.is_file():
        print(f"error: plan not found (real path needed): {a.plan}", file=sys.stderr)
        return 2
    text = plan.read_text(encoding="utf-8")
    preamble, sections = split_sections(text)
    archive_md, archive_json, companion = archive_paths(plan)
    keep = lambda heading: any(heading.startswith(k) for k in a.keep)
    statuses = {h: status_of(lines) for h, lines in sections}
    marked = any(s is not None for s in statuses.values())
    open_items = [h for h, s in statuses.items() if s is not None and s.lower() not in CLOSED and not keep(h)]
    unknown = [{"section": h, "status": s} for h, s in statuses.items() if s is not None and s.lower() not in KNOWN]
    moved = [(h, lines) for h, lines in sections if not keep(h)]
    kept = [(h, lines) for h, lines in sections if keep(h)]
    out = {"status": None, "dry_run": a.dry_run, "plan": str(plan), "archive": str(archive_md),
           "moved_sections": len(moved), "kept_sections": [h for h, _ in kept], "moved_items": 0,
           "open_items": open_items, "unknown_status": unknown, "preamble_copied": False,
           "bytes_before": len(text.encode()),
           "bytes_after": len(text.encode())}

    def emit(code):
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return code

    if not moved:
        out["status"] = "nothing_to_archive"
        return emit(0)
    if not marked and not a.whole:
        out["status"] = "no_markers"
        return emit(1)
    if open_items:
        out["status"] = "open_items"
        return emit(1)

    plan_json, json_items_moved = None, []
    if companion.is_file():
        try:
            plan_json = json.loads(companion.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"error: companion {companion.name} is not valid JSON: {e}", file=sys.stderr)
            return 2
        items = plan_json.get("items", [])
        kept_names = {h for h, _ in kept}
        open_json = [str(it.get("function")) for it in items
                     if str(it.get("status", "")).lower() not in CLOSED and str(it.get("function")) not in kept_names]
        if open_json:
            out.update(status="open_items", open_items=sorted(set(open_items + open_json)))
            return emit(1)
        json_items_moved = [it for it in items if str(it.get("function")) not in kept_names]
        plan_json["items"] = [it for it in items if str(it.get("function")) in kept_names]
    out["moved_items"] = len(json_items_moved)

    now = datetime.now()
    opener = quoted_preamble(preamble)
    out["preamble_copied"] = bool(opener)
    new_text = with_pointer(preamble, archive_md.name) + "".join("".join(lines) for _, lines in kept)
    block = (f"<!-- psm:plan-archive date={now:%Y-%m-%dT%H:%M} label=\"{a.label}\" from={plan.name} -->\n"
             f"# Archived {now:%Y-%m-%d} — {a.label}\n\n" + opener + "".join("".join(lines) for _, lines in moved))
    old_archive = archive_md.read_text(encoding="utf-8") if archive_md.is_file() else ""
    archive_text = (old_archive.rstrip("\n") + "\n\n" if old_archive.strip() else "") + block.rstrip("\n") + "\n"
    out.update(status="archived", bytes_after=len(new_text.encode()))
    if a.dry_run:
        return emit(0)

    archive_md.write_text(archive_text, encoding="utf-8")
    if plan_json is not None:
        store = json.loads(archive_json.read_text(encoding="utf-8")) if archive_json.is_file() else {"archives": []}
        store.setdefault("archives", []).append({"date": f"{now:%Y-%m-%dT%H:%M}", "label": a.label,
                                                 "plan": companion.name, "items": json_items_moved})
        archive_json.write_text(json.dumps(store, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        companion.write_text(json.dumps(plan_json, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    plan.write_text(new_text, encoding="utf-8")
    return emit(0)


if __name__ == "__main__":
    sys.exit(main())
