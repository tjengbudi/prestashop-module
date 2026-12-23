#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Unit test untuk setup-status.py — lapor kondisi, nol tulisan.

Kontrak: (1) proyek kosong -> not-installed, exit 0; (2) config + skill ada tapi runtime
belum -> tiap bagian dilaporkan, tak ada yang ditulis; (3) sesudah apply-runtime-files +
write-agent-rules -> bersih (kosa kata dependensi boleh tersisa); (4) salinan skrip basi,
registrasi basi, versi config lama, bahasa rules lama, duplikat skill antar folder, salinan
di skills/, .gitignore bocor -> terdeteksi; (5) token {project-root} -> exit 2.
Jalankan: uv run scripts/tests/test-setup-status.py
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("st", HERE.parent / "setup-status.py")
assert SPEC and SPEC.loader
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

SPEC_ARF = importlib.util.spec_from_file_location("arf", HERE.parent / "apply-runtime-files.py")
assert SPEC_ARF and SPEC_ARF.loader
arf = importlib.util.module_from_spec(SPEC_ARF)
SPEC_ARF.loader.exec_module(arf)

SPEC_WAR = importlib.util.spec_from_file_location("war", HERE.parent / "write-agent-rules.py")
assert SPEC_WAR and SPEC_WAR.loader
war = importlib.util.module_from_spec(SPEC_WAR)
SPEC_WAR.loader.exec_module(war)

ROSTER = mod.roster_from_help_csv(mod.SKILL_ROOT / "assets" / "module-help.csv", "psm")
CONFIG = (
    "document_output_language: English\n"
    "output_folder: '{project-root}/_bmad-output'\n"
    "psm:\n"
    "  name: PrestaShop Module Builder\n"
    "  version: 1.0.0\n"
    "  psm_target_versions: 1.7.8,8.1,9.1\n"
    "  psm_flashlight_tag_map: 1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx\n"
    "  psm_multistore_default: tidak\n"
    "  psm_modules_dir: '{project-root}/modules'\n"
    "  psm_reports_dir: '{project-root}/_bmad-output/psm-validate'\n"
)


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, (json.loads(out.getvalue()) if out.getvalue() else {}), err.getvalue()


def project(td, comm="standard Indonesian, no javanese"):
    root = Path(td)
    (root / "_bmad").mkdir()
    (root / "_bmad" / "config.yaml").write_text(CONFIG, encoding="utf-8")
    (root / "_bmad" / "config.user.yaml").write_text(
        f"user_name: Budi\ncommunication_language: {comm}\n", encoding="utf-8")
    for name in ROSTER:
        d = root / ".claude" / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    return root


class all_tools:
    """Pretend uv/docker are on PATH, so a clean project reads clean on any machine."""
    def __enter__(self):
        self.real = mod.shutil.which
        mod.shutil.which = lambda name, *a, **k: self.real(name, *a, **k) or f"/usr/bin/{name}"
    def __exit__(self, *exc):
        mod.shutil.which = self.real


