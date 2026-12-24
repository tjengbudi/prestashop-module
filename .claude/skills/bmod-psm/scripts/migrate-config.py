#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Pindahkan config psm format lama (1.x) ke config BMad v7, tanpa menanyakan ulang jawaban lama.

Sumber: section `psm` di `_bmad/config.yaml` (atau `_bmad/psm/config.yaml` dari installer BMad v6),
ditambah bahasa dan kata penjaga bahasa di root `config.yaml` / `config.user.yaml`.
Tujuan: `[modules.psm]` di `_bmad/config.toml` (tim) dan `_bmad/custom/config.user.toml` (pribadi).

- Hanya nilai yang berbeda dari default yang ditulis; setelan yang ditanyakan `bmad setup` (bahasa
  dan `ASKED_KEYS` lain di resolve-psm-config.py) selalu ditulis bila ada di config lama, supaya
  setup tak menanyakannya lagi.
- Nilai yang sudah diubah di config v7 (bukan default) menang atas nilai lama dan dilaporkan di `kept`.
- Sesudah itu sisa format lama dibuang: section `psm` di config.yaml, baris psm di module-help.csv,
  `_bmad/psm/config.yaml`, dan blok `psm:managed` di `_bmad/custom/config.toml` (blok itu menimpa
  config.toml, jadi nilai basinya akan menang).
- Semua file yang disentuh dicadangkan dulu ke `_bmad/.psm-config-backup-<waktu>/` (ber-.gitignore,
  karena bisa memuat setelan pribadi).
- Tanpa config lama: tak melakukan apa pun, jadi aman diulang.

Pemakaian: uv run migrate-config.py --project-root /abs/path [--dry-run]
Output: JSON {"status": "migrated"|"nothing-to-migrate", "moved", "kept", "unknown", "invalid",
              "removed", "backup"}
  unknown = key config lama (section psm atau file installer v6) yang tak dikenal psm 2.x;
  invalid = {key: nilai lama} yang tak bisa dipahami dan karena itu tak dipindahkan (default
            berlaku). Keduanya tetap ada di cadangan.
Exit: 0 selesai; 1 file tak bisa dibaca atau diubah dengan aman (tak ada yang ditulis), atau
penulisan terhenti di tengah (cadangan utuh, jalankan ulang untuk melanjutkan); 2 input salah.
"""
import argparse
import csv
import importlib.util
import io
import json
import re
import shutil
import sys
import tomllib
from datetime import datetime
from pathlib import Path

import yaml

TABLE = "[modules.psm]"
USER_KEYS = ("communication_language", "psm_language_guard_words")
LANGUAGE_KEYS = ("communication_language", "document_output_language")
# Metadata section lama, bukan setelan.
METADATA = {"name", "description", "version", "default_selected", "user_name", "project_name",
            "output_folder"}
BLOCK = re.compile(r"\n*^# psm:managed:start.*?^# psm:managed:end[^\n]*\n?", re.M | re.S)


class Unsafe(Exception):
    """File tak bisa diubah tanpa risiko merusak isinya."""


def load_resolver():
    path = Path(__file__).resolve().parent / "resolve-psm-config.py"
    spec = importlib.util.spec_from_file_location("resolve_psm_config", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(path):
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError) as e:
        raise Unsafe(f"{path}: tak terbaca: {e}") from None


def load_yaml(path):
    try:
        data = yaml.safe_load(read(path))
    except yaml.YAMLError as e:
        raise Unsafe(f"{path}: YAML tak terbaca: {e}") from None
    return data if isinstance(data, dict) else {}


def load_toml(text, path):
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise Unsafe(f"{path}: TOML tak terbaca: {e}") from None


def as_text(value):
    """Nilai YAML -> string, bentuk semua setelan psm di v7."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(str(v).strip() for v in value)
    return str(value)


def psm_table(data):
    modules = data.get("modules")
    table = modules.get("psm") if isinstance(modules, dict) else None
    return table if isinstance(table, dict) else {}


