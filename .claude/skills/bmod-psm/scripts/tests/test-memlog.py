#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test untuk memlog.py — log append-only yang dipakai semua skill psm.

Kontrak: (1) init membuat file ber-frontmatter dan menolak menimpa; (2) append selalu menambah
satu baris di akhir, apa pun isi teksnya; (3) set mengganti satu field frontmatter tanpa
menyentuh entri; (4) tiap perintah meng-echo keadaan baru sebagai satu baris JSON; (5) file
tujuan yang tak sah = galat, isi lama tak berubah.
Jalankan: uv run scripts/tests/test-memlog.py
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("memlog", HERE.parent / "memlog.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(*argv):
    """(rc, JSON stdout | {}, stderr). Galat yang tak ditangani skrip dihitung rc 1, seperti di CLI."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = mod.main(list(argv))
        except SystemExit as e:
            rc = e.code
        except Exception as e:  # noqa: BLE001 - CLI mencetak traceback dan keluar 1
            rc = 1
            print(f"{type(e).__name__}: {e}", file=sys.stderr)
    return rc, json.loads(out.getvalue()) if out.getvalue().strip() else {}, err.getvalue()


def entries(path):
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("- ")]


def test_init_and_append():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "modul" / "run"
        rc, res, _ = run("init", "--workspace", str(ws), "--field", "topic=Uji: a = b", "--field", "goal=x")
        path = ws / ".memlog.md"
        text = path.read_text(encoding="utf-8")
        ok &= check("init --workspace: folder dibuat, file = <workspace>/.memlog.md, echo JSON",
                    rc == 0 and res == {"ok": True, "memlog": str(path), "entries": 0})
        ok &= check("init: frontmatter berurutan, nilai ber-':' dan '=' utuh, updated di akhir",
                    text.startswith("---\ntopic: Uji: a = b\ngoal: x\nupdated: ") and text.count("---\n") == 2)
        rc, _, err = run("init", "--workspace", str(ws))
        ok &= check("init kedua -> exit 2, file tak ditimpa",
                    rc == 2 and "already exists" in err and path.read_text(encoding="utf-8") == text)
        rc, _, err = run("init", "--path", str(Path(td) / "lain.md"), "--field", "tanpa-sama-dengan")
        ok &= check("--field tanpa '=' -> exit 2, tak membuat file",
                    rc == 2 and "key=value" in err and not (Path(td) / "lain.md").exists())

        run("append", "--path", str(path), "--text", "pertama")
        run("append", "--workspace", str(ws), "--type", "idea", "--by", "user", "--text", "baris satu\n  baris   dua")
        rc, res, _ = run("append", "--path", str(path), "--by", "coach", "--text", "--- bukan pagar")
        ok &= check("append: urut kejadian, tag (type by who), teks multi-baris jadi satu baris",
                    rc == 0 and res["entries"] == 3 and entries(path) == [
                        "- pertama", "- (idea by user) baris satu baris dua", "- (by coach) --- bukan pagar"])
        rc, res, _ = run("append", "--path", str(path), "--type", "event", "--text", "selesai")
        ok &= check("append sesudah entri berisi '---': entri lama utuh, yang baru di akhir",
                    res["entries"] == 4 and entries(path)[:3] == [
                        "- pertama", "- (idea by user) baris satu baris dua", "- (by coach) --- bukan pagar"]
                    and entries(path)[-1] == "- (event) selesai")
        ok &= check("tak ada file sementara tertinggal", [p.name for p in ws.iterdir()] == [".memlog.md"])
    return ok


def test_set():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "m.md"
        run("init", "--path", str(path), "--field", "topic=lama")
        run("append", "--path", str(path), "--text", "satu")
        rc, res, _ = run("set", "--path", str(path), "--key", "topic", "--value", "baru\nbaris kedua")
        head = path.read_text(encoding="utf-8").split("---\n")[1]
        ok &= check("set: field diganti di tempat, newline dinetralkan, entri tak berubah",
                    rc == 0 and res["entries"] == 1 and head.startswith("topic: baru baris kedua\nupdated: ")
                    and entries(path) == ["- satu"])
        run("set", "--path", str(path), "--key", "status", "--value", "x")
        head = path.read_text(encoding="utf-8").split("---\n")[1]
        ok &= check("set key baru: ditambahkan, updated tetap paling akhir",
                    [ln.split(":")[0] for ln in head.splitlines()] == ["topic", "status", "updated"])
    return ok


def test_bad_targets():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        rc, res, err = run("append", "--path", str(Path(td) / "tak-ada.md"), "--text", "x")
        ok &= check("append ke file yang belum di-init -> gagal, tak membuat file",
                    rc != 0 and res == {} and not (Path(td) / "tak-ada.md").exists())
        plain = Path(td) / "polos.md"
        plain.write_text("catatan tanpa frontmatter\n", encoding="utf-8")
        rc, res, err = run("append", "--path", str(plain), "--text", "x")
        ok &= check("append ke file tanpa frontmatter -> gagal dengan sebab, isi lama utuh",
                    rc != 0 and res == {} and "frontmatter" in err
                    and plain.read_text(encoding="utf-8") == "catatan tanpa frontmatter\n")
        rc, _, _ = run("append", "--text", "x")
        ok &= check("tanpa --workspace/--path -> exit 2", rc == 2)
        rc, _, _ = run("append", "--workspace", td, "--path", str(plain), "--text", "x")
        ok &= check("--workspace dan --path bersamaan -> exit 2", rc == 2)
    return ok


def main():
    results = [test_init_and_append(), test_set(), test_bad_targets()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
