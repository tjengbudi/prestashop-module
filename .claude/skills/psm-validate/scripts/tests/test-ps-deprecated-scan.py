#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-deprecated-scan.py — pindai API deprecated per versi di flashlight.

Kontrak: (1) bundle aturan vendored deterministik dan memuat rules.neon + src; (2) shell
memasang canary @deprecated, extension modul PS bila ada, shim PS9 hanya bila core tak punya
PrestaShopAutoload, dan exclude vendor/node_modules hanya bila ada; (3) JSON phpstan diambil
walau bootstrap mencetak baris sebelum '{'; (4) hanya identifier `*.deprecated` jadi temuan,
canary tak pernah jadi temuan, dan tanpa canary versi itu tak konklusif; (5) temuan lintas
versi digabung per (file, line, message).
Jalankan: uv run scripts/tests/test-ps-deprecated-scan.py
"""
import base64
import importlib.util
import io
import json
import sys
import tarfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "ps-deprecated-scan.py"
spec = importlib.util.spec_from_file_location("ps_deprecated_scan", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def phpstan_out(messages, errors=None, prefix="Detected PS version 8.1.6\n"):
    files = {}
    for path, line, ident, msg in messages:
        files.setdefault(path, {"errors": 0, "messages": []})["messages"].append(
            {"message": msg, "line": line, "ignorable": True, "identifier": ident})
    data = {"totals": {"errors": len(errors or []), "file_errors": len(messages)}, "files": files,
            "errors": errors or []}
    return (f"PSM_DEP_PHPSTAN=PHPStan - PHP Static Analysis Tool 2.3.x\nPSM_DEP_RC=1\n{mod.JSON_START}\n"
            f"{prefix}{json.dumps(data)}\n{mod.JSON_END}\n")


CANARY = ("/var/www/html/modules/mymod/" + mod.CANARY_FILE, 4, "function.deprecated",
          f"Call to deprecated function {mod.CANARY_FN}():\npsm canary")
DEP = ("/var/www/html/modules/mymod/mymod.php", 1407, "staticMethod.deprecated",
       "Call to deprecated method clearConfigurationCacheForTesting() of class ConfigurationCore:\n"
       "8.0.0 Use resetStaticCache method instead.")
OTHER = ("/var/www/html/modules/mymod/mymod.php", 9, "class.notFound", "Class Foo not found.")


def test_bundle_and_shell():
    ok = True
    b1, b2 = mod.rules_bundle(), mod.rules_bundle()
    names = tarfile.open(fileobj=io.BytesIO(base64.b64decode(b1)), mode="r:gz").getnames()
    ok &= check("bundle deterministik", b1 == b2)
    ok &= check("bundle memuat rules.neon + src/*.php",
                "rules.neon" in names and any(n.startswith("src/") and n.endswith(".php") for n in names))
    ok &= check("lisensi vendored ada", (mod.RULES_DIR / "LICENSE").is_file()
                and (mod.RULES_DIR / "VENDORED.md").is_file())
    sh = mod.scan_shell("QUJD", "<?php // shim")
    ok &= check("shell: unggah bundle, autoloader -a, level 0, canary",
                "echo 'QUJD' | base64 -d | tar xzf -" in sh and '-a "$R/autoload.php"' in sh
                and "level: 0" in sh and f"function {mod.CANARY_FN}()" in sh and "@deprecated psm canary" in sh)
    ok &= check("shell: autoloader memetakan PHPStan\\ ke src/",
                "strpos($c, 'PHPStan\\\\') !== 0" in sh and "'/tmp/psm-deprules/src/'" in sh)
    ok &= check("shell: extension PS bila ada, fallback scanDirectories",
                'if [ ! -f "$EXT" ]; then' in sh and "scanDirectories" in sh)
    ok &= check("shell: shim PS9 hanya tanpa PrestaShopAutoload",
                "if [ ! -f classes/PrestaShopAutoload.php ]; then" in sh and "<?php // shim" in sh)
    ok &= check("shell: exclude vendor/node_modules hanya bila ada",
                '[ -d "$M/vendor" ] && printf' in sh and '[ -d "$M/node_modules" ] && printf' in sh)
    ok &= check("shell: canary dihapus sesudahnya", sh.rstrip().endswith(f'rm -f "$M/{mod.CANARY_FILE}"'))
    return ok


def test_parse():
    ok = True
    r = mod.parse_scan(phpstan_out([CANARY, DEP, DEP[:1] + (3399,) + DEP[2:], OTHER]), "mymod")
    ok &= check("JSON terbaca walau ada prefix bootstrap", r["phpstan"].startswith("PHPStan"))
    ok &= check("canary -> konklusif, bukan temuan", r["conclusive"] and r["canary"]
                and all(mod.CANARY_FN not in f["message"] for f in r["findings"]))
    ok &= check("hanya *.deprecated jadi temuan; lainnya dihitung",
                len(r["findings"]) == 2 and r["other_errors"] == 1)
    f = r["findings"][0]
    ok &= check("temuan: path relatif module, baris, catatan deprecation",
                f["file"] == "mymod.php" and f["line"] == 1407 and f["identifier"] == "staticMethod.deprecated"
                and f["note"].startswith("8.0.0"))
    r = mod.parse_scan(phpstan_out([DEP], errors=["Internal error: boom"]), "mymod")
    ok &= check("tanpa canary -> tak konklusif + alasan & error umum",
                not r["conclusive"] and "canary" in r["reason"] and "boom" in r["reason"])
    r = mod.parse_scan("PSM_DEP_PHPSTAN_ABSENT\n", "mymod")
    ok &= check("phpstan absen -> tak konklusif", not r["conclusive"] and "phpstan" in r["reason"])
    r = mod.parse_scan(f"{mod.JSON_START}\nFatal\n{mod.JSON_END}\nPHP Fatal error: x", "mymod")
    ok &= check("output bukan JSON -> tak konklusif + detail", not r["conclusive"] and "Fatal" in r["detail"])
    return ok


def test_merge():
    a = {"file": "a.php", "line": 3, "identifier": "x.deprecated", "message": "m", "note": ""}
    b = {**a, "line": 9}
    merged = mod.merge_findings({"8.1": {"findings": [a, b]}, "9.1": {"findings": [a]}})
    return check("gabung lintas versi per (file, line, message)",
                 [(m["line"], m["versions"]) for m in merged] == [(3, ["8.1", "9.1"]), (9, ["8.1"])])


def main():
    ok = test_bundle_and_shell() & test_parse() & test_merge()
    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
