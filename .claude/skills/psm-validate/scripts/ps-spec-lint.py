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
   "e2e":      {"scenarios": [nama efektif, urutan jalan], "notes": [...], "no_requires": [...]},
   "scenario": {"scenarios": [nama], "notes": [...]}}
`notes` sama persis dengan `scenario_notes` lapisnya (dan `e2e_scenario_notes` ps-plan-layers).
`e2e.no_requires` = spec files without the `requires` key: valid (never affects `clean`), but the
runner has to assume that they need every spec before them, so they hold back the split of a long
cell over several containers. Write `"requires": []` in a spec that needs none.
Catatan "tak ada aksi expect_*" tidak melewati spec, tapi tetap dihitung: sel E2E dengan
catatan apa pun bukan bukti gate-grade.

Cek sintaks PHP (bila Docker & image flashlight versi target ada lokal): potongan PHP di spec —
argumen `php -r` di langkah `{"sh": ...}` Lapis 5 (ditokenisasi seperti `sh`) dan `code` aksi
`php` Lapis 4 — di-`php -l` di image tiap versi target (satu container per versi, `--network
none`, tanpa boot shop, tanpa pull), begitu pula file helper `*.php` di bawah tests/scenarios/**
dan tests/e2e/** (di-lint utuh). Hasil di `php_lint` {checked, versions, notes, skipped};
catatannya ikut membuat `clean` false. pengiriman 2026-12-15: escaping backslash yang salah di
3 spec baru ketahuan sebagai `Parse error` sesudah boot (~10 menit). `--no-php-lint` = lewati.

Exit: 0 = bersih, 1 = ada catatan, 2 = error input (module bukan folder).

Pemakaian:
  uv run scripts/ps-spec-lint.py <module-path> [--config <cfg>] [-o out.json]
"""
import argparse
import importlib.util
import json
import shlex
import subprocess
import sys
import tempfile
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


SHELL_OPS = {";", "&&", "||", "|", "&", "(", ")", "`"}
PHP_LINT_TIMEOUT = 180


def php_r_codes(sh):
    """Argumen `php [opsi] -r <kode>` di string shell `sh`, ditokenisasi seperti `sh` (kutip
    tunggal/ganda, escape). None = string tak bisa diurai (kutip tak tertutup)."""
    try:
        lx = shlex.shlex(sh, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        tokens = list(lx)
    except ValueError:
        return None
    out = []
    for i, t in enumerate(tokens):
        if t != "php" and not t.endswith("/php"):
            continue
        j = i + 1
        while j < len(tokens) and tokens[j] not in SHELL_OPS:
            if tokens[j] == "-r" and j + 1 < len(tokens):
                out.append(tokens[j + 1])
                break
            j += 1
    return out


def php_snippets(module_dir):
    """[(lokasi, kode, file_utuh)] PHP di spec module: `php -r` di string `sh` mana pun di
    tests/scenarios/*.json, `code` aksi `php` di tests/e2e/*.json (file_utuh False — potongan
    tanpa `<?php`), plus file `*.php` di bawah tests/scenarios/** dan tests/e2e/** (helper yang
    di-include langkah `sh`; file_utuh True — di-lint apa adanya). JSON rusak dilewati
    (discover_scenarios sudah mencatatnya). iqitelementor 2026-12-15: 73 helper
    tests/scenarios/helpers/*.php tak pernah di-lint, Parse error baru muncul sesudah boot."""
    out = []

    def walk(node, where, fname):
        if isinstance(node, dict):
            if node.get("action") == "php" and isinstance(node.get("code"), str):
                out.append((f"{fname}: {where} php", node["code"], False))
            if isinstance(node.get("sh"), str):
                for code in php_r_codes(node["sh"]) or []:
                    out.append((f"{fname}: {where} sh php -r", code, False))
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    walk(v, f"{where}.{k}" if where else k, fname)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{where}[{i}]", fname)

    for sub in ("tests/scenarios", "tests/e2e"):
        for f in sorted((Path(module_dir) / sub).glob("*.json")):
            try:
                walk(json.loads(f.read_text(encoding="utf-8")), "", f"{sub}/{f.name}")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                continue
    for sub in ("tests/scenarios", "tests/e2e"):
        for f in sorted((Path(module_dir) / sub).rglob("*.php")):
            try:
                out.append((f.relative_to(module_dir).as_posix(),
                            f.read_text(encoding="utf-8", errors="replace"), True))
            except OSError:
                continue
    return out


LINT_SH = ('for f in /lint/*.php; do out=$(php -l "$f" 2>&1) || '
           'printf "%s\\t%s\\n" "$(basename "$f")" "$(echo "$out" | head -2 | tr "\\n" " ")"; done')


def php_lint(snippets, images, run=subprocess.run):
    """`php -l` tiap potongan di tiap image {versi: ref}. Return {checked, versions, notes}."""
    notes = {}
    checked_versions = []
    with tempfile.TemporaryDirectory(prefix="psm-php-lint-") as td:
        for i, (_where, code, whole) in enumerate(snippets):
            # Potongan: `<?php ` di baris yang sama -> nomor baris galat = baris potongan.
            # File utuh: apa adanya -> nomor baris galat = baris file.
            Path(td, f"{i:04d}.php").write_text(code if whole else "<?php " + code + "\n",
                                                encoding="utf-8")
        for ver, ref in images.items():
            try:
                cp = run(["docker", "run", "--rm", "--network", "none", "--label",
                          "psm.purpose=spec-lint", "--entrypoint", "sh", "-v", f"{td}:/lint:ro",
                          ref, "-c", LINT_SH], capture_output=True, text=True,
                         timeout=PHP_LINT_TIMEOUT)
            except (OSError, subprocess.SubprocessError) as e:
                notes.setdefault(("", f"php -l tak jalan di {ref}: {e}"), []).append(ver)
                continue
            checked_versions.append(ver)
            for line in (cp.stdout or "").splitlines():
                name, _, msg = line.partition("\t")
                try:
                    where, _code, whole = snippets[int(name.split(".")[0])]
                except (ValueError, IndexError):
                    continue
                msg = msg.replace(f"/lint/{name}", "file" if whole else "potongan").strip()
                notes.setdefault((where, msg), []).append(ver)
    return {"checked": len(snippets), "versions": checked_versions,
            "notes": [f"{w}: {m} (PHP image {', '.join(v)})" if w else f"{m}"
                      for (w, m), v in notes.items()]}


def php_lint_images(fl, config):
    """{versi: image ref} versi target yang image flashlight-nya ADA lokal, + catatan yang absen."""
    ap = argparse.ArgumentParser()  # apply_config_file hanya mengisi dest yang masih default
    ap.add_argument("--versions", default="1.7.8,8.1,9.1")
    ap.add_argument("--tag-map", default=None)
    ap.add_argument("--extra-tag-map", default=None)
    args = ap.parse_args([])
    if config:
        fl.apply_config_file(args, ap, config)
    tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
    images, missing = {}, []
    for ver in [v.strip() for v in str(args.versions).split(",") if v.strip()]:
        ref = f"{fl.IMAGE}:{fl.resolve_tag(tag_map, ver)}"
        if fl.image_present(ref):
            images[ver] = ref
        else:
            missing.append(ref)
    return images, missing


def lint(module_dir):
    """Return dict hasil (lihat docstring modul) untuk folder module yang sudah ada."""
    e2e = load_sibling(_HERE / "ps-e2e-run.py", "ps_e2e_run")
    scen = load_sibling(_HERE / "ps-scenario-run.py", "ps_scenario_run")
    e_found, e_notes = e2e.discover_scenarios(module_dir)
    s_found, s_notes = scen.discover_scenarios(module_dir)
    return {"module": Path(module_dir).name, "clean": not e_notes and not s_notes,
            "e2e": {"scenarios": [s["name"] for s in e_found], "notes": e_notes,
                    "no_requires": [s["source"] for s in e_found if s["requires"] is None]},
            "scenario": {"scenarios": [s["name"] for s in s_found], "notes": s_notes}}


def lint_php(module_dir, config=None):
    """Bagian `php_lint` hasil: {checked, versions, notes} atau {skipped: alasan}."""
    snippets = php_snippets(module_dir)
    if not snippets:
        return {"checked": 0, "versions": [], "notes": []}
    fl = load_sibling(_HERE / "ps-flashlight-run.py", "ps_flashlight_run")
    if not fl.docker_available():
        return {"checked": 0, "skipped": "docker tak tersedia", "notes": []}
    images, missing = php_lint_images(fl, config)
    if not images:
        return {"checked": 0, "skipped": f"image flashlight tak ada lokal ({', '.join(missing)})",
                "notes": []}
    out = php_lint(snippets, images)
    if missing:
        out["missing_images"] = missing
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Cek spec Lapis 4 (tests/e2e) dan Lapis 5 (tests/scenarios) tanpa Docker.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", help="Path folder module PrestaShop")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    ap.add_argument("--config", help="<cfg> — versi target & tag map untuk cek sintaks PHP")
    ap.add_argument("--no-php-lint", action="store_true", help="Lewati cek sintaks PHP (Docker)")
    args = ap.parse_args(argv)
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    result = lint(module_dir)
    if not args.no_php_lint:
        result["php_lint"] = lint_php(module_dir, args.config)
        if result["php_lint"]["notes"]:
            result["clean"] = False
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"ditulis: {args.output}", file=sys.stderr)
    else:
        print(out)
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    sys.exit(main())
