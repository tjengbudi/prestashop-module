#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Unit test untuk cleanup-legacy.py — deteksi skill, verifikasi aman, hapus dir.

Jalankan: uv run scripts/tests/test-cleanup-legacy.py
Exit 0 = semua lolos, 1 = ada yang gagal.
"""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
from pathlib import Path

MOD_PATH = Path(__file__).resolve().parent.parent / "cleanup-legacy.py"
spec = importlib.util.spec_from_file_location("cleanup_legacy", MOD_PATH)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

_fail = []


def check(name, cond):
    print(f"  {'ok' if cond else 'FAIL'}: {name}")
    if not cond:
        _fail.append(name)


def expect_exit(fn, code=1):
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            fn()
        return False
    except SystemExit as e:
        return e.code == code


def _mkskill(base, name):
    d = Path(base) / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text("x", encoding="utf-8")
    return d


def test_find_skill_dirs():
    with tempfile.TemporaryDirectory() as td:
        _mkskill(td, "pkg/skill-a")
        _mkskill(td, "pkg/nested/skill-b")
        (Path(td) / "pkg" / "not-a-skill").mkdir(parents=True)
        found = mod.find_skill_dirs(str(Path(td) / "pkg"))
        check("temukan dir berisi SKILL.md", found == ["skill-a", "skill-b"])
        check("dir tanpa SKILL.md tak dihitung", "not-a-skill" not in found)
        check("base tak ada -> list kosong", mod.find_skill_dirs(str(Path(td) / "ghost")) == [])


def test_verify_skills_installed():
    with tempfile.TemporaryDirectory() as td:
        bmad = Path(td) / "_bmad"
        _mkskill(bmad, "psm/skill-a")          # legacy copy under module dir
        (bmad / "_config").mkdir(parents=True)  # dir tanpa skill (di-skip)
        skills = Path(td) / "skills"
        (skills / "skill-a").mkdir(parents=True)  # terinstal
        verified = mod.verify_skills_installed(str(bmad), ["psm", "_config"], str(skills))
        check("skill terinstal -> terverifikasi", verified == ["skill-a"])
        # skill TAK terinstal -> exit 2 (galat validasi, blokir penghapusan; exit 1 = not_removed)
        skills_empty = Path(td) / "skills-empty"
        skills_empty.mkdir()
        check("skill hilang di installed -> exit 2",
              expect_exit(lambda: mod.verify_skills_installed(str(bmad), ["psm"], str(skills_empty)), 2))


def test_cleanup_directories():
    with tempfile.TemporaryDirectory() as td:
        bmad = Path(td) / "_bmad"
        (bmad / "psm").mkdir(parents=True)
        (bmad / "psm" / "f.txt").write_text("x", encoding="utf-8")
        (bmad / "psm" / "sub").mkdir()
        (bmad / "psm" / "sub" / "g.txt").write_text("y", encoding="utf-8")
        removed, not_found, total, preserved, not_removed = mod.cleanup_directories(
            str(bmad), ["psm", "absent"])
        check("dir ada dihapus", removed == ["psm"] and not (bmad / "psm").exists())
        check("dir tak ada -> not_found", not_found == ["absent"])
        check("hitung file rekursif benar", total == 2)
        check("tanpa --preserve -> preserved kosong", preserved == [])
        check("tanpa kegagalan -> not_removed kosong", not_removed == [])


def test_cleanup_preserve():
    with tempfile.TemporaryDirectory() as td:
        bmad = Path(td) / "_bmad"
        mem = bmad / "psm" / "memory" / "tech"
        mem.mkdir(parents=True)
        (mem / "kb.md").write_text("seeded", encoding="utf-8")
        (bmad / "psm" / "pkg.txt").write_text("x", encoding="utf-8")
        (bmad / "psm" / "skills").mkdir()
        (bmad / "psm" / "skills" / "s.md").write_text("y", encoding="utf-8")
        (bmad / "core").mkdir()
        (bmad / "core" / "c.txt").write_text("z", encoding="utf-8")
        removed, _, total, preserved, _ = mod.cleanup_directories(
            str(bmad), ["psm", "core"], preserve=["memory"]
        )
        check("subtree preserve selamat + isinya utuh",
              (mem / "kb.md").read_text(encoding="utf-8") == "seeded")
        check("sekitar preserve dihapus",
              not (bmad / "psm" / "pkg.txt").exists() and not (bmad / "psm" / "skills").exists())
        check("dir ber-preserve dilaporkan preserved, bukan removed",
              removed == ["core"] and len(preserved) == 1 and preserved[0]["directory"] == "psm")
        check("dir tanpa subtree preserve tetap dihapus penuh", not (bmad / "core").exists())
        check("hitung file terhapus benar (pkg+skills+core, kb selamat)", total == 3)
        # idempoten: run kedua — psm kini hanya berisi memory/
        _, _, total2, preserved2, _ = mod.cleanup_directories(
            str(bmad), ["psm", "core"], preserve=["memory"]
        )
        check("run kedua: preserve tetap, nol file terhapus",
              total2 == 0 and (mem / "kb.md").exists() and preserved2[0]["directory"] == "psm")


def test_cleanup_not_removed():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("  SKIP: chmod tak memblok root")
        return
    with tempfile.TemporaryDirectory() as td:
        bmad = Path(td) / "_bmad"
        (bmad / "psm").mkdir(parents=True)
        (bmad / "core").mkdir()
        blocker = bmad / "psm" / "locked"
        blocker.mkdir()
        (blocker / "f.txt").write_text("x", encoding="utf-8")
        blocker.chmod(0o500)  # tak bisa unlink isi -> rmtree gagal
        try:
            removed, _, _, _, not_removed = mod.cleanup_directories(
                str(bmad), ["psm", "core"])
        finally:
            blocker.chmod(0o700)
        check("gagal hapus tak mengabort run -> tercatat di not_removed",
              len(not_removed) == 1 and not_removed[0]["directory"] == "psm")
        check("direktori lain tetap terhapus", removed == ["core"] and not (bmad / "core").exists())


def test_backup_directories():
    with tempfile.TemporaryDirectory() as td:
        bmad = Path(td) / "_bmad"
        mem = bmad / "psm" / "memory"
        mem.mkdir(parents=True)
        (mem / "kb.md").write_text("seeded", encoding="utf-8")
        info = mod.backup_directories(str(bmad), ["psm", "absent"])
        check("hanya direktori yang ada yang dibackup", info["directories"] == ["psm"])
        copy = Path(info["path"]) / "psm" / "memory" / "kb.md"
        check("isi backup utuh", copy.read_text(encoding="utf-8") == "seeded")
        check("jumlah file backup benar", info["files_backed_up"] == 1)
        check("backup di bawah _bmad/ dgn cap waktu",
              Path(info["path"]).parent == bmad and Path(info["path"]).name.startswith(".psm-cleanup-backup-"))
        info2 = mod.backup_directories(str(bmad), ["absent"])
        check("tak ada yang dihapus -> tanpa backup", info2["path"] is None)
        info3 = mod.backup_directories(str(bmad), ["psm"], preserve=["memory"])
        check("isi direktori seluruhnya preserve -> tanpa backup", info3["path"] is None)


def test_remove_retired():
    with tempfile.TemporaryDirectory() as td:
        skills = Path(td) / "skills"
        old = _mkskill(skills, "psm-old-name")
        (old / "extra.txt").write_text("x", encoding="utf-8")
        other = _mkskill(skills, "bmad-agent-pm")
        removed, refused = mod.remove_retired(
            str(skills), "psm",
            ["psm-old-name", "bmad-agent-pm", "psm-ghost", "psm", "../escape"])
        check("retired terhapus beserta isi", not old.exists())
        check("jumlah file terhapus benar",
              len(removed) == 1 and removed[0]["files_removed_count"] == 2)
        check("skill di luar prefiks module ditolak",
              any(r["target"] == "bmad-agent-pm" for r in refused) and other.exists())
        check("nama tanpa prefiks / berisi path ditolak",
              any(r["target"] == "psm" for r in refused)
              and any(r["target"] == "../escape" for r in refused))
        check("sudah hilang -> idempoten, bukan refused",
              not any(r["target"] == "psm-ghost" for r in refused))
        removed2, _ = mod.remove_retired(str(skills), "psm", ["psm-old-name"])
        check("run kedua nol", removed2 == [])
        again = _mkskill(skills, "psm-older")
        (again / "patch.txt").write_text("lokal", encoding="utf-8")
        removed3, _ = mod.remove_retired(str(skills), "psm", ["psm-older"], backup_root=Path(td) / "bk")
        check("retired dicadangkan dulu (skill terpasang bisa berisi patch lokal)",
              removed3 and Path(removed3[0]["backup"], "patch.txt").read_text(encoding="utf-8") == "lokal")


def test_remove_copies():
    with tempfile.TemporaryDirectory() as td:
        project = Path(td) / "project-skills"
        keeper = _mkskill(project, "psm-validate")
        dup = _mkskill(Path(td) / "global", "psm-validate")
        (dup / "assets").mkdir()
        (dup / "assets" / "a.json").write_text("{}", encoding="utf-8")
        notskill = Path(td) / "notes"
        notskill.mkdir()
        (notskill / "x.md").write_text("x", encoding="utf-8")
        removed, refused = mod.remove_copies(
            [str(dup), str(notskill), str(Path(td) / "ghost")], "psm", str(project),
            backup_root=Path(td) / "bk")
        check("salinan ganda terhapus beserta isi, salinan project tetap",
              not dup.exists() and keeper.exists() and len(removed) == 1
              and removed[0]["files_removed_count"] == 2)
        check("salinan ganda dicadangkan dulu",
              Path(removed[0]["backup"], "assets", "a.json").is_file())
        check("folder tanpa SKILL.md ditolak",
              any(r["target"] == str(notskill) for r in refused))
        check("path tak ada ditolak", any("ghost" in r["target"] for r in refused))

        # symlinked skills folder (mis. .agents/skills -> .claude/skills): bukan duplikat sungguhan
        link = Path(td) / "agents-skills"
        link.symlink_to(project, target_is_directory=True)
        removed, refused = mod.remove_copies([str(link / "psm-validate")], "psm", str(project))
        check("lewat symlink -> ditolak, satu-satunya salinan selamat",
              removed == [] and refused and keeper.exists())
        removed, refused = mod.remove_copies([str(keeper)], "psm", str(project))
        check("salinan project sendiri -> ditolak", removed == [] and keeper.exists())
        lone = _mkskill(Path(td) / "global2", "psm-plan")
        removed, refused = mod.remove_copies([str(lone)], "psm", str(project))
        check("tak ada salinan project yang tersisa -> ditolak", removed == [] and lone.exists())
        other = _mkskill(Path(td) / "global3", "bmad-help")
        removed, refused = mod.remove_copies([str(other)], "psm", str(project))
        check("di luar prefiks module -> ditolak", removed == [] and other.exists())
        removed, refused = mod.remove_copies([str(lone)], "psm", None)
        check("tanpa --skills-dir -> ditolak", removed == [] and lone.exists())


def test_reject_unresolved_paths():
    check("{project-root} di path arg -> exit 2",
          expect_exit(lambda: mod.reject_unresolved_paths([("--bmad-dir", "{project-root}/_bmad")]), 2))
    ok = True
    try:
        mod.reject_unresolved_paths([("--bmad-dir", "/abs/_bmad"), ("--skills-dir", None)])
    except SystemExit:
        ok = False
    check("path teresolusi/None -> tak exit", ok)


def main():
    for t in (test_find_skill_dirs, test_verify_skills_installed, test_cleanup_directories,
              test_cleanup_preserve, test_cleanup_not_removed, test_backup_directories,
              test_remove_retired, test_remove_copies, test_reject_unresolved_paths):
        print(f"{t.__name__}:")
        t()
    print("\n" + (f"{len(_fail)} GAGAL" if _fail else "SEMUA TEST LOLOS"))
    return 1 if _fail else 0


if __name__ == "__main__":
    sys.exit(main())
