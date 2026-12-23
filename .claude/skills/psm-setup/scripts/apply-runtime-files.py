#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Provision the runtime files the psm skills expect but never create themselves.

psm-review-loop calls `{project-root}/_bmad/scripts/resolve_customization.py`, and team
overrides live in `{project-root}/_bmad/custom/`. In a project where only psm is installed those files
do not exist — they come from the BMAD installer. Verified on 2026-12-10 across six
psm projects: `WhatsappChat/_bmad/scripts/` was missing entirely, `iqitelementor` had
only memlog.py, and neither had `_bmad/custom/`. This script makes psm self-supporting
and idempotent: run it as often as you like, it only adds or refreshes what psm owns.

What it writes (nothing else):

1. `_bmad/scripts/<name>` — the shared runtime script psm vendors in `scripts/shared/`
   (resolve_customization.py). `memlog.py` lives there too but is never copied: the psm
   skills call it in place, because BMad v7's `bmad setup` deletes any file in
   `_bmad/scripts/` it does not own and reports it as stale until it does. A copy psm owns is refreshed when psm's copy
   is newer content-wise; a foreign file (no managed marker) is left alone unless
   --force, so a BMAD-installed copy is never downgraded.
2. `_bmad/custom/` plus `_bmad/custom/.gitignore` (`*.user.toml`) — the home of team
   and personal `customize.toml` overrides that psm-agent-expert and psm-review-loop
   document.
3. `_bmad/custom/config.toml` — one marked block registering the module and its agent
   so BMAD's central config (`resolve_config.py`) and its help/roster system see them.
   `custom/config.toml` is the human-authored layer: BMAD regenerates `_bmad/config.toml`
   on every install and never touches `custom/`, which is why registration goes here.
   The block mirrors psm's own config values; `_bmad/config.yaml` stays the source of
   truth that the psm resolver reads.
4. Project `.gitignore` — only reported, unless --gitignore-update adds the one line
   that keeps `_bmad/config.user.yaml` out of version control.

Usage:
  uv run apply-runtime-files.py --project-root /abs/path [--dry-run] [--force]
                               [--gitignore-update] [--only scripts,custom,register,gitignore]

Output: JSON {"status": "ok"|"error", "project_root", "shared_scripts": [...],
              "custom_layer": {...}, "registration": {...}, "gitignore": {...}}
