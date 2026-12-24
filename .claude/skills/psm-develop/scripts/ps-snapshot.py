#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Frozen snapshot of a module for validation in the background.

Used by the opt-in background-verify mode of psm-develop (`references/background-verify.md`):
the function just applied is committed as a checkpoint, a detached git worktree is made at that
commit, and psm-validate's Docker layers run there while the working tree goes on to the next
function. Evidence is stamped with the content it saw, so validating the live folder while it
is being edited produces evidence that is stale the moment it is written; a snapshot cannot
change under the run.

A snapshot is throwaway: made by `start`, read by `status`, removed by `drop`. It carries a
marker (`psm-snapshot.json` in the worktree's own git dir, never inside the tree), so
`ps-parallel.py check` reports it under `snapshots` instead of treating it as another session.

Commands (all print one JSON object):

  start <module-path> [--function NAME]... [--dir DIR] [--dry-run]
      Make the snapshot at HEAD. Stops with exit 1 and `status`:
        dirty               the module or its context has uncommitted changes (they would not
                            be in the snapshot): commit the checkpoint first
        exists              this module already has a snapshot: one validation at a time
        shared_reports_dir  psm_reports_dir resolves outside the snapshot, so its evidence
                            would mix with the working tree's
        install_not_in_snapshot  the psm install (`_bmad/config.toml`, `_bmad/psm/scripts/`)
                            is not committed, so the snapshot has no project config to
                            validate under
      Output: {"status": "created", "worktree", "module_path", "commit", "functions",
      "reports_dir", "copied": [personal settings copied], "ignored_not_copied": [...]}

  status <module-path>
      Every snapshot of this module: {"snapshots": [{"worktree", "module_path", "commit",
      "created", "functions", "reports_dir", "content_same", "run", "verdict"}]}
        content_same  the module's source in THIS checkout still equals the snapshot's
                      (committed and uncommitted changes both count; `.memlog.md`, `.psm-*` and
                      the module context are bookkeeping and do not count); false = the
                      snapshot's verdict does not cover what is here now
        run           state file of the background driver, if one ran there (null otherwise)
        verdict       newest verdict in the snapshot's reports dir: {"path", "pass", "ready"}

  drop <module-path> [--worktree DIR] [--keep-verdict] [--force]
      Remove the module's snapshot(s). `--keep-verdict` first copies the newest verdict to
      `<this checkout's reports dir>/snapshot-<module>-<commit7>.verdict.json`. Refuses
      (`status: running`, exit 1) while the driver's process is alive, and (`status: dirty`)
      when git reports changes in the snapshot, unless `--force`. Only worktrees carrying the
      marker are ever removed.

Exit: 0 done; 1 a decision is needed (the `status` says which); 2 bad input or not a git repo.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUN_STATE = "{module}-snapshot-run.json"   # written by the background driver (ps-validate-docker.py)
VERDICT_RE = "{module}-[0-9]{{8}}-[0-9]{{6}}\\.json"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pp = _load("ps_parallel_for_snapshot", HERE / "ps-parallel.py")
Fail, NotGit, git, emit = pp.Fail, pp.NotGit, pp.git, pp.emit


marker_path, read_marker = pp.snapshot_marker_path, pp.snapshot_marker


def snapshots_of(root, name):
    """[(worktree root, marker)] for every snapshot of this module that still exists."""
    out = []
    for wt in pp.worktrees(root):
        wt_root = Path(wt["worktree"]).resolve()
        if wt_root == root or not wt_root.is_dir():
            continue
        marker = read_marker(wt_root)
        if marker and marker.get("module") == name:
            out.append((wt_root, marker))
    return out


def reports_dir(project_root):
    """psm_reports_dir of a project root, by its own resolver (None when it has none or fails)."""
    resolver = Path(project_root) / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
    if not resolver.is_file():
        return None
    cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(project_root),
                         "--key", "psm_reports_dir"], capture_output=True, text=True)
    return Path(cp.stdout.strip()).resolve() if cp.returncode == 0 and cp.stdout.strip() else None


