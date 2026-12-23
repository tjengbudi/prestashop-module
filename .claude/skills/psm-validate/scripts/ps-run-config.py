#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Tulis salinan config run psm-validate (`<cfg>`) dari config project, dan hanya dari situ.

`<cfg>` adalah JSON yang diteruskan sebagai `--config` ke plan, tiap lapis, wrap-up dan agregat.
Dulu orkestrator menulisnya dengan tangan: menyimpan keluaran resolver "bila belum ada" (file
lama berisi tiga versi terpakai terus sesudah project dipersempit ke 9.1), menulis `{}` saat
resolver tak ada (default skrip = tiga versi), dan di mode headless menimpa versinya dengan
versi pemanggil. Skrip ini menggantikan ketiganya:

- config selalu di-resolve ulang lewat `_bmad/psm/scripts/resolve-psm-config.py` project;
  resolver tak ada atau gagal (config rusak, config psm lama belum dipindah) = berhenti, tak
  pernah jatuh ke default;
- `--versions` / `--browsers` hanya boleh MENYEMPITKAN `psm_target_versions` / `psm_e2e_browsers`
  project (cakupan pemanggil headless);
- `psm_e2e_canary` yang selnya jatuh di luar versi × browser run dikosongkan (canary default),
  dan nilai yang dibuang dilaporkan di `canary_cleared`;
- `--confirmed-by <skill>` mengizinkan `--versions` di luar config project, dan mencatatnya di
  `<cfg>` (`psm_target_versions_confirmed_by`). Hanya untuk psm-cross-version, yang butuh minimal
  dua versi, sesudah pengguna menyetujui versinya untuk run itu. Tanpa tanda ini plan dan
  ps-run-layer menolak `<cfg>` yang versinya melebar dari config project.

Pemakaian:
  uv run ps-run-config.py --project-root /abs/project                      # <psm_reports_dir>/psm-config.json
  uv run ps-run-config.py --project-root ... --out <file> --versions 9.1 --browsers chromium
  uv run ps-run-config.py --project-root ... --out <file> --versions 8.1,9.1 --confirmed-by psm-cross-version

Output: JSON {"config": path, "psm_target_versions", "psm_e2e_browsers", "project_target_versions",
              "confirmed_by": skill|null, "canary_cleared": str|null, "warnings": [str]}
Exit: 0 ditulis; 1 config project tak bisa di-resolve (tak ada yang ditulis); 2 input salah
(tak ada yang ditulis).
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CONFIG_BASENAME = "psm-config.json"
CONFIRMED_BY_KEY = "psm_target_versions_confirmed_by"
PROJECT_VERSIONS_KEY = "psm_target_versions_project"
# Field keadaan resolver: bukan setelan, tak ikut ke <cfg>.
STATE_KEYS = ("kb_seed", "warnings", "legacy_config_pending", "config_missing")
_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")


def items(raw):
    return [x.strip() for x in str(raw or "").split(",") if x.strip()]


