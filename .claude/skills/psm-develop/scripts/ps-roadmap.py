#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Where a module stands on its roadmap: how many phases are done, and the command for the next one.

Why: a module built in many phases outlives every session, and "how many phases are there", "what is
next" and "what do I type in a new session" were asked again after each of them (carousel, December
2026). The answer has to come from files, not from the memory of a session.

The roadmap is <module-path>/.psm-roadmap.md: prose for the user, plus a few machine lines per phase.
It is written by hand (psm-plan); this script reads it and changes only the machine lines.

  ps-roadmap.py status <module-path>
  ps-roadmap.py set <module-path> --phase 3 --status planned --functions "look-discount; bag-discount"
  ps-roadmap.py set <module-path> --phase 3 --status done

FORMAT OF ONE PHASE

  ## Phase 3 — Discounts <!-- psm:phase 3 -->
  Status: open
  Depends: 1, 2
  Functions: look-discount; bag-discount

  Goal, scope and "Done when" as prose.

- The marker names the phase: digits, optionally one letter (5b goes between 5 and 6). The heading
  text may be in any language and holds the same number. The order in the file is the build order.
- Status: open (not planned yet) | planned (plan approved, being built) | done | dropped.
- Depends: numbers of phases that must be done first, or `none`. Without the line the phase needs
  every earlier phase.
- Functions: the `function` names of its items in .psm-develop-plan.json, separated by `;`. They are
  the evidence: `done` is refused while one of them is not `diterapkan` (or `batal`) in the plan or
  its archive.
  A phase that was finished before the roadmap existed has no such line and is taken at its word.

OUTPUT (status, and set after writing)

  {"exists": bool, "path", "total", "done", "dropped",
   "next": {"phase", "title", "status", "step"} | null, "command": str | null,
   "also_ready": [phase], "waiting": [{"phase", "for": [phase]}],
   "phases": [{"phase", "title", "status", "depends": [phase] | null, "functions": [str]}],
   "problems": [str]}

  total and done do not count dropped phases. step: plan -> /psm-plan, build and verify ->
  /psm-develop (verify = everything is applied, only the validation is open), release = every phase
  is closed -> /psm-validate. also_ready: open phases that wait for nothing, so they can be planned
  now or built beside the next one.

EXIT: 0 fine (also without a roadmap: exists false); 1 problems, or a refused `set` (nothing
written); 2 wrong input.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROADMAP = ".psm-roadmap.md"
PLAN_JSON = ".psm-develop-plan.json"
ARCHIVE_JSON = ".psm-develop-plan.archive.json"
STATUSES = ("open", "planned", "done", "dropped")
CLOSED = ("done", "dropped")
APPLIED = ("diterapkan", "applied")
CANCELLED = "batal"

