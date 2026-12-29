#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit tests for review-round.py. Run: uv run scripts/tests/test-review-round.py"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "review-round.py"
_failures = []
_checks = []


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    _checks.append(name)
    if not cond:
        _failures.append(name)


def run(*args):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    return r.returncode, out, r.stderr


def finding(loc, issue="x"):
    return {"location": loc, "issue": issue, "implementation_impact": "i", "suggestion": "s"}


def doc_hash(text):
    """Independent re-statement of the normalized document hash (review-round.py docstring)."""
    import re
    keep = [ln for ln in text.splitlines()
            if not re.match(r"^\s*(?:[-*+]\s+)?(?:Status\s*:\s*\S+|verify_attempts\s*:\s*\d+)\s*$",
                            re.sub(r"[*`]", "", ln), re.IGNORECASE)]
    return hashlib.sha256("\n".join(keep).encode("utf-8")).hexdigest()


def write(path, data):
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def triage(rd, ch, fixed, questions=(), ml=(), escalated=None):
    write(rd / "triage.json", {"round": int(rd.name.split("-")[1]), "critical_high": ch, "fixed": fixed,
                               "escalated": len(questions) if escalated is None else escalated,
                               "dropped": 1, "code_defects": 0, "oscillations": [],
                               "questions_for_budi": list(questions), "medium_low": list(ml)})


def case_next(td):
    print("next")
    code, a, _ = run("next", "--doc", td / "mod" / ".psm-develop-plan.md", "--out-root", td / "out",
                     "--max-rounds", 2, "--project-root", td)
    run_dir = Path(a["run_dir"])
    check("first call creates run dir named after doc", code == 0 and run_dir.name.startswith("psm-develop-plan-"))
    check("round 1 allocated", a["round"] == 1 and Path(a["round_dir"]).is_dir() and not a["cap_reached"])
    check("run_id is a timestamp", len(a["run_id"]) == 15 and a["run_id"][8] == "-")
    check("doc_tag names the doc file", a["doc_tag"] == "[doc:.psm-develop-plan.md]")
    _, b, _ = run("next", "--doc", "x.md", "--out-root", td / "out", "--max-rounds", 2, "--run-dir", run_dir,
                  "--project-root", td)
    check("round 2 is final", b["round"] == 2 and b["final_round"])
    _, c, _ = run("next", "--doc", "x.md", "--out-root", td / "out", "--max-rounds", 2, "--run-dir", run_dir,
                  "--project-root", td)
    check("cap reached creates no dir", c["cap_reached"] and c["round"] is None and not (run_dir / "round-3").exists())
    _, d, _ = run("next", "--doc", td / "mod" / ".psm-develop-plan.md", "--out-root", td / "out", "--max-rounds", 2,
                  "--project-root", td)
    check("second run never reuses a run dir", d["run_dir"] != a["run_dir"])
    code, _, err = run("next", "--doc", "x.md", "--out-root", td, "--max-rounds", 2, "--run-dir", td / "nope",
                       "--project-root", td)
    check("missing run dir is an error (exit 2)", code == 2 and "not found" in err)


def round_dir(td, name="doc-20261122-120000", n=1):
    rd = td / name / f"round-{n}"
    rd.mkdir(parents=True)
    return rd


