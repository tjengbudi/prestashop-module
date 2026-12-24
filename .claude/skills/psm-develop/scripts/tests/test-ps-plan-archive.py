#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""Unit test untuk ps-plan-archive.py — rencana aktif tetap kecil, siklus tertutup pindah ke arsip.

Kontrak: (1) hanya mengarsip bila tak ada item terbuka (status salah ketik = terbuka); (2) preamble
dan --keep tetap aktif, sisanya pindah utuh dan urut; (3) companion .json ikut, pair-check tetap
bersih; (4) arsip ditambah per run, pointer tak dobel; (5) rencana tanpa marker butuh --whole;
(6) --dry-run tak menulis; input salah -> exit 2.
Jalankan: uv run scripts/tests/test-ps-plan-archive.py
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE.parent / file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


arc = load("ppa", "ps-plan-archive.py")
inv = load("pmi", "ps-module-inventory.py")


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = arc.main(argv)
    res: dict = json.loads(out.getvalue()) if out.getvalue() else {}
    return rc, res, err.getvalue()


PREAMBLE = "# Rencana bankwire\n\nMultistore: ya (source: keputusan)\nverify_attempts: 0\n\n"


def section(name, status=None, body="isi"):
    return f"## {name}\n" + (f"Status: {status}\n" if status else "") + f"{body}\n\n"


def module(td, sections, items):
    m = Path(td) / "m"
    m.mkdir()
    (m / ".psm-develop-plan.md").write_text(PREAMBLE + "".join(sections), encoding="utf-8")
    (m / ".psm-develop-plan.json").write_text(json.dumps({"items": items, "verify_attempts": 2}), encoding="utf-8")
    return m


def item(fn, status):
    return {"function": fn, "status": status, "add_hooks": []}