H2_RE = re.compile(r"^##\s+(.+?)\s*$")
MARK_RE = re.compile(r"\s*<!--\s*psm:phase\s+(\S+?)\s*-->\s*$")
PHASE_RE = re.compile(r"^[0-9]+[a-z]?$")
FIELD_RE = re.compile(r"^(Status|Depends|Functions):[ \t]*(.*?)[ \t]*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


class InputError(Exception):
    """Wrong input: exit 2."""


def title_of(heading, phase):
    """`Phase 3 — Discounts` -> `Discounts`; a heading without a title stays as it is."""
    m = re.match(rf"^.*?\b{re.escape(phase)}\b\s*[—–:.\-]*\s*(.*)$", heading)
    return (m.group(1) if m else "") or heading


def parse(text):
    """(phases, problems). A phase also carries `lines`: field name -> line index, and `at`."""
    phases, problems, current, fenced = [], [], None, False
    for i, raw in enumerate(text.splitlines()):
        if FENCE_RE.match(raw):
            fenced = not fenced
        if fenced:
            continue
        h = H2_RE.match(raw)
        if h:
            mark = MARK_RE.search(h.group(1))
            current = {"phase": None, "heading": MARK_RE.sub("", h.group(1)), "at": i, "lines": {}}
            if mark:
                current.update(phase=mark.group(1), title=title_of(current["heading"], mark.group(1)),
                               status=None, depends=None, functions=[])
                phases.append(current)
            continue
        field = FIELD_RE.match(raw)
        if not field or current is None:
            continue
        name, value = field.groups()
        if current["phase"] is None:
            if name == "Status":
                problems.append(f"line {i + 1}: section '{current['heading']}' has a Status line but no "
                                "phase marker (<!-- psm:phase N -->), so it is not counted")
            continue
        if name in current["lines"]:
            problems.append(f"phase {current['phase']}: second {name} line (line {i + 1}) is ignored")
            continue
        current["lines"][name] = i
        if name == "Status":
            current["status"] = value
        elif name == "Functions":
            current["functions"] = [f.strip() for f in value.split(";") if f.strip()]
        elif value.lower() == "none":
            current["depends"] = []
        else:
            current["depends"] = [d for d in re.split(r"[,\s]+", value) if d]
    phases = [p for p in phases if p["phase"] is not None]
    return phases, problems + check(phases)


def check(phases):
    problems, seen, owner = [], set(), {}
    known = {p["phase"] for p in phases}
    for p in phases:
        n = p["phase"]
        if not PHASE_RE.match(n):
            problems.append(f"phase {n}: the marker takes digits and at most one letter")
        if n in seen:
            problems.append(f"phase {n} appears twice")
        seen.add(n)
        if not re.search(rf"\b{re.escape(n)}\b", p["heading"]):
            problems.append(f"phase {n}: the heading '{p['heading']}' names another number")
        if p["status"] not in STATUSES:
            problems.append(f"phase {n}: status {p['status']!r} is not one of {', '.join(STATUSES)}")
        for d in p["depends"] or []:
            if d not in known or d == n:
                problems.append(f"phase {n}: Depends names {d}, which is not another phase")
        for f in p["functions"]:
            if owner.setdefault(f, n) != n:
                problems.append(f"function {f} belongs to phase {owner[f]} and to phase {n}")
    return problems


def plan_status(module):
    """{function: status} of the archive and the plan; the plan is newer and wins."""
    found = {}
    for name, items_of in ((ARCHIVE_JSON, lambda d: [i for a in d.get("archives", []) for i in a.get("items", [])]),
                           (PLAN_JSON, lambda d: d.get("items", []))):
        path = module / name
        if not path.is_file():
            continue
        try:
            items = items_of(json.loads(path.read_text(encoding="utf-8")))
            found.update({str(i.get("function")): str(i.get("status", "")).lower() for i in items})
        except (OSError, ValueError, AttributeError, TypeError) as e:
            raise InputError(f"{path} is not readable as a plan: {e}") from e
    return found


def not_applied(phase, plan):
    """Functions of the phase that are still owed; one that was cancelled in the plan is not."""
    return [f for f in phase["functions"] if plan.get(f) not in (*APPLIED, CANCELLED)]


def evidence_problems(phases, plan):
    problems = []
    for p in phases:
        n = p["phase"]
        if p["status"] == "done":
            problems += [f"phase {n} is done, but the plan does not show {f} as applied "
                         f"({plan.get(f) or 'not in the plan'})" for f in not_applied(p, plan)]
        elif p["status"] == "planned":
            problems += [f"phase {n} is planned, but {f} is in no plan" for f in p["functions"] if f not in plan]
    return problems


def unmet(phases):
    """{phase: [phases it still waits for]} of every phase that is not closed."""
    closed = {p["phase"] for p in phases if p["status"] in CLOSED}
    out, earlier = {}, []
    for p in phases:
        needs = earlier if p["depends"] is None else p["depends"]
        if p["status"] not in CLOSED:
            out[p["phase"]] = [d for d in needs if d not in closed]
        earlier = [*earlier, p["phase"]]
    return out


def report(module, shown):
    path = module / ROADMAP
    out = {"exists": path.is_file(), "path": str(Path(shown) / ROADMAP), "total": 0, "done": 0, "dropped": 0,
           "next": None, "command": None, "also_ready": [], "waiting": [], "phases": [], "problems": []}
    if not out["exists"]:
        return out
    phases, problems = parse(path.read_text(encoding="utf-8"))
    plan = plan_status(module)
    problems += evidence_problems(phases, plan)
    if not phases:
        problems.append("no phase found: each phase is a '## ' section with a <!-- psm:phase N --> marker")
    live = [p for p in phases if p["status"] != "dropped"]
    waits = unmet(phases)
    ready = [p for p in phases if p["phase"] in waits and not waits[p["phase"]]]
    # A phase that is already planned goes first: its plan was written for the code as it is now.
    ready.sort(key=lambda p: p["status"] != "planned")
    out.update(total=len(live), done=sum(p["status"] == "done" for p in live), dropped=len(phases) - len(live),
               waiting=[{"phase": n, "for": w} for n, w in waits.items() if w],
               phases=[{k: p[k] for k in ("phase", "title", "status", "depends", "functions")} for p in phases],
               problems=problems)
    if ready:
        first = ready[0]
        if first["status"] != "planned":
            step, command = "plan", f"/psm-plan {shown} — phase {first['phase']}: {first['title']}"
        else:
            built = first["functions"] and not not_applied(first, plan)
            step, command = "verify" if built else "build", f"/psm-develop {shown}"
        out["next"] = {"phase": first["phase"], "title": first["title"], "status": first["status"], "step": step}
        out["command"] = command
        out["also_ready"] = [p["phase"] for p in ready[1:] if p["status"] == "open"]
    elif waits:
        problems.append("no phase can start: the Depends lines of the open phases wait for each other")
    elif live:
        out["next"] = {"phase": None, "title": None, "status": None, "step": "release"}
        out["command"] = f"/psm-validate {shown}"
    return out


def write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def change(module, number, status, functions):
    """Write the machine lines of one phase. Returns the reason of a refusal, or None."""
    path = module / ROADMAP
    if not path.is_file():
        raise InputError(f"no roadmap: {path}")
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    phases, _ = parse(text)
    hits = [p for p in phases if p["phase"] == number]
    if len(hits) != 1:
        raise InputError(f"phase {number} appears {len(hits)} times in {path} (phases: "
                         f"{', '.join(p['phase'] for p in phases) or 'none'})")
    phase = dict(hits[0])
    if functions is not None:
        phase["functions"] = [f.strip() for f in functions.split(";") if f.strip()]
    plan = plan_status(module)
    if status == "planned" and not phase["functions"]:
        return "planned needs the function names of the plan (--functions)"
    if status == "planned":
        missing = [f for f in phase["functions"] if f not in plan]
        if missing:
            return f"not in {PLAN_JSON}: {'; '.join(missing)}"
    if status == "done" and not_applied(phase, plan):
        return "not applied according to the plan: " + "; ".join(
            f"{f} ({plan.get(f) or 'not in the plan'})" for f in not_applied(phase, plan))

    lines = text.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in text else "\n"
    fields = {"Status": status}
    if functions is not None:
        fields["Functions"] = "; ".join(phase["functions"])
    # New lines go under the Status line (or the heading), bottom up so the indexes stay valid.
    anchor = max([phase["at"], *phase["lines"].values()])
    for name in ("Functions", "Status"):
        if name not in fields:
            continue
        line = f"{name}: {fields[name]}".rstrip() + eol
        if name in phase["lines"]:
            lines[phase["lines"][name]] = line
        else:
            at = anchor if name == "Functions" else phase["at"]
            if not lines[at].endswith(("\n", "\r")):
                lines[at] += eol
            lines.insert(at + 1, line)
    write_atomic(path, "".join(lines))
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Status of a module's roadmap.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    for name, text in (("status", "read only"), ("set", "change the machine lines of one phase, then report")):
        p = sub.add_parser(name, help=text)
        p.add_argument("module_path")
        if name == "set":
            p.add_argument("--phase", required=True)
            p.add_argument("--status", required=True, choices=STATUSES)
            p.add_argument("--functions", help="function names of the plan items, separated by ';'")
    a = ap.parse_args(argv)
    module = Path(a.module_path)
    shown = a.module_path.rstrip("/") or a.module_path
    try:
        if not module.is_dir():
            raise InputError(f"module folder not found: {a.module_path}")
        refused = change(module, a.phase, a.status, a.functions) if a.mode == "set" else None
        out = report(module, shown)
    except (InputError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if refused:
        out["refused"] = refused
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if refused or out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
