#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tests of ps-snapshot.py on a real git repository in a temporary folder.

Contract: (1) start makes a detached worktree at HEAD with a marker outside the tree, copies
personal settings, and refuses a dirty module, a second snapshot and a shared reports dir;
(2) status tells whether this checkout still equals the snapshot and reports the driver state
and the newest verdict; (3) drop removes only marked worktrees, never one whose driver is
alive, and can keep the verdict; (4) ps-parallel.py check lists a snapshot under `snapshots`,
not `others`. Run: uv run scripts/tests/test-ps-snapshot.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "ps-snapshot.py"
PARALLEL = HERE.parent / "ps-parallel.py"
REL = "modules/mymod"
CTX = "_bmad/psm/memory/projects/mymod.md"
RESOLVER = '''import argparse, pathlib, sys
ap = argparse.ArgumentParser(); ap.add_argument("--project-root"); ap.add_argument("--key")
a = ap.parse_args()
root = pathlib.Path(a.project_root).resolve()
override = root / "reports-dir.txt"
print(override.read_text().strip() if override.is_file() else root / "_bmad-output" / "psm-validate")
'''


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def git(cwd, *args, ok=True):
    cp = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                         "-c", "commit.gpgsign=false", *args], capture_output=True, text=True)
    if ok and cp.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {cp.stderr or cp.stdout}")
    return cp


def run(script, *args):
    cp = subprocess.run([sys.executable, str(script), *[str(a) for a in args]],
                        capture_output=True, text=True)
    try:
        out = json.loads(cp.stdout) if cp.stdout.strip() else {}
    except ValueError:
        out = {}
    return cp.returncode, out, cp.stderr


