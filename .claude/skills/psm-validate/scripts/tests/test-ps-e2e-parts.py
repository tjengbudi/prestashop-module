#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tests for ps-e2e-parts.py: split of one E2E cell and partial rerun after spec-only edits."""
import importlib.util
import random
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, SCRIPTS / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P = _load("ps-e2e-parts.py", "ps_e2e_parts")
E2E = _load("ps-e2e-run.py", "ps_e2e_run")
PL = _load("ps-plan-layers.py", "ps_plan_layers")


def check(label, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {label}")
    return bool(cond)


def spec(name, requires=(), source=None):
    return {"name": name, "source": source or f"{name}.json",
            "requires": None if requires is None else list(requires), "steps": []}


def test_needs():
    au = [spec("a"), spec("b", ["a"]), spec("c", None), spec("d", ["c"]), spec("e")]
    ok = check("declared needs are transitive", P.needs(["b"], au) == {"a", "b"})
    ok &= check("requires [] needs nothing", P.needs(["e"], au) == {"e"})
    ok &= check("no key: every spec with a smaller file name", P.needs(["c"], au) == {"a", "b", "c"})
    ok &= check("a prerequisite without the key brings its unknown needs along",
                P.needs(["d"], au) == {"a", "b", "c", "d"})
    ok &= check("undeclared: only specs without the key", P.undeclared(au, ["a", "c"]) == ["c"])
    return ok


def test_split_properties():
    """Seeded random spec sets: nothing lost, every shard complete, and the child agrees."""
    ok_cover = ok_closed = ok_child = ok_order = ok_count = True
    for seed in range(60):
        rnd = random.Random(seed)
        au = []
        for i in range(rnd.randint(2, 40)):
            before = [s["name"] for s in au]
            req = None if rnd.random() < 0.1 else rnd.sample(before, min(len(before),
                                                                         rnd.choice([0, 0, 0, 1, 2])))
            au.append(spec(f"s{i:02d}", req))
        names = [s["name"] for s in au]
        secs = {n: rnd.uniform(5, 200) for n in names}
        n = rnd.randint(2, 6)
        shards = P.split_specs(au, names, secs, n)
        ok_count &= 1 <= len(shards) <= n
        ok_cover &= set().union(*map(set, shards)) == set(names)
        for sh in shards:
            ok_closed &= P.needs(sh, au) == set(sh)
            ok_order &= sh == [x for x in names if x in sh]
            driven, why = E2E.select_scenarios(au, ",".join(sh))
            ok_child &= why is None and [s["name"] for s in driven] == sh
    ok = check("every spec is in a shard", ok_cover)
    ok &= check("every shard holds all needs of its specs", ok_closed)
    ok &= check("run order kept", ok_order)
    ok &= check("ps-e2e-run --scenarios=<shard> drives exactly the shard", ok_child)
    ok &= check("never more shards than asked, never an empty one", ok_count)
    return ok


def test_split_balance_and_auto():
    au = [spec(f"s{i:03d}") for i in range(180)]
    names = [s["name"] for s in au]
    secs = {n: 30.0 for n in names}
    shards = P.pick_split(au, names, secs, 2, 6)
    ok = check("180 specs, 2 cells, 6 slots -> 3 even shards", [len(s) for s in shards] == [60] * 3)
    ok &= check("more cells than slots -> no split", len(P.pick_split(au, names, secs, 8, 6)) == 1)
    short = names[:12]
    ok &= check("6 minutes of work -> 2 shards at most", len(P.pick_split(au, short, secs, 1, 6)) == 2)
    ok &= check("4 minutes of work -> no split",
                len(P.pick_split(au, names[:8], secs, 1, 6)) == 1)
    ok &= check("a number is taken as asked", len(P.pick_split(au, short, secs, 8, 6, 4)) == 4)
    chain = [spec("c000")] + [spec(f"c{i:03d}", [f"c{i - 1:03d}"]) for i in range(1, 40)]
    cn = [s["name"] for s in chain]
    ok &= check("one long chain: a split would gain nothing -> no split",
                len(P.pick_split(chain, cn, {n: 60.0 for n in cn}, 1, 6)) == 1)
    ok &= check("shared 200 s setup: repeated only where it helps",
                sum("setup" in s for s in P.split_specs(
                    [spec("setup")] + [spec(f"x{i}", ["setup"]) for i in range(10)],
                    ["setup"] + [f"x{i}" for i in range(10)],
                    {"setup": 200.0, **{f"x{i}": 100.0 for i in range(10)}}, 2)) == 2)
    ok &= check("durations: newest record first, unknown = median",
                P.seconds_of([spec("a"), spec("b"), spec("n")], P.known_seconds([
                    {"scenario_spans": {"a": [0, 9_000_000_000], "b": [0, 50_000_000_000]}},
                    {"scenario_spans": {"a": [0, 20_000_000_000]}}]))
                == {"a": 20.0, "b": 50.0, "n": 50.0})
    ok &= check("durations: none known -> default",
                P.seconds_of([spec("a")], {})["a"] == P.DEFAULT_SPEC_SECONDS)
    ok &= check("a comma or outer space cannot be a seed",
                P.seed_problem(["a", "b,c", " d"]) == ["b,c", " d"])
    return ok


def part(names, *, fail=(), soft=(), missing=None, errors=(), install=True, t0=0, launch=None,
         assertions=2, k=0):
    if missing:
        return {"missing": missing}
    names = [P.SMOKE_NAME, *names]
    res = lambda n: {"scenario": n, "action": "expect_text", "step": 1, "message": f"{n} broken"}  # noqa: E731
    cell = dict(E2E._new_cell(), started_at=f"2026-12-29T10:{t0:02d}:00+00:00",
                finished_at=f"2026-12-29T10:{t0 + 10:02d}:00+00:00", scenario_set="partial",
                scenarios_run=names, findings=[res(n) for n in fail],
                inconclusive=[res(n) for n in soft], bo_authed=k == 1, launch_error=launch,
                console_errors=len(names), screenshots=[f"/s/{n}.png" for n in names],
                phase_durations={"browser:chromium": {"seconds": 600, "outcome": "ok"}},
                scenario_spans={n: [i * 10**9, (i + 1) * 10**9] for i, n in enumerate(names)},
                scenario_counts={n: {"assertions": 0 if n == P.SMOKE_NAME else assertions,
                                     "console_errors": 1} for n in names})
    vres = {"errors": list(errors), "install": {"ok": install}, "boot": "cold", "boot_id": f"b{k}",
            "image_tag": "t", "scenario_notes": [], "skipped_scenarios": [], "extra_modules": []}
    return {"vres": vres, "cell": cell, "missing": None}


AU = [spec("a"), spec("b", ["a"]), spec("c"), spec("d")]


def merged(*parts):
    one = P.merge_cell("chromium", list(parts), AU, PL.derive_state)
    rec = {**(one["vres"] or {}), **(one["cell"] or {})}
    st = ({"state": "inconclusive", "reason": one["reason"]} if one["reason"]
          else PL.derive_state(rec, "chromium"))
    return one, rec, st


def test_merge_ok():
    _one, rec, st = merged(part(["a", "b"]), part(["a", "c", "d"], t0=3, k=1))
    ok = check("all shards pass -> pass, full", st["state"] == "pass" and rec["scenario_set"] == "full")
    ok &= check("scenarios_run: every spec once, in run order",
                rec["scenarios_run"] == [P.SMOKE_NAME, "a", "b", "c", "d"])
    ok &= check("assertions and console errors: a spec that ran twice counts once",
                rec["authored_assertions"] == 8 and rec["console_errors"] == 5)
    ok &= check("times: earliest start, latest end",
                rec["started_at"].startswith("2026-12-29T10:00")
                and rec["finished_at"].startswith("2026-12-29T10:13"))
    ok &= check("phases: shard 0 as usual, others suffixed",
                set(rec["phase_durations"]) == {"browser:chromium", "browser:chromium#s1"})
    ok &= check("bo_authed when any shard logged in", rec["bo_authed"] is True)
    _one, rec, st = merged(part(["a", "b"]), part(["c"]))
    ok &= check("a spec nobody ran -> partial", rec["scenario_set"] == "partial")
    p = part(["c"])
    p["vres"]["skipped_scenarios"] = [{"scenario": "d", "source": "d.json", "reason": "x"}]
    _one, rec, st = merged(part(["a", "b"]), p)
    ok &= check("a spec left out for a companion module is not missing",
                rec["scenario_set"] == "full" and len(rec["skipped_scenarios"]) == 1)
    return ok


def test_merge_bad():
    _o, rec, st = merged(part(["a", "b"], fail=["a"]), part(["a", "c", "d"], fail=["a"]))
    ok = check("a shared prerequisite that fails twice is one finding",
               st["state"] == "fail" and len(rec["findings"]) == 1 and rec["scenario_set"] == "full")
    _o, rec, st = merged(part(["a", "b"]), part(["a", "c", "d"], fail=["a"]))
    ok &= check("it fails in one shard only -> still fail", st["state"] == "fail")
    _o, rec, st = merged(part(["a", "b"]), part(["c", "d"], soft=["c"]))
    ok &= check("an inconclusive step stays visible",
                st["state"] == "pass" and len(rec["inconclusive"]) == 1)
    for why in ("crash", "stopped", "no-slots", "not-run"):
        _o, rec, st = merged(part(["a", "b"]), part([], missing=why))
        ok &= check(f"shard lost ({why}), no finding -> inconclusive {why}, partial",
                    (st["state"], st["reason"]) == ("inconclusive", why)
                    and rec["scenario_set"] == "partial")
    _o, rec, st = merged(part(["a", "b"], fail=["b"]), part([], missing="crash"))
    ok &= check("shard lost + a finding elsewhere -> fail, partial, the lost shard is named",
                st["state"] == "fail" and rec["scenario_set"] == "partial"
                and rec["browser_notes"] == ["shard 2/2: crash"])
    _o, rec, st = merged(part(["a", "b"]), part(["c"], install=False, errors=["module rejected"], k=1))
    ok &= check("install failed in one shard -> inconclusive install, error named",
                (st["state"], st["reason"]) == ("inconclusive", "install")
                and rec["errors"] == ["shard 2/2: install: module rejected"] and rec["boot_id"] == "b1")
    _o, rec, st = merged(part(["a", "b"]), part(["c"], launch="no browser"))
    ok &= check("browser did not start in one shard -> inconclusive launch-error",
                (st["state"], st["reason"]) == ("inconclusive", "launch-error"))
    one, _rec, _st = merged(part([], missing="crash"), part([], missing="stopped"))
    ok &= check("no shard has a result -> no version data, first cause",
                one == {"vres": None, "cell": None, "reason": "crash"})
    return ok


# --- partial rerun --------------------------------------------------------------------------
FILES = {f"{n}.json": f"h-{n}" for n in "abcd"}


def record(**more):
    names = [P.SMOKE_NAME, "a", "b", "c", "d"]
    rec = {"state": "pass", "boot": "cold", "scenario_set": "full", "spec_free_fingerprint": "code",
           "image_tag": "t", "spec_files": dict(FILES), "scenarios_run": names, "findings": [],
           "inconclusive": [], "source_fingerprint": "old", "started_at": "2026-12-29T09:00:00+00:00",
           "scenario_counts": {n: {"assertions": 3, "console_errors": 1} for n in names},
           "skipped_scenarios": [], "extra_modules": []}
    rec.update(more)
    return rec


def subset(records, files, au=None, fp="code", tag="t"):
    return P.reuse_subset(records, au or AU, files, fp, tag, lambda r: r["state"] in ("pass", "fail"))


def test_reuse_subset():
    sub, why = subset([record()], {**FILES, "c.json": "new"})
    ok = check("one changed spec: only that one runs",
               sub and sub["run"] == ["c"] and sub["reuse"] == ["a", "b", "d"]
               and sub["changed"] == ["c.json"])
    sub, why = subset([record()], {**FILES, "a.json": "new"})
    ok &= check("a changed prerequisite takes its dependents along", sub and sub["run"] == ["a", "b"])
    sub, why = subset([record()], {**FILES, "b.json": "new"})
    ok &= check("a changed dependent takes its prerequisite along", sub and sub["run"] == ["a", "b"])
    au = [*AU, spec("e")]
    sub, why = subset([record()], {**FILES, "e.json": "x"}, au)
    ok &= check("a new spec runs", sub and sub["run"] == ["e"])
    bad = record(state="fail", findings=[{"scenario": "c"}])
    sub, why = subset([bad], {**FILES, "c.json": "new"})
    ok &= check("the failed spec was edited -> it runs, the rest is kept", sub and sub["run"] == ["c"])
    sub, why = subset([bad], {**FILES, "d.json": "new"})
    ok &= check("a failed spec without a change -> full run", sub is None and "c" in why)
    sub, why = subset([record(state="fail", findings=[{"scenario": "b"}])], {**FILES, "a.json": "n"})
    ok &= check("failed, and its prerequisite was edited -> allowed", sub and sub["run"] == ["a", "b"])
    sub, why = subset([record(), {"spec_free_fingerprint": "code", "scenario_set": "partial",
                                  "boot": "warm", "state": "fail", "image_tag": "t",
                                  "findings": [{"scenario": "d"}]}], {**FILES, "c.json": "new"})
    ok &= check("a later failure on the same module content runs again",
                sub and sub["run"] == ["c", "d"])
    au = [spec("a"), spec("b"), spec("c", None), spec("d")]
    sub, why = subset([record()], {**FILES, "a.json": "new"}, au)
    ok &= check("spec without the key after a changed file runs with everything before it",
                sub is None and "3 of 4" in why)
    au5 = [spec(n) for n in "bcd"] + [spec("e", None), spec("f"), spec("g"), spec("h")]
    names = [P.SMOKE_NAME, *"abcdefgh"]
    big = record(scenarios_run=names, spec_files={f"{n}.json": n for n in "abcdefgh"},
                 scenario_counts={n: {"assertions": 1} for n in names})
    sub, why = subset([big], {f"{n}.json": n for n in "bcdefgh"}, au5)
    ok &= check("deleted spec: a later spec without the key runs again, the others stay",
                sub and sub["run"] == ["b", "c", "d", "e"] and sub["reuse"] == ["f", "g", "h"])
    au4 = [spec(n) for n in "bcd"]
    sub, why = subset([record()], {f"{n}.json": f"h-{n}" for n in "bcd"}, au4)
    ok &= check("only a deletion: nothing but the smoke runs", sub and sub["run"] == [] and
                sub["reuse"] == ["b", "c", "d"])
    for label, recs, kw in (
            ("module content changed", [record()], {"fp": "other"}),
            ("another image", [record()], {"tag": "t2"}),
            ("warm record", [record(boot="warm")], {}),
            ("partial record", [record(scenario_set="partial")], {}),
            ("record of an older runner", [record(spec_files=None)], {}),
            ("smoke failed", [record(findings=[{"scenario": P.SMOKE_NAME}])], {}),
            ("no record", [], {})):
        sub, why = subset(recs, {**FILES, "c.json": "new"}, **kw)
        ok &= check(f"full run: {label}", sub is None and why)
    sub, why = subset([record()], {n: "x" for n in FILES})
    ok &= check("everything changed -> full run", sub is None)
    return ok


def test_merge_reused():
    sub, _w = subset([record()], {**FILES, "c.json": "new"})
    new = record(scenario_set="partial", scenarios_run=[P.SMOKE_NAME, "c"],
                 scenario_counts={P.SMOKE_NAME: {"assertions": 0, "console_errors": 0},
                                  "c": {"assertions": 5, "console_errors": 0}})
    rec = dict(new)
    ok = check("joined", P.merge_reused(rec, sub, AU) is None)
    ok &= check("full again, every spec listed in run order",
                rec["scenario_set"] == "full"
                and rec["scenarios_run"] == [P.SMOKE_NAME, "a", "b", "c", "d"])
    ok &= check("assertions: new for c, old for the others", rec["authored_assertions"] == 5 + 9)
    ok &= check("the record says what it took over",
                rec["scenario_reuse"]["ran"] == 1 and rec["scenario_reuse"]["reused"] == 3
                and rec["scenario_reuse"]["from_fingerprint"] == "old")
    for label, more in (("inconclusive run", {"state": "inconclusive"}),
                        ("another image", {"image_tag": "z"}),
                        ("companion did not install", {"extra_modules": [{"name": "x", "ok": False}]}),
                        ("spec not driven", {"scenarios_run": [P.SMOKE_NAME]})):
        rec = {**new, **more}
        why = P.merge_reused(rec, sub, AU)
        ok &= check(f"not joined, stays partial: {label}",
                    bool(why) and rec["scenario_set"] == "partial")
    old = record(scenarios_run=[P.SMOKE_NAME, "a", "b", "c"],
                 skipped_scenarios=[{"scenario": "d", "reason": "no companion"}])
    old["scenario_counts"].pop("d")
    sub, _w = subset([old], {**FILES, "c.json": "new"})
    rec = dict(new)
    ok &= check("a spec left out for its companion stays left out, not passed",
                sub and P.merge_reused(rec, sub, AU) is None and "d" not in rec["scenarios_run"]
                and rec["skipped_scenarios"] == [{"scenario": "d", "reason": "no companion"}])
    return ok


def test_paths():
    ok = check("spec path", P.is_e2e_spec("tests/e2e/a.json"))
    ok &= check("fixture in a sub-folder is not a spec", not P.is_e2e_spec("tests/e2e/x/a.json"))
    ok &= check("php helper is not a spec", not P.is_e2e_spec("tests/e2e/a.php"))
    return ok


def main():
    ok = True
    for fn in (test_needs, test_split_properties, test_split_balance_and_auto, test_merge_ok,
               test_merge_bad, test_reuse_subset, test_merge_reused, test_paths):
        print(f"{fn.__name__}:")
        ok &= fn()
    print("\nALL PASS" if ok else "\nSOME FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
