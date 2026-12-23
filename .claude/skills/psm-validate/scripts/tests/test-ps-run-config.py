#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test: versi target run hanya berasal dari config project.

Kontrak: (1) ps-run-config.py selalu me-resolve ulang dan menolak jatuh ke default; (2) cakupan
pemanggil hanya boleh menyempit; (3) versi di luar config butuh --confirmed-by dan ditandai di
<cfg>; (4) plan dan ps-run-layer menolak <cfg> yang basi atau melebar tanpa tanda itu.
Jalankan: uv run scripts/tests/test-ps-run-config.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
MAKER = SCRIPTS / "ps-run-config.py"

RESOLVER = '''import json, sys
from pathlib import Path
root = Path(sys.argv[sys.argv.index("--project-root") + 1])
state = json.loads((root / "state.json").read_text())
if state.get("fail"):
    print(state["fail"], file=sys.stderr); sys.exit(1)
cfg = {"psm_target_versions": state["versions"], "psm_e2e_browsers": state.get("browsers", "chromium,firefox"),
       "psm_reports_dir": str(root / "_bmad-output" / "psm-validate"), "psm_e2e_slots": "6"}
if "--key" in sys.argv:
    print(cfg[sys.argv[sys.argv.index("--key") + 1]])
else:
    print(json.dumps({**cfg, **state.get("extra", {})}))
'''


