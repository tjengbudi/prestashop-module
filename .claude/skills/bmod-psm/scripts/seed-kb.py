#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Isi knowledge base project (`_bmad/psm/memory/`) dari bibit yang dikirim module psm.

Bibit = folder `kb-seed/` di sebelah skrip ini (`tech/` dan `ecommerce/`). Tanpa skrip ini tiap
project membangun knowledge base yang sama lewat riset ulang. Per file bibit:

- belum ada di project            -> disalin (`added`);
- isinya sama dengan bibit        -> dibiarkan (`same`);
- isinya = bibit yang terakhir disalin, bibit sekarang berbeda -> diperbarui (`updated`);
- isinya lain dari keduanya       -> diubah di project: dibiarkan dan dilaporkan (`local`).
  `--replace` mencadangkannya ke `_bmad/.psm-kb-backup-<waktu>/` lalu menimpanya (`replaced`).

Hash bibit yang terakhir disalin dicatat di `_bmad/psm/memory/.seed-manifest.json`; file tanpa
catatan (knowledge base buatan agen sebelum ada bibit) dianggap diubah di project. Akhir baris
CRLF/LF tak dihitung sebagai perubahan. File project di luar bibit (`projects/`,
`tech/js-libraries.md`, ...) tak pernah disentuh. Aman diulang.

Pemakaian: uv run seed-kb.py --project-root /abs/path [--dry-run] [--replace] [--seed-dir DIR]
Output: JSON {"status": "seeded"|"up-to-date", "added", "updated", "same", "local", "replaced",
              "backup", "memory", "dry_run"}
Exit: 0 selesai, 1 file tak bisa ditulis dengan aman (tak ada yang ditulis), 2 input salah.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

MANIFEST = ".seed-manifest.json"


class Unsafe(Exception):
    """Knowledge base tak bisa ditulis tanpa risiko merusak isi project."""


def digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def seed_files(seed):
    return {p.relative_to(seed).as_posix(): p for p in sorted(seed.rglob("*.md")) if p.is_file()}


def load_manifest(path):
    try:
        files = json.loads(path.read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return files if isinstance(files, dict) else {}


def plan(memory, seeds, replace):
    """Golongkan tiap file bibit; tak menulis apa pun."""
    manifest = load_manifest(memory / MANIFEST)
    report = {k: [] for k in ("added", "updated", "same", "local", "replaced")}
    for rel, src in seeds.items():
        dst = memory / rel
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise Unsafe(f"{dst} bukan file biasa")
        for parent in dst.relative_to(memory).parents:
            if (memory / parent).is_symlink() or ((memory / parent).exists() and not (memory / parent).is_dir()):
                raise Unsafe(f"{memory / parent} bukan folder biasa")
        if not dst.exists():
            report["added"].append(rel)
            continue
        have, want = digest(dst.read_bytes()), digest(src.read_bytes())
        if have == want:
            report["same"].append(rel)
        elif manifest.get(rel) == have:
            report["updated"].append(rel)
        else:
            report["replaced" if replace else "local"].append(rel)
    return report, manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description="Isi knowledge base psm dari bibit module.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True, help="Root project (berisi _bmad/)")
    ap.add_argument("--seed-dir", help="Folder bibit (default: kb-seed/ di sebelah skrip ini)")
    ap.add_argument("--dry-run", action="store_true", help="Hanya lapor, tak menulis")
    ap.add_argument("--replace", action="store_true",
                    help="Cadangkan lalu timpa file yang diubah di project")
    a = ap.parse_args(argv)
    root = Path(a.project_root)
    seed = Path(a.seed_dir) if a.seed_dir else Path(__file__).resolve().parent / "kb-seed"
    if not root.is_dir():
        print(f"error: {root} bukan folder", file=sys.stderr)
        return 2
    seeds = seed_files(seed) if seed.is_dir() else {}
    if not seeds:
        print(f"error: bibit knowledge base tak ditemukan di {seed}", file=sys.stderr)
        return 2
    memory = root / "_bmad" / "psm" / "memory"
    try:
        report, manifest = plan(memory, seeds, a.replace)
    except Unsafe as e:
        print(f"error: {e}; tak ada yang ditulis", file=sys.stderr)
        return 1
    write = report["added"] + report["updated"] + report["replaced"]
    backup = None
    if report["replaced"]:
        backup = root / "_bmad" / f".psm-kb-backup-{datetime.now():%Y%m%d-%H%M%S}"
    # Catatan hash: file yang kini sama dengan bibit ikut dicatat, supaya bibit berikutnya
    # memperbaruinya; file `local` tetap tanpa catatan baru.
    recorded = {**manifest, **{rel: digest(seeds[rel].read_bytes()) for rel in write + report["same"]}}
    if not a.dry_run:
        try:
            if backup:
                backup.mkdir(parents=True)
                (backup / ".gitignore").write_text("*\n", encoding="utf-8")
                for rel in report["replaced"]:
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    (backup / rel).write_bytes((memory / rel).read_bytes())
            for rel in write:
                (memory / rel).parent.mkdir(parents=True, exist_ok=True)
                (memory / rel).write_bytes(seeds[rel].read_bytes())
            if write or recorded != manifest:
                memory.mkdir(parents=True, exist_ok=True)
                (memory / MANIFEST).write_text(
                    json.dumps({"files": dict(sorted(recorded.items()))}, indent=1) + "\n", encoding="utf-8")
        except OSError as e:
            print(f"error: knowledge base gagal ditulis: {e}", file=sys.stderr)
            return 1
    print(json.dumps({"status": "seeded" if write else "up-to-date", **report,
                      "backup": str(backup) if backup else None, "memory": str(memory),
                      "dry_run": a.dry_run}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
