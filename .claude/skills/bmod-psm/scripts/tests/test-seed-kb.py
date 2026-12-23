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
import os
import shutil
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
        (root / "_bmad").mkdir(parents=True)
        write(seed, **{"tech/a.md": "a v1\n", "tech/b.md": "b v1\n", "ecommerce/c.md": "c v1\n"})
        mem = root / "_bmad" / "psm" / "memory"

        rc, rep, _ = run(root, seed, "--dry-run")
        ok &= check("dry-run project kosong: 3 akan disalin, tak ada yang ditulis",
                    rc == 0 and len(rep["added"]) == 3 and rep["dry_run"] and not (root / "_bmad" / "psm").exists())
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
        # Pengetahuan khusus project: file baru di samping bibit, folder topik sendiri, dan indeksnya.
        own = {"tech/js-libraries.md": "kandidat\n", "tech/wordpress-rest-api.md": "wp\n",
               "wordpress/auth.md": "kunci aplikasi\n",
               "project-index.md": "- tech/wordpress-rest-api.md \u2014 REST API WordPress\n"}
        write(mem, **{"tech/b.md": "b v1\ntemuan project\n", "projects/mod.md": "profil\n", **own})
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
        def own_intact(report):
            listed = {rel for key in (*mod.BUCKETS, "orphaned") for rel in report[key]}
            return all((mem / rel).read_text(encoding="utf-8") == text for rel, text in own.items()) \
                and not listed & set(own)

        ok &= check("file project di luar bibit tak disentuh dan tak dilaporkan",
                    (mem / "projects/mod.md").read_text() == "profil\n" and own_intact(rep) and rep["backup"] is None)

        rc, rep, _ = run(root, seed, "--replace", "--dry-run")
        ok &= check("--replace --dry-run: lapor, tanpa cadangan, tak ada yang ditulis",
                    rc == 0 and rep["replaced"] == ["tech/b.md"] and rep["backup"] is None
                    and (mem / "tech/b.md").read_text() == "b v1\ntemuan project\n")
        rc, rep, _ = run(root, seed, "--replace")
        backup = Path(rep["backup"]) if rep.get("backup") else None
        ok &= check("--replace: versi project dicadangkan (ber-.gitignore) lalu ditimpa",
                    rc == 0 and rep["replaced"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v2\n"
                    and backup is not None and backup.parent == root / "_bmad"
                    and (backup / "tech/b.md").read_text() == "b v1\ntemuan project\n"
                    and (backup / ".gitignore").read_text() == "*\n")
        ok &= check("--replace: pengetahuan khusus project tetap utuh, tak ikut dicadangkan",
                    own_intact(rep) and not any((backup / rel).exists() for rel in own))
        write(seed, **{"tech/b.md": "b v3\n"})
        rc, rep, _ = run(root, seed)
        ok &= check("sesudah --replace file itu kembali menerima bibit baru",
                    rc == 0 and rep["updated"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v3\n")
        ok &= check("tak ada file sementara yang tertinggal", not [p for p in root.rglob("*.tmp-*")])
    return ok


def test_only_moves_forward():
    """Bibit yang lebih lama dari yang sudah diterima project tak menimpa apa pun."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, old, new = Path(td) / "proj", Path(td) / "seed-v1", Path(td) / "seed-v2"
        (root / "_bmad").mkdir(parents=True)
        write(old, **{"tech/a.md": "a v1\n", "tech/b.md": "b v1\n"})
        write(new, **{"tech/a.md": "a v2\n", "tech/b.md": "b v2\n", "tech/c.md": "c v2\n"})
        mem = root / "_bmad" / "psm" / "memory"
        run(root, old)
        write(mem, **{"tech/b.md": "b v1\ntemuan project\n"})
        rc, rep, _ = run(root, new)
        ok &= check("bibit v2 diterima: a diperbarui, b (diedit) dibiarkan",
                    rc == 0 and rep["updated"] == ["tech/a.md"] and rep["local"] == ["tech/b.md"])
        before = tree(root)
        rc, rep, _ = run(root, old)
        ok &= check("bibit basi (v1) sesudah v2: file tak disentuh dilaporkan stale, tak diturunkan",
                    rc == 0 and rep["stale"] == ["tech/a.md"] and rep["updated"] == []
                    and rep["status"] == "up-to-date" and tree(root) == before)
        rc, rep, _ = run(root, old, "--replace")
        ok &= check("bibit basi + --replace: editan project tak ditimpa bibit lama",
                    rc == 0 and rep["replaced"] == [] and sorted(rep["stale"]) == ["tech/a.md", "tech/b.md"]
                    and rep["backup"] is None and tree(root) == before)
        rc, rep, _ = run(root, new, "--replace")
        ok &= check("bibit terbaru + --replace tetap jalan",
                    rc == 0 and rep["replaced"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v2\n")
        # Catatan hash dipertahankan untuk file local: versi bibit lama yang dikembalikan user = tak disentuh.
        write(mem, **{"tech/a.md": "a v2\nedit\n"})
        run(root, new)
        write(mem, **{"tech/a.md": "a v2\n"})
        write(new, **{"tech/a.md": "a v3\n"})
        rc, rep, _ = run(root, new)
        ok &= check("file local yang kembali sama dengan bibit terakhir kembali diperbarui",
                    rc == 0 and rep["updated"] == ["tech/a.md"] and (mem / "tech/a.md").read_text() == "a v3\n")
        # Bibit membuang c.md: salinan yang tak disentuh dilaporkan, tak dihapus.
        (new / "tech/c.md").unlink()
        rc, rep, _ = run(root, new)
        ok &= check("file yang tak lagi dikirim bibit dilaporkan orphaned, tak dihapus",
                    rc == 0 and rep["orphaned"] == ["tech/c.md"] and (mem / "tech/c.md").is_file())
        (mem / "tech/b.md").unlink()
        rc, rep, _ = run(root, new)
        ok &= check("file bibit yang dihapus di project disalin lagi",
                    rc == 0 and rep["added"] == ["tech/b.md"] and (mem / "tech/b.md").read_text() == "b v2\n")
    return ok


def test_replace_only():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        (root / "_bmad").mkdir(parents=True)
        write(seed, **{"tech/a.md": "a\n", "tech/b.md": "b\n"})
        mem = root / "_bmad" / "psm" / "memory"
        write(mem, **{"tech/a.md": "a project\n", "tech/b.md": "b project\n"})
        before = tree(root)
        rc, _, err = run(root, seed, "--only", "tech/a.md")
        ok &= check("--only tanpa --replace -> exit 2, tak menulis", rc == 2 and "--replace" in err and tree(root) == before)
        rc, _, err = run(root, seed, "--replace", "--only", "tech/tak-ada.md")
        ok &= check("--only bukan file bibit -> exit 2, tak menulis",
                    rc == 2 and "tech/tak-ada.md" in err and tree(root) == before)
        rc, rep, _ = run(root, seed, "--replace", "--only", "tech/a.md")
        ok &= check("--replace --only: hanya file itu yang ditimpa, yang lain tetap local",
                    rc == 0 and rep["replaced"] == ["tech/a.md"] and rep["local"] == ["tech/b.md"]
                    and (mem / "tech/a.md").read_text() == "a\n" and (mem / "tech/b.md").read_text() == "b project\n"
                    and sorted(p.name for p in Path(rep["backup"]).rglob("*.md")) == ["a.md"])
    return ok


def test_existing_kb_and_line_endings():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        write(seed, **{"tech/a.md": "a v1\nbaris\n", "tech/b.md": "b v1\n", "tech/c.md": "c v1\n"})
        mem = root / "_bmad" / "psm" / "memory"
        # Knowledge base buatan agen (tanpa catatan hash): a sama tapi CRLF, b berbeda, c belum ada.
        write(mem, **{"tech/a.md": "a v1\r\nbaris\r\n", "tech/b.md": "b riset agen\n"})
        (mem / mod.MANIFEST).write_text('{"files": {"tech/zz.md": "abc"}}', encoding="utf-8")  # format pertama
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
        good = (mem / mod.MANIFEST).read_text()
        write(seed, **{"tech/a.md": "a v3\n"})
        for broken in ("{rusak", '{"files": {"tech/a.md": 7}}', "[]"):
            (mem / mod.MANIFEST).write_text(broken, encoding="utf-8")
            before = tree(root)
            rc, rep, err = run(root, seed)
            ok &= check(f"catatan hash rusak ({broken[:12]}) -> exit 1, sebabnya disebut, tak ada yang ditulis",
                        rc == 1 and mod.MANIFEST in err and rep == {} and tree(root) == before)
        (mem / mod.MANIFEST).write_text(good, encoding="utf-8")
        rc, rep, _ = run(root, seed)
        ok &= check("catatan hash pulih -> file tak disentuh kembali diperbarui, bukan dianggap editan",
                    rc == 0 and rep["updated"] == ["tech/a.md"] and rep["local"] == ["tech/b.md"])
    return ok


def test_safe_failures():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root, seed = Path(td) / "proj", Path(td) / "seed"
        root.mkdir()
        write(seed, **{"tech/a.md": "a\n", "tech/b.md": "b\n", "tech/c.md": "c\n"})
        rc, _, err = run(Path(td) / "tak-ada", seed)
        ok &= check("project root tak ada -> exit 2", rc == 2 and "_bmad/" in err)
        rc, _, err = run(root, seed)
        ok &= check("root tanpa _bmad/ -> exit 2, _bmad/ tak dibuat", rc == 2 and "_bmad/" in err and not any(root.iterdir()))
        (root / "_bmad").mkdir()
        (Path(td) / "kosong").mkdir()
        rc, _, err = run(root, Path(td) / "kosong")
        ok &= check("bibit kosong -> exit 2, tak menulis", rc == 2 and "bibit" in err and not any((root / "_bmad").iterdir()))
        mem = root / "_bmad" / "psm" / "memory"
        (mem / "tech" / "b.md").mkdir(parents=True)
        before = tree(root)
        rc, _, err = run(root, seed)
        ok &= check("tujuan bukan file biasa -> exit 1, tak ada yang ditulis (a.md pun tidak)",
                    rc == 1 and "tak ada yang ditulis" in err and tree(root) == before
                    and not (mem / "tech/a.md").exists())
        (mem / "tech" / "b.md").rmdir()
        outside = Path(td) / "luar.md"
        outside.write_text("milik orang lain\n")
        (mem / "tech" / "b.md").symlink_to(outside)
        rc, _, err = run(root, seed, "--replace")
        ok &= check("tujuan symlink -> exit 1, sasaran symlink tak disentuh",
                    rc == 1 and "bukan file biasa" in err and outside.read_text() == "milik orang lain\n"
                    and not (mem / "tech/a.md").exists())
        (mem / "tech" / "b.md").unlink()
        shutil.rmtree(mem)
        (Path(td) / "lain").mkdir()
        mem.parent.mkdir(parents=True, exist_ok=True)
        mem.symlink_to(Path(td) / "lain")
        rc, _, err = run(root, seed)
        ok &= check("memory/ symlink -> exit 1, tak ada yang ditulis ke sasarannya",
                    rc == 1 and "bukan folder biasa" in err and not any((Path(td) / "lain").iterdir()))
        mem.unlink()
        (Path(td) / "tech-luar").mkdir()
        (mem).mkdir()
        (mem / "tech").symlink_to(Path(td) / "tech-luar")
        rc, _, err = run(root, seed)
        ok &= check("subfolder symlink -> exit 1, tak ada yang ditulis ke sasarannya",
                    rc == 1 and "bukan folder biasa" in err and not any((Path(td) / "tech-luar").iterdir()))
        (mem / "tech").unlink()

        # Penulisan terhenti di file kedua: yang sudah tertulis utuh, tak ada file terpotong, rerun melanjutkan.
        real_replace, calls = os.replace, []

        def failing(src, dst):
            calls.append(Path(dst).name)
            if Path(dst).name == "b.md":
                raise OSError("disk penuh (tiruan)")
            return real_replace(src, dst)

        mod.os.replace = failing
        try:
            rc, rep, err = run(root, seed)
        finally:
            mod.os.replace = real_replace
        ok &= check("penulisan gagal di tengah -> exit 1 dan disebut, bukan exit 0",
                    rc == 1 and "gagal ditulis" in err and rep == {} and "b.md" in calls)
        ok &= check("yang sudah tertulis utuh; file gagal tak terpotong dan tak ada file sementara",
                    (mem / "tech/a.md").read_text() == "a\n" and not (mem / "tech/b.md").exists()
                    and not [p for p in root.rglob("*.tmp-*")])
        rc, rep, _ = run(root, seed)
        ok &= check("jalan ulang melanjutkan: sisanya disalin, tak ada yang dianggap editan project",
                    rc == 0 and sorted(rep["added"]) == ["tech/b.md", "tech/c.md"] and rep["same"] == ["tech/a.md"]
                    and rep["local"] == [])
    return ok


def test_shipped_seed():
    ok = True
    seed = SCRIPTS / "kb-seed"
    files = mod.seed_files(seed)
    ok &= check("bibit yang dikirim: tech/ dan ecommerce/ saja, tanpa projects/",
                len(files) >= 12 and {rel.split("/")[0] for rel in files} == {"tech", "ecommerce"})
    text = "\n".join(p.read_text(encoding="utf-8") for p in files.values()).lower()
    # `PS_OS_BANKWIRE` adalah kunci konfigurasi core (status "menunggu transfer bank"), bukan nama module.
    named = text.replace("ps_os_bankwire", "")
    ok &= check("bibit tak menyebut orang atau module satu project",
                not any(word in named for word in ("budi", "whatsappchat", "bankwire")))
    ok &= check("bibit tak memuat keadaan satu mesin atau path ke folder skill",
                not any(word in text for word in ("status lokal", "local status", "images present locally",
                                                  ".claude/skills", "terpasang ✓")))
    declared = set(tomllib.loads((SCRIPTS.parent / "bmod.toml").read_text(encoding="utf-8"))["bmod"]["scripts"])
    on_disk = {p.relative_to(SCRIPTS.parent).as_posix() for p in SCRIPTS.rglob("*")
               if p.is_file() and not {"tests", "__pycache__"} & set(p.relative_to(SCRIPTS).parts)}
    ok &= check("daftar scripts di bmod.toml = isi folder scripts/ (bibit baru tak lupa didaftarkan)",
                declared == on_disk)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "_bmad").mkdir()
        rc, rep, _ = run(Path(td))
        ok &= check("tanpa --seed-dir: bibit di sebelah skrip yang dipakai",
                    rc == 0 and sorted(rep["added"]) == sorted(files))
    return ok


def main():
    results = [test_seed_and_update(), test_only_moves_forward(), test_replace_only(),
               test_existing_kb_and_line_endings(), test_safe_failures(), test_shipped_seed()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
