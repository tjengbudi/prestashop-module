#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit tests of ps-release-zip.py: what goes into the ZIP, what stops it, and when it is a release.

Real git repositories, no Docker: the install test gets a stand-in for ps-run-layer.py.
Run: uv run scripts/tests/test-ps-release-zip.py
"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("prz", HERE.parent / "ps-release-zip.py")
assert spec and spec.loader
rz = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rz)
MAIN = "<?php\nclass MyMod extends Module { function __construct() { $this->version = '%s'; } }\n"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def git(root, *args):
    env = {**os.environ, "GIT_AUTHOR_DATE": "2026-12-01T10:00:00Z", "GIT_COMMITTER_DATE": "2026-12-01T10:00:00Z"}
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True, env=env)


class Project:
    """A repository with modules/mymod, like the ones psm works in."""

    def __init__(self, td, name, files=None, version="1.2.0", module="mymod"):
        self.root = Path(td) / name
        self.mod = self.root / "modules" / module
        self.out, self.reports = self.root / "out", self.root / "reports"
        self.mod.mkdir(parents=True)
        self.reports.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        self.write({f"{module}.php": MAIN % version, "logo.png": "png", "index.php": "<?php\n",
                    "config.xml": f"<module><version><![CDATA[{version}]]></version></module>",
                    "src/Foo.php": "<?php\n", **(files or {})})
        self.commit()

    def write(self, files):
        for rel, text in files.items():
            path = self.mod / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def commit(self):
        git(self.root, "add", "-A", "modules", *([".gitattributes"] if (self.root / ".gitattributes").is_file() else []))
        git(self.root, "commit", "-q", "--allow-empty", "-m", "c")

    def verdict(self, **over):
        pl = rz._load("ps-plan-layers.py", "pl_test")
        data = {"source_fingerprint": pl.e2e_fingerprint(self.mod, self.reports, []),
                "layers_fingerprint": pl.source_fingerprint(self.mod, self.reports, scope="layers"),
                "ready": True, "release_grade": True, **over}
        (self.reports / f"{self.mod.name}-20261230-100000.json").write_text(json.dumps(data))

    def build(self, *args, cells=None, status="ran", raw=None, history=None):
        """Run the script; `cells` = {version: state} the stand-in reports."""
        cfg = self.reports / "cfg.json"
        cfg.write_text(json.dumps({"psm_target_versions": "8.1,9.1", "psm_e2e_browsers": "chromium,firefox"}))
        self.calls = []

        def runner(cmd, **kw):
            module = Path(cmd[cmd.index("--module") + 1])
            self.calls.append({"cmd": cmd, "files": sorted(p.relative_to(module).as_posix()
                                                            for p in module.rglob("*") if p.is_file())})
            result = {"e2e_status": status, "reason": None,
                      "cells": {f"{v}:chromium": {"state": s, "reason": None, "history": history}
                                for v, s in ({"8.1": "pass", "9.1": "pass"} if cells is None else cells).items()}}
            return subprocess.CompletedProcess(cmd, 0, raw if raw is not None else json.dumps(result) + "\n", "")
        real, out, err = rz.release, io.StringIO(), io.StringIO()
        rz.release = lambda *a, **kw: real(*a, **kw, runner=runner)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                rc = rz.main([str(self.mod), "--out-dir", str(self.out), "--reports-dir", str(self.reports),
                              "--config", str(cfg), *args])
        finally:
            rz.release = real
        return rc, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


def codes(out, key="errors"):
    return [e["code"] for e in out[key]]


def names(path):
    with zipfile.ZipFile(path) as z:
        return z.namelist()


