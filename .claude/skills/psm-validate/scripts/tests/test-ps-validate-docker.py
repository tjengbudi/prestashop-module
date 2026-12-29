#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tests of ps-validate-docker.py with the child commands faked (no Docker, no real layers).

Contract: (1) the order of work — token, config copy, multistore, spec lint, Layers 1/2/5 from
the plan's own commands until fresh, E2E per version for every unproven cell, wrap-up with
--skip-adversarial; (2) a failing cell does not stop the other versions; (3) a full slot cap is
retried, not recorded as a result; (4) the state file is written as it goes and ends `done`,
`error` or `stopped`; (5) nothing here ever asks for Layer 3.
Run: uv run scripts/tests/test-ps-validate-docker.py
"""
import argparse
import contextlib
import importlib.util
import io
import json
import signal
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "ps-validate-docker.py"

spec = importlib.util.spec_from_file_location("ps_validate_docker", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def plan(phase1_reuse=False, cells=(), step="cold-canary", tier=0, causes=None):
    return {"phase1_reuse": phase1_reuse, "e2e_step": step, "e2e_tier": tier,
            "e2e_blocked_causes": causes or {},
            "rerun_matrix": [{"layer": "static", "version": "9.1"}]
            + [{"layer": "e2e", "version": v, "browser": b, "reason": "missing"} for v, b in cells],
            "next_commands": {
                "spec_lint": "uv run lint.py m",
                "static": None if phase1_reuse else "uv run static.py m --versions 8.1,9.1",
                "host_layers": [] if phase1_reuse else [
                    {"layer": "flashlight", "versions": ["9.1"], "cmd": "uv run layer.py --versions 9.1"},
                    {"layer": "scenario", "versions": ["9.1"], "cmd": "uv run layer.py --versions 9.1"}],
                "other_layers": [] if phase1_reuse else [
                    {"layer": "flashlight,scenario", "versions": ["8.1"], "cmd": "uv run layer.py --versions 8.1"}]}}


class Fake:
    """Stands in for Driver.run: records every step and answers from a script of replies."""

    def __init__(self, driver, replies):
        self.driver, self.replies, self.calls = driver, replies, []

    def __call__(self, step, cmd, capture=False, **extra):
        cmd = [str(c) for c in cmd]
        self.calls.append((step, cmd))
        reply = self.replies.get(step, (0, ""))
        if isinstance(reply, list):          # one reply per call of the same step
            reply = reply.pop(0) if len(reply) > 1 else reply[0]
        rc, out = reply
        self.driver.state["steps"].append({"step": step, "rc": rc, "seconds": 0, **extra})
        self.driver.save()
        return rc, (out if capture else None)

    def steps(self):
        return [s for s, _ in self.calls]


def make(td, **argkw):
    root = Path(td) / "proj"
    module = root / "modules" / "mymod"
    reports = root / "_bmad-output" / "psm-validate"
    module.mkdir(parents=True, exist_ok=True)
    reports.mkdir(parents=True, exist_ok=True)
    args = argparse.Namespace(versions=None, browsers=None, max_rounds=2, no_e2e=False)
    for k, v in argkw.items():
        setattr(args, k, v)
    return mod.Driver(module, root, reports, args), reports


def prepared(td, cfg=None, **argkw):
    """A driver past `prepare`, with its config copy on disk."""
    d, reports = make(td, **argkw)
    d.state["session"] = "abcdefgh12345678"
    cfgp = reports / "cfg.json"
    cfgp.write_text(json.dumps(cfg or {"psm_e2e_enabled": "true"}), encoding="utf-8")
    d.state["config"], d.cfg, d.multistore = str(cfgp), cfg or {"psm_e2e_enabled": "true"}, "tidak"
    return d, reports


def test_prepare():
    ok = True
    print("[prepare]")
    with tempfile.TemporaryDirectory() as td:
        d, reports = make(td, versions="9.1", browsers="chromium")

        def cfg_writer(step, cmd, capture=False, **extra):
            if step == "config":
                Path(cmd[cmd.index("--out") + 1]).write_text(json.dumps({"psm_e2e_enabled": "true"}))
            return fake(step, cmd, capture, **extra)
        fake = Fake(d, {"session": (0, "abcdefgh12345678\n"),
                        "multistore": (0, json.dumps({"effective": "ya"}))})
        d.run = cfg_writer
        d.prepare()
        cfg_cmd = dict(fake.calls)["config"]
        ok &= check("order: session token, config copy, multistore",
                    fake.steps() == ["session", "config", "multistore"])
        ok &= check("config copy is named after the session and narrowed by the caller's flags",
                    d.state["config"].endswith("mymod-psm-config.snapshot.abcdefgh12345678.json")
                    and cfg_cmd[cfg_cmd.index("--versions") + 1] == "9.1"
                    and cfg_cmd[cfg_cmd.index("--browsers") + 1] == "chromium")
        ok &= check("multistore = the effective value of the module context", d.multistore == "ya")
        ok &= check("state file exists while running and names pid and session",
                    json.loads(d.state_path.read_text())["status"] == "running"
                    and json.loads(d.state_path.read_text())["session"] == "abcdefgh12345678")
    for label, replies in (("no token", {"session": (0, "")}),
                           ("config script fails", {"session": (0, "abcdefgh12345678"), "config": (1, "")}),
                           ("multistore unreadable", {"session": (0, "abcdefgh12345678"),
                                                      "multistore": (0, "not json")}),
                           ("multistore not ya/tidak", {"session": (0, "abcdefgh12345678"),
                                                        "multistore": (0, json.dumps({"effective": "none"}))})):
        with tempfile.TemporaryDirectory() as td:
            d, reports = make(td)
            fake = Fake(d, replies)

            def run(step, cmd, capture=False, _fake=fake, _replies=replies, **extra):
                if step == "config" and _replies.get("config", (0, ""))[0] == 0:
                    Path(cmd[cmd.index("--out") + 1]).write_text("{}")
                return _fake(step, cmd, capture, **extra)
            d.run = run
            raised = False
            try:
                d.prepare()
            except mod.RunError:
                raised = True
            ok &= check(f"prepare stops with RunError: {label}", raised)
    return ok


def test_layers():
    ok = True
    print("[Layers 1/2/5]")
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td)
        fake = Fake(d, {"plan-1": (0, json.dumps(plan())),
                        "plan-2": (0, json.dumps(plan(phase1_reuse=True, cells=[("9.1", "chromium")])))})
        d.run = fake
        out = d.docker_layers()
        ok &= check("stale evidence: lint, static, host layer, other layers, then a new plan",
                    fake.steps() == ["plan-1", "spec-lint", "static", "flashlight", "scenario",
                                     "flashlight,scenario", "plan-2"])
        ok &= check("the plan's own command strings are run as they are",
                    [c for s, c in fake.calls if s in ("flashlight", "scenario", "flashlight,scenario")]
                    == [["uv", "run", "layer.py", "--versions", "9.1"]] * 2 + [
                        ["uv", "run", "layer.py", "--versions", "8.1"]])
        ok &= check("the fresh plan is handed on (it holds the E2E cells)",
                    out["phase1_reuse"] is True and len(out["rerun_matrix"]) == 2)
        plan_cmd = fake.calls[0][1]
        ok &= check("plan call: per-version, headless, this session, config and multistore",
                    all(x in plan_cmd for x in ("--per-version", "--headless", "abcdefgh12345678"))
                    and plan_cmd[plan_cmd.index("--multistore") + 1] == "tidak")
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td)
        fake = Fake(d, {"plan-1": (0, json.dumps(plan(phase1_reuse=True)))})
        d.run = fake
        d.docker_layers()
        ok &= check("fresh evidence: lint only, no layer is run again",
                    fake.steps() == ["plan-1", "spec-lint"])
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td, max_rounds=2)
        never = (0, json.dumps(plan()))
        fake = Fake(d, {"plan-1": never, "plan-2": never, "plan-after-layers": never})
        d.run = fake
        d.docker_layers()
        ok &= check("a layer that never yields evidence is tried --max-rounds times, then given up",
                    fake.steps().count("static") == 2 and fake.steps()[-1] == "plan-after-layers"
                    and fake.steps().count("spec-lint") == 1)
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td)
        d.run = Fake(d, {"plan-1": (2, "")})
        raised = False
        try:
            d.docker_layers()
        except mod.RunError:
            raised = True
        ok &= check("a plan that fails stops the run (RunError)", raised)
        d.run = Fake(d, {"plan-1": (0, "not json")})
        raised = False
        try:
            d.docker_layers()
        except mod.RunError:
            raised = True
        ok &= check("a plan that is not JSON stops the run (RunError)", raised)
    return ok


def test_e2e():
    ok = True
    print("[Layer 4]")
    cells = [("8.1", "chromium"), ("8.1", "firefox"), ("9.1", "chromium"), ("9.1", "firefox")]
    with tempfile.TemporaryDirectory() as td:
        d, reports = prepared(td)
        fake = Fake(d, {"e2e 8.1:chromium+firefox": (3, '{"e2e_status": "ran"}'),
                        "e2e 9.1:chromium+firefox": (0, '{"e2e_status": "ran"}')})
        d.run = fake
        d.e2e(plan(phase1_reuse=True, cells=cells, tier=0))
        ok &= check("one run per version with all its browsers; a failing version does not stop the next",
                    fake.steps() == ["e2e 8.1:chromium+firefox", "e2e 9.1:chromium+firefox"])
        cmd = fake.calls[0][1]
        ok &= check("E2E goes through ps-run-layer with cells, the plan's tier, session and config",
                    cmd[2].endswith("ps-run-layer.py") and cmd[cmd.index("--layer") + 1] == "e2e"
                    and cmd[cmd.index("--cells") + 1] == "8.1:chromium+firefox"
                    and cmd[cmd.index("--tier") + 1] == "0"
                    and cmd[cmd.index("--session") + 1] == "abcdefgh12345678"
                    and cmd[cmd.index("--config") + 1] == str(reports / "cfg.json"))
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td)
        slept = []
        saved = mod.time.sleep
        mod.time.sleep = slept.append
        try:
            fake = Fake(d, {"e2e 9.1:chromium": [(1, '{"e2e_status": "ran", "reason": "no-slots"}'),
                                                (1, '{"e2e_status": "ran", "reason": "no-slots"}'),
                                                (0, '{"e2e_status": "ran"}')]})
            d.run = fake
            d.e2e(plan(phase1_reuse=True, cells=[("9.1", "chromium")]))
            ok &= check("full slot cap: waited and retried until it runs",
                        fake.steps() == ["e2e 9.1:chromium"] * 3 and slept == [mod.NO_SLOTS_WAIT] * 2)
            fake = Fake(d, {"e2e 9.1:chromium": (1, '{"e2e_status": "ran", "reason": "no-slots"}')})
            d.run = fake
            d.e2e(plan(phase1_reuse=True, cells=[("9.1", "chromium")]))
            ok &= check("slot cap never frees: bounded retries, then on to the wrap-up",
                        len(fake.calls) == mod.NO_SLOTS_RETRIES)
            fake = Fake(d, {"e2e 9.1:chromium": (1, '{"e2e_status": "ran", "reason": "inconclusive"}')})
            d.run = fake
            d.e2e(plan(phase1_reuse=True, cells=[("9.1", "chromium")]))
            ok &= check("an inconclusive cell (not no-slots) is a result: no retry", len(fake.calls) == 1)
        finally:
            mod.time.sleep = saved
    for label, kw, pl, expect in (
            ("--no-e2e", {"no_e2e": True}, plan(cells=cells), "disabled"),
            ("psm_e2e_enabled false", {"cfg": {"psm_e2e_enabled": "false"}}, plan(cells=cells), "disabled"),
            ("plan says blocked", {}, plan(cells=cells, step="blocked-infra",
                                           causes={"9.1:chromium": "docker"}), "blocked-infra")):
        with tempfile.TemporaryDirectory() as td:
            d, _ = prepared(td, **kw)
            fake = Fake(d, {})
            d.run = fake
            d.e2e(pl)
            ok &= check(f"E2E skipped and the reason recorded: {label}",
                        fake.calls == [] and d.state["steps"][-1].get("skipped") == expect)
    with tempfile.TemporaryDirectory() as td:
        d, _ = prepared(td)
        fake = Fake(d, {})
        d.run = fake
        d.e2e(plan(phase1_reuse=True, cells=[]))
        ok &= check("every cell already proven: nothing to run", fake.calls == [])
    ok &= test_docker_gone()
    return ok


def test_docker_gone():
    """A daemon that is gone must end the run without a verdict (measured 2026-12-25: the layers
    answered `skipped`, exit 0, and the verdict read `pass`)."""
    ok = True
    print("[Docker gone]")
    saved = mod.time.sleep
    mod.time.sleep = lambda _s: None

    def raises(fn):
        try:
            fn()
        except mod.RunError as e:
            return str(e)
        return None
    try:
        with tempfile.TemporaryDirectory() as td:
            d, _ = make(td)
            d.docker_ok = lambda: False
            fake = Fake(d, {})
            d.run = fake
            err = raises(d.prepare)
            ok &= check("no daemon before the first layer -> RunError, nothing was run",
                        err and "Docker" in err and fake.calls == [])
        with tempfile.TemporaryDirectory() as td:
            d, _ = prepared(td)
            answers = [False, True]
            d.docker_ok = lambda: answers.pop(0)
            ok &= check("one failed check is tried again before the run is given up",
                        raises(lambda: d.need_docker("x")) is None and answers == [])
        with tempfile.TemporaryDirectory() as td:
            d, _ = prepared(td)
            alive = [True]
            d.docker_ok = lambda: alive[0]
            fake = Fake(d, {"plan-1": (0, json.dumps(plan())), "flashlight,scenario": (0, "")})

            def run(step, cmd, capture=False, **extra):
                out = fake(step, cmd, capture=capture, **extra)
                if step == "flashlight,scenario":
                    alive[0] = False          # the daemon dies during the layer; the layer exits 0
                return out
            d.run = run
            err = raises(d.docker_layers)
            ok &= check("daemon dies during Layer 2/5 (the layer still exits 0) -> RunError, "
                        "no later layer is started",
                        err and "after flashlight,scenario" in err
                        and fake.steps().count("flashlight,scenario") == 1
                        and "plan-2" not in fake.steps())
        with tempfile.TemporaryDirectory() as td:
            d, _ = prepared(td)
            d.docker_ok = lambda: True
            line = json.dumps({"e2e_status": "skipped", "reason": "Docker tidak tersedia", "cells": {}})
            fake = Fake(d, {"e2e 8.1:chromium": (0, "note\n" + line + "\n"),
                            "e2e 9.1:chromium": (0, '{"e2e_status": "ran"}')})
            d.run = fake
            err = raises(lambda: d.e2e(plan(phase1_reuse=True,
                                            cells=[("8.1", "chromium"), ("9.1", "chromium")])))
            ok &= check("a cell the layer skipped by itself (exit 0) -> RunError, not a verdict",
                        err and "skipped" in err and fake.steps() == ["e2e 8.1:chromium"])
        with tempfile.TemporaryDirectory() as td:
            d, _ = prepared(td)
            alive = [True]
            d.docker_ok = lambda: alive[0]
            fake = Fake(d, {"e2e 9.1:chromium": (3, '{"e2e_status": "ran"}')})

            def run2(step, cmd, capture=False, **extra):
                out = fake(step, cmd, capture=capture, **extra)
                alive[0] = False
                return out
            d.run = run2
            err = raises(lambda: d.e2e(plan(phase1_reuse=True, cells=[("9.1", "chromium")])))
            ok &= check("daemon dies during a cell -> RunError", err and "after e2e 9.1:chromium" in err)
    finally:
        mod.time.sleep = saved
    return ok


def test_wrap_up_and_main():
    ok = True
    print("[wrap-up, final state, CLI]")
    with tempfile.TemporaryDirectory() as td:
        d, reports = prepared(td)
        verdict = reports / "mymod-20261224-120000.json"
        verdict.write_text(json.dumps({"pass": False, "ready": False,
                                       "skipped_by_design": ["adversarial"]}), encoding="utf-8")
        line = json.dumps({"verdict": str(verdict), "aggregate_exit": 1,
                           "summary": {"blocking": [{"id": "e2e-x"}]}})
        fake = Fake(d, {"wrap-up": (1, "noise\n" + line + "\n")})
        d.run = fake
        d.wrap_up()
        cmd = fake.calls[0][1]
        ok &= check("wrap-up: headless, --skip-adversarial, never --release or a lens flag",
                    "--skip-adversarial" in cmd and "--headless" in cmd and "--release" not in cmd
                    and "--lenses-only" not in cmd and "--inline" not in cmd)
        ok &= check("verdict path, pass/ready and the summary are taken into the state",
                    d.state["verdict"] == str(verdict) and d.state["pass"] is False
                    and d.state["ready"] is False and d.state["summary"]["blocking"][0]["id"] == "e2e-x")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            d.finish("done")
        final = json.loads(buf.getvalue().strip().splitlines()[-1])
        ok &= check("finish: last stdout line = the state, also on disk, with an end time",
                    final["status"] == "done" and final["ended"]
                    and json.loads(d.state_path.read_text()) == final)
        d.run = Fake(d, {"wrap-up": (2, "error: something\n")})
        raised = False
        try:
            d.wrap_up()
        except mod.RunError:
            raised = True
        ok &= check("wrap-up without a verdict line -> RunError", raised)
    with tempfile.TemporaryDirectory() as td:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc_missing = mod.main([str(Path(td) / "nope")])
            loose = Path(td) / "loose"
            loose.mkdir()
            rc_noproj = mod.main([str(loose)])
            rc_rounds = mod.main([str(loose), "--max-rounds", "0"])
        ok &= check("CLI: missing folder, folder outside a psm project, --max-rounds 0 -> exit 2",
                    (rc_missing, rc_noproj, rc_rounds) == (2, 2, 2))
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "proj"
        module = root / "modules" / "mymod"
        reports = root / "_bmad-output" / "psm-validate"
        module.mkdir(parents=True)
        stub = root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
        stub.parent.mkdir(parents=True)
        (root / "_bmad" / "config.toml").write_text("", encoding="utf-8")
        stub.write_text(f"print({str(reports)!r})\n", encoding="utf-8")
        saved = {n: getattr(mod.Driver, n) for n in ("prepare", "docker_layers", "e2e", "wrap_up")}
        old_term = signal.getsignal(signal.SIGTERM)

        wired = []

        def run_main(passed=None, fail=False):
            def wrap(self):
                if fail:
                    raise mod.RunError("wrap-up gave no verdict")
                self.state.update({"pass": passed, "ready": False})
            mod.Driver.prepare = lambda self: wired.append(callable(self.docker_ok))
            mod.Driver.docker_layers = lambda self: {}
            mod.Driver.e2e = lambda self, plan: None
            mod.Driver.wrap_up = wrap
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = mod.main([str(module)])
            return rc, json.loads((reports / "mymod-snapshot-run.json").read_text(encoding="utf-8"))
        try:
            rc_pass, st_pass = run_main(passed=True)
            rc_fail, st_fail = run_main(passed=False)
            rc_err, st_err = run_main(fail=True)
        finally:
            for n, f in saved.items():
                setattr(mod.Driver, n, f)
            signal.signal(signal.SIGTERM, old_term)
        ok &= check("main() hands the driver the Docker check of the layer scripts",
                    wired == [True, True, True])
        ok &= check("exit code: 0 for a passing verdict, 1 for a verdict that does not pass",
                    (rc_pass, st_pass["status"], rc_fail, st_fail["status"]) == (0, "done", 1, "done"))
        ok &= check("a step that fails to run -> exit 2, state `error` with the reason",
                    rc_err == 2 and st_err["status"] == "error" and "no verdict" in st_err["error"])
    src = SCRIPT.read_text(encoding="utf-8")
    ok &= check("the driver never calls a lens or adversarial step",
                "ps-lens" not in src and "lenses_merge" not in src and '"--release"' not in src)
    return ok


def main():
    ok = all([test_prepare(), test_layers(), test_e2e(), test_wrap_up_and_main()])
    print("\nALL PASS" if ok else "\nFAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
