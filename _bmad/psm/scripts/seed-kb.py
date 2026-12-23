#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Isi knowledge base project (`_bmad/psm/memory/`) dari bibit yang dikirim module psm.

Bibit = folder `kb-seed/` di sebelah skrip ini (`tech/` dan `ecommerce/`). Tanpa skrip ini tiap
project membangun knowledge base yang sama lewat riset ulang. Tiap file bibit masuk tepat satu
golongan:

- `added`    belum ada di project -> disalin. File bibit yang dihapus di project juga disalin
             lagi: knowledge base yang berlubang membuat workflow menebak;
- `same`     isinya sama dengan bibit -> dibiarkan;
- `updated`  isinya = bibit yang terakhir disalin, bibit sekarang lebih baru -> diperbarui;
- `local`    isinya lain dari keduanya: diubah di project -> dibiarkan dan dilaporkan;
- `replaced` file `local` yang ditimpa karena `--replace` (semua, atau hanya `--only <file>`);
             versi project dicadangkan dulu ke `_bmad/.psm-kb-backup-<waktu>/`;
- `stale`    bibit INI lebih lama dari yang sudah diterima project untuk file itu (mis. salinan
             bibit di `_bmad/psm/scripts/` belum disegarkan `bmad setup`) -> tak ditimpa, juga
             dengan `--replace`: pembaruan hanya boleh maju.

`orphaned` = file yang dulu disalin dari bibit, tak disentuh, dan kini tak lagi dikirim module:
hanya dilaporkan. Hash bibit yang pernah diterima dicatat di `_bmad/psm/memory/.seed-manifest.json`;
file tanpa catatan (knowledge base buatan agen sebelum ada bibit) dianggap diubah di project.
Akhir baris CRLF/LF tak dihitung sebagai perubahan. File project di luar bibit (`projects/`,
`tech/js-libraries.md`, ...) tak pernah disentuh. Tiap file ditulis atomik, jadi aman diulang.

Pemakaian: uv run seed-kb.py --project-root /abs/path [--dry-run] [--replace [--only REL]...]
                             [--seed-dir DIR]
Output: JSON {"status": "seeded"|"up-to-date", "added", "updated", "same", "local", "replaced",
              "stale", "orphaned", "backup", "memory", "dry_run"}
Exit: 0 selesai; 1 gagal: catatan hash rusak atau file tak terbaca (tak ada yang ditulis), atau
penulisan terhenti di tengah (file yang sudah tertulis utuh; jalankan ulang untuk melanjutkan);
2 input salah (termasuk root tanpa `_bmad/`).
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

MANIFEST = ".seed-manifest.json"
BUCKETS = ("added", "updated", "same", "local", "replaced", "stale")


class Unsafe(Exception):
    """Knowledge base tak bisa ditulis tanpa risiko merusak isi project."""


