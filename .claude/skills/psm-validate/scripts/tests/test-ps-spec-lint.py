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


def main():
    ok = True
    print("\n[ps-spec-lint]")
    with tempfile.TemporaryDirectory() as td:
        m = _module(td)
        rc, out, _ = _run([str(m)])
        res = json.loads(out)
        ok &= check("module tanpa tests/ -> bersih, exit 0",
                    rc == 0 and res["clean"] and res["e2e"] == {"scenarios": [], "notes": []}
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
        ok &= check("bankwire bersih (5 spec E2E, 3 skenario Lapis 5)",
                    rc == 0 and len(res["e2e"]["scenarios"]) == 5
                    and len(res["scenario"]["scenarios"]) == 3)
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
