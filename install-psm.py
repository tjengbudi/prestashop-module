#!/usr/bin/env python3
"""Pasang / perbarui skill psm-* ke sebuah project TANPA diam-diam membuang editan lokal.

Pengganti `cp -r .../psm-* <project>/.claude/skills/`. `cp -r` menimpa tiap file tanpa
bertanya: perbaikan yang dibuat agen langsung di project (2026-12-08 di bankwire: aksi e2e dan
pengurasan cache harness Lapis 5) hilang, dan validasi merah berjam-jam karena harness. Skrip ini:

- menyalin file baru dan memperbarui file yang berbeda dari repo;
- MENCADANGKAN dulu setiap file project yang akan ditimpa padahal isinya bukan hasil install
  terakhir (diubah di project, atau belum ada manifest) ke
  `<project>/_bmad-output/psm-skill-backup/<waktu>/`, plus `local-changes.patch` (diff repo ->
  versi project) supaya editan itu bisa dibawa ke repo psm;
- membedakan "versi lama dari repo" dari editan lokal lewat riwayat git repo installer: file
  project yang isinya persis salah satu versi lama di riwayat repo cukup diperbarui (tanpa
  cadangan, tak masuk patch) — sehingga `local-changes.patch` hanya berisi editan yang memang
  belum pernah ada di repo, bukan ribuan baris versi lama yang menenggelamkannya;
- menghapus file sisa yang terbukti milik install sebelumnya (sha-nya = manifest, atau = versi
  di riwayat repo); file sisa lain hanya dilaporkan, `--prune` mencadangkan lalu menghapusnya;
- tidak memasang artefak pengembangan skill (`.analysis/` = laporan QA skill di repo ini, tak
  dibaca saat skill jalan);
- menulis manifest `<project>/.claude/skills/.psm-install-manifest.json` (sha256 tiap file yang
  dipasang), sehingga install berikutnya bisa membedakan "versi lama yang tak disentuh" (cukup
  diperbarui) dari "diubah di project" (dicadangkan + dilaporkan);
- membiarkan `.memlog.md` di folder skill: itu catatan agen di project (dipasang hanya bila
  belum ada, tak pernah ditimpa atau dihapus);
- mengingatkan bila ada patch tersimpan di `_bmad-output/psm-skill-patches/` yang belum masuk repo.

Pemakaian (dari mana saja) — clone PENUH, bukan --depth 1: riwayatnya dipakai untuk mengenali
versi lama (clone dangkal tetap jalan, tapi tiap file berbeda dianggap mungkin-editan):
  git clone https://github.com/tjengbudi/prestashop-module /tmp/psm-installer
  python3 /tmp/psm-installer/install-psm.py --project /path/ke/project [--dry-run] [--prune]
  rm -rf /tmp/psm-installer

Exit: 0 selesai (atau dry-run), 2 input salah.
"""
import argparse
import difflib
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_SKILLS = Path(__file__).resolve().parent / ".claude" / "skills"
MANIFEST = ".psm-install-manifest.json"
# Tak pernah dipasang: cache Python, dan `.analysis/` (laporan QA pengembangan skill — ±9 MB,
# lebih dari separuh file psm, tak dibaca skill saat jalan).
SKIP_PARTS = {"__pycache__", ".analysis"}
# Milik project, bukan repo: memlog skill diisi agen di project (catatan bug skrip, keputusan).
# Dipasang hanya bila belum ada; tak pernah ditimpa, tak pernah di-prune.
PROJECT_OWNED = {".memlog.md"}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_under(root, skip=SKIP_PARTS):
    """{relpath (str, relatif ke .claude/skills): Path} untuk tiap file psm-*.

    Sisi project memakai skip yang lebih sempit (hanya `__pycache__`): salinan `.analysis/`
    dari install lama harus TERLIHAT supaya bisa dikenali sebagai sisa dan dibuang.
    """
    out = {}
    for skill in sorted(root.glob("psm-*")):
        if not skill.is_dir():
            continue
        for f in skill.rglob("*"):
            if f.is_file() and not (skip & set(f.relative_to(root).parts)):
                out[f.relative_to(root).as_posix()] = f
    return out