def set_values(text, values, path):
    """Tulis `values` ke tabel [modules.psm]; sisa file tetap persis. Hasilnya dibaca ulang."""
    if not values:
        return text
    want = load_toml(text, path)
    want.setdefault("modules", {}).setdefault("psm", {}).update(values)
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.split("#")[0].strip() == TABLE)
    except StopIteration:
        lines += ([""] if lines and lines[-1].strip() else []) + [TABLE]
        start = len(lines) - 1
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    body = lines[start + 1:end]
    for key, value in values.items():
        new = f"{key} = {json.dumps(value, ensure_ascii=False)}"
        at = next((i for i, ln in enumerate(body) if re.match(rf'\s*"?{re.escape(key)}"?\s*=', ln)), None)
        if at is None:
            last = max((i for i, ln in enumerate(body) if ln.strip()), default=-1)
            body.insert(last + 1, new)
        else:
            body[at] = new
    out = "\n".join(lines[:start + 1] + body + lines[end:]) + "\n"
    if load_toml(out, path) != want:
        raise Unsafe(f"{path}: {TABLE} ditulis dengan bentuk yang tak dikenali; pindahkan nilainya dengan tangan")
    return out


def drop_yaml_section(text, path):
    """Buang section top-level `psm:`; sisa file tetap persis. Hasilnya dibaca ulang."""
    want = {k: v for k, v in (yaml.safe_load(text) or {}).items() if k != "psm"}
    lines = text.splitlines(keepends=True)
    start = next((i for i, ln in enumerate(lines) if re.match(r"psm\s*:", ln)), None)
    if start is None:
        return text
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"[^\s#-]", lines[i])), len(lines))
    out = "".join(lines[:start] + lines[end:])
    if (yaml.safe_load(out) or {}) != want:
        raise Unsafe(f"{path}: section psm tak bisa dipisahkan dengan aman")
    return out


def drop_help_rows(text):
    rows = list(csv.reader(io.StringIO(text)))
    keep = [r for i, r in enumerate(rows) if i == 0 or not r or not (len(r) > 1 and r[1].startswith("psm-"))]
    if len(keep) == len(rows):
        return text
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(keep)
    return out.getvalue()


