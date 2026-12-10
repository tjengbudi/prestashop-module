#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Remove legacy module directories from _bmad/ after config migration.

After merge-config.py and merge-help-csv.py have migrated config data and
deleted individual legacy files, this script removes the now-redundant
directory trees. These directories contain skill files that are already
installed at .claude/skills/ (or equivalent) — only the config files at
_bmad/ root need to persist.

When --skills-dir is provided, the script verifies that every skill found
in the legacy directories exists at the installed location before removing
anything. Directories without skills (like _config/) are removed directly.

--preserve <relpath> (repeatable) protects runtime data living inside a legacy
directory: the named subtree (relative to each directory being removed, e.g.
'memory') is kept in place while everything around it is removed. A directory
with preserved content survives (reported in directories_preserved) instead of
being deleted wholesale — this is what keeps a module's seeded knowledge base
alive across re-runs.

--backup (default on) copies every _bmad/ tree that is about to be removed into
`_bmad/.psm-cleanup-backup-<UTC stamp>/` first, so a mis-typed --preserve cannot lose the
seeded knowledge base; the path and file count are reported. Skill folders removed by
--remove-retired / --remove-copies are copied there too (under `skills/`): installed psm skills
are often untracked and may carry local patches. Use --no-backup when the copy is just noise.

--remove-retired <skill> (repeatable) removes psm skill folders that a rename or removal made
stale, and --remove-copies <path> (repeatable) removes a duplicate copy of a skill the status
check found in more than one skills folder. Both refuse a name outside the module prefix or a
path that is not an installed skill folder, and both report what they refused. --remove-copies
also needs --skills-dir and removes a copy only when the project's own copy there exists and is
a different folder on disk, and never through a symlink — so the last copy cannot go.

A directory that cannot be removed no longer aborts the run: it is listed in not_removed, the
rest is still cleaned, and the run exits 1 with the full report (backup path included) so the
blocker can be fixed and the command re-run.