def digest(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def seed_files(seed):
    return {p.relative_to(seed).as_posix(): p for p in sorted(seed.rglob("*.md")) if p.is_file()}


def load_manifest(path):
    """{rel: {"copied": hash bibit yang terakhir disalin | None, "seen": [hash bibit yang pernah
    diterima, terbaru di akhir]}}. File tak ada = kosong; file rusak = Unsafe, supaya file yang
    tak disentuh tak dilaporkan sebagai editan project."""
    if not path.exists():
        return {}
    try:
        files = json.loads(path.read_text(encoding="utf-8"))["files"]
        entries = {}
        for rel, entry in files.items():
            if isinstance(entry, str):  # format pertama: hanya hash yang terakhir disalin
                entry = {"copied": entry, "seen": [entry]}
            copied, seen = entry["copied"], list(entry["seen"])
            if not (copied is None or isinstance(copied, str)) or not all(isinstance(h, str) for h in seen):
                raise ValueError("isi entri bukan hash")
            entries[rel] = {"copied": copied, "seen": seen}
        return entries
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Unsafe(f"catatan hash {path} tak terbaca ({e}); perbaiki atau hapus file itu "
                     "(tanpa catatan, file yang berbeda dari bibit dianggap diubah di project)") from e


def plan(memory, seeds, replace, only):
    """Golongkan tiap file bibit dan susun catatan hash baru; tak menulis apa pun."""
    manifest = load_manifest(memory / MANIFEST)
    report = {k: [] for k in BUCKETS}
    recorded = {rel: {"copied": e["copied"], "seen": list(e["seen"])} for rel, e in manifest.items()}
    for rel, src in seeds.items():
        dst = memory / rel
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            raise Unsafe(f"{dst} bukan file biasa")
        for parent in dst.relative_to(memory).parents:
            if (memory / parent).is_symlink() or ((memory / parent).exists() and not (memory / parent).is_dir()):
                raise Unsafe(f"{memory / parent} bukan folder biasa")
        want = digest(src.read_bytes())
        entry = recorded.setdefault(rel, {"copied": None, "seen": []})
        stale = want in entry["seen"] and entry["seen"][-1] != want
        if not dst.exists():
            bucket = "added"
        else:
            have = digest(dst.read_bytes())
            if have == want:
                bucket = "same"
            elif entry["copied"] == have:
                bucket = "stale" if stale else "updated"
            elif replace and (not only or rel in only):
                bucket = "stale" if stale else "replaced"
            else:
                bucket = "local"
        report[bucket].append(rel)
        if bucket in ("added", "updated", "same", "replaced"):
            entry["copied"] = want
        if not stale and entry["seen"][-1:] != [want]:
            entry["seen"].append(want)
    orphaned = sorted(rel for rel, e in manifest.items() if rel not in seeds and (memory / rel).is_file()
                      and not (memory / rel).is_symlink() and digest((memory / rel).read_bytes()) == e["copied"])
    return report, orphaned, manifest, recorded


def write_atomic(path, data):
    """Tulis lewat file sementara lalu ganti nama: penulisan yang terputus tak meninggalkan file
    terpotong yang kelak dikira editan project."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description="Isi knowledge base psm dari bibit module.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True, help="Root project (berisi _bmad/)")
    ap.add_argument("--seed-dir", help="Folder bibit (default: kb-seed/ di sebelah skrip ini)")
    ap.add_argument("--dry-run", action="store_true", help="Hanya lapor, tak menulis")
    ap.add_argument("--replace", action="store_true",
                    help="Cadangkan lalu timpa file yang diubah di project")
    ap.add_argument("--only", action="append", default=[], metavar="REL",
                    help="Batasi --replace ke file ini (relatif ke memory/, mis. tech/hooks.md); boleh diulang")
    a = ap.parse_args(argv)
    root = Path(a.project_root)
    seed = Path(a.seed_dir) if a.seed_dir else Path(__file__).resolve().parent / "kb-seed"
    if not (root / "_bmad").is_dir():
        print(f"error: {root} bukan root project BMad (_bmad/ tak ada); jalankan /bmad setup psm dulu",
              file=sys.stderr)
        return 2
    seeds = seed_files(seed) if seed.is_dir() else {}
    if not seeds:
        print(f"error: bibit knowledge base tak ditemukan di {seed}", file=sys.stderr)
        return 2
    only = {Path(rel).as_posix() for rel in a.only}
    if only and not a.replace:
        print("error: --only hanya berlaku bersama --replace", file=sys.stderr)
        return 2
    if only - set(seeds):
        print(f"error: --only bukan file bibit: {', '.join(sorted(only - set(seeds)))}", file=sys.stderr)
        return 2
    memory = root / "_bmad" / "psm" / "memory"
    try:
        report, orphaned, manifest, recorded = plan(memory, seeds, a.replace, only)
    except (Unsafe, OSError) as e:
        print(f"error: {e}; tak ada yang ditulis", file=sys.stderr)
        return 1
    write = report["added"] + report["updated"] + report["replaced"]
    backup = None
    if not a.dry_run:
        try:
            if report["replaced"]:
                backup = root / "_bmad" / f".psm-kb-backup-{datetime.now():%Y%m%d-%H%M%S}"
                backup.mkdir(parents=True)
                (backup / ".gitignore").write_text("*\n", encoding="utf-8")
                for rel in report["replaced"]:
                    write_atomic(backup / rel, (memory / rel).read_bytes())
            for rel in write:
                write_atomic(memory / rel, seeds[rel].read_bytes())
            if recorded != manifest:
                write_atomic(memory / MANIFEST, (json.dumps(
                    {"files": dict(sorted(recorded.items()))}, indent=1) + "\n").encode("utf-8"))
        except OSError as e:
            print(f"error: knowledge base gagal ditulis: {e}; file yang sudah tertulis utuh, "
                  "jalankan ulang untuk melanjutkan", file=sys.stderr)
            return 1
    # ensure_ascii: path project bisa memuat huruf yang tak dikenal encoding stdout (pipe Windows).
    print(json.dumps({"status": "seeded" if write else "up-to-date", **report, "orphaned": orphaned,
                      "backup": str(backup) if backup else None, "memory": str(memory),
                      "dry_run": a.dry_run}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