def test_content(td):
    ok = True
    print("\n[content]")
    p = Project(td, "content", {
        "tests/e2e/a.json": "{}", ".psm-roadmap.md": "x", ".memlog.md": "x", "phpstan.neon": "x", "config_id.xml": "x",
        "docs-internal/notes.md": "x", "todo.txt": "x", "cache/.gitignore": "*\n!.gitignore\n", "views/js/tests.js": "x",
        "vendor/lib/tests/Kept.php": "<?php\n", "vendor/autoload.php": "<?php\n", ".zipignore": "todo.txt\n"})
    (p.root / ".gitattributes").write_text("docs-internal export-ignore\ntests export-ignore\n.memlog.md export-ignore\n")
    (p.root / ".gitattributes").write_text((p.root / ".gitattributes").read_text().replace("tests export", "/modules/mymod/tests export"))
    p.commit()
    p.verdict()
    rc, out, err = p.build()
    entries = names(out["zip"]) if out.get("zip") else []
    ok &= check("ready: checks, test on every version and a fresh release verdict",
                rc == 0 and out["status"] == "ready" and out["zip"].endswith("/mymod-1.2.0.zip") and out["not_ready"] == [])
    ok &= check("one folder named like the module, main file inside",
                {e.split("/")[0] for e in entries} == {"mymod"} and "mymod/mymod.php" in entries)
    ok &= check("export-ignore, .zipignore and the fixed list are left out",
                not [e for e in entries if any(x in e for x in ("docs-internal", "todo.txt", "e2e", ".psm-", ".memlog",
                                                                "phpstan", "config_id", ".zipignore", ".gitignore"))])
    ok &= check("a library keeps its own tests folder, a file called tests.js stays, an empty needed folder stays",
                {"mymod/vendor/lib/tests/Kept.php", "mymod/views/js/tests.js", "mymod/cache/"} <= set(entries))
    ok &= check("warning: what a plain git archive would still ship; what .gitattributes covers is not repeated",
                codes(out, "warnings") == ["git_archive"] and ".psm-roadmap.md" in out["warnings"][0]["paths"]
                and not {".memlog.md", "docs-internal/"} & set(out["warnings"][0]["paths"]))
    sha = Path(out["zip"] + ".sha256").read_text()
    ok &= check(".sha256 in the form sha256sum -c reads", sha == f"{out['sha256']}  mymod-1.2.0.zip\n")
    ok &= check("the test installs the unpacked ZIP, once per target version",
                "tests/e2e/a.json" not in p.calls[0]["files"] and "mymod.php" in p.calls[0]["files"]
                and p.calls[0]["cmd"][p.calls[0]["cmd"].index("--cells") + 1] == "8.1:chromium,9.1:chromium")
    first = Path(out["zip"]).read_bytes()
    git(p.root, "commit", "-q", "--allow-empty", "-m", "something else")
    rc, out, _ = p.build()
    ok &= check("same module content -> same bytes, and building again is fine", rc == 0 and Path(out["zip"]).read_bytes() == first)
    p = Project(td, "root")
    rel = subprocess.run(["git", "-C", str(p.mod), "init", "-q", "-b", "main"], capture_output=True)
    git(p.mod, "add", "-A")
    git(p.mod, "commit", "-q", "-m", "c")
    rc, out, _ = p.build("--no-test")
    ok &= check("module in the root of its own repository",
                rel.returncode == 0 and out["status"] == "draft" and "mymod/src/Foo.php" in names(out["zip"]))
    return ok


