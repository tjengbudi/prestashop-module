#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Pindai pemakaian API PrestaShop yang DEPRECATED (masih jalan, akan dihapus) — per versi, di flashlight.

Kenapa ada: Lapis 1 hanya memegang ±40 aturan kurasi (kebanyakan API yang SUDAH dihapus), dan
Lapis 2 menjalankan PHPStan level 2 tanpa aturan deprecation — jadi pemanggilan yang ditandai
`@deprecated` oleh core sendiri (mis. `Configuration::clearConfigurationCacheForTesting()`,
deprecated sejak 8.0.0) lolos diam-diam sampai versi berikutnya menghapusnya. Core sudah
menyatakan apa yang usang; skrip ini hanya menanyakannya ke core versi target yang sebenarnya.

Cara kerja per versi: boot flashlight, salin module (tanpa install), unggah
`assets/phpstan-deprecation-rules` (2.0.1 vendored, lihat VENDORED.md) ke container, lalu
`phpstan analyse` level 0 dengan extension modul PrestaShop + aturan deprecation. Hanya pesan
ber-identifier `*.deprecated` yang dilaporkan; error lain milik Lapis 2.

CANARY: file module sementara mendeklarasikan fungsi `@deprecated` lalu memanggilnya. Bila
pemanggilan itu TAK terlapor, aturan tak termuat atau pohon module tak dianalisis — versi itu
`conclusive: false`, dan "nol temuan" tak boleh diklaim.

Temuan = peringatan maju ("akan pecah"), bukan kegagalan kompatibilitas sekarang.

Exit: 0 = semua versi konklusif (ada temuan atau tidak) atau Docker absen (`docker_available`
      false), 1 = ada versi tak konklusif, 2 = input salah.

Pemakaian:
  uv run scripts/ps-deprecated-scan.py <module-path> --versions 1.7.8,8.1,9.1 \
      --config <reports>/psm-config.json -o <reports>/<module>-deprecated.json
"""
import argparse
import base64
import importlib.util
import io
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
RULES_DIR = _HERE.parent / "assets" / "phpstan-deprecation-rules"
RULES_FILES = ("rules.neon", "src")
REMOTE = "/tmp/psm-deprules"
CANARY_FILE = "__psm_deprecated_canary.php"
CANARY_FN = "psm_deprecated_canary_fn"
JSON_START, JSON_END = "PSM_DEP_JSON_START", "PSM_DEP_JSON_END"
SKIP_DIRS = ("vendor", "node_modules")
DETAIL_LIMIT = 1500


def load_sibling(path, name):
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if not (spec and spec.loader):
            raise ImportError(f"tak bisa dimuat: {path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:  # noqa: BLE001
        print(f"error: gagal memuat {path.name}: {e}", file=sys.stderr)
        sys.exit(2)


fp = load_sibling(_HERE / "ps-fact-probe.py", "ps_fact_probe")
fl = fp.fl


# ---------------------------------------------------------------------------
# Fungsi murni
# ---------------------------------------------------------------------------
def rules_bundle(rules_dir=RULES_DIR):
    """tar.gz base64 dari rules.neon + src/ (deterministik: urut, mtime 0)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        paths = [rules_dir / "rules.neon"] + sorted(p for p in (rules_dir / "src").rglob("*") if p.is_file())
        for p in paths:
            info = tar.gettarinfo(str(p), arcname=str(p.relative_to(rules_dir)))
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            with p.open("rb") as fh:
                tar.addfile(info, fh)
    return base64.b64encode(buf.getvalue()).decode()