def case_merge(td):
    print("merge")
    rd = round_dir(td / "m1")
    write(rd / "adversarial.json", [finding("§2 Step 3", "Ambiguous hook"), finding("§4", "Missing table")])
    write(rd / "edge-case.json", [finding("§2  step 3", "ambiguous `hook`"), finding("§2 Step 3", "other")])
    write(rd / "implementer.json", [])
    write(rd / "stale.json", [])
    code, s, _ = run("merge", rd, "--lens", "adversarial=2", "--lens", "edge-case=2", "--lens", "implementer=0")
    merged = json.loads((rd / "merged.json").read_text())
    ids = [f["id"] for f in merged["findings"]]
    check("complete round exits 0", code == 0 and s["complete"])
    check("stable ids <lens>-<k>", ids == ["adversarial-1", "adversarial-2", "edge-case-2"])
    check("exact duplicate removed after normalization",
          merged["duplicates_removed"] == [{"id": "edge-case-1", "duplicate_of": "adversarial-1"}])
    check("cluster by normalized location", merged["clusters"] == [["adversarial-1", "edge-case-2"]])
    check("stale file reported as unexpected", s["unexpected"] == ["stale.json"])
    check("run id and round read from path", merged["run_id"] == "20261122-120000" and merged["round"] == 1)

    rd = round_dir(td / "m2")
    write(rd / "adversarial.json", "Here are my findings: [...]")
    write(rd / "edge-case.json", [{"location": "a", "trigger_condition": "t"}])
    write(rd / "implementer.json", [finding("a")])
    write(rd / "extra-1.json", {"findings": []})
    code, s, _ = run("merge", rd, "--lens", "adversarial=1", "--lens", "edge-case=1", "--lens", "implementer=3",
                     "--lens", "extra-1=0", "--lens", "extra-2=0")
    reasons = {i["lens"]: i["reason"] for i in s["invalid"]}
    check("incomplete round exits 1", code == 1 and not s["complete"])
    check("prose-wrapped file is invalid JSON", "not valid JSON" in reasons.get("adversarial", ""))
    check("unmapped schema names missing keys", "issue" in reasons.get("edge-case", ""))
    check("count mismatch detected", "reported 3" in reasons.get("implementer", ""))
    check("non-array detected", "not a JSON array" in reasons.get("extra-1", ""))
    check("missing file listed", s["missing"] == ["extra-2"])

    rd = round_dir(td / "m3")
    write(rd / "implementer.json", [])
    code, s, _ = run("merge", rd, "--lens", "implementer")
    check("lens with no reported count is invalid", code == 1 and "no count" in s["invalid"][0]["reason"])
    code, _, _ = run("merge", rd, "--lens", "Bad Name=1")
    check("invalid lens name is an error", code == 2)


MEMLOG = """---
skill: x
---

- (decision) keep hook displayHeader
- (rejected) [20261122-120000.r1-q1] Budi: ignore multistore note
- (escalated) round 1: [20261122-120000.r1-q1] multistore?
- (escalated) round 1: [20261122-120000.r1-q2] change table schema?
- (escalated by triage) round 2: [20261122-120000.r2-q1] reverse fix?
- (fix) round 2: [20261122-120000.r2-q1] applied option B
- (fix) round 1: §3 named the hook
- (gap) old medium
"""


def case_carry(td):
    print("carry")
    mem = td / "carry.memlog.md"
    write(mem, MEMLOG)
    code, c, _ = run("carry", "--memlog", mem)
    check("rejected and decisions carried", code == 0 and len(c["rejected"]) == 1 and c["decisions"] == ["keep hook displayHeader"])
    check("only unanswered escalations pending", [p["id"] for p in c["escalated_pending"]] == ["20261122-120000.r1-q2"])
    _, c, _ = run("carry", "--memlog", td / "absent.md")
    check("missing memlog gives empty lists", c == {"rejected": [], "decisions": [], "escalated_pending": []})


SHARED = """- (decision) module-wide: keep hook displayHeader
- (decision) [doc:.psm-cross-plan.md] [20261122-110000.r1-q1] Budi: drop 1.6 path
- (rejected) [doc:.psm-develop-plan.md] [20261122-120000.r1-q1] Budi: ignore multistore
- (escalated) [doc:.psm-develop-plan.md] round 1: [20261122-120000.r1-q2] change schema?
- (escalated) [doc:.psm-cross-plan.md] round 1: [20261122-110000.r1-q2] keep override?
- (fix) [doc:.psm-develop-plan.md] round 1: §3 named the hook
- (fix) [doc:.psm-cross-plan.md] round 1: §2 added md5
- (escalated) round 1: [20261122-100000.r1-q1] legacy untagged question
- (fix) [doc:.psm-develop-plan.md] round 2: [20261122-110000.r1-q2] answered across docs
"""


def case_carry_scoped(td):
    print("carry --doc")
    mem = td / "shared.memlog.md"
    write(mem, SHARED)
    _, c, _ = run("carry", "--memlog", mem, "--doc", td / ".psm-develop-plan.md")
    check("untagged decision carried, other doc's decision skipped",
          c["decisions"] == ["module-wide: keep hook displayHeader"])
    check("own rejection carried with tag stripped", c["rejected"] == ["[20261122-120000.r1-q1] Budi: ignore multistore"])
    check("own and untagged legacy escalations pending, other doc's skipped",
          [p["id"] for p in c["escalated_pending"]] == ["20261122-120000.r1-q2", "20261122-100000.r1-q1"])
    check("fixes absent without --fixes", "fixes" not in c)
    _, c, _ = run("carry", "--memlog", mem, "--doc", ".psm-cross-plan.md", "--fixes")
    check("answers matched across the whole memlog", [p["id"] for p in c["escalated_pending"]] == ["20261122-100000.r1-q1"])
    check("--fixes lists only this doc's fixes", c["fixes"] == ["round 1: §2 added md5"])
    _, c, _ = run("carry", "--memlog", mem)
    check("no --doc keeps every entry", len(c["decisions"]) == 2 and len(c["escalated_pending"]) == 2)


