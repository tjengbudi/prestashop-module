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
    rv = dict(out["reviewed"])
    stamp = rv.pop("reviewed_at", None)
    ok &= check("aturan 5: reviewed {session, source_fp, layers_fp, multistore}",
                rv == {"session": S, "source_fingerprint": SFP, "layers_fingerprint": LFP,
                       "multistore": "ya", "mode": "full", "full_reviewed_at": stamp}
                and isinstance(stamp, str) and stamp.endswith("+00:00"))
    ok &= check("key lain file adversarial tak dibuang", out.get("note") == "dipertahankan")
    out = wu.merge_lenses({"versions": ["1.7.8", "8.1", "9.1"], "findings": [
        {"id": "adv-old-1", "severity": "error", "message": "lama"}]},
        [lens("sec", scope=["9.1"])], session=S, source_fp=SFP, layers_fp=LFP, multistore="tidak")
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


def write_lenses(rep, mod, payloads, session=S):
    lfp = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
    for name, payload in payloads.items():
        pl.lens_path(str(rep), "mymod", name, lfp, session).write_text(json.dumps(payload),
                                                                  encoding="utf-8")
    return lfp


def run(mod, rep, cfg, *extra, session=S):
    return subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                           "--session", session, "--config", str(cfg), "--multistore", "tidak", *extra],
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
        sm = last.get("summary") or {}
        ok &= check("wrap-up stdout: summary = field vonis wajib (ready, release_mode, blocking "
                    "ber-versi, per_version)",
                    sm.get("ready") is False and sm.get("release_mode") == "harian"
                    and sm.get("release_grade") is None
                    and any(b["id"] == "vis-1" and "9.1" in b["versions"] for b in sm["blocking"])
                    and sm["per_version"]["9.1"]["errors"] == verdict["versions"]["9.1"]["errors"]
                    and isinstance(sm.get("closed_this_session"), list))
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


