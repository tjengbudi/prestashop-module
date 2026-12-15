#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Apakah vonis psm-validate masih atas isi module SEKARANG? Cek wajib sebelum menyatakan lolos
atau menawarkan commit (kontrak pemanggil #7).

Kenapa ada: paymentconfirmation 2026-12-15 — vonis `ready: true` 14:04, lalu source diubah 15:25
(penanda `data-pc-moderate` di controller admin) dan spec E2E ditambah; agen tetap melaporkan
"Verdict ready=true" dan commit tanpa validasi ulang. Vonis menyimpan sidik isi yang divonis
(`source_fingerprint` = cakupan E2E, `layers_fingerprint` = cakupan Lapis 1/2/3/5); skrip ini
membandingkannya dengan isi sekarang, dengan fungsi sidik yang sama (ps-plan-layers).

Pemakaian:
  uv run scripts/ps-verdict-fresh.py <module-path> --reports-dir <dir> --config <cfg>
      [--verdict <path>]        # default: vonis terbaru <module>-YYYYMMDD-HHMMSS.json

Stdout satu baris JSON: {"fresh", "verdict", "ready", "stale_scopes", "changed_since_verdict"}.
`changed_since_verdict` = file module (bukan dokumentasi/catatan psm) yang mtime-nya sesudah vonis
ditulis — petunjuk, bukan bukti; sidik yang menentukan `fresh`.
Exit: 0 segar; 1 basi (validasi ulang: plan -> lapis basi -> wrap-up); 2 input salah.
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def latest_verdict(reports_dir, module_name):
    pat = re.compile(rf"^{re.escape(module_name)}-\d{{8}}-\d{{6}}\.json$")
    found = sorted(p for p in Path(reports_dir).glob(f"{module_name}-*.json") if pat.match(p.name))
    return found[-1] if found else None


def changed_since(pl, module_dir, since):
    out = []
    for p in sorted(Path(module_dir).rglob("*")):
        rel = p.relative_to(module_dir).as_posix()
        parts = rel.split("/")
        if (not p.is_file() or any(x in ("vendor", "node_modules", ".git") for x in parts)
                or pl.is_doc_file(p.name)
                or (len(parts) == 1 and pl.is_bookkeeping_name(parts[0]))):
            continue
        try:
            if p.stat().st_mtime > since:
                out.append(rel)
        except OSError:
            continue
    return out


def check(pl, module_dir, reports_dir, verdict_path, config=None):
    data = json.loads(Path(verdict_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("source_fingerprint"):
        raise ValueError(f"vonis tanpa sidik isi (bukan keluaran ps-aggregate --reports-dir): "
                         f"{verdict_path}")
    now = {"source_fingerprint": pl.e2e_fingerprint(module_dir, reports_dir,
                                                    pl.config_extra_modules(config)),
           "layers_fingerprint": pl.source_fingerprint(module_dir, reports_dir, scope="layers")}
    stale = [k for k, v in now.items() if data.get(k) != v]
    return {"fresh": not stale, "verdict": str(verdict_path), "ready": data.get("ready"),
            "stale_scopes": stale,
            "changed_since_verdict": changed_since(pl, module_dir,
                                                   Path(verdict_path).stat().st_mtime) if stale else []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("module")
    ap.add_argument("--reports-dir", required=True)
    ap.add_argument("--config")
    ap.add_argument("--verdict")
    args = ap.parse_args(argv)
    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    module_dir = Path(args.module).resolve()
    if not module_dir.is_dir():
        print(f"error: module tak ada: {args.module}", file=sys.stderr)
        return 2
    verdict = Path(args.verdict) if args.verdict else latest_verdict(args.reports_dir, module_dir.name)
    if verdict is None or not verdict.is_file():
        print(f"error: vonis {module_dir.name} tak ada di {args.reports_dir} — jalankan psm-validate",
              file=sys.stderr)
        return 2
    try:
        out = check(pl, module_dir, args.reports_dir, verdict, args.config)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out, ensure_ascii=False))
    if not out["fresh"]:
        print(f"BASI: isi module berubah sesudah vonis {verdict.name} ({', '.join(out['stale_scopes'])})"
              f" — vonis itu tak lagi berlaku; validasi ulang (plan -> lapis basi -> wrap-up) sebelum "
              f"menyatakan lolos atau commit.", file=sys.stderr)
    return 0 if out["fresh"] else 1


if __name__ == "__main__":
    sys.exit(main())
