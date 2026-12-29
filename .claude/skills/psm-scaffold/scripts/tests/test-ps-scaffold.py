#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-scaffold.py — verifikasi kerangka valid & cross-version-safe.

Bukti inti: kerangka hasil generate LOLOS ps-static-scan psm-validate di 3 versi.
Jalankan: uv run scripts/tests/test-ps-scaffold.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

# __file__ = .../skills/psm-scaffold/scripts/tests/test-ps-scaffold.py
GEN = Path(__file__).resolve().parent.parent / "ps-scaffold.py"          # skills/psm-scaffold/scripts/ps-scaffold.py
SKILLS_DIR = Path(__file__).resolve().parents[3]                          # skills/
SCAN = SKILLS_DIR / "psm-validate" / "scripts" / "ps-static-scan.py"


def gen(dest, name, *extra):
    p = subprocess.run(["uv", "run", str(GEN), name, "--dest", str(dest), "--author", "Budi", *extra],
                       capture_output=True, text=True)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip().startswith("{") else None), p.stderr


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return cond


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        rc, res, err = gen(tmp, "ps_mybanner")
        ok &= check("generate sukses (rc=0)", rc == 0 and res is not None)
        mod = tmp / "ps_mybanner"
        ok &= check("main file ada", (mod / "ps_mybanner.php").is_file())
        ok &= check("composer.json ada", (mod / "composer.json").is_file())

        # index.php di SETIAP folder
        all_dirs = [mod, *[p for p in mod.rglob("*") if p.is_dir()]]
        ok &= check("index.php di tiap folder", all((d / "index.php").is_file() for d in all_dirs))

        # composer: prepend-autoloader false + psr-4
        comp = json.loads((mod / "composer.json").read_text())
        ok &= check("prepend-autoloader=false", comp["config"]["prepend-autoloader"] is False)
        ok &= check("psr-4 -> src/", comp["autoload"]["psr-4"].get("PrestaShop\\Module\\PsMybanner\\") == "src/")
        ok &= check("type prestashop-module", comp.get("type") == "prestashop-module")

        # main file: ps_versions_compliancy ada
        main_src = (mod / "ps_mybanner.php").read_text()
        ok &= check("ps_versions_compliancy = ada", "ps_versions_compliancy =" in main_src)
        ok &= check("guard _PS_VERSION_", "_PS_VERSION_" in main_src)
        ok &= check("main class equals the module name apart from case (else PrestaShop cannot install it)",
                    "class Ps_Mybanner extends Module" in main_src and res["class"] == "Ps_Mybanner"
                    and res["class"].lower() == "ps_mybanner")
        ok &= check("translation domain without the ps_ prefix and underscores",
                    main_src.count("'Modules.Mybanner.Admin'") == 2 and "PsMybanner.Admin" not in main_src)

        # BUKTI INTI: lolos ps-static-scan di 3 versi
        if SCAN.is_file():
            sp = subprocess.run(["uv", "run", str(SCAN), str(mod), "--versions", "1.7.8,8.1,9.0"],
                                capture_output=True, text=True)
            scan = json.loads(sp.stdout)
            ok &= check("LOLOS ps-static-scan 3 versi (0 error)", scan["pass"] and sp.returncode == 0)
            ok &= check("0 warning juga", all(v["warnings"] == 0 for v in scan["versions"].values()))
        else:
            print("  SKIP: ps-static-scan tak ditemukan (jalankan dari layout module psm)")

        # nama tak valid ditolak
        rc2, _, _ = gen(tmp, "Ps-Invalid-Name")
        ok &= check("nama tak valid (huruf besar/dash) ditolak", rc2 == 2)

        # ps-min 8.x -> php >=8.1
        rc3, res3, _ = gen(tmp, "ps_modern", "--ps-min", "8.0.0")
        ok &= check("ps-min 8.x -> php require >=8.1", res3 and res3["php_require"] == ">=8.1")

        # versi malformed ditolak (bukan ditulis verbatim ke kerangka)
        rc4, _, _ = gen(tmp, "ps_badver", "--ps-min", "v8.1")
        ok &= check("ps-min malformed ('v8.1') ditolak", rc4 == 2)

        # bare major ditolak (dulu lolos diam sebagai php >=7.2)
        rc5, _, _ = gen(tmp, "ps_barever", "--ps-min", "8")
        ok &= check("ps-min bare major ('8') ditolak", rc5 == 2)

        # ps-max malformed juga ditolak
        rc6, _, _ = gen(tmp, "ps_badmax", "--ps-max", "9,99.99")
        ok &= check("ps-max malformed ('9,99.99') ditolak", rc6 == 2)

        # Rentang compliancy mengikuti psm_target_versions project.
        ok &= check("tanpa --target-versions: rentang lama 1.7.0.0 - 9.99.99",
                    res["ps_compliancy"] == {"min": "1.7.0.0", "max": "9.99.99"} and res["target_versions"] is None)
        rc7, res7, _ = gen(tmp, "ps_only91", "--target-versions", "9.1")
        src7 = (Path(res7["path"]) / "ps_only91.php").read_text() if res7 else ""
        ok &= check("--target-versions 9.1 -> compliancy 9.1.0 - 9.99.99, php >=8.1, tanpa klaim 1.7/8",
                    rc7 == 0 and res7["ps_compliancy"] == {"min": "9.1.0", "max": "9.99.99"}
                    and res7["php_require"] == ">=8.1" and res7["target_versions"] == ["9.1"]
                    and "['min' => '9.1.0', 'max' => '9.99.99']" in src7
                    and "1.7" not in src7 and "8.x" not in src7)
        if SCAN.is_file() and res7:
            sp = subprocess.run(["uv", "run", str(SCAN), res7["path"], "--versions", "9.1"],
                                capture_output=True, text=True)
            ok &= check("kerangka 9.1 lolos ps-static-scan 9.1 (0 error)",
                        sp.returncode == 0 and json.loads(sp.stdout)["pass"])
        rc8, res8, _ = gen(tmp, "ps_full", "--target-versions", " 9.1, 1.7.8 ,8.1")
        ok &= check("--target-versions lengkap (urutan bebas) -> 1.7.8.0 - 9.99.99, php >=7.2",
                    rc8 == 0 and res8["ps_compliancy"] == {"min": "1.7.8.0", "max": "9.99.99"}
                    and res8["php_require"] == ">=7.2" and res8["target_versions"] == ["1.7.8", "8.1", "9.1"])
        rc9, res9, _ = gen(tmp, "ps_two", "--target-versions", "8.1,9.1", "--ps-min", "8.0.0")
        ok &= check("--ps-min eksplisit menang atas --target-versions; max tetap dari target",
                    rc9 == 0 and res9["ps_compliancy"] == {"min": "8.0.0", "max": "9.99.99"})
        for bad in ("", "9", "9.x", "9.1;8.1"):
            rc10, res10, _ = gen(tmp, "ps_badtarget", "--target-versions", bad)
            ok &= check(f"--target-versions tak sah ({bad!r}) ditolak, tak ada folder",
                        rc10 == 2 and not (Path(tmp) / "ps_badtarget").exists())

    print("\n" + ("SEMUA TEST LOLOS" if ok else "ADA TEST GAGAL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
