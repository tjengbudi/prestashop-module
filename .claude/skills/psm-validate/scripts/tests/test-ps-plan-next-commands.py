#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-plan-layers.py: `adversarial` (reuse Lapis 3 + multistore + lensa menunggu)
dan `next_commands` di output per-versi. File terpisah dari test-ps-plan-layers.py supaya
derivasi tier/canary di sana tetap satu pemilik.

Jalankan: uv run scripts/tests/test-ps-plan-next-commands.py
"""
import importlib.util
import json
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PLAN = HERE / "ps-plan-layers.py"
_spec = importlib.util.spec_from_file_location("ps_plan_layers_nc", PLAN)
pl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pl)

S = "abcdefghij012345"
VERS = ["1.7.8", "8.1", "9.1"]


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def setup(tmp, config=None):
    mod = tmp / "mymod"
    mod.mkdir()
    (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n", encoding="utf-8")
    (mod / "index.php").write_text("<?php\n", encoding="utf-8")
    (mod / "tests" / "scenarios").mkdir(parents=True)  # Lapis 5 berlaku (module ber-spec)
    (mod / "tests" / "scenarios" / "a.json").write_text("{}", encoding="utf-8")
    rep = tmp / "rep"
    rep.mkdir()
    cfg = rep / "psm-config.json"
    cfg.write_text(json.dumps(config or {}), encoding="utf-8")
    return mod, rep, cfg


def plan(mod, rep, cfg, *extra):
    r = subprocess.run([sys.executable, str(PLAN), str(mod), "--reports-dir", str(rep),
                        "--session", S, "--config", str(cfg), *extra],
                       capture_output=True, text=True)
    return r, (json.loads(r.stdout) if r.returncode == 0 else None)


def argv_of(cmd):
    parts = shlex.split(cmd)
    return parts[2:] if parts[:2] == ["uv", "run"] else parts


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def write_adversarial(rep, mod, multistore="ya", layers_fp=None):
    lfp = layers_fp or pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
    (rep / "mymod-adversarial.json").write_text(json.dumps({
        "versions": VERS, "findings": [],
        "reviewed": {"session": S, "source_fingerprint": "x", "layers_fingerprint": lfp,
                     "multistore": multistore}}), encoding="utf-8")
    return lfp


def test_adversarial_field():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        adv = d["adversarial"]
        ok &= check("per-versi memancarkan `adversarial` (reuse kanonik Lapis 3)",
                    adv["reuse"] is False and adv["spawn"] is True
                    and adv["multistore_checked"] is True
                    and set(adv["lens_files"]) == set(pl.LENSES))
        idx = adv["lens_index_files"]
        lic = d["next_commands"]["lens_index"] or ""
        ok &= check("indeks lensa: 4 path di temp psm-lens-index (DI LUAR folder laporan), tag = "
                    "fingerprint isi; next_commands.lens_index membuatnya bila spawn",
                    set(idx) == set(pl.LENSES)
                    and all(Path(p).parent.name == "psm-lens-index"
                            and not str(p).startswith(str(rep))
                            and Path(p).name == f"mymod-{adv['lens_index_tag']}-{k}.md"
                            for k, p in idx.items())
                    and "ps-lens-index.py" in lic and adv["lens_index_tag"] in lic)
        lfp = write_adversarial(rep, mod, "ya")
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("review atas isi sama & multistore sama -> reuse, tanpa spawn, tanpa "
                    "lens_index", d["adversarial"]["reuse"] is True
                    and d["adversarial"]["spawn"] is False
                    and d["next_commands"]["lens_index"] is None)
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "tidak")
        ok &= check("multistore beda -> tak reuse (alasan menyebut multistore)",
                    d["adversarial"]["reuse"] is False
                    and "multistore" in d["adversarial"]["reason"])
        _r, d = plan(mod, rep, cfg, "--multistore", "tidak")
        ok &= check("mode kanonik: cek multistore yang sama di layers.adversarial",
                    d["layers"]["adversarial"]["reuse"] is False)
        _r, d = plan(mod, rep, cfg, "--per-version")
        ok &= check("tanpa --multistore: reuse dari isi saja, multistore_checked false",
                    d["adversarial"]["reuse"] is True
                    and d["adversarial"]["multistore_checked"] is False)
        # spec E2E berubah: layers_fingerprint sama -> review & nama lensa tetap
        (mod / "tests" / "e2e").mkdir(parents=True)
        (mod / "tests" / "e2e" / "a.json").write_text("{}", encoding="utf-8")
        _r, d2 = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("perbaikan spec E2E saja: Lapis 3 tetap reuse, lens_files sama",
                    d2["adversarial"]["reuse"] is True
                    and d2["adversarial"]["lens_files"] == d["adversarial"]["lens_files"]
                    and d2["source_fingerprint"] != d["source_fingerprint"])
        # isi berubah: lensa menunggu atas isi sekarang -> jangan spawn lagi
        (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module { }\n",
                                       encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("isi berubah -> review basi, spawn", d["adversarial"]["reuse"] is False
                    and d["adversarial"]["spawn"] is True)
        Path(d["adversarial"]["lens_files"]["sec"]).write_text("{}", encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("kembalian lensa atas isi sekarang menunggu -> pending, tanpa spawn",
                    d["adversarial"]["pending_lenses"] == ["sec"]
                    and d["adversarial"]["spawn"] is False)
        ok &= check("lens_path: sesi & fingerprint isi di nama",
                    pl.lens_path("r", "m", "sec", lfp, S).name == f"m-lens-sec-{S}-{lfp[:16]}.json")
        r2 = subprocess.run([sys.executable, str(PLAN), str(mod), "--reports-dir", str(rep),
                             "--session", "zzzzzzzzzz999999", "--config", str(cfg),
                             "--per-version", "--multistore", "ya"], capture_output=True, text=True)
        ok &= check("kembalian lensa sesi lain tak dihitung menunggu (sesi ini spawn)",
                    json.loads(r2.stdout)["adversarial"]["pending_lenses"] == []
                    and json.loads(r2.stdout)["adversarial"]["spawn"] is True)
        ok &= check("tanpa snapshot review: mode full dgn alasan",
                    d["adversarial"]["mode"] == "full" and d["adversarial"]["delta_reason"])
        ok &= check("ronde penuh -> docker_concurrent false (lapis Docker menunggu lensa)",
                    d["adversarial"]["docker_concurrent"] is False)
    return ok


def test_adversarial_delta_mode():
    """Snapshot review sesi ini + isi berubah sedikit -> plan memancarkan mode delta."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        (mod / "mymod.php").write_text("<?php\n" + "".join(f"// baris {i}\n" for i in range(60)), encoding="utf-8")
        lfp = write_adversarial(rep, mod, "ya")
        pl.save_review_snapshot(mod.resolve(), str(rep), "mymod", lfp, S)
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("isi sama -> reuse, mode tak delta", d["adversarial"]["reuse"] is True
                    and d["adversarial"]["mode"] == "full")
        ok &= check("reuse -> docker_concurrent false", d["adversarial"]["docker_concurrent"] is False)
        txt = (mod / "mymod.php").read_text().replace("// baris 7\n", "// baris 7 ditambal\n")
        (mod / "mymod.php").write_text(txt, encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        adv = d["adversarial"]
        ok &= check("isi berubah sedikit -> spawn mode delta + path diff + hunk",
                    adv["spawn"] is True and adv["mode"] == "delta" and adv["delta_reason"] is None
                    and Path(adv["delta"]["diff_path"]).is_file()
                    and adv["delta"]["files"]["mymod.php"]["hunks"] == [[9, 1, 9, 1]])
        ok &= check("ronde delta -> docker_concurrent true (Lapis 2/5 tuan rumah boleh paralel)",
                    adv["docker_concurrent"] is True)
        Path(adv["lens_files"]["sec"]).write_text("{}", encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "ya")
        ok &= check("lensa delta menunggu -> mode delta tetap terbaca", d["adversarial"]["mode"] == "delta"
                    and d["adversarial"]["spawn"] is False)
        ok &= check("lensa delta masih bekerja -> docker_concurrent tetap true",
                    d["adversarial"]["docker_concurrent"] is True)
    return ok


def test_next_commands_layer_grouping():
    """Lapis 2+5 basi bersama -> gabungan; hanya satu basi -> perintah lapis itu saja."""
    ctx = {"module_path": "/m", "reports_dir": "/r", "session": S, "config": None,
           "release": False, "headless": True, "multistore": None, "explicit": {},
           "requested": ["1.7.8", "8.1", "9.1"], "cfg_versions": ["1.7.8", "8.1", "9.1"],
           "host": "9.1"}
    pv = {"9.1": {"rerun": ["flashlight", "scenario"]}, "8.1": {"rerun": ["scenario"]},
          "1.7.8": {"rerun": ["flashlight"]}}
    nc = pl.build_next_commands(ctx, pv, {}, {"lens_files": {}})
    host = [(e["layer"], e["versions"]) for e in nc["host_layers"]]
    other = sorted((e["layer"], e["versions"]) for e in nc["other_layers"])
    ok = check("host version, Layer 2+5 stale -> two runs, Layer 2 first (phpstan before scenarios)",
               host == [("flashlight", ["9.1"]), ("scenario", ["9.1"])])
    ok &= check("every entry carries the watch of its own log; host_watch = the first one",
                [[Path(x).name for x in argv_of(e["watch"])[1:]] for e in nc["host_layers"]]
                == [["m-flashlight-9.1.progress.log"], ["m-scenario-9.1.progress.log"]]
                and nc["host_watch"] == nc["host_layers"][0]["watch"])
    both = dict(pv, **{"8.1": {"rerun": ["flashlight", "scenario"]}})
    ob = pl.build_next_commands(ctx, both, {}, {"lens_files": {}})["other_layers"]
    ok &= check("another version, Layer 2+5 stale -> still one combined run, watch = flashlight log",
                [(e["layer"], e["versions"]) for e in ob]
                == [("flashlight,scenario", ["8.1"]), ("flashlight", ["1.7.8"])]
                and [Path(x).name for x in argv_of(ob[0]["watch"])[1:]]
                == ["m-flashlight-8.1.progress.log"])
    only5 = dict(pv, **{"9.1": {"rerun": ["scenario"]}})
    n5 = pl.build_next_commands(ctx, only5, {}, {"lens_files": {}})
    ok &= check("host version, only Layer 5 stale -> one entry, host_watch follows its log",
                [e["layer"] for e in n5["host_layers"]] == ["scenario"]
                and argv_of(n5["host_watch"])[1].endswith("m-scenario-9.1.progress.log"))
    ok &= check("versi dgn satu lapis basi -> perintah lapis itu saja",
                other == [("flashlight", ["1.7.8"]), ("scenario", ["8.1"])])
    ow = argv_of(nc["other_watch"])
    ok &= check("other_watch: log flashlight 1.7.8 + scenario 8.1",
                sorted(Path(x).name for x in ow[1:]) == [
                    "m-flashlight-1.7.8.progress.log", "m-scenario-8.1.progress.log"])
    return ok


def test_next_commands():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        r, d = plan(mod, rep, cfg, "--per-version", "--multistore", "tidak")
        nc = d["next_commands"]
        ok &= check("host default = versi e2e_focus_cell (canary 9.1)",
                    nc["host"] == "9.1" and d["e2e_focus_cell"].startswith("9.1:"))
        st = argv_of(nc["static"])
        ok &= check("static: SATU pass --per-version atas semua versi terkonfigurasi",
                    st[0].endswith("ps-static-scan.py") and flag(st, "--versions") == "1.7.8,8.1,9.1"
                    and "--per-version" in st and flag(st, "--session") == S
                    and flag(st, "--config") == str(cfg))
        host = {e["layer"]: argv_of(e["cmd"]) for e in nc["host_layers"]}
        ok &= check("host_layers: Layer 2 & 5 of the host version stale -> Layer 2, then Layer 5",
                    list(host) == ["flashlight", "scenario"]
                    and all(flag(a, "--versions") == "9.1" and "--per-version" in a
                            and flag(a, "--layer") == layer for layer, a in host.items()))
        other = {e["layer"]: e for e in nc["other_layers"]}
        ok &= check("other_layers: run gabungan atas versi lain",
                    all(e["versions"] == ["1.7.8", "8.1"] for e in other.values())
                    and set(other) == {"flashlight,scenario"})
        hw = argv_of(nc["host_watch"])
        ok &= check("host_watch: ps-watch on the log of the run that starts first (flashlight)",
                    hw[0].endswith("ps-watch.py")
                    and sorted(Path(x).name for x in hw[1:]) == [
                        "mymod-flashlight-9.1.progress.log"])
        e2e = argv_of(nc["e2e"]["cmd"])
        ok &= check("e2e: --cells/--tier persis plan + --session/--config + screenshot interaktif",
                    flag(e2e, "--cells") == d["e2e_cells_arg"]
                    and flag(e2e, "--tier") == str(d["e2e_tier"])
                    and e2e[-2:] == ["--screenshot-dir", str(rep / "e2e-shots")]
                    and e2e.index("--") < e2e.index("--screenshot-dir"))
        ok &= check("wrap_up & lenses_merge memuat --multistore",
                    flag(argv_of(nc["wrap_up"]), "--multistore") == "tidak"
                    and "--lenses-only" in argv_of(nc["lenses_merge"]))
        replan = argv_of(nc["plan"])
        ok &= check("plan: perintah ulang menyematkan --host & flag yang sama",
                    flag(replan, "--host") == "9.1" and "--per-version" in replan
                    and flag(replan, "--multistore") == "tidak")
        r2 = subprocess.run([sys.executable, *replan], capture_output=True, text=True)
        ok &= check("plan ulang dari next_commands.plan berjalan (exit 0)", r2.returncode == 0)

        _r, dh = plan(mod, rep, cfg, "--per-version", "--multistore", "tidak", "--headless",
                      "--host", "8.1", "--tag-map", "9.1=9.1.4-nginx")
        nch = dh["next_commands"]
        e2eh = argv_of(nch["e2e"]["cmd"])
        ok &= check("--headless: tanpa --screenshot-dir; tag-map tetap di passthrough",
                    "--screenshot-dir" not in e2eh and e2eh[-3:] == ["--", "--tag-map",
                                                                     "9.1=9.1.4-nginx"])
        ok &= check("--host 8.1: host_layers versi 8.1, other_layers sisanya",
                    nch["host"] == "8.1"
                    and all(e["versions"] == ["8.1"] for e in nch["host_layers"])
                    and all(e["versions"] == ["1.7.8", "9.1"] for e in nch["other_layers"]))
        ok &= check("--headless diteruskan ke wrap_up",
                    "--headless" in argv_of(nch["wrap_up"]))
        r, _d = plan(mod, rep, cfg, "--per-version", "--versions", "9.1", "--host", "8.1")
        ok &= check("--host di luar cakupan run -> exit 2", r.returncode == 2)
        _r, dn = plan(mod, rep, cfg, "--per-version")
        ok &= check("tanpa --multistore: wrap_up/lenses_merge null",
                    dn["next_commands"]["wrap_up"] is None
                    and dn["next_commands"]["lenses_merge"] is None)
        # static segar di semua versi -> null
        subprocess.run([sys.executable, str(HERE / "ps-static-scan.py"), str(mod), "--versions",
                        ",".join(VERS), "--reports-dir", str(rep), "--per-version", "--session",
                        S, "--config", str(cfg)], capture_output=True, text=True)
        _r, ds = plan(mod, rep, cfg, "--per-version")
        ok &= check("Lapis 1 segar di semua versi -> next_commands.static null",
                    ds["next_commands"]["static"] is None
                    and all("static" not in e["rerun"] for e in ds["per_version"].values()))
    return ok


def test_e2e_flags_pure():
    ok = True
    ctx = {"module_path": "m", "reports_dir": "r", "session": S, "config": "c.json",
           "release": True, "headless": False, "multistore": "ya", "explicit": {},
           "requested": ["9.1"], "cfg_versions": VERS, "host": "9.1"}
    pv = {"9.1": {"rerun": ["adversarial", "e2e"]}}
    adv = {"lens_files": {}}
    tier = {"e2e_cells_arg": "9.1:chromium", "e2e_tier": 0, "e2e_step": "focus",
            "e2e_scenarios": "failed-only", "e2e_warm": True, "e2e_next_cells": ["9.1:chromium"]}
    nc = pl.build_next_commands(ctx, pv, tier, adv)
    a = argv_of(nc["e2e"]["cmd"])
    ok &= check("focus interaktif: --scenarios-from-failed & --warm sebelum `--`",
                a.index("--scenarios-from-failed") < a.index("--")
                and a.index("--warm") < a.index("--"))
    ok &= check("tanpa lapis basi: static null, host/other kosong, watch null",
                nc["static"] is None and nc["host_layers"] == [] and nc["host_watch"] is None)
    ok &= check("mode rilis: --release di plan & wrap_up",
                "--release" in argv_of(nc["plan"]) and "--release" in argv_of(nc["wrap_up"]))
    nc = pl.build_next_commands(dict(ctx, headless=True), pv, tier, adv)
    a = argv_of(nc["e2e"]["cmd"])
    ok &= check("headless: tak pernah --warm / --scenarios-from-failed",
                "--warm" not in a and "--scenarios-from-failed" not in a and "--" not in a)
    nc = pl.build_next_commands(ctx, pv, dict(tier, e2e_step="cold-canary"), adv)
    ok &= check("--warm hanya di langkah focus", "--warm" not in argv_of(nc["e2e"]["cmd"]))
    nc = pl.build_next_commands(ctx, pv, dict(tier, e2e_cells_arg=None), adv)
    ok &= check("e2e_cells_arg null -> e2e null", nc["e2e"] is None)
    # Watch E2E: isolated (default) = log per SEL, shared = log per versi.
    t2 = dict(tier, e2e_next_cells=["9.1:chromium", "9.1:firefox"])
    w = argv_of(pl.build_next_commands(ctx, pv, t2, adv)["e2e"]["watch"])
    ok &= check("watch e2e isolated (default): log per sel -e2e-9.1-<engine>.progress.log",
                [Path(x).name for x in w[1:]] == ["m-e2e-9.1-chromium.progress.log",
                                                  "m-e2e-9.1-firefox.progress.log"])
    w = argv_of(pl.build_next_commands(dict(ctx, e2e_browser_mode="shared"), pv, t2,
                                       adv)["e2e"]["watch"])
    ok &= check("watch e2e shared: satu log per versi",
                [Path(x).name for x in w[1:]] == ["m-e2e-9.1.progress.log"])
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        c = Path(td) / "c.json"
        c.write_text('{"psm_e2e_browser_mode": "shared"}', encoding="utf-8")
        ok &= check("e2e_browser_mode: config shared / absen / tak terbaca",
                    pl.e2e_browser_mode(str(c)) == "shared" and pl.e2e_browser_mode(None) == "isolated"
                    and pl.e2e_browser_mode(str(Path(td) / "x.json")) == "isolated")
    ok &= check("host_version: fokus di luar cakupan -> versi tercakup pertama (numerik)",
                pl.host_version(["9.1", "8.1"], VERS, "1.7.8:chromium") == "8.1")
    return ok


def test_e2e_scenario_reuse():
    """Only an E2E spec changed since a full cold record -> plan announces the partial run."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td), {"psm_target_versions": "9.1", "psm_e2e_browsers": "chromium"})
        e2e = mod / "tests" / "e2e"
        e2e.mkdir(parents=True)

        def write(name, text="x"):
            (e2e / f"{name}.json").write_text(json.dumps(
                {"name": name, "requires": [], "steps": [{"action": "goto", "path": "/"},
                                                         {"action": "expect_text", "text": text}]}),
                encoding="utf-8")
        names = [f"s{i}" for i in range(6)]
        for n in names:
            write(n)
        files, free = pl.e2e_spec_split(mod, str(rep))
        ok &= check("e2e_spec_split: every spec by file name", sorted(files) == [f"{n}.json" for n in names])
        ran = ["psm-universal-smoke", *names]
        rec = {"version": "9.1", "browser": "chromium", "started_at": "2026-12-29T09:00:00.000000+00:00",
               "state": "pass", "conclusive": True, "session": S, "boot": "cold", "scenario_set": "full",
               "source_fingerprint": pl.e2e_fingerprint(mod, str(rep)),
               "image_tag": pl.fl.resolve_tag(pl.fl.parse_tag_map(None, None), "9.1"),
               "install": {"ok": True}, "authored_assertions": 6, "findings": [], "inconclusive": [],
               "scenario_notes": [], "browser_notes": [], "scenarios_run": ran,
               "scenario_counts": {n: {"assertions": 1, "console_errors": 0} for n in ran},
               "spec_files": files, "spec_free_fingerprint": free}
        pl.append_record(pl.history_path(str(rep), "mymod", "9.1", "chromium"), rec)
        _r, d = plan(mod, rep, cfg, "--per-version")
        ok &= check("evidence fresh -> nothing to run", d["e2e_step"] == "done")
        write("s3", "y")
        ok &= check("a spec edit leaves the spec-free fingerprint alone",
                    pl.e2e_spec_split(mod, str(rep))[1] == free)
        _r, d = plan(mod, rep, cfg, "--per-version")
        use = (d.get("e2e_scenario_reuse") or {}).get("9.1:chromium") or {}
        ok &= check("spec edited -> 1 runs, 5 kept, the changed file named",
                    (use.get("run"), use.get("reuse"), use.get("changed")) == (1, 5, ["s3.json"]))
        ok &= check("the E2E command carries --scenario-reuse (headless too)",
                    "--scenario-reuse" in argv_of(d["next_commands"]["e2e"]["cmd"])
                    and "--scenario-reuse" in argv_of(plan(mod, rep, cfg, "--per-version", "--headless")[1]
                                                      ["next_commands"]["e2e"]["cmd"]))
        _r, d = plan(mod, rep, cfg, "--per-version", "--release")
        ok &= check("release: never", "e2e_scenario_reuse" not in d
                    and "--scenario-reuse" not in argv_of(d["next_commands"]["e2e"]["cmd"]))
        (mod / "tests" / "scenarios" / "a.json").write_text('{"x": 1}', encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version")
        ok &= check("a Layer 5 spec edited as well -> still partial", "e2e_scenario_reuse" in d)
        (e2e / "helper.php").write_text("<?php\n", encoding="utf-8")
        _r, d = plan(mod, rep, cfg, "--per-version")
        ok &= check("another test file changed -> full run", "e2e_scenario_reuse" not in d)
    return ok


def main():
    results = [f() for f in (test_adversarial_field, test_next_commands_layer_grouping, test_next_commands,
                                 test_e2e_flags_pure, test_adversarial_delta_mode,
                                 test_e2e_scenario_reuse)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
