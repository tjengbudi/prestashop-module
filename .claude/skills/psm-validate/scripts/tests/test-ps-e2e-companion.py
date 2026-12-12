#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test module PENDAMPING Lapis 4 (`psm_e2e_extra_modules`, `requires_modules` /
`absent_modules`) — tanpa Docker/Playwright nyata.

Fitur ini pernah hidup hanya di salinan skill project PaymentConfirmation (Jul–Nov 2026) dan
hilang tanpa jejak saat skill ditimpa install dari repo: spec bersyarat lalu jalan TANPA gerbang
(merah/hijau palsu bergantung dunia), kemudian dilewati sebagai kunci tak dikenal. File ini
menguncinya: parser path (absolut + penurunan root repo), mount, install + verifikasi ps_module,
penyaringan per dunia, urutan install, sidik bukti, dan identitas keeper warm.

Jalankan: uv run scripts/tests/test-ps-e2e-companion.py
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / filename)
    assert spec and spec.loader, f"tak bisa memuat {filename}"
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


mod = _load("ps_e2e_run", "ps-e2e-run.py")
fl = mod.fl
pl = _load("ps_plan_layers", "ps-plan-layers.py")


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def _module(root, name, files=None):
    d = Path(root) / name
    d.mkdir(parents=True)
    (d / "config.xml").write_text(f"<module><name>{name}</name><version>1.0.0</version></module>")
    (d / f"{name}.php").write_text("<?php\n")
    for rel, body in (files or {}).items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(body)
    return d


class _CP:
    def __init__(self, out="", err="", rc=0):
        self.stdout, self.stderr, self.returncode = out, err, rc


def _cek_parse_extra_modules():
    ok = True
    print("\n[parse_extra_modules]")
    with tempfile.TemporaryDirectory() as td:
        bw = _module(td, "bankwire")
        repo = Path(td) / "checkout" / "bankwire"
        _module(repo / "modules", "bankwire")
        cwd = os.getcwd()
        try:
            os.chdir(td)
            got, err = fl.parse_extra_modules("bankwire")
        finally:
            os.chdir(cwd)
        ok &= check("relatif -> ABSOLUT (bind source compose di mkdtemp; relatif = mount kosong)",
                    err is None and got == [{"name": "bankwire", "path": str(bw.resolve())}])
        got, err = fl.parse_extra_modules([str(repo)])
        ok &= check("root checkout tanpa config.xml -> modules/<nama> (bukan unduhan Addons)",
                    err is None and got[0]["path"] == str((repo / "modules" / "bankwire").resolve()))
        got, err = fl.parse_extra_modules(f" {bw} , ,{bw}")
        ok &= check("string koma: spasi/entri kosong dibuang, nama ganda sekali",
                    err is None and [g["name"] for g in got] == ["bankwire"])
        got, err = fl.parse_extra_modules([str(Path(td) / "tak-ada")])
        ok &= check("folder tak ada -> error panggil (bukan vonis lapis)",
                    got is None and "tak-ada" in err)
        ok &= check("kosong / None -> tanpa pendamping",
                    fl.parse_extra_modules("") == ([], None) and fl.parse_extra_modules(None) == ([], None))
    return ok


