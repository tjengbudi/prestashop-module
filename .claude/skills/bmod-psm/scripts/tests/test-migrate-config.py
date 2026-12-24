#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Unit test untuk migrate-config.py — jawaban psm 1.x pindah ke config BMad v7 tanpa hilang.

Jalankan: uv run scripts/tests/test-migrate-config.py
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
spec = importlib.util.spec_from_file_location("migrate_config", HERE.parent / "migrate-config.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

OLD = """\
# komentar atas
document_output_language: English
output_folder: '{project-root}/_bmad-output'
bmb:
  name: BMad Builder
psm:
  name: PrestaShop Module Builder
  version: 1.0.0
  psm_target_versions: 1.7.8,8.1,9.1
  psm_flashlight_tag_map: 1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx
  psm_e2e_enabled: false
  psm_e2e_slots: 3
  psm_multistore_default: Ya
  psm_kuno: x
tail:
  a: 1
"""
OLD_USER = "user_name: Budi\ncommunication_language: Indonesian, brief\npsm_language_guard_words: 'aa, bb'\n"
TEAM = """\
# komentar config
[core]
project_name = "x"

[modules.method]
repo_topology = "monorepo"
"""
CUSTOM = """\
# override tim
[modules.method]
x = "1"

# psm:managed:start (written by psm-setup; re-run psm-setup to refresh)
[modules.psm]
psm_e2e_slots = "99"

[agents.psm-agent-expert]
module = "psm"
# psm:managed:end

[agents.lain]
name = "n"
"""
HELP = "module,skill,display-name\nBMad Builder,bmad-x,X\npsm,psm-validate,V\npsm,psm-plan,P\n"


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def project(td, **files):
    root = Path(td)
    for rel, text in files.items():
        path = root / "_bmad" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def run(root, *extra):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(["--project-root", str(root), *extra])
    return rc, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def psm(root, rel="config.toml"):
    return tomllib.loads((root / "_bmad" / rel).read_text())["modules"]["psm"]


def test_full():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": OLD, "config.user.yaml": OLD_USER, "config.toml": TEAM,
                              "custom/config.toml": CUSTOM, "module-help.csv": HELP,
                              "psm/config.yaml": "communication_language: basi\n",
                              "psm/memory/tech/a.md": "KB\n"})
        before = tree(root)
        rc, rep, _ = run(root, "--dry-run")
        ok &= check("dry-run: melapor, tak menulis", rc == 0 and rep["moved"] and tree(root) == before)
        rc, rep, _ = run(root)
        team, user = psm(root), psm(root, "custom/config.user.toml")
        ok &= check("jawaban bukan default pindah sebagai string; bool, int, dan multistore dinormalkan; "
                    "setelan yang ditanyakan setup pindah walau sama dengan default",
                    rc == 0 and team == {
                        "document_output_language": "English", "psm_target_versions": "1.7.8,8.1,9.1",
                        "psm_flashlight_tag_map": "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx",
                        "psm_e2e_enabled": "false", "psm_e2e_slots": "3", "psm_multistore_default": "ya"})
        ok &= check("bahasa percakapan & kata penjaga ke config pribadi, bukan config tim",
                    user == {"communication_language": "Indonesian, brief", "psm_language_guard_words": "aa, bb"})
        ok &= check("file config pribadi baru hanya bisa dibaca pemiliknya",
                    (root / "_bmad/custom/config.user.toml").stat().st_mode & 0o077 == 0)
        ok &= check("isi lain config.toml utuh", (root / "_bmad/config.toml").read_text().startswith(TEAM))
        left = (root / "_bmad/config.yaml").read_text()
        ok &= check("config.yaml: hanya section psm yang hilang",
                    left == OLD[:OLD.index("psm:\n")] + OLD[OLD.index("tail:"):])
        custom = (root / "_bmad/custom/config.toml").read_text()
        ok &= check("custom/config.toml: blok psm basi dibuang, override lain utuh",
                    "psm" not in custom and tomllib.loads(custom)
                    == {"modules": {"method": {"x": "1"}}, "agents": {"lain": {"name": "n"}}})
        ok &= check("module-help.csv: hanya baris psm yang hilang",
                    (root / "_bmad/module-help.csv").read_text() == HELP[:HELP.index("psm,")])
        ok &= check("knowledge base tak tersentuh, config installer v6 dibuang",
                    (root / "_bmad/psm/memory/tech/a.md").read_text() == "KB\n"
                    and not (root / "_bmad/psm/config.yaml").exists())
        ok &= check("setelan tak dikenal dilaporkan", rep["unknown"] == ["psm_kuno"])
        backup = root / rep["backup"]
        ok &= check("semua file yang disentuh dicadangkan, dan cadangannya di luar git",
                    (backup / ".gitignore").read_text() == "*\n"
                    and all((backup / rel).read_bytes() == before[f"_bmad/{rel}"] for rel in
                            ("config.yaml", "config.toml", "custom/config.toml", "module-help.csv", "psm/config.yaml")))
        after = tree(root)
        rc, rep, _ = run(root)
        ok &= check("jalan ulang: tak ada yang berubah",
                    rc == 0 and rep["status"] == "nothing-to-migrate" and tree(root) == after)
    return ok