def snapshot(root):
    return {
        str(p.relative_to(root)): p.stat().st_mtime_ns
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def main():
    ok = True
    print("\n[setup-status]")

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "kosong"
        root.mkdir()
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("proyek kosong -> not-installed, exit 0",
                    rc == 0 and res["status"] == "not-installed" and res["current"] is False)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        before = snapshot(root)
        rc, res, _ = run(["--project-root", str(root)])
        checks = res["checks"]
        ok &= check("statuscheck tak menulis apa pun", snapshot(root) == before)
        ok &= check("config terbaca ok", checks["config"]["state"] == "ok"
                    and checks["config"]["version_state"] == "current")
        ok &= check("skill roster lengkap -> skills ok",
                    checks["skills"]["state"] == "ok" and checks["skills"]["missing"] == [])
        ok &= check("runtime belum ada -> dilaporkan",
                    checks["shared_scripts"]["state"] == "attention"
                    and checks["custom_layer"]["state"] == "missing"
                    and checks["registration"]["state"] == "missing"
                    and checks["agent_rules"]["state"] == "attention"
                    and checks["gitignore"]["state"] == "unprotected")
        ok &= check("tiap temuan punya kalimat + aksi perbaikan",
                    rc == 1 and any("apply-runtime-files.py" in p for p in res["problems"])
                    and any("write-agent-rules.py" in p for p in res["problems"])
                    and any("gitignore" in p for p in res["problems"])
                    and any("apply-runtime-files.py" in a for a in res["actions"]))

        (root / "skills").mkdir()
        (root / "skills" / "psm-setup").mkdir()
        (root / "skills" / "psm-setup" / "SKILL.md").write_text("x", encoding="utf-8")
        (root / "_bmad" / "psm").mkdir()
        (root / "_bmad" / "psm" / "pkg").mkdir()
        (root / "_bmad" / "psm" / "pkg" / "SKILL.md").write_text("x", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        checks = res["checks"]
        ok &= check("salinan basi di skills/ terdeteksi", "skills/psm-setup" in checks["skills"]["stale_copies"])
        ok &= check("paket lama di _bmad/ terdeteksi",
                    checks["legacy_dirs"]["leftover"] == ["psm"]
                    and any("cleanup-legacy.py" in p for p in res["problems"]))

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        rc, res, _ = run(["--project-root", str(root)])
        problems = [p for p in res["problems"] if "not on PATH" not in p]
        ok &= check("temuan awal ada", bool(problems))
        with redirect_stdout(io.StringIO()):
            arf.main(["--project-root", str(root), "--gitignore-update"])
            war.main(["--project-root", str(root)])
        with all_tools():
            rc, res, _ = run(["--project-root", str(root)])
        checks = res["checks"]
        left = res["problems"]
        ok &= check("setelah apply-runtime-files + write-agent-rules -> bersih",
                    left == [] and res["status"] == "ok" and res["current"] is True)
        ok &= check("registrasi + rules + gitignore + runtime terbaca ok",
                    checks["registration"]["state"] == "ok" and checks["registration"]["durable"]
                    and checks["agent_rules"]["state"] == "ok"
                    and checks["gitignore"]["state"] == "protected"
                    and checks["custom_layer"]["state"] == "ok"
                    and checks["shared_scripts"]["state"] == "ok")

        (root / "_bmad" / "scripts" / "resolve_customization.py").write_text(
            "# copy managed by psm-setup, older\n", encoding="utf-8")
        (root / "_bmad" / "config.yaml").write_text(
            CONFIG.replace("1.7.8,8.1,9.1", "8.1,9.1").replace("  version: 1.0.0", "  version: 0.9.0"),
            encoding="utf-8")
        (root / "_bmad" / "config.user.yaml").write_text(
            "communication_language: Simple English, no idioms\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        checks = res["checks"]
        ok &= check("salinan skrip basi -> outdated",
                    any(r["state"] == "outdated" for r in checks["shared_scripts"]["scripts"])
                    and any("older psm copy" in p for p in res["problems"]))
        ok &= check("registrasi tak cocok config -> stale_keys",
                    checks["registration"]["state"] == "stale"
                    and "psm_target_versions" in checks["registration"]["stale_keys"])
        ok &= check("versi config lama -> version_state outdated",
                    checks["config"]["version_state"] == "outdated")
        ok &= check("bahasa rules tertinggal config -> tiap file stale",
                    checks["agent_rules"]["state"] == "attention"
                    and {f["state"] for f in checks["agent_rules"]["files"]} == {"stale"}
                    and any("agent-rules block" in p for p in res["problems"]))
        ok &= check("current False saat ada temuan", res["current"] is False and rc == 1)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        global_dir = Path(td) / "global"
        (global_dir / "psm-validate").mkdir(parents=True)
        (global_dir / "psm-validate" / "SKILL.md").write_text("x", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root), "--root", str(root / ".claude" / "skills"),
                          "--root", str(global_dir)])
        dups = res["checks"]["skills"]["duplicates"]
        ok &= check("skill ganda proyek vs global terdeteksi",
                    any(d["skill"] == "psm-validate" and len(d["paths"]) == 2 for d in dups)
                    and any("skills folders" in p for p in res["problems"]))

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        (root / ".gitignore").write_text("node_modules\n_bmad/config.user.yaml\n", encoding="utf-8")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check(".gitignore melindungi config.user.yaml -> protected",
                    res["checks"]["gitignore"]["state"] == "protected"
                    and not any("gitignore" in p for p in res["problems"]))

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        (root / ".claude" / "skills" / "psm-plan").rename(root / ".claude" / "skills" / "psm-x")
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("skill yang hilang dari folder aktif dilaporkan",
                    "psm-plan" in res["checks"]["skills"]["missing"]
                    and any("skills not installed" in p for p in res["problems"]))
        rc, _, err = run(["--project-root", "{project-root}"])
        ok &= check("token {project-root} ditolak -> exit 2", rc == 2 and "real path" in err)

    # --- perbaikan hasil review ---
    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        skills = root / ".claude" / "skills"
        link = root / ".agents" / "skills"
        link.parent.mkdir(parents=True)
        link.symlink_to(skills, target_is_directory=True)
        rc, res, _ = run(["--project-root", str(root), "--root", str(skills), "--root", str(link),
                          "--root", str(skills)])
        ok &= check("folder skill lewat symlink / --root ganda -> bukan duplikat",
                    res["checks"]["skills"]["duplicates"] == [])
        rc, res, _ = run(["--project-root", str(root)])
        ok &= check("default roots: .agents/skills symlink ke .claude/skills -> bukan duplikat",
                    res["checks"]["skills"]["duplicates"] == [])

    rc, _, err = run(["--project-root", "/nonexistent/psm-status-xyz"])
    ok &= check("--project-root yang tak ada -> exit 2 (bukan not-installed)", rc == 2 and "not a directory" in err)

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        real = mod.shutil.which
        mod.shutil.which = lambda name, *a, **k: None if name == "docker" else f"/usr/bin/{name}"
        try:
            rc, res, _ = run(["--project-root", str(root)])
        finally:
            mod.shutil.which = real
        dep = res["checks"].get("dependencies") or {}
        ok &= check("uv/docker benar-benar diperiksa: docker hilang dilaporkan",
                    dep.get("state") == "attention" and [m["name"] for m in dep["missing"]] == ["docker"]
                    and any("docker not on PATH" in p for p in res["problems"]))

    with tempfile.TemporaryDirectory() as td:
        root = project(td)
        user = root / "_bmad" / "config.user.yaml"
        base_user = user.read_text()
        with redirect_stdout(io.StringIO()):
            war.main(["--project-root", str(root)])
        guard = lambda: run(["--project-root", str(root)])[1]["checks"]["language_guard"]["state"]
        ok &= check("penjaga bahasa: tanpa daftar kata -> off", guard() == "off")
        user.write_text(base_user + "psm_language_guard_words: 'aa, bb'\n")
        ok &= check("penjaga bahasa: kata diisi, file belum ditulis -> missing", guard() == "missing")
        with redirect_stdout(io.StringIO()):
            war.main(["--project-root", str(root)])
        ok &= check("penjaga bahasa: sesudah write-agent-rules -> ok", guard() == "ok")
        user.write_text(base_user + "psm_language_guard_words: 'aa, cc'\n")
        ok &= check("penjaga bahasa: daftar kata berubah -> stale", guard() == "stale")
        user.write_text(base_user)
        ok &= check("penjaga bahasa: daftar dikosongkan, file tertinggal -> stale", guard() == "stale")

    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