def close_case(td, name, rounds, memlog="", applied=0, max_rounds=None, complete=True, doc=None):
    """rounds: list of (critical_high, fixed, questions, medium_low)."""
    base = td / name / "doc-20261122-120000"
    for n, (ch, fixed, qs, ml) in enumerate(rounds, 1):
        rd = base / f"round-{n}"
        rd.mkdir(parents=True)
        triage(rd, ch, fixed, qs, ml)
        write(rd / "merged.json", {"complete": complete if n == len(rounds) else True,
                                   "missing": [] if complete else ["edge-case"], "invalid": []})
    mem = td / name / ".memlog.md"
    write(mem, memlog)
    extra = (["--doc", doc] if doc else []) + (["--max-rounds", max_rounds] if max_rounds else [])
    return run("close", base / f"round-{len(rounds)}", "--memlog", mem, "--project-root", td,
               "--applied", applied, *extra)


def q(i, osc=False):
    return {"id": f"20261122-120000.r1-q{i}", "finding": "f", "options": ["a"], "recommended": "a", "oscillation": osc}


def case_close(td):
    print("close")
    code, c, _ = close_case(td, "c1", [(3, 3, [], [finding("§1", "style")]), (0, 0, [], [finding("§1 ", "Style")])])
    check("fresh round with 0 critical/high is clean", code == 0 and c["stop"] and c["clean"] and c["reason"] is None)
    check("event line composed", c["event"].startswith("review-loop round 2: 0 critical/high (0 fixed, 0 escalated)"))
    check("medium/low deduplicated across rounds", c["medium_low_open"] == 1 and c["gap"] and "1 medium/low" in c["gap"])
    _, c, _ = close_case(td, "c2", [(2, 2, [], [])])
    check("round that fixed things never stops clean", not c["stop"] and c["remaining_critical_high"] == 2)
    _, c, _ = close_case(td, "c3", [(2, 0, [q(1), q(2)], [])])
    check("all critical/high awaiting decision stops at once",
          c["stop"] and c["reason"] == "awaiting_decision" and c["escalations"] == 2)
    _, c, _ = close_case(td, "c4", [(1, 0, [q(1, osc=True)], [])])
    check("pending oscillation reported as oscillation", c["reason"] == "oscillation")
    _, c, _ = close_case(td, "c5", [(2, 0, [q(1), q(2)], [])], applied=2,
                         memlog="- (decision) [20261122-120000.r1-q1] Budi: A\n- (decision) [20261122-120000.r1-q2] Budi: B\n")
    check("applied approved answers keep the loop going", not c["stop"] and c["escalations"] == 0)
    _, c, _ = close_case(td, "c6", [(1, 0, [q(1)], [])], memlog="- (rejected) [20261122-120000.r1-q1] Budi: ignore\n")
    check("all escalations rejected and nothing changed is clean", c["clean"])
    _, c, _ = close_case(td, "c7", [(4, 4, [], []), (5, 5, [], []), (5, 5, [], [])])
    check("no decrease two rounds running is no_progress", c["reason"] == "no_progress")
    _, c, _ = close_case(td, "c8", [(5, 5, [], []), (4, 4, [], [])], max_rounds=2)
    check("cap reached", c["reason"] == "cap" and c["critical_high_by_round"] == [5, 4])
    _, c, _ = close_case(td, "c9", [(0, 0, [], [])], complete=False)
    check("incomplete round can never be clean", not c["clean"] and c["reason"] == "lens_failure")
    check("event names the failed lens", "incomplete (edge-case)" in c["event"])
    rd = td / "c10" / "doc-20261122-120000" / "round-1"
    rd.mkdir(parents=True)
    write(rd / "merged.json", {"complete": True, "missing": [], "invalid": []})
    write(rd / "triage.json", {"fixed": 0})
    code, _, err = run("close", rd, "--memlog", td / "none.md", "--project-root", td)
    check("malformed triage.json is an error", code == 2 and "lacks" in err)
    check("no --doc gives no result line", c["result"] is None)