def test_blocked(td):
    ok = True
    print("\n[blocked]")
    p = Project(td, "uncommitted")
    p.write({"vendor/autoload.php": "<?php\n", "vendor/a.php": "<?php\n", "src/New.php": "<?php\n", ".psm-x.md": "x"})
    rc, out, _ = p.build()
    ok &= check("files that were never committed: blocked, folder on one line, no ZIP, no test",
                rc == 1 and out["status"] == "blocked" and codes(out) == ["not_committed"]
                and out["errors"][0]["paths"] == ["src/New.php", "vendor/ (2 files)"] and out["zip"] is None
                and not p.out.exists() and p.calls == [])
    p = Project(td, "changed")
    p.write({"src/Foo.php": "<?php // edit\n"})
    (p.mod / "index.php").unlink()
    _, out, _ = p.build()
    ok &= check("changed and deleted files count as not committed", out["errors"][0]["paths"] == ["index.php", "src/Foo.php"])
    p = Project(td, "ignored", {".gitignore": "vendor/\n"})
    p.write({"vendor/autoload.php": "<?php\n"})
    ok &= check("a folder git ignores is still missing from the release", codes(p.build()[1]) == ["not_committed"])

    for name, files, version, expect in (
            ("xml", {"config.xml": "<module><version>1.1.0</version></module>"}, "1.2.0", ["version_mismatch"]),
            ("upgrade", {"upgrade/upgrade-1.3.0.php": "<?php\n", "upgrade/upgrade-1.2.0.php": "<?php\n"}, "1.2.0", ["version_mismatch"]),
            ("ten", {"upgrade/upgrade-1.9.0.php": "<?php\n"}, "1.10.0", []),
            ("env", {".env": "A=b"}, "1.2.0", ["secret"]),
            ("key", {"keys/shop.pem": "-----BEGIN PRIVATE KEY-----", "cacert.pem": "-----BEGIN CERTIFICATE-----"}, "1.2.0", ["secret"]),
            ("phpunit", {"vendor/phpunit/phpunit/x.php": "<?php\n"}, "1.2.0", ["dev_dependency"])):
        out = Project(td, f"c-{name}", files, version).build("--no-test")[1]
        ok &= check(f"{name}: {expect or 'fine'}", codes(out) == expect)
    ok &= check("only the private key is named, not the public certificates",
                Project(td, "keys", {"a.pem": "PRIVATE KEY", "b.pem": "CERTIFICATE"}).build("--no-test")[1]["errors"][0]["paths"] == ["a.pem"])

    p = Project(td, "nomain")
    (p.mod / "mymod.php").rename(p.mod / "other.php")
    p.commit()
    ok &= check("no main file", "main_file" in codes(p.build()[1]))
    p = Project(td, "const", {"mymod.php": "<?php class MyMod extends Module { function __construct() { $this->version = self::V; } }"})
    ok &= check("version is not a literal", codes(p.build()[1]) == ["version"])
    ok &= check("module name with capitals", "module_name" in codes(Project(td, "caps", module="MyMod").build("--no-test")[1]))
    p = Project(td, "link")
    (p.mod / "link.php").symlink_to("index.php")
    p.commit()
    ok &= check("symbolic link", "symlink" in codes(p.build()[1]))
    return ok


def test_version_reuse(td):
    ok = True
    print("\n[version reuse]")
    p = Project(td, "tag", {"tests/e2e/a.json": "{}"})
    git(p.root, "tag", "v1.2.0")
    ok &= check("tag on the same content is fine", codes(p.build("--no-test")[1]) == [])
    p.write({"tests/e2e/a.json": "{ }"})
    p.commit()
    ok &= check("only a test changed since the tag: fine", codes(p.build("--no-test")[1]) == [])
    p.write({"src/Foo.php": "<?php // later\n"})
    p.commit()
    out = p.build("--no-test")[1]
    ok &= check("shipped file changed since the tag: raise the version",
                codes(out) == ["version_reused"] and out["errors"][0]["paths"] == ["src/Foo.php"])
    p = Project(td, "built")
    p.verdict()
    first = p.build()[1]
    p.write({"src/Foo.php": "<?php // later\n"})
    p.commit()
    p.verdict()
    out = p.build()[1]
    ok &= check("a finished release is never replaced by other content",
                first["status"] == "ready" and codes(out) == ["version_reused"]
                and rz.hashlib.sha256(Path(first["zip"]).read_bytes()).hexdigest() == first["sha256"])
    return ok