def test_skip_adversarial():
    """--skip-adversarial: a verdict of the Docker layers for a snapshot, marked, never ready."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        subprocess.run([sys.executable, str(HERE / "ps-static-scan.py"), str(mod), "--versions",
                        ",".join(VERS), "--reports-dir", str(rep), "--per-version", "--session",
                        S, "--config", str(cfg)], capture_output=True, text=True)
        r = run(mod, rep, cfg, "--headless", "--skip-adversarial")
        try:
            last = json.loads(r.stdout.strip().splitlines()[-1])
            verdict = json.loads(Path(last["verdict"]).read_text())
        except (json.JSONDecodeError, IndexError, KeyError, TypeError, OSError):
            last, verdict = {}, {}
        ok &= check("skip: no lenses, no fresh Layer 3 -> the aggregate still runs (exit 0/1, not 2)",
                    r.returncode in (0, 1) and "[agregat]" in r.stderr
                    and "--skip-adversarial" in r.stderr and "Lapis 3 tak segar" not in r.stderr)
        ok &= check("skip: verdict marked skipped_by_design and never ready",
                    verdict.get("skipped_by_design") == ["adversarial"]
                    and verdict.get("ready") is False
                    and verdict.get("layers_run", {}).get("adversarial") is False
                    and "adversarial" in (verdict.get("required_layers") or []))
        ok &= check("skip: the stdout summary carries the mark too",
                    (last.get("summary") or {}).get("skipped_by_design") == ["adversarial"])
        ok &= check("skip: merge-only of the Docker layers still runs",
                    "[merge-only flashlight]" in r.stderr and "[merge-only e2e" in r.stderr)

        # An adversarial file left by an earlier review of OTHER content, with a blocking
        # error, and a pending visual finding: neither may reach a snapshot verdict.
        (rep / "mymod-adversarial.json").write_text(json.dumps({
            "versions": VERS, "findings": [{"id": "adv-old-1", "severity": "error",
                                            "message": "from another review", "versions": VERS}]}),
            encoding="utf-8")
        sfp = pl.e2e_fingerprint(mod.resolve(), str(rep), None)
        pending = rep / "mymod-visual-pending.json"
        pending.write_text(json.dumps({"versions": ["9.1"], "findings": [
            {"id": "vis-1", "severity": "error", "message": "x", "session": S,
             "source_fingerprint": sfp, "versions": ["9.1"]}]}), encoding="utf-8")
        before = (rep / "mymod-adversarial.json").read_text()
        r = run(mod, rep, cfg, "--headless", "--skip-adversarial")
        try:
            verdict = json.loads(Path(json.loads(r.stdout.strip().splitlines()[-1])["verdict"]).read_text())
        except (json.JSONDecodeError, IndexError, KeyError, TypeError, OSError):
            verdict = {}
        ok &= check("skip: a stale adversarial file is neither loaded nor rewritten",
                    "adv-old-1" not in json.dumps(verdict) and "vis-1" not in json.dumps(verdict)
                    and verdict.get("layers_run", {}).get("adversarial") is False
                    and (rep / "mymod-adversarial.json").read_text() == before and pending.exists())
        full = run(mod, rep, cfg, "--headless")
        ok &= check("without the flag the Layer 3 gate still stops the same folder (exit 2)",
                    full.returncode == 2)

        for flags, label in ((("--release",), "--release"), (("--lenses-only",), "--lenses-only"),
                             (("--inline",), "--inline"),
                             (("--", "--require", "static"), "-- --require")):
            r = run(mod, rep, cfg, "--skip-adversarial", *flags)
            ok &= check(f"skip refused with {label} -> exit 2, no aggregate",
                        r.returncode == 2 and "--skip-adversarial" in r.stderr
                        and "[agregat]" not in r.stderr)
        agg = HERE / "ps-aggregate.py"
        for flags, label in ((("--release", "--session", S), "--release"),
                             (("--require", "static"), "--require"),
                             (("--adversarial", str(rep / "mymod-adversarial.json")), "--adversarial")):
            r = subprocess.run([sys.executable, str(agg), "--reports-dir", str(rep), "--module",
                                str(mod), "--config", str(cfg), "--skip-adversarial", *flags],
                               capture_output=True, text=True)
            ok &= check(f"aggregate: --skip-adversarial refused with {label} -> exit 2",
                        r.returncode == 2 and "--skip-adversarial" in r.stderr)
    return ok


def test_cli_inputs():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                            "--session", "BAD", "--config", str(cfg), "--multistore", "tidak"],
                           capture_output=True, text=True)
        ok &= check("--session salah bentuk -> exit 2", r.returncode == 2)
        r = run(mod, rep, cfg, "--versions", "7.0")
        ok &= check("--versions di luar terkonfigurasi -> exit 2", r.returncode == 2)
        r = subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--multistore", "tidak"], capture_output=True, text=True)
        ok &= check("psm-config.json ada tapi --config tak diberi -> exit 2", r.returncode == 2)
    return ok


def test_remap_location():
    ok = True
    files = {"a.php": {"status": "modified", "hunks": [[3, 1, 3, 2], [10, 0, 11, 3], [20, 2, 24, 0]]},
             "gone.php": {"status": "deleted", "hunks": [[1, 5, 1, 0]]}}
    r = lambda loc: pl.remap_location(loc, "mymod", files)  # noqa: E731
    ok &= check("remap: sebelum hunk pertama tak bergeser", r("modules/mymod/a.php:2") == ("keep", "modules/mymod/a.php:2"))
    ok &= check("remap: on a changed line -> recheck, at the hunk's start in the new numbering",
                r("a.php:3")[0] == "recheck" and r("a.php:3")[1].startswith("a.php:"))
    ok &= check("remap: sesudah hunk ganti (+1) dan sisipan murni (+3)",
                r("a.php:5") == ("keep", "a.php:6") and r("a.php:10") == ("keep", "a.php:14"))
    ok &= check("remap: a range that touches a hunk -> recheck", r("a.php:18-20")[0] == "recheck")
    ok &= check("remap: rentang di luar hunk ikut bergeser", r("a.php:5-7") == ("keep", "a.php:6-8"))
    ok &= check("remap: sesudah hapusan (-2) bergeser mundur", r("a.php:30") == ("keep", "a.php:32"))
    ok &= check("remap: file dihapus -> drop", r("gone.php:2")[0] == "drop")
    ok &= check("remap: file tak berubah / tanpa baris -> apa adanya",
                r("b.php:4") == ("keep", "b.php:4") and r("a.php") == ("keep", "a.php"))
    # Sisipan murni (o_len 0) masuk SEBELUM baris lama o_start: di dalam rentang -> drop;
    # tepat di awal rentang / sesudahnya -> bergeser utuh.
    ins = {"b.php": {"status": "modified", "hunks": [[361, 0, 361, 14]]}}
    ri = lambda loc: pl.remap_location(loc, "mymod", ins)  # noqa: E731
    ok &= check("remap: sisipan di tengah rentang -> drop; di awal rentang / sebelum -> geser",
                ri("b.php:354-363")[0] == "recheck" and ri("b.php:360-361")[0] == "recheck"
                and ri("b.php:361-363") == ("keep", "b.php:375-377")
                and ri("b.php:361") == ("keep", "b.php:375")
                and ri("b.php:360") == ("keep", "b.php:360")
                and ri("b.php:350-360") == ("keep", "b.php:350-360"))
    # Subfolder bernama sama dengan module (views/templates/admin/<module>/...): dulu terpotong
    # di kemunculan pertama `<module>/`, file tak ketemu, temuan lama tertahan di baris basi.
    nested = {"views/templates/admin/mymod/list.tpl": {"status": "modified",
                                                       "hunks": [[3, 1, 3, 2]]}}
    rn = lambda loc: pl.remap_location(loc, "mymod", nested)  # noqa: E731
    ok &= check("remap: subfolder senama module — relatif, ber-root project, dan absolut "
                "semuanya ketemu & bergeser",
                rn("views/templates/admin/mymod/list.tpl:5")
                == ("keep", "views/templates/admin/mymod/list.tpl:6")
                and rn("modules/mymod/views/templates/admin/mymod/list.tpl:5")
                == ("keep", "modules/mymod/views/templates/admin/mymod/list.tpl:6")
                and rn("/srv/p/modules/mymod/views/templates/admin/mymod/list.tpl:3")[0] == "recheck"
                and rn("mymod/views/templates/admin/mymod/list.tpl:5")
                == ("keep", "mymod/views/templates/admin/mymod/list.tpl:6"))
    return ok


def test_delta_round():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        f_in = {"id": "adv-cart-in", "severity": "error", "message": "di hunk", "location": "modules/mymod/mymod.php:5",
                "fix": "x", "versions": []}
        f_out = {"id": "adv-sec-out", "severity": "warning", "message": "di luar", "location": "modules/mymod/mymod.php:30",
                 "fix": "y", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["cart"]["findings"], full["sec"]["findings"] = [f_in], [f_out]
        lfp0 = write_lenses(rep, mod, full)
        r = run(mod, rep, cfg, "--lenses-only")
        snap = pl.read_snapshot(str(rep), "mymod")
        ok &= check("gabung penuh menyimpan snapshot isi yang ditinjau",
                    r.returncode == 0 and snap and snap["layers_fingerprint"] == lfp0 and snap["session"] == S
                    and (pl.snapshot_root(str(rep), "mymod") / "files" / "mymod.php").is_file())
        reviewed = json.loads((rep / "mymod-adversarial.json").read_text())["reviewed"]
        ok &= check("review penuh dicap mode full", reviewed.get("mode") == "full")
        subprocess.run(["git", "init", "-q", str(td)], check=True)
        st = subprocess.run(["git", "-C", str(td), "status", "--porcelain", "--untracked-files=all"],
                            capture_output=True, text=True).stdout
        ok &= check("snapshot dasar lensa tak pernah muncul di git status (.gitignore '*')",
                    "rep/mymod-adversarial.json" in st and "psm-adversarial-base" not in st)
        # tambalan: ganti baris 5 + sisip 2 baris sesudah baris 10
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal"
        lines[10:10] = ["    public $x1 = 1;", "    public $x2 = 2;"]
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp1, OTHER, reviewed)
        ok &= check("delta: review sesi lain -> penuh", delta is None and "sesi" in why)
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp1, S, reviewed)
        ok &= check("delta: diff kecil -> mode delta, hunk & diff tertulis",
                    delta is not None and delta["files"]["mymod.php"]["status"] == "modified"
                    and Path(delta["diff_path"]).is_file() and "+    public $x1 = 1;" in Path(delta["diff_path"]).read_text()
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is not None)
        new = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        new["cart"]["findings"] = [{"id": "adv-cart-tambal", "severity": "warning", "message": "baru",
                                    "location": "modules/mymod/mymod.php:5", "fix": "z", "versions": []}]
        write_lenses(rep, mod, new)
        r = run(mod, rep, cfg, "--lenses-only")
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        by = {f["id"]: f for f in adv["findings"]}
        ok &= check("gabung delta: a finding on a changed line without an answer stays, flagged and "
                    "named; di luar hunk dibawa & digeser +2",
                    r.returncode == 0 and by.get("adv-cart-in", {}).get("unanswered_by_delta") is True
                    and adv["reviewed"].get("unanswered_by_delta") == ["adv-cart-in"]
                    and by.get("adv-sec-out", {}).get("location") == "modules/mymod/mymod.php:32"
                    and by["adv-sec-out"].get("carried_by_delta") and by["adv-sec-out"]["layers_fingerprint"] == lfp1)
        ok &= check("gabung delta: temuan lensa delta masuk; reviewed mode delta + dasar",
                    "adv-cart-tambal" in by and adv["reviewed"]["mode"] == "delta"
                    and adv["reviewed"]["base_layers_fingerprint"] == lfp0
                    and pl.read_snapshot(str(rep), "mymod")["layers_fingerprint"] == lfp1)
        # diff besar -> penuh
        (mod / "mymod.php").write_text("<?php\n" + "\n".join(f"// baru {i}" for i in range(900)) + "\n")
        lfp2 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp2, S, adv["reviewed"])
        ok &= check("delta: diff besar -> penuh dgn alasan", delta is None and "terlalu besar" in why)
        lines = (mod / "mymod.php").read_text().splitlines()
        (mod / "mymod.php").write_text("\n".join(["<?php", "class Mymod extends Module", "{"]
                                                  + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]) + "\n")
        lfp_b = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp_b, S, adv["reviewed"])
        ok &= check("delta lama dipangkas; hanya delta isi sekarang tersisa",
                    sorted(f.suffix for f in rep.glob("mymod-adversarial-delta-*")) == [".diff", ".json"]
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is None)
        (mod / ".gitignore").write_text("/config_*.xml\n")
        lfp_g = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp_g, S, adv["reviewed"])
        ok &= check(".gitignore baru = teks yang ditinjau -> tetap delta (bukan 'tanpa snapshot')",
                    delta is not None and delta["files"][".gitignore"]["status"] == "added")
        (mod / ".gitignore").unlink()
        (mod / "logo.gif").write_bytes(b"GIF89a\x00\x01")
        lfp_l = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp_l, S, adv["reviewed"])
        ok &= check("aset non-teks berubah -> tetap delta, dicatat di diff (bukan penuh)",
                    delta is not None and delta["files"]["logo.gif"] == {"status": "added", "hunks": [],
                                                                       "binary": True}
                    and "# file non-teks added: logo.gif" in Path(delta["diff_path"]).read_text())
        (mod / "logo.gif").unlink()
        (mod / "vendor").mkdir()
        (mod / "vendor" / "lib.php").write_text("<?php\n")
        lfp3 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp3, S, adv["reviewed"])
        ok &= check("delta: file berubah tanpa snapshot teks (vendor/) -> penuh", delta is None)
    return ok


def test_cross_session_delta():
    """pengiriman 2026-12-15: tiap ronde psm-develop = sesi baru -> Lapis 3 selalu penuh (28 mnt)
    padahal diff sejak review sesi sebelumnya kecil. Review sesi lain yang baru (<= 24 jam, jangkar
    review penuh <= 24 jam, bukan rilis) jadi dasar ronde delta."""
    import time as _t
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    ok = True
    now = _t.time()
    iso = lambda sec_ago: (_dt.now(_tz.utc) - _td(seconds=sec_ago)).isoformat(timespec="seconds")
    p = Path("/nonexistent/adv.json")
    why = lambda rv, release=False: pl.cross_session_why(p, rv, OTHER, release, now=now)
    fresh = {"session": S, "mode": "full", "reviewed_at": iso(3 * 3600)}
    ok &= check("sesi sama -> tak dinilai (None)", pl.cross_session_why(p, fresh, S, False) is None)
    ok &= check("review penuh sesi lain 3 jam -> boleh delta", why(fresh) is None)
    ok &= check("mode rilis -> penuh", "rilis" in (why(fresh, True) or ""))
    # Jeda semalam (pengiriman/iqitelementor 2026-12-16): review penuh sesi lain 13 jam lalu
    # masih dasar delta yang sah; batasnya = jangkar review penuh (24 jam).
    ok &= check("review penuh sesi lain 13 jam (jeda semalam) -> boleh delta",
                why(dict(fresh, reviewed_at=iso(13 * 3600))) is None)
    ok &= check("review sesi lain 25 jam -> penuh",
                "lebih tua dari 24 jam" in (why(dict(fresh, reviewed_at=iso(25 * 3600))) or ""))
    chain = {"session": S, "mode": "delta", "reviewed_at": iso(3600), "full_reviewed_at": iso(25 * 3600)}
    ok &= check("rantai delta dgn review penuh 25 jam -> penuh", "24 jam" in (why(chain) or ""))
    ok &= check("rantai delta dgn review penuh 20 jam -> boleh",
                why(dict(chain, full_reviewed_at=iso(20 * 3600))) is None)
    ok &= check("delta tanpa jangkar tercatat (pra-fitur) -> penuh",
                "jangkar" in (why({"session": S, "mode": "delta", "reviewed_at": iso(60)}) or ""))
    with tempfile.TemporaryDirectory() as td:
        legacy = Path(td) / "adv.json"
        legacy.write_text("{}")
        ok &= check("file pra-fitur (tanpa reviewed_at, mode absen) -> mtime + penuh = jangkar",
                    pl.cross_session_why(legacy, {"session": S}, OTHER, False) is None)
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        f_out = {"id": "adv-sec-out", "severity": "warning", "message": "di luar",
                 "location": "modules/mymod/mymod.php:30", "fix": "y", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["sec"]["findings"] = [f_out]
        lfp0 = write_lenses(rep, mod, full)
        r = run(mod, rep, cfg, "--lenses-only")
        adv0 = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("gabung penuh mencatat reviewed_at = full_reviewed_at",
                    r.returncode == 0 and adv0["reviewed"]["full_reviewed_at"]
                    == adv0["reviewed"]["reviewed_at"])
        anchor = iso(20 * 3600)   # review penuh 20 jam lalu: masih di dalam batas 24 jam
        adv0["reviewed"]["full_reviewed_at"] = anchor
        (rep / "mymod-adversarial.json").write_text(json.dumps(adv0), encoding="utf-8")
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1, OTHER,
                                   release_session=OTHER, module_dir=mod.resolve())
        ok &= check("sesi baru + mode rilis -> penuh dgn alasan rilis",
                    st["mode"] == "full" and "rilis" in st["delta_reason"]
                    and st["previous_session"] is not None)
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1, OTHER,
                                   module_dir=mod.resolve())
        ok &= check("sesi baru, diff kecil -> delta lintas sesi atas review sesi lama",
                    st["mode"] == "delta" and st["delta"]["base_session"] == S
                    and st["delta"]["cross_session"] is True and st["docker_concurrent"] is True
                    and st["previous_session"] is None
                    and "sec" in st["delta"]["carried_files"])
        empty = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        write_lenses(rep, mod, empty, session=OTHER)
        r = run(mod, rep, cfg, "--lenses-only", session=OTHER)
        adv1 = json.loads((rep / "mymod-adversarial.json").read_text())
        by = {f["id"]: f for f in adv1["findings"]}
        ok &= check("gabung delta lintas sesi: temuan sesi lama dibawa & dicap sesi ini",
                    r.returncode == 0 and by.get("adv-sec-out", {}).get("session") == OTHER
                    and by["adv-sec-out"].get("carried_by_delta"))
        ok &= check("reviewed: sesi ini, base_session lama, jangkar = review penuh lama",
                    adv1["reviewed"]["session"] == OTHER and adv1["reviewed"]["mode"] == "delta"
                    and adv1["reviewed"]["base_session"] == S
                    and adv1["reviewed"]["full_reviewed_at"] == anchor)
        lines[6] = "    public $p4 = 44; // tambal lagi"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp2 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp2, OTHER,
                                   module_dir=mod.resolve())
        ok &= check("ronde berikutnya sesi yang sama: delta biasa, temuan bawaan tetap terbawa",
                    st["mode"] == "delta" and st["delta"]["base_session"] == OTHER
                    and st["delta"]["cross_session"] is False and "sec" in st["delta"]["carried_files"])
    return ok


def test_lens_salvage():
    """Source diubah SEBELUM kembalian lensa digabung (bankwire 2026-12-15): set lengkap atas isi
    saat spawn diselamatkan sebagai review isi itu, lalu ronde berikutnya delta."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        lfp0 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp0, S,
                                   module_dir=mod.resolve())
        ok &= check("spawn -> snapshot isi saat spawn tersimpan",
                    st["spawn"] is True and st.get("spawn_snapshot") is True
                    and pl.read_snapshot_at(pl.spawn_snapshot_root(str(rep), "mymod", lfp0))
                    ["layers_fingerprint"] == lfp0)
        f_out = {"id": "adv-sec-out", "severity": "warning", "message": "di luar",
                 "location": "modules/mymod/mymod.php:30", "fix": "y", "versions": []}
        f_in = {"id": "adv-cart-in", "severity": "error", "message": "ditambal",
                "location": "modules/mymod/mymod.php:5", "fix": "x", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["cart"]["findings"], full["sec"]["findings"] = [f_in], [f_out]
        write_lenses(rep, mod, full)
        # Orkestrator menambal source SEBELUM menggabung
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        r = run(mod, rep, cfg, "--lenses-only")
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("lenses-only: set atas isi lama diselamatkan (bukan dibuang), dicap isi saat "
                    "spawn, salvaged, source_fingerprint None",
                    r.returncode == 0 and "diselamatkan" in r.stderr
                    and adv["reviewed"]["layers_fingerprint"] == lfp0
                    and adv["reviewed"].get("salvaged") is True
                    and adv["reviewed"]["source_fingerprint"] is None
                    and {f["id"] for f in adv["findings"]} == {"adv-cart-in", "adv-sec-out"}
                    and not list(rep.glob("mymod-lens-*.json")))
        ok &= check("snapshot spawn dipromosikan jadi dasar delta",
                    pl.read_snapshot(str(rep), "mymod")["layers_fingerprint"] == lfp0)
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1, S,
                                   module_dir=mod.resolve())
        ok &= check("plan sesudahnya: Lapis 3 tak segar, spawn mode DELTA atas tambalan",
                    st["reuse"] is False and st["spawn"] is True and st["mode"] == "delta"
                    and list(st["delta"]["files"]) == ["mymod.php"])
        delta_l = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        delta_l["cart"]["resolved"] = [{"id": "adv-cart-in", "reason": "baris 5 ditambal"}]
        write_lenses(rep, mod, delta_l)
        r = run(mod, rep, cfg, "--lenses-only")
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        by = {f["id"]: f for f in adv["findings"]}
        ok &= check("ronde delta: temuan di hunk (sudah ditambal) dibuang, di luar dibawa; "
                    "review kini segar untuk isi sekarang",
                    r.returncode == 0 and "adv-cart-in" not in by
                    and by.get("adv-sec-out", {}).get("carried_by_delta") is True
                    and adv["reviewed"]["layers_fingerprint"] == lfp1
                    and adv["reviewed"]["mode"] == "delta"
                    and pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1,
                                              S)["reuse"] is True)
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        lfp0 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp0, S,
                              module_dir=mod.resolve())
        part = {k: {"versions": list(VERS), "findings": []} for k in ("sec", "cart", "perf")}
        write_lenses(rep, mod, part)
        (mod / "mymod.php").write_text("<?php // ubah\n", encoding="utf-8")
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("set tak lengkap (xver belum pulang) -> tak diselamatkan, dibuang seperti dulu",
                    r.returncode == 0 and "diselamatkan" not in r.stderr
                    and not (rep / "mymod-adversarial.json").exists()
                    and not list(rep.glob("mymod-lens-*.json")))
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        lfp0 = write_lenses(rep, mod, {k: {"versions": list(VERS), "findings": []}
                                       for k in pl.LENSES})
        (mod / "mymod.php").write_text("<?php // ubah\n", encoding="utf-8")
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("tanpa snapshot spawn (isi saat spawn tak diketahui) -> tak diselamatkan",
                    r.returncode == 0 and "diselamatkan" not in r.stderr
                    and not (rep / "mymod-adversarial.json").exists())
    return ok