def case_close_scoped(td):
    print("close --doc")
    doc = td / "mod" / ".psm-develop-plan.md"
    doc.parent.mkdir()
    write(doc, "# plan\n")
    h = doc_hash("# plan\n")
    other = "- (escalated) [doc:.psm-cross-plan.md] round 1: [20261122-090000.r1-q1] other doc?\n"
    _, c, _ = close_case(td, "s1", [(1, 1, [], []), (0, 0, [], [finding("§1")])], memlog=other, doc=doc)
    check("other doc's pending escalation does not block clean", c["clean"] and c["escalations"] == 0)
    check("result line for a clean stop",
          c["result"] == f"review-loop result: selesai (clean) for mod/.psm-develop-plan.md sha256={h}")
    check("event and gap carry the doc tag",
          c["event"].startswith("[doc:.psm-develop-plan.md] review-loop round 2") and c["gap"].startswith("[doc:"))
    _, c, _ = close_case(td, "s2", [(1, 0, [q(1)], [])], doc=doc,
                         memlog="- (escalated) [doc:.psm-develop-plan.md] round 1: [20261122-120000.r1-q1] x\n")
    check("result line for a blocked stop", c["result"].startswith("review-loop result: butuh intervensi (awaiting_decision) for "))
    _, c, _ = close_case(td, "s3", [(2, 2, [], [])], doc=doc)
    check("no result line while the loop continues", not c["stop"] and c["result"] is None)


def pin_cap(root, value, user=None):
    """Team (and optional personal) override of max_rounds under <root>/_bmad/custom/."""
    custom = root / "_bmad" / "custom"
    custom.mkdir(parents=True, exist_ok=True)
    write(custom / "psm-review-loop.toml", f"[workflow]\nmax_rounds = {value}\n")
    if user is not None:
        write(custom / "psm-review-loop.user.toml", f"[workflow]\nmax_rounds = {user}\n")


def case_cap(td):
    print("cap")
    shipped = SCRIPT.parent.parent / "customize.toml"
    want = int(next(ln.split("=")[1] for ln in shipped.read_text().splitlines() if ln.startswith("max_rounds")))
    bare = td / "cap-bare"
    bare.mkdir()
    _, a, _ = run("next", "--doc", "x.md", "--out-root", bare / "out", "--project-root", bare)
    check("cap comes from the shipped customize.toml when nothing overrides it",
          a["max_rounds"] == want == a["cap"]["configured"] and want == 1)

    root = td / "cap-root"
    pin_cap(root, 3)
    out = root / "out"
    _, a, _ = run("next", "--doc", "x.md", "--out-root", out, "--project-root", root, "--max-rounds", 9)
    check("--max-rounds above the cap is ignored, with a note",
          a["max_rounds"] == 3 and a["cap"]["requested"] == 9 and "ignored" in a["cap"]["note"])
    rid, run_dir = a["run_id"], a["run_dir"]
    nxt = lambda *extra: run("next", "--doc", "x.md", "--out-root", out, "--project-root", root,
                             "--run-dir", run_dir, *extra)[1]
    nxt(), nxt()
    c = nxt("--max-rounds", 99)
    check("an agent cannot buy a 4th round by passing a bigger --max-rounds",
          c["cap_reached"] and c["round"] is None and not (Path(run_dir) / "round-4").exists())
    mem = root / ".memlog.md"
    write(mem, f"- (escalated) [doc:x.md] review-loop extend +5 run={rid}\n"
               f"- (decision) [doc:x.md] review-loop extend +5 run=20990101-000000 Budi: other run\n")
    c = nxt("--memlog", mem)
    check("extension needs a decision entry for this very run", c["cap_reached"] and c["cap"]["extended"] == 0)
    write(mem, mem.read_text() + f"- (decision) [doc:x.md] review-loop extend +1 run={rid} Budi: tambah satu\n"
                                 f"- (decision) [doc:x.md] review-loop extend +1 run={rid} Budi: satu lagi\n")
    c = nxt("--memlog", mem)
    check("Budi's extensions add up per run", c["round"] == 4 and c["max_rounds"] == 5 and c["cap"]["extended"] == 2)
    rd = Path(c["round_dir"])
    for k, ch in ((1, 10), (2, 8), (3, 6), (4, 4)):
        triage(rd.parent / f"round-{k}", ch, ch)
    write(rd / "merged.json", {"complete": True, "missing": [], "invalid": []})
    _, cl, _ = run("close", rd, "--memlog", mem, "--project-root", root)
    check("close honours the extension (round 4 of 5 is not a cap stop)", not cl["stop"] and cl["max_rounds"] == 5)
    _, cl, _ = run("close", rd, "--memlog", td / "none.md", "--project-root", root)
    check("close without the extension stops on cap", cl["reason"] == "cap" and cl["max_rounds"] == 3)

    pin_cap(root, 3, user=1)
    _, a, _ = run("next", "--doc", "y.md", "--out-root", out, "--project-root", root)
    check("personal override wins over the team override", a["max_rounds"] == 1 and a["final_round"])
    pin_cap(root, 0)
    code, _, err = run("next", "--doc", "y.md", "--out-root", out, "--project-root", root)
    check("a non-positive max_rounds is an error (exit 2)", code == 2 and "positive" in err)


