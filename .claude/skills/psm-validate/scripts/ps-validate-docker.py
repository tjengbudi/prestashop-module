#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Run the Docker layers of a validation with no agent in the loop.

For the opt-in background-verify mode of psm-develop: a frozen snapshot of the module
(`psm-develop/scripts/ps-snapshot.py`) is validated while the working tree moves on to the next
function. An agent that waits on Docker spends tokens on every phase line; this script waits
instead and reports once.

It calls the existing scripts in the order the orchestrator would, and changes nothing in the
module:
  1. session token, config copy, effective multistore value
  2. spec lint, Layer 1 static, Layer 2 flashlight + Layer 5 scenarios (the plan's own
     `next_commands`, re-planned until the evidence is fresh, at most --max-rounds times)
  3. Layer 4 browser E2E: every configured cell without passing evidence, one run per version,
     so a failing cell does not hide the other versions (the headless plan would stop at it)
  4. wrap-up with `--skip-adversarial`: a verdict of the Docker layers, marked
     `skipped_by_design: ["adversarial"]` and never `ready`
Layer 3 (the adversarial lens review) is NOT run: it needs an agent, and it reviews the whole
module, so it belongs to the closing validation of the working tree.

Usage:
  uv run scripts/ps-validate-docker.py <module-path> [--versions V,..] [--browsers b,..]
      [--max-rounds N] [--no-e2e]
`--versions` / `--browsers` only narrow the project's configured set (ps-run-config.py decides).

State, readable while it runs and after: `<psm_reports_dir>/<module>-snapshot-run.json`
  {"status": "running"|"done"|"error"|"stopped", "pid", "session", "config", "module_path",
   "started", "ended", "steps": [{"step", "rc", "seconds", ...}], "verdict", "pass", "ready",
   "summary", "error"}
`summary` is the wrap-up's own verdict summary (blocking findings, per version, unproven cells).
Child output goes to `<psm_reports_dir>/<module>-snapshot-run.log`. Last stdout line = the
final state as one JSON object.

The Docker daemon is checked before the first layer and after every Docker step. When it is
gone, or a layer reports that it skipped itself, the run ends as `error` with no verdict: the
layers answer a missing daemon with "skipped" and exit 0, which would otherwise end in a verdict
that reads `pass` over evidence that was never made.

