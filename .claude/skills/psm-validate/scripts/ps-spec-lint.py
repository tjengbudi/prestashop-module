#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Cek spec uji Lapis 4 dan Lapis 5 module TANPA Docker — hitungan detik, sebelum boot.

Spec cacat (JSON rusak, aksi tak dikenal, langkah tanpa `selector`, kunci salah ketik,
placeholder tak dikenal, `requires` tak sah, tabel `ps_` yang diketik, ...) DILEWATI oleh
lapisnya dengan catatan — tapi catatan itu dulu baru terbaca sesudah container boot, jadi satu
salah ketik makan satu putaran boot. Skrip ini menjalankan pemeriksa yang SAMA dengan lapisnya
(`ps-e2e-run.discover_scenarios` dan `ps-scenario-run.discover_scenarios` — satu pemilik aturan,
tak ada salinan kedua) dan berhenti di situ.

Output JSON:
  {"module": "<nama>", "clean": bool,
   "e2e":      {"scenarios": [nama efektif, urutan jalan], "notes": [...]},
   "scenario": {"scenarios": [nama], "notes": [...]}}
`notes` sama persis dengan `scenario_notes` lapisnya (dan `e2e_scenario_notes` ps-plan-layers).
Catatan "tak ada aksi expect_*" tidak melewati spec, tapi tetap dihitung: sel E2E dengan
catatan apa pun bukan bukti gate-grade.

Exit: 0 = bersih, 1 = ada catatan, 2 = error input (module bukan folder).

Pemakaian:
  uv run scripts/ps-spec-lint.py <module-path> [-o out.json]
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def load_sibling(path, name):
    """Muat skrip sibling by-path. Gagal = exit 2 berpesan, bukan traceback telanjang."""
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if not (spec and spec.loader):
            raise ImportError(f"spec tak terbentuk untuk {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (OSError, ImportError, SyntaxError) as e:
        print(f"error: skrip sibling tak bisa dimuat: {Path(path).name} ({e})", file=sys.stderr)
        print("skrip psm-validate saling bergantung — salin folder scripts/ utuh", file=sys.stderr)
        sys.exit(2)


def lint(module_dir):
    """Return dict hasil (lihat docstring modul) untuk folder module yang sudah ada."""
    e2e = load_sibling(_HERE / "ps-e2e-run.py", "ps_e2e_run")
    scen = load_sibling(_HERE / "ps-scenario-run.py", "ps_scenario_run")
    e_found, e_notes = e2e.discover_scenarios(module_dir)
    s_found, s_notes = scen.discover_scenarios(module_dir)
    return {"module": Path(module_dir).name, "clean": not e_notes and not s_notes,
            "e2e": {"scenarios": [s["name"] for s in e_found], "notes": e_notes},
            "scenario": {"scenarios": [s["name"] for s in s_found], "notes": s_notes}}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Cek spec Lapis 4 (tests/e2e) dan Lapis 5 (tests/scenarios) tanpa Docker.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", help="Path folder module PrestaShop")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    args = ap.parse_args(argv)
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    result = lint(module_dir)
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"ditulis: {args.output}", file=sys.stderr)
    else:
        print(out)
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    sys.exit(main())
