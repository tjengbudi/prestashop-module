#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test untuk seed-kb.py — knowledge base project diisi dari bibit tanpa menimpa isi project.

Jalankan: uv run scripts/tests/test-seed-kb.py
"""
import importlib.util
import io
import json
import sys
import tempfile
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
spec = importlib.util.spec_from_file_location("seed_kb", SCRIPTS / "seed-kb.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def write(base, **files):
    for rel, text in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def run(root, seed=None, *extra):
    out, err = io.StringIO(), io.StringIO()
    args = ["--project-root", str(root), *(["--seed-dir", str(seed)] if seed else []), *extra]
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(args)
    return rc, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_seed_and_update():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        root.mkdir()
        write(seed, **{"tech/a.md": "a v1\n", "tech/b.md": "b v1\n", "ecommerce/c.md": "c v1\n"})
        mem = root / "_bmad" / "psm" / "memory"

        rc, rep, _ = run(root, seed, "--dry-run")
        ok &= check("dry-run project kosong: 3 akan disalin, tak ada yang ditulis",
                    rc == 0 and len(rep["added"]) == 3 and rep["dry_run"] and not (root / "_bmad").exists())
        rc, rep, _ = run(root, seed)
        ok &= check("project kosong: semua bibit disalin + catatan hash",
                    rc == 0 and rep["status"] == "seeded" and sorted(rep["added"]) == ["ecommerce/c.md", "tech/a.md", "tech/b.md"]
                    and (mem / "tech/a.md").read_text() == "a v1\n"
                    and sorted(json.loads((mem / mod.MANIFEST).read_text())["files"]) == sorted(rep["added"]))
        before = tree(root)
        rc, rep, _ = run(root, seed)
        ok &= check("jalan ulang: up-to-date, tak ada yang berubah",
                    rc == 0 and rep["status"] == "up-to-date" and len(rep["same"]) == 3 and tree(root) == before)

        # Bibit versi berikut: a berubah (project tak menyentuhnya), b berubah (project mengeditnya), d baru.
        write(seed, **{"tech/a.md": "a v2\n", "tech/b.md": "b v2\n", "tech/d.md": "d v1\n"})
        write(mem, **{"tech/b.md": "b v1\ntemuan project\n", "projects/mod.md": "profil\n",
                      "tech/js-libraries.md": "kandidat\n"})
        before = tree(root)
        rc, rep, _ = run(root, seed, "--dry-run")
        ok &= check("dry-run update: golongan benar, tak ada yang ditulis",
                    rc == 0 and rep["updated"] == ["tech/a.md"] and rep["local"] == ["tech/b.md"]
                    and rep["added"] == ["tech/d.md"] and tree(root) == before)
        rc, rep, _ = run(root, seed)
        ok &= check("bibit lama tak disentuh -> diperbarui; file baru -> disalin",
                    rc == 0 and (mem / "tech/a.md").read_text() == "a v2\n" and (mem / "tech/d.md").read_text() == "d v1\n")
        ok &= check("diubah di project -> dibiarkan dan dilaporkan",
                    rep["local"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v1\ntemuan project\n")
        ok &= check("file project di luar bibit tak disentuh",
                    (mem / "projects/mod.md").read_text() == "profil\n"
                    and (mem / "tech/js-libraries.md").read_text() == "kandidat\n" and rep["backup"] is None)

        rc, rep, _ = run(root, seed, "--replace")
        backup = Path(rep["backup"]) if rep.get("backup") else None
        ok &= check("--replace: versi project dicadangkan (ber-.gitignore) lalu ditimpa",
                    rc == 0 and rep["replaced"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v2\n"
                    and backup is not None and backup.parent == root / "_bmad"
                    and (backup / "tech/b.md").read_text() == "b v1\ntemuan project\n"
                    and (backup / ".gitignore").read_text() == "*\n")
        write(seed, **{"tech/b.md": "b v3\n"})
        rc, rep, _ = run(root, seed)
        ok &= check("sesudah --replace file itu kembali menerima bibit baru",
                    rc == 0 and rep["updated"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v3\n")
    return ok


def test_existing_kb_and_line_endings():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        write(seed, **{"tech/a.md": "a v1\nbaris\n", "tech/b.md": "b v1\n", "tech/c.md": "c v1\n"})
        mem = root / "_bmad" / "psm" / "memory"
        # Knowledge base buatan agen (tanpa catatan hash): a sama tapi CRLF, b berbeda, c belum ada.
        write(mem, **{"tech/a.md": "a v1\r\nbaris\r\n", "tech/b.md": "b riset agen\n"})
        rc, rep, _ = run(root, seed)
        ok &= check("tanpa catatan hash: file berbeda dianggap diubah di project, yang kurang disalin",
                    rc == 0 and rep["local"] == ["tech/b.md"] and rep["added"] == ["tech/c.md"]
                    and (mem / "tech/b.md").read_text() == "b riset agen\n")
        ok &= check("beda CRLF/LF saja bukan perubahan, dan file tak ditulis ulang",
                    rep["same"] == ["tech/a.md"] and (mem / "tech/a.md").read_bytes() == b"a v1\r\nbaris\r\n")
        write(seed, **{"tech/a.md": "a v2\n"})
        rc, rep, _ = run(root, seed)
        ok &= check("file yang sama dengan bibit ikut dicatat -> bibit berikutnya memperbaruinya",
                    rc == 0 and rep["updated"] == ["tech/a.md"] and (mem / "tech/a.md").read_text() == "a v2\n")
        (mem / mod.MANIFEST).write_text("{rusak", encoding="utf-8")
        write(seed, **{"tech/a.md": "a v3\n"})
        rc, rep, _ = run(root, seed)
        ok &= check("catatan hash rusak: file berbeda dibiarkan, bukan ditimpa",
                    rc == 0 and rep["local"] == ["tech/a.md", "tech/b.md"] and (mem / "tech/a.md").read_text() == "a v2\n")
    return ok


def test_safe_failures():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        root.mkdir()
        write(seed, **{"tech/a.md": "a\n", "tech/b.md": "b\n"})
        rc, _, err = run(Path(td) / "tak-ada", seed)
        ok &= check("project root bukan folder -> exit 2", rc == 2 and "bukan folder" in err)
        (Path(td) / "kosong").mkdir()
        rc, _, err = run(root, Path(td) / "kosong")
        ok &= check("bibit kosong -> exit 2, tak menulis", rc == 2 and "bibit" in err and not (root / "_bmad").exists())
        mem = root / "_bmad" / "psm" / "memory"
        (mem / "tech" / "b.md").mkdir(parents=True)
        before = tree(root)
        rc, _, err = run(root, seed)
        ok &= check("tujuan bukan file biasa -> exit 1, tak ada yang ditulis (a.md pun tidak)",
                    rc == 1 and "tak ada yang ditulis" in err and tree(root) == before
                    and not (mem / "tech/a.md").exists())
    return ok


def test_shipped_seed():
    ok = True
    seed = SCRIPTS / "kb-seed"
    files = mod.seed_files(seed)
    ok &= check("bibit yang dikirim: tech/ dan ecommerce/ saja, tanpa projects/",
                len(files) >= 12 and {rel.split("/")[0] for rel in files} == {"tech", "ecommerce"})
    text = "\n".join(p.read_text(encoding="utf-8") for p in files.values()).lower()
    ok &= check("bibit tak menyebut orang atau module satu project",
                not any(word in text for word in ("budi", "whatsappchat", "bankwire")))
    declared = set(tomllib.loads((SCRIPTS.parent / "bmod.toml").read_text(encoding="utf-8"))["bmod"]["scripts"])
    on_disk = {p.relative_to(SCRIPTS.parent).as_posix() for p in SCRIPTS.rglob("*")
               if p.is_file() and not {"tests", "__pycache__"} & set(p.relative_to(SCRIPTS).parts)}
    ok &= check("daftar scripts di bmod.toml = isi folder scripts/ (bibit baru tak lupa didaftarkan)",
                declared == on_disk)
    with tempfile.TemporaryDirectory() as td:
        rc, rep, _ = run(Path(td))
        ok &= check("tanpa --seed-dir: bibit di sebelah skrip yang dipakai",
                    rc == 0 and sorted(rep["added"]) == sorted(files))
    return ok


def main():
    results = [test_seed_and_update(), test_existing_kb_and_line_endings(), test_safe_failures(),
               test_shipped_seed()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