def test_lens_identity():
    """Kembalian bersalah-alamat (id lensa lain / location di module lain) -> exit 2, tak ada
    yang digabung; unit location_file/location_exists."""
    ok = True
    ok &= check("location_file: path:line, path tanpa baris, non-path",
                wu.location_file("a/b.php:12-20") == "a/b.php"
                and wu.location_file("classes/X.php") == "classes/X.php"
                and wu.location_file("mymod.php:3, x.php:4") == "mymod.php"
                and wu.location_file("global") is None
                and wu.location_file("Module::install()") is None
                and wu.location_file("") is None and wu.location_file(None) is None)
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        ok &= check("location_exists: relatif, berawalan <module>/, modules/<module>/, absolut",
                    all(wu.location_exists(x, mod, "mymod") for x in (
                        "mymod.php", "./mymod.php", "mymod/mymod.php", "modules/mymod/mymod.php",
                        "/home/x/prestashop/P/modules/mymod/mymod.php"))
                    and not wu.location_exists("modules/pengiriman/pengiriman.php", mod, "mymod")
                    and not wu.location_exists("/etc/passwd", mod, "mymod"))
        adv = rep / "mymod-adversarial.json"
        good = {k: lens(k) for k in pl.LENSES}
        wrong_id = dict(good, xver=lens("sec"))           # kembalian lensa sec di file xver
        write_lenses(rep, mod, wrong_id)
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("id lensa lain di file xver -> exit 2 menyebut lensa xver & awalan",
                    r.returncode == 2 and "lensa xver" in r.stderr and "adv-xver-" in r.stderr
                    and not adv.exists())
        foreign = lens("xver")
        foreign["findings"][0]["location"] = "modules/pengiriman/pengiriman.php:40"
        write_lenses(rep, mod, dict(good, xver=foreign))
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("location di module lain -> exit 2 menyebut module, tak digabung",
                    r.returncode == 2 and "tak ada di module mymod" in r.stderr
                    and not adv.exists())
        write_lenses(rep, mod, good)
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("kembalian sah -> digabung", r.returncode == 0 and adv.exists())
    return ok


