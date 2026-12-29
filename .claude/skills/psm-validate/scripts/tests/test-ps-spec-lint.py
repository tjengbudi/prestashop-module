#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test untuk ps-spec-lint.py — cek spec Lapis 4/5 tanpa Docker.

Kontrak: (1) catatan = persis catatan pemeriksa lapisnya (satu pemilik aturan); (2) exit 0
bersih, 1 ada catatan, 2 module bukan folder; (3) module tanpa tests/ = bersih.
Jalankan: uv run scripts/tests/test-ps-spec-lint.py
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD_PATH = HERE.parent / "ps-spec-lint.py"
spec = importlib.util.spec_from_file_location("ps_spec_lint", MOD_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

BANKWIRE = HERE.parents[4] / "modules" / "bankwire"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def _module(td, e2e=None, scenarios=None):
    m = Path(td) / "m"
    for sub, specs in (("e2e", e2e), ("scenarios", scenarios)):
        if specs is None:
            continue
        d = m / "tests" / sub
        d.mkdir(parents=True)
        for fname, body in specs.items():
            (d / fname).write_text(body if isinstance(body, str) else json.dumps(body),
                                   encoding="utf-8")
    m.mkdir(parents=True, exist_ok=True)
    return m


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_no_requires():
    """Specs without the `requires` key are listed, but the module stays clean."""
    step = [{"action": "expect_text", "text": "x"}]
    with tempfile.TemporaryDirectory() as td:
        m = _module(td, e2e={"a.json": {"name": "a", "requires": [], "steps": step},
                             "b.json": {"name": "b", "steps": step}})
        res = mod.lint(m)
    return check("no_requires: only the spec without the key, clean stays true",
                 res["e2e"]["no_requires"] == ["b.json"] and res["clean"] is True)


def test_php_lint():
    """Cek sintaks PHP: ekstraksi `php -r` dari `sh` (tokenisasi sh) & aksi php; php -l per image
    (docker dipalsukan); lewati bila docker/image absen; catatan membuat clean false."""
    import subprocess
    from unittest import mock
    ok = True
    sh = ("php -r 'define(\"A\", 1); $a = \"X\\\\Y\"; echo 1;'; IDX=$(find /x) && "
          "php -d memory_limit=1G -r \"echo 2;\" | grep x; echo php -r")
    ok &= check("php_r_codes: argumen -r persis seperti sh (kutip tunggal/ganda, opsi -d)",
                mod.php_r_codes(sh) == ['define("A", 1); $a = "X\\\\Y"; echo 1;', "echo 2;"])
    ok &= check("php_r_codes: kutip tak tertutup -> None", mod.php_r_codes("php -r 'x") is None)
    with tempfile.TemporaryDirectory() as td:
        m = _module(td, scenarios={"a.json": {"name": "a", "given": [{"sh": sh}, "UPDATE x"],
                                              "when": "upgrade", "then": []}},
                    e2e={"b.json": {"name": "b", "steps": [{"action": "php", "code": "echo 3;"}]}})
        sn = mod.php_snippets(m)
        ok &= check("php_snippets: lokasi spec + langkah, dua dari sh, satu aksi php",
                    [w for w, _c, _f in sn] == ["tests/scenarios/a.json: given[0] sh php -r",
                                           "tests/scenarios/a.json: given[0] sh php -r",
                                           "tests/e2e/b.json: steps[0] php"])
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            ref = cmd[cmd.index("-c") - 1]
            lint_dir = Path(cmd[cmd.index("-v") + 1].split(":")[0])
            bad = sorted(lint_dir.glob("*.php"))[1].name   # potongan ke-2 rusak di image 9.1
            out = (f"{bad}\tPHP Parse error: syntax error in /lint/{bad} on line 1 Errors\n"
                   if ref.endswith("9.1.4-nginx") else "")
            return subprocess.CompletedProcess(cmd, 0, out, "")
        res = mod.php_lint(sn, {"8.1": "img:8.1.6-nginx", "9.1": "img:9.1.4-nginx"}, run=fake_run)
        ok &= check("php_lint: satu container per image, --network none, mount read-only",
                    len(calls) == 2 and all("--network" in c and "none" in c
                                            and any(x.endswith(":/lint:ro") for x in c)
                                            for c in calls))
        ok &= check("php_lint: catatan menyebut spec/langkah, pesan (path diganti), versi image",
                    res["checked"] == 3 and res["versions"] == ["8.1", "9.1"]
                    and res["notes"] == ["tests/scenarios/a.json: given[0] sh php -r: PHP Parse "
                                         "error: syntax error in potongan on line 1 Errors "
                                         "(PHP image 9.1)"])
        fl = mod.load_sibling(mod._HERE / "ps-flashlight-run.py", "ps_flashlight_run")
        with mock.patch.object(mod, "load_sibling", lambda *a: fl), \
                mock.patch.object(fl, "docker_available", lambda: False):
            r = mod.lint_php(m)
        ok &= check("lint_php: docker absen -> skipped, tanpa catatan",
                    r.get("skipped") and r["notes"] == [])
        with mock.patch.object(mod, "load_sibling", lambda *a: fl), \
                mock.patch.object(fl, "docker_available", lambda: True), \
                mock.patch.object(fl, "image_present", lambda ref: False):
            r = mod.lint_php(m)
        ok &= check("lint_php: image absen -> skipped menyebut image, tak di-pull",
                    "tak ada lokal" in r.get("skipped", ""))
        clean_m = _module(Path(td) / "bersih")
        rc0, out0, _ = _run([str(clean_m), "--no-php-lint"])
        with mock.patch.object(mod, "lint_php",
                               lambda md, cfg=None: {"checked": 1, "versions": ["9.1"],
                                                     "notes": ["x: Parse error"]}):
            rc, out, _ = _run([str(clean_m)])
        ok &= check("main: module bersih + catatan php -> clean false, exit 1",
                    rc0 == 0 and rc == 1 and json.loads(out)["clean"] is False
                    and json.loads(out)["php_lint"]["notes"] == ["x: Parse error"])
        rc, out, _ = _run([str(m), "--no-php-lint"])
        ok &= check("--no-php-lint: tanpa bagian php_lint", "php_lint" not in json.loads(out))
    with tempfile.TemporaryDirectory() as td:
        # File helper *.php di bawah tests/scenarios/** & tests/e2e/** ikut di-lint, UTUH.
        m = _module(td, scenarios={"a.json": {"name": "a", "given": [], "when": "upgrade",
                                              "then": []}})
        (m / "tests" / "scenarios" / "helpers").mkdir()
        (m / "tests" / "scenarios" / "helpers" / "seed.php").write_text(
            "<?php\n$x = 1;\n$y = ;\n", encoding="utf-8")
        (m / "tests" / "e2e" / "lib").mkdir(parents=True)
        (m / "tests" / "e2e" / "lib" / "ok.php").write_text("<?php echo 1;\n", encoding="utf-8")
        sn = mod.php_snippets(m)
        ok &= check("php_snippets: helper *.php rekursif di tests/scenarios & tests/e2e, utuh",
                    [(w, f) for w, _c, f in sn] == [("tests/scenarios/helpers/seed.php", True),
                                                    ("tests/e2e/lib/ok.php", True)])
        written = {}

        def fake_run2(cmd, **kw):
            lint_dir = Path(cmd[cmd.index("-v") + 1].split(":")[0])
            for f in sorted(lint_dir.glob("*.php")):
                written[f.name] = f.read_text(encoding="utf-8")
            return subprocess.CompletedProcess(
                cmd, 0, "0000.php\tPHP Parse error: syntax error in /lint/0000.php on line 3\n", "")
        res = mod.php_lint(sn, {"9.1": "img:9.1.4-nginx"}, run=fake_run2)
        ok &= check("php_lint: file utuh ditulis apa adanya (tanpa `<?php ` ganda)",
                    written.get("0000.php") == "<?php\n$x = 1;\n$y = ;\n"
                    and written.get("0001.php") == "<?php echo 1;\n")
        ok &= check("php_lint: catatan file helper menyebut path & 'file', baris = baris file",
                    res["notes"] == ["tests/scenarios/helpers/seed.php: PHP Parse error: syntax "
                                     "error in file on line 3 (PHP image 9.1)"])
    with tempfile.TemporaryDirectory() as td:
        m = _module(td)
        ok &= check("module tanpa potongan PHP -> checked 0 tanpa Docker",
                    mod.lint_php(m) == {"checked": 0, "versions": [], "notes": []})
    return ok


def main():
    ok = True
    print("\n[ps-spec-lint]")
    with tempfile.TemporaryDirectory() as td:
        m = _module(td)
        rc, out, _ = _run([str(m)])
        res = json.loads(out)
        ok &= check("module tanpa tests/ -> bersih, exit 0",
                    rc == 0 and res["clean"] and res["e2e"] == {"scenarios": [], "notes": [],
                                                                      "no_requires": []}
                    and res["scenario"] == {"scenarios": [], "notes": []})
    with tempfile.TemporaryDirectory() as td:
        m = _module(td,
                    e2e={"ok.json": {"name": "ok", "steps": [{"action": "goto", "path": "/"},
                                                            {"action": "expect_no_fatal"}]},
                         "bad.json": {"name": "bad", "steps": [{"action": "click"}]}},
                    scenarios={"s.json": {"name": "s", "then": [{"query": "SELECT 1 FROM ps_x",
                                                                 "expect": "1"}]}})
        rc, out, _ = _run([str(m)])
        res = json.loads(out)
        e2e = mod.load_sibling(HERE.parent / "ps-e2e-run.py", "e")
        scen = mod.load_sibling(HERE.parent / "ps-scenario-run.py", "s")
        ok &= check("ada catatan -> clean false, exit 1", rc == 1 and res["clean"] is False)
        ok &= check("catatan E2E = catatan ps-e2e-run.discover_scenarios",
                    res["e2e"]["notes"] == e2e.discover_scenarios(m)[1]
                    and res["e2e"]["scenarios"] == ["ok"])
        ok &= check("catatan Lapis 5 = catatan ps-scenario-run.discover_scenarios",
                    res["scenario"]["notes"] == scen.discover_scenarios(m)[1]
                    and len(res["scenario"]["notes"]) == 1 and res["scenario"]["scenarios"] == [])
        outfile = Path(td) / "o.json"
        rc2, out2, _ = _run([str(m), "-o", str(outfile)])
        ok &= check("-o menulis file, stdout kosong",
                    rc2 == 1 and out2 == "" and json.loads(outfile.read_text())["clean"] is False)
    rc, _, err = _run(["/tmp/tak-ada-folder-psm-lint"])
    ok &= check("module bukan folder -> exit 2", rc == 2 and "bukan folder" in err)
    if BANKWIRE.is_dir():
        rc, out, _ = _run([str(BANKWIRE)])
        res = json.loads(out)
        # Jumlah minimum, bukan persis: spec bankwire bertambah tiap module itu dikembangkan.
        ok &= check("bankwire bersih (>= 5 spec E2E, >= 3 skenario Lapis 5, tanpa catatan)",
                    rc == 0 and res["clean"] is True and len(res["e2e"]["scenarios"]) >= 5
                    and len(res["scenario"]["scenarios"]) >= 3)
    ok &= test_no_requires()
    ok &= test_php_lint()
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
