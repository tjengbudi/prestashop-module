#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Build the release ZIP of a module, check what is in it, and install it from that ZIP in a clean shop.

Why: psm-validate judges the module folder, a shop gets the ZIP. The two differ in ways no layer can
see: a file that was never committed passes every test and is missing from the release, working notes
travel along (carousel had to take them out by hand), config.xml or a tag still names another version.

  ps-release-zip.py <module-path> --out-dir <dir> --reports-dir <dir> --config <cfg> [--no-test]

1. BUILD. The committed state (git HEAD) of the module folder, as `git archive` sees it, so
   `export-ignore` in .gitattributes counts exactly as in a CI job that uses git archive. On top of
   that: `.zipignore` of the module, and a fixed list of things that never belong in a shop (tests,
   _dev, node_modules, .psm-*, .memlog.md, editor, CI and tool files, config_<iso>.xml; DROP below).
   One folder, named like the module. Same commit -> same bytes (sorted, dated with the last commit).
2. CHECK. `errors` stop the build, nothing is written:
     not_committed   a file of the folder (which psm-validate judged) is not in HEAD or differs from it
     main_file, module_name, version      no <name>/<name>.php, not lower case, version not readable
     version_mismatch   config.xml, or an upgrade script, names another / a higher version
     version_reused  this version was already tagged, or already built, with other content
     secret, dev_dependency, symlink      a private key or .env; phpunit and friends in vendor/
   `warnings`: git_archive (a ZIP made by git archive alone would still contain files this one leaves
   out: add them to .gitattributes), logo (no logo.png).
3. TEST. The ZIP is unpacked and that copy is installed in a clean shop of every target version
   (ps-run-layer.py, Layer 4 without the module's specs: install, registered, home page, module
   manager). The behaviour needs no second run: step 2 proved that the ZIP holds the judged files.

NAME. <name>-<version>.zip plus .sha256 only when everything is proven (`status: ready`): checks,
test on every version, and a fresh psm-validate verdict with `release_grade`. Otherwise
<name>-<version>-draft.zip (`status: draft`), with the reasons in `not_ready`.