def _cek_flashlight_surface():
    ok = True
    print("\n[flashlight: mount, install dari mount sendiri, verifikasi ps_module]")
    txt = fl._compose_file_text("db:1", "img:1", "h:1", "/src/mod", "1:80",
                                extra_module_dirs=["/abs/bankwire", "/abs/other"])
    ok &= check("compose: tiap pendamping read-only di mount-nya sendiri",
                "      - /abs/bankwire:/ps-extra-src-0:ro\n" in txt
                and "      - /abs/other:/ps-extra-src-1:ro\n" in txt
                and "      - /src/mod:/ps-module-src:ro\n" in txt)
    ok &= check("compose tanpa pendamping: tak ada mount tambahan",
                "ps-extra-src" not in fl._compose_file_text("db:1", "img:1", "h:1", "/src/mod"))
    ok &= check("INSTALL_BLOCK_SH menyalin dari $SRC, default /ps-module-src (module yang diuji)",
                '"${SRC:-/ps-module-src}"' in fl.INSTALL_BLOCK_SH)
    ok &= check("parse_registered: hanya PSM_NOT_REGISTERED yang vonis",
                fl.parse_registered("PSM_NOT_REGISTERED\n")["not_registered"]
                and fl.parse_registered("PSM_REGISTERED\n")["registered"]
                and not fl.parse_registered("PSM_NO_CONFIG")["not_registered"]
                and not fl.parse_registered("")["not_registered"])
    ok &= check("VERIFY_INSTALL_SH menulis kedua sentinel & membaca nama dari env",
                "PSM_NOT_REGISTERED" in fl.VERIFY_INSTALL_SH and 'getenv("MOD_NAME")' in fl.VERIFY_INSTALL_SH)
    return ok


def _cek_spec_keys_and_filter():
    ok = True
    print("\n[spec requires_modules/absent_modules + penyaringan per dunia]")
    step = [{"action": "goto", "path": "/"}, {"action": "expect_no_fatal"}]
    with tempfile.TemporaryDirectory() as td:
        mdir = Path(td) / "paymentconfirmation"
        e2e = mdir / "tests" / "e2e"
        e2e.mkdir(parents=True)
        specs = {
            "a-list.json": {"name": "list", "requires_modules": ["bankwire"], "steps": step},
            "b-gate.json": {"name": "gate", "absent_modules": "bankwire", "steps": step},
            "c-after.json": {"name": "after", "requires": ["list"], "steps": step},
            "d-plain.json": {"name": "plain", "steps": step},
            "e-bad.json": {"name": "bad", "requires_modules": {"x": 1}, "steps": step},
        }
        for n, body in specs.items():
            (e2e / n).write_text(json.dumps(body))
        found, notes = mod.discover_scenarios(mdir)
        by = {s["name"]: s for s in found}
        ok &= check("kunci prasyarat dibawa ke skenario (skalar jadi list)",
                    by["list"]["requires_modules"] == ["bankwire"]
                    and by["gate"]["absent_modules"] == ["bankwire"]
                    and by["plain"]["requires_modules"] == [] and by["plain"]["absent_modules"] == [])
        ok &= check("bentuk salah -> spec dilewati dgn catatan (bukan kunci tak dikenal)",
                    "bad" not in by and any("e-bad.json" in n and "requires_modules" in n for n in notes))
        smoke = mod.universal_smoke()
        run, skipped = mod.filter_scenarios_by_modules([smoke] + found, ["paymentconfirmation"])
        names = [s["name"] for s in run]
        why = {s["scenario"]: s["reason"] for s in skipped}
        ok &= check("dunia TANPA bankwire: list dilewati, gate jalan, smoke selalu jalan",
                    names[0] == mod.SMOKE_NAME and "gate" in names and "plain" in names
                    and "list" not in names and "bankwire" in why["list"])
        ok &= check("`requires` ke skenario yang dilewati ikut dilewati (beralasan)",
                    "after" not in names and "list" in why["after"])
        run, skipped = mod.filter_scenarios_by_modules(found, ["paymentconfirmation", "bankwire"])
        names = [s["name"] for s in run]
        ok &= check("dunia DENGAN bankwire: list & after jalan, gate dilewati (ABSEN dituntut)",
                    {"list", "after", "plain"} <= set(names) and "gate" not in names
                    and [s["scenario"] for s in skipped] == ["gate"])
    return ok