Exit codes: 0=success (including nothing to remove), 1=something could not be removed (see not_removed),
2=validation or runtime error (bad path argument, skills not installed, backup failed)
"""

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Remove legacy module directories from _bmad/ after config migration."
    )
    parser.add_argument(
        "--bmad-dir",
        required=True,
        help="Path to the _bmad/ directory",
    )
    parser.add_argument(
        "--module-code",
        required=True,
        help="Module code being cleaned up (e.g. 'bmb')",
    )
    parser.add_argument(
        "--also-remove",
        action="append",
        default=[],
        help="Additional directory names under _bmad/ to remove (repeatable)",
    )
    parser.add_argument(
        "--skills-dir",
        help="Path to .claude/skills/ — enables safety verification that skills "
        "are installed before removing legacy copies",
    )
    parser.add_argument(
        "--preserve",
        action="append",
        default=[],
        help="Subtree (relative to each directory being removed) to keep in "
        "place, e.g. 'memory' (repeatable)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print detailed progress to stderr",
    )
    parser.add_argument(
        "--no-backup",
        dest="backup",
        action="store_false",
        default=True,
        help="Skip the safety copy of the _bmad/ trees being removed "
        "(default: copy them to _bmad/.psm-cleanup-backup-<UTC stamp>/ first)",
    )
    parser.add_argument(
        "--remove-retired",
        action="append",
        default=[],
        help="Skill folder name under --skills-dir that a rename or removal made stale "
        "(repeatable); must start with the module code",
    )
    parser.add_argument(
        "--remove-copies",
        action="append",
        default=[],
        help="Absolute or relative path of a duplicate skill folder to remove (repeatable)",
    )
    return parser.parse_args()


def find_skill_dirs(base_path: str) -> list:
    """Find directories that contain a SKILL.md file.

    Walks the directory tree and returns the leaf directory name for each
    directory containing a SKILL.md. These are considered skill directories.

    Returns:
        List of skill directory names (e.g. ['bmad-agent-builder', 'bmad-builder-setup'])
    """
    skills = []
    root = Path(base_path)
    if not root.exists():
        return skills
    for skill_md in root.rglob("SKILL.md"):
        skills.append(skill_md.parent.name)
    return sorted(set(skills))


def verify_skills_installed(
    bmad_dir: str, dirs_to_check: list, skills_dir: str, verbose: bool = False
) -> list:
    """Verify that skills in legacy directories exist at the installed location.

    Scans each directory in dirs_to_check for skill folders (containing SKILL.md),
    then checks that a matching directory exists under skills_dir. Directories
    that contain no skills (like _config/) are silently skipped.

    Returns:
        List of verified skill names.

    Raises SystemExit(1) if any skills are missing from skills_dir.
    """
    all_verified = []
    missing = []

    for dirname in dirs_to_check:
        legacy_path = Path(bmad_dir) / dirname
        if not legacy_path.exists():
            continue

        skill_names = find_skill_dirs(str(legacy_path))
        if not skill_names:
            if verbose:
                print(
                    f"No skills found in {dirname}/ — skipping verification",
                    file=sys.stderr,
                )
            continue

        for skill_name in skill_names:
            installed_path = Path(skills_dir) / skill_name
            if installed_path.is_dir():
                all_verified.append(skill_name)
                if verbose:
                    print(
                        f"Verified: {skill_name} exists at {installed_path}",
                        file=sys.stderr,
                    )
            else:
                missing.append(skill_name)
                if verbose:
                    print(
                        f"MISSING: {skill_name} not found at {installed_path}",
                        file=sys.stderr,
                    )

    if missing:
        error_result = {
            "status": "error",
            "error": "Skills not found at installed location",
            "missing_skills": missing,
            "skills_dir": str(Path(skills_dir).resolve()),
        }
        print(json.dumps(error_result, indent=2))
        sys.exit(2)

    return sorted(set(all_verified))


def count_files(path: Path) -> int:
    """Count all files recursively in a directory."""
    count = 0
    for item in path.rglob("*"):
        if item.is_file():
            count += 1
    return count


def _is_within(path: Path, ancestor: Path) -> bool:
    """True if path is strictly inside ancestor."""
    if path == ancestor:
        return False
    try:
        path.relative_to(ancestor)
        return True
    except ValueError:
        return False


def _remove_except(base: Path, keep: list) -> int:
    """Remove everything under base except the keep subtrees. Returns files removed."""
    removed_files = 0
    for child in sorted(base.iterdir()):
        if any(child == k or _is_within(child, k) for k in keep):
            continue  # child is (inside) a preserved subtree
        if any(_is_within(k, child) for k in keep):
            removed_files += _remove_except(child, keep)  # a keep lives deeper
            continue
        if child.is_dir() and not child.is_symlink():
            removed_files += count_files(child)
            shutil.rmtree(child)
        else:
            child.unlink()
            removed_files += 1
    return removed_files


def cleanup_directories(
    bmad_dir: str,
    dirs_to_remove: list,
    verbose: bool = False,
    preserve=None,
) -> tuple:
    """Remove specified directories under bmad_dir.

    Directories containing a preserved subtree (see --preserve) are emptied
    around it instead of removed, so runtime data like a module's memory/
    survives re-runs.

    Returns:
        (removed, not_found, total_files_removed, preserved, not_removed) tuple;
        not_removed holds {"directory", "error"} for anything that failed.
    """
    removed = []
    not_found = []
    preserved = []
    not_removed = []
    total_files = 0

    for dirname in dirs_to_remove:
        target = Path(bmad_dir) / dirname
        if not target.exists():
            not_found.append(dirname)
            if verbose:
                print(f"Not found (skipping): {target}", file=sys.stderr)
            continue

        if not target.is_dir():
            if verbose:
                print(f"Not a directory (skipping): {target}", file=sys.stderr)
            not_found.append(dirname)
            continue

        keep = [target / rel for rel in (preserve or []) if (target / rel).exists()]

        try:
            if keep:
                if verbose:
                    print(
                        f"Emptying {target}, preserving: {[str(k) for k in keep]}",
                        file=sys.stderr,
                    )
                total_files += _remove_except(target, keep)
                preserved.append(
                    {"directory": dirname, "kept": [str(k) for k in keep]}
                )
                continue

            file_count = count_files(target)
            if verbose:
                print(
                    f"Removing {target} ({file_count} files)",
                    file=sys.stderr,
                )
            shutil.rmtree(target)
        except OSError as e:
            not_removed.append({"directory": dirname, "error": str(e)})
            if verbose:
                print(f"Failed to remove {target}: {e}", file=sys.stderr)
            continue

        removed.append(dirname)
        total_files += file_count

    return removed, not_found, total_files, preserved, not_removed


def _removable_count(target: Path, keep_rel) -> int:
    """How many files cleanup_directories would actually delete under target."""
    keep = [target / rel for rel in (keep_rel or []) if (target / rel).exists()]
    if not keep:
        return count_files(target)
    return max(count_files(target) - sum(count_files(k) for k in keep), 0)


def backup_directories(
    bmad_dir: str, dirs_to_backup: list, verbose: bool = False, preserve=None
) -> dict:
    """Copy the _bmad/ trees about to lose files into a timestamped backup folder.

    A directory whose every file sits under a preserved subtree loses nothing, so
    it is not copied — a re-run on a clean project leaves no backup litter behind.
    Returns {"path", "directories", "files_backed_up"}; path is None when there was
    nothing to back up. Raises OSError when the copy fails so the caller can refuse
    to delete anything.
    """
    targets = [
        name
        for name in dirs_to_backup
        if (Path(bmad_dir) / name).is_dir()
        and _removable_count(Path(bmad_dir) / name, preserve) > 0
    ]
    if not targets:
        return {"path": None, "directories": [], "files_backed_up": 0}

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_root = Path(bmad_dir) / f".psm-cleanup-backup-{stamp}"
    backed_up, file_count = [], 0
    for name in targets:
        source = Path(bmad_dir) / name
        destination = backup_root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(source, destination)
        backed_up.append(name)
        file_count += count_files(destination)
    if verbose:
        print(
            f"Backed up {backed_up} to {backup_root} ({file_count} files)",
            file=sys.stderr,
        )
    return {
        "path": str(backup_root),
        "directories": backed_up,
        "files_backed_up": file_count,
    }


def _through_symlink(path: Path) -> bool:
    """True when the path itself or any parent is a symlink (its real location differs)."""
    import os
    return Path(os.path.abspath(path)) != path.resolve()


def _backup_skill(target: Path, backup_root, label: str):
    """Copy a skill folder into <backup_root>/skills/<label> before it is removed."""
    if backup_root is None:
        return None
    dest = Path(backup_root) / "skills" / label
    n = 1
    while dest.exists():
        n += 1
        dest = Path(backup_root) / "skills" / f"{label}-{n}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(target, dest, symlinks=True)
    return str(dest)


def remove_retired(
    skills_dir: str, module_code: str, names: list, verbose: bool = False, backup_root=None
) -> tuple:
    """Remove stale skill folders under skills_dir. Returns (removed, refused)."""
    removed, refused = [], []
    for name in names:
        if "/" in name or not name.startswith(f"{module_code}-"):
            refused.append(
                {"target": name, "reason": f"not a {module_code}- skill folder name"}
            )
            continue
        target = Path(skills_dir) / name
        if not target.exists():
            continue  # already gone: idempotent
        if not target.is_dir() or not (target / "SKILL.md").is_file():
            refused.append(
                {"target": str(target), "reason": "not an installed skill folder"}
            )
            continue
        if _through_symlink(target):
            refused.append({"target": str(target), "reason": "path goes through a symlink"})
            continue
        try:
            count = count_files(target)
            saved = _backup_skill(target, backup_root, f"retired-{name}")
            shutil.rmtree(target)
        except OSError as e:
            refused.append({"target": str(target), "reason": str(e)})
            continue
        removed.append({"target": str(target), "files_removed_count": count, "backup": saved})
        if verbose:
            print(f"Removed retired skill {target} ({count} files)", file=sys.stderr)
    return removed, refused


def remove_copies(
    paths: list, module_code: str, skills_dir, verbose: bool = False, backup_root=None
) -> tuple:
    """Remove duplicate skill folders given by explicit path. Returns (removed, refused).

    A copy goes only when the project's own copy (<skills_dir>/<name>) exists and is a
    different folder on disk, and the copy is not reached through a symlink — otherwise
    "removing the duplicate" could remove the only copy.
    """
    removed, refused = [], []
    for raw in paths:
        target = Path(raw)
        name = target.name
        if not name.startswith(f"{module_code}-"):
            refused.append({"target": str(target), "reason": f"not a {module_code}- skill folder"})
            continue
        if not target.is_dir() or not (target / "SKILL.md").is_file():
            refused.append(
                {"target": str(target), "reason": "not an installed skill folder"}
            )
            continue
        if _through_symlink(target):
            refused.append({"target": str(target), "reason": "path goes through a symlink"})
            continue
        if not skills_dir:
            refused.append({"target": str(target), "reason": "--skills-dir is required to remove copies"})
            continue
        keeper = Path(skills_dir) / name
        if not (keeper / "SKILL.md").is_file():
            refused.append({"target": str(target), "reason": f"no project copy at {keeper} would remain"})
            continue
        if keeper.resolve() == target.resolve() or target.resolve() in keeper.resolve().parents:
            refused.append({"target": str(target), "reason": "this is the project copy itself"})
            continue
        try:
            count = count_files(target)
            saved = _backup_skill(target, backup_root, f"copy-{name}")
            shutil.rmtree(target)
        except OSError as e:
            refused.append({"target": str(target), "reason": str(e)})
            continue
        removed.append({"target": str(target), "files_removed_count": count, "backup": saved})
        if verbose:
            print(f"Removed duplicate copy {target} ({count} files)", file=sys.stderr)
    return removed, refused


def reject_unresolved_paths(named_paths: list[tuple[str, str]]) -> None:
    """Exit with a clear error if any path argument still contains the literal
    ``{project-root}`` token. That token is meaningful only inside config
    values; filesystem path arguments must be resolved by the caller. Failing
    loudly here prevents silently operating on a junk ``{project-root}/`` directory.
    """
    for name, value in named_paths:
        if value and "{project-root}" in value:
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": (
                            f"Unresolved '{{project-root}}' token in {name} path: {value!r}. "
                            "Resolve '{project-root}' to the actual project root before running "
                            "this script — it is a filesystem path, not a config value."
                        ),
                    },
                    indent=2,
                )
            )
            sys.exit(2)


def main():
    args = parse_args()

    reject_unresolved_paths(
        [("--bmad-dir", args.bmad_dir), ("--skills-dir", args.skills_dir)]
    )

    bmad_dir = args.bmad_dir
    module_code = args.module_code

    # Build the list of directories to remove
    dirs_to_remove = [module_code, "core"] + args.also_remove
    # Deduplicate while preserving order
    seen = set()
    unique_dirs = []
    for d in dirs_to_remove:
        if d not in seen:
            seen.add(d)
            unique_dirs.append(d)
    dirs_to_remove = unique_dirs

    if args.verbose:
        print(f"Directories to remove: {dirs_to_remove}", file=sys.stderr)

    # Safety check: verify skills are installed before removing
    verified_skills = None
    if args.skills_dir:
        if args.verbose:
            print(
                f"Verifying skills installed at {args.skills_dir}",
                file=sys.stderr,
            )
        verified_skills = verify_skills_installed(
            bmad_dir, dirs_to_remove, args.skills_dir, args.verbose
        )

    # Safety copy before deleting anything that is not reproducible from git
    backup_info = {"path": None, "directories": [], "files_backed_up": 0}
    if args.backup:
        try:
            backup_info = backup_directories(
                bmad_dir, dirs_to_remove, args.verbose, preserve=args.preserve
            )
        except OSError as e:
            error_result = {
                "status": "error",
                "error": f"Backup failed, nothing removed: {e}",
                "directories_removed": [],
            }
            print(json.dumps(error_result, indent=2))
            sys.exit(2)

    skill_backup_root = None
    if args.backup and (args.remove_retired or args.remove_copies):
        skill_backup_root = backup_info["path"] or str(
            Path(bmad_dir) / f".psm-cleanup-backup-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )

    # Remove directories
    removed, not_found, total_files, preserved, not_removed = cleanup_directories(
        bmad_dir, dirs_to_remove, args.verbose, preserve=args.preserve
    )

    # Retired and duplicated skill folders (reported, never assumed)
    if args.remove_retired and not args.skills_dir:
        retired_removed, retired_refused = [], [
            {"target": name, "reason": "--skills-dir is required to remove retired skills"}
            for name in args.remove_retired
        ]
    else:
        retired_removed, retired_refused = (
            remove_retired(args.skills_dir, module_code, args.remove_retired, args.verbose,
                           backup_root=skill_backup_root)
            if args.remove_retired
            else ([], [])
        )
    copies_removed, copies_refused = remove_copies(
        args.remove_copies, module_code, args.skills_dir, args.verbose, backup_root=skill_backup_root
    )
    skill_backups = [r["backup"] for r in retired_removed + copies_removed if r.get("backup")]
    if skill_backups:
        backup_info = {**backup_info, "path": backup_info["path"] or skill_backup_root,
                       "skills_backed_up": skill_backups}

    result = {
        "status": "partial" if not_removed else "success",
        "bmad_dir": str(Path(bmad_dir).resolve()),
        "directories_removed": removed,
        "directories_not_found": not_found,
        "directories_preserved": preserved,
        "not_removed": not_removed,
        "files_removed_count": total_files,
        "backup": backup_info,
        "retired_removed": retired_removed,
        "retired_refused": retired_refused,
        "copies_removed": copies_removed,
        "copies_refused": copies_refused,
    }

    if args.skills_dir:
        result["safety_checks"] = {
            "skills_verified": True,
            "skills_dir": str(Path(args.skills_dir).resolve()),
            "verified_skills": verified_skills,
        }
    else:
        result["safety_checks"] = None

    print(json.dumps(result, indent=2))
    return 1 if not_removed else 0


if __name__ == "__main__":
    sys.exit(main())
