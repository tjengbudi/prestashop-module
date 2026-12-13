#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-wrap-up.py — aturan Gabung Lapis 3, visual-pending, dan urutan wrap-up.

Jalankan: uv run scripts/tests/test-ps-wrap-up.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "ps-wrap-up.py"


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wu = _load("ps-wrap-up.py", "ps_wrap_up")
pl = _load("ps-plan-layers.py", "ps_plan_layers_wu")
agg = _load("ps-aggregate.py", "ps_aggregate_wu")

S = "abcdefghij012345"
OTHER = "zzzzzzzzzz999999"
SFP, LFP = "s" * 64, "l" * 64
VERS = ["1.7.8", "8.1", "9.1"]


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def lens(tag, sev="error", versions=None, scope=None):
    return {"versions": scope or list(VERS),
            "findings": [{"id": f"adv-{tag}-1", "severity": sev, "message": f"{tag} salah",
                          "location": "mymod.php:3", "fix": "perbaiki",
                          "versions": versions or []}]}


def ids(payload):
    return [f["id"] for f in payload["findings"]]


def test_merge_rules():
    ok = True
    existing = {"versions": ["9.1"], "findings": [
        {"id": "adv-old-1", "severity": "error", "message": "lama"},                       # lama tanpa cap
        {"id": "adv-run-1", "severity": "error", "message": "sesi lain", "origin": "adversarial",
         "session": OTHER, "source_fingerprint": SFP, "layers_fingerprint": LFP},
        {"id": "adv-inl-1", "severity": "warning", "message": "lensa inline lebih dulu",
         "origin": "adversarial", "session": S, "source_fingerprint": "x" * 64,
         "layers_fingerprint": LFP},
        {"id": "vis-ok", "severity": "error", "message": "visual sama", "origin": "visual",
         "session": S, "source_fingerprint": SFP, "versions": ["9.1"]},
        {"id": "vis-old", "severity": "error", "message": "visual basi", "origin": "visual",
         "session": S, "source_fingerprint": "y" * 64},
    ], "reviewed": {"session": OTHER}, "note": "dipertahankan"}
    out = wu.merge_lenses(existing, [lens("sec"), lens("cart", scope=["8.1", "9.1"])],
                          session=S, source_fp=SFP, layers_fp=LFP, multistore="ya")
    got = ids(out)
    ok &= check("aturan 1: Lapis 3 lama (tanpa cap / sesi lain) dibuang",
                "adv-old-1" not in got and "adv-run-1" not in got)
    ok &= check("aturan 1: lensa review ini (sesi sama, layers_fingerprint sama) bertahan",
                "adv-inl-1" in got)
    ok &= check("aturan 2: visual fingerprint sama bertahan, beda dibuang",
                "vis-ok" in got and "vis-old" not in got)
    new = [f for f in out["findings"] if f["id"] in ("adv-sec-1", "adv-cart-1")]
    ok &= check("aturan 3: temuan lensa dicap origin/session/source_fp/layers_fp",
                len(new) == 2 and all(f["origin"] == "adversarial" and f["session"] == S
                                      and f["source_fingerprint"] == SFP
                                      and f["layers_fingerprint"] == LFP for f in new))
    ok &= check("aturan 4: versions = union lensa (+ lama krn ada yang dipertahankan)",
                out["versions"] == ["9.1", "1.7.8", "8.1"])
    ok &= check("aturan 5: reviewed {session, source_fp, layers_fp, multistore}",
                out["reviewed"] == {"session": S, "source_fingerprint": SFP,
                                    "layers_fingerprint": LFP, "multistore": "ya"})
    ok &= check("key lain file adversarial tak dibuang", out.get("note") == "dipertahankan")
    out = wu.merge_lenses({"versions": ["1.7.8", "8.1", "9.1"], "findings": [
        {"id": "adv-old-1", "severity": "error", "message": "lama"}]},
        [lens("sec", scope=["9.1"])], session=S, source_fp=SFP, layers_fp=LFP, multistore="none")
    ok &= check("aturan 4: tanpa yang dipertahankan -> cakupan lama tak ikut",
                out["versions"] == ["9.1"] and ids(out) == ["adv-sec-1"])
    return ok


