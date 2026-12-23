#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-verdict-fresh.py — vonis dibandingkan dengan isi module sekarang (sidik yang sama
dengan ps-aggregate); source berubah sesudah vonis -> basi (paymentconfirmation 2026-12-15).

Jalankan: uv run scripts/tests/test-ps-verdict-fresh.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "ps-verdict-fresh.py"


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pl = _load("ps-plan-layers.py", "ps_plan_layers")


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(mod, rep, *extra):
    r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep), *extra],
                       capture_output=True, text=True)
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else None
    except json.JSONDecodeError:
        out = None
    return r, out


def write_verdict(mod, rep, name, ready=True):
    data = {"module": "mymod", "ready": ready,
            "source_fingerprint": pl.e2e_fingerprint(mod.resolve(), str(rep), None),
            "layers_fingerprint": pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")}
    path = rep / name
    path.write_text(json.dumps(data), encoding="utf-8")
    old = time.time() - 60
    os.utime(path, (old, old))
    for f in mod.rglob("*"):   # isi module lebih tua dari vonis
        os.utime(f, (old - 60, old - 60))
    return path


def main():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        mod, rep = td / "mymod", td / "rep"
        (mod / "controllers").mkdir(parents=True)
        rep.mkdir()
        (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n")
        (mod / "controllers" / "admin.php").write_text("<?php\n// admin\n")
        r, out = run(mod, rep)
        ok &= check("belum ada vonis -> exit 2", r.returncode == 2 and "vonis" in r.stderr)
        write_verdict(mod, rep, "mymod-20261215-100000.json", ready=False)
        newest = write_verdict(mod, rep, "mymod-20261215-140438.json")
        (rep / "mymod-adversarial.json").write_text("{}")
        r, out = run(mod, rep)
        ok &= check("isi sama -> segar, exit 0, vonis terbaru dipilih",
                    r.returncode == 0 and out["fresh"] is True and out["ready"] is True
                    and out["verdict"].endswith("mymod-20261215-140438.json")
                    and out["stale_scopes"] == [])
        (mod / "README.md").write_text("# dok\n")
        (mod / ".psm-develop-plan.md").write_text("rencana\n")
        r, out = run(mod, rep)
        ok &= check("dokumentasi & catatan psm berubah -> tetap segar", r.returncode == 0 and out["fresh"])
        (mod / "controllers" / "admin.php").write_text("<?php\n// admin data-pc-moderate\n")
        r, out = run(mod, rep)
        ok &= check("source berubah sesudah vonis -> basi, exit 1, file disebut, stderr BASI",
                    r.returncode == 1 and out["fresh"] is False
                    and set(out["stale_scopes"]) == {"source_fingerprint", "layers_fingerprint"}
                    and out["changed_since_verdict"] == ["controllers/admin.php"]
                    and "BASI" in r.stderr)
        (mod / "controllers" / "admin.php").write_text("<?php\n// admin\n")
        (mod / "tests" / "e2e").mkdir(parents=True)
        (mod / "tests" / "e2e" / "fo-new.json").write_text("{}")
        r, out = run(mod, rep)
        ok &= check("hanya spec E2E baru -> basi di cakupan E2E saja",
                    r.returncode == 1 and out["stale_scopes"] == ["source_fingerprint"])
        cfg = rep / "psm-config.json"
        cfg.write_text("{}")
        pr = subprocess.run([sys.executable, str(HERE / "ps-plan-layers.py"), str(mod),
                             "--reports-dir", str(rep), "--session", "abcdefghij012345",
                             "--config", str(cfg), "--per-version", "--multistore", "tidak"],
                            capture_output=True, text=True)
        cmd = (json.loads(pr.stdout).get("next_commands") or {}).get("verdict_fresh") or "" \
            if pr.returncode == 0 else ""
        ok &= check("plan: next_commands.verdict_fresh = skrip ini + --reports-dir + --config",
                    "ps-verdict-fresh.py" in cmd and f"--reports-dir {rep}" in cmd
                    and f"--config {cfg}" in cmd)
        r, out = run(mod, rep, "--verdict", str(newest.with_name("nope.json")))
        ok &= check("--verdict tak ada -> exit 2", r.returncode == 2)
        bad = rep / "mymod-20261215-150000.json"
        bad.write_text(json.dumps({"ready": True}))
        r, out = run(mod, rep)
        ok &= check("vonis tanpa sidik -> exit 2 menyebutnya", r.returncode == 2 and "sidik" in r.stderr)
    print("SEMUA LOLOS" if ok else "ADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