def plan(root, resolver):
    """({path: isi baru | None = hapus}, laporan). Tak menulis apa pun."""
    bmad = root / "_bmad"
    old, old_user, v6 = bmad / "config.yaml", bmad / "config.user.yaml", bmad / "psm" / "config.yaml"
    team, user, custom = bmad / "config.toml", bmad / "custom" / "config.user.toml", bmad / "custom" / "config.toml"
    help_csv = bmad / "module-help.csv"

    base, personal, v6_data = load_yaml(old), load_yaml(old_user), load_yaml(v6)
    section = base.get("psm") if isinstance(base.get("psm"), dict) else None
    custom_text = read(custom)
    if section is None and not v6_data and not BLOCK.search(custom_text):
        return {}, {"status": "nothing-to-migrate"}

    # Urutan menang: config.user.yaml > section psm > root config.yaml > config installer v6.
    legacy = {k: v for k, v in v6_data.items()}
    legacy.update({k: base[k] for k in LANGUAGE_KEYS if base.get(k) is not None})
    legacy.update(section or {})
    legacy.update({k: personal[k] for k in (*LANGUAGE_KEYS, "psm_language_guard_words")
                   if personal.get(k) is not None})
    legacy = {k: as_text(v) for k, v in legacy.items() if v is not None}
    invalid = {}
    if "psm_multistore_default" in legacy:
        parsed = resolver.parse_multistore(legacy["psm_multistore_default"])
        if parsed is None:  # dilaporkan, bukan diam-diam dijadikan default
            invalid["psm_multistore_default"] = legacy.pop("psm_multistore_default")
        else:
            legacy["psm_multistore_default"] = parsed

    texts = {team: read(team), user: read(user)}
    now = {path: psm_table(load_toml(text, path)) for path, text in texts.items()}
    writes, moved, kept = {team: {}, user: {}}, {}, {}
    for key, default in resolver.DEFAULTS.items():
        if key not in legacy or (legacy[key] == default and key not in resolver.ASKED_KEYS):
            continue
        path = user if key in USER_KEYS else team
        current = now[path].get(key)
        if current == legacy[key]:
            continue
        if current is not None and current != default:
            kept[key] = {"current": current, "old": legacy[key]}
            continue
        writes[path][key] = moved[key] = legacy[key]

    changes = {path: set_values(texts[path], values, path) for path, values in writes.items() if values}
    removed = []
    if section is not None or "psm" in base:
        changes[old] = drop_yaml_section(read(old), old)
        removed.append("_bmad/config.yaml: psm")
    if BLOCK.search(custom_text):
        changes[custom] = BLOCK.sub("\n", custom_text).lstrip("\n")
        load_toml(changes[custom], custom)
        removed.append("_bmad/custom/config.toml: psm:managed")
    if help_csv.is_file() and drop_help_rows(read(help_csv)) != read(help_csv):
        changes[help_csv] = drop_help_rows(read(help_csv))
        removed.append("_bmad/module-help.csv: psm-*")
    if v6.is_file():
        changes[v6] = None
        removed.append("_bmad/psm/config.yaml")
    # Kedua sumber dihitung: file installer v6 dihapus di bawah, jadi key-nya yang tak terbawa
    # harus terlihat di laporan.
    unknown = sorted(str(k) for k in {**v6_data, **(section or {})}
                     if k not in resolver.DEFAULTS and k not in METADATA)
    return changes, {"status": "migrated", "moved": moved, "kept": kept, "removed": removed,
                     "unknown": unknown, "invalid": invalid}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pindahkan config psm 1.x ke config BMad v7.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True, help="Root project (berisi _bmad/)")
    ap.add_argument("--dry-run", action="store_true", help="Hanya lapor, tak menulis")
    a = ap.parse_args(argv)
    root = Path(a.project_root).resolve()
    if "{project-root}" in a.project_root or not root.is_dir():
        print(f"error: --project-root bukan folder project: {a.project_root}", file=sys.stderr)
        return 2
    try:
        changes, report = plan(root, load_resolver())
    except Unsafe as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    try:
        if changes and not a.dry_run:
            report["backup"] = apply(root, changes)
    except OSError as e:
        print(f"error: penulisan terhenti di tengah: {e}; file asal ada di _bmad/.psm-config-backup-*, "
              "jalankan ulang untuk melanjutkan", file=sys.stderr)
        return 1
    # ensure_ascii: nilai config bisa memuat huruf yang tak dikenal encoding stdout (pipe Windows),
    # dan gagal mencetak sesudah semua file ditulis akan terbaca sebagai migrasi yang gagal.
    print(json.dumps({**report, "dry_run": a.dry_run}, indent=2))
    return 0


def apply(root, changes):
    """Cadangkan lalu tulis `changes`; mengembalikan path cadangan relatif ke root."""
    backup = root / "_bmad" / f".psm-config-backup-{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True)
    (backup / ".gitignore").write_text("*\n", encoding="utf-8")
    for path in changes:
        if path.is_file():
            dest = backup / path.relative_to(root / "_bmad")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    # Tujuan ditulis sebelum sumber dibuang: run yang terputus bisa diulang tanpa kehilangan nilai.
    for path, text in changes.items():
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            private_new = path.name == "config.user.toml" and not path.exists()
            # read() menormalkan akhiran baris; file CRLF ditulis kembali sebagai CRLF.
            crlf = path.exists() and b"\r\n" in path.read_bytes()
            path.write_text(text, encoding="utf-8", newline="\r\n" if crlf else "\n")
            if private_new:
                path.chmod(0o600)
    return backup.relative_to(root).as_posix()


if __name__ == "__main__":
    sys.exit(main())
