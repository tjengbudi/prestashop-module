#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Unit test untuk apply-runtime-files.py — naskah runtime + registrasi module.

Kontrak: (1) skrip runtime disalin ke _bmad/scripts/, salinan milik psm disegarkan,
file asing tak disentuh tanpa --force; (2) _bmad/custom/ + .gitignore dibuat; (3) blok
registrasi di _bmad/custom/config.toml anti-zombie (satu blok, diganti, nilai mirror
config.yaml, TOML valid); (4) .gitignore project hanya dilaporkan kecuali
--gitignore-update; (5) idempoten; --dry-run tak menulis; input salah -> exit 2.
Jalankan: uv run scripts/tests/test-apply-runtime-files.py
"""
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("arf", HERE.parent / "apply-runtime-files.py")
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    res = json.loads(out.getvalue()) if out.getvalue() else {}
    return rc, res, err.getvalue()


def project(td, target="1.7.8,8.1,9.1"):
    root = Path(td)
    (root / "_bmad").mkdir()
    (root / "_bmad" / "config.yaml").write_text(
        "document_output_language: English\n"
        "output_folder: '{project-root}/_bmad-output'\n"
        "psm:\n"
        "  version: 1.0.0\n"
        f"  psm_target_versions: {target}\n"
        "  psm_modules_dir: '{project-root}/modules'\n",
        encoding="utf-8")
    return root


def custom_toml(root):
    return (root / "_bmad" / "custom" / "config.toml").read_text(encoding="utf-8")


def memlog_callers_outside_psm():
    """File instruksi psm yang masih memanggil memlog.py di _bmad/scripts/ (hilang di BMad v7)."""
    skills = mod.SHARED_DIR.parents[2]
    return [f.relative_to(skills).as_posix() for f in sorted(skills.glob("psm-*/**/*.md"))
            if ".analysis" not in f.parts and f.name != ".memlog.md"
            and "_bmad/scripts/memlog.py" in f.read_text(encoding="utf-8")]


def main():
    ok = True
    print("\n[apply-runtime-files]")

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root)])
        scripts = {r["name"]: r["action"] for r in res["shared_scripts"]}
        ok &= check("skrip runtime disalin ke _bmad/scripts/",
                    rc == 0 and scripts == {"resolve_customization.py": "created"}
                    and (root / "_bmad" / "scripts" / "resolve_customization.py").is_file())
        ok &= check("memlog.py tak disalin (bmad setup v7 menghapusnya)",
                    not (root / "_bmad" / "scripts" / "memlog.py").exists())
        ok &= check("skill psm memanggil memlog.py bawaan psm, bukan _bmad/scripts/",
                    (mod.SHARED_DIR / "memlog.py").is_file() and memlog_callers_outside_psm() == [])
        ok &= check("_bmad/custom/ + .gitignore(*.user.toml) dibuat",
                    res["custom_layer"]["directory"] == "created"
                    and "*.user.toml" in (root / "_bmad" / "custom" / ".gitignore").read_text())
        text = custom_toml(root)
        data = tomllib.loads(text)
        ok &= check("registrasi TOML valid, [modules.psm] berisi nilai config.yaml",
                    data["modules"]["psm"]["psm_target_versions"] == "1.7.8,8.1,9.1"
                    and data["modules"]["psm"]["psm_modules_dir"] == "{project-root}/modules"
                    and data["modules"]["psm"]["setup"] == "psm-setup")
        ok &= check("agen terdaftar untuk roster/help BMAD",
                    data["agents"]["psm-agent-expert"]["module"] == "psm"
                    and data["agents"]["psm-agent-expert"]["name"] == "PrestaShop Module Expert")
        ok &= check("satu blok penanda, {project-root} utuh (token tak diganti path)",
                    text.count(mod.CUSTOM_BLOCK_START) == 1 and "{project-root}/modules" in text)
        ok &= check(".gitignore hanya dilaporkan, tak ditulis",
                    res["gitignore"]["state"] == "unprotected" and not (root / ".gitignore").exists())

        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("jalan ulang -> semuanya unchanged (idempoten)",
                    rc == 0
                    and {r["action"] for r in res["shared_scripts"]} == {"unchanged"}
                    and res["registration"]["action"] == "unchanged"
                    and res["custom_layer"]["directory"] == "exists")

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        scripts = root / "_bmad" / "scripts"
        scripts.mkdir(parents=True)
        script = scripts / "resolve_customization.py"
        script.write_text("# an old copy managed by psm-setup\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("salinan psm lama disegarkan",
                    [r["action"] for r in res["shared_scripts"]] == ["refreshed"]
                    and script.read_text() == (mod.SHARED_DIR / script.name).read_text())
        script.write_text("#!/usr/bin/env python3\n# BMAD original\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("file asing (tanpa penanda) tak ditimpa",
                    [r["action"] for r in res["shared_scripts"]] == ["skipped-foreign"]
                    and "BMAD original" in script.read_text())
        rc, res, _ = run(["--project-root", str(root), "--force"])
        ok &= check("--force menimpa file asing",
                    [r["action"] for r in res["shared_scripts"]] == ["refreshed"]
                    and mod.MANAGED_MARKER in script.read_text())

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        (root / "_bmad" / "custom").mkdir(parents=True)
        (root / "_bmad" / "custom" / "config.toml").write_text(
            "# Team overrides\n[core]\nproject_name = \"bankwire\"\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        text = custom_toml(root)
        ok &= check("isi config.toml milik user utuh, blok ditambahkan di akhir",
                    res["registration"]["action"] == "appended"
                    and text.startswith("# Team overrides\n[core]\nproject_name = \"bankwire\"")
                    and tomllib.loads(text)["core"]["project_name"] == "bankwire")
        (root / "_bmad" / "config.yaml").write_text(
            (root / "_bmad" / "config.yaml").read_text().replace("1.7.8,8.1,9.1", "8.1,9.1"),
            encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        text = custom_toml(root)
        data = tomllib.loads(text)
        ok &= check("nilai config berubah -> blok diganti, tak menumpuk",
                    text.count(mod.CUSTOM_BLOCK_START) == 1
                    and data["modules"]["psm"]["psm_target_versions"] == "8.1,9.1")
        (root / "_bmad" / "custom" / "config.toml").write_text(
            text + "\n[modules.psm]\nextra = \"hand written\"\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("table psm tulisan tangan di luar blok -> conflict, exit 1, file tak ditulis",
                    rc == 1 and res["registration"]["action"] == "conflict"
                    and res["registration"]["manual_entries"] == ["[modules.psm]"]
                    and custom_toml(root) == text + "\n[modules.psm]\nextra = \"hand written\"\n")
        stray = mod.CUSTOM_BLOCK_END + "\n[core]\nproject_name = \"x\"\n"
        (root / "_bmad" / "custom" / "config.toml").write_text(stray, encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("penanda end tanpa start -> error, file tak disentuh, exit 1",
                    rc == 1 and res["registration"]["action"] == "error"
                    and (root / "_bmad" / "custom" / "config.toml").read_text() == stray)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root), "--only", "gitignore"])
        ok &= check("--only gitignore -> skrip/registrasi tak dibuat",
                    res["gitignore"]["state"] == "unprotected"
                    and "shared_scripts" not in res and "registration" not in res
                    and not (root / "_bmad" / "scripts").exists())
        rc, res, _ = run(["--project-root", str(root), "--only", "gitignore", "--gitignore-update"])
        first = (root / ".gitignore").read_text()
        ok &= check("--gitignore-update menambah baris penjaga",
                    res["gitignore"]["state"] == "added"
                    and mod.GITIGNORE_LINE in first)
        rc, res, _ = run(["--project-root", str(root), "--only", "gitignore", "--gitignore-update"])
        ok &= check("sudah terlindungi -> protected, tak diduplikasi",
                    res["gitignore"]["state"] == "protected"
                    and (root / ".gitignore").read_text().count(mod.GITIGNORE_LINE) == 1)

    # --- perbaikan hasil review: TOML tetap valid, deteksi table psm, gitignore lewat git ---
    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        run(["--project-root", str(root), "--only", "custom"])
        cfg = root / "_bmad" / "custom" / "config.toml"
        for text, label in (('[agents."psm-agent-expert"]\nx = 1\n', "agent ber-kutip"),
                            ("[modules.psm.extra]\nx = 1\n", "sub-table psm")):
            cfg.write_text(text, encoding="utf-8")
            rc, res, _ = run(["--project-root", str(root), "--only", "register"])
            ok &= check(f"table psm tulisan tangan ({label}) -> conflict, file tak ditulis",
                        rc == 1 and res["registration"]["action"] == "conflict" and cfg.read_text() == text)
        dotted = "[modules]\npsm.extra = 1\n"
        cfg.write_text(dotted, encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root), "--only", "register"])
        ok &= check("bentuk lain yang akan membuat TOML rusak -> error, exit 1, file tak ditulis",
                    rc == 1 and res["registration"]["action"] == "error" and "invalid TOML" in res["registration"]["error"]
                    and cfg.read_text() == dotted)
        cfg.write_text("[modules.psmx]\nx = 1\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root), "--only", "register"])
        ok &= check("[modules.psmx] bukan konflik", rc == 0 and res["registration"]["action"] in ("appended", "created", "updated"))

    for lines, where, want, label in (
        ("_bmad/config.user.yaml\n", "_bmad/.gitignore", False, "pola root di _bmad/.gitignore tak melindungi"),
        ("/_bmad/config.user.yaml\n", ".gitignore", True, "bentuk berjangkar /_bmad/... melindungi"),
        ("_bmad/\n", ".gitignore", True, "seluruh _bmad/ diabaikan -> melindungi"),
        ("_bmad/config.user.yaml\n!_bmad/config.user.yaml\n", ".gitignore", False, "dinegasikan -> tak melindungi"),
    ):
        for use_git in ((False, True) if shutil.which("git") else (False,)):
            with tempfile.TemporaryDirectory() as td:
                root = project(td)
                if use_git:
                    subprocess.run(["git", "init", "-q", str(root)], check=True)
                (root / where).parent.mkdir(parents=True, exist_ok=True)
                (root / where).write_text(lines, encoding="utf-8")
                protected, how = mod.gitignore_state(root)
                ok &= check(f"gitignore ({'git' if use_git else 'tanpa git'}): {label}",
                            protected is want and (how == "git") is use_git)

    if shutil.which("git"):
        with tempfile.TemporaryDirectory() as td:
            root = project(td)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "_bmad" / "config.user.yaml").write_text("user_name: x\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "_bmad/config.user.yaml"], check=True)
            ok &= check("gitignore: file sudah di-track git -> tracked, bukan protected",
                        mod.gitignore_state(root) == (False, "tracked"))
            rc, res, _ = run(["--project-root", str(root), "--only", "gitignore", "--gitignore-update"])
            ok &= check("--gitignore-update pada file ter-track -> baris ditambah + petunjuk git rm --cached",
                        res["gitignore"]["state"] == "added" and res["gitignore"].get("tracked") is True
                        and "git rm --cached _bmad/config.user.yaml" in res["gitignore"]["hint"]
                        and "{" not in res["gitignore"]["hint"])
            rc, res, _ = run(["--project-root", str(root), "--only", "gitignore", "--gitignore-update"])
            ok &= check("ulang: pola sudah ada tapi masih ter-track -> tracked, baris tak diduplikasi",
                        res["gitignore"]["state"] == "tracked"
                        and (root / ".gitignore").read_text().count(mod.GITIGNORE_LINE) == 1)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root), "--dry-run"])
        ok &= check("--dry-run -> tak menulis apa pun",
                    rc == 0 and res["shared_scripts"][0]["action"] == "created"
                    and not (root / "_bmad" / "scripts").exists()
                    and not (root / "_bmad" / "custom").exists())
        rc, _, err = run(["--project-root", "{project-root}"])
        ok &= check("token {project-root} ditolak -> exit 2", rc == 2 and "real path" in err)
        rc, _, err = run(["--project-root", str(Path(td) / "nope")])
        ok &= check("tanpa _bmad/ -> exit 2", rc == 2 and "_bmad" in err)
        rc, _, err = run(["--project-root", str(root), "--only", "scripts,bogus"])
        ok &= check("--only tak dikenal -> exit 2", rc == 2 and "bogus" in err)

    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
