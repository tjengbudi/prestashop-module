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
- melaporkan file yang hanya ada di project (sisa versi lama); `--prune` mencadangkan lalu
  menghapusnya;
- menulis manifest `<project>/.claude/skills/.psm-install-manifest.json` (sha256 tiap file yang
  dipasang), sehingga install berikutnya bisa membedakan "versi lama yang tak disentuh" (cukup
  diperbarui) dari "diubah di project" (dicadangkan + dilaporkan);
- membiarkan `.memlog.md` di folder skill: itu catatan agen di project (dipasang hanya bila
  belum ada, tak pernah ditimpa atau dihapus);
- mengingatkan bila ada patch tersimpan di `_bmad-output/psm-skill-patches/` yang belum masuk repo.

Pemakaian (dari mana saja):
  git clone --depth 1 https://github.com/tjengbudi/prestashop-module /tmp/psm-installer
  python3 /tmp/psm-installer/install-psm.py --project /path/ke/project [--dry-run] [--prune]
  rm -rf /tmp/psm-installer

Exit: 0 selesai (atau dry-run), 2 input salah.
"""
import argparse
import difflib
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

REPO_SKILLS = Path(__file__).resolve().parent / ".claude" / "skills"
MANIFEST = ".psm-install-manifest.json"
SKIP_PARTS = {"__pycache__"}
# Milik project, bukan repo: memlog skill diisi agen di project (catatan bug skrip, keputusan).
# Dipasang hanya bila belum ada; tak pernah ditimpa, tak pernah di-prune.
PROJECT_OWNED = {".memlog.md"}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_under(root):
    """{relpath (str, relatif ke .claude/skills): Path} untuk tiap file psm-*."""
    out = {}
    for skill in sorted(root.glob("psm-*")):
        if not skill.is_dir():
            continue
        for f in skill.rglob("*"):
            if f.is_file() and not (SKIP_PARTS & set(f.relative_to(root).parts)):
                out[f.relative_to(root).as_posix()] = f
    return out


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
    repo, current = files_under(REPO_SKILLS), files_under(target) if target.is_dir() else {}

    added, updated, same, modified, kept = [], [], [], [], []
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
        else:
            modified.append(rel)  # diubah di project, atau asal-usulnya tak diketahui (tanpa manifest)
    orphans = sorted(rel for rel in current if rel not in repo and Path(rel).name not in PROJECT_OWNED)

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
        for rel in added + updated + modified:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo[rel], dst)
        if a.prune:
            for rel in orphans:
                (target / rel).unlink()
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
    print(f"baru {len(added)} · diperbarui {len(updated)} · sama {len(same)} · "
          f"berbeda-dari-install-terakhir {len(modified)} · hanya-di-project {len(orphans)} · "
          f"memlog project dipertahankan {len(kept)}")
    show("BERBEDA dari install terakhir — " + ("akan dicadangkan lalu ditimpa" if a.dry_run else
         f"dicadangkan ke {backup.relative_to(project)} lalu ditimpa"), modified)
    if modified and not manifest:
        print("  (belum ada manifest install: perbedaan bisa editan lokal ATAU versi lama yang tak"
              " disentuh — periksa local-changes.patch)")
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