def main():
    ok = True
    print("\n[ps-plan-archive]")
    with tempfile.TemporaryDirectory() as td:
        m = module(td, [section("Keputusan desain kunci", body="aturan tetap"), section("fitur-a", "diterapkan"),
                        section("Verifikasi (ronde 1.0.32)", body="hijau"), section("fitur-b", "batal")],
                   [item("fitur-a", "diterapkan"), item("fitur-b", "batal")])
        plan = m / ".psm-develop-plan.md"
        before = plan.read_text()
        rc, res, _ = run(["--plan", str(plan), "--dry-run"])
        ok &= check("--dry-run lapor archived, tak menulis",
                    rc == 0 and res["status"] == "archived" and plan.read_text() == before
                    and not (m / ".psm-develop-plan.archive.md").exists())

        rc, res, _ = run(["--plan", str(plan), "--keep", "Keputusan desain", "--label", "release 1.0.32"])
        active, archive = plan.read_text(), (m / ".psm-develop-plan.archive.md").read_text()
        ok &= check("siklus tertutup -> 3 seksi pindah, keputusan tetap aktif",
                    rc == 0 and res["moved_sections"] == 3 and res["kept_sections"] == ["Keputusan desain kunci"]
                    and "## Keputusan desain kunci" in active and "## fitur-a" not in active)
        ok &= check("preamble utuh + satu pointer ke arsip",
                    active.startswith(PREAMBLE.rstrip("\n")) and active.count(arc.POINTER_MARK) == 1
                    and ".psm-develop-plan.archive.md" in active)
        ok &= check("arsip memuat seksi pindahan urut, berlabel",
                    "release 1.0.32" in archive and archive.index("## fitur-a") < archive.index("## Verifikasi")
                    < archive.index("## fitur-b") and "aturan tetap" not in archive)
        first = [ln for ln in PREAMBLE.splitlines() if ln.strip()][0]
        ok &= check("arsip dibuka salinan pembuka rencana (kutipan), sebelum seksi pindahan",
                    res["preamble_copied"] is True and "### Plan opener at archive time" in archive
                    and "> " + first in archive
                    and archive.index("### Plan opener at archive time") < archive.index("## fitur-a")
                    and arc.POINTER_MARK not in archive)
        ok &= check("kutipan pembuka bukan seksi/penanda status baru di arsip",
                    not any(ln.startswith("## ") and "opener" in ln.lower() for ln in archive.splitlines())
                    and arc.quoted_preamble(["\n", "x " + arc.POINTER_MARK + "\n"]) == "")
        pj = json.loads((m / ".psm-develop-plan.json").read_text())
        aj = json.loads((m / ".psm-develop-plan.archive.json").read_text())
        ok &= check("companion .json: item pindah, verify_attempts tetap",
                    pj == {"items": [], "verify_attempts": 2} and len(aj["archives"]) == 1
                    and [i["function"] for i in aj["archives"][0]["items"]] == ["fitur-a", "fitur-b"])
        ok &= check("pair-check bersih atas rencana kosong hasil arsip", inv.pair_check(m)["ok"])

        plan.write_text(plan.read_text() + section("fitur-c", "diterapkan"))
        (m / ".psm-develop-plan.json").write_text(json.dumps({"items": [item("fitur-c", "diterapkan")]}))
        ok &= check("pair-check tetap jalan begitu item baru ada", inv.pair_check(m)["ok"])
        rc, res, _ = run(["--plan", str(plan), "--keep", "Keputusan desain"])
        active, archive = plan.read_text(), (m / ".psm-develop-plan.archive.md").read_text()
        aj = json.loads((m / ".psm-develop-plan.archive.json").read_text())
        ok &= check("run kedua: arsip ditambah, pointer tak dobel",
                    rc == 0 and archive.count("<!-- psm:plan-archive date=") == 2 and "## fitur-a" in archive
                    and active.count(arc.POINTER_MARK) == 1 and len(aj["archives"]) == 2)
        rc, res, _ = run(["--plan", str(plan), "--keep", "Keputusan desain"])
        ok &= check("tak ada yang tersisa -> nothing_to_archive, exit 0", rc == 0 and res["status"] == "nothing_to_archive")

    with tempfile.TemporaryDirectory() as td:
        m = module(td, [section("fitur-a", "diterapkan"), section("fitur-b", "direncanakan"),
                        section("fitur-c", "dicathet")],
                   [item("fitur-a", "diterapkan"), item("fitur-b", "direncanakan"), item("fitur-c", "dicathet")])
        plan = m / ".psm-develop-plan.md"
        before = plan.read_text()
        rc, res, _ = run(["--plan", str(plan)])
        ok &= check("item terbuka -> ditolak exit 1, tak ada yang ditulis",
                    rc == 1 and res["status"] == "open_items" and res["open_items"] == ["fitur-b", "fitur-c"]
                    and plan.read_text() == before and not (m / ".psm-develop-plan.archive.md").exists())
        ok &= check("status salah ketik dilaporkan", res["unknown_status"] == [{"section": "fitur-c", "status": "dicathet"}])

    with tempfile.TemporaryDirectory() as td:
        m = module(td, [section("fitur-a", "diterapkan")], [item("fitur-a", "diterapkan"), item("fitur-x", "direncanakan")])
        rc, res, _ = run(["--plan", str(m / ".psm-develop-plan.md")])
        ok &= check("item terbuka hanya di .json -> tetap ditolak", rc == 1 and res["open_items"] == ["fitur-x"])

    with tempfile.TemporaryDirectory() as td:
        m = Path(td)
        plan = m / ".psm-cross-plan.md"
        plan.write_text("# Cross plan\n\n## 1. Analisis\nx\n\n## C1 — perubahan\ny\n\n## Backlog terbuka\nz\n")
        rc, res, _ = run(["--plan", str(plan)])
        ok &= check("rencana tanpa marker tanpa --whole -> no_markers exit 1", rc == 1 and res["status"] == "no_markers")
        rc, res, _ = run(["--plan", str(plan), "--whole", "--keep", "Backlog"])
        active = plan.read_text()
        ok &= check("--whole: semua pindah kecuali --keep; tanpa companion .json",
                    rc == 0 and res["moved_sections"] == 2 and "## Backlog terbuka" in active
                    and "## C1" not in active and not (m / ".psm-cross-plan.archive.json").exists())

    rc, _, err = run(["--plan", "/tmp/tak-ada/.psm-develop-plan.md"])
    ok &= check("rencana tak ada -> exit 2", rc == 2 and "not found" in err)
    rc, _, err = run(["--plan", "{project-root}/m/.psm-develop-plan.md"])
    ok &= check("token {project-root} ditolak -> exit 2", rc == 2)

    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