Exit: 0 ok, 1 a write failed, 2 input error.
"""
import argparse
import json
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # py < 3.11: registration check degrades, writes still work
    tomllib = None

SHARED_DIR = Path(__file__).resolve().parent / "shared"
SHARED_SCRIPTS = ("resolve_customization.py",)
# Wording that must stay inside every file psm writes (the vendored header says "is managed by
# psm-setup"): it is how a copy in _bmad/scripts/ is recognised as psm's own, so a BMAD-installed
# or hand-written file with the same name is never overwritten.
MANAGED_MARKER = "managed by psm-setup"
CUSTOM_BLOCK_START = "# psm:managed:start (written by psm-setup; re-run psm-setup to refresh)"
CUSTOM_BLOCK_END = "# psm:managed:end"
GITIGNORE_LINE = "_bmad/config.user.yaml"
GITIGNORE_GROUP = (
    "# psm: personal answers that must not be committed (managed by psm-setup)\n"
    + GITIGNORE_LINE
    + "\n"
)
PERSONAL_CONFIG = "_bmad/config.user.yaml"
PERSONAL_PATTERNS = (
    PERSONAL_CONFIG,
    "config.user.yaml",
    "**/config.user.yaml",
    "_bmad/*.user.yaml",
)


# ---------------------------------------------------------------- helpers


def load_resolver():
    """Import resolve-psm-config.py from this script's folder."""
    import importlib.util

    path = Path(__file__).resolve().parent / "resolve-psm-config.py"
    spec = importlib.util.spec_from_file_location("resolve_psm_config", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def toml_string(value) -> str:
    """Escape a value as a TOML basic string (or render a bool/number)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def raw_psm_values(module_yaml: dict, raw_section: dict) -> dict:
    """Values to mirror into central config: module.yaml defaults overlaid by config.yaml.

    Only the module's own schema keys (the ones module.yaml declares a `prompt` for) are
    mirrored, so metadata the block header already carries is not written twice. Raw
    (token-preserving) values, so `{project-root}/modules` stays tokenized the way BMAD
    writes its own paths.
    """
    schema = {key for key, var_def in module_yaml.items() if isinstance(var_def, dict) and "prompt" in var_def}
    values = {key: module_yaml[key].get("default") for key in schema}
    for key, value in (raw_section or {}).items():
        if key in schema and value is not None:
            values[key] = value
    return values


def managed_block(module_yaml: dict, values: dict) -> str:
    """The marked TOML block that registers the module and its agents."""
    code = module_yaml.get("code", "psm")
    lines = [
        CUSTOM_BLOCK_START,
        "# psm's own runtime config lives in _bmad/config.yaml (+ config.user.yaml) and is",
        "# read by .claude/skills/psm-setup/scripts/resolve-psm-config.py. This block mirrors it",
        "# so BMAD's central config, help and roster see the module; re-run psm-setup after",
        "# changing psm config instead of editing here.",
        f'[modules.{code}]',
        "managed = true",
        f"setup = \"psm-setup\"",
    ]
    for field, label in (("name", "name"), ("description", "description")):
        if module_yaml.get(field) is not None:
            lines.append(f"{label} = {toml_string(module_yaml[field])}")
    if module_yaml.get("module_version") is not None:
        lines.append(f"version = {toml_string(module_yaml['module_version'])}")
    for key in sorted(values):
        if values[key] is not None:
            lines.append(f"{key} = {toml_string(values[key])}")
    for agent in module_yaml.get("agents") or []:
        if not isinstance(agent, dict) or not agent.get("code"):
            continue
        lines.append("")
        lines.append(f"[agents.{agent['code']}]")
        lines.append(f"module = {toml_string(code)}")
        for field in ("name", "title", "icon", "description"):
            if agent.get(field) is not None:
                lines.append(f"{field} = {toml_string(agent[field])}")
        lines.append('agent_type = "stateless"')
    lines.append(CUSTOM_BLOCK_END)
    return "\n".join(lines)


def splice_block(text: str, block: str) -> tuple[str, str]:
    """Replace the managed block, or append it. Returns (new_text, action)."""
    text = text or ""
    if CUSTOM_BLOCK_START in text:
        head, _, rest = text.partition(CUSTOM_BLOCK_START)
        if CUSTOM_BLOCK_END not in rest:
            raise ValueError("managed block has no end marker")
        _, _, tail = rest.partition(CUSTOM_BLOCK_END)
        tail = tail.split("\n", 1)[1] if "\n" in tail else ""
        new = head.rstrip("\n") + "\n" + block + ("\n" + tail.lstrip("\n") if tail.strip() else "\n")
        return new, ("unchanged" if new == text else "updated")
    if CUSTOM_BLOCK_END in text:
        raise ValueError("managed block has no start marker")
    sep = "\n" if text.strip() else ""
    return text.rstrip("\n") + sep + "\n" + block + "\n", ("created" if not text.strip() else "appended")


def copy_shared_script(name: str, dest: Path, force: bool, dry: bool) -> dict:
    """Copy one vendored script to _bmad/scripts/. Returns an action record."""
    src = SHARED_DIR / name
    if not src.is_file():
        return {"name": name, "action": "error", "error": f"vendored copy missing: {src}"}
    wanted = src.read_text(encoding="utf-8")
    if not dest.exists():
        if not dry:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(wanted, encoding="utf-8")
        return {"name": name, "action": "created"}
    current = dest.read_text(encoding="utf-8")
    if current == wanted:
        return {"name": name, "action": "unchanged"}
    if MANAGED_MARKER not in current and not force:
        return {
            "name": name,
            "action": "skipped-foreign",
            "hint": "file is not psm-managed (BMAD installer or hand-written); use --force to replace",
        }
    if not dry:
        dest.write_text(wanted, encoding="utf-8")
    return {"name": name, "action": "refreshed" if force or MANAGED_MARKER in current else "created"}


def ensure_custom_layer(root: Path, dry: bool) -> dict:
    """Create _bmad/custom/ and its .gitignore (personal overrides stay uncommitted)."""
    custom = root / "_bmad" / "custom"
    actions = {}
    if not custom.exists():
        if not dry:
            custom.mkdir(parents=True, exist_ok=True)
        actions["directory"] = "created"
    else:
        actions["directory"] = "exists"
    gitignore = custom / ".gitignore"
    pattern = "*.user.toml"
    if not gitignore.exists():
        if not dry:
            gitignore.write_text(
                "# psm: personal overrides never committed (managed by psm-setup)\n" + pattern + "\n",
                encoding="utf-8",
            )
        actions["gitignore"] = "created"
    elif pattern not in gitignore.read_text(encoding="utf-8"):
        if not dry:
            gitignore.write_text(
                gitignore.read_text(encoding="utf-8").rstrip("\n") + "\n" + pattern + "\n",
                encoding="utf-8",
            )
        actions["gitignore"] = "updated"
    else:
        actions["gitignore"] = "unchanged"
    return actions


def strip_managed_block(text: str) -> str:
    """The file text without the psm managed block."""
    if CUSTOM_BLOCK_START in text and CUSTOM_BLOCK_END in text:
        head, _, rest = text.partition(CUSTOM_BLOCK_START)
        _, _, tail = rest.partition(CUSTOM_BLOCK_END)
        return head + tail
    return text


def manual_psm_tables(text: str, code: str) -> list:
    """psm tables written outside the managed block: they would collide with it.

    Matches `[modules.psm]`, `[modules.psm.x]`, `[agents.psm-agent-expert]`, quoted keys and
    array tables; not `[modules.psmx]`. Other spellings (dotted keys under `[modules]`) are
    caught by the TOML validation in register().
    """
    import re
    header = re.compile(
        r'^\[\[?\s*(?:modules\s*\.\s*"?%s"?|agents\s*\.\s*"?%s-[^"\].]*"?)\s*(?:\.|\])'
        % (re.escape(code), re.escape(code)))
    return [line.strip() for line in strip_managed_block(text).splitlines() if header.match(line.strip())]


def register(root: Path, module_yaml: dict, raw_section: dict, dry: bool) -> dict:
    """Write the managed registration block into _bmad/custom/config.toml."""
    target = root / "_bmad" / "custom" / "config.toml"
    code = module_yaml.get("code", "psm")
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    block = managed_block(module_yaml, raw_psm_values(module_yaml, raw_section))
    agents = [
        a.get("code") for a in (module_yaml.get("agents") or []) if isinstance(a, dict) and a.get("code")
    ]
    manual = manual_psm_tables(text, code)
    if manual:
        return {
            "path": str(target),
            "action": "conflict",
            "manual_entries": manual,
            "hint": f"a [modules.{code}] or [agents.{code}-*] table sits outside the managed block; "
            "move it inside the markers (or delete it) and re-run -- declaring the table twice "
            "would make the file invalid TOML",
        }
    try:
        new, action = splice_block(text, block)
    except ValueError as e:
        return {"path": str(target), "action": "error", "error": str(e), "agents": agents}
    if action != "unchanged" and tomllib is not None:
        try:
            tomllib.loads(new)
        except tomllib.TOMLDecodeError as e:
            return {"path": str(target), "action": "error", "agents": agents,
                    "error": f"writing the block would make the file invalid TOML ({e}); a psm table is "
                             "probably declared elsewhere in it — move it inside the markers or delete it"}
    if action != "unchanged" and not dry:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new, encoding="utf-8")
    return {"path": str(target), "action": action, "agents": agents}


# Fallback patterns per .gitignore location, used only outside a git work tree (where
# `git check-ignore` cannot answer). Inside a repo git itself decides: anchoring, directory
# patterns, globs and negations are all git's rules, not ours.
FALLBACK_PATTERNS = {
    ".gitignore": {PERSONAL_CONFIG, "/" + PERSONAL_CONFIG, "_bmad/", "/_bmad/", "_bmad", "/_bmad",
                   "*.user.yaml", "config.user.yaml"},
    "_bmad/.gitignore": {"config.user.yaml", "/config.user.yaml", "*.user.yaml"},
}


def gitignore_state(root: Path) -> tuple[bool, str | None]:
    """Is _bmad/config.user.yaml kept out of git? Returns (protected, how).

    In a git work tree the answer is `git check-ignore` ("git"); a file git already tracks is
    unprotected whatever .gitignore says ("tracked": only `git rm --cached` stops committing it).
    Otherwise a plain match of the usual patterns in .gitignore / _bmad/.gitignore (negated lines
    make it unprotected).
    """
    import shutil
    import subprocess
    if shutil.which("git"):
        try:
            inside = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                                    capture_output=True, text=True, timeout=10)
            if inside.returncode == 0 and inside.stdout.strip() == "true":
                tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", PERSONAL_CONFIG],
                                         capture_output=True, timeout=10)
                if tracked.returncode == 0:
                    return False, "tracked"
                hit = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", PERSONAL_CONFIG],
                                     capture_output=True, timeout=10)
                return hit.returncode == 0, "git"
        except (OSError, subprocess.SubprocessError):
            pass
    found = None
    for name, patterns in FALLBACK_PATTERNS.items():
        path = root / name
        if not path.is_file():
            continue
        for ln in (x.strip() for x in path.read_text(encoding="utf-8").splitlines()):
            if ln.startswith("!") and ln[1:] in patterns:
                found = None
            elif ln in patterns:
                found = name
    return found is not None, found


TRACKED_HINT = (f"{PERSONAL_CONFIG} is already tracked by git, so .gitignore alone does not keep it out of "
                f"commits; the user decides whether to run `git rm --cached {PERSONAL_CONFIG}` (the file stays on disk)")


def _pattern_matches(root: Path) -> bool:
    """Would .gitignore ignore the file if git did not track it? (git check-ignore --no-index)"""
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(root), "check-ignore", "--no-index", "-q", PERSONAL_CONFIG],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def apply_gitignore(root: Path, dry: bool) -> dict:
    protected, in_file = gitignore_state(root)
    if protected:
        return {"state": "protected", "file": in_file}
    if in_file == "tracked" and _pattern_matches(root):
        return {"state": "tracked", "file": ".gitignore", "hint": TRACKED_HINT}
    target = root / ".gitignore"
    if not dry:
        text = target.read_text(encoding="utf-8") if target.exists() else ""
        sep = "\n" if text.strip() and not text.endswith("\n") else ""
        target.write_text(text + sep + GITIGNORE_GROUP, encoding="utf-8")
    res = {"state": "added", "file": ".gitignore", "line": GITIGNORE_LINE}
    if in_file == "tracked":
        res.update(tracked=True, hint=TRACKED_HINT)
    return res


# ---------------------------------------------------------------- main


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Provision _bmad/scripts, _bmad/custom, central registration and the gitignore guard for psm.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--project-root", required=True, help="Real project root (contains _bmad/)")
    ap.add_argument("--module-yaml", help="module.yaml definition (defaults to this skill's assets/module.yaml)")
    ap.add_argument("--only", help="Comma list among: scripts,custom,register,gitignore")
    ap.add_argument("--dry-run", action="store_true", help="Report actions without writing")
    ap.add_argument("--force", action="store_true", help="Replace foreign files in _bmad/scripts/")
    ap.add_argument(
        "--gitignore-update",
        action="store_true",
        help="Actually append the ignore line instead of only reporting it",
    )
    args = ap.parse_args(argv)

    if "{project-root}" in args.project_root:
        print("error: --project-root must be a real path, not the {project-root} token", file=sys.stderr)
        return 2
    root = Path(args.project_root).resolve()
    if not (root / "_bmad").is_dir():
        print(f"error: no _bmad/ directory under {root} — run the merge step first", file=sys.stderr)
        return 2

    module_yaml_path = Path(args.module_yaml) if args.module_yaml else SHARED_DIR.parent.parent / "assets" / "module.yaml"
    resolver = load_resolver()
    module_yaml = resolver.load_yaml_file(module_yaml_path)
    if not module_yaml or not module_yaml.get("code"):
        print(f"error: could not read module.yaml with a code field from {module_yaml_path}", file=sys.stderr)
        return 2

    want = {part.strip() for part in (args.only or "scripts,custom,register,gitignore").split(",") if part.strip()}
    unknown = want - {"scripts", "custom", "register", "gitignore"}
    if unknown:
        print(f"error: unknown --only value(s): {sorted(unknown)}", file=sys.stderr)
        return 2

    config = resolver.load_yaml_file(root / "_bmad" / "config.yaml")
    raw_section = config.get(module_yaml["code"]) or {}

    result = {"status": "ok", "dry_run": args.dry_run, "project_root": str(root)}
    failed = False

    if "scripts" in want:
        scripts_dir = root / "_bmad" / "scripts"
        records = [copy_shared_script(name, scripts_dir / name, args.force, args.dry_run) for name in SHARED_SCRIPTS]
        result["shared_scripts"] = records
        failed = failed or any(r["action"] == "error" for r in records)

    if "custom" in want:
        result["custom_layer"] = ensure_custom_layer(root, args.dry_run)

    if "register" in want:
        reg = register(root, module_yaml, raw_section, args.dry_run)
        result["registration"] = reg
        failed = failed or reg.get("action") in ("error", "conflict")

    if "gitignore" in want:
        if args.gitignore_update:
            result["gitignore"] = apply_gitignore(root, args.dry_run)
        else:
            protected, in_file = gitignore_state(root)
            result["gitignore"] = {
                "state": "protected" if protected else "unprotected",
                "file": in_file,
                "hint": None if protected else (TRACKED_HINT if in_file == "tracked" else
                        "offer to re-run with --gitignore-update (only the user edits .gitignore)"),
            }

    result["status"] = "error" if failed else "ok"
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