def test_merge_visual():
    ok = True
    existing = {"versions": ["9.1"], "findings": [
        {"id": "adv-sec-1", "severity": "error", "message": "x", "origin": "adversarial"}]}
    pending = {"versions": ["8.1"], "findings": [
        {"id": "vis-1", "severity": "error", "message": "layout ambruk", "session": S,
         "source_fingerprint": SFP, "versions": ["8.1"]},
        {"id": "vis-2", "severity": "error", "message": "sesi lain", "session": OTHER,
         "source_fingerprint": SFP},
        {"id": "vis-3", "severity": "error", "message": "fp lain", "session": S,
         "source_fingerprint": "q" * 64}]}
    out, merged, skipped = wu.merge_visual(existing, pending, session=S, source_fp=SFP)
    ok &= check("visual: hanya entri sesi ini & fingerprint sekarang", merged == 1
                and skipped == 2 and ids(out) == ["adv-sec-1", "vis-1"])
    v = out["findings"][1]
    ok &= check("visual: dicap origin visual, session & fingerprint dipertahankan",
                v["origin"] == "visual" and v["session"] == S and v["source_fingerprint"] == SFP)
    ok &= check("visual: tak menimpa temuan yang ada", out["findings"][0] == existing["findings"][0])
    ok &= check("visual: versions di-union", out["versions"] == ["9.1", "8.1"])
    again, merged2, _ = wu.merge_visual(out, pending, session=S, source_fp=SFP)
    ok &= check("visual: idempoten (entri sama tak digandakan)",
                merged2 == 0 and ids(again) == ["adv-sec-1", "vis-1"])
    return ok


def make_module(tmp):
    mod = tmp / "mymod"
    mod.mkdir()
    (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n", encoding="utf-8")
    (mod / "index.php").write_text("<?php\n", encoding="utf-8")
    rep = tmp / "rep"
    rep.mkdir()
    cfg = rep / "psm-config.json"
    cfg.write_text("{}", encoding="utf-8")
    return mod, rep, cfg


def write_lenses(rep, mod, payloads):
    lfp = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
    for name, payload in payloads.items():
        pl.lens_path(str(rep), "mymod", name, lfp, S).write_text(json.dumps(payload),
                                                                  encoding="utf-8")
    return lfp


def run(mod, rep, cfg, *extra):
    return subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                           "--session", S, "--config", str(cfg), "--multistore", "none", *extra],
                          capture_output=True, text=True)


def test_lens_step_gates():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        adv = rep / "mymod-adversarial.json"
        write_lenses(rep, mod, {"sec": lens("sec"), "cart": lens("cart")})
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("lensa belum lengkap tanpa --inline -> exit 2, tak ada yang ditulis",
                    r.returncode == 2 and "belum lengkap" in r.stderr and not adv.exists())
        r = run(mod, rep, cfg, "--lenses-only", "--inline")
        summ = json.loads(r.stdout) if r.returncode == 0 else {}
        ok &= check("--inline: lensa yang ada digabung; ringkasan errors",
                    summ.get("merged_lenses") == ["sec", "cart"] and summ.get("errors") == 2)
        ok &= check("lensa yang tergabung dihapus", not list(rep.glob("mymod-lens-*")))
        write_lenses(rep, mod, {"xver": lens("xver", sev="warning")})
        r = run(mod, rep, cfg, "--lenses-only", "--inline")
        merged = json.loads(adv.read_text())
        ok &= check("fallback inline: lensa berikutnya tak menghapus lensa review ini",
                    sorted(ids(merged)) == ["adv-cart-1", "adv-sec-1", "adv-xver-1"])
        # kembalian tak lolos bentuk -> exit 2, file adversarial tak berubah
        before = adv.read_text()
        bad = {"versions": VERS, "findings": [{"id": "adv-perf-1", "severity": "critical",
                                               "message": "x"}]}
        write_lenses(rep, mod, {"sec": lens("sec"), "cart": lens("cart"),
                                "xver": lens("xver"), "perf": bad})
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("kembalian lensa tak sah -> exit 2 menyebut lensanya, file tak berubah",
                    r.returncode == 2 and "lensa perf" in r.stderr and adv.read_text() == before)
        for f in rep.glob("mymod-lens-*"):
            f.unlink()
        # lensa atas isi lain dibuang
        stale = pl.lens_path(str(rep), "mymod", "sec", "0" * 64, S)
        stale.write_text(json.dumps(lens("sec")), encoding="utf-8")
        other = pl.lens_path(str(rep), "mymod", "cart",
                             pl.source_fingerprint(mod.resolve(), str(rep), scope="layers"), OTHER)
        other.write_text(json.dumps(lens("cart")), encoding="utf-8")
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("lensa sesi ini atas isi lain dibuang; sesi lain (hidup) dibiarkan; tak digabung",
                    r.returncode == 0 and not stale.exists() and other.exists()
                    and json.loads(r.stdout)["discarded_lenses"] == [stale.name]
                    and adv.read_text() == before)
        os.utime(other, (1, 1))
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("lensa sesi lain > 24 jam disapu",
                    r.returncode == 0 and not other.exists()
                    and json.loads(r.stdout)["discarded_lenses"] == [other.name])
        # file adversarial rusak tak pernah ditimpa
        adv.write_text("{rusak", encoding="utf-8")
        write_lenses(rep, mod, {k: lens(k) for k in pl.LENSES})
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("file adversarial rusak -> exit 2, tak ditimpa diam-diam",
                    r.returncode == 2 and adv.read_text() == "{rusak")
    return ok