def scan_shell(bundle, ps9_shim):
    """Blok shell di container. $MOD_NAME dari env. Output: sentinel + JSON phpstan."""
    canary = ("<?php\\n/** @deprecated psm canary */\\nfunction " + CANARY_FN + "() {}\\n"
              + CANARY_FN + "();\\n")
    excludes = "".join(
        f'[ -d "$M/{d}" ] && printf \'        - %s/{d}\\n\' "$M" >> "$NEON"\n' for d in SKIP_DIRS)
    return f"""cd /var/www/html || {{ echo PSM_DEP_NO_PSROOT; exit 0; }}
M="/var/www/html/modules/$MOD_NAME"
rm -rf "$M" && cp -r /ps-module-src "$M" || {{ echo PSM_DEP_COPY_FAIL; exit 0; }}
R={REMOTE}
rm -rf "$R" && mkdir -p "$R"
echo '{bundle}' | base64 -d | tar xzf - -C "$R" || {{ echo PSM_DEP_UPLOAD_FAIL; exit 0; }}
cat > "$R/autoload.php" <<'PSM_DEP_AL'
<?php
spl_autoload_register(function ($c) {{
    if (strpos($c, 'PHPStan\\\\') !== 0) {{ return; }}
    $f = '{REMOTE}/src/' . str_replace('\\\\', '/', substr($c, 8)) . '.php';
    if (is_file($f)) {{ require $f; }}
}});
PSM_DEP_AL
printf '{canary}' > "$M/{CANARY_FILE}"
EXT=/var/opt/prestashop/coding-standards/phpstan/ps-module-extension.neon
NEON="$R/scan.neon"
printf 'includes:\\n' > "$NEON"
[ -f "$EXT" ] && printf '    - %s\\n' "$EXT" >> "$NEON"
printf '    - %s/rules.neon\\nparameters:\\n    level: 0\\n    paths:\\n        - %s\\n' "$R" "$M" >> "$NEON"
if [ ! -f "$EXT" ]; then
  printf '    scanDirectories:\\n        - /var/www/html/classes\\n        - /var/www/html/src\\n        - /var/www/html/vendor/prestashop\\n' >> "$NEON"
fi
if [ -d "$M/vendor" ] || [ -d "$M/node_modules" ]; then
  printf '    excludePaths:\\n' >> "$NEON"
{excludes}fi
if [ ! -f classes/PrestaShopAutoload.php ]; then
  cat > "$R/ps9-shim.php" <<'PSM_DEP_SHIM'
{ps9_shim}
PSM_DEP_SHIM
  printf '    bootstrapFiles:\\n        - %s/ps9-shim.php\\n' "$R" >> "$NEON"
fi
if ! command -v phpstan >/dev/null 2>&1; then echo PSM_DEP_PHPSTAN_ABSENT; exit 0; fi
echo "PSM_DEP_PHPSTAN=$(phpstan --version 2>/dev/null | head -1)"
phpstan analyse --no-progress --error-format=json --memory-limit=-1 -a "$R/autoload.php" -c "$NEON" > "$R/out.json" 2> "$R/err.txt"
echo "PSM_DEP_RC=$?"
echo {JSON_START}
cat "$R/out.json"
echo
echo {JSON_END}
tail -c {DETAIL_LIMIT} "$R/err.txt"
rm -f "$M/{CANARY_FILE}"
"""