def git_blob_sha(path):
    """sha1 objek blob git untuk isi file (= `git hash-object`)."""
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def repo_history(repo_root):
    """({relpath: {blob sha1}}, catatan) — semua versi file skill di riwayat git repo.

    relpath relatif ke `.claude/skills`, sama dengan kunci files_under. ({}, catatan) bila
    repo bukan checkout git; clone dangkal tetap dipakai tapi dicatat: ia hanya tahu versi
    terakhir, jadi versi lama di project terbaca sebagai mungkin-editan.
    """
    def git(*args):
        return subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True, text=True)
    try:
        cp = git("rev-list", "--all", "--objects", "--", ".claude/skills")
    except OSError:
        return {}, "git tak tersedia — versi lama tak bisa dikenali, file berbeda dianggap mungkin-editan"
    if cp.returncode != 0:
        return {}, "installer bukan checkout git — versi lama tak bisa dikenali"
    hist = {}
    prefix = ".claude/skills/"
    for line in cp.stdout.splitlines():
        sha, _, path = line.partition(" ")
        if path.startswith(prefix):
            hist.setdefault(path[len(prefix):], set()).add(sha)
    note = None
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        note = ("installer dari clone dangkal — hanya versi terakhir yang dikenali; clone penuh"
                " supaya versi lama di project tak terbaca sebagai editan")
    return hist, note


