#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Unit test ps-lens-save.py — ekstrak JSON kembalian lensa, cek bentuk & identitas, tulis ke
lens_files; plus perintah next_commands.lens_save plan memakainya.

Jalankan: uv run scripts/tests/test-ps-lens-save.py
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "ps-lens-save.py"
PLAN = HERE / "ps-plan-layers.py"
S = "abcdefghij012345"
VERS = ["1.7.8", "8.1", "9.1"]


def _load(name, modname):
    spec = importlib.util.spec_from_file_location(modname, HERE / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ls = _load("ps-lens-save.py", "ps_lens_save")


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def payload(lens, location="mymod.php:2", versions=None):
    return {"versions": list(VERS),
            "findings": [{"id": f"adv-{lens}-1", "severity": "error", "message": "salah",
                          "location": location, "fix": "perbaiki", "versions": versions or []}]}


def setup(tmp):
    mod = tmp / "mymod"
    mod.mkdir()
    (mod / "mymod.php").write_text("<?php\nclass Mymod extends Module {}\n", encoding="utf-8")
    (mod / "index.php").write_text("<?php\n", encoding="utf-8")
    rep = tmp / "rep"
    rep.mkdir()
    cfg = rep / "psm-config.json"
    cfg.write_text("{}", encoding="utf-8")
    return mod, rep, cfg


def save(mod, cfg, lens, to, text):
    return subprocess.run([sys.executable, str(SCRIPT), str(mod), "--lens", lens, "--to", str(to),
                           "--config", str(cfg), "--from", "-"],
                          input=text, capture_output=True, text=True)


def test_extract():
    p = payload("sec")
    prose = ("Berikut hasil review.\n```json\n" + json.dumps(p) + "\n```\nSelesai {catatan}.")
    two = json.dumps(payload("sec", "a.php:1")) + "\nrevisi:\n" + json.dumps(p)
    ok = check("JSON di tengah prosa + pagar -> objeknya utuh", ls.extract_payload(prose) == p)
    ok &= check("dua objek ber-findings -> yang TERAKHIR", ls.extract_payload(two) == p)
    ok &= check("objek tanpa findings diabaikan; tak ada -> None",
                ls.extract_payload('{"a": 1}') is None and ls.extract_payload("tak ada") is None)
    return ok


def test_cli():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        to = rep / f"mymod-lens-xver-{S}-{'f' * 16}.json"
        r = save(mod, cfg, "xver", to, "ok:\n" + json.dumps(payload("xver")) + "\n")
        out = json.loads(r.stdout) if r.returncode == 0 else {}
        ok &= check("kembalian sah -> ditulis apa adanya + ringkasan stdout",
                    r.returncode == 0 and json.loads(to.read_text()) == payload("xver")
                    and out.get("lens") == "xver" and out.get("errors") == 1
                    and out.get("written") == str(to))
        to.unlink()
        r = save(mod, cfg, "xver", to, json.dumps(payload("sec")))
        ok &= check("id lensa lain -> exit 2, tak ditulis",
                    r.returncode == 2 and "adv-xver-" in r.stderr and not to.exists())
        r = save(mod, cfg, "xver", to,
                 json.dumps(payload("xver", "modules/pengiriman/pengiriman.php:9")))
        ok &= check("location module lain -> exit 2, tak ditulis",
                    r.returncode == 2 and "tak ada di module mymod" in r.stderr and not to.exists())
        (mod / ".psm-develop-plan.md").write_text("# Rencana\n", encoding="utf-8")
        (mod / ".memlog.md").write_text("- (event) x\n", encoding="utf-8")
        for loc in (".psm-develop-plan.md:12", "mymod/.memlog.md:3"):
            r = save(mod, cfg, "xver", to, json.dumps(payload("xver", loc)))
            ok &= check(f"location di catatan psm ({loc}) -> exit 2, tak ditulis",
                        r.returncode == 2 and "catatan psm, bukan source" in r.stderr and not to.exists())
        (mod / ".psm-tools").mkdir()
        (mod / ".psm-tools" / "x.php").write_text("<?php\n", encoding="utf-8")
        r = save(mod, cfg, "xver", to, json.dumps(payload("xver", ".psm-tools/x.php:1")))
        ok &= check("hanya FILE catatan di akar module yang ditolak; isi folder bernama serupa diterima",
                    r.returncode == 0 and to.exists())
        to.unlink(missing_ok=True)
        r = save(mod, cfg, "xver", to, json.dumps(payload("xver", versions=["PS8"])))
        ok &= check("versi di luar target -> exit 2 (validate_adversarial), tak ditulis",
                    r.returncode == 2 and not to.exists())
        r = save(mod, cfg, "sec", to, json.dumps(payload("sec")))
        ok &= check("--to path lensa lain (xver) untuk --lens sec -> exit 2",
                    r.returncode == 2 and "bukan path lensa sec" in r.stderr and not to.exists())
        r = save(mod, cfg, "xver", rep / f"other-lens-xver-{S}-{'f' * 16}.json",
                 json.dumps(payload("xver")))
        ok &= check("--to path module lain -> exit 2", r.returncode == 2)
        r = save(mod, cfg, "xver", to, "lensa tak mengembalikan JSON")
        ok &= check("tanpa JSON -> exit 2", r.returncode == 2 and "findings" in r.stderr)
        r = save(mod, cfg, "nope", to, json.dumps(payload("xver")))
        ok &= check("--lens tak dikenal -> exit 2", r.returncode == 2)
    return ok


def test_unanswered():
    """A delta round asks a lens about findings on changed lines; the gaps are named, not refused."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        fp = "f" * 16
        to = rep / f"mymod-lens-sec-{S}-{fp}.json"
        (rep / f"mymod-adversarial-delta-{fp}-carried-sec.json").write_text(json.dumps({"carried": [
            {"id": "adv-sec-changed", "in_change": True}, {"id": "adv-sec-1", "in_change": True},
            {"id": "adv-sec-elsewhere"}]}), encoding="utf-8")
        meta = rep / f"mymod-adversarial-delta-{fp}.json"
        meta.write_text(json.dumps({"session": S}), encoding="utf-8")
        r = save(mod, cfg, "sec", to, json.dumps(payload("sec")))
        out = json.loads(r.stdout) if r.returncode == 0 else {}
        ok &= check("in_change without an answer -> written, id listed in `unanswered`",
                    to.exists() and out.get("unanswered") == ["adv-sec-changed"])
        answered = {**payload("sec"), "resolved": [{"id": "adv-sec-changed", "reason": "rewritten"}]}
        r = save(mod, cfg, "sec", to, json.dumps(answered))
        ok &= check("every in_change finding answered -> no `unanswered`",
                    r.returncode == 0 and "unanswered" not in json.loads(r.stdout))
        meta.write_text(json.dumps({"session": "zzzzzzzzzz012345"}), encoding="utf-8")
        r = save(mod, cfg, "sec", to, json.dumps(payload("sec")))
        ok &= check("delta of another session over the same content asks nothing",
                    r.returncode == 0 and "unanswered" not in json.loads(r.stdout))
    return ok


def test_plan_lens_save():
    """Perintah next_commands.lens_save plan menulis ke adversarial.lens_files lensa itu."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        mod, rep, cfg = setup(Path(td))
        r = subprocess.run([sys.executable, str(PLAN), str(mod), "--reports-dir", str(rep),
                            "--session", S, "--config", str(cfg), "--per-version",
                            "--multistore", "tidak"], capture_output=True, text=True)
        d = json.loads(r.stdout) if r.returncode == 0 else {}
        nc = d.get("next_commands") or {}
        files = (d.get("adversarial") or {}).get("lens_files") or {}
        cmds = nc.get("lens_save") or {}
        ok &= check("plan: lens_save per lensa, menyebut path lens_files-nya",
                    set(cmds) == set(files) and len(files) == 4
                    and all(files[k] in cmds[k] and "--from -" in cmds[k] for k in cmds))
        if cmds.get("cart"):
            r = subprocess.run(cmds["cart"], shell=True, input=json.dumps(payload("cart")),
                               capture_output=True, text=True)
            ok &= check("perintah lens_save cart dijalankan apa adanya -> lens_files.cart ditulis",
                        r.returncode == 0 and Path(files["cart"]).is_file())
    return ok


def main():
    results = [f() for f in (test_extract, test_cli, test_unanswered, test_plan_lens_save)]
    print("SEMUA LOLOS" if all(results) else "ADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