def extract_json(text):
    """JSON phpstan di antara sentinel; bootstrap PS bisa mencetak baris sebelum '{'."""
    if JSON_START not in text or JSON_END not in text:
        return None
    body = text.split(JSON_START, 1)[1].split(JSON_END, 1)[0]
    i = body.find("{")
    if i < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(body[i:])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def _sentinel(text, key):
    m = re.search(rf"^{key}=(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else None


def rel_path(path, mod_name):
    marker = f"/modules/{mod_name}/"
    return path.split(marker, 1)[1] if marker in path else path


def parse_scan(text, mod_name):
    """Output shell -> hasil satu versi: findings, canary, konklusif + alasan."""
    res = {"phpstan": _sentinel(text, "PSM_DEP_PHPSTAN"), "conclusive": False, "canary": False,
           "findings": [], "other_errors": 0, "general_errors": []}
    for flag, why in (("PSM_DEP_NO_PSROOT", "docroot tak ada"), ("PSM_DEP_COPY_FAIL", "salin module gagal"),
                      ("PSM_DEP_UPLOAD_FAIL", "unggah aturan deprecation gagal (base64/tar)"),
                      ("PSM_DEP_PHPSTAN_ABSENT", "phpstan tak ada di image")):
        if flag in text:
            res["reason"] = why
            return res
    data = extract_json(text)
    if data is None:
        res["reason"] = "output phpstan bukan JSON"
        res["detail"] = text.split(JSON_END, 1)[-1].strip()[-600:] if JSON_END in text else text.strip()[-600:]
        return res
    res["general_errors"] = [str(e)[:300] for e in data.get("errors") or []]
    for path, entry in (data.get("files") or {}).items():
        for m in entry.get("messages") or []:
            ident = str(m.get("identifier") or "")
            msg = str(m.get("message") or "")
            if CANARY_FN in msg and "deprecated" in ident:
                res["canary"] = True
                continue
            if not ident.endswith(".deprecated") and ident != "deprecated":
                res["other_errors"] += 1
                continue
            head, _, note = msg.partition("\n")
            res["findings"].append({"file": rel_path(path, mod_name), "line": m.get("line"),
                                    "identifier": ident, "message": head.strip(),
                                    "note": note.strip()})
    res["findings"].sort(key=lambda f: (f["file"], f["line"] or 0, f["message"]))
    res["conclusive"] = res["canary"]
    if not res["canary"]:
        res["reason"] = ("canary deprecated tak terlapor — aturan tak termuat atau module tak dianalisis"
                         + (f"; error umum: {res['general_errors'][0]}" if res["general_errors"] else ""))
    return res


def merge_findings(versions):
    """Gabung temuan lintas versi: kunci (file, line, message) -> daftar versi."""
    merged = {}
    for ver, res in versions.items():
        for f in res.get("findings", []):
            key = (f["file"], f["line"], f["message"])
            item = merged.setdefault(key, {**f, "versions": []})
            item["versions"].append(ver)
    return sorted(merged.values(), key=lambda f: (f["file"], f["line"] or 0, f["message"]))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="Pindai pemakaian API deprecated per versi di flashlight.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py (setelan keluarga flashlight)")
    ap.add_argument("--tag-map", default="")
    ap.add_argument("--extra-tag-map", default="")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"], default=fl.DEFAULT_ORCHESTRATOR)
    ap.add_argument("--db-image", default=fl.DEFAULT_DB_IMAGE)
    ap.add_argument("--ps-domain", default=fl.DEFAULT_PS_DOMAIN)
    ap.add_argument("--startup-timeout", type=int, default=fl.DEFAULT_STARTUP_TIMEOUT)
    ap.add_argument("--timeout", type=int, default=900, help="Batas detik phpstan per versi (default 900)")
    ap.add_argument("--allow-image-pull", action="store_true")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    fl.add_progress_args(ap)
    args = ap.parse_args(argv)

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    if not all((RULES_DIR / f).exists() for f in RULES_FILES):
        print(f"error: aturan deprecation vendored tak lengkap di {RULES_DIR}", file=sys.stderr)
        return 2
    if args.config:
        fl.apply_config_file(args, ap, args.config)
    fl.progress_init(args.progress_file, args.slow_after)
    if not fl.job_start(args, module_dir.name, "deprecated"):
        return 2

    mod_name = module_dir.name
    shell = scan_shell(rules_bundle(), fl.PS9_SHIM_SRC)
    result = {"module": mod_name, "docker_available": fl.docker_available(), "versions": {}}
    if result["docker_available"]:
        tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
        for full_ver in [v.strip() for v in args.versions.split(",") if v.strip()]:
            tag = fl.resolve_tag(tag_map, full_ver)
            if not tag:
                print(f"error: versi tak dikenal di tag map: {full_ver}", file=sys.stderr)
                return 2
            fl.progress_version(full_ver)

            def work(session, _prefix):
                with fl.phase("phpstan-deprecated", args.timeout):
                    try:
                        cp = fl._exec(session, {"MOD_NAME": mod_name}, shell, args.timeout)
                    except subprocess.TimeoutExpired:
                        return {"conclusive": False, "canary": False, "findings": [],
                                "reason": f"timeout {args.timeout} dtk"}
                return parse_scan((cp.stdout or "") + (cp.stderr or ""), mod_name)

            _info, err, done = fp.boot_and_run(
                module_dir, mod_name, full_ver, tag, orchestrator=args.orchestrator, db_image=args.db_image,
                ps_domain=args.ps_domain, startup_timeout=args.startup_timeout, op_timeout=args.timeout,
                allow_pull=args.allow_image_pull, install=False, work=work)
            res = done or {"conclusive": False, "canary": False, "findings": [], "reason": err}
            res.update(version=full_ver, tag=tag)
            result["versions"][full_ver] = res
    findings = merge_findings(result["versions"])
    inconclusive = {v: r.get("reason") for v, r in result["versions"].items() if not r.get("conclusive")}
    result.update(findings=findings, summary={
        "findings": len(findings), "per_version": {v: len(r.get("findings", [])) for v, r in result["versions"].items()},
        "inconclusive": inconclusive})
    result["conclusive"] = result["docker_available"] and not inconclusive
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"conclusive": result["conclusive"], "docker_available": result["docker_available"],
                      **result["summary"], "output": args.output}, ensure_ascii=False))
    if not result["docker_available"]:
        return 0
    return 0 if not inconclusive else 1


if __name__ == "__main__":
    sys.exit(main())
