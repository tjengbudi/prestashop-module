#!/usr/bin/env python3
"""Pasang / perbarui skill psm-* dan record-nya (bmod-psm) ke sebuah project TANPA diam-diam membuang editan lokal.

Pengganti `cp -r .../psm-* <project>/.claude/skills/`. `cp -r` menimpa tiap file tanpa
bertanya: perbaikan yang dibuat agen langsung di project (2026-12-08 di bankwire: aksi e2e dan
pengurasan cache harness Lapis 5) hilang, dan validasi merah berjam-jam karena harness. Skrip ini:

- menyalin file baru dan memperbarui file yang berbeda dari repo;
- MENCADANGKAN dulu setiap file project yang akan ditimpa padahal isinya bukan hasil install
  terakhir (diubah di project, atau belum ada manifest) ke
  `<project>/_bmad-output/psm-skill-backup/<waktu>/`, plus `local-changes.patch` (diff repo ->
  versi project) supaya editan itu bisa dibawa ke repo psm;
- membedakan "versi lama dari repo" dari editan lokal lewat riwayat git repo installer: file
  project yang isinya persis salah satu versi lama di riwayat repo cukup diperbarui (tanpa
  cadangan, tak masuk patch) — sehingga `local-changes.patch` hanya berisi editan yang memang
  belum pernah ada di repo, bukan ribuan baris versi lama yang menenggelamkannya;
- menghapus file sisa yang terbukti milik install sebelumnya (sha-nya = manifest, atau = versi
  di riwayat repo); file sisa lain hanya dilaporkan, `--prune` mencadangkan lalu menghapusnya;
- tidak memasang artefak pengembangan skill (`.analysis/` = laporan QA skill di repo ini, tak
  dibaca saat skill jalan);
- menulis manifest `<project>/.claude/skills/.psm-install-manifest.json` (sha256 tiap file yang
  dipasang), sehingga install berikutnya bisa membedakan "versi lama yang tak disentuh" (cukup
  diperbarui) dari "diubah di project" (dicadangkan + dilaporkan);
- membiarkan `.memlog.md` di folder skill: itu catatan agen di project (dipasang hanya bila
  belum ada, tak pernah ditimpa atau dihapus);
- membuang skill yang sudah dipensiunkan (RETIRED_SKILLS) seutuhnya: isi yang tak dikenal dan
  memlog-nya dicadangkan dulu;
- memindahkan config psm 1.x ke config BMad v7 (`bmod-psm/scripts/migrate-config.py`), supaya
  setup tak menanyakan ulang jawaban lama;
- menjalankan setup BMad untuk psm (`bmad/scripts/setup.py --module psm`), yang menyalin skrip
  bersama ke `_bmad/psm/scripts/`. Tanpa ini skill tetap memakai salinan lama di sana. Bila masih
  ada pertanyaan setup yang belum dijawab (pasang pertama), user diminta menjalankan
  `/bmad setup psm`;
- menyegarkan aturan agen;
- mengisi knowledge base project (`_bmad/psm/memory/`) dari bibit module
  (`bmod-psm/scripts/seed-kb.py`), supaya tiap project tak membangunnya ulang lewat riset: file
  baru disalin, bibit lama yang tak disentuh diperbarui, file yang diubah di project dibiarkan
  dan dilaporkan. Ini dilakukan sesudah setup BMad, dan hanya bila `_bmad/` sudah ada: membuat
  `_bmad/` lebih dulu membuat BMad tak lagi mengenali project itu sebagai pasang pertama. Di
  pasang pertama knowledge base terisi sendiri sesudah `/bmad setup psm`: skill psm mana pun
  yang pertama dijalankan mengisinya (`resolve-psm-config.py`);
- memeriksa BMad lebih dulu, karena psm 2.x membaca config dan skrip yang dipasang BMad v7:
  sudah v7 -> lanjut; belum ada BMad sama sekali -> memasang modul core-tools BMad v7 dulu
  (`npx skills add`, butuh Node.js dan internet; `--no-install-bmad` untuk menolak); project masih
  BMad v6 -> berhenti sebelum menulis apa pun, sebab memasang v7 di sana berarti meng-upgrade BMad
  project itu. `--upgrade-bmad` menyetujui upgrade tersebut; tanpa itu project tetap di psm 1.x
  (tag `psm-v1`);
- memasang agent reviewer (`.claude/agents/psm-*.md`, `.omp/agents/psm-*.md`: model, effort dan alat
  tiap langkah review) plus blok aturan yang memetakan langkah ke agent, di AGENTS.md dan CLAUDE.md.
  File agent yang diubah di project (mis. effort lain) dibiarkan dan dilaporkan. `--agents-only`
  memasang bagian ini saja: skill, config dan BMad project tak disentuh, jadi juga aman untuk
  project yang masih psm 1.x;
- mengingatkan bila ada patch tersimpan di `_bmad-output/psm-skill-patches/` yang belum masuk repo.

Pemakaian (dari mana saja) — clone PENUH, bukan --depth 1: riwayatnya dipakai untuk mengenali
versi lama (clone dangkal tetap jalan, tapi tiap file berbeda dianggap mungkin-editan):
  git clone https://github.com/tjengbudi/prestashop-module /tmp/psm-installer
  python3 /tmp/psm-installer/install-psm.py --project /path/ke/project [--dry-run] [--prune]
      [--no-install-bmad] [--upgrade-bmad] [--agents-only]
  rm -rf /tmp/psm-installer

Sesudahnya buka session agen baru di project itu; jalankan /bmad setup psm bila installer memintanya.

Exit: 0 selesai (atau dry-run), 1 file terpasang tapi config gagal dipindahkan atau knowledge base
gagal diisi atau aturan agent gagal ditulis, 2 input salah atau
BMad v7 tak ada dan tak dipasang (ditolak, project BMad v6, atau pemasangannya gagal).
"""
import argparse
import difflib
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_SKILLS = Path(__file__).resolve().parent / ".claude" / "skills"
MANIFEST = ".psm-install-manifest.json"
# Tak pernah dipasang: cache Python, dan `.analysis/` (laporan QA pengembangan skill — ±9 MB,
# lebih dari separuh file psm, tak dibaca skill saat jalan).
SKIP_PARTS = {"__pycache__", ".analysis"}
# Milik project, bukan repo: memlog skill diisi agen di project (catatan bug skrip, keputusan).
# Dipasang hanya bila belum ada; tak pernah ditimpa, tak pernah di-prune.
PROJECT_OWNED = {".memlog.md"}
# Folder skill milik psm di .claude/skills/.
SKILL_GLOBS = ("psm-*", "bmod-psm")
# Skill yang tak dikirim lagi (= `removed` di bmod-psm/retired.toml). Foldernya dibuang seutuhnya:
# SKILL.md yang tertinggal tetap ditawarkan harness sebagai skill.
RETIRED_SKILLS = {"psm-setup"}
# Modul core-tools BMad v7: berisi skill `bmad` (setup + pembaca config). Sama dengan perintah yang
# dipakai skill `bmad` sendiri untuk modul resminya.
BMAD_INSTALL_CMD = ["npx", "-y", "skills", "add", "bmad-code-org/BMAD-METHOD/skills/core-tools", "--skill", "*", "-y"]
BMAD_INSTALL = "npx skills add bmad-code-org/BMAD-METHOD/skills/core-tools --skill '*' -y"
# Jejak installer BMad v6 di project.
BMAD_V6_FILES = ("_bmad/_config/manifest.yaml", "_bmad/core/config.yaml", "_bmad/bmm/config.yaml")