Exit: 0 the verdict's `pass` is true; 1 it is not; 2 the run could not produce a verdict
(input, config, a script that failed to run, Docker gone); 143 stopped by SIGTERM (children are
told first).
"""
import argparse
import importlib.util
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONTEXT_SCRIPT = HERE.parents[1] / "psm-module-context" / "scripts" / "ps-module-context.py"
NO_SLOTS_RETRIES = 3
NO_SLOTS_WAIT = 60
DOCKER_RECHECK_WAIT = 10


class RunError(Exception):
    """The run cannot go on — state `error`, exit 2."""


def _load(filename, name):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Driver:
    def __init__(self, module_dir, project_root, reports, args):
        self.module_dir, self.root, self.reports, self.args = module_dir, project_root, reports, args
        self.name = module_dir.name
        self.state_path = reports / f"{self.name}-snapshot-run.json"
        self.log_path = reports / f"{self.name}-snapshot-run.log"
        self.child = None
        self.docker_ok = None   # callable -> bool, set by main(); None = not checked (tests)
        self.state = {"status": "running", "pid": os.getpid(), "session": None, "config": None,
                      "module_path": str(module_dir), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                      "ended": None, "steps": [], "verdict": None, "pass": None, "ready": None,
                      "summary": None, "error": None}

    def save(self):
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    def run(self, step, cmd, capture=False, **extra):
        """One child command. Output goes to the run log; with `capture`, stdout is returned too."""
        started = time.time()
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n=== {step}: {shlex.join(str(c) for c in cmd)}\n")
            log.flush()
            self.child = subprocess.Popen([str(c) for c in cmd], text=True, stderr=log,
                                          stdout=subprocess.PIPE if capture else log,
                                          start_new_session=True)
            out = self.child.communicate()[0] if capture else None
            rc = self.child.wait()
            self.child = None
            if capture and out:
                log.write(out)
        self.state["steps"].append({"step": step, "rc": rc,
                                    "seconds": round(time.time() - started), **extra})
        self.save()
        return rc, out

    def need_docker(self, when):
        """Docker gone = no verdict. A layer that finds no daemon reports `skipped` with exit 0,
        and the verdict would then read `pass` over evidence that was never made."""
        if self.docker_ok is None:
            return
        for attempt in (1, 2):
            if self.docker_ok():
                return
            if attempt == 1:
                time.sleep(DOCKER_RECHECK_WAIT)
        raise RunError(f"the Docker daemon is not reachable ({when}): this run gives no verdict; "
                       f"start Docker and run the driver again (see {self.log_path})")

    def plan(self, label):
        cmd = ["uv", "run", HERE / "ps-plan-layers.py", self.module_dir, "--reports-dir", self.reports,
               "--per-version", "--session", self.state["session"], "--config", self.state["config"],
               "--multistore", self.multistore, "--headless"]
        rc, out = self.run(label, cmd, capture=True)
        if rc != 0:
            raise RunError(f"{label}: ps-plan-layers.py exit {rc} (see {self.log_path})")
        try:
            return json.loads(out)
        except (json.JSONDecodeError, TypeError) as e:
            raise RunError(f"{label}: plan output is not JSON ({e})") from e

    def prepare(self):
        self.need_docker("before the first layer")
        rc, out = self.run("session", ["uv", "run", HERE / "ps-plan-layers.py", "--new-session"],
                           capture=True)
        token = (out or "").strip()
        if rc != 0 or not token:
            raise RunError("could not mint a session token")
        self.state["session"] = token
        cfg = self.reports / f"{self.name}-psm-config.snapshot.{token}.json"
        cmd = ["uv", "run", HERE / "ps-run-config.py", "--project-root", self.root, "--out", cfg]
        for flag, val in (("--versions", self.args.versions), ("--browsers", self.args.browsers)):
            if val:
                cmd += [flag, val]
        rc, out = self.run("config", cmd, capture=True)
        if rc != 0 or not cfg.is_file():
            raise RunError(f"ps-run-config.py exit {rc}: the project config could not be written "
                           f"(see {self.log_path})")
        self.state["config"] = str(cfg)
        self.cfg = json.loads(cfg.read_text(encoding="utf-8"))
        rc, out = self.run("multistore", ["uv", "run", CONTEXT_SCRIPT, "multistore", "--memory-dir",
                                          self.root / "_bmad" / "psm" / "memory", "--module",
                                          self.name], capture=True)
        try:
            self.multistore = json.loads(out)["effective"]
        except (json.JSONDecodeError, TypeError, KeyError) as e:
            raise RunError(f"effective multistore value unreadable ({e})") from e
        if self.multistore not in ("ya", "tidak"):
            raise RunError(f"effective multistore value is {self.multistore!r}")
        self.save()

    def docker_layers(self):
        """Layers 1, 2 and 5 through the plan's own commands, until their evidence is fresh."""
        for round_no in range(1, self.args.max_rounds + 1):
            plan = self.plan(f"plan-{round_no}")
            nc = plan.get("next_commands") or {}
            if round_no == 1 and nc.get("spec_lint"):
                self.run("spec-lint", shlex.split(nc["spec_lint"]))
            if plan.get("phase1_reuse"):
                return plan
            if nc.get("static"):
                self.run("static", shlex.split(nc["static"]), round=round_no)
            for entry in (nc.get("host_layers") or []) + (nc.get("other_layers") or []):
                self.run(entry["layer"], shlex.split(entry["cmd"]), versions=entry.get("versions"),
                         round=round_no)
                self.need_docker(f"after {entry['layer']} {entry.get('versions') or ''}".strip())
        return self.plan("plan-after-layers")

    def e2e(self, plan):
        """Every configured cell that has no passing evidence, one run per version."""
        if self.args.no_e2e or str(self.cfg.get("psm_e2e_enabled", "true")).lower() == "false":
            self.state["steps"].append({"step": "e2e", "skipped": "disabled"})
            return
        step = str(plan.get("e2e_step") or "")
        if step.startswith("blocked"):
            self.state["steps"].append({"step": "e2e", "skipped": step,
                                        "causes": plan.get("e2e_blocked_causes")})
            return
        cells = {}
        for row in plan.get("rerun_matrix") or []:
            if row.get("layer") == "e2e":
                cells.setdefault(row["version"], []).append(row["browser"])
        tier = plan.get("e2e_tier")
        for ver, browsers in cells.items():
            arg = f"{ver}:{'+'.join(browsers)}"
            cmd = ["uv", "run", HERE / "ps-run-layer.py", "--layer", "e2e", "--module",
                   self.module_dir, "--reports-dir", self.reports, "--cells", arg, "--tier",
                   str(tier if tier in (0, 1) else 1), "--session", self.state["session"],
                   "--config", self.state["config"]]
            for attempt in range(1, NO_SLOTS_RETRIES + 1):
                rc, out = self.run(f"e2e {arg}", cmd, capture=True, attempt=attempt)
                last = (out or "").strip().splitlines()[-1:] or [""]
                # The daemon-wide slot cap was full for all of psm_e2e_slot_wait: not a result.
                if rc == 1 and "no-slots" in last[0] and attempt < NO_SLOTS_RETRIES:
                    time.sleep(NO_SLOTS_WAIT)
                    continue
                break
            self.need_docker(f"after e2e {arg}")
            try:
                skipped = json.loads(last[0]).get("e2e_status") == "skipped"
            except (json.JSONDecodeError, AttributeError):
                skipped = False
            if skipped:   # the layer itself found no Docker: nothing was tested
                raise RunError(f"e2e {arg} was skipped by the layer, not run (see {self.log_path})")

    def wrap_up(self):
        cmd = ["uv", "run", HERE / "ps-wrap-up.py", self.module_dir, "--reports-dir", self.reports,
               "--session", self.state["session"], "--config", self.state["config"],
               "--multistore", self.multistore, "--headless", "--skip-adversarial"]
        rc, out = self.run("wrap-up", cmd, capture=True)
        try:
            last = json.loads((out or "").strip().splitlines()[-1])
            verdict = json.loads(Path(last["verdict"]).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IndexError, KeyError, TypeError, OSError) as e:
            raise RunError(f"wrap-up exit {rc} gave no verdict ({e}; see {self.log_path})") from e
        self.state.update(verdict=last["verdict"], summary=last.get("summary"),
                          **{"pass": verdict.get("pass"), "ready": verdict.get("ready")})

    def finish(self, status, error=None):
        self.state.update(status=status, error=error, ended=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        self.save()
        print(json.dumps(self.state, ensure_ascii=False))

    def stop(self, *_):
        """SIGTERM: tell the running layer first (it tears its own containers down), then leave."""
        if self.child and self.child.poll() is None:
            try:
                os.killpg(self.child.pid, signal.SIGTERM)
                self.child.wait(timeout=120)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self.finish("stopped", "stopped by SIGTERM")
        sys.exit(143)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Docker layers of a validation, without an agent.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--versions", help="narrow the configured versions (comma-separated)")
    ap.add_argument("--browsers", help="narrow the configured browsers (comma-separated)")
    ap.add_argument("--max-rounds", type=int, default=2,
                    help="how often Layers 1/2/5 are re-planned before giving up on fresh evidence")
    ap.add_argument("--no-e2e", action="store_true", help="skip Layer 4")
    args = ap.parse_args(argv)
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: not a folder: {module_dir}", file=sys.stderr)
        return 2
    if args.max_rounds < 1:
        print("error: --max-rounds must be at least 1", file=sys.stderr)
        return 2
    fl = _load("ps-flashlight-run.py", "ps_flashlight_run_for_driver")
    root = fl.find_project_root(module_dir)
    resolver = root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py" if root else None
    if not resolver or not resolver.is_file():
        print(f"error: no psm project found above {module_dir}", file=sys.stderr)
        return 2
    cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(root), "--key",
                         "psm_reports_dir"], capture_output=True, text=True)
    if cp.returncode != 0 or not cp.stdout.strip():
        print(f"error: psm_reports_dir unreadable: {cp.stderr.strip()}", file=sys.stderr)
        return 2
    reports = Path(cp.stdout.strip()).resolve()
    reports.mkdir(parents=True, exist_ok=True)
    driver = Driver(module_dir, root, reports, args)
    driver.docker_ok = fl.docker_available
    signal.signal(signal.SIGTERM, driver.stop)
    driver.save()
    try:
        driver.prepare()
        plan = driver.docker_layers()
        driver.e2e(plan)
        driver.wrap_up()
    except RunError as e:
        driver.finish("error", str(e))
        return 2
    driver.finish("done")
    return 0 if driver.state["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
