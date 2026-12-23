#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-visual-save.py — read-merge cacat visual ke visual-pending, dicap dari rekaman
histori sel; plus next_commands.visual_save plan dan wrap-up menggabungnya.

Jalankan: uv run scripts/tests/test-ps-visual-save.py
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "ps-visual-save.py"
PLAN = HERE / "ps-plan-layers.py"
S, OTHER = "abcdefghij012345", "zzzzzzzzzz999999"


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pl = _load("ps-plan-layers.py", "ps_plan_layers_vs")


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def setup(tmp):
    mod = tmp / "mymod"
    mod.mkdir()
    (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n", encoding="utf-8")
    rep = tmp / "rep"
    rep.mkdir()
    cfg = rep / "psm-config.json"
    cfg.write_text(json.dumps({"psm_target_versions": "9.1", "psm_e2e_browsers": "chromium"}),
                   encoding="utf-8")
    return mod, rep, cfg


def seed(rep, session, fp):
    pl.append_record(pl.history_path(str(rep), "mymod", "9.1", "chromium"),
                     {"version": "9.1", "browser": "chromium", "state": "pass",
                      "started_at": "2026-12-15T10:00:00.000000+00:00", "session": session,
                      "source_fingerprint": fp})


def save(mod, rep, cfg, text, cell="9.1:chromium", session=S):
    return subprocess.run([sys.executable, str(SCRIPT), str(mod), "--reports-dir", str(rep),
                           "--session", session, "--config", str(cfg), "--cell", cell,
                           "--from", "-"], input=text, capture_output=True, text=True)


FIND = {"id": "currency-empty", "severity": "error", "message": "dropdown Currency kosong",
        "location": "views/templates/front/payment.tpl:12", "versions": ["9.1"]}


def test_save():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        pending = rep / "mymod-visual-pending.json"
        r = save(mod, rep, cfg, json.dumps({"findings": [FIND]}))
        ok &= check("histori sel kosong -> exit 2, tak ditulis",
                    r.returncode == 2 and "kosong" in r.stderr and not pending.exists())
        seed(rep, OTHER, "f" * 64)
        r = save(mod, rep, cfg, json.dumps({"findings": [FIND]}))
        ok &= check("rekaman terbaru sesi lain -> exit 2", r.returncode == 2 and OTHER in r.stderr)
        seed(rep, S, "a" * 64)
        r = save(mod, rep, cfg, "Temuan:\n```json\n" + json.dumps({"findings": [FIND]}) + "\n```")
        d = json.loads(pending.read_text()) if pending.exists() else {}
        f = (d.get("findings") or [{}])[0]
        ok &= check("ditulis: id ber-awalan vis-, dicap session & fingerprint rekaman sel, "
                    "versions top-level memuat versi sel",
                    r.returncode == 0 and f.get("id") == "vis-currency-empty"
                    and f.get("session") == S and f.get("source_fingerprint") == "a" * 64
                    and d.get("versions") == ["9.1"]
                    and json.loads(r.stdout) == {"written": str(pending), "added": 1,
                                                 "replaced": 0, "findings": 1})
        other = {**FIND, "id": "vis-layout", "message": "layout ambruk"}
        r = save(mod, rep, cfg, json.dumps(other))
        r2 = save(mod, rep, cfg, json.dumps({**FIND, "message": "revisi"}))
        d = json.loads(pending.read_text())
        ok &= check("read-merge: entri lain dipertahankan; id sama (sesi & fp sama) diganti",
                    r.returncode == 0 and r2.returncode == 0
                    and sorted(x["id"] for x in d["findings"]) == ["vis-currency-empty", "vis-layout"]
                    and next(x for x in d["findings"] if x["id"] == "vis-currency-empty")["message"]
                    == "revisi" and json.loads(r2.stdout)["replaced"] == 1)
        before = pending.read_text()
        r = save(mod, rep, cfg, json.dumps({**FIND, "severity": "critical"}))
        ok &= check("bentuk tak sah (severity critical) -> exit 2, file tak berubah",
                    r.returncode == 2 and pending.read_text() == before)
        r = save(mod, rep, cfg, json.dumps(FIND), cell="9.1")
        ok &= check("--cell tanpa browser -> exit 2", r.returncode == 2)
        # wrap-up menggabungnya ke file adversarial (fingerprint = isi sekarang)
        wu = _load("ps-wrap-up.py", "ps_wrap_up_vs")
        agg = _load("ps-aggregate.py", "ps_aggregate_vs")
        cur = pl.e2e_fingerprint(mod.resolve(), str(rep), [])
        seed(rep, S, cur)
        pending.unlink()
        save(mod, rep, cfg, json.dumps(FIND))
        wu.visual_step(agg, str(rep), "mymod", session=S, source_fp=cur, cfg_versions=["9.1"],
                       log=lambda m: None)
        adv = json.loads((rep / "mymod-adversarial.json").read_text())
        ok &= check("wrap-up visual_step menggabung entri buatan visual-save",
                    [x["id"] for x in adv["findings"]] == ["vis-currency-empty"]
                    and adv["findings"][0]["origin"] == "visual" and not pending.exists())
    return ok


def test_plan():
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        r = subprocess.run([sys.executable, str(PLAN), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--config", str(cfg), "--per-version",
                            "--multistore", "tidak"], capture_output=True, text=True)
        d = json.loads(r.stdout) if r.returncode == 0 else {}
        vs = (d.get("next_commands") or {}).get("visual_save") or {}
        return check("plan: next_commands.visual_save per sel cakupan run (--cell, --from -)",
                     list(vs) == ["9.1:chromium"] and "--cell 9.1:chromium" in vs["9.1:chromium"]
                     and "ps-visual-save.py" in vs["9.1:chromium"])


def main():
    results = [f() for f in (test_save, test_plan)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