def _cek_install_extra_modules():
    ok = True
    print("\n[install_extra_modules: verifikasi ps_module, gagal tak membatalkan versi]")
    extras = [{"name": "bankwire", "path": "/abs/bankwire"}, {"name": "other", "path": "/abs/other"}]
    calls = []

    def fake_exec(script_out):
        def _exec(session, env, script, timeout):
            calls.append((dict(env), "verify" if script == fl.VERIFY_INSTALL_SH else "install"))
            return script_out(env, script)
        return _exec

    def outputs(env, script):
        if script == fl.VERIFY_INSTALL_SH:
            return _CP("PSM_NOT_REGISTERED\n" if env["MOD_NAME"] == "other" else "PSM_REGISTERED\n")
        return _CP("Install action on module succeeded\nPSM_INSTALL_OK\n")

    with mock.patch.object(fl, "_exec", fake_exec(outputs)):
        r = mod.install_extra_modules({}, extras, 30)
    ok &= check("tiap pendamping di-install dari mount-nya sendiri ($SRC per indeks)",
                [c[0].get("SRC") for c in calls if c[1] == "install"]
                == ["/ps-extra-src-0", "/ps-extra-src-1"])
    ok &= check("console sukses + terdaftar -> ok; console sukses + TAK terdaftar -> gagal + detail",
                r[0]["ok"] and r[0]["path"] == "/abs/bankwire"
                and not r[1]["ok"] and "ps_module" in r[1]["error"] and r[1]["detail"])
    ok &= check("installed_extra_names hanya yang ok", mod.installed_extra_names(r) == ["bankwire"])

    with mock.patch.object(fl, "_exec", fake_exec(lambda e, s: _CP("PSM_COPY_FAIL\n"))):
        r = mod.install_extra_modules({}, extras[:1], 30)
    ok &= check("salin gagal -> gagal beralasan", not r[0]["ok"] and "menyalin" in r[0]["error"])
    with mock.patch.object(fl, "_exec", fake_exec(lambda e, s: _CP("PSM_INSTALL_FAIL\n"))):
        r = mod.install_extra_modules({}, extras[:1], 30)
    ok &= check("core menolak -> gagal beralasan", not r[0]["ok"] and "menolak" in r[0]["error"])

    def verify_timeout(session, env, script, timeout):
        if script == fl.VERIFY_INSTALL_SH:
            raise subprocess.TimeoutExpired("docker", timeout)
        return _CP("PSM_INSTALL_OK\n")
    with mock.patch.object(fl, "_exec", verify_timeout):
        r = mod.install_extra_modules({}, extras[:1], 30)
    ok &= check("verifier tak berjalan (infra) -> vonis console dipertahankan", r[0]["ok"])
    return ok


def _cek_post_boot_order():
    ok = True
    print("\n[_post_boot: pendamping SEBELUM module yang diuji, skenario disaring]")
    order = []
    res = mod._version_res("9.1", "9.1.4", ["chromium"], False, boot="cold", boot_id="x")
    scen = [mod.universal_smoke(),
            {"name": "list", "source": "a.json", "steps": [], "requires": None,
             "requires_modules": ["bankwire"], "absent_modules": []}]

    def fake_extra(session, extras, timeout):
        order.append("extra")
        return [{"name": "bankwire", "path": "/b", "ok": False, "error": "x", "detail": None}]

    def fake_install(session, name, timeout):
        order.append("module")
        return {"ok": False}, "stop"   # berhenti sesudah install: drive tak disentuh
    kw = dict(ps_domain="h:1", admin_path="a", admin_email="e", admin_password="p",
              startup_timeout=1, op_timeout=1, nav_timeout=1, headed=False, screenshot_dir=None,
              parallel=False, sequential_browsers=False)
    with mock.patch.object(mod, "install_extra_modules", fake_extra), \
            mock.patch.object(mod, "install_module", fake_install):
        mod._post_boot(res, {}, "paymentconfirmation", "9.1", ["chromium"], scen,
                       extra_modules=[{"name": "bankwire", "path": "/b"}], **kw)
    ok &= check("urutan: install-extra lalu install module yang diuji", order == ["extra", "module"])
    ok &= check("hasil install pendamping & skenario dilewati tercatat di versi",
                res["extra_modules"][0]["name"] == "bankwire"
                and [s["scenario"] for s in res["skipped_scenarios"]] == ["list"])
    order.clear()
    res = mod._version_res("9.1", "9.1.4", ["chromium"], False, boot="warm", boot_id="x")
    with mock.patch.object(mod, "install_extra_modules", fake_extra), \
            mock.patch.object(mod, "install_module", fake_install):
        mod._post_boot(res, {}, "paymentconfirmation", "9.1", ["chromium"], scen,
                       extra_results=[{"name": "bankwire", "path": "/b", "ok": True}], **kw)
    ok &= check("iterasi warm: hasil keeper dipakai, pendamping TAK di-install ulang",
                order == ["module"] and res["skipped_scenarios"] == [])
    return ok