def resolve_project(root):
    """Config project ter-resolve -> dict, atau (None, alasan)."""
    resolver = root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
    if not resolver.is_file():
        return None, (f"resolver config psm tak ada: {resolver} — module psm belum disiapkan di "
                      "project ini; jalankan /bmad setup psm")
    cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(root)],
                        capture_output=True, text=True)
    if cp.returncode != 0:
        return None, cp.stderr.strip() or f"resolver exit {cp.returncode}"
    try:
        data = json.loads(cp.stdout)
    except ValueError as e:
        return None, f"keluaran resolver bukan JSON: {e}"
    if not isinstance(data, dict) or not items(data.get("psm_target_versions")):
        return None, "keluaran resolver tak memuat psm_target_versions"
    return data, None


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description="Tulis <cfg> psm-validate dari config project.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project-root", required=True, help="Root project (berisi _bmad/)")
    ap.add_argument("--out", help=f"File tujuan (default: <psm_reports_dir>/{CONFIG_BASENAME})")
    ap.add_argument("--versions", help="Cakupan versi run ini, dipisah koma; harus bagian dari "
                    "psm_target_versions project kecuali dengan --confirmed-by")
    ap.add_argument("--browsers", help="Cakupan browser run ini, dipisah koma; harus bagian dari "
                    "psm_e2e_browsers project")
    ap.add_argument("--confirmed-by", metavar="SKILL",
                    help="Pengguna menyetujui --versions di luar config project untuk run ini; "
                    "nama skill yang menanyakannya (hanya psm-cross-version)")
    a = ap.parse_args(argv)
    if "{project-root}" in a.project_root or "{project-root}" in (a.out or ""):
        print("error: token '{project-root}' belum diresolve", file=sys.stderr)
        return 2
    root = Path(a.project_root).resolve()
    cfg, why = resolve_project(root)
    if cfg is None:
        print(f"error: config project tak bisa di-resolve: {why}", file=sys.stderr)
        return 1
    warnings = list(cfg.get("warnings") or [])
    project_versions = items(cfg["psm_target_versions"])
    project_browsers = items(cfg.get("psm_e2e_browsers"))

    confirmed = (a.confirmed_by or "").strip() or None
    if confirmed and not a.versions:
        print("error: --confirmed-by hanya berlaku bersama --versions", file=sys.stderr)
        return 2
    if a.versions is not None:
        versions = items(a.versions)
        bad = [v for v in versions if not _VERSION_RE.match(v)]
        if not versions or bad or len(set(versions)) != len(versions):
            print(f"error: --versions tak sah: {a.versions!r}", file=sys.stderr)
            return 2
        outside = [v for v in versions if v not in project_versions]
        if outside and not confirmed:
            print(f"error: --versions {', '.join(outside)} di luar psm_target_versions project "
                  f"({', '.join(project_versions)}). Versi target hanya berasal dari config project; "
                  "ubah di sana, atau jalankan untuk versi yang terkonfigurasi", file=sys.stderr)
            return 2
        cfg["psm_target_versions"] = ",".join(versions)
        if outside:
            cfg[CONFIRMED_BY_KEY] = confirmed
            cfg[PROJECT_VERSIONS_KEY] = ",".join(project_versions)
        else:
            confirmed = None  # penyempitan tak butuh persetujuan; jangan menandai salinannya
    if a.browsers is not None:
        browsers = items(a.browsers)
        outside = [b for b in browsers if b not in project_browsers]
        if not browsers or outside:
            print(f"error: --browsers {a.browsers!r} harus bagian dari psm_e2e_browsers project "
                  f"({', '.join(project_browsers)})", file=sys.stderr)
            return 2
        cfg["psm_e2e_browsers"] = ",".join(browsers)

    canary_cleared = None
    parts = [x.strip() for x in str(cfg.get("psm_e2e_canary") or "").split(":")]
    if len(parts) == 2 and all(parts):
        # Hanya canary berbentuk sah yang dinilai; yang salah bentuk biar ditolak plan.
        if parts[0] not in items(cfg["psm_target_versions"]) \
                or parts[1].lower() not in [b.lower() for b in items(cfg.get("psm_e2e_browsers"))]:
            canary_cleared = str(cfg["psm_e2e_canary"])
            cfg["psm_e2e_canary"] = ""

    for key in STATE_KEYS:
        cfg.pop(key, None)
    reports = cfg.get("psm_reports_dir")
    if not a.out and not reports:
        print("error: psm_reports_dir kosong; sebut --out", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else root / reports / CONFIG_BASENAME  # path absolut menang
    try:
        write_atomic(out, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    except OSError as e:
        print(f"error: {out} tak bisa ditulis: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"config": str(out), "psm_target_versions": cfg["psm_target_versions"],
                      "psm_e2e_browsers": cfg.get("psm_e2e_browsers"),
                      "project_target_versions": ",".join(project_versions),
                      "confirmed_by": confirmed, "canary_cleared": canary_cleared,
                      "warnings": warnings}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
