#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Unit tests of ps-roadmap.py: counting phases, choosing the next step, and `done` only with evidence.

Run: uv run scripts/tests/test-ps-roadmap.py
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("prm", HERE.parent / "ps-roadmap.py")
assert spec and spec.loader
rm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rm)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = rm.main([str(a) for a in argv])
    return rc, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


def phase(no, title, status, depends=None, functions=None, word="Phase"):
    return (f"## {word} {no} — {title} <!-- psm:phase {no} -->\nStatus: {status}\n"
            + (f"Depends: {depends}\n" if depends is not None else "")
            + (f"Functions: {functions}\n" if functions else "") + f"\nGoal of {title}.\n\n")


class Module:
    def __init__(self, td, name, phases="", items=None, archived=None):
        self.path = Path(td) / name
        self.path.mkdir()
        self.file = self.path / rm.ROADMAP
        if phases:
            self.file.write_text("# Roadmap\n\nWhat the module is for.\n\n" + phases, encoding="utf-8")
        self.plan(items, archived)

    def plan(self, items=None, archived=None):
        as_items = lambda d: [{"function": f, "status": s} for f, s in d.items()]
        if items is not None:
            (self.path / rm.PLAN_JSON).write_text(json.dumps({"items": as_items(items)}))
        if archived is not None:
            (self.path / rm.ARCHIVE_JSON).write_text(json.dumps({"archives": [{"items": as_items(archived)}]}))

    def status(self):
        return run("status", self.path)

    def set(self, no, status, *more):
        return run("set", self.path, "--phase", no, "--status", status, *more)


def test_status(td):
    ok = True
    print("\n[status]")
    m = Module(td, "none")
    rc, out, _ = m.status()
    ok &= check("no roadmap: exists false, exit 0", rc == 0 and out["exists"] is False and out["command"] is None)

    m = Module(td, "three", phase(1, "Base", "done") + phase(2, "Editor", "done") + phase(3, "Grid", "done")
               + phase(4, "Discounts", "open") + phase(5, "Stats", "open") + phase(6, "Old idea", "dropped"))
    rc, out, _ = m.status()
    ok &= check("3 of 5 done, the dropped phase is not counted",
                rc == 0 and (out["done"], out["total"], out["dropped"]) == (3, 5, 1))
    ok &= check("next = first open phase, to be planned, with the command to copy",
                out["next"] == {"phase": "4", "title": "Discounts", "status": "open", "step": "plan"}
                and out["command"] == f"/psm-plan {m.path} — phase 4: Discounts")
    ok &= check("without a Depends line a phase waits for every earlier one",
                out["also_ready"] == [] and out["waiting"] == [{"phase": "5", "for": ["4"]}])

    m = Module(td, "depends", phase(1, "Base", "done") + phase(2, "A", "open", "1") + phase(3, "B", "open", "1")
               + phase(4, "C", "open", "none") + phase(5, "D", "open", "2, 3"))
    rc, out, _ = m.status()
    ok &= check("Depends: phases that wait for nothing are offered beside the next one",
                rc == 0 and out["next"]["phase"] == "2" and out["also_ready"] == ["3", "4"]
                and out["waiting"] == [{"phase": "5", "for": ["2", "3"]}])

    m = Module(td, "planned", phase(1, "A", "open", "none") + phase(2, "B", "planned", "none", "b-one; b-two"),
               {"b-one": "diterapkan", "b-two": "direncanakan"})
    rc, out, _ = m.status()
    ok &= check("a phase with an approved plan goes first, and is built with psm-develop",
                rc == 0 and out["next"]["phase"] == "2" and out["next"]["step"] == "build"
                and out["command"] == f"/psm-develop {m.path}" and out["also_ready"] == ["1"])
    m.plan({"b-one": "diterapkan", "b-two": "diterapkan"})
    ok &= check("everything applied: only the validation is open", m.status()[1]["next"]["step"] == "verify")

    m = Module(td, "ahead", phase(1, "A", "open") + phase(2, "B", "planned", None, "b"), {"b": "direncanakan"})
    ok &= check("a phase planned ahead does not overtake the phase it needs",
                m.status()[1]["next"]["phase"] == "1")

    m = Module(td, "all", phase(1, "A", "done") + phase(2, "B", "dropped"))
    rc, out, _ = m.status()
    ok &= check("all phases closed: the release validation is next",
                rc == 0 and out["next"]["step"] == "release" and out["command"] == f"/psm-validate {m.path}")

    m = Module(td, "words", phase("5", "Lokasi", "done", word="Fase") + phase("5b", "Lokasi mobile", "open", word="Fase"))
    rc, out, _ = m.status()
    ok &= check("heading in another language and an inserted phase 5b",
                rc == 0 and out["next"]["phase"] == "5b" and out["next"]["title"] == "Lokasi mobile")
    ok &= check("trailing slash of the path does not reach the command",
                run("status", f"{m.path}/")[1]["command"] == f"/psm-plan {m.path} — phase 5b: Lokasi mobile")
    return ok