def make_repo(td):
    repo = Path(td) / "proj"
    (repo / REL).mkdir(parents=True)
    (repo / REL / "mymod.php").write_text("<?php\n// v1\n", encoding="utf-8")
    (repo / CTX).parent.mkdir(parents=True)
    (repo / CTX).write_text("# context\n", encoding="utf-8")
    (repo / "_bmad" / "psm" / "scripts").mkdir(parents=True)
    (repo / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py").write_text(RESOLVER, encoding="utf-8")
    (repo / "_bmad" / "config.toml").write_text("[modules.psm]\n", encoding="utf-8")
    (repo / "_bmad" / "custom").mkdir(parents=True)
    (repo / "_bmad" / "custom" / "config.user.toml").write_text("x = 1\n", encoding="utf-8")
    (repo / ".gitignore").write_text("*.user.toml\n_bmad-output/\nreports-dir.txt\n", encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    return repo


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        repo = make_repo(td)
        mod = repo / REL
        head = git(repo, "rev-parse", "HEAD").stdout.strip()

        print("[start]")
        (mod / "mymod.php").write_text("<?php\n// edited\n", encoding="utf-8")
        rc, out, _ = run(SCRIPT, "start", mod)
        ok &= check("dirty module -> status dirty, exit 1, nothing made",
                    rc == 1 and out.get("status") == "dirty" and REL + "/mymod.php" in out.get("dirty", [])
                    and not Path(out["worktree"]).exists())
        git(repo, "checkout", "--", REL)
        (repo / CTX).write_text("# context changed\n", encoding="utf-8")
        rc, out, _ = run(SCRIPT, "start", mod)
        ok &= check("dirty module context counts as dirty", rc == 1 and out.get("status") == "dirty")
        git(repo, "checkout", "--", CTX)

        rc, out, _ = run(SCRIPT, "start", mod, "--dry-run")
        ok &= check("dry-run: reports the plan, makes nothing",
                    rc == 0 and out.get("status") == "dry-run" and not Path(out["worktree"]).exists())

        rc, out, err = run(SCRIPT, "start", mod, "--function", "fn  one", "--function", "fn two")
        snap = Path(out.get("worktree", "/nonexistent"))
        ok &= check("start: created at HEAD, default folder next to the checkout",
                    rc == 0 and out.get("status") == "created" and out.get("commit") == head
                    and snap == repo.parent / f"proj-mymod-snapshot-{head[:7]}" and snap.is_dir())
        ok &= check("start: worktree is detached at that commit",
                    git(snap, "rev-parse", "HEAD").stdout.strip() == head
                    and git(snap, "symbolic-ref", "-q", "HEAD", ok=False).returncode != 0)
        ok &= check("start: module_path points into the snapshot and holds the committed content",
                    Path(out["module_path"]) == snap / REL
                    and (snap / REL / "mymod.php").read_text(encoding="utf-8") == "<?php\n// v1\n")
        ok &= check("start: personal settings copied (gitignored, absent from the commit)",
                    (snap / "_bmad" / "custom" / "config.user.toml").is_file()
                    and "_bmad/custom/config.user.toml" in out.get("copied", []))
        ok &= check("start: function names normalised and recorded",
                    out.get("functions") == ["fn one", "fn two"])
        ok &= check("start: reports dir is inside the snapshot",
                    out.get("reports_dir") == str(snap / "_bmad-output" / "psm-validate"))
        ok &= check("start: marker lives in the git dir, tree stays clean",
                    git(snap, "status", "--porcelain").stdout.strip() == ""
                    and not list(snap.rglob("psm-snapshot.json")))

        rc, out2, _ = run(SCRIPT, "start", mod)
        ok &= check("second snapshot of the same module -> status exists, exit 1",
                    rc == 1 and out2.get("status") == "exists" and out2.get("existing") == [str(snap)])

        print("[ps-parallel check]")
        rc, chk, _ = run(PARALLEL, "check", mod)
        ok &= check("check: snapshot listed under snapshots with its commit and functions",
                    [s.get("worktree") for s in chk.get("snapshots", [])] == [str(snap)]
                    and chk["snapshots"][0].get("commit") == head
                    and chk["snapshots"][0].get("functions") == ["fn one", "fn two"])
        ok &= check("check: snapshot is not another session (others empty, no overlap, exit 0)",
                    rc == 0 and chk.get("others") == [] and chk.get("overlap") is False
                    and chk.get("active") == [])
        plain = Path(td) / "plain-wt"
        git(repo, "worktree", "add", "-q", "--detach", str(plain), head)
        rc, chk, _ = run(PARALLEL, "check", mod)
        ok &= check("check: a detached worktree WITHOUT the marker is still listed under others",
                    [o.get("worktree") for o in chk.get("others", [])] == [str(plain)]
                    and len(chk.get("snapshots", [])) == 1)
        git(repo, "worktree", "remove", "--force", str(plain))

        print("[status]")
        rc, st, _ = run(SCRIPT, "status", mod)
        one = (st.get("snapshots") or [{}])[0]
        ok &= check("status: one snapshot, content_same true, no run, no verdict",
                    rc == 0 and len(st.get("snapshots", [])) == 1 and one.get("content_same") is True
                    and one.get("run") is None and one.get("verdict") is None
                    and one.get("commit") == head)
        (mod / "mymod.php").write_text("<?php\n// next function\n", encoding="utf-8")
        _, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status: uncommitted edit in this checkout -> content_same false",
                    st["snapshots"][0].get("content_same") is False)
        git(repo, "checkout", "--", REL)
        (mod / "new.php").write_text("<?php\n", encoding="utf-8")
        _, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status: new untracked file in the module -> content_same false",
                    st["snapshots"][0].get("content_same") is False)
        (mod / "new.php").unlink()
        (mod / ".memlog.md").write_text("- a line written after the checkpoint\n", encoding="utf-8")
        (mod / ".psm-develop-plan.md").write_text("# next plan\n", encoding="utf-8")
        ctx = repo / "_bmad" / "psm" / "memory" / "projects" / "mymod.md"
        ctx.parent.mkdir(parents=True, exist_ok=True)
        ctx.write_text("note\n", encoding="utf-8")
        _, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status: memlog, plan artifacts and module context are bookkeeping -> still true",
                    st["snapshots"][0].get("content_same") is True)
        for f in (mod / ".memlog.md", mod / ".psm-develop-plan.md", ctx):
            git(repo, "checkout", "--", str(f), ok=None)
            if git(repo, "ls-files", "--error-unmatch", str(f), ok=None).returncode != 0:
                f.unlink(missing_ok=True)
        git(repo, "commit", "-q", "--allow-empty", "-m", "unrelated")
        _, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status: a commit that leaves the module alone keeps content_same true",
                    st["snapshots"][0].get("content_same") is True)

        reports = snap / "_bmad-output" / "psm-validate"
        reports.mkdir(parents=True)
        (reports / "mymod-20261224-100000.json").write_text(json.dumps({"pass": False, "ready": False}))
        (reports / "mymod-20261224-110000.json").write_text(json.dumps({"pass": True, "ready": False}))
        (reports / "mymod-e2e.json").write_text("{}")          # not a verdict
        (reports / "mymod-snapshot-run.json").write_text(json.dumps({"status": "running", "pid": os.getpid()}))
        _, st, _ = run(SCRIPT, "status", mod)
        one = st["snapshots"][0]
        ok &= check("status: newest verdict file picked, layer files ignored",
                    one.get("verdict", {}).get("path", "").endswith("mymod-20261224-110000.json")
                    and one["verdict"].get("pass") is True and one["verdict"].get("ready") is False)
        ok &= check("status: driver state reported alive while its pid runs",
                    one.get("run", {}).get("alive") is True and one["run"].get("status") == "running")

        print("[drop]")
        rc, dr, _ = run(SCRIPT, "drop", mod)
        ok &= check("drop: refused while the driver is alive, snapshot stays",
                    rc == 1 and dr.get("status") == "blocked" and dr["blocked"][0].get("status") == "running"
                    and snap.is_dir())
        (reports / "mymod-snapshot-run.json").write_text(json.dumps({"status": "done", "pid": os.getpid()}))
        _, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status: a finished driver is not alive", st["snapshots"][0]["run"].get("alive") is False)
        rc, dr, err = run(SCRIPT, "drop", mod, "--worktree", td)
        ok &= check("drop: --worktree that is not a snapshot -> exit 2", rc == 2 and "not a snapshot" in err)
        rc, dr, _ = run(SCRIPT, "drop", mod, "--keep-verdict")
        kept = repo / "_bmad-output" / "psm-validate" / f"snapshot-mymod-{head[:7]}.verdict.json"
        ok &= check("drop --keep-verdict: newest verdict copied into this checkout, snapshot removed",
                    rc == 0 and dr.get("status") == "dropped" and dr.get("dropped") == [str(snap)]
                    and kept.is_file() and json.loads(kept.read_text()).get("pass") is True
                    and not snap.exists())
        ok &= check("drop: git no longer lists the worktree",
                    str(snap) not in git(repo, "worktree", "list").stdout)
        rc, st, _ = run(SCRIPT, "status", mod)
        ok &= check("status after drop: no snapshots", rc == 0 and st.get("snapshots") == [])

        print("[drop never touches unmarked worktrees; dirty needs --force]")
        git(repo, "worktree", "add", "-q", "--detach", str(plain), "HEAD")
        rc, dr, _ = run(SCRIPT, "drop", mod)
        ok &= check("drop: a worktree without the marker is left alone",
                    rc == 0 and dr.get("dropped") == [] and plain.is_dir())
        git(repo, "worktree", "remove", "--force", str(plain))
        rc, out, _ = run(SCRIPT, "start", mod)
        snap2 = Path(out["worktree"])
        (snap2 / REL / "mymod.php").write_text("<?php\n// someone edited the snapshot\n", encoding="utf-8")
        rc, dr, _ = run(SCRIPT, "drop", mod)
        ok &= check("drop: snapshot with changes -> blocked as dirty, kept",
                    rc == 1 and dr["blocked"][0].get("status") == "dirty" and snap2.is_dir())
        rc, dr, _ = run(SCRIPT, "drop", mod, "--force")
        ok &= check("drop --force: removed", rc == 0 and not snap2.exists())

        print("[shared reports dir]")
        # The stub resolver reads the override from a committed file, as a team config would be.
        outside = Path(td) / "shared-reports"
        (repo / ".gitignore").write_text("*.user.toml\n_bmad-output/\n", encoding="utf-8")
        (repo / "reports-dir.txt").write_text(str(outside), encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "shared reports dir")
        rc, out, _ = run(SCRIPT, "start", mod)
        ok &= check("start: reports dir outside the snapshot -> shared_reports_dir, exit 1",
                    rc == 1 and out.get("status") == "shared_reports_dir")
        ok &= check("start: the refused worktree is removed again",
                    not Path(out["worktree"]).exists()
                    and "snapshot" not in git(repo, "worktree", "list").stdout)

        print("[psm install not committed]")
        git(repo, "rm", "-q", "--cached", "_bmad/config.toml")
        git(repo, "commit", "-q", "-m", "config no longer tracked")
        (repo / "reports-dir.txt").unlink()
        git(repo, "commit", "-q", "-am", "reports dir back inside")
        rc, out, _ = run(SCRIPT, "start", mod)
        ok &= check("start: _bmad/config.toml untracked -> install_not_in_snapshot, worktree removed",
                    rc == 1 and out.get("status") == "install_not_in_snapshot"
                    and not Path(out["worktree"]).exists())

        print("[outside git]")
        loose = Path(td) / "loose" / "mymod"
        loose.mkdir(parents=True)
        rc, out, err = run(SCRIPT, "start", loose)
        ok &= check("start outside git -> exit 2", rc == 2 and "error:" in err)
        rc, out, _ = run(SCRIPT, "status", loose)
        ok &= check("status outside git -> git false, exit 0", rc == 0 and out.get("git") is False)

    print("\nALL PASS" if ok else "\nFAILURES")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