# Tes ini mengandalkan gerbang untuk berhenti sebelum Docker. Bila gerbangnya rusak, panggilan di
# bawah tak boleh mem-boot container sungguhan: daemon diarahkan ke soket yang tak ada.
NO_DOCKER = {**os.environ, "DOCKER_HOST": "unix:///nonexistent/psm-test.sock"}


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def project(td, versions="9.1", resolver=True, **state):
    root = Path(td).resolve()
    (root / "_bmad" / "psm" / "scripts").mkdir(parents=True)
    (root / "_bmad" / "config.toml").write_text("[modules.psm]\n", encoding="utf-8")
    if resolver:
        (root / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py").write_text(RESOLVER, encoding="utf-8")
    set_state(root, versions=versions, **state)
    (root / "modules" / "mymod").mkdir(parents=True)
    return root


def set_state(root, **state):
    (root / "state.json").write_text(json.dumps(state), encoding="utf-8")


def make(root, *extra):
    cp = subprocess.run([sys.executable, str(MAKER), "--project-root", str(root), *extra],
                        capture_output=True, text=True)
    return cp.returncode, (json.loads(cp.stdout) if cp.stdout.strip() else {}), cp.stderr


def test_maker():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = project(td, versions="9.1", extra={"kb_seed": {"status": "seeded"}, "warnings": ["catatan"]})
        rc, rep, _ = make(root)
        cfg_path = root / "_bmad-output" / "psm-validate" / "psm-config.json"
        cfg = json.loads(cfg_path.read_text())
        ok &= check("default: ditulis ke <psm_reports_dir>/psm-config.json dengan versi project",
                    rc == 0 and rep["config"] == str(cfg_path) and cfg["psm_target_versions"] == "9.1"
                    and rep["project_target_versions"] == "9.1" and rep["confirmed_by"] is None)
        ok &= check("field keadaan resolver tak ikut ke <cfg>; warnings diteruskan di laporan",
                    not {"kb_seed", "warnings"} & set(cfg) and rep["warnings"] == ["catatan"])
        set_state(root, versions="8.1,9.1")
        rc, rep, _ = make(root)
        ok &= check("selalu di-resolve ulang: file lama ditimpa dengan setelan project sekarang",
                    rc == 0 and json.loads(cfg_path.read_text())["psm_target_versions"] == "8.1,9.1")

        out = root / "r" / "copy.json"
        rc, rep, _ = make(root, "--out", str(out), "--versions", "9.1", "--browsers", "chromium")
        cfg = json.loads(out.read_text())
        ok &= check("cakupan pemanggil menyempit: versi & browser bagian dari project, tanpa tanda persetujuan",
                    rc == 0 and cfg["psm_target_versions"] == "9.1" and cfg["psm_e2e_browsers"] == "chromium"
                    and "psm_target_versions_confirmed_by" not in cfg)
        ok &= check("canary di dalam sel run: dibiarkan", rep["canary_cleared"] is None)
        set_state(root, versions="8.1,9.1", extra={"psm_e2e_canary": " 8.1 : Chromium "})
        rc, rep, _ = make(root, "--out", str(out), "--versions", "9.1")
        ok &= check("canary di luar versi run: dikosongkan dan dilaporkan",
                    rc == 0 and rep["canary_cleared"] == " 8.1 : Chromium "
                    and json.loads(out.read_text())["psm_e2e_canary"] == "")
        rc, rep, _ = make(root, "--out", str(out))
        ok &= check("canary di dalam sel project (trim, huruf kecil): dibiarkan",
                    rc == 0 and rep["canary_cleared"] is None
                    and json.loads(out.read_text())["psm_e2e_canary"] == " 8.1 : Chromium ")
        set_state(root, versions="8.1,9.1", extra={"psm_e2e_canary": "8.1"})
        rc, rep, _ = make(root, "--out", str(out), "--versions", "9.1")
        ok &= check("canary salah bentuk: dibiarkan apa adanya (plan yang menolak)",
                    rc == 0 and rep["canary_cleared"] is None
                    and json.loads(out.read_text())["psm_e2e_canary"] == "8.1")
        set_state(root, versions="8.1,9.1")
        make(root, "--out", str(out), "--versions", "9.1", "--browsers", "chromium")
        before = out.read_bytes()
        for label, extra in (("versi di luar config", ("--versions", "1.7.8,8.1,9.1")),
                             ("browser di luar config", ("--browsers", "webkit")),
                             ("--versions kosong", ("--versions", " , ")),
                             ("versi bukan angka", ("--versions", "9.x")),
                             ("versi dobel", ("--versions", "9.1,9.1")),
                             ("--confirmed-by tanpa --versions", ("--confirmed-by", "psm-cross-version"))):
            rc, rep, err = make(root, "--out", str(out), *extra)
            ok &= check(f"{label} -> exit 2, tak ada yang ditulis",
                        rc == 2 and rep == {} and err and out.read_bytes() == before)
        rc, rep, _ = make(root, "--out", str(out), "--versions", "1.7.8,8.1", "--confirmed-by", "psm-cross-version")
        cfg = json.loads(out.read_text())
        ok &= check("--confirmed-by: versi di luar config diterima dan ditandai beserta versi project",
                    rc == 0 and cfg["psm_target_versions"] == "1.7.8,8.1"
                    and cfg["psm_target_versions_confirmed_by"] == "psm-cross-version"
                    and cfg["psm_target_versions_project"] == "8.1,9.1" and rep["confirmed_by"] == "psm-cross-version")
        rc, rep, _ = make(root, "--out", str(out), "--versions", "9.1", "--confirmed-by", "psm-cross-version")
        ok &= check("--confirmed-by atas versi yang memang di config: tak ditandai",
                    rc == 0 and rep["confirmed_by"] is None
                    and "psm_target_versions_confirmed_by" not in json.loads(out.read_text()))
        before = out.read_bytes()
        set_state(root, versions="9.1", fail="config psm lama belum dipindahkan")
        rc, rep, err = make(root, "--out", str(out))
        ok &= check("resolver gagal -> exit 1 dengan sebabnya, tak jatuh ke default, file lama utuh",
                    rc == 1 and rep == {} and "config psm lama" in err and out.read_bytes() == before)
        rc, _, err = make("{project-root}")
        ok &= check("token {project-root} ditolak -> exit 2", rc == 2)
    with tempfile.TemporaryDirectory() as td:
        root = project(td, resolver=False)
        rc, rep, err = make(root)
        ok &= check("resolver tak ada -> exit 1, minta /bmad setup psm, tak menulis {}",
                    rc == 1 and "/bmad setup psm" in err and not (root / "_bmad-output").exists())
    return ok


def test_gate():
    ok = True
    fl = load("ps-flashlight-run")
    with tempfile.TemporaryDirectory() as td:
        root = project(td, versions="9.1")
        mod = root / "modules" / "mymod"
        reports = root / "_bmad-output" / "psm-validate"
        make(root)
        cfg = reports / "psm-config.json"

        def gate(path=cfg):
            try:
                fl.project_config_gate(str(path), str(mod))
                return None
            except fl.CellConfigError as e:
                return str(e)

        ok &= check("gerbang: <cfg> = config project -> lolos", gate() is None)
        wide = reports / "wide.json"
        wide.write_text(json.dumps({**json.loads(cfg.read_text()), "psm_target_versions": "1.7.8,8.1,9.1"}))
        why = gate(wide) or ""
        ok &= check("gerbang: <cfg> melebar dari config project -> ditolak, menyebut versi dan config",
                    "1.7.8, 8.1" in why and "psm_target_versions project (9.1)" in why)
        empty = reports / "empty.json"
        empty.write_text("{}")
        ok &= check("gerbang: <cfg> `{}` (default skrip tiga versi) di project 9.1 -> ditolak",
                    "1.7.8, 8.1" in (gate(empty) or ""))
        make(root, "--out", str(wide), "--versions", "8.1,9.1", "--confirmed-by", "psm-cross-version")
        ok &= check("gerbang: <cfg> melebar dengan tanda persetujuan -> lolos", gate(wide) is None)
        set_state(root, versions="9.1", fail="config rusak")
        ok &= check("gerbang: config project tak terbaca -> ditolak (tak diam-diam lolos)",
                    "versi target tak diketahui" in (gate() or ""))
        set_state(root, versions="9.1")
        ok &= check("gerbang: tanpa --config -> tak ada yang dibandingkan",
                    fl.project_config_gate(None, str(mod)) is None)
    with tempfile.TemporaryDirectory() as td:
        lone = Path(td) / "cfg.json"
        lone.write_text(json.dumps({"psm_target_versions": "1.7.8,8.1,9.1"}))
        ok &= check("gerbang: di luar project BMad -> tak ada yang dibandingkan",
                    fl.project_config_gate(str(lone), td) is None)
    return ok


def test_callers_stop():
    """Plan dan ps-run-layer berhenti (exit 2) sebelum menjalankan apa pun."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = project(td, versions="9.1")
        mod = root / "modules" / "mymod"
        (mod / "mymod.php").write_text("<?php\n", encoding="utf-8")
        reports = root / "_bmad-output" / "psm-validate"
        make(root)
        cfg = reports / "psm-config.json"
        wide = reports / "wide.json"
        wide.write_text(json.dumps({**json.loads(cfg.read_text()), "psm_target_versions": "1.7.8,8.1,9.1"}))

        def plan(config, *extra):
            return subprocess.run([sys.executable, str(SCRIPTS / "ps-plan-layers.py"), str(mod), "--session",
                                   "abcdefgh12345678", "--reports-dir", str(reports), "--config", str(config),
                                   *extra], capture_output=True, text=True)

        def layer(config, versions):
            return subprocess.run([sys.executable, str(SCRIPTS / "ps-run-layer.py"), "--layer", "flashlight", "--module",
                                   str(mod), "--versions", versions, "--reports-dir", str(reports),
                                   *(["--config", str(config)] if config else [])], capture_output=True, text=True,
                                  env=NO_DOCKER, timeout=120)

        cp = plan(cfg)
        ok &= check("plan: <cfg> dari ps-run-config.py -> rencana hanya untuk versi project",
                    cp.returncode == 0 and json.loads(cp.stdout)["versions"] == ["9.1"])
        cp = plan(wide)
        ok &= check("plan: <cfg> melebar -> exit 2, tanpa rencana di stdout",
                    cp.returncode == 2 and cp.stdout.strip() == "" and "di luar psm_target_versions project" in cp.stderr)
        cp = plan(cfg, "--versions", "1.7.8,8.1,9.1")
        ok &= check("plan: --versions di luar <cfg> -> exit 2", cp.returncode == 2 and "bukan versi terkonfigurasi" in cp.stderr)
        cp = layer(wide, "1.7.8,8.1,9.1")
        ok &= check("ps-run-layer Lapis 2: <cfg> melebar -> exit 2",
                    cp.returncode == 2 and "di luar psm_target_versions project" in cp.stderr)
        cp = layer(cfg, "1.7.8,8.1,9.1")
        ok &= check("ps-run-layer Lapis 2: --versions di luar <cfg> -> exit 2",
                    cp.returncode == 2 and "bukan versi terkonfigurasi" in cp.stderr)
        cp = layer(None, "1.7.8,8.1,9.1")
        ok &= check("ps-run-layer Lapis 2: tanpa --config padahal psm-config.json ada -> exit 2",
                    cp.returncode == 2 and "--config tak diberikan" in cp.stderr)
        # Skrip lapis yang dipanggil langsung, tanpa --config: versi dari config project.
        def scan(*extra):
            return subprocess.run([sys.executable, str(SCRIPTS / "ps-static-scan.py"), str(mod), *extra],
                                  capture_output=True, text=True)

        cp = scan()
        ok &= check("ps-static-scan tanpa --config dan tanpa --versions -> hanya versi project",
                    cp.returncode in (0, 1) and list(json.loads(cp.stdout)["versions"]) == ["9.1"])
        cp = scan("--versions", "1.7.8,8.1,9.1")
        ok &= check("ps-static-scan --versions = default skrip -> diganti versi project",
                    list(json.loads(cp.stdout)["versions"]) == ["9.1"])
        cp = scan("--versions", "8.1,9.1")
        ok &= check("ps-static-scan --versions di luar config project -> exit 2, tanpa hasil",
                    cp.returncode == 2 and cp.stdout.strip() == "" and "8.1 di luar versi target" in cp.stderr)
        cp = scan("--versions", "8.1,9.1", "--config", str(wide))
        ok &= check("ps-static-scan --config melebar -> exit 2",
                    cp.returncode == 2 and "di luar psm_target_versions project" in cp.stderr)
        # ps-fact-probe / ps-perf-probe memakai panggilan yang sama, tapi berhenti lebih dulu
        # tanpa file spec-nya, jadi tak ikut di sini.
        for script in ("ps-flashlight-run.py", "ps-scenario-run.py", "ps-deprecated-scan.py"):
            cp = subprocess.run([sys.executable, str(SCRIPTS / script), str(mod), "--versions", "8.1"],
                                capture_output=True, text=True, env=NO_DOCKER, timeout=120)
            ok &= check(f"{script} --versions di luar config project -> exit 2 sebelum Docker",
                        cp.returncode == 2 and "8.1 di luar versi target" in cp.stderr)
        # Config project berubah sesudah <cfg> dibuat: berhenti, bukan peringatan.
        later = time.time() + 30
        os.utime(root / "_bmad" / "config.toml", (later, later))
        cp = plan(cfg)
        ok &= check("plan: <cfg> basi -> exit 2 dengan perintah ps-run-config.py, tanpa rencana",
                    cp.returncode == 2 and cp.stdout.strip() == "" and "ps-run-config.py" in cp.stderr
                    and "config project berubah" in cp.stderr)
    return ok


def main():
    results = [test_maker(), test_gate(), test_callers_stop()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