def test_problems(td):
    ok = True
    print("\n[problems]")

    def problems(name, phases, items=None):
        rc, out, _ = Module(td, name, phases, items).status()
        return rc, " | ".join(out["problems"])

    for name, text, expect in (
            ("no-marker", phase(1, "A", "done") + "## Phase 2 — B\nStatus: open\n", "no phase marker"),
            ("twice", phase(1, "A", "done") + phase(1, "B", "open"), "appears twice"),
            ("bad-status", phase(1, "A", "finished"), "is not one of"),
            ("no-status", "## Phase 1 — A <!-- psm:phase 1 -->\n\nText.\n", "is not one of"),
            ("number", "## Phase 2 — A <!-- psm:phase 3 -->\nStatus: open\n", "names another number"),
            ("unknown-dep", phase(1, "A", "open", "7"), "which is not another phase"),
            ("circle", phase(1, "A", "open", "2") + phase(2, "B", "open", "1"), "wait for each other"),
            ("shared", phase(1, "A", "done", None, "f") + phase(2, "B", "open", None, "f"), "belongs to phase 1"),
            ("empty", "## Notes\n\nText.\n", "no phase found")):
        rc, text = problems(name, text, {"f": "diterapkan"})
        ok &= check(f"{name}: exit 1 and named", rc == 1 and expect in text)
    rc, text = problems("fence", phase(1, "A", "open") + "```\n## Example\nStatus: open\n```\n")
    ok &= check("an example inside a code block is not a phase", rc == 0 and text == "")

    m = Module(td, "evidence", phase(1, "A", "done", None, "f"), {"f": "direncanakan"})
    rc, out, _ = m.status()
    ok &= check("done without evidence (for example after a git revert)",
                rc == 1 and "does not show f as applied" in out["problems"][0])
    m.plan({}, {"f": "diterapkan"})
    ok &= check("evidence in the archive counts", m.status()[0] == 0)
    m = Module(td, "gone", phase(1, "A", "planned", None, "f"), {})
    ok &= check("planned, but in no plan", m.status()[0] == 1)
    return ok


def test_set(td):
    ok = True
    print("\n[set]")
    m = Module(td, "set", phase(1, "A", "open") + phase(2, "B", "open"), {"a-one": "direncanakan", "a two": "direncanakan"})
    before = m.file.read_text()
    rc, out, _ = m.set(1, "planned")
    ok &= check("planned without functions is refused, nothing written",
                rc == 1 and "function names" in out["refused"] and m.file.read_text() == before)
    rc, out, _ = m.set(1, "planned", "--functions", "a-one; typo")
    ok &= check("planned with a name that is in no plan is refused",
                rc == 1 and "typo" in out["refused"] and m.file.read_text() == before)
    rc, out, _ = m.set(1, "planned", "--functions", "a-one; a two")
    ok &= check("planned: status and functions written, prose untouched, report included",
                rc == 0 and out["next"]["step"] == "build"
                and m.file.read_text() == before.replace("Status: open\n", "Status: planned\nFunctions: a-one; a two\n", 1))
    before = m.file.read_text()
    rc, out, _ = m.set(1, "done")
    ok &= check("done while the plan is not applied is refused",
                rc == 1 and "a-one (direncanakan)" in out["refused"] and m.file.read_text() == before)
    m.plan({"a-one": "diterapkan", "a two": "batal"})
    rc, out, _ = m.set(1, "done")
    ok &= check("done with evidence (a cancelled function is not owed): counts and next command in one call",
                rc == 0 and (out["done"], out["total"]) == (1, 2) and out["next"]["phase"] == "2"
                and out["command"].startswith("/psm-plan "))
    ok &= check("a phase without functions may be done (finished before the roadmap)", m.set(2, "done")[0] == 0)
    ok &= check("back to open after a revert", m.set(2, "open")[1]["done"] == 1)

    m = Module(td, "crlf", phase(1, "A", "open", "none") + phase(2, "B", "open"), {"f": "direncanakan"})
    m.file.write_bytes(m.file.read_bytes().replace(b"\n", b"\r\n"))
    m.set(1, "planned", "--functions", "f")
    data = m.file.read_bytes()
    ok &= check("Windows line ends stay, new line goes under the last machine line",
                b"Depends: none\r\nFunctions: f\r\n\r\n" in data and data.count(b"\n") == data.count(b"\r\n"))
    m = Module(td, "bare", "## Phase 1 — A <!-- psm:phase 1 -->")
    ok &= check("a heading at the end of the file gets its Status line",
                m.set(1, "dropped")[1]["dropped"] == 1 and m.file.read_text().endswith("-->\nStatus: dropped\n"))
    return ok


def test_input(td):
    ok = True
    print("\n[input]")
    m = Module(td, "input", phase(1, "A", "open"))
    ok &= check("unknown phase -> exit 2 naming the known ones", m.set(9, "done")[0] == 2 and "phases: 1" in m.set(9, "done")[2])
    ok &= check("no module folder -> exit 2", run("status", Path(td) / "nowhere")[0] == 2)
    ok &= check("set without a roadmap -> exit 2", Module(td, "noroad").set(1, "done")[0] == 2)
    (m.path / rm.PLAN_JSON).write_text("{broken")
    rc, _, err = m.status()
    ok &= check("broken plan -> exit 2 naming the file", rc == 2 and rm.PLAN_JSON in err)
    return ok


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        for test in (test_status, test_problems, test_set, test_input):
            ok &= test(td)
    print("\nALL TESTS PASS" if ok else "\nSOME TESTS FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
