#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Read-merge cacat visual Lapis 4 ke `<reports>/<module>-visual-pending.json` — dicap `session` dan
`source_fingerprint` baris histori E2E yang ditinjau, divalidasi, tak pernah menimpa entri lain.

Kenapa ada: midtrans 2026-12-15, agen mencari skema & fingerprint lewat grep references dan
membaca kode wrap-up/agregat, lalu menulis JSON-nya dengan tangan. Aturan menulisnya (SKILL.md >
Lapis 4, e2e-quickstart.md > Kanal cacat visual) mekanis, jadi milik skrip:

- Masukan (file atau stdin): objek JSON terakhir ber-`findings` — atau satu objek temuan — berisi
  temuan `{id, severity, message, location?, fix?, versions?}`. id diberi awalan `vis-` bila belum.
- `--cell <ver>:<browser>` = sel yang screenshot-nya kamu tinjau: `session` & `source_fingerprint`
  diambil dari rekaman TERBARU histori sel itu (bukan diketik). Versi sel masuk `versions`
  top-level (aturan: versi yang kamu lihat sendiri).
- Sesi rekaman ≠ `--session` -> exit 2 (wrap-up hanya menggabung entri sesi ini).
- Bentuk dicek ps-aggregate.validate_adversarial; entri ber-id sama dari sesi & fingerprint sama
  diganti (idempoten), sisanya dipertahankan.

Pemakaian:
  uv run scripts/ps-visual-save.py <module-path> --reports-dir <r> --session <t> --config <cfg> \
      --cell 9.1:chromium --from -      # temuan lewat stdin

Stdout satu baris JSON: {"written", "added", "replaced", "findings"}. Exit: 0 ditulis; 2 input salah.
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


def parse_input(text, extract):
    """List temuan dari teks: objek ber-`findings` terakhir, atau satu objek temuan (ber-`id`)."""
    data = extract(text)
    if isinstance(data, dict):
        return [f for f in data.get("findings") or [] if isinstance(f, dict)]
    try:
        one = json.loads(text)
    except json.JSONDecodeError:
        return []
    return [one] if isinstance(one, dict) and "id" in one else []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--reports-dir", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--cell", required=True, help="<ver>:<browser> yang screenshot-nya ditinjau")
    ap.add_argument("--from", dest="src", default="-")
    ap.add_argument("--config")
    args = ap.parse_args(argv)

    def fail(msg):
        print(f"error: {msg}", file=sys.stderr)
        return 2

    pl = _load("ps-plan-layers.py", "ps_plan_layers")
    agg = _load("ps-aggregate.py", "ps_aggregate")
    ls = _load("ps-lens-save.py", "ps_lens_save")
    wu = _load("ps-wrap-up.py", "ps_wrap_up")
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        return fail(f"bukan folder: {module_dir}")
    if not pl.valid_session(args.session):
        return fail(f"--session tak valid: {args.session!r}")
    ver, _, browser = args.cell.partition(":")
    if not ver or not browser:
        return fail(f"--cell {args.cell!r} bukan <ver>:<browser>")
    try:
        cfg_versions, _b = pl.fl.configured_cells(args.config)
        records, _corrupt = pl.read_history(
            pl.history_path(args.reports_dir, module_dir.name, ver, browser), ver, browser)
    except (pl.fl.CellConfigError, pl.PlanInputError) as e:
        return fail(str(e))
    if not records:
        return fail(f"histori sel {args.cell} kosong — tinjau screenshot run yang tercatat")
    last = records[-1]
    if last.get("session") != args.session:
        return fail(f"rekaman terbaru {args.cell} milik sesi {last.get('session')!r}, bukan "
                    f"{args.session} — wrap-up hanya menggabung cacat visual sesi ini")
    fp = last.get("source_fingerprint")
    try:
        text = (sys.stdin.read() if args.src == "-"
                else Path(args.src).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        return fail(f"masukan tak terbaca: {e}")
    new = parse_input(text, ls.extract_payload)
    if not new:
        return fail("tak ada temuan di masukan (objek ber-'findings' atau satu objek ber-'id')")
    stamped = []
    for f in new:
        fid = str(f.get("id") or "")
        stamped.append({**f, "id": fid if fid.startswith("vis-") else f"vis-{fid}",
                        "session": args.session, "source_fingerprint": fp})
    path = Path(args.reports_dir) / f"{module_dir.name}-visual-pending.json"
    try:
        existing = wu.read_json_obj(path, "visual-pending") or {"versions": [], "findings": []}
    except wu.WrapError as e:
        return fail(str(e))
    keep = [f for f in existing.get("findings") or [] if isinstance(f, dict)]
    ids = {f["id"] for f in stamped}
    same = [f for f in keep if f.get("id") in ids and f.get("session") == args.session
            and f.get("source_fingerprint") == fp]
    keep = [f for f in keep if f not in same]
    versions = [v for v in existing.get("versions") or [] if isinstance(v, str)]
    if ver not in versions:
        versions.append(ver)
    result = {**existing, "versions": versions, "findings": keep + stamped}
    notes = agg.validate_adversarial(result, cfg_versions)
    if notes:
        return fail("cacat visual tak lolos bentuk: " + "; ".join(notes) + " — tak ditulis")
    wu.write_json_atomic(path, result)
    print(json.dumps({"written": str(path), "added": len(stamped) - len(same),
                      "replaced": len(same), "findings": len(result["findings"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