def test_proof(td):
    ok = True
    print("\n[proof]")
    p = Project(td, "proof")
    rc, out, _ = p.build()
    ok &= check("no verdict: draft with the reason",
                rc == 1 and out["status"] == "draft" and out["zip"].endswith("-draft.zip") and "no psm-validate verdict" in out["not_ready"][0])
    p.verdict(release_grade=None)
    ok &= check("verdict of daily mode: draft", "daily mode" in p.build()[1]["not_ready"][0])
    p.verdict(ready=False)
    ok &= check("verdict not ready: draft", "not ready" in p.build()[1]["not_ready"][0])
    p.verdict(source_fingerprint="old")
    ok &= check("stale verdict: draft", "changed after" in p.build()[1]["not_ready"][0])
    p.verdict()
    rc, out, _ = p.build("--no-test")
    ok &= check("without the test it stays a draft", rc == 1 and out["not_ready"] == ["installation from the ZIP was not tested (--no-test)"])
    rc, out, _ = p.build(cells={"8.1": "pass", "9.1": "fail"})
    ok &= check("installation fails on one version: no new ZIP", rc == 1 and out["status"] == "test_failed" and out["zip"] is None
                and not (p.out / "mymod-1.2.0.zip").exists())
    rc, out, _ = p.build(cells={"8.1": "pass", "9.1": "inconclusive"})
    ok &= check("not proven on one version: draft naming it", out["status"] == "draft" and "9.1" in out["not_ready"][0] and "8.1" not in out["not_ready"][0])
    record = p.reports / "record.jsonl"
    record.write_text(json.dumps({"state": "inconclusive", "reason": "install", "install": {"ok": False}}) + "\n")
    out = p.build(cells={"8.1": "pass", "9.1": "inconclusive"}, history=str(record))[1]
    ok &= check("PrestaShop refuses the installation: a failure, not an open question",
                out["status"] == "test_failed" and "leaves out" in out["test"]["cells"]["9.1"]["reason"])
    record.write_text(json.dumps({"state": "fail", "findings": [{"scenario": "psm-universal-smoke", "detail": "HTTP 500"}]}) + "\n")
    out = p.build(cells={"8.1": "pass", "9.1": "fail"}, history=str(record))[1]
    ok &= check("a broken page is reported with its finding", "HTTP 500" in out["test"]["cells"]["9.1"]["reason"])
    rc, out, _ = p.build(cells={}, status="skipped")
    ok &= check("no Docker: draft, never a release", out["status"] == "draft" and "not proven" in out["not_ready"][0])
    ok &= check("runner without a result: draft", p.build(raw="")[1]["status"] == "draft")
    rc, out, _ = p.build()
    ok &= check("everything proven: the draft is replaced by the release",
                rc == 0 and sorted(f.name for f in p.out.iterdir() if f.is_file()) == ["mymod-1.2.0.zip", "mymod-1.2.0.zip.sha256"])
    return ok


def test_input(td):
    ok = True
    print("\n[input]")
    p = Project(td, "input")
    plain = Path(td) / "plain" / "mymod"
    plain.mkdir(parents=True)
    args = ["--out-dir", str(p.out), "--reports-dir", str(p.reports)]
    for name, argv, expect in (("no such folder", [str(p.mod / "nope"), *args], "not found"),
                               ("not in git", [str(plain), *args], "not in a git repository"),
                               ("missing config", [str(p.mod), *args, "--config", "/nope.json"], "--config not found"),
                               ("output inside the module", [str(p.mod), "--out-dir", str(p.mod / "dist"), "--reports-dir", str(p.reports)], "inside the module")):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = rz.main(argv)
        ok &= check(f"{name} -> exit 2", rc == 2 and expect in err.getvalue())
    return ok


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        for test in (test_content, test_blocked, test_version_reuse, test_proof, test_input):
            ok &= test(td)
    print("\nALL TESTS PASS" if ok else "\nSOME TESTS FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