def test_precedence():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        # `bmad setup` sudah terlanjur jalan: slots masih default, browsers sudah diubah user.
        root = project(td, **{"config.yaml": "psm:\n  psm_e2e_slots: '3'\n  psm_e2e_browsers: chromium\n",
                              "config.toml": '[modules.psm]\npsm_e2e_slots = "6"\npsm_e2e_browsers = "webkit"\n\n'
                                             '[modules.zz]\na = "1"\n'})
        rc, rep, _ = run(root)
        ok &= check("default hasil setup diganti nilai lama; nilai v7 yang diubah user dipertahankan",
                    rc == 0 and psm(root) == {"psm_e2e_slots": "3", "psm_e2e_browsers": "webkit"}
                    and rep["kept"] == {"psm_e2e_browsers": {"current": "webkit", "old": "chromium"}})
        ok &= check("tabel modul sesudahnya utuh",
                    tomllib.loads((root / "_bmad/config.toml").read_text())["modules"]["zz"] == {"a": "1"})
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"psm/config.yaml": "communication_language: indonesian\npsm_e2e_slots: 2\n"})
        rc, rep, _ = run(root)
        ok &= check("config installer v6 saja -> tetap terbawa",
                    rc == 0 and psm(root)["psm_e2e_slots"] == "2"
                    and psm(root, "custom/config.user.toml")["communication_language"] == "indonesian")
    return ok


def test_line_endings():
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": OLD, "config.toml": TEAM})
        path = root / "_bmad" / "module-help.csv"
        path.write_bytes(HELP.replace("\n", "\r\n").encode())
        run(root)
        return check("file CRLF tetap CRLF, hanya baris psm yang hilang",
                     path.read_bytes() == HELP[:HELP.index("psm,")].replace("\n", "\r\n").encode()
                     and b"\r" not in (root / "_bmad/config.toml").read_bytes())