# Reviewer agents, one folder per harness. The manifest tells an untouched old copy from a local edit.
REPO_ROOT = Path(__file__).resolve().parent
AGENT_DIRS = (".claude/agents", ".omp/agents")
AGENTS_MANIFEST = ".claude/agents/.psm-install-manifest.json"
AGENTS_RULE_FILES = ("AGENTS.md", "CLAUDE.md")
AGENTS_START_PREFIX = "<!-- psm:reviewer-agents:start"
AGENTS_END = "<!-- psm:reviewer-agents:end -->"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def files_under(root, skip=SKIP_PARTS):
    """{relpath (str, relatif ke .claude/skills): Path} untuk tiap file skill psm.

    Sisi project memakai skip yang lebih sempit (hanya `__pycache__`): salinan `.analysis/`
    dari install lama harus TERLIHAT supaya bisa dikenali sebagai sisa dan dibuang.
    """
    out = {}
    for skill in sorted(s for pattern in SKILL_GLOBS for s in root.glob(pattern)):
        if not skill.is_dir():
            continue
        for f in skill.rglob("*"):
            if f.is_file() and not (skip & set(f.relative_to(root).parts)):
                out[f.relative_to(root).as_posix()] = f
    return out


def git_blob_sha(path):
    """sha1 objek blob git untuk isi file (= `git hash-object`)."""
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def repo_history(repo_root):
    """({relpath: {blob sha1}}, catatan) — semua versi file skill di riwayat git repo.

    relpath relatif ke `.claude/skills`, sama dengan kunci files_under. ({}, catatan) bila
    repo bukan checkout git; clone dangkal tetap dipakai tapi dicatat: ia hanya tahu versi
    terakhir, jadi versi lama di project terbaca sebagai mungkin-editan.
    """
    def git(*args):
        return subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True, text=True)
    try:
        cp = git("rev-list", "--all", "--objects", "--", ".claude/skills")
    except OSError:
        return {}, "git tak tersedia — versi lama tak bisa dikenali, file berbeda dianggap mungkin-editan"
    if cp.returncode != 0:
        return {}, "installer bukan checkout git — versi lama tak bisa dikenali"
    hist = {}
    prefix = ".claude/skills/"
    for line in cp.stdout.splitlines():
        sha, _, path = line.partition(" ")
        if path.startswith(prefix):
            hist.setdefault(path[len(prefix):], set()).add(sha)
    note = None
    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        note = ("installer dari clone dangkal — hanya versi terakhir yang dikenali; clone penuh"
                " supaya versi lama di project tak terbaca sebagai editan")
    return hist, note


