#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Report the installed state of the psm module — writes nothing.

The check half of check-then-fix: run it first, report what it found, then fix only what
the user asked for (merge-config.py, apply-runtime-files.py, write-agent-rules.py,
cleanup-legacy.py). It answers the questions a re-run of setup would otherwise guess at:
is psm configured and current, are all its skills installed in the folder this tool
actually reads, are the runtime files and the override layer present, is psm registered
where BMAD can see it, are personal answers kept out of git, are uv and Docker available.

`--root` may be repeated for every skills folder the host has active (project first, then
global), so a psm skill shadowed by a copy in `~/.claude/skills` shows up as `duplicates`
instead of silently winning.

Usage:
  uv run setup-status.py --project-root /abs/path [--root DIR]... [--json]

Output: JSON {"status": "ok"|"needs-attention"|"not-installed", "current": bool,
              "checks": {...}, "problems": [...], "actions": [...]}
Exit: 0 nothing to fix (or nothing installed yet), 1 problems found, 2 input error.
"""
import argparse
import csv
import importlib.util
import json
import shutil
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:
    tomllib = None

SKILL_ROOT = Path(__file__).resolve().parent.parent
RULES_FILES = ("AGENTS.md", "CLAUDE.md", ".omp/RULES.md")
RULE_MARKER = "<!-- psm:agent-rules:start"
RULES_END = "<!-- psm:agent-rules:end -->"
LEGACY_BMAD_DIRS = ("_config", "bmb")
DEFAULT_SKILLS_DIRS = (".claude/skills", ".agents/skills", ".codex/skills", ".pi/skills")


def load_sibling(name: str):
    path = Path(__file__).resolve().parent / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def installed_skills(roots: list[Path]) -> dict:
    """skill name -> list of folders that hold it."""
    found: dict[str, list[str]] = {}
    seen_roots, seen_skills = set(), set()
    for root in roots:
        if not root.is_dir() or root.resolve() in seen_roots:
            continue  # a root named twice, or a symlink to one already read
        seen_roots.add(root.resolve())
        for child in sorted(root.iterdir()):
            if child.is_dir() and (child / "SKILL.md").is_file():
                real = child.resolve()
                if real in seen_skills:
                    continue  # same folder reached through a symlink: not a duplicate
                seen_skills.add(real)
                found.setdefault(child.name, []).append(str(child))
    return found


def roster_from_help_csv(path: Path, code: str) -> list[str]:
    """Skill names the shipped help file registers for this module."""
    if not path.is_file():
        return []
    names = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row.get("module") or "").strip() == code and (row.get("skill") or "").strip():
                names.append(row["skill"].strip())
    return names


def check_config(root: Path, module_yaml: dict, art) -> dict:
    code = module_yaml["code"]
    config = art.load_resolver().load_yaml_file(root / "_bmad" / "config.yaml")
    section = config.get(code) or {}
    expected = [k for k, v in module_yaml.items() if isinstance(v, dict) and "prompt" in v]
    absent = [k for k in expected if section.get(k) in (None, "")]
    state = "ok"
    if not section:
        state = "missing"
    elif absent:
        state = "partial"
    installed_version = section.get("version")
    wanted_version = module_yaml.get("module_version")
    version_state = "unknown"
    if installed_version and wanted_version:
        version_state = "current" if str(installed_version) == str(wanted_version) else "outdated"
    problems = []
    if state == "missing":
        problems.append("psm config section absent: run merge-config.py")
    elif state == "partial":
        problems.append(f"psm config missing keys {absent}: re-run merge-config.py")
    if version_state == "outdated":
        problems.append(f"psm config is version {installed_version}, module ships {wanted_version}: re-run merge-config.py")
    return {
        "state": state,
        "version": installed_version,
        "module_version": wanted_version,
        "version_state": version_state,
        "missing_keys": absent,
        "problems": problems,
    }


def check_skills(root: Path, code: str, roster: list[str], roots: list[Path]) -> dict:
    found = installed_skills(roots)
    psm_found = {name: paths for name, paths in found.items() if name.startswith(code + "-")}
    missing = [name for name in roster if name not in found]
    duplicates = [
        {"skill": name, "paths": paths} for name, paths in sorted(psm_found.items()) if len(paths) > 1
    ]
    mirror = root / "skills"
    stale = []
    if mirror.is_dir():
        stale = [str(p.relative_to(root)) for p in sorted(mirror.glob(code + "-*")) if (p / "SKILL.md").is_file()]
    problems = []
    if missing:
        problems.append(f"skills not installed: {', '.join(missing)}")
    for dup in duplicates:
        problems.append(f"{dup['skill']} exists in {len(dup['paths'])} skills folders (the first one listed wins)")
    if stale:
        problems.append(f"stale skill copies under skills/: {', '.join(stale)}")
    return {
        "state": "ok" if not (missing or duplicates or stale) else "attention",
        "expected": roster,
        "installed": sorted(psm_found),
        "missing": missing,
        "duplicates": duplicates,
        "stale_copies": stale,
        "problems": problems,
    }


def check_shared_scripts(root: Path, art) -> dict:
    scripts_dir = root / "_bmad" / "scripts"
    records = []
    problems = []
    for name in art.SHARED_SCRIPTS:
        dest = scripts_dir / name
        wanted = art.SHARED_DIR / name
        if not dest.is_file():
            records.append({"name": name, "state": "missing"})
            problems.append(f"_bmad/scripts/{name} missing: run apply-runtime-files.py")
            continue
        if not wanted.is_file():
            records.append({"name": name, "state": "present-unchecked"})
            continue
        if dest.read_text(encoding="utf-8") == wanted.read_text(encoding="utf-8"):
            records.append({"name": name, "state": "current"})
        elif art.MANAGED_MARKER in dest.read_text(encoding="utf-8"):
            records.append({"name": name, "state": "outdated"})
            problems.append(f"_bmad/scripts/{name} is an older psm copy: run apply-runtime-files.py")
        else:
            records.append({"name": name, "state": "foreign"})
    state = "ok" if not problems else "attention"
    return {"state": state, "scripts": records, "problems": problems}


def check_custom_layer(root: Path) -> dict:
    custom = root / "_bmad" / "custom"
    gitignore = custom / ".gitignore"
    problems = []
    if not custom.is_dir():
        problems.append("_bmad/custom/ missing: run apply-runtime-files.py")
        return {"state": "missing", "gitignore": None, "problems": problems}
    if not gitignore.is_file() or "*.user.toml" not in gitignore.read_text(encoding="utf-8"):
        problems.append("_bmad/custom/.gitignore does not ignore *.user.toml: run apply-runtime-files.py")
        return {"state": "partial", "gitignore": "partial", "problems": problems}
    return {"state": "ok", "gitignore": "ok", "problems": problems}


def check_registration(root: Path, module_yaml: dict, art) -> dict:
    code = module_yaml["code"]
    custom = root / "_bmad" / "custom" / "config.toml"
    base = root / "_bmad" / "config.toml"
    agents = [a.get("code") for a in (module_yaml.get("agents") or []) if isinstance(a, dict) and a.get("code")]
    if tomllib is None:
        return {"state": "unknown", "reason": "no tomllib (needs Python 3.11+)", "problems": []}
    manual = art.manual_psm_tables(custom.read_text(encoding="utf-8"), code) if custom.is_file() else []
    if manual:
        return {
            "state": "conflict",
            "manual_entries": manual,
            "problems": [
                f"psm tables sit outside the managed block of _bmad/custom/config.toml ({', '.join(manual)}): "
                "move them inside the markers (or delete them), then re-run apply-runtime-files.py"
            ],
        }
    data = {}
    for path in (base, custom):
        if path.is_file():
            try:
                merged = tomllib.loads(path.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError as exc:
                return {
                    "state": "invalid",
                    "problems": [f"{path.relative_to(root)} is not valid TOML ({exc}): fix it, then re-run apply-runtime-files.py"],
                }
            for key, value in merged.items():
                if isinstance(value, dict):
                    data.setdefault(key, {}).update(value)
                else:
                    data[key] = value
    modules = data.get("modules") or {}
    agents_data = data.get("agents") or {}
    section = modules.get(code)
    if not isinstance(section, dict):
        problems = [f"[modules.{code}] not registered: run apply-runtime-files.py"]
        stray = (
            art.manual_psm_tables(base.read_text(encoding="utf-8"), code)
            if base.is_file()
            else []
        )
        if stray:
            problems.append(
                f"psm keys sit in installer-managed _bmad/config.toml ({', '.join(stray)}), "
                "which BMAD rewrites on every install: move them by hand into the managed block "
                "of _bmad/custom/config.toml, or delete them and re-run apply-runtime-files.py"
            )
        return {"state": "missing", "problems": problems}
    config = art.load_resolver().load_yaml_file(root / "_bmad" / "config.yaml")
    raw = config.get(code) or {}
    expected = art.raw_psm_values(module_yaml, raw)
    stale_keys = [k for k, v in expected.items() if str(section.get(k)) != str(v)]
    missing_agents = [a for a in agents if not isinstance(agents_data.get(a), dict)]
    problems = []
    if stale_keys:
        problems.append(f"[modules.{code}] is stale for {', '.join(sorted(stale_keys))}: re-run apply-runtime-files.py")
    if missing_agents:
        problems.append(f"agents not registered: {', '.join(missing_agents)}: re-run apply-runtime-files.py")
    return {
        "state": "ok" if not problems else "stale",
        "registered_keys": sorted(str(k) for k in section),
        "stale_keys": sorted(stale_keys),
        "missing_agents": missing_agents,
        "durable": custom.is_file() and art.CUSTOM_BLOCK_START in custom.read_text(encoding="utf-8"),
        "problems": problems,
    }


def check_gitignore(root: Path, art) -> dict:
    protected, in_file = art.gitignore_state(root)
    if protected:
        return {"state": "protected", "file": in_file, "problems": []}
    if in_file == "tracked":
        return {"state": "tracked", "file": None, "problems": [
            art.TRACKED_HINT + "; add the .gitignore line too (apply-runtime-files.py --gitignore-update) "
            "unless one already covers it"]}
    return {"state": "unprotected", "file": in_file, "problems": [
        f"{art.PERSONAL_CONFIG} is not covered by any .gitignore (personal answers may be committed); "
        "offer apply-runtime-files.py --gitignore-update (only the user edits .gitignore)"]}


def extract_rules_block(text: str):
    """The managed agent-rules block, or None when the markers are absent or malformed."""
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(RULE_MARKER)]
    ends = [i for i, ln in enumerate(lines) if ln.strip() == RULES_END]
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        return None
    return "\n".join(lines[starts[0] : ends[0] + 1])


def check_rules_files(root: Path, cfg: dict, war) -> dict:
    """Compare each rules file with the block write-agent-rules.py would write today.

    Comparing the whole block (not a substring of the file) catches a stale language value and
    stale wording alike, and cannot be fooled by the other language value appearing nearby.
    """
    problems = []
    records = []
    for name in RULES_FILES:
        path = root / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        expected = war.build_block(
            cfg["communication_language"], cfg["document_output_language"], compact=name in war.COMPACT_FILES
        )
        block = extract_rules_block(text) if text.strip() else None
        if block is None and not text.strip():
            records.append({"path": name, "state": "missing"})
            problems.append(f"{name} has no psm agent-rules block: run write-agent-rules.py")
        elif block is None:
            records.append({"path": name, "state": "malformed"})
            problems.append(
                f"{name} has no usable psm agent-rules block (missing or duplicated markers): run write-agent-rules.py"
            )
        elif block != expected:
            records.append({"path": name, "state": "stale"})
            problems.append(f"{name} pins an older agent-rules block (language or wording): run write-agent-rules.py")
        else:
            records.append({"path": name, "state": "ok"})
    bad = [r for r in records if r["state"] != "ok"]
    return {"state": "ok" if not bad else "attention", "files": records, "problems": problems}


def check_language_guard(root: Path, cfg: dict, war) -> dict:
    """Compare .omp/rules/psm-language-guard.md with what write-agent-rules.py would write today."""
    path = root / war.GUARD_FILE
    words, invalid = war.guard_words(cfg.get("psm_language_guard_words", ""))
    text = path.read_text(encoding="utf-8") if path.is_file() else None
    if text is not None and war.GUARD_MARK not in text:
        return {"state": "foreign", "problems": [
            f"{war.GUARD_FILE} exists without the psm marker; psm leaves it alone (rename it if psm should manage it)"]}
    if invalid:
        return {"state": "invalid", "problems": [
            f"psm_language_guard_words has entries that are not single words ({', '.join(invalid)}): fix the config"]}
    if not words:
        if text is None:
            return {"state": "off", "problems": []}
        return {"state": "stale", "problems": [
            f"{war.GUARD_FILE} is left over although psm_language_guard_words is empty: run write-agent-rules.py"]}
    expected = war.build_guard(words, cfg["communication_language"], cfg["document_output_language"])
    if text is None:
        return {"state": "missing", "problems": [
            f"psm_language_guard_words is set but {war.GUARD_FILE} is missing: run write-agent-rules.py"]}
    if text != expected:
        return {"state": "stale", "problems": [
            f"{war.GUARD_FILE} differs from the current words or languages: run write-agent-rules.py"]}
    return {"state": "ok", "words": len(words), "problems": []}


def check_dependencies() -> dict:
    wanted = (
        ("uv", "runs every psm script"),
        ("docker", "psm-validate and psm-optimize flashlight tests"),
    )
    missing = [{"name": name, "needed_for": why} for name, why in wanted if shutil.which(name) is None]
    return {
        "state": "ok" if not missing else "attention",
        "missing": missing,
        "problems": [f"{m['name']} not on PATH ({m['needed_for']}); install it yourself, psm never installs software" for m in missing],
    }


def check_legacy_dirs(root: Path, code: str) -> dict:
    bmad = root / "_bmad"
    leftover = []
    for name in (code, "core", *LEGACY_BMAD_DIRS):
        path = bmad / name
        if path.is_dir() and any(p for p in path.rglob("SKILL.md")):
            leftover.append(name)
    problems = [f"legacy package dirs still under _bmad/: {', '.join(leftover)} — run cleanup-legacy.py"] if leftover else []
    return {"state": "ok" if not leftover else "attention", "leftover": leftover, "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Report psm install state without writing anything.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--project-root", required=True, help="Real project root (contains _bmad/ and .claude/skills/)")
    ap.add_argument("--root", action="append", default=[], help="Skills folder with SKILL.md subfolders (repeatable, project first)")
    ap.add_argument("--module-yaml", help="module.yaml definition (defaults to this skill's assets/module.yaml)")
    ap.add_argument("--module-help", help="module-help.csv shipped with the module (defaults to assets/module-help.csv)")
    args = ap.parse_args(argv)

    if "{project-root}" in args.project_root:
        print("error: --project-root must be a real path, not the {project-root} token", file=sys.stderr)
        return 2
    root = Path(args.project_root).resolve()
    if not root.is_dir():
        print(f"error: --project-root is not a directory: {root}", file=sys.stderr)
        return 2

    art = load_sibling("apply-runtime-files.py")
    war = load_sibling("write-agent-rules.py")
    resolver = art.load_resolver()
    module_yaml_path = Path(args.module_yaml) if args.module_yaml else SKILL_ROOT / "assets" / "module.yaml"
    module_yaml = resolver.load_yaml_file(module_yaml_path)
    if not module_yaml or not module_yaml.get("code"):
        print(f"error: could not read module.yaml with a code field from {module_yaml_path}", file=sys.stderr)
        return 2
    code = module_yaml["code"]

    help_path = Path(args.module_help) if args.module_help else SKILL_ROOT / "assets" / "module-help.csv"
    roster = roster_from_help_csv(help_path, code)

    roots = [Path(r).resolve() for r in args.root]
    if not roots:
        roots = [root / name for name in DEFAULT_SKILLS_DIRS if (root / name).is_dir()]
    installed_any = any((r / "SKILL.md").parent.is_dir() and any((r).glob("*/SKILL.md")) for r in roots if r.is_dir())

    config_exists = (root / "_bmad" / "config.yaml").is_file()
    if not config_exists and not installed_any:
        print(
            json.dumps(
                {
                    "status": "not-installed",
                    "module_code": code,
                    "current": False,
                    "project_root": str(root),
                    "problems": [],
                    "actions": ["Run the psm-setup flow: merge-config.py, merge-help-csv.py, apply-runtime-files.py, write-agent-rules.py, cleanup-legacy.py"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    cfg = resolver.resolve(root, graceful=True, warn_ms_default=False)
    checks = {
        "config": check_config(root, module_yaml, art),
        "skills": check_skills(root, code, roster, roots),
        "shared_scripts": check_shared_scripts(root, art),
        "custom_layer": check_custom_layer(root),
        "registration": check_registration(root, module_yaml, art),
        "gitignore": check_gitignore(root, art),
        "agent_rules": check_rules_files(root, cfg, war),
        "language_guard": check_language_guard(root, cfg, war),
        "legacy_dirs": check_legacy_dirs(root, code),
        "dependencies": check_dependencies(),
    }
    problems = [p for check in checks.values() for p in check.get("problems", [])]
    actions = []
    if any(checks[k]["state"] in ("missing", "partial", "attention") for k in ("config",)) or any(
        "merge-config" in p for p in problems
    ):
        actions.append("merge-config.py --config-path ... --answers <file> (config values)")
    if checks["skills"]["state"] != "ok":
        actions.append("reinstall the missing psm skill folders, then apply-runtime-files.py --only register")
    if checks["shared_scripts"]["state"] != "ok" or checks["custom_layer"]["state"] != "ok" or checks["registration"]["state"] != "ok":
        actions.append("apply-runtime-files.py --project-root <root> (shared scripts, _bmad/custom/, central registration)")
    if checks["gitignore"]["state"] != "protected":
        actions.append("apply-runtime-files.py --project-root <root> --only gitignore --gitignore-update (ask the user first)")
    if checks["agent_rules"]["state"] != "ok" or checks["language_guard"]["state"] in ("missing", "stale"):
        actions.append("write-agent-rules.py --project-root <root>")
    if checks["legacy_dirs"]["state"] != "ok":
        actions.append("cleanup-legacy.py --bmad-dir <root>/_bmad --module-code psm --skills-dir <skills-dir> --preserve memory --preserve .memlog.md")

    version_state = checks["config"]["version_state"]
    current = (
        not problems
        and version_state == "current"
    )
    print(
        json.dumps(
            {
                "status": "ok" if not problems else "needs-attention",
                "module_code": code,
                "current": current,
                "project_root": str(root),
                "skills_roots": [str(r) for r in roots],
                "checks": checks,
                "problems": problems,
                "actions": actions,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