def _cek_args_and_fingerprint():
    ok = True
    print("\n[sumber daftar pendamping & sidik bukti]")
    with tempfile.TemporaryDirectory() as td:
        bw = _module(td, "bankwire", {"bankwire.php": "<?php // v1\n"})
        other = _module(td, "other")
        target = _module(td, "paymentconfirmation")
        cfg = Path(td) / "c.json"
        cfg.write_text(json.dumps({"psm_e2e_extra_modules": str(bw)}))
        ap = mod.build_parser()
        names = lambda argv: [e["name"] for e in mod.extra_modules_from_args(ap.parse_args(argv))[0]]
        ok &= check("--config psm_e2e_extra_modules dipakai",
                    names([str(target), "--config", str(cfg)]) == ["bankwire"])
        ok &= check("--extra-module-path menimpa config",
                    names([str(target), "--config", str(cfg), "--extra-module-path", str(other)])
                    == ["other"])
        ok &= check("--no-extra-modules -> dunia tanpa pendamping",
                    names([str(target), "--config", str(cfg), "--no-extra-modules"]) == [])
        extras, err = mod.extra_modules_from_args(
            ap.parse_args([str(target), "--extra-module-path", str(Path(td) / "x")]))
        ok &= check("path pendamping salah -> error input", extras is None and "x" in err)
        ok &= check("requested_extra_modules = jawaban yang sama untuk ps-run-layer",
                    [e["name"] for e in mod.requested_extra_modules([str(target), "--config", str(cfg)])]
                    == ["bankwire"])
        with contextlib.redirect_stderr(io.StringIO()):
            rc = mod.main([str(target), "--extra-module-path", str(target), "--versions", "9.1"])
        ok &= check("pendamping = module yang diuji -> exit 2", rc == 2)

        base = pl.source_fingerprint(target)
        ok &= check("tanpa pendamping: fingerprint E2E = fingerprint module (bukti lama tetap segar)",
                    pl.e2e_fingerprint(target, None, []) == base)
        with_bw = pl.e2e_fingerprint(target, None, pl.config_extra_modules(str(cfg)))
        ok &= check("dengan pendamping: fingerprint berbeda", with_bw != base)
        (bw / "bankwire.php").write_text("<?php // v2\n")
        ok &= check("source pendamping berubah -> bukti E2E basi",
                    pl.e2e_fingerprint(target, None, pl.config_extra_modules(str(cfg))) != with_bw)
        bad = Path(td) / "bad.json"
        bad.write_text(json.dumps({"psm_e2e_extra_modules": str(Path(td) / "hilang")}))
        try:
            pl.config_extra_modules(str(bad))
            raised = False
        except pl.PlanInputError:
            raised = True
        ok &= check("config menunjuk folder hilang -> PlanInputError (exit 2)", raised)
    return ok


CHECKS = (_cek_parse_extra_modules, _cek_flashlight_surface, _cek_spec_keys_and_filter,
          _cek_install_extra_modules, _cek_post_boot_order, _cek_args_and_fingerprint)


def test_companion_modules():
    """Gerbang pytest: tiap check mencetak PASS/FAIL; gagal satu = test gagal."""
    results = [c() for c in CHECKS]
    assert all(results), "baris FAIL: tercetak di atas"


def main():
    ok = all([c() for c in CHECKS])
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