def newest_verdict(folder, name):
    """{"path", "pass", "ready"} of the newest verdict file in a reports dir, or None."""
    if not folder or not Path(folder).is_dir():
        return None
    pattern = re.compile(VERDICT_RE.format(module=re.escape(name)))
    files = sorted(p for p in Path(folder).iterdir() if pattern.fullmatch(p.name))
    if not files:
        return None
    try:
        data = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"path": str(files[-1]), "pass": None, "ready": None, "unreadable": True}
    return {"path": str(files[-1]), "pass": data.get("pass"), "ready": data.get("ready")}


def run_state(folder, name):
    """Driver state of a snapshot: the file's content plus `alive` (its process still runs)."""
    path = Path(folder) / RUN_STATE.format(module=name) if folder else None
    if not path or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"path": str(path), "unreadable": True, "alive": False}
    alive = False
    pid = data.get("pid")
    if isinstance(pid, int) and data.get("status") == "running":
        try:
            os.kill(pid, 0)
            alive = True
        except ProcessLookupError:
            alive = False
        except OSError:
            alive = True   # cannot tell: treat as alive, a live run is never removed
    return {**data, "path": str(path), "alive": alive}


def cmd_start(args):
    root, rel, name, _prefix = pp.locate(args.module_path)
    context_rel = f"_bmad/psm/memory/projects/{name}.md"
    head = git(root, "rev-parse", "--verify", "--quiet", "HEAD", ok=None).stdout.strip()
    if not head:
        raise Fail("the repository has no commit yet")
    trees = pp.worktrees(root)
    home = Path(trees[0]["worktree"]).resolve() if trees else root
    folder = f"{home.name}-{name}-snapshot-{head[:7]}"
    target = Path(args.dir).resolve() if args.dir else home.parent / folder
    functions = [" ".join(f.split()) for f in (args.function or []) if f.strip()]
    dirty = [p for _xy, p in pp.status_z(root, "--", rel, context_rel)]
    ignored = [p for xy, p in pp.status_z(root, "--ignored", "--", rel, "_bmad", ".claude")
               if xy == "!!" and "__pycache__" not in p and not p.endswith(".pyc")]
    personal = sorted((root / "_bmad" / "custom").glob("*.user.toml"))
    personal += [p for p in [root / ".claude" / "settings.local.json"] if p.is_file()]
    copied = [p.relative_to(root).as_posix() for p in personal]
    existing = [str(wt) for wt, _m in snapshots_of(root, name)]
    out = {"worktree": str(target), "commit": head, "functions": functions,
           "module_path": str(target / rel) if rel != "." else str(target),
           "dirty": dirty, "existing": existing, "copied": copied,
           "ignored_not_copied": [p for p in ignored if p not in copied][:20]}

    def stop(status, why):
        emit({"status": status, **out, "copied": [], "why": why})
        return 1

    if existing:
        return stop("exists", "this module already has a snapshot; read its verdict and drop it "
                              "before making another (one background validation at a time)")
    if dirty:
        return stop("dirty", "the module or its context has uncommitted changes, which would "
                             "not be in the snapshot; commit the checkpoint first")
    if target.exists():
        raise Fail(f"{target} already exists")
    if args.dry_run:
        emit({"status": "dry-run", **out})
        return 0
    git(root, "worktree", "add", "--detach", str(target), head)
    try:
        for src in personal:   # personal settings are gitignored: they do not come with the worktree
            dst = target / src.relative_to(root)
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        reports = reports_dir(target)
        if reports is None or not (target / "_bmad" / "config.toml").is_file():
            git(root, "worktree", "remove", "--force", str(target), ok=None)
            return stop("install_not_in_snapshot",
                        "the snapshot holds no readable psm install (_bmad/config.toml and "
                        "_bmad/psm/scripts/ must be committed): it has no project config to "
                        "validate under")
        if target not in (reports, *reports.parents):
            git(root, "worktree", "remove", "--force", str(target), ok=None)
            return stop("shared_reports_dir",
                        f"psm_reports_dir resolves to {reports}, outside the snapshot: its "
                        "evidence would mix with the working tree's. Use a project-relative "
                        "psm_reports_dir for this mode")
        marker = {"module": name, "rel": rel, "commit": head, "functions": functions,
                  "source": str(root), "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        marker_path(target).write_text(json.dumps(marker, indent=2), encoding="utf-8")
    except Exception:
        git(root, "worktree", "remove", "--force", str(target), ok=None)
        raise
    emit({"status": "created", **out, "reports_dir": str(reports) if reports else None})
    return 0


def cmd_status(args):
    try:
        root, rel, name, _prefix = pp.locate(args.module_path)
    except NotGit:
        emit({"git": False, "module": Path(args.module_path).resolve().name, "snapshots": []})
        return 0
    out = []
    for wt_root, marker in snapshots_of(root, name):
        commit = marker.get("commit")
        # Compares the snapshot's commit with what is in this checkout NOW, uncommitted edits
        # included: the question is whether the snapshot's verdict still describes this content.
        # psm's own bookkeeping (memlog, plan artifacts, module context) is written all the time
        # and is no part of what a verdict proves: left out, or the answer would always be false.
        base = "" if rel == "." else f"{rel}/"
        spec = [rel, f":(exclude){base}.memlog.md", f":(exclude,glob){base}.psm-*"]
        same = bool(commit) and git(root, "diff", "--quiet", commit, "--", *spec,
                                    ok=None).returncode == 0 \
            and not [p for xy, p in pp.status_z(root, "--", *spec) if xy == "??"]
        reports = reports_dir(wt_root)
        out.append({"worktree": str(wt_root),
                    "module_path": str(wt_root / rel) if rel != "." else str(wt_root),
                    "commit": commit, "created": marker.get("created"),
                    "functions": marker.get("functions") or [],
                    "reports_dir": str(reports) if reports else None,
                    "content_same": same,
                    "run": run_state(reports, name),
                    "verdict": newest_verdict(reports, name)})
    emit({"git": True, "module": name, "snapshots": out})
    return 0


def cmd_drop(args):
    root, _rel, name, _prefix = pp.locate(args.module_path)
    found = snapshots_of(root, name)
    if args.worktree:
        want = Path(args.worktree).resolve()
        found = [(wt, m) for wt, m in found if wt == want]
        if not found:
            raise Fail(f"{want} is not a snapshot of module {name}")
    dropped, kept, blocked = [], [], []
    for wt_root, marker in found:
        reports = reports_dir(wt_root)
        state = run_state(reports, name)
        if state and state.get("alive"):
            blocked.append({"worktree": str(wt_root), "status": "running", "pid": state.get("pid")})
            continue
        if args.keep_verdict:
            verdict = newest_verdict(reports, name)
            here = reports_dir(root)
            if verdict and here:
                here.mkdir(parents=True, exist_ok=True)
                dst = here / f"snapshot-{name}-{str(marker.get('commit'))[:7]}.verdict.json"
                shutil.copy2(verdict["path"], dst)
                kept.append(str(dst))
        cp = git(root, "worktree", "remove", *(["--force"] if args.force else []), str(wt_root),
                 ok=None)
        if cp.returncode != 0:
            blocked.append({"worktree": str(wt_root), "status": "dirty",
                            "why": cp.stderr.strip() or cp.stdout.strip()})
            continue
        dropped.append(str(wt_root))
    emit({"status": "blocked" if blocked else "dropped", "dropped": dropped,
          "kept_verdicts": kept, "blocked": blocked})
    return 1 if blocked else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Frozen snapshot of a module for background validation.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ps = sub.add_parser("start", help="make a detached worktree at HEAD for this module")
    ps.add_argument("module_path")
    ps.add_argument("--function", action="append",
                    help="function the snapshot is meant to verify (repeatable; recorded only)")
    ps.add_argument("--dir", help="worktree folder (default: <repo>-<module>-snapshot-<commit7> "
                    "next to the main checkout)")
    ps.add_argument("--dry-run", action="store_true")
    ps.set_defaults(func=cmd_start)
    pt = sub.add_parser("status", help="snapshots of this module, their run state and verdict")
    pt.add_argument("module_path")
    pt.set_defaults(func=cmd_status)
    pd = sub.add_parser("drop", help="remove this module's snapshot(s)")
    pd.add_argument("module_path")
    pd.add_argument("--worktree", help="only this snapshot")
    pd.add_argument("--keep-verdict", action="store_true",
                    help="copy the newest verdict into this checkout's reports dir first")
    pd.add_argument("--force", action="store_true", help="remove even when git reports changes")
    pd.set_defaults(func=cmd_drop)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