def test_delta_resolved():
    """Ronde delta: plan menulis temuan bawaan per lensa (carried_files), lensa delta boleh
    mengembalikan `resolved` -> temuan itu tak dibawa, dicatat di reviewed.resolved_by_delta."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        f_in = {"id": "adv-cart-in", "severity": "error", "message": "di hunk",
                "location": "mymod.php:5", "fix": "x", "versions": []}
        f_out = {"id": "adv-sec-out", "severity": "error", "message": "di luar",
                 "location": "mymod.php:30", "fix": "y", "versions": []}
        f_keep = {"id": "adv-sec-keep", "severity": "warning", "message": "tetap",
                  "location": "mymod.php:35", "fix": "z", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["cart"]["findings"], full["sec"]["findings"] = [f_in], [f_out, f_keep]
        write_lenses(rep, mod, full)
        r = run(mod, rep, cfg, "--lenses-only")
        adv0 = json.loads((rep / "mymod-adversarial.json").read_text())
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal (memperbaiki juga adv-sec-out lewat pemanggil)"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        delta, _why = pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp1, S, adv0["reviewed"],
                                    adv0["findings"])
        cf = (delta or {}).get("carried_files") or {}
        sec = json.loads(Path(cf["sec"]).read_text())["carried"] if "sec" in cf else []
        cart = json.loads(Path(cf["cart"]).read_text())["carried"] if "cart" in cf else []
        ok &= check("plan_delta: a finding on a changed line goes to its lens as in_change",
                    [(f["id"], f.get("in_change")) for f in cart] == [("adv-cart-in", True)]
                    and not any("in_change" in f for f in sec))
        ok &= check("plan_delta: carried_files hanya lensa yang punya temuan bawaan, lokasi digeser",
                    r.returncode == 0 and set(cf) == {"sec", "cart"}
                    and [(f["id"], f["location"]) for f in sec]
                    == [("adv-sec-out", "mymod.php:30"), ("adv-sec-keep", "mymod.php:35")]
                    and pl.read_delta(str(rep), "mymod", lfp1, S)["carried_files"] == cf)
        new = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        new["sec"]["resolved"] = [{"id": "adv-cart-in", "reason": "salah lensa"}]
        write_lenses(rep, mod, new)
        r = run(mod, rep, cfg, "--lenses-only")
        ok &= check("resolved ber-id lensa lain -> exit 2, tak digabung",
                    r.returncode == 2 and "'resolved'" in r.stderr)
        new["sec"]["resolved"] = [{"id": "adv-sec-out", "reason": "diff menambal pemanggilnya"}]
        new["cart"]["findings"] = [{**f_in, "message": "masih berlaku"}]
        write_lenses(rep, mod, new)
        r = run(mod, rep, cfg, "--lenses-only")
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ids_ = [f["id"] for f in adv["findings"]]
        ok &= check("resolved -> tak dibawa, dicatat dgn alasan; temuan bawaan lain tetap",
                    r.returncode == 0 and "adv-sec-out" not in ids_ and "adv-sec-keep" in ids_
                    and adv["reviewed"].get("resolved_by_delta") == [
                        {"id": "adv-sec-out", "reason": "diff menambal pemanggilnya",
                         "location": "mymod.php:30"}])
        again = [f for f in adv["findings"] if f["id"] == "adv-cart-in"]
        ok &= check("in_change reported again under its id -> one finding, answered",
                    len(again) == 1 and again[0]["message"] == "masih berlaku"
                    and "unanswered_by_delta" not in adv["reviewed"])
        new["cart"]["findings"] = []
        new["cart"]["resolved"] = [{"id": "adv-cart-in", "reason": "baris 5 ditulis ulang"}]
        write_lenses(rep, mod, new)
        r = run(mod, rep, cfg, "--lenses-only")
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("in_change answered with resolved -> gone, recorded with its reason",
                    r.returncode == 0 and "adv-cart-in" not in [f["id"] for f in adv["findings"]]
                    and "adv-cart-in" in [x["id"] for x in adv["reviewed"].get("resolved_by_delta", [])])
    out = wu.merge_lenses({"findings": [{**f_keep, "session": S, "layers_fingerprint": LFP}]},
                          [{"versions": VERS, "findings": [],
                            "resolved": [{"id": "adv-sec-keep", "reason": "x"}]}],
                          session=S, source_fp=SFP, layers_fp="n" * 64, multistore="tidak")
    ok &= check("ronde penuh: resolved diabaikan (tak ada temuan bawaan)",
                "resolved_by_delta" not in out["reviewed"])
    # midtrans 2026-12-15: gabung delta diulang atas isi yang sama + lensa melapor ulang temuan
    # bawaan -> id yang sama 4x di vonis; resolved tak membersihkan salinan yang sudah dicap.
    NFP = "n" * 64
    delta = {"base_layers_fingerprint": LFP, "base_session": S, "files": {}}
    carried = {**f_keep, "session": S, "layers_fingerprint": NFP, "carried_by_delta": True}
    dup = {**f_keep, "location": "mymod.php:36"}
    out = wu.merge_lenses({"findings": [carried, dict(carried), {**f_out, "session": S,
                                                                 "layers_fingerprint": NFP}]},
                          [{"versions": VERS, "findings": [dup]}],
                          session=S, source_fp=SFP, layers_fp=NFP, multistore="tidak",
                          delta=delta, remap=pl.remap_location, module_name="mymod")
    got = [(f["id"], f["location"]) for f in out["findings"]]
    ok &= check("satu id = satu temuan: laporan lensa ronde ini menggantikan salinan lama",
                got.count(("adv-sec-keep", "mymod.php:36")) == 1
                and [i for i, _ in got].count("adv-sec-keep") == 1 and ("adv-sec-out", "mymod.php:30") in got)
    out = wu.merge_lenses({"findings": [carried]},
                          [{"versions": VERS, "findings": [],
                            "resolved": [{"id": "adv-sec-keep", "reason": "ditambal"}]}],
                          session=S, source_fp=SFP, layers_fp=NFP, multistore="tidak",
                          delta=delta, remap=pl.remap_location, module_name="mymod")
    ok &= check("gabung delta diulang: resolved membersihkan temuan bawaan yang sudah dicap isi ini",
                out["findings"] == []
                and [r["id"] for r in out["reviewed"].get("resolved_by_delta", [])] == ["adv-sec-keep"])
    return ok


def test_closed_this_session():
    """Error Lapis 3 sesi ini yang hilang di ronde berikutnya -> reviewed.closed_this_session,
    diakumulasi lintas ronde; sesi lain / visual / warning tak dihitung; muncul lagi -> dikeluarkan."""
    base = {"reviewed": {"session": S},
            "findings": [{"id": "adv-sec-a", "severity": "error", "message": "a", "location": "x.php:1",
                          "session": S, "layers_fingerprint": "o" * 64},
                         {"id": "adv-sec-w", "severity": "warning", "message": "w", "session": S},
                         {"id": "adv-sec-o", "severity": "error", "message": "o", "session": OTHER},
                         {"id": "vis-1", "severity": "error", "message": "v", "session": S,
                          "origin": "visual", "source_fingerprint": "q" * 64}]}
    r1 = wu.merge_lenses(base, [{"versions": VERS, "findings": [
        {"id": "adv-sec-b", "severity": "error", "message": "b"}]}],
        session=S, source_fp=SFP, layers_fp=LFP, multistore="tidak")
    c1 = r1["reviewed"].get("closed_this_session") or []
    ok = check("ronde 2: error sesi ini yang hilang tercatat (bukan warning/sesi lain/visual)",
               [c["id"] for c in c1] == ["adv-sec-a"] and c1[0]["location"] == "x.php:1")
    r2 = wu.merge_lenses(r1, [{"versions": VERS, "findings": []}],
                         session=S, source_fp="2" * 64, layers_fp="m" * 64, multistore="tidak")
    ok &= check("ronde 3: diakumulasi (a dari ronde 2 + b ronde ini)",
                [c["id"] for c in r2["reviewed"].get("closed_this_session") or []] == ["adv-sec-a", "adv-sec-b"])
    r3 = wu.merge_lenses(r2, [{"versions": VERS, "findings": [
        {"id": "adv-sec-a", "severity": "error", "message": "kambuh"}]}],
        session=S, source_fp="3" * 64, layers_fp="k" * 64, multistore="tidak")
    ok &= check("id yang muncul lagi dikeluarkan dari daftar",
                [c["id"] for c in r3["reviewed"].get("closed_this_session") or []] == ["adv-sec-b"])
    r4 = wu.merge_lenses(r3, [{"versions": VERS, "findings": []}],
                         session=OTHER, source_fp="4" * 64, layers_fp="j" * 64, multistore="tidak")
    ok &= check("sesi baru: akumulasi sesi lama tak diwarisi",
                [c["id"] for c in r4["reviewed"].get("closed_this_session") or []] == [])
    return ok


def test_commit_scope():
    """commit_scope: bukti vs scratch di reports dir; perubahan module sesi ini vs yang sudah kotor
    sebelum sesi (catatan plan pertama sesi)."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        g = lambda *a: subprocess.run(["git", "-C", td, *a], capture_output=True, text=True)
        g("init", "-q")
        g("-c", "user.email=t@t", "-c", "user.name=t", "add", "mymod")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "awal")
        (mod / "index.php").write_text("<?php // tambalan sesi lain\n", encoding="utf-8")
        start = pl.record_session_start(str(rep), "mymod", mod, S)
        again = pl.record_session_start(str(rep), "mymod", mod, S)
        ok &= check("record_session_start: git status awal sesi tercatat sekali per sesi",
                    start["git_dirty"] == [" M mymod/index.php"] and again == start)
        (mod / "mymod.php").write_text("<?php // tambalan sesi ini\n", encoding="utf-8")
        (mod / "index.php").write_text("<?php // diubah lagi\n", encoding="utf-8")
        for n in ("mymod-adversarial.json", "mymod-static-9.1.json", "mymod-e2e-9.1-chromium.jsonl",
                  "mymod-e2e.json", "mymod-20261215-101010.json", "mymod-lens-sec-x-y.json",
                  "mymod-flashlight-9.1.progress.log", "mymod-e2e-9.1.json", "lain-static.json",
                  "mymod-e2e-9.1-firefox.json", "mymod-static.jsonl"):
            (rep / n).write_text("{}", encoding="utf-8")
        cs = wu.commit_scope(pl, str(rep), mod, S, str(rep / "mymod-20261215-101010.json"))
        ok &= check("evidence: kanonik/per-versi/histori/tampilan/vonis; module lain tak ikut",
                    cs["evidence"] == ["mymod-20261215-101010.json", "mymod-adversarial.json",
                                       "mymod-e2e-9.1-chromium.jsonl", "mymod-e2e.json",
                                       "mymod-static-9.1.json"])
        ok &= check("scratch: lensa, log kemajuan, e2e per-versi lama, session-start",
                    set(cs["scratch"]) == {"mymod-lens-sec-x-y.json",
                                           "mymod-flashlight-9.1.progress.log",
                                           "mymod-e2e-9.1.json", "mymod-session-start.json",
                                           "mymod-e2e-9.1-firefox.json", "mymod-static.jsonl"})
        # Sejalan dgn plan: yang ditandai e2e_non_evidence_files tak boleh masuk evidence.
        ok &= check("evidence tak memuat satu pun e2e_non_evidence_files plan",
                    not set(pl.non_evidence_e2e_files(str(rep), "mymod")) & set(cs["evidence"]))
        ok &= check("module: berubah sesi ini vs sudah kotor sebelum sesi",
                    cs["module_changed_this_session"] == ["mymod/mymod.php"]
                    and cs["module_dirty_before_session"] == ["mymod/index.php"])
        cs2 = wu.commit_scope(pl, str(rep), mod, OTHER, None)
        ok &= check("sesi lain (catatan awal bukan sesinya) -> module_changed + catatan",
                    "module_note" in cs2 and sorted(cs2["module_changed"])
                    == ["mymod/index.php", "mymod/mymod.php"])
    return ok


