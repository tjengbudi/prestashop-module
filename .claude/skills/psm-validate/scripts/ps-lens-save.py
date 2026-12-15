#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Tulis kembalian satu lensa Lapis 3 ke `adversarial.lens_files[<lensa>]` — APA ADANYA, sesudah
dicek bentuk & identitasnya.

Kenapa ada: orkestrator menulis kembalian lensa lewat skrip ad-hoc (heredoc, python -c, jq) yang
tiap sesi dirakit ulang. paymentconfirmation 2026-12-15: skrip semacam itu menulis kembalian
LensSec Pengiriman ke file xver PaymentConfirmation — bentuknya sah, jadi baru ketahuan jauh
kemudian. Skrip ini satu pemilik "simpan kembalian lensa":

1. Ambil objek JSON TERAKHIR yang ber-`findings` dari teks kembalian (prosa/pagar ``` di
   sekitarnya diabaikan; isi objeknya tak disunting).
2. Cek `Bentuk kembalian` (ps-aggregate.validate_adversarial, versi = config) dan identitas
   (ps-wrap-up.lens_identity_notes: id `adv-<lensa>-`, file `location` ada di module).
3. Cek `--to` memang path lensa itu (`<module>-lens-<lensa>-<sesi>-<fp16>.json`).
4. Tulis atomik. Gagal di 1-3 = exit 2, tak ada yang ditulis — ulangi lensa itu sekali.

Pemakaian (path dari plan `adversarial.lens_files[<lensa>]`):
  uv run scripts/ps-lens-save.py <module-path> --lens sec --to <lens_files.sec> \
      --config <cfg> --from <file-kembalian>      # atau --from - (stdin)

Stdout satu baris JSON: {"written", "lens", "findings", "errors", "warnings"}.
Exit: 0 ditulis; 2 input/kembalian tak sah.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def extract_payload(text):
    """Objek JSON terakhir ber-`findings` di `text` (raw_decode di tiap `{`), atau None."""
    dec = json.JSONDecoder()
    found, i = None, text.find("{")
    while i != -1:
        try:
            obj, end = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict) and "findings" in obj:
            found = obj
            i = text.find("{", end)
        else:
            i = text.find("{", i + 1)
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--lens", required=True, help="sec | cart | xver | perf")
    ap.add_argument("--to", required=True, help="adversarial.lens_files[<lensa>] dari plan")
    ap.add_argument("--from", dest="src", default="-", help="file kembalian lensa, atau - (stdin)")
    ap.add_argument("--config", help="<cfg> (psm-config.json) — versi target")
    args = ap.parse_args(argv)

    def fail(msg):
        print(f"error: {msg}", file=sys.stderr)
        return 2

    wu = _load("ps-wrap-up.py", "ps_wrap_up")
    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    agg = _load("ps-aggregate.py", "ps_aggregate")
    if args.lens not in pl.LENSES:
        return fail(f"--lens {args.lens!r} bukan salah satu {', '.join(pl.LENSES)}")
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        return fail(f"bukan folder: {module_dir}")
    to = Path(args.to)
    prefix = f"{module_dir.name}-lens-{args.lens}-"
    if not (to.name.startswith(prefix) and to.suffix == ".json"):
        return fail(f"--to {to.name} bukan path lensa {args.lens} module {module_dir.name} "
                    f"(diharapkan {prefix}<sesi>-<fp16>.json dari adversarial.lens_files)")
    if not to.parent.is_dir():
        return fail(f"folder --to tak ada: {to.parent}")
    try:
        text = (sys.stdin.read() if args.src == "-"
                else Path(args.src).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        return fail(f"kembalian tak terbaca: {e}")
    data = extract_payload(text)
    if data is None:
        return fail("tak ada objek JSON ber-'findings' di kembalian — ulangi lensa itu sekali")
    try:
        cfg_versions, _b = pl.fl.configured_cells(args.config)
    except pl.fl.CellConfigError as e:
        return fail(str(e))
    notes = (agg.validate_adversarial(data, cfg_versions)
             or wu.lens_identity_notes(data, args.lens, module_dir, module_dir.name))
    if notes:
        return fail(f"kembalian lensa {args.lens} tak sah: " + "; ".join(notes)
                    + " — tak ditulis; ulangi lensa itu sekali")
    wu.write_json_atomic(to, data)
    fs = [f for f in data.get("findings") or [] if isinstance(f, dict)]
    print(json.dumps({"written": str(to), "lens": args.lens, "findings": len(fs),
                      "errors": sum(f.get("severity") == "error" for f in fs),
                      "warnings": sum(f.get("severity") == "warning" for f in fs)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