def case_reviewed(td):
    print("reviewed")
    d = td / "rv"
    d.mkdir()
    doc, mem = d / "1-2-story.md", d / ".memlog.md"
    write(doc, "story v1\n")
    h, raw = doc_hash("story v1\n"), hashlib.sha256(b"story v1\n").hexdigest()
    res = f"review-loop result: selesai (clean) for docs/stories/1-2-story.md sha256={h}"
    write(mem, f"- (decision) caller note\n- (event) review-loop result: butuh intervensi (cap) for 1-2-story.md sha256={'0' * 64}\n"
               f"- (event) {res}\n- (event) review-loop result: butuh intervensi (cap) for docs/stories/1-3-story.md sha256={h}\n")
    code, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("clean and unchanged (other doc's later result ignored)",
          code == 0 and r == {"clean": True, "status": "clean", "sha256": h, "raw_sha256": raw,
                              "last_result": res, "approval": None})
    write(doc, "story v2\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("changed doc is not clean", not r["clean"] and r["status"] == "changed" and r["sha256"] != h
          and r["last_result"] == res)
    write(doc, "story v1\n")
    write(mem, f"- (event) {res}\n- (event) review-loop result: butuh intervensi (awaiting_decision) for 1-2-story.md sha256={h}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("latest result not selesai is not clean",
          not r["clean"] and r["status"] == "not_clean" and "awaiting_decision" in r["last_result"])
    code, r, _ = run("reviewed", "--doc", doc, "--memlog", d / "absent.md")
    check("missing memlog: not clean, no last result",
          code == 0 and not r["clean"] and r["status"] == "unreviewed" and r["sha256"] == h and r["last_result"] is None)
    code, r, _ = run("reviewed", "--doc", d / "gone.md", "--memlog", mem)
    check("missing doc: not clean, null hash", code == 0 and not r["clean"] and r["status"] == "missing"
          and r["sha256"] is None)
    write(mem, f"- (event) review-loop result: selesai (clean) for 1-2-story.md sha256={raw}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("an old selesai line carrying the raw file hash still counts", r["clean"] and r["status"] == "clean")
    for reason in ("carried over", "carried over approval"):
        write(mem, f"- (event) review-loop result: selesai ({reason}) for 1-2-story.md sha256={h}\n")
        _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
        check(f"a 'selesai ({reason})' line counts as clean", r["clean"] and r["status"] == "clean")


def case_normalized_hash(td):
    print("reviewed: normalized hash")
    d = td / "nh"
    d.mkdir()
    doc, mem = d / ".psm-develop-plan.md", d / ".memlog.md"
    base = ("Multistore: tidak (source: keputusan)\n\nverify_attempts: 0\n\n## Diskon\nStatus: direncanakan\n"
            "Hook displayHeader.\n\n## Stok\n- **Status:** direncanakan\nTabel ps_stok.\n")
    write(doc, base)
    h = doc_hash(base)
    write(mem, f"- (event) [doc:.psm-develop-plan.md] review-loop round 1: x\n"
               f"- (event) review-loop result: selesai (clean) for mod/.psm-develop-plan.md sha256={h}\n")
    applied = (base.replace("Status: direncanakan", "Status: diterapkan")
               .replace("**Status:** direncanakan", "**Status:** diterapkan")
               .replace("verify_attempts: 0", "`verify_attempts: 2`").replace("\n", "\r\n"))
    write(doc, applied)
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("Status, verify_attempts and line-ending edits keep the hash", r["clean"] and r["sha256"] == h)
    for label, edited in (("the Multistore line", base.replace("tidak (source", "ya (source")),
                          ("prose that merely starts with Status:", base.replace(
                              "Hook displayHeader.", "Status: belum final, tunggu Budi")),
                          ("a section body", base.replace("Tabel ps_stok.", "Tabel ps_stok_baru."))):
        write(doc, edited)
        _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
        check(f"a change to {label} changes the hash", not r["clean"] and r["status"] == "changed")
    write(doc, base)
    _, c, _ = close_case(td, "nh-close", [(0, 0, [], [])], doc=doc)
    check("close emits the normalized hash", c["clean"] and c["result"].endswith(f"sha256={h}"))


def case_approve(td):
    print("approve + reviewed approved")
    d = td / "ap"
    d.mkdir()
    doc, mem = d / ".psm-develop-plan.md", d / ".memlog.md"
    write(doc, "## Diskon\nStatus: direncanakan\nbody\n")
    h = doc_hash("## Diskon\nStatus: direncanakan\nbody\n")
    code, a, _ = run("approve", "--doc", doc, "--date", "2026-12-01")
    line = f"[doc:.psm-develop-plan.md] plan approved 2026-12-01 sha256={h}"
    check("approve emits the tagged, dated approval line", code == 0 and a == {"sha256": h, "event": line})
    code, a, _ = run("approve", "--doc", doc)
    check("approve defaults to today", code == 0 and __import__("re").search(r" plan approved \d{4}-\d{2}-\d{2} ", a["event"]))
    code, _, err = run("approve", "--doc", doc, "--date", "1-12-2026")
    check("approve rejects a malformed date (exit 2)", code == 2 and "YYYY-MM-DD" in err)
    code, _, _ = run("approve", "--doc", d / "gone.md")
    check("approve on a missing doc is an error (exit 2)", code == 2)
    blocked = f"- (event) review-loop result: butuh intervensi (awaiting_decision) for mod/.psm-develop-plan.md sha256={h}\n"
    write(mem, blocked + f"- (event) {line}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("approval after the latest result at the same hash: approved, clean-equivalent",
          r["clean"] and r["status"] == "approved" and r["approval"] == line)
    write(doc, "## Diskon\nStatus: diterapkan\nbody\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("approval survives the Status edit of apply", r["status"] == "approved")
    write(mem, f"- (event) {line}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("approval with no loop result at all (loop skipped or opted out) counts", r["status"] == "approved")
    write(mem, f"- (event) {line}\n" + blocked)
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("a loop result after the approval resets it", not r["clean"] and r["status"] == "not_clean"
          and r["approval"] is None)
    write(mem, f"- (event) plan approved sha256={h}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("an untagged, undated approval line counts", r["status"] == "approved")
    write(mem, f"- (event) {line} (the user chose option A; review-loop skipped)\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("a remark behind the hash does not hide the approval", r["status"] == "approved")
    write(mem, f"- (event) {line}0\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("a longer hash is not this hash", r["status"] == "unreviewed")
    write(mem, f"- (event) [doc:.psm-cross-plan.md] plan approved 2026-12-01 sha256={h}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("another doc's approval is ignored", r["status"] == "unreviewed" and r["approval"] is None)
    write(mem, f"- (event) [doc:.psm-develop-plan.md] plan approved 2026-12-01 sha256={'1' * 64}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("an approval of other content does not count", not r["clean"] and r["status"] == "unreviewed")
    clean = f"- (event) review-loop result: selesai (clean) for .psm-develop-plan.md sha256={h}\n"
    write(mem, clean + f"- (event) {line}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("clean result plus later approval: status clean, approval reported",
          r["status"] == "clean" and r["approval"] == line)


def case_bundled_lenses():
    """The loop must not need BMAD: every lens file SKILL.md names ships with this skill."""
    import re
    skill_root = Path(__file__).resolve().parents[2]
    text = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    paths = re.findall(r"\{skill-root\}/(references/lenses/[^`\s]+)", text)
    check("SKILL.md names the bundled adversarial and edge-case lens files",
          any("adversarial-general/lens.md" in x for x in paths) and any("edge-case-hunter/lens.md" in x for x in paths))
    check("every lens file named in SKILL.md exists", paths and all((skill_root / x).is_file() for x in paths))
    edge = skill_root / "references/lenses/edge-case-hunter"
    refs = re.findall(r"`(references/[^`]+\.md)`", (edge / "lens.md").read_text(encoding="utf-8"))
    check("relative references inside the edge-case lens resolve from its folder",
          refs and all((edge / r).is_file() for r in refs))
    notice = (skill_root / "references/lenses/NOTICE.md").read_text(encoding="utf-8")
    check("NOTICE carries the upstream MIT license", "MIT License" in notice and "BMad Code, LLC" in notice)
    check("no bundled lens is named SKILL.md (would register a duplicate skill)",
          not list((skill_root / "references/lenses").rglob("SKILL.md")))
    check("SKILL.md no longer requires the BMAD review skills by name as lens runners",
          "skill `bmad-review-adversarial-general` on" not in text and "skill `bmad-review-edge-case-hunter` on" not in text)


def case_single_pass(td):
    print("single pass")
    doc = td / "sp" / ".plan.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("# plan\n", encoding="utf-8")
    _, c, _ = close_case(td, "sp1", [(5, 5, [], [])], max_rounds=1, doc=doc)
    check("cap 1: fixed round ends as a single pass",
          c["stop"] and c["single_pass"] and not c["clean"] and c["reason"] is None
          and c["remaining_critical_high"] == 0)
    check("single pass result line is selesai (single pass)",
          c["result"].startswith("review-loop result: selesai (single pass) for "))
    mem = td / "sp1" / ".memlog.md"
    write(mem, f"- (event) {c['result']}\n")
    _, r, _ = run("reviewed", "--doc", doc, "--memlog", mem)
    check("reviewed counts a single pass as clean", r["clean"] and r["status"] == "clean")
    _, c, _ = close_case(td, "sp2", [(5, 4, [q(1)], [])], max_rounds=1, doc=doc)
    check("cap 1 with an unanswered question stops awaiting_decision",
          c["stop"] and not c["single_pass"] and c["reason"] == "awaiting_decision")
    answered = "- (decision) [20261122-120000.r1-q1] Budi: a\n"
    _, c, _ = close_case(td, "sp3", [(5, 4, [q(1)], [])], memlog=answered, applied=1, max_rounds=1)
    check("cap 1 with the answer applied is a single pass", c["single_pass"] and c["stop"])
    _, c, _ = close_case(td, "sp4", [(5, 5, [], [])], max_rounds=1, complete=False)
    check("cap 1 with a failed lens is lens_failure, not single pass",
          c["reason"] == "lens_failure" and not c["single_pass"])
    _, c, _ = close_case(td, "sp5", [(0, 0, [], [])], max_rounds=1)
    check("cap 1 with nothing to fix is still clean", c["clean"] and not c["single_pass"])
    _, c, _ = close_case(td, "sp6", [(5, 5, [], []), (4, 4, [], [])], max_rounds=2)
    check("a cap above 1 keeps the cap stop", c["reason"] == "cap" and not c["single_pass"])


def case_sites(td):
    print("sites")
    mod = td / "sites" / "mod"
    (mod / "classes").mkdir(parents=True)
    main = ["<?php"] + [f"// line {i}" for i in range(2, 60)]
    main[9] = "    public function alpha()"       # line 10
    main[19] = "    private function beta($x)"      # line 20
    main[29] = "    public function gamma()"       # line 30
    (mod / "main.php").write_text("\n".join(main) + "\n", encoding="utf-8")
    (mod / "classes" / "Acc.php").write_text("\n".join(f"acc {i}" for i in range(1, 11)) + "\n", encoding="utf-8")
    (td / "sites" / "Other.php").write_text("o1\no2\n", encoding="utf-8")
    (mod / "views" / "admin").mkdir(parents=True)
    (mod / "views" / "admin" / "list.tpl").write_text("t1\nt2\nt3\n", encoding="utf-8")
    (mod / "views" / "hook").mkdir(parents=True)
    for d in ("views/admin", "views/hook"):
        (mod / d / "same.tpl").write_text("s\n", encoding="utf-8")
    (mod / "vendor").mkdir()
    (mod / "vendor" / "lib.php").write_text("v\n", encoding="utf-8")
    doc = mod / ".plan.md"
    doc.write_text("\n".join([
        "- `main.php:10-12` (`alpha()`) ok; `main.php:22-24` (`beta()`) inside the body",
        "- `main.php:15` (`gamma()`) stale, `main.php:41` (`nope()`) unknown",
        "- bare `:20-21` goes to the home file; `classes/Acc.php:9-14` runs past the end",
        "- core `classes/order/OrderHistory.php:231`, `../Other.php:1` from a base, `/etc/hosts.php:1` never",
        "- `main.php:50`",
        "- bare name `list.tpl:2`, suffix `admin/list.tpl:3`, two hits `same.tpl:1`, vendored `lib.php:1`",
    ]) + "\n", encoding="utf-8")
    out = td / "sites" / "round-1" / "sites.md"
    code, s, _ = run("sites", "--doc", doc, "--out", out, "--base", td / "sites" / "mod", "--context", 1)
    pack = out.read_text(encoding="utf-8") if out.is_file() else ""
    check("sites exits 0 and writes the pack", code == 0 and out.is_file() and s["path"] == str(out))
    check("every citation parsed", s["citations"] == 14)
    check("bare file name resolved by unique suffix", "### list.tpl:1-3" in pack and "### admin/list.tpl:2-3" in pack)
    check("several suffix hits listed as ambiguous", s["ambiguous"] == ["same.tpl"] and "Ambiguous file names" in pack)
    check("vendored trees are not searched", "lib.php" in s["not_found"])
    check("symbol outside its range is stale with its line",
          [(x["symbol"], x["found_at"]) for x in s["stale"]] == [("gamma", 30)])
    check("range inside the named function's body is ok", not any(x["symbol"] == "beta" for x in s["stale"]))
    check("symbol absent from the file is unknown", [x["symbol"] for x in s["unknown_symbol"]] == ["nope"])
    check("range past the end of the file flagged", [x["cite"] for x in s["out_of_range"]] == ["classes/Acc.php:9-14"])
    check("missing and absolute files listed as not in the project",
          s["not_found"][:2] == ["classes/order/OrderHistory.php", "/etc/hosts.php"])
    check("problems counted", s["problems"] == 3)
    check("bare line cites the home file", "cited at doc:3 (bare)" in pack and "20|     private function beta($x)" in pack)
    check("ranges merged with context, numbered", "### main.php:9-16" in pack and "10|     public function alpha()" in pack)
    check("file resolved from a --base", "### ../Other.php:1-2" in pack)
    check("problems section tells reviewers not to report them", "do not report them as findings" in pack)
    code, s, _ = run("sites", "--doc", doc, "--out", out, "--base", td / "sites" / "mod", "--max-lines", 3)
    check("line cap lists the rest as not excerpted", code == 0 and s["excerpted_lines"] <= 3 and s["not_excerpted"])
    code, _, err = run("sites", "--doc", td / "nope.md", "--out", out)
    check("missing document is an error (exit 2)", code == 2 and "not found" in err)


def run_all(td):
    """Seluruh suite, BERURUTAN di satu folder: tiap kasus membaca keluaran kasus sebelumnya.

    Kasusnya bernama `case_*`, bukan `test_*`: pytest akan mengoleksi `test_next(td)` sebagai
    test tersendiri dan error karena fixture `td` tak ada (CI pytest di project yang memasang
    psm jadi merah), dan `_failures` tak pernah dibaca pytest. Gerbang pytest-nya test_suite.
    """
    case_bundled_lenses()
    pin_cap(td, 5)  # the pre-existing cases assume a 5-round cap
    case_next(td)
    case_merge(td)
    case_carry(td)
    case_carry_scoped(td)
    case_close(td)
    case_close_scoped(td)
    case_reviewed(td)
    case_normalized_hash(td)
    case_approve(td)
    case_cap(td)
    case_sites(td)
    case_single_pass(td)


def test_suite(tmp_path):
    """Gerbang pytest: urutan yang sama dengan main(), gagal bila ada check() yang gagal."""
    before = len(_failures)
    run_all(tmp_path)
    assert len(_failures) == before, f"check gagal: {_failures[before:]}"


def main():
    with tempfile.TemporaryDirectory() as t:
        run_all(Path(t))
    print(f"{len(_checks) - len(_failures)}/{len(_checks)} passed")
    if _failures:
        print(f"FAILED: {_failures}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