def test_safe_failures():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.toml": TEAM, "config.yaml": "bmb:\n  a: 1\n"})
        before = tree(root)
        rc, rep, _ = run(root)
        ok &= check("tanpa config psm -> tak menulis apa pun",
                    rc == 0 and rep["status"] == "nothing-to-migrate" and tree(root) == before)
    cases = (("config.toml rusak", {"config.toml": "[modules\n"}),
             ("config.yaml rusak", {"config.yaml": "psm: [\n"}),
             ("psm ditulis sebagai tabel inline", {"config.toml": '[modules]\npsm = { psm_e2e_slots = "6" }\n'}))
    for name, files in cases:
        with tempfile.TemporaryDirectory() as td:
            root = project(td, **{"config.yaml": OLD, "config.toml": TEAM, **files})
            before = tree(root)
            rc, _, err = run(root)
            ok &= check(f"{name} -> exit 1, tak ada yang ditulis", rc == 1 and err and tree(root) == before)
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": OLD, "config.toml": TEAM})
        (root / "_bmad" / "config.user.yaml").write_bytes(b"communication_language: \xff\xfe\n")
        before = tree(root)
        rc, _, err = run(root)
        ok &= check("file config lama bukan UTF-8 -> exit 1, tak ada yang ditulis",
                    rc == 1 and "tak terbaca" in err and tree(root) == before)
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": OLD, "config.toml": TEAM})
        before = tree(root)
        real = mod.shutil.copy2

        def broken(*_a, **_k):
            raise OSError("disk penuh")
        mod.shutil.copy2 = broken
        try:
            rc, rep, err = run(root)
        finally:
            mod.shutil.copy2 = real
        left = {k: v for k, v in tree(root).items() if "/.psm-config-backup-" not in k}
        ok &= check("penulisan gagal -> exit 1 dengan sebab, tanpa laporan sukses, file asal utuh",
                    rc == 1 and rep == {} and "disk penuh" in err and "jalankan ulang" in err and left == before)
    rc, _, _ = run("{project-root}")
    ok &= check("token {project-root} ditolak -> exit 2", rc == 2)
    return ok


def test_nothing_dropped_silently():
    """Key dan nilai yang tak terbawa selalu muncul di laporan: sumbernya dihapus sesudah migrasi."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{
            "config.yaml": "psm:\n  psm_kuno: x\n  psm_multistore_default: barangkali\n  psm_e2e_slots: 4\n",
            "psm/config.yaml": "user_name: Budi\npsm_v6_lama: y\npsm_e2e_browsers: chromium\n",
            "config.toml": TEAM})
        rc, rep, err = run(root)
        ok &= check("key tak dikenal dari section psm dan dari file installer v6 dilaporkan",
                    rc == 0 and rep["unknown"] == ["psm_kuno", "psm_v6_lama"])
        ok &= check("nilai multistore tak dikenal dilaporkan di invalid, tak dipindahkan sebagai default",
                    rep["invalid"] == {"psm_multistore_default": "barangkali"}
                    and "psm_multistore_default" not in rep["moved"]
                    and "psm_multistore_default" not in psm(root))
        ok &= check("setelan lain tetap pindah, sumber dibuang, cadangan memuat nilai aslinya",
                    psm(root) == {"psm_e2e_slots": "4", "psm_e2e_browsers": "chromium"}
                    and not (root / "_bmad/psm/config.yaml").exists()
                    and "barangkali" in (root / rep["backup"] / "config.yaml").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": OLD, "config.toml": TEAM})
        rc, rep, _ = run(root)
        ok &= check("nilai multistore yang dikenal: invalid kosong", rc == 0 and rep["invalid"] == {})
    with tempfile.TemporaryDirectory() as td:
        root = project(td, **{"config.yaml": "communication_language: Français, bref\npsm:\n  psm_e2e_slots: 2\n",
                              "config.toml": TEAM})
        out = io.StringIO()
        with redirect_stdout(out):
            rc = mod.main(["--project-root", str(root)])
        ok &= check("laporan JSON ASCII murni (aman di stdout ber-encoding sempit), nilainya utuh",
                    rc == 0 and out.getvalue().isascii()
                    and json.loads(out.getvalue())["moved"]["communication_language"] == "Français, bref"
                    and psm(root, "custom/config.user.toml")["communication_language"] == "Français, bref")
    return ok


def main():
    results = [test_full(), test_precedence(), test_line_endings(), test_safe_failures(),
               test_nothing_dropped_silently()]
    print("\nSEMUA TEST LOLOS" if all(results) else "\nADA TEST GAGAL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