def test_stale_delta_other_session():
    """carousel 2026-12-17: sesi harian merencanakan ronde delta untuk isi X (meta delta
    tertulis); sesi rilis baru atas isi X yang sama men-spawn empat lensa PENUH, tetapi gabung
    membaca meta delta sesi lama -> `mode: delta`, `full_reviewed_at: null`, dan temuan review
    dasar sesi lama di luar hunk dibawa & dicap sebagai temuan sesi rilis."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        f_old = {"id": "adv-sec-old", "severity": "error", "message": "temuan sesi lama",
                 "location": "modules/mymod/mymod.php:30", "fix": "y", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["sec"]["findings"] = [f_old]
        write_lenses(rep, mod, full)
        r = run(mod, rep, cfg, "--lenses-only")
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1, S,
                                   module_dir=mod.resolve())
        ok &= check("sesi lama merencanakan delta (meta tertulis, ber-session)",
                    r.returncode == 0 and st["mode"] == "delta"
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is not None)
        ok &= check("meta delta sesi lain tak berlaku",
                    pl.read_delta(str(rep), "mymod", lfp1, OTHER) is None)
        st = pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp1, OTHER,
                                   release_session=OTHER, module_dir=mod.resolve())
        ok &= check("sesi rilis atas isi sama: spawn penuh, meta sesi lama dibiarkan untuk sesinya",
                    st["mode"] == "full" and st["spawn"] and st["delta"] is None
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is not None)
        # Meta sesi lama yang masih tertinggal (mis. ditulis ulang sesudah plan) tetap tak dipakai.
        snap_rv = json.loads((rep / "mymod-adversarial.json").read_text())["reviewed"]
        pl.plan_delta(mod.resolve(), str(rep), "mymod", lfp1, S, snap_rv,
                      json.loads((rep / "mymod-adversarial.json").read_text())["findings"])
        empty = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        write_lenses(rep, mod, empty, session=OTHER)
        r = run(mod, rep, cfg, "--lenses-only", session=OTHER)
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("gabung sesi rilis: mode full, jangkar terisi, temuan sesi lama tak dibawa",
                    r.returncode == 0 and adv["reviewed"]["mode"] == "full"
                    and adv["reviewed"]["full_reviewed_at"] == adv["reviewed"]["reviewed_at"]
                    and "base_session" not in adv["reviewed"]
                    and not any(f.get("id") == "adv-sec-old" for f in adv["findings"]))
    return ok


def test_multistore_change_forces_full():
    """Nilai multistore berubah sejak review dasar -> tak ada ronde delta dan tak ada temuan lama
    yang dibawa: plan memaksa review penuh, wrap-up menolak kembalian delta yang telanjur ada."""
    ok = True

    def run_ms(mod, rep, cfg, value, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                               "--session", S, "--config", str(cfg), "--multistore", value, *extra],
                              capture_output=True, text=True)

    def status(rep, mod, lfp, value):
        return pl.adversarial_status(str(rep), "mymod", list(VERS), 0.0, None, lfp, S,
                                     multistore=value, module_dir=mod.resolve())

    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = make_module(Path(td))
        body = ["<?php", "class Mymod extends Module", "{"] + [f"    public $p{i} = {i};" for i in range(1, 40)] + ["}"]
        (mod / "mymod.php").write_text("\n".join(body) + "\n", encoding="utf-8")
        shop = {"id": "adv-cart-shop", "severity": "error", "message": "query tanpa id_shop",
                "location": "modules/mymod/mymod.php:30", "fix": "scope per toko", "versions": []}
        full = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        full["cart"]["findings"] = [shop]
        write_lenses(rep, mod, full)
        r = run_ms(mod, rep, cfg, "ya", "--lenses-only")
        adv_path = rep / "mymod-adversarial.json"
        ok &= check("dasar: review penuh di bawah multistore ya",
                    r.returncode == 0 and json.loads(adv_path.read_text())["reviewed"]["multistore"] == "ya")
        lines = (mod / "mymod.php").read_text().splitlines()
        lines[4] = "    public $p2 = 22; // tambal"
        (mod / "mymod.php").write_text("\n".join(lines) + "\n", encoding="utf-8")
        lfp1 = pl.source_fingerprint(mod.resolve(), str(rep), scope="layers")
        st = status(rep, mod, lfp1, "ya")
        ok &= check("kontrol: nilai sama -> ronde delta, meta delta tertulis",
                    st["mode"] == "delta" and pl.read_delta(str(rep), "mymod", lfp1, S) is not None)
        st = status(rep, mod, lfp1, "tidak")
        ok &= check("nilai berubah (ya -> tidak) -> review penuh dengan alasannya, meta delta dibuang",
                    st["spawn"] is True and st["mode"] == "full" and st["delta"] is None
                    and "nilai multistore berubah" in st["delta_reason"] and "ya -> tidak" in st["delta_reason"]
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is None)
        # Kembalian ronde delta yang telanjur ditulis sebelum nilainya berubah.
        status(rep, mod, lfp1, "ya")
        empty = {k: {"versions": list(VERS), "findings": []} for k in pl.LENSES}
        write_lenses(rep, mod, empty)
        before = adv_path.read_bytes()
        r = run_ms(mod, rep, cfg, "tidak", "--lenses-only")
        ok &= check("wrap-up: ronde delta atas dasar bernilai lain -> exit 2, kembalian & meta dibuang, "
                    "file adversarial utuh",
                    r.returncode == 2 and "review ber-multistore `ya`" in r.stderr
                    and not list(rep.glob("mymod-lens-*.json"))
                    and pl.read_delta(str(rep), "mymod", lfp1, S) is None and adv_path.read_bytes() == before)
        st = status(rep, mod, lfp1, "tidak")
        ok &= check("plan sesudahnya: spawn review penuh", st["spawn"] is True and st["mode"] == "full")
        write_lenses(rep, mod, empty)
        r = run_ms(mod, rep, cfg, "tidak", "--lenses-only")
        adv = json.loads(adv_path.read_text())
        ok &= check("gabung penuh di bawah tidak: temuan scope toko lama tak dibawa",
                    r.returncode == 0 and adv["reviewed"]["multistore"] == "tidak"
                    and adv["reviewed"]["mode"] == "full"
                    and "adv-cart-shop" not in {f["id"] for f in adv["findings"]})
        st = status(rep, mod, lfp1, "tidak")
        ok &= check("sesudah itu reuse di bawah tidak, dan tak reuse di bawah ya",
                    st["reuse"] is True and status(rep, mod, lfp1, "ya")["reuse"] is False)
    return ok


def main():
    results = [f() for f in (test_merge_rules, test_merge_visual, test_lens_step_gates,
                             test_full_wrap_up, test_skip_adversarial, test_cli_inputs,
                             test_remap_location, test_delta_round,
                             test_multistore_change_forces_full,
                             test_lens_salvage, test_lens_identity,
                             test_delta_resolved, test_closed_this_session,
                             test_commit_scope, test_cross_session_delta,
                             test_stale_delta_other_session)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
