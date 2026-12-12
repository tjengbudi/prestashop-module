#!/usr/bin/env python3
"""Unit test untuk install-psm.py — install yang tak diam-diam membuang editan lokal.

Kontrak: (1) project baru -> semua file dipasang + manifest; (2) versi lama tak disentuh ->
diperbarui tanpa cadangan; (3) file diubah di project -> dicadangkan + patch, lalu ditimpa;
(4) tanpa manifest, file berbeda dianggap mungkin-editan -> dicadangkan; (5) file sisa
dilaporkan, --prune mencadangkan lalu menghapus; (6) --dry-run tak menulis; (7) input salah -> 2;
(8) repo checkout git: versi lama dari riwayat = diperbarui tanpa cadangan, editan sungguhan tetap
dicadangkan; `.analysis/` tak dipasang; sisa yang terbukti milik psm dihapus tanpa --prune.
Jalankan: python3 tests/test-install-psm.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "install-psm.py"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def fake_repo(root):
    repo = root / "repo"
    sk = repo / ".claude" / "skills" / "psm-x" / "scripts"
    sk.mkdir(parents=True)
    (sk / "run.py").write_text("print('v1')\n")
    (repo / ".claude" / "skills" / "psm-x" / "SKILL.md").write_text("# x v1\n")
    (repo / ".claude" / "skills" / "psm-x" / ".memlog.md").write_text("- (note) repo\n")
    (sk / "__pycache__").mkdir()
    (sk / "__pycache__" / "run.cpython.pyc").write_bytes(b"\0")
    shutil.copy(SCRIPT, repo / "install-psm.py")
    return repo


def run(repo, project, *extra):
    r = subprocess.run([sys.executable, str(repo / "install-psm.py"), "--project", str(project), *extra],
                       capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def backups(project):
    b = project / "_bmad-output" / "psm-skill-backup"
    return sorted(b.iterdir()) if b.is_dir() else []


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def history_cases():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, project = fake_repo(root), root / "proj"
        project.mkdir()
        sk = repo / ".claude" / "skills" / "psm-x"
        (sk / "old-name.md").write_text("dipindah nanti\n")
        (sk / ".analysis" / "2026-01-01").mkdir(parents=True)
        (sk / ".analysis" / "2026-01-01" / "report.md").write_text("laporan QA skill\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v1")
        skill = project / ".claude" / "skills" / "psm-x"
        # Project lama: dipasang `cp -r` v1 (tanpa manifest), termasuk .analysis.
        shutil.copytree(sk, skill, ignore=shutil.ignore_patterns("__pycache__"))
        (sk / "SKILL.md").write_text("# x v2\n")
        (sk / "old-name.md").unlink()
        (sk / "scripts" / "run.py").write_text("print('v2')\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v2")
        (skill / "scripts" / "run.py").write_text("print('v1')\nprint('fitur lokal')\n")
        (skill / "project-only.md").write_text("catatan project\n")

        rc, out, _ = run(repo, project, "--dry-run")
        ok &= check("dry-run riwayat: tak menulis apa pun",
                    rc == 0 and (skill / "old-name.md").exists() and backups(project) == [])
        rc, out, _ = run(repo, project)
        b = backups(project)
        patch = (b[0] / "local-changes.patch").read_text() if b else ""
        ok &= check("versi lama dari riwayat repo -> diperbarui TANPA cadangan, tak masuk patch",
                    (skill / "SKILL.md").read_text() == "# x v2\n" and "SKILL.md" not in patch
                    and "Versi lama dari repo" in out)
        ok &= check("editan sungguhan (bukan versi mana pun di riwayat) -> dicadangkan + patch",
                    len(b) == 1 and "+print('fitur lokal')" in patch
                    and "editan lokal" in out)
        ok &= check("sisa yang ada di riwayat repo (nama lama) -> dihapus tanpa --prune",
                    not (skill / "old-name.md").exists() and "Sisa install psm lama" in out)
        ok &= check("`.analysis/` tak masuk manifest, salinan lamanya dihapus + foldernya dibuang",
                    not (skill / ".analysis").exists()
                    and not any(".analysis" in k for k in json.loads(
                        (project / ".claude/skills/.psm-install-manifest.json").read_text())["files"]))
        ok &= check("file milik project (tak di riwayat) tetap dibiarkan tanpa --prune",
                    (skill / "project-only.md").exists() and "project-only.md" in out)
        # Clone dangkal: tetap jalan, tapi dicatat.
        shallow = root / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(shallow)],
                       check=True, capture_output=True)
        rc, out, _ = run(shallow, project, "--dry-run")
        ok &= check("clone dangkal: jalan + catatan minta clone penuh", rc == 0 and "dangkal" in out)
    return ok


def main():
    ok = True
    print("\n[install-psm]")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, project = fake_repo(root), root / "proj"
        project.mkdir()
        skill = project / ".claude" / "skills" / "psm-x"
        rc, out, _ = run(repo, project, "--dry-run")
        ok &= check("--dry-run: lapor, tak menulis", rc == 0 and "baru 3" in out and not skill.exists())
        rc, out, _ = run(repo, project)
        man = json.loads((project / ".claude" / "skills" / ".psm-install-manifest.json").read_text())
        ok &= check("project baru: 3 file dipasang (tanpa __pycache__), manifest tanpa memlog",
                    rc == 0 and (skill / "scripts" / "run.py").read_text() == "print('v1')\n"
                    and not (skill / "scripts" / "__pycache__").exists()
                    and sorted(man["files"]) == ["psm-x/SKILL.md", "psm-x/scripts/run.py"])
        rc, out, _ = run(repo, project)
        ok &= check("jalan ulang: semua sama, tanpa cadangan", "sama 2" in out and backups(project) == [])
        (skill / ".memlog.md").write_text("- (note) catatan agen di project\n")
        (skill / "scripts" / ".memlog.md").write_text("- (note) memlog sisa\n")

        (repo / ".claude/skills/psm-x/SKILL.md").write_text("# x v2\n")
        rc, out, _ = run(repo, project)
        ok &= check("versi lama tak disentuh -> diperbarui tanpa cadangan",
                    "diperbarui 1" in out and (skill / "SKILL.md").read_text() == "# x v2\n"
                    and backups(project) == [])

        (skill / "scripts" / "run.py").write_text("print('v1')\nprint('perbaikan agen')\n")
        (repo / ".claude/skills/psm-x/scripts/run.py").write_text("print('v2')\n")
        (skill / "scripts" / "sisa-lama.py").write_text("x\n")
        rc, out, _ = run(repo, project)
        b = backups(project)
        patch = (b[0] / "local-changes.patch").read_text() if b else ""
        ok &= check("diubah di project -> dicadangkan + patch, lalu ditimpa versi repo",
                    len(b) == 1 and (b[0] / "psm-x/scripts/run.py").read_text().endswith("perbaikan agen')\n")
                    and "+print('perbaikan agen')" in patch
                    and (skill / "scripts" / "run.py").read_text() == "print('v2')\n"
                    and "BERBEDA dari install terakhir" in out and "local-changes.patch" in out)
        ok &= check("file sisa dilaporkan, dibiarkan tanpa --prune",
                    "psm-x/scripts/sisa-lama.py" in out and (skill / "scripts" / "sisa-lama.py").exists())
        rc, out, _ = run(repo, project, "--prune")
        b = backups(project)
        ok &= check("--prune: file sisa dicadangkan lalu dihapus",
                    not (skill / "scripts" / "sisa-lama.py").exists()
                    and any((d / "psm-x/scripts/sisa-lama.py").is_file() for d in b))
        ok &= check("memlog skill milik project: tak ditimpa, tak di-prune, tak dicadangkan",
                    (skill / ".memlog.md").read_text() == "- (note) catatan agen di project\n"
                    and (skill / "scripts" / ".memlog.md").exists()
                    and not any((d / "psm-x/.memlog.md").exists() for d in b)
                    and "memlog project dipertahankan 1" in out)

        (project / "_bmad-output" / "psm-skill-patches").mkdir(parents=True)
        (project / "_bmad-output" / "psm-skill-patches" / "a.patch").write_text("x")
        (project / ".claude/skills/.psm-install-manifest.json").unlink()
        (skill / "SKILL.md").write_text("# x lama\n")
        rc, out, _ = run(repo, project)
        ok &= check("tanpa manifest: file berbeda dianggap mungkin-editan -> dicadangkan + catatan",
                    "belum ada manifest" in out and "berbeda-dari-install-terakhir 1" in out)
        ok &= check("patch tersimpan diingatkan", "psm-skill-patches" in out)

    ok &= history_cases()

    rc, _, err = run(Path(SCRIPT).parent, Path("/tmp/tak-ada-project-psm"))
    ok &= check("project tak ada -> exit 2", rc == 2 and "tak ada" in err)
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