def diff_text(repo_file, project_file, rel):
    try:
        a = repo_file.read_text(encoding="utf-8").splitlines(keepends=True) if repo_file else []
        b = project_file.read_text(encoding="utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return f"# {rel}: berkas biner berbeda (lihat salinan cadangan)\n"
    return "".join(difflib.unified_diff(a, b, f"repo/{rel}", f"project/{rel}"))


def skills_roots(project):
    """Folder skill yang dibaca harness: project dulu, lalu global."""
    return [base / folder / "skills" for base in (project, Path.home()) for folder in (".claude", ".agents")]


def find_bmad(project):
    """Folder skill `bmad` (hanya ada sejak BMad v7), atau None."""
    return next((root / "bmad" for root in skills_roots(project) if (root / "bmad" / "SKILL.md").is_file()), None)


def bmad_v6_signs(project):
    """Jejak BMad v6 di project (dipanggil hanya bila skill `bmad` v7 tak ada). [] = tak ada BMad."""
    signs = [rel for rel in BMAD_V6_FILES if (project / rel).exists()]
    for root in skills_roots(project)[:2]:
        if root.is_dir():
            signs += sorted(p.relative_to(project).as_posix() for p in root.glob("bmad-*") if p.is_dir())[:3]
    return signs


def install_bmad(project):
    """Pasang modul core-tools BMad v7 ke project. None bila berhasil, selain itu sebab gagalnya."""
    if shutil.which("npx") is None:
        return "npx tak ditemukan — pasang Node.js dulu (https://nodejs.org)"
    # npx skills menautkan skill ke .claude/skills hanya bila folder itu sudah ada.
    (project / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
    try:
        cp = subprocess.run(BMAD_INSTALL_CMD, cwd=project, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=600)
    except FileNotFoundError:
        return "npx tak ditemukan — pasang Node.js dulu (https://nodejs.org)"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"npx tak selesai: {e}"
    if cp.returncode != 0:
        tail = [ln for ln in (cp.stderr or cp.stdout).splitlines() if ln.strip()][-3:]
        return f"npx exit {cp.returncode}: " + " | ".join(tail)
    return None


def run_bmad_setup(project, bmad):
    """Setup BMad untuk psm: menyalin skrip bersama ke _bmad/psm/scripts/ dan mengisi default.

    False bila user harus menjalankannya sendiri: setup menolak jalan selama ada pertanyaan yang
    belum dijawab (dan saat itu tak menulis apa pun), atau uv/setup.py tak ada.
    """
    setup = bmad / "scripts" / "setup.py"
    if not setup.is_file():
        return False
    cmd = ["uv", "run", "--quiet", "--no-cache", str(setup), "--project-root", str(project),
           "--skill", str(bmad), "--module", "psm"]
    for root in skills_roots(project):
        if root.is_dir():
            cmd += ["--root", str(root)]
    try:
        return subprocess.run(cmd, capture_output=True, text=True).returncode == 0
    except OSError:
        return False


def run_psm_script(name, project, *extra):
    """Jalankan skrip record lewat uv -> (returncode, stdout, stderr); uv absen = 127."""
    script = REPO_SKILLS / "bmod-psm" / "scripts" / name
    try:
        cp = subprocess.run(["uv", "run", "--quiet", str(script), "--project-root", str(project), *extra],
                            capture_output=True, text=True)
    except OSError:
        return 127, "", "uv tak ditemukan"
    return cp.returncode, cp.stdout, cp.stderr


def migrate_config(project, dry_run):
    """Pindahkan config psm 1.x dan laporkan. False bila gagal."""
    if not (REPO_SKILLS / "bmod-psm" / "scripts" / "migrate-config.py").is_file():
        return True
    rc, out, err = run_psm_script("migrate-config.py", project, *(["--dry-run"] if dry_run else []))
    if rc != 0:
        print(f"\nCONFIG GAGAL DIPINDAHKAN: {err.strip()}\n  File skill sudah terpasang; config lama tak"
              " diubah. Perbaiki sebabnya lalu jalankan ulang installer ini SEBELUM /bmad setup psm.")
        return False
    rep = json.loads(out)
    if rep["status"] == "nothing-to-migrate":
        return True
    print(f"\nConfig psm 1.x {'akan dipindahkan' if dry_run else 'dipindahkan'} ke config BMad v7:")
    for key, value in rep["moved"].items():
        print(f"  {key} = {value}")
    for key, v in rep["kept"].items():
        print(f"  {key}: tetap {v['current']} (config v7 sudah diubah; nilai lama: {v['old']})")
    if rep["unknown"]:
        print(f"  tak dikenal psm 2.x, tak dipindahkan: {', '.join(rep['unknown'])}")
    for key, value in rep.get("invalid", {}).items():
        print(f"  {key}: nilai lama {value!r} tak dipahami, tak dipindahkan (default berlaku); setel ulang"
              " di _bmad/config.toml bila perlu")
    if rep.get("backup"):
        print(f"  cadangan: {rep['backup']}")
    return True


def seed_kb(project, dry_run):
    """Isi knowledge base project dari bibit module dan laporkan.

    True selesai, False gagal, None ditunda: `_bmad/` belum ada, jadi setup BMad harus jalan dulu.
    """
    if not (REPO_SKILLS / "bmod-psm" / "scripts" / "seed-kb.py").is_file():
        return True
    if not (project / "_bmad").is_dir():
        if dry_run:
            print("\nKnowledge base akan terisi sendiri dari bibit module saat skill psm pertama dijalankan"
                  " sesudah /bmad setup psm (project belum punya _bmad/).")
        return None
    rc, out, err = run_psm_script("seed-kb.py", project, *(["--dry-run"] if dry_run else []))
    if rc != 0:
        print(f"\nKNOWLEDGE BASE GAGAL DIISI: {err.strip()}\n  File skill sudah terpasang; perbaiki sebabnya"
              " lalu jalankan ulang installer ini.")
        return False
    rep = json.loads(out)
    if rep["added"] or rep["updated"]:
        print(f"\nKnowledge base (_bmad/psm/memory/) {'akan diisi' if dry_run else 'diisi'} dari bibit module:"
              f" {len(rep['added'])} file baru, {len(rep['updated'])} diperbarui.")
    if rep["local"]:
        print(f"\nKnowledge base: {len(rep['local'])} file diubah di project, dibiarkan (tak ikut bibit baru):"
              f" {', '.join(rep['local'])}\n  Supaya ikut bibit (versi project dicadangkan dulu), per file:"
              " uv run _bmad/psm/scripts/seed-kb.py --project-root . --replace --only <file>")
    if rep["stale"]:
        print(f"\nKnowledge base: {len(rep['stale'])} file di project berasal dari bibit yang lebih baru daripada"
              f" clone installer ini, dibiarkan: {', '.join(rep['stale'])}\n  Pakai clone installer terbaru.")
    if rep["orphaned"]:
        print(f"\nKnowledge base: {len(rep['orphaned'])} file bibit lama tak lagi dikirim module, dibiarkan:"
              f" {', '.join(rep['orphaned'])}")
    return True


def refresh_agent_rules(project):
    """Segarkan blok aturan agen, hanya bila project memang sudah memakainya."""
    agents = project / "AGENTS.md"
    if not agents.is_file() or "<!-- psm:agent-rules:start" not in agents.read_text(encoding="utf-8", errors="replace"):
        return
    rc, _, err = run_psm_script("write-agent-rules.py", project)
    print("\nAturan agen (AGENTS.md, CLAUDE.md, .omp/RULES.md) " + (
        "disegarkan." if rc == 0 else f"gagal disegarkan: {err.strip() or 'lihat write-agent-rules.py'}"))


def agents_block_span(text):
    """(first, last) line index of the managed agents block, None when absent; ValueError when malformed."""
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.strip().startswith(AGENTS_START_PREFIX)]
    ends = [i for i, ln in enumerate(lines) if ln.strip() == AGENTS_END]
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise ValueError(f"penanda psm:reviewer-agents rusak (start={len(starts)}, end={len(ends)})")
    return starts[0], ends[0]


def install_agents(project, dry_run):
    """Install the reviewer agents and the rule block that maps each step to its agent.

    An agent file edited in the project (another effort, another model) is a setting: it is kept and
    reported, never overwritten. Returns False when a rule file has broken markers.
    """
    repo = {f"{folder}/{f.name}": f for folder in AGENT_DIRS for f in sorted((REPO_ROOT / folder).glob("psm-*.md"))}
    source = REPO_ROOT / "AGENTS.md"
    source_text = source.read_text(encoding="utf-8") if source.is_file() else ""
    span = agents_block_span(source_text)
    if not repo or span is None:
        return True
    manifest_path = project / AGENTS_MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["files"] if manifest_path.is_file() else {}
    except (json.JSONDecodeError, KeyError, TypeError):
        manifest = {}
    written, same, kept, removed = [], [], [], []
    for rel, src in repo.items():
        dst = project / rel
        if dst.is_file() and sha256(dst) == sha256(src):
            same.append(rel)
        elif not dst.exists() or (dst.is_file() and manifest.get(rel) == sha256(dst)):
            written.append(rel)
        else:
            kept.append(rel)
    for rel, sha in manifest.items():
        if rel not in repo and (project / rel).is_file() and sha256(project / rel) == sha:
            removed.append(rel)

    block = "\n".join(source_text.splitlines()[span[0]:span[1] + 1])
    rules, broken = {}, []
    for name in AGENTS_RULE_FILES:
        path = project / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        try:
            old = agents_block_span(text)
        except ValueError as e:
            broken.append(f"{name}: {e}")
            continue
        if old is None:
            new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
        else:
            lines = text.splitlines(keepends=True)
            new = "".join(lines[:old[0]]) + block + "\n" + "".join(lines[old[1] + 1:])
        if new != text:
            rules[name] = new

    if not dry_run:
        for rel in written:
            (project / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo[rel], project / rel)
        for rel in removed:
            (project / rel).unlink()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        # A kept file stays recorded with the last installed sha, so it is still seen as edited next time.
        manifest_path.write_text(json.dumps({"files": {
            rel: manifest.get(rel, "") if rel in kept else sha256(src) for rel, src in repo.items()}}, indent=1) + "\n",
            encoding="utf-8")
        for name, new in rules.items():
            (project / name).write_text(new, encoding="utf-8")
    print(f"\nAgent reviewer{' (dry-run)' if dry_run else ''}: dipasang/diperbarui {len(written)} · sama {len(same)} ·"
          f" dihapus {len(removed)} · aturan ditulis di: {', '.join(rules) or 'tak ada perubahan'}")
    if kept:
        print(f"  diubah di project, dibiarkan: {', '.join(kept)}\n  Supaya ikut versi repo: hapus file itu lalu"
              " jalankan ulang installer ini.")
    for problem in broken:
        print(f"  GAGAL menulis aturan agent — {problem}; perbaiki penandanya lalu ulangi.")
    return not broken


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pasang skill psm-* ke project dengan cadangan editan lokal.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", required=True, help="folder project (yang berisi .claude/ atau _bmad/)")
    ap.add_argument("--dry-run", action="store_true", help="hanya lapor, tak menulis apa pun")
    ap.add_argument("--prune", action="store_true", help="cadangkan lalu hapus file psm-* yang tak ada di repo")
    ap.add_argument("--no-install-bmad", action="store_true",
                    help="jangan memasang BMad v7 bila belum ada; berhenti dan tampilkan caranya")
    ap.add_argument("--upgrade-bmad", action="store_true",
                    help="project masih BMad v6: setujui memasang BMad v7 di atasnya")
    ap.add_argument("--agents-only", action="store_true",
                    help="hanya pasang agent reviewer + aturannya; skill, config dan BMad project tak disentuh")
    a = ap.parse_args(argv)

    project = Path(a.project).resolve()
    if not project.is_dir():
        print(f"error: folder project tak ada: {project}", file=sys.stderr)
        return 2
    if not REPO_SKILLS.is_dir():
        print(f"error: skill psm tak ditemukan di repo: {REPO_SKILLS}", file=sys.stderr)
        return 2
    if a.agents_only:
        if not (project / ".claude" / "skills" / "psm-validate" / "SKILL.md").is_file():
            print(f"error: psm belum terpasang di {project}; --agents-only hanya melengkapi project yang sudah"
                  " memakai psm.", file=sys.stderr)
            return 2
        print(f"agent reviewer psm ke {project}: {'DRY-RUN (tak ada yang ditulis)' if a.dry_run else 'selesai'}")
        return 0 if install_agents(project, a.dry_run) else 1
    bmad, bmad_installed = find_bmad(project), False
    if bmad is None:
        v6 = bmad_v6_signs(project)
        manual = f"  Pasang sendiri dari folder project: {BMAD_INSTALL}\n  lalu jalankan /bmad setup dan ulangi installer ini."
        if v6 and not a.upgrade_bmad:
            print(f"error: {project} memakai BMad v6 ({', '.join(v6)}); tak ada yang ditulis.\n"
                  "  psm 2.x butuh BMad v7, dan memasangnya di sini berarti meng-upgrade BMad project ini.\n"
                  "  Setuju upgrade: ulangi dengan --upgrade-bmad, lalu jalankan /bmad setup (ia menawarkan"
                  " pembersihan sisa v6).\n  Tetap di BMad v6: pakai psm 1.x — git checkout psm-v1 di clone installer.",
                  file=sys.stderr)
            return 2
        if a.no_install_bmad:
            print(f"error: BMad v7 belum terpasang untuk {project} (skill `bmad` tak ditemukan); tak ada yang"
                  f" ditulis.\n{manual}", file=sys.stderr)
            return 2
        if a.dry_run:
            print(f"BMad v7 belum terpasang — akan dipasang dulu: {BMAD_INSTALL}\n")
        else:
            print(f"BMad v7 belum terpasang — memasang modul core-tools: {BMAD_INSTALL}", flush=True)
            failed = install_bmad(project)
            bmad = None if failed else find_bmad(project)
            if bmad is None:
                print(f"error: BMad v7 gagal dipasang ({failed or 'skill `bmad` tetap tak ditemukan'});"
                      f" skill psm belum dipasang.\n{manual}", file=sys.stderr)
                return 2
            bmad_installed = True
            print("BMad v7 terpasang.\n")
    target = project / ".claude" / "skills"
    manifest_path = target / MANIFEST
    manifest = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8")).get("files", {})
        except (json.JSONDecodeError, AttributeError):
            manifest = {}
    repo, current = files_under(REPO_SKILLS), files_under(target, {"__pycache__"}) if target.is_dir() else {}
    history, history_note = repo_history(REPO_SKILLS.parent.parent)

    def known_old(rel):
        """Isi file project = salah satu versi `rel` di riwayat repo (bukan editan lokal)."""
        return git_blob_sha(target / rel) in history.get(rel, ())

    added, updated, same, modified, kept, stale = [], [], [], [], [], []
    for rel, src in repo.items():
        dst = target / rel
        if not dst.is_file():
            added.append(rel)
        elif Path(rel).name in PROJECT_OWNED:
            kept.append(rel)
        elif sha256(dst) == sha256(src):
            same.append(rel)
        elif manifest.get(rel) == sha256(dst):
            updated.append(rel)  # versi install lama, tak disentuh di project
        elif known_old(rel):
            stale.append(rel)  # versi lama dari repo (mis. dipasang tanpa manifest) — bukan editan
        else:
            modified.append(rel)  # diubah di project, atau asal-usulnya tak diketahui
    leftovers = sorted(rel for rel in current if rel not in repo and Path(rel).name not in PROJECT_OWNED)
    # Sisa yang terbukti milik psm (dipasang install lama apa adanya, atau versi di riwayat repo)
    # dihapus tanpa cadangan: isinya bisa diambil lagi dari repo, jadi tak ada yang hilang.
    retired = [rel for rel in leftovers
               if manifest.get(rel) == sha256(target / rel) or known_old(rel)]
    orphans = [rel for rel in leftovers if rel not in retired]
    # Skill pensiun dibuang seutuhnya, termasuk isi tak dikenal dan memlog — keduanya dicadangkan.
    gone = sorted(rel for rel in current if rel.split("/")[0] in RETIRED_SKILLS - {r.split("/")[0] for r in repo}
                  and rel not in retired)
    orphans = [rel for rel in orphans if rel not in gone]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = project / "_bmad-output" / "psm-skill-backup" / stamp
    to_backup = modified + gone + (orphans if a.prune else [])
    if to_backup and not a.dry_run:
        backup.mkdir(parents=True, exist_ok=True)
        patch = []
        for rel in to_backup:
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target / rel, dest)
            patch.append(diff_text(repo.get(rel), target / rel, rel))
        (backup / "local-changes.patch").write_text("".join(patch), encoding="utf-8")
    if not a.dry_run:
        for rel in added + updated + stale + modified:
            dst = target / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo[rel], dst)
        doomed = retired + gone + (orphans if a.prune else [])
        for rel in doomed:
            (target / rel).unlink()
        for name in {rel.split("/")[0] for rel in doomed} & RETIRED_SKILLS:
            for cache in (target / name).rglob("__pycache__"):
                shutil.rmtree(cache)
        for rel in doomed:
            # Folder yang jadi kosong karena penghapusan ini ikut dibuang (mis. `.analysis/`).
            d = (target / rel).parent
            while d != target and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
        target.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps({
            "installed_at": datetime.now().isoformat(timespec="seconds"),
            "files": {rel: sha256(src) for rel, src in repo.items()
                      if Path(rel).name not in PROJECT_OWNED}}, indent=1) + "\n", encoding="utf-8")

    def show(title, items, limit=40):
        if not items:
            return
        print(f"\n{title} ({len(items)}):")
        for rel in items[:limit]:
            print(f"  {rel}")
        if len(items) > limit:
            print(f"  ... dan {len(items) - limit} lagi")

    mode = "DRY-RUN (tak ada yang ditulis)" if a.dry_run else "selesai"
    print(f"install psm ke {project}: {mode}")
    print(f"baru {len(added)} · diperbarui {len(updated) + len(stale)} · sama {len(same)} · "
          f"berbeda-dari-install-terakhir {len(modified)} · sisa-psm-dihapus {len(retired)} · "
          f"hanya-di-project {len(orphans)} · memlog project dipertahankan {len(kept)}")
    if history_note:
        print(f"catatan: {history_note}")
    show("Versi lama dari repo (dikenali lewat riwayat git) — diperbarui tanpa cadangan", stale)
    show("Sisa install psm lama — " + ("akan dihapus" if a.dry_run else "dihapus")
         + " (isinya ada di repo)", retired, limit=10)
    show("BERBEDA dari install terakhir — " + ("akan dicadangkan lalu ditimpa" if a.dry_run else
         f"dicadangkan ke {backup.relative_to(project)} lalu ditimpa"), modified)
    if modified and not manifest and not history:
        print("  (belum ada manifest install dan riwayat repo tak tersedia: perbedaan bisa editan"
              " lokal ATAU versi lama yang tak disentuh — periksa local-changes.patch)")
    elif modified:
        print("  (isinya bukan versi mana pun di riwayat repo: editan lokal — bawa yang masih perlu"
              " ke repo psm SEBELUM dipakai, kalau tidak fiturnya hilang di project ini)")
    show("Isi skill pensiun yang tak dikenal riwayat repo — " + ("akan dicadangkan lalu dihapus" if a.dry_run
         else f"dicadangkan ke {backup.relative_to(project)} lalu dihapus"), gone)
    show("Hanya ada di project, tidak di repo" + (" — dicadangkan lalu dihapus" if a.prune else
         " — dibiarkan (pakai --prune untuk mencadangkan + menghapus)"), orphans)
    patches = project / "_bmad-output" / "psm-skill-patches"
    if patches.is_dir() and any(patches.iterdir()):
        print(f"\nIngat: ada patch skill tersimpan di {patches.relative_to(project)} — pastikan sudah"
              " masuk repo psm; kalau belum, perubahan yang dicatatnya ikut tertimpa install ini"
              " (salinannya tetap ada di folder cadangan).")
    config_ok = migrate_config(project, a.dry_run)
    setup_ok = False
    if config_ok and not a.dry_run:
        setup_ok = run_bmad_setup(project, bmad)
        refresh_agent_rules(project)
    agents_ok = install_agents(project, a.dry_run)
    # Sesudah setup: salinan bibit di _bmad/psm/scripts/ sudah baru, dan _bmad/ tak dibuat lebih dulu.
    kb = seed_kb(project, a.dry_run)
    if modified and not a.dry_run:
        print(f"\nBawa editan yang masih perlu ke repo psm: {backup.relative_to(project)}/local-changes.patch")
    if config_ok and not a.dry_run:
        print("\nSkrip bersama di _bmad/psm/scripts/ disegarkan (setup BMad untuk psm). Buka session agen"
              " baru di project itu." if setup_ok else
              "\nLangkah terakhir: buka session agen baru di project itu, lalu jalankan /bmad setup"
              + ("." if bmad_installed else " psm."))
        if kb is None:
            print("Knowledge base terisi sendiri sesudah setup itu, dari bibit module, saat skill psm mana"
                  " pun pertama dijalankan.")
    return 0 if config_ok and kb is not False and agents_ok else 1


if __name__ == "__main__":
    sys.exit(main())
