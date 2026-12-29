#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test ps-warning-notes.py — seksi `Warning validate` = daftar warning vonis terakhir,
diganti utuh (bankwire 2026-12-23: akumulasi per id membengkak karena id lensa berganti tiap run).

Jalankan: uv run scripts/tests/test-ps-warning-notes.py
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SCRIPT = HERE / "ps-warning-notes.py"


def _load():
    spec = importlib.util.spec_from_file_location("ps_warning_notes", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load()


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(*args):
    r = subprocess.run([sys.executable, str(SCRIPT), *[str(a) for a in args]],
                       capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def finding(source, fid, severity, message, location="a.php:10"):
    return {"source": source, "id": fid, "severity": severity, "message": message,
            "fix": "", "location": location}


def verdict(ready=True, both=(), only_91=(), errors=()):
    """Vonis dua versi: `both` muncul di keduanya, `only_91` hanya di 9.1."""
    def layers(fs):
        out = {k: {"findings": []} for k in ("static", "flashlight", "adversarial", "e2e", "scenario")}
        for f in fs:
            out[f["source"]]["findings"].append(f)
        return out
    return {"module": "mymod", "ready": ready, "pass": ready,
            "versions": {"8.1": {"layers": layers([*both, *errors])},
                         "9.1": {"layers": layers([*both, *only_91, *errors])}}}


W_ADV = finding("adversarial", "adv-sec-x", "warning",
                "Kunci dibaca lewat cache di a.php versi 1.0.8. Kalimat kedua tak ikut.", "a.php:12")
W_STATIC = finding("static", "ps-rule-1", "warning", "Pakai API lama", "b.php:3")
W_91 = finding("adversarial", "adv-xver-y", "warning", "Hanya di 9.1!\nBaris berikut.", "")
ERR = finding("adversarial", "adv-cart-z", "error", "Pemblokir.")


def test_previous_count():
    ok = True
    ok &= check("previous_count: marker of the section, None without section or marker",
                mod.previous_count("# p\n## Warning validate\n<!-- psm:warning-validate verdict=a.json "
                                   "ready=true warnings=7 -->\n- x\n") == 7
                and mod.previous_count("# p\n") is None
                and mod.previous_count("## Warning validate\n- by hand\n") is None
                and mod.previous_count("## Warning validate") is None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "mymod").mkdir()
        plan = root / "plan.md"
        plan.write_text("# plan\n", encoding="utf-8")
        name = "mymod-20260101-00000{}.json"
        (root / name.format(1)).write_text(json.dumps(verdict(both=[W_ADV, W_STATIC])), encoding="utf-8")
        _rc, out, _e = run(root / "mymod", "--reports-dir", root, "--plan", plan)
        first = json.loads(out)
        (root / name.format(2)).write_text(json.dumps(verdict(both=[W_ADV])), encoding="utf-8")
        _rc, out, _e = run(root / "mymod", "--reports-dir", root, "--plan", plan)
        second = json.loads(out)
        ok &= check("the output names the trend: null -> 2, then 2 -> 1",
                    (first["previous"], first["warnings"]) == (None, 2)
                    and (second["previous"], second["warnings"]) == (2, 1))
    return ok


def test_render():
    ok = True
    lines, count = mod.render(verdict(both=[W_ADV, W_STATIC], only_91=[W_91], errors=[ERR]), "mymod-1.json")
    ok &= check("judul + penanda mesin memuat vonis, ready, dan jumlah",
                lines[0] == "## Warning validate"
                and lines[1] == "<!-- psm:warning-validate verdict=mymod-1.json ready=true warnings=3 -->"
                and count == 3)
    ok &= check("satu baris per (lapis, id) walau muncul di dua versi; error tak ikut",
                len(lines) == 5 and not any("adv-cart-z" in ln for ln in lines))
    ok &= check("urutan lapis: static dulu, lalu adversarial per id",
                [ln.split("`")[1] for ln in lines[2:]] == ["ps-rule-1", "adv-sec-x", "adv-xver-y"])
    ok &= check("kalimat pertama saja; titik di nama file dan versi bukan akhir kalimat",
                lines[3] == "- `adv-sec-x` — `a.php:12` — Kunci dibaca lewat cache di a.php versi 1.0.8. (adversarial)")
    ok &= check("versi disebut hanya bila tak semua versi memuatnya; tanpa lokasi -> '-'; satu baris",
                lines[4] == "- `adv-xver-y` — - — Hanya di 9.1! (adversarial; 9.1)")
    lines, count = mod.render(verdict(ready=False), "v.json")
    ok &= check("tanpa warning: seksi tetap ada (judul + penanda), ready false tercatat",
                count == 0 and len(lines) == 2 and "ready=false warnings=0" in lines[1])
    long = mod.first_sentence("x" * 500)
    ok &= check("kalimat sangat panjang dipotong", len(long) <= mod.SENTENCE_CAP and long.endswith("…"))
    return ok


def test_replace():
    ok = True
    sec = ["## Warning validate", "<!-- m -->", "- `b` — - — baru (static)"]
    text = "# Rencana\n\n## fungsi-a\nisi a\n\n## Warning validate\n- `lama-1` x\n- `lama-2` y (tak muncul lagi)\n\n## fungsi-b\nisi b\n"
    new, replaced = mod.replace_section(text, sec)
    ok &= check("seksi lama diganti utuh, seksi lain tak tersentuh",
                replaced and "lama-1" not in new and "tak muncul lagi" not in new
                and new == "# Rencana\n\n## fungsi-a\nisi a\n\n## Warning validate\n<!-- m -->\n- `b` — - — baru (static)\n\n## fungsi-b\nisi b\n")
    again, _ = mod.replace_section(new, sec)
    ok &= check("idempoten: jalan dua kali, hasil sama", again == new)
    new, replaced = mod.replace_section("# Rencana\n\n## fungsi-a\nisi a\n\n\n", sec)
    ok &= check("belum ada seksinya -> ditambahkan di akhir, satu baris kosong sebelumnya",
                not replaced and new.endswith("isi a\n\n## Warning validate\n<!-- m -->\n- `b` — - — baru (static)\n"))
    new, replaced = mod.replace_section("## Warning validate\nlama\n", sec)
    ok &= check("seksi di akhir file diganti sampai habis", replaced and "lama" not in new)
    new, _ = mod.replace_section("# R\r\n\r\n## Warning validate\r\nlama\r\n\r\n## z\r\nisi\r\n", sec)
    ok &= check("akhir baris CRLF dipertahankan", "\r\n" in new and "\n" not in new.replace("\r\n", ""))
    new, replaced = mod.replace_section("## Warning validate lain\nisi\n", sec)
    ok &= check("judul lain yang berawalan sama tak dianggap seksi itu",
                not replaced and "## Warning validate lain\nisi\n" in new)
    return ok


def test_cli():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        module, rep = root / "mymod", root / "rep"
        module.mkdir()
        rep.mkdir()
        rc, _, err = run(module, "--reports-dir", rep)
        ok &= check("tanpa vonis -> exit 2", rc == 2 and "vonis mymod tak ada" in err)
        (rep / "mymod-20261201-100000.json").write_text(json.dumps(verdict(both=[W_STATIC])))
        (rep / "mymod-20261223-100000.json").write_text(json.dumps(verdict(both=[W_ADV])))
        (rep / "mymod-static.json").write_text("{}")
        (rep / "mymodlain-20261224-100000.json").write_text(json.dumps(verdict(both=[W_91])))
        rc, out, _ = run(module, "--reports-dir", rep)
        ok &= check("default: vonis TERBARU module ini (file lapis & module lain tak terambil)",
                    rc == 0 and "verdict=mymod-20261223-100000.json" in out and "adv-sec-x" in out
                    and "ps-rule-1" not in out and "adv-xver-y" not in out)
        plan = module / ".psm-develop-plan.md"
        plan.write_text("# Rencana\n\n## f\nisi\n", encoding="utf-8")
        rc, out, _ = run(module, "--reports-dir", rep, "--plan", plan)
        ack = json.loads(out) if out.strip() else {}
        ok &= check("--plan: seksi ditambahkan, ack JSON",
                    rc == 0 and ack.get("warnings") == 1 and ack.get("replaced") is False
                    and "adv-sec-x" in plan.read_text(encoding="utf-8"))
        rc, out, _ = run(module, "--reports-dir", rep, "--plan", plan,
                         "--verdict", rep / "mymod-20261201-100000.json")
        text = plan.read_text(encoding="utf-8")
        ok &= check("--verdict + --plan: seksi diganti dengan isi vonis yang disebut",
                    rc == 0 and json.loads(out)["replaced"] is True and "ps-rule-1" in text
                    and "adv-sec-x" not in text and text.count("## Warning validate") == 1
                    and text.startswith("# Rencana\n\n## f\nisi\n"))
        # A verdict without Layer 3 must not wipe the backlog of the last full verdict.
        before = plan.read_text(encoding="utf-8")
        for label, extra in (("layers_run.adversarial false", {"layers_run": {"adversarial": False}}),
                             ("skipped_by_design", {"skipped_by_design": ["adversarial"]})):
            partial = rep / "mymod-20261224-090000.json"
            partial.write_text(json.dumps({**verdict(both=[W_91]), **extra}))
            rc, out, _ = run(module, "--reports-dir", rep, "--plan", plan, "--verdict", partial)
            ack = json.loads(out) if out.strip() else {}
            ok &= check(f"--plan with {label}: nothing written, ack says why, exit 0",
                        rc == 0 and ack.get("written") is False and ack.get("replaced") is False
                        and "Layer 3" in (ack.get("reason") or "")
                        and plan.read_text(encoding="utf-8") == before)
            rc, out, _ = run(module, "--reports-dir", rep, "--verdict", partial)
            ok &= check(f"without --plan the section of such a verdict still prints ({label})",
                        rc == 0 and "adv-xver-y" in out)
            partial.unlink()
        ran = rep / "mymod-20261224-090000.json"
        ran.write_text(json.dumps({**verdict(both=[W_91]), "layers_run": {"adversarial": True}}))
        rc, out, _ = run(module, "--reports-dir", rep, "--plan", plan, "--verdict", ran)
        ok &= check("--plan with Layer 3 run: written as before, ack says written",
                    rc == 0 and json.loads(out).get("written") is True
                    and "adv-xver-y" in plan.read_text(encoding="utf-8"))
        ran.unlink()
        rc, _, err = run(module, "--reports-dir", rep, "--plan", root / "tak-ada.md")
        ok &= check("rencana tak ada -> exit 2, tak dibuat", rc == 2 and not (root / "tak-ada.md").exists())
        (rep / "mymod-20261231-100000.json").write_text("[1, 2]")
        rc, _, err = run(module, "--reports-dir", rep)
        ok &= check("vonis bukan bentuk agregat -> exit 2", rc == 2 and "error" in err)
        rc, _, _ = run(root / "bukan-module", "--reports-dir", rep)
        ok &= check("module tak ada -> exit 2", rc == 2)
    return ok


def main():
    results = [test_previous_count(), test_render(), test_replace(), test_cli()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


def test_suite():
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
