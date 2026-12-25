#!/usr/bin/env python3
"""Unit test untuk install-psm.py — install yang tak diam-diam membuang editan lokal.

Kontrak: (1) project baru -> semua file dipasang + manifest; (2) versi lama tak disentuh ->
diperbarui tanpa cadangan; (3) file diubah di project -> dicadangkan + patch, lalu ditimpa;
(4) tanpa manifest, file berbeda dianggap mungkin-editan -> dicadangkan; (5) file sisa
dilaporkan, --prune mencadangkan lalu menghapus; (6) --dry-run tak menulis; (7) input salah -> 2;
(8) repo checkout git: versi lama dari riwayat = diperbarui tanpa cadangan, editan sungguhan tetap
dicadangkan; `.analysis/` tak dipasang; sisa yang terbukti milik psm dihapus tanpa --prune;
(9) BMad diperiksa dulu: tak ada -> dipasang (npx tiruan), v6 -> ditolak kecuali --upgrade-bmad; (10) dari psm 1.x: psm-setup dibuang seutuhnya
(editan & memlog dicadangkan), config lama pindah, aturan agen disegarkan; (11) setup BMad untuk psm dijalankan installer bila tak ada pertanyaan tersisa;
(12) knowledge base diisi dari bibit module sesudah setup: baru disalin, bibit lama diperbarui, editan
project dibiarkan; tanpa `_bmad/` (pasang pertama) ditunda dan `_bmad/` tak dibuat, lalu terisi lewat resolver sesudah setup; bibit basi tak menurunkan.
(13) reviewer agents: installed with their rule block, an edited agent file is kept, --agents-only touches nothing else.
Jalankan: python3 tests/test-install-psm.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "install-psm.py"
RECORD = REPO / ".claude" / "skills" / "bmod-psm"
# Setelan project yang ditanyakan `bmad setup` sesudah dua bahasa, berurutan, dengan default-nya.
ASKED_SETTINGS = {
    "psm_target_versions": "1.7.8,8.1,9.1",
    "psm_modules_dir": "{project-root}/modules",
    "psm_multistore_default": "tidak",
    "psm_e2e_enabled": "true",
    "psm_e2e_browsers": "chromium,firefox",
    "psm_reports_dir": "{project-root}/_bmad-output/psm-validate",
}


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}: {name}")
    return bool(cond)


def fake_repo(root):
    repo = root / "repo"
    sk = repo / ".claude" / "skills" / "psm-x" / "scripts"
    sk.mkdir(parents=True)
    (sk / "run.py").write_text("print('v1')\n")
    (repo / ".claude" / "skills" / "psm-x" / "SKILL.md").write_text("# x v1\n")
    (repo / ".claude" / "skills" / "psm-x" / ".memlog.md").write_text("- (note) repo\n")
    (sk / "__pycache__").mkdir()
    (sk / "__pycache__" / "run.cpython.pyc").write_bytes(b"\0")
    shutil.copy(SCRIPT, repo / "install-psm.py")
    return repo


def new_project(root, name="proj"):
    """Project dengan BMad v7: penandanya skill `bmad`."""
    project = root / name
    (project / ".claude" / "skills" / "bmad").mkdir(parents=True)
    (project / ".claude" / "skills" / "bmad" / "SKILL.md").write_text("# bmad\n")
    return project


def uv_cache():
    try:
        return subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


UV_CACHE = uv_cache()


def run(repo, project, *extra, home=None, env=None):
    # HOME tiruan menyembunyikan BMad global; cache uv tetap yang asli supaya tak mengunduh ulang.
    env = {**os.environ, **({"HOME": str(home), "UV_CACHE_DIR": UV_CACHE} if home else {}), **(env or {})}
    r = subprocess.run([sys.executable, str(repo / "install-psm.py"), "--project", str(project), *extra],
                       capture_output=True, text=True, env=env)
    return r.returncode, r.stdout, r.stderr


def backups(project):
    b = project / "_bmad-output" / "psm-skill-backup"
    return sorted(b.iterdir()) if b.is_dir() else []


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def history_cases():
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, project = fake_repo(root), new_project(root)
        sk = repo / ".claude" / "skills" / "psm-x"
        (sk / "old-name.md").write_text("dipindah nanti\n")
        (sk / ".analysis" / "2026-01-01").mkdir(parents=True)
        (sk / ".analysis" / "2026-01-01" / "report.md").write_text("laporan QA skill\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v1")
        skill = project / ".claude" / "skills" / "psm-x"
        # Project lama: dipasang `cp -r` v1 (tanpa manifest), termasuk .analysis.
        shutil.copytree(sk, skill, ignore=shutil.ignore_patterns("__pycache__"))
        (sk / "SKILL.md").write_text("# x v2\n")
        (sk / "old-name.md").unlink()
        (sk / "scripts" / "run.py").write_text("print('v2')\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v2")
        (skill / "scripts" / "run.py").write_text("print('v1')\nprint('fitur lokal')\n")
        (skill / "project-only.md").write_text("catatan project\n")

        rc, out, _ = run(repo, project, "--dry-run")
        ok &= check("dry-run riwayat: tak menulis apa pun",
                    rc == 0 and (skill / "old-name.md").exists() and backups(project) == [])
        rc, out, _ = run(repo, project)
        b = backups(project)
        patch = (b[0] / "local-changes.patch").read_text() if b else ""
        ok &= check("versi lama dari riwayat repo -> diperbarui TANPA cadangan, tak masuk patch",
                    (skill / "SKILL.md").read_text() == "# x v2\n" and "SKILL.md" not in patch
                    and "Versi lama dari repo" in out)
        ok &= check("editan sungguhan (bukan versi mana pun di riwayat) -> dicadangkan + patch",
                    len(b) == 1 and "+print('fitur lokal')" in patch
                    and "editan lokal" in out)
        ok &= check("sisa yang ada di riwayat repo (nama lama) -> dihapus tanpa --prune",
                    not (skill / "old-name.md").exists() and "Sisa install psm lama" in out)
        ok &= check("`.analysis/` tak masuk manifest, salinan lamanya dihapus + foldernya dibuang",
                    not (skill / ".analysis").exists()
                    and not any(".analysis" in k for k in json.loads(
                        (project / ".claude/skills/.psm-install-manifest.json").read_text())["files"]))
        ok &= check("file milik project (tak di riwayat) tetap dibiarkan tanpa --prune",
                    (skill / "project-only.md").exists() and "project-only.md" in out)
        # Clone dangkal: tetap jalan, tapi dicatat.
        shallow = root / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo}", str(shallow)],
                       check=True, capture_output=True)
        rc, out, _ = run(shallow, project, "--dry-run")
        ok &= check("clone dangkal: jalan + catatan minta clone penuh", rc == 0 and "dangkal" in out)
    return ok


def upgrade_cases():
    """Upgrade dari psm 1.x memakai record bmod-psm yang asli."""
    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo = fake_repo(root)
        # npx tiruan: memasang skill `bmad` ke folder kerja seperti `npx skills add`, tanpa jaringan.
        fake = root / "bin"
        fake.mkdir()
        (fake / "npx").write_text('#!/bin/sh\n[ -n "$FAKE_NPX_FAIL" ] && { echo "boom" >&2; exit 1; }\n'
                                  'mkdir -p .claude/skills/bmad && echo "# bmad $*" > .claude/skills/bmad/SKILL.md\n')
        (fake / "npx").chmod(0o755)
        path = {"PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
        bare = root / "bare"
        bare.mkdir()
        rc, _, err = run(repo, bare, "--no-install-bmad", home=root, env=path)
        ok &= check("tanpa BMad + --no-install-bmad -> exit 2, tak menulis, sebut cara pasang",
                    rc == 2 and not any(bare.iterdir()) and "npx skills add" in err)
        rc, out, _ = run(repo, bare, "--dry-run", home=root, env=path)
        ok &= check("tanpa BMad, dry-run -> lapor akan memasang, tak menulis",
                    rc == 0 and "akan dipasang dulu" in out and not any(bare.iterdir()))
        rc, _, err = run(repo, bare, home=root, env={**path, "FAKE_NPX_FAIL": "1"})
        ok &= check("pemasangan BMad gagal -> exit 2, sebabnya disebut, psm tak dipasang",
                    rc == 2 and "boom" in err and not (bare / ".claude/skills/psm-x").exists())
        nonpx = root / "nonpx"
        nonpx.mkdir()
        rc, _, err = run(repo, bare, home=root, env={"PATH": str(nonpx)})
        ok &= check("npx tak ada -> exit 2, minta Node.js, psm tak dipasang",
                    rc == 2 and "Node.js" in err and not (bare / ".claude/skills/psm-x").exists())
        rc, out, _ = run(repo, bare, home=root, env=path)
        ok &= check("tanpa BMad -> core-tools dipasang dulu, lalu psm; ditutup dengan /bmad setup",
                    rc == 0 and "core-tools" in (bare / ".claude/skills/bmad/SKILL.md").read_text()
                    and (bare / ".claude/skills/psm-x/SKILL.md").is_file() and out.rstrip().endswith("/bmad setup."))
        old6 = root / "v6"
        (old6 / "_bmad" / "core").mkdir(parents=True)
        (old6 / "_bmad" / "core" / "config.yaml").write_text("user_name: x\n")
        (old6 / ".claude" / "skills" / "bmad-help").mkdir(parents=True)
        before = sorted(p.as_posix() for p in old6.rglob("*"))
        rc, _, err = run(repo, old6, home=root, env=path)
        ok &= check("project BMad v6 -> exit 2, tak menulis, sebut --upgrade-bmad & psm-v1",
                    rc == 2 and sorted(p.as_posix() for p in old6.rglob("*")) == before
                    and "BMad v6" in err and "--upgrade-bmad" in err and "psm-v1" in err)
        rc, out, _ = run(repo, old6, "--upgrade-bmad", home=root, env=path)
        ok &= check("project BMad v6 + --upgrade-bmad -> BMad v7 lalu psm dipasang",
                    rc == 0 and (old6 / ".claude/skills/bmad/SKILL.md").is_file()
                    and (old6 / ".claude/skills/psm-x/SKILL.md").is_file())
        (root / ".claude" / "skills" / "bmad").mkdir(parents=True)
        (root / ".claude" / "skills" / "bmad" / "SKILL.md").write_text("# bmad\n")
        bare2 = root / "bare2"
        bare2.mkdir()
        rc, out, _ = run(repo, bare2, "--dry-run", "--no-install-bmad", home=root)
        ok &= check("BMad v7 terpasang global -> diterima", rc == 0 and "akan dipasang dulu" not in out)

        skills = repo / ".claude" / "skills"
        old = skills / "psm-setup"
        (old / "scripts").mkdir(parents=True)
        (old / "SKILL.md").write_text("# setup\n")
        (old / "scripts" / "a.py").write_text("a\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v1")
        project = new_project(root)
        shutil.copytree(old, project / ".claude/skills/psm-setup")
        shutil.rmtree(old)
        shutil.copytree(RECORD, skills / "bmod-psm", ignore=shutil.ignore_patterns("__pycache__"))
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "v2")
        gone = project / ".claude/skills/psm-setup"
        (gone / "SKILL.md").write_text("# setup, diedit di project\n")
        (gone / ".memlog.md").write_text("- (note) catatan project\n")
        (gone / "scripts" / "__pycache__").mkdir()
        (gone / "scripts" / "__pycache__" / "a.pyc").write_bytes(b"\0")
        bmad = project / "_bmad"
        scripts = next(p / "_bmad" / "scripts" for p in REPO.joinpath("x").parents
                       if (p / "_bmad" / "scripts" / "resolve_config.py").is_file())
        shutil.copytree(scripts, bmad / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (bmad / "config.toml").write_text('[core]\nproject_name = "x"\n')
        (bmad / "config.yaml").write_text("document_output_language: Spanish\npsm:\n  psm_e2e_slots: 2\n"
                                          "  psm_multistore_default: barangkali\n  psm_kuno: x\n")
        (bmad / "config.user.yaml").write_text("communication_language: French\n")
        (project / "AGENTS.md").write_text(
            "# P\n\n<!-- psm:agent-rules:start (managed by psm-setup) -->\nlama\n<!-- psm:agent-rules:end -->\n")

        rc, out, _ = run(repo, project, "--dry-run")
        ok &= check("dry-run upgrade: config & psm-setup dilaporkan, tak ada yang berubah",
                    rc == 0 and "psm_e2e_slots = 2" in out and "akan dicadangkan" in out
                    and (gone / "SKILL.md").exists() and "psm" not in (bmad / "config.toml").read_text())
        ok &= check("dry-run upgrade: setelan lama yang tak terbawa disebut satu per satu",
                    "tak dikenal psm 2.x, tak dipindahkan: psm_kuno" in out
                    and "psm_multistore_default: nilai lama 'barangkali' tak dipahami" in out)
        kb, seed = bmad / "psm" / "memory", skills / "bmod-psm" / "scripts" / "kb-seed"
        ok &= check("dry-run: knowledge base dilaporkan akan diisi, belum ditulis",
                    "akan diisi dari bibit" in out and not kb.exists())
        rc, out, _ = run(repo, project)
        ok &= check("knowledge base diisi dari bibit module",
                    "diisi dari bibit" in out and (kb / "tech/hooks.md").read_bytes() == (seed / "tech/hooks.md").read_bytes()
                    and (kb / "ecommerce/function-catalog.md").is_file() and not (kb / "projects").exists())
        b = backups(project)
        ok &= check("psm-setup dibuang seutuhnya; editan & memlog-nya dicadangkan",
                    rc == 0 and not gone.exists() and len(b) == 1
                    and "diedit di project" in (b[0] / "psm-setup/SKILL.md").read_text()
                    and (b[0] / "psm-setup/.memlog.md").is_file())
        ok &= check("record bmod-psm terpasang", (project / ".claude/skills/bmod-psm/bmod.toml").is_file())
        ok &= check("config lama pindah", 'psm_e2e_slots = "2"' in (bmad / "config.toml").read_text()
                    and "French" in (bmad / "custom/config.user.toml").read_text())
        agents = (project / "AGENTS.md").read_text()
        ok &= check("aturan agen disegarkan dengan bahasa yang pindah, isi lain utuh",
                    agents.startswith("# P\n") and "lama" not in agents
                    and "Talk to the user in: French" in agents and "artifacts in: Spanish" in agents)
        ok &= check("langkah terakhir disebut", "/bmad setup psm" in out)
        rc, out, _ = run(repo, project)
        ok &= check("jalan ulang: tak ada yang dicadangkan atau dipindahkan lagi",
                    rc == 0 and backups(project) == b and "dipindahkan" not in out)
        ok &= check("jalan ulang: knowledge base sudah sama, tak dilaporkan lagi", "Knowledge base" not in out)

        (bmad / "config.yaml").write_text("psm: [\n")
        rc, out, _ = run(repo, project)
        ok &= check("config lama rusak -> exit 1 dan disebut, tanpa ajakan setup",
                    rc == 1 and "CONFIG GAGAL DIPINDAHKAN" in out and "Langkah terakhir" not in out)
        # BMad v7 asli + jawaban setup sudah ada: installer sendiri yang menyegarkan _bmad/psm/scripts/.
        real = root / "real"
        for name in ("bmad", "bmod-core-tools"):
            shutil.copytree(REPO / ".claude" / "skills" / name, real / ".claude" / "skills" / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(scripts, real / "_bmad" / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (real / "_bmad" / "custom").mkdir()
        (real / "_bmad" / "config.toml").write_text(
            '[modules.psm]\ndocument_output_language = "English"\n' + "".join(
                f'{key} = "{value}"\n' for key, value in ASKED_SETTINGS.items()))
        (real / "_bmad" / "custom" / "config.user.toml").write_text('[modules.psm]\ncommunication_language = "x"\n')
        (bmad / "config.yaml").write_text("bmb:\n  a: 1\n")
        rc, out, _ = run(repo, real)
        placed = real / "_bmad" / "psm" / "scripts"
        ok &= check("tak ada pertanyaan tersisa -> skrip bersama dipasang installer, tanpa langkah manual",
                    rc == 0 and (placed / "resolve-psm-config.py").is_file() and "Langkah terakhir" not in out)
        rkb = real / "_bmad" / "psm" / "memory"
        ok &= check("project baru: knowledge base terisi, bibit juga ditaruh setup di _bmad/psm/scripts/",
                    (rkb / "tech/hooks.md").is_file() and (placed / "kb-seed/tech/hooks.md").is_file()
                    and (placed / "seed-kb.py").is_file())
        for name in ("safe-stop.md", "kb-seed/tech/hooks.md", "kb-seed/tech/persistence.md"):
            with open(skills / "bmod-psm" / "scripts" / name, "a") as f:
                f.write("versi berikut\n")
        with open(rkb / "tech/persistence.md", "a") as f:
            f.write("temuan project\n")
        rc, out, _ = run(repo, real)
        ok &= check("bibit baru: file tak disentuh diperbarui; editan project dibiarkan dan disebut",
                    rc == 0 and (rkb / "tech/hooks.md").read_text().endswith("versi berikut\n")
                    and (rkb / "tech/persistence.md").read_text().endswith("temuan project\n")
                    and "1 file diubah di project, dibiarkan" in out and "tech/persistence.md" in out
                    and "--replace" in out)
        ok &= check("update berikutnya: salinan di _bmad/psm/scripts/ ikut baru (tak basi)",
                    rc == 0 and (placed / "safe-stop.md").read_text().endswith("versi berikut\n"))
        (rkb / "tech/flashlight.md").unlink()
        (rkb / "tech/flashlight.md").mkdir()
        rc, out, _ = run(repo, real)
        ok &= check("knowledge base tak bisa ditulis -> exit 1 dan disebut",
                    rc == 1 and "KNOWLEDGE BASE GAGAL DIISI" in out)
        (rkb / "tech/flashlight.md").rmdir()
        (real / "_bmad" / "config.toml").write_text("")
        (real / "_bmad" / "custom" / "config.user.toml").write_text("")
        with open(skills / "bmod-psm" / "scripts" / "kb-seed/tech/hooks.md", "a") as f:
            f.write("versi ketiga\n")
        rc, out, _ = run(repo, real)
        ok &= check("pertanyaan setup belum dijawab -> user diminta /bmad setup psm", rc == 0 and "/bmad setup psm" in out)
        ok &= check("setup tertunda: knowledge base tetap ikut bibit clone installer, salinan bibit di _bmad/ tertinggal",
                    (rkb / "tech/hooks.md").read_text().endswith("versi ketiga\n")
                    and not (placed / "kb-seed/tech/hooks.md").read_text().endswith("versi ketiga\n"))
        def placed_seed(*extra):
            cp = subprocess.run(["uv", "run", "--quiet", str(placed / "seed-kb.py"), "--project-root", str(real), *extra],
                                capture_output=True, text=True)
            return cp.returncode, json.loads(cp.stdout) if cp.stdout else {}

        rc, rep = placed_seed()
        ok &= check("bibit basi di _bmad/psm/scripts/ tak menurunkan knowledge base",
                    rc == 0 and rep["stale"] == ["tech/hooks.md"] and rep["updated"] == []
                    and (rkb / "tech/hooks.md").read_text().endswith("versi ketiga\n"))
        with open(rkb / "tech/hooks.md", "a") as f:
            f.write("edit lokal\n")
        rc, rep = placed_seed("--replace", "--only", "tech/hooks.md")
        ok &= check("bibit basi + --replace: editan project tak ditimpa bibit lama",
                    rc == 0 and rep["stale"] == ["tech/hooks.md"] and rep["replaced"] == []
                    and (rkb / "tech/hooks.md").read_text().endswith("edit lokal\n")
                    and (rkb / "tech/persistence.md").read_text().endswith("temuan project\n"))
        # Pasang pertama: BMad ada, _bmad/ belum. Installer tak boleh membuat _bmad/ (BMad mengenali
        # pasang pertama dari ketiadaannya); knowledge base terisi saat skill psm pertama dijalankan.
        fresh = new_project(root, "fresh")
        rc, out, _ = run(repo, fresh, "--dry-run")
        ok &= check("pasang pertama, dry-run: knowledge base dilaporkan menunggu setup",
                    rc == 0 and "sesudah /bmad setup psm" in out and not (fresh / "_bmad").exists())
        rc, out, _ = run(repo, fresh)
        ok &= check("pasang pertama: _bmad/ tak dibuat installer; knowledge base disebut terisi sendiri",
                    rc == 0 and not (fresh / "_bmad").exists() and "/bmad setup psm" in out
                    and "Knowledge base terisi sendiri" in out and "KNOWLEDGE BASE GAGAL" not in out)
        # Sama, dengan BMad v7 asli sampai habis: setup -> resolver (yang dijalankan tiap skill psm).
        first = root / "first"
        for name in ("bmad", "bmod-core-tools"):
            shutil.copytree(REPO / ".claude" / "skills" / name, first / ".claude" / "skills" / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        rc, out, _ = run(repo, first)
        fskills = first / ".claude" / "skills"
        listed = subprocess.run(
            ["uv", "run", "--quiet", "--no-cache", str(fskills / "bmad" / "scripts" / "setup.py"), "--project-root",
             str(first), "--skill", str(fskills / "bmad"), "--module", "psm", "--root", str(fskills),
             "--list-config-questions"], capture_output=True, text=True)
        asked = {q["key"]: q["default"] for q in json.loads(listed.stdout)} if listed.returncode == 0 else {}
        ok &= check("pasang pertama: setup menampilkan dua bahasa lalu enam setelan project, dengan default-nya",
                    list(asked) == ["communication_language", "document_output_language", *ASKED_SETTINGS]
                    and all(asked[key] == value for key, value in ASKED_SETTINGS.items()))
        answers = root / "answers.toml"
        answers.write_text('[modules."psm"]\n"communication_language" = "Indonesia"\n'
                           '"document_output_language" = "English"\n' + "".join(
                               f'"{key}" = "{value}"\n' for key, value in ASKED_SETTINGS.items()))
        setup = subprocess.run(
            ["uv", "run", "--quiet", "--no-cache", str(fskills / "bmad" / "scripts" / "setup.py"), "--project-root",
             str(first), "--skill", str(fskills / "bmad"), "--module", "psm", "--root", str(fskills),
             "--module-answers", str(answers)], capture_output=True, text=True)
        status = json.loads(setup.stdout).get("status") if setup.returncode == 0 else setup.stderr
        ok &= check("pasang pertama (BMad asli): installer tak membuat _bmad/, setup melihat pasang pertama",
                    rc == 0 and status == "created")

        def resolve():
            cp = subprocess.run(["uv", "run", "--quiet", str(first / "_bmad/psm/scripts/resolve-psm-config.py"),
                                 "--project-root", str(first)], capture_output=True, text=True)
            return cp.returncode, json.loads(cp.stdout) if cp.stdout else {}

        fkb = first / "_bmad" / "psm" / "memory"
        seeds = [p for p in (skills / "bmod-psm" / "scripts" / "kb-seed").rglob("*.md")]
        before = fkb.exists()
        rc, cfg = resolve()
        ok &= check("pasang pertama: resolve pertama mengisi knowledge base dari bibit yang ditaruh setup",
                    not before and rc == 0 and cfg.get("kb_seed", {}).get("status") == "seeded"
                    and cfg["kb_seed"]["added"] == len(seeds) and (fkb / "tech/hooks.md").is_file()
                    and (fkb / ".seed-manifest.json").is_file())
        rc, cfg = resolve()
        ok &= check("pasang pertama: resolve berikutnya tak mengisi lagi", rc == 0 and "kb_seed" not in cfg)
        rc, out, _ = run(repo, first)
        ok &= check("installer sesudah itu: knowledge base sudah sama, tak ada yang dilaporkan",
                    rc == 0 and "Knowledge base" not in out)
    retired = re.findall(r'"(psm-[a-z-]+)"', (RECORD / "retired.toml").read_text())
    ok &= check("RETIRED_SKILLS selaras retired.toml",
                f"RETIRED_SKILLS = {set(retired)!r}".replace("'", '"') in SCRIPT.read_text())
    return ok


def agent_cases():
    ok = True
    start, end = "<!-- psm:reviewer-agents:start (x) -->", "<!-- psm:reviewer-agents:end -->"
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, project = fake_repo(root), new_project(root)
        for folder in (".claude/agents", ".omp/agents"):
            (repo / folder).mkdir(parents=True)
            for name in ("psm-a.md", "psm-b.md"):
                (repo / folder / name).write_text(f"{folder} {name} v1\n")
        (repo / "AGENTS.md").write_text(f"# repo\n\n{start}\n## Agents\ntable v1\n{end}\n\n## Only in the repo\n")
        (project / "CLAUDE.md").write_text("# my project\n")

        def tree():
            return {f.relative_to(project).as_posix(): f.read_bytes() for f in project.rglob("*") if f.is_file()}

        before = tree()
        rc, _, err = run(repo, project, "--agents-only")
        ok &= check("agents-only: project without psm -> exit 2, nothing written", rc == 2 and tree() == before)
        old = project / ".claude" / "skills" / "psm-validate"
        old.mkdir()
        (old / "SKILL.md").write_text("# psm 1.x\n")
        (project / "_bmad" / "core").mkdir(parents=True)
        (project / "_bmad" / "core" / "config.yaml").write_text("v6: true\n")
        shutil.rmtree(project / ".claude" / "skills" / "bmad")
        before = tree()
        rc, out, _ = run(repo, project, "--agents-only", "--dry-run")
        ok &= check("agents-only dry-run: reports, writes nothing",
                    rc == 0 and "dipasang/diperbarui 4" in out and tree() == before)
        rc, out, _ = run(repo, project, "--agents-only")
        after = tree()
        ok &= check("agents-only on a BMad v6 project: only agents, their manifest and the rule files change",
                    rc == 0 and {k for k in after if after[k] != before.get(k)} == {
                        ".claude/agents/psm-a.md", ".claude/agents/psm-b.md", ".omp/agents/psm-a.md",
                        ".omp/agents/psm-b.md", ".claude/agents/.psm-install-manifest.json", "AGENTS.md", "CLAUDE.md"}
                    and not set(before) - set(after))
        claude = (project / "CLAUDE.md").read_text()
        ok &= check("rule block appended after the project's own text, without the repo-only section",
                    claude == f"# my project\n\n{start}\n## Agents\ntable v1\n{end}\n"
                    and "Only in the repo" not in (project / "AGENTS.md").read_text())
        rc, out, _ = run(repo, project, "--agents-only")
        ok &= check("second run changes nothing", rc == 0 and tree() == after and "tak ada perubahan" in out)

        (project / ".claude/agents/psm-a.md").write_text("effort of this project\n")
        (project / ".claude/agents/mine.md").write_text("own agent\n")
        (project / "CLAUDE.md").write_text(claude + "\n## After\n")
        for folder in (".claude/agents", ".omp/agents"):
            (repo / folder / "psm-a.md").write_text(f"{folder} psm-a.md v2\n")
            (repo / folder / "psm-b.md").unlink()
        (repo / "AGENTS.md").write_text((repo / "AGENTS.md").read_text().replace("table v1", "table v2"))
        for _ in range(2):  # the second run must still see the edit
            rc, out, _ = run(repo, project, "--agents-only")
            ok &= check("edited agent kept and reported, untouched ones follow the repo, own agent stays",
                        rc == 0 and (project / ".claude/agents/psm-a.md").read_text() == "effort of this project\n"
                        and ".claude/agents/psm-a.md" in out
                        and (project / ".omp/agents/psm-a.md").read_text() == ".omp/agents psm-a.md v2\n"
                        and not (project / ".claude/agents/psm-b.md").exists()
                        and (project / ".claude/agents/mine.md").exists())
        ok &= check("rule block replaced in place",
                    (project / "CLAUDE.md").read_text() == claude.replace("table v1", "table v2") + "\n## After\n")

        (project / "AGENTS.md").write_text(f"{start}\nno end\n")
        rc, out, _ = run(repo, project, "--agents-only")
        ok &= check("broken markers: file left as is, exit 1",
                    rc == 1 and (project / "AGENTS.md").read_text() == f"{start}\nno end\n" and "AGENTS.md" in out)

        full = new_project(root, "full")
        rc, out, _ = run(repo, full)
        ok &= check("normal install brings the agents too",
                    (full / ".omp/agents/psm-a.md").is_file() and "table v2" in (full / "AGENTS.md").read_text())
    real = (REPO / "AGENTS.md").read_text()
    named = set(re.findall(r"`(psm-(?:lens|review)-[a-z-]+)`", real)) - {"psm-review-loop"}
    for folder in (".claude/agents", ".omp/agents"):
        ok &= check(f"every agent in the shipped table exists in {folder}, and the other way round",
                    named == {f.stem for f in (REPO / folder).glob("psm-*.md")})
    return ok


def test_all():
    return main() == 0


def main():
    ok = True
    print("\n[install-psm]")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, project = fake_repo(root), new_project(root)
        skill = project / ".claude" / "skills" / "psm-x"
        rc, out, _ = run(repo, project, "--dry-run")
        ok &= check("--dry-run: lapor, tak menulis", rc == 0 and "baru 3" in out and not skill.exists())
        rc, out, _ = run(repo, project)
        man = json.loads((project / ".claude" / "skills" / ".psm-install-manifest.json").read_text())
        ok &= check("project baru: 3 file dipasang (tanpa __pycache__), manifest tanpa memlog",
                    rc == 0 and (skill / "scripts" / "run.py").read_text() == "print('v1')\n"
                    and not (skill / "scripts" / "__pycache__").exists()
                    and sorted(man["files"]) == ["psm-x/SKILL.md", "psm-x/scripts/run.py"])
        rc, out, _ = run(repo, project)
        ok &= check("jalan ulang: semua sama, tanpa cadangan", "sama 2" in out and backups(project) == [])
        (skill / ".memlog.md").write_text("- (note) catatan agen di project\n")
        (skill / "scripts" / ".memlog.md").write_text("- (note) memlog sisa\n")

        (repo / ".claude/skills/psm-x/SKILL.md").write_text("# x v2\n")
        rc, out, _ = run(repo, project)
        ok &= check("versi lama tak disentuh -> diperbarui tanpa cadangan",
                    "diperbarui 1" in out and (skill / "SKILL.md").read_text() == "# x v2\n"
                    and backups(project) == [])

        (skill / "scripts" / "run.py").write_text("print('v1')\nprint('perbaikan agen')\n")
        (repo / ".claude/skills/psm-x/scripts/run.py").write_text("print('v2')\n")
        (skill / "scripts" / "sisa-lama.py").write_text("x\n")
        rc, out, _ = run(repo, project)
        b = backups(project)
        patch = (b[0] / "local-changes.patch").read_text() if b else ""
        ok &= check("diubah di project -> dicadangkan + patch, lalu ditimpa versi repo",
                    len(b) == 1 and (b[0] / "psm-x/scripts/run.py").read_text().endswith("perbaikan agen')\n")
                    and "+print('perbaikan agen')" in patch
                    and (skill / "scripts" / "run.py").read_text() == "print('v2')\n"
                    and "BERBEDA dari install terakhir" in out and "local-changes.patch" in out)
        ok &= check("file sisa dilaporkan, dibiarkan tanpa --prune",
                    "psm-x/scripts/sisa-lama.py" in out and (skill / "scripts" / "sisa-lama.py").exists())
        rc, out, _ = run(repo, project, "--prune")
        b = backups(project)
        ok &= check("--prune: file sisa dicadangkan lalu dihapus",
                    not (skill / "scripts" / "sisa-lama.py").exists()
                    and any((d / "psm-x/scripts/sisa-lama.py").is_file() for d in b))
        ok &= check("memlog skill milik project: tak ditimpa, tak di-prune, tak dicadangkan",
                    (skill / ".memlog.md").read_text() == "- (note) catatan agen di project\n"
                    and (skill / "scripts" / ".memlog.md").exists()
                    and not any((d / "psm-x/.memlog.md").exists() for d in b)
                    and "memlog project dipertahankan 1" in out)

        (project / "_bmad-output" / "psm-skill-patches").mkdir(parents=True)
        (project / "_bmad-output" / "psm-skill-patches" / "a.patch").write_text("x")
        (project / ".claude/skills/.psm-install-manifest.json").unlink()
        (skill / "SKILL.md").write_text("# x lama\n")
        rc, out, _ = run(repo, project)
        ok &= check("tanpa manifest: file berbeda dianggap mungkin-editan -> dicadangkan + catatan",
                    "belum ada manifest" in out and "berbeda-dari-install-terakhir 1" in out)
        ok &= check("patch tersimpan diingatkan", "psm-skill-patches" in out)

    ok &= history_cases()
    ok &= upgrade_cases()
    ok &= agent_cases()

    rc, _, err = run(Path(SCRIPT).parent, Path("/tmp/tak-ada-project-psm"))
    ok &= check("project tak ada -> exit 2", rc == 2 and "tak ada" in err)
    print("\nSEMUA TEST LOLOS" if ok else "\nADA TEST GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