OUTPUT one JSON object: status (ready | draft | blocked | test_failed), module, version, commit, zip,
sha256, files, bytes, largest, errors, warnings [{code, message, paths}], not_ready [str], verdict,
test {cells, reports_dir}.
EXIT 0 ready; 1 anything else; 2 wrong input.
"""
import argparse
import fnmatch
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent

# Never useful in a shop, whatever the project declares. Matched against every part of the path.
KEEPERS = (".gitignore", ".gitkeep")  # often the only file of a folder the module needs: the folder stays
DROP_EVERYWHERE = (".git", *KEEPERS, ".gitattributes", ".gitmodules", ".DS_Store", "Thumbs.db", "__MACOSX",
                   "*.swp")
# Same, but not inside vendor/: Composer's class map may name such a file of a library.
DROP = (".github", ".forgejo", ".gitea", ".gitlab*", ".travis.yml", ".idea", ".vscode", ".editorconfig",
        ".php-cs-fixer*", ".php_cs*", "phpstan*", "phpunit*", "scoper.inc.php", "Makefile",
        "docker-compose*", "node_modules", "tests", "_dev", ".psm-*", ".memlog.md", ".zipignore",
        "*.zip", "*.log", "config_[a-z][a-z].xml")
DEV_PACKAGES = ("phpunit/", "phpstan/", "friendsofphp/", "squizlabs/", "vimeo/psalm/", "mockery/",
                "prestashop/php-dev-tools/", "symfony/phpunit-bridge/")
SECRET_NAMES = (".env", ".env.*", "auth.json", "id_rsa*", "id_ed25519*", "*.p12", "*.pfx")
KEY_FILES = ("*.pem", "*.key")
NAME_RE = re.compile(r"^[a-z0-9_]+$")
VERSION_RE = re.compile(r"\$this->version\s*=\s*['\"]([^'\"]+)['\"]")
XML_VERSION_RE = re.compile(r"<version>\s*(?:<!\[CDATA\[)?\s*([^\]<\s]+)")
UPGRADE_RE = re.compile(r"^upgrade/(?:upgrade|install)-([0-9][0-9.]*)\.php$", re.IGNORECASE)
SHOWN_PATHS = 15


class InputError(Exception):
    """Wrong input: exit 2."""


def _load(file, name):
    spec = importlib.util.spec_from_file_location(name, _HERE / file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(root, *args, text=True, ok=(0,)):
    cp = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=text)
    if cp.returncode not in ok:
        err = cp.stderr if text else cp.stderr.decode(errors="replace")
        raise InputError(f"git {args[0]}: {err.strip()[:300]}")
    return cp


def matches(parts, patterns):
    return any(fnmatch.fnmatchcase(part, pat) for part in parts for pat in patterns)


def dropped_by_default(rel):
    parts = rel.split("/")
    own = parts[:parts.index("vendor")] if "vendor" in parts[:-1] else parts
    return matches(parts, DROP_EVERYWHERE) or matches(own, DROP)


def version_key(text):
    return tuple(int(n) for n in re.findall(r"\d+", text))


def problem(code, message, paths=()):
    paths = sorted(paths)
    out = {"code": code, "message": message, "paths": paths[:SHOWN_PATHS]}
    if len(paths) > SHOWN_PATHS:
        out["more"] = len(paths) - SHOWN_PATHS
    return out


def grouped(paths):
    """`vendor/a/b.php`, `vendor/c.php`, `x.php` -> `vendor/ (2 files)`, `x.php`: a missing folder is one line."""
    tops = {}
    for p in paths:
        tops.setdefault(p.split("/")[0] + "/" if "/" in p else p, []).append(p)
    return [top if not top.endswith("/") else (files[0] if len(files) == 1 else f"{top} ({len(files)} files)")
            for top, files in tops.items()]


# ---------------------------------------------------------------------------
# Content
# ---------------------------------------------------------------------------
class Source:
    """The committed module: `shipped` {path: (bytes, executable)}, and what was left out and why."""

    def __init__(self, module_dir):
        self.dir = Path(module_dir)
        top = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if top.returncode != 0:
            raise InputError(f"{module_dir} is not in a git repository: a release is built from a commit")
        self.root = Path(top.stdout.strip())
        self.rel = self.dir.resolve().relative_to(self.root.resolve()).as_posix()
        self.commit = git(self.root, "rev-parse", "HEAD").stdout.strip()
        spec = "." if self.rel == "." else self.rel
        prefix = "" if self.rel == "." else self.rel + "/"
        listed = git(self.root, "ls-tree", "-r", "-z", "--name-only", "--full-tree", "HEAD", *([] if spec == "." else [spec]))
        self.tracked = {p[len(prefix):] for p in listed.stdout.split("\0") if p}
        if not self.tracked:
            raise InputError(f"{self.rel} has no committed files")
        self.time = int(git(self.root, "log", "-1", "--format=%ct", "HEAD", "--", spec).stdout.strip())

        scan = _load("ps-static-scan.py", "ps_static_scan")
        zipignore = scan.read_zipignore(self.dir)
        self.dev = lambda rel: dropped_by_default(rel) or scan.is_dev_path(self.dir / rel, self.dir, zipignore)
        self.shipped, self.left_out, self.links, self.folders = {}, [], [], set()
        tar = git(self.root, "archive", "--format=tar", "HEAD", "--", spec, text=False).stdout
        with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
            for member in archive:
                rel = member.name[len(prefix):]
                if member.isdir() or not member.name.startswith(prefix):
                    continue
                if self.dev(rel):
                    self.left_out.append(rel)
                    folder, _, file = rel.rpartition("/")
                    if file in KEEPERS and folder and not self.dev(folder):
                        self.folders.add(folder)
                elif member.isfile() and (content := archive.extractfile(member)):
                    self.shipped[rel] = (content.read(), bool(member.mode & 0o100))
                else:
                    self.links.append(rel)

    def text(self, rel):
        return self.shipped[rel][0].decode("utf-8", "replace") if rel in self.shipped else ""

    def uses_export_ignore(self):
        return any(p.is_file() and "export-ignore" in p.read_text(encoding="utf-8", errors="replace")
                   for p in (self.root / ".gitattributes", self.dir / ".gitattributes"))


def folder_differences(src):
    """(files of the folder that are not committed, files whose content differs from HEAD)."""
    missing, differs, seen = [], [], set()
    for path in sorted(src.dir.rglob("*")):
        rel = path.relative_to(src.dir).as_posix()
        if path.is_dir() and not path.is_symlink() or src.dev(rel):
            continue
        seen.add(rel)
        if rel in src.shipped:
            if path.read_bytes() != src.shipped[rel][0]:
                differs.append(rel)
        elif rel not in src.tracked:
            missing.append(rel)
    return missing, differs + [rel for rel in src.shipped if rel not in seen]


def changed_since_tag(src, tag):
    names = git(src.root, "diff", "--name-only", "--no-renames", "-z", f"refs/tags/{tag}", "HEAD", "--", src.rel).stdout.split("\0")
    prefix = "" if src.rel == "." else src.rel + "/"
    rels = [n[len(prefix):] for n in names if n]
    # A file that is gone from HEAD was shipped back then, unless it is a dev file.
    return [r for r in rels if r in src.shipped or (r not in src.tracked and not src.dev(r))]


def check_content(src, name):
    """(version or None, errors, warnings)."""
    errors, warnings = [], []
    if not NAME_RE.match(name):
        errors.append(problem("module_name", f"'{name}': PrestaShop module names are lower case letters, digits and _"))
    main = f"{name}.php"
    if main not in src.shipped:
        errors.append(problem("main_file", f"{main} is not in the ZIP; PrestaShop finds the module by {name}/{main}"))
    found = VERSION_RE.search(src.text(main))
    version = found.group(1) if found else None
    if main in src.shipped and (version is None or not re.fullmatch(r"[0-9A-Za-z.\-]+", version)):
        errors.append(problem("version", f"no literal $this->version = '…' in {main}"))
        version = None

    missing, differs = folder_differences(src)
    if missing:
        errors.append(problem("not_committed", "these files are in the folder that was validated, but not in git, so the "
                              "release would lack them: commit them, delete them, or name them in .gitattributes "
                              "(export-ignore) or .zipignore if a shop does not need them", grouped(missing)))
    if differs:
        errors.append(problem("not_committed", "these files differ from the last commit: commit or revert them", differs))
    if src.links:
        errors.append(problem("symlink", "a ZIP installed by PrestaShop cannot carry symbolic links", src.links))

    if version:
        xml = XML_VERSION_RE.search(src.text("config.xml"))
        if xml and xml.group(1) != version:
            errors.append(problem("version_mismatch", f"config.xml says {xml.group(1)}, {main} says {version}", ["config.xml"]))
        higher = [r for r in src.shipped for m in [UPGRADE_RE.match(r)] if m and version_key(m.group(1)) > version_key(version)]
        if higher:
            errors.append(problem("version_mismatch", f"upgrade scripts above version {version} would never run", higher))
        for tag in (f"v{version}", version, f"{name}-v{version}", f"{name}-{version}"):
            if git(src.root, "tag", "-l", tag).stdout.strip():
                changed = changed_since_tag(src, tag)
                if changed:
                    errors.append(problem("version_reused", f"tag {tag} already names other content: raise the version, "
                                          "or shops that have it will never see this one", changed))
    secrets = [r for r, (data, _) in src.shipped.items()
               if matches([r.split("/")[-1]], SECRET_NAMES)
               or (matches([r.split("/")[-1]], KEY_FILES) and b"PRIVATE KEY" in data)]
    if secrets:
        errors.append(problem("secret", "looks like a secret; remove it from git and renew it", secrets))
    dev_packages = sorted({f"vendor/{p}" for r in src.shipped for p in DEV_PACKAGES if r.startswith(f"vendor/{p}")})
    if dev_packages:
        errors.append(problem("dev_dependency", "development packages in vendor/ are a known way into shops: "
                              "composer install --no-dev", dev_packages))

    if src.left_out and src.uses_export_ignore():
        warnings.append(problem("git_archive", "left out here, but a ZIP made with git archive (a CI job) still contains "
                                "them: add them to .gitattributes with export-ignore", grouped(src.left_out)))
    if "logo.png" not in src.shipped:
        warnings.append(problem("logo", "no logo.png: the back office shows a placeholder"))
    return version, errors, warnings


def zip_bytes(src, name):
    """The ZIP as bytes. Depends on the commit only: sorted, one date, no machine details."""
    date = max(time.gmtime(src.time)[:6], (1980, 1, 1, 0, 0, 0))
    folders = {name + "/"}
    for folder in {r.rpartition("/")[0] for r in src.shipped} | src.folders:
        parts = folder.split("/") if folder else []
        folders.update(f"{name}/{'/'.join(parts[:i + 1])}/" for i in range(len(parts)))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for entry in sorted([*folders, *(f"{name}/{r}" for r in src.shipped)]):
            info = zipfile.ZipInfo(entry, date)
            info.create_system = 3
            if entry.endswith("/"):
                info.external_attr = (0o40755 << 16) | 0x10
                z.writestr(info, b"")
                continue
            data, executable = src.shipped[entry[len(name) + 1:]]
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Proof
# ---------------------------------------------------------------------------
def verdict_of(module_dir, reports_dir, config):
    """(verdict info or None, reasons why it does not carry a release)."""
    fresh = _load("ps-verdict-fresh.py", "ps_verdict_fresh")
    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    path = fresh.latest_verdict(reports_dir, Path(module_dir).name)
    if path is None:
        return None, ["no psm-validate verdict for this module"]
    try:
        info = fresh.check(pl, module_dir, reports_dir, path, config)
        info["release_grade"] = json.loads(Path(path).read_text(encoding="utf-8")).get("release_grade")
    except pl.PlanInputError as e:
        raise InputError(str(e)) from None
    except (OSError, ValueError) as e:
        return None, [f"the newest verdict is not usable: {e}"]
    reasons = []
    if not info["fresh"]:
        reasons.append("the module changed after the newest verdict: validate again")
    elif not info["ready"]:
        reasons.append("the newest verdict is not ready")
    elif info["release_grade"] is not True:
        reasons.append("the newest verdict is from daily mode: run psm-validate in release mode")
    return info, reasons


NOT_INSTALLED = ("PrestaShop did not install it. When psm-validate is green for the same commit, the module needs a "
                 "file that a release leaves out (tests/, _dev/, export-ignore, .zipignore)")


def newest_record(history):
    try:
        rec = json.loads(Path(history).read_text(encoding="utf-8").splitlines()[-1])
    except (OSError, ValueError, IndexError, TypeError):
        return {}
    return rec if isinstance(rec, dict) else {}


def failure_text(rec):
    """Short reason from the record of a cell."""
    said = [str(e) for e in rec.get("errors") or []]
    said += [" ".join(str(f.get(k)) for k in ("scenario", "action", "detail", "message") if f.get(k))
             for f in [*(rec.get("findings") or []), *(rec.get("inconclusive") or [])] if isinstance(f, dict)]
    said += [str(n) for n in rec.get("browser_notes") or []]
    return "; ".join(said)[:600]


def install_test(data, name, config, reports_dir, runner=subprocess.run):
    """Unpack the ZIP and install that copy in every target version. {"cells", "reports_dir", "error"}."""
    fl = _load("ps-flashlight-run.py", "ps_flashlight_run")
    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    try:
        versions, browsers = fl.configured_cells(config)
    except fl.CellConfigError as e:
        raise InputError(str(e)) from None
    browser = "chromium" if "chromium" in browsers else browsers[0]
    reports_dir = Path(reports_dir)
    shutil.rmtree(reports_dir, ignore_errors=True)
    reports_dir.mkdir(parents=True)
    out = {"cells": {}, "reports_dir": str(reports_dir), "error": None}
    with tempfile.TemporaryDirectory(prefix="psm-release-") as td:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(td)
        cmd = ["uv", "run", str(_HERE / "ps-run-layer.py"), "--layer", "e2e", "--module", str(Path(td) / name),
               "--reports-dir", str(reports_dir), "--session", pl.new_session_token(), "--tier", "0",
               "--cells", ",".join(f"{v}:{browser}" for v in versions), *(["--config", str(config)] if config else [])]
        try:
            cp = runner(cmd, stdout=subprocess.PIPE, text=True)
        except OSError as e:
            out["error"] = f"ps-run-layer.py did not start: {e}"
            return out
    try:
        result = json.loads((cp.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        out["error"] = f"ps-run-layer.py gave no result (exit {cp.returncode}); its messages are on stderr"
        return out
    for v in versions:
        cell = (result.get("cells") or {}).get(f"{v}:{browser}") or {}
        state, rec = cell.get("state") or "not-run", newest_record(cell.get("history"))
        out["cells"][v] = {"state": state}
        if state == "inconclusive" and rec.get("reason") == "install":
            # Layer 4 leaves the judgement on an installation to Layer 2; here it is the question itself.
            out["cells"][v] = {"state": "fail", "reason": NOT_INSTALLED}
        elif state != "pass":
            out["cells"][v]["reason"] = failure_text(rec) or cell.get("reason") or result.get("reason")
    if result.get("e2e_status") != "ran":
        out["error"] = f"not run: {result.get('reason') or result.get('e2e_status')}"
    return out


def write_files(out_dir, file_name, data, digest):
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / file_name
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    path.with_name(path.name + ".sha256").write_text(f"{digest}  {file_name}\n", encoding="utf-8")
    return path


def release(module_dir, out_dir, reports_dir, config, test=True, runner=subprocess.run):
    src = Source(module_dir)
    name = Path(module_dir).name
    version, errors, warnings = check_content(src, name)
    data = zip_bytes(src, name)
    digest = hashlib.sha256(data).hexdigest()
    out = {"status": "blocked", "module": name, "version": version, "commit": src.commit, "zip": None, "sha256": None,
           "files": len(src.shipped), "bytes": len(data),
           "largest": [{"path": r, "bytes": len(d)} for r, (d, _) in
                       sorted(src.shipped.items(), key=lambda kv: -len(kv[1][0]))[:5]],
           "errors": errors, "warnings": warnings, "not_ready": [], "verdict": None, "test": None}
    final = f"{name}-{version}.zip"
    earlier = out_dir / final
    if version and earlier.is_file() and hashlib.sha256(earlier.read_bytes()).hexdigest() != digest:
        errors.append(problem("version_reused", f"{earlier} was already built with other content: raise the version, or "
                              "delete that file if nobody ever got it"))
    if errors:
        return out
    out["verdict"], out["not_ready"] = verdict_of(module_dir, reports_dir, config)
    if test:
        out["test"] = install_test(data, name, config, out_dir / f"{name}-test", runner)
        states = {v: c["state"] for v, c in out["test"]["cells"].items()}
        if "fail" in states.values():
            out["status"] = "test_failed"
            return out
        unproven = [v for v, s in states.items() if s != "pass"]
        if unproven or not states:
            out["not_ready"].append("installation from the ZIP is not proven on " + (", ".join(unproven) or "any version")
                                    + (f" ({out['test']['error']})" if out["test"]["error"] else ""))
    else:
        out["not_ready"].append("installation from the ZIP was not tested (--no-test)")
    ready = not out["not_ready"]
    draft = f"{name}-{version}-draft.zip"
    path = write_files(out_dir, final if ready else draft, data, digest)
    if ready:
        for old in (out_dir / draft, out_dir / (draft + ".sha256")):
            old.unlink(missing_ok=True)
    out.update(status="ready" if ready else "draft", zip=str(path), sha256=digest)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build, check and test the release ZIP of a module.", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--out-dir", required=True, help="where the ZIP goes")
    ap.add_argument("--reports-dir", required=True, help="psm_reports_dir: holds the psm-validate verdicts")
    ap.add_argument("--config", help="JSON of resolve-psm-config.py: target versions, images, companion modules")
    ap.add_argument("--no-test", action="store_true", help="build and check only; the ZIP is then always a draft")
    a = ap.parse_args(argv)
    module_dir = Path(a.module_path).resolve()
    try:
        if not module_dir.is_dir():
            raise InputError(f"module folder not found: {a.module_path}")
        if a.config and not Path(a.config).is_file():
            raise InputError(f"--config not found: {a.config}")
        out_dir = Path(a.out_dir).resolve()
        if out_dir == module_dir or module_dir in out_dir.parents:
            raise InputError("--out-dir lies inside the module: the ZIP would become part of the next one")
        out = release(module_dir, out_dir, Path(a.reports_dir), a.config, test=not a.no_test)
    except (InputError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["status"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