def test_full_wrap_up():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        r = run(mod, rep, cfg)
        ok &= check("tanpa Lapis 3 segar & tanpa lensa -> exit 2 sebelum agregat",
                    r.returncode == 2 and "Lapis 3 tak segar" in r.stderr
                    and "[agregat]" not in r.stderr)
        # Lapis 1 per-versi semua target -> kanonik ditulis, wrap-up memakainya
        subprocess.run([sys.executable, str(HERE / "ps-static-scan.py"), str(mod), "--versions",
                        ",".join(VERS), "--reports-dir", str(rep), "--per-version", "--session",
                        S, "--config", str(cfg)], capture_output=True, text=True)
        write_lenses(rep, mod, {k: lens(k, sev="warning") for k in pl.LENSES})
        sfp = pl.e2e_fingerprint(mod.resolve(), str(rep), None)
        pending = rep / "mymod-visual-pending.json"
        pending.write_text(json.dumps({"versions": ["9.1"], "findings": [
            {"id": "vis-1", "severity": "error", "message": "ambruk", "session": S,
             "source_fingerprint": sfp, "versions": ["9.1"]},
            {"id": "vis-2", "severity": "error", "message": "lain", "session": OTHER,
             "source_fingerprint": sfp}]}), encoding="utf-8")
        r = run(mod, rep, cfg)
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("wrap-up: lensa digabung lalu visual sesi ini (origin visual)",
                    sorted(ids(adv)) == ["adv-cart-1", "adv-perf-1", "adv-sec-1",
                                         "adv-xver-1", "vis-1"]
                    and adv["findings"][-1]["origin"] == "visual")
        ok &= check("wrap-up: file visual-pending dihapus", not pending.exists())
        ok &= check("wrap-up: Lapis 1 kanonik segar dipakai, tak dipindai ulang",
                    "Lapis 1 kanonik segar" in r.stderr)
        ok &= check("wrap-up: merge-only flashlight & tampilan e2e dijalankan",
                    "[merge-only flashlight]" in r.stderr and "[merge-only e2e" in r.stderr
                    and "[merge-only scenario]" not in r.stderr)
        try:
            last = json.loads(r.stdout.strip().splitlines()[-1])
            verdict = json.loads(Path(last["verdict"]).read_text())
        except (json.JSONDecodeError, IndexError, KeyError, TypeError, OSError):
            last, verdict = {}, None
        ok &= check("wrap-up: baris terakhir stdout menunjuk JSON vonis agregat; exit ikut agregat",
                    isinstance(verdict, dict) and last.get("aggregate_exit") == r.returncode
                    and r.returncode in (0, 1) and verdict.get("ready") is False)
        ok &= check("vonis agregat bercap source_fingerprint & layers_fingerprint isi sekarang",
                    (verdict or {}).get("source_fingerprint") == sfp
                    and (verdict or {}).get("layers_fingerprint")
                    == pl.source_fingerprint(mod.resolve(), str(rep), scope="layers"))
        ok &= check("wrap-up: vonis 9.1 memuat temuan visual pemblokir",
                    "vis-1" in json.dumps((verdict or {}).get("versions", {}).get("9.1", {})))
        # Kedua kalinya: Lapis 3 segar (reuse) -> tanpa lensa pun lolos gerbang
        (rep / "mymod-static.json").unlink()
        r = run(mod, rep, cfg)
        ok &= check("wrap-up ulang: reuse Lapis 3, Lapis 1 kanonik basi -> dipindai",
                    r.returncode in (0, 1) and "Lapis 1 kanonik dipindai" in r.stderr
                    and (rep / "mymod-static.json").exists())
        r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--config", str(cfg), "--multistore", "ya"],
                           capture_output=True, text=True)
        ok &= check("multistore beda dari review -> Lapis 3 tak segar -> exit 2",
                    r.returncode == 2 and "multistore" in r.stderr)
    return ok


def test_cli_inputs():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                            "--session", "BAD", "--config", str(cfg), "--multistore", "none"],
                           capture_output=True, text=True)
        ok &= check("--session salah bentuk -> exit 2", r.returncode == 2)
        r = run(mod, rep, cfg, "--versions", "7.0")
        ok &= check("--versions di luar terkonfigurasi -> exit 2", r.returncode == 2)
        r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--multistore", "none"], capture_output=True, text=True)
        ok &= check("psm-config.json ada tapi --config tak diberi -> exit 2", r.returncode == 2)
    return ok


def main():
    results = [f() for f in (test_merge_rules, test_merge_visual, test_lens_step_gates,
                             test_full_wrap_up, test_cli_inputs)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