def diff_text(repo_file, project_file, rel):
    try:
        a = repo_file.read_text(encoding="utf-8").splitlines(keepends=True) if repo_file else []
        b = project_file.read_text(encoding="utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return f"# {rel}: berkas biner berbeda (lihat salinan cadangan)\n"
    return "".join(difflib.unified_diff(a, b, f"repo/{rel}", f"project/{rel}"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pasang skill psm-* ke project dengan cadangan editan lokal.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True, help="folder project (yang berisi .claude/ atau _bmad/)")
    ap.add_argument("--dry-run", action="store_true", help="hanya lapor, tak menulis apa pun")
    ap.add_argument("--prune", action="store_true", help="cadangkan lalu hapus file psm-* yang tak ada di repo")
    a = ap.parse_args(argv)

    project = Path(a.project).resolve()
    if not project.is_dir():
        print(f"error: folder project tak ada: {project}", file=sys.stderr)
        return 2
    if not REPO_SKILLS.is_dir():
        print(f"error: skill psm tak ditemukan di repo: {REPO_SKILLS}", file=sys.stderr)
        return 2
    target = project / ".claude" / "skills"
    manifest_path = target / MANIFEST
    manifest = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8")).get("files", {})
        except (json.JSONDecodeError, AttributeError):
            manifest = {}
    repo, current = files_under(REPO_SKILLS), files_under(target, {"__pycache__"}) if target.is_dir() else {}
    history, history_note = repo_history(REPO_SKILLS.parent.parent)

    def known_old(rel):
        """Isi file project = salah satu versi `rel` di riwayat repo (bukan editan lokal)."""
        return git_blob_sha(target / rel) in history.get(rel, ())

    added, updated, same, modified, kept, stale = [], [], [], [], [], []
    for rel, src in repo.items():
        dst = target / rel
        if not dst.is_file():
            added.append(rel)
        elif Path(rel).name in PROJECT_OWNED:
            kept.append(rel)
        elif sha256(dst) == sha256(src):
            same.append(rel)
        elif manifest.get(rel) == sha256(dst):
            updated.append(rel)  # versi install lama, tak disentuh di project
        elif known_old(rel):
            stale.append(rel)  # versi lama dari repo (mis. dipasang tanpa manifest) — bukan editan
        else:
            modified.append(rel)  # diubah di project, atau asal-usulnya tak diketahui
    leftovers = sorted(rel for rel in current if rel not in repo and Path(rel).name not in PROJECT_OWNED)
    # Sisa yang terbukti milik psm (dipasang install lama apa adanya, atau versi di riwayat repo)
    # dihapus tanpa cadangan: isinya bisa diambil lagi dari repo, jadi tak ada yang hilang.
    retired = [rel for rel in leftovers
               if manifest.get(rel) == sha256(target / rel) or known_old(rel)]
    orphans = [rel for rel in leftovers if rel not in retired]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = project / "_bmad-output" / "psm-skill-backup" / stamp
    to_backup = modified + (orphans if a.prune else [])
    if to_backup and not a.dry_run:
        backup.mkdir(parents=True, exist_ok=True)
        patch = []
        for rel in to_backup:
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target / rel, dest)
            patch.append(diff_text(repo.get(rel), target / rel, rel))
        (backup / "local-changes.patch").write_text("".join(patch), encoding="utf-8")
    if not a.dry_run:
        for rel in added + updated + stale + modified:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo[rel], dst)
        for rel in retired + (orphans if a.prune else []):
            (target / rel).unlink()
        for rel in retired + (orphans if a.prune else []):
            # Folder yang jadi kosong karena penghapusan ini ikut dibuang (mis. `.analysis/`).
            d = (target / rel).parent
            while d != target and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
        target.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps({
            "installed_at": datetime.now().isoformat(timespec="seconds"),
            "files": {rel: sha256(src) for rel, src in repo.items()
                      if Path(rel).name not in PROJECT_OWNED}}, indent=1) + "\n", encoding="utf-8")

    def show(title, items, limit=40):
        if not items:
            return
        print(f"\n{title} ({len(items)}):")
        for rel in items[:limit]:
            print(f"  {rel}")
        if len(items) > limit:
            print(f"  ... dan {len(items) - limit} lagi")

    mode = "DRY-RUN (tak ada yang ditulis)" if a.dry_run else "selesai"
    print(f"install psm ke {project}: {mode}")
    print(f"baru {len(added)} · diperbarui {len(updated) + len(stale)} · sama {len(same)} · "
          f"berbeda-dari-install-terakhir {len(modified)} · sisa-psm-dihapus {len(retired)} · "
          f"hanya-di-project {len(orphans)} · memlog project dipertahankan {len(kept)}")
    if history_note:
        print(f"catatan: {history_note}")
    show("Versi lama dari repo (dikenali lewat riwayat git) — diperbarui tanpa cadangan", stale)
    show("Sisa install psm lama — " + ("akan dihapus" if a.dry_run else "dihapus")
         + " (isinya ada di repo)", retired, limit=10)
    show("BERBEDA dari install terakhir — " + ("akan dicadangkan lalu ditimpa" if a.dry_run else
         f"dicadangkan ke {backup.relative_to(project)} lalu ditimpa"), modified)
    if modified and not manifest and not history:
        print("  (belum ada manifest install dan riwayat repo tak tersedia: perbedaan bisa editan"
              " lokal ATAU versi lama yang tak disentuh — periksa local-changes.patch)")
    elif modified:
        print("  (isinya bukan versi mana pun di riwayat repo: editan lokal — bawa yang masih perlu"
              " ke repo psm SEBELUM dipakai, kalau tidak fiturnya hilang di project ini)")
    show("Hanya ada di project, tidak di repo" + (" — dicadangkan lalu dihapus" if a.prune else
         " — dibiarkan (pakai --prune untuk mencadangkan + menghapus)"), orphans)
    patches = project / "_bmad-output" / "psm-skill-patches"
    if patches.is_dir() and any(patches.iterdir()):
        print(f"\nIngat: ada patch skill tersimpan di {patches.relative_to(project)} — pastikan sudah"
              " masuk repo psm; kalau belum, perubahan yang dicatatnya ikut tertimpa install ini"
              " (salinannya tetap ada di folder cadangan).")
    if modified and not a.dry_run:
        print(f"\nBawa editan yang masih perlu ke repo psm: {backup.relative_to(project)}/local-changes.patch")
    return 0


if __name__ == "__main__":
    sys.exit(main())
