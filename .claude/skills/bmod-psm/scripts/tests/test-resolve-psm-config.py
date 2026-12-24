#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Unit test untuk resolve-psm-config.py — verifikasi resolve/overlay/default.

Jalankan: uv run scripts/tests/test-resolve-psm-config.py
Exit 0 = semua lolos, 1 = ada yang gagal.
"""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

RESOLVER = Path(__file__).resolve().parent.parent / "resolve-psm-config.py"

RECORD = RESOLVER.parent.parent / "bmod.toml"
# Skrip bersama BMad v7 asli: penggabungan lapis config adalah bagian dari yang diuji.
BMAD_SCRIPTS = next(p / "_bmad" / "scripts" for p in Path(__file__).resolve().parents
                    if (p / "_bmad" / "scripts" / "resolve_config.py").is_file())

FULL_CONFIG = """\
[core]
project_name = "x"

[modules.psm]
document_output_language = "English"
psm_target_versions = "1.7.8,8.1,9.1"
psm_flashlight_tag_map = "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx"
psm_modules_dir = "{project-root}/modules"
psm_reports_dir = "{project-root}/_bmad-output/psm-validate"
"""
# config.toml tanpa tabel psm (memicu default kanonik)
BARE_CONFIG = "[core]\nproject_name = \"x\"\n"
USER_CONFIG = "[modules.psm]\ncommunication_language = \"Indonesia\"\n"

_fail = []


def make_project(config: str, user: str | None = None, custom: str | None = None) -> Path:
    """Project BMad v7 minimal di tmpdir: skrip bersama + lapis config yang diberikan."""
    tmp = Path(tempfile.mkdtemp()).resolve()
    bmad = tmp / "_bmad"
    (bmad / "custom").mkdir(parents=True)
    shutil.copytree(BMAD_SCRIPTS, bmad / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (bmad / "config.toml").write_text(config, encoding="utf-8")
    if user is not None:
        (bmad / "custom" / "config.user.toml").write_text(user, encoding="utf-8")
    if custom is not None:
        (bmad / "custom" / "config.toml").write_text(custom, encoding="utf-8")
    return tmp


def run(project_root: Path, *extra) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(RESOLVER), "--project-root", str(project_root), *extra],
        capture_output=True,
        text=True,
    )


def check(name: str, cond: bool, detail: str = ""):
    if cond:
        print(f"  ok: {name}")
    else:
        _fail.append(f"{name} — {detail}")
        print(f"  FAIL: {name} — {detail}")


def test_full_config_all_keys():
    proj = make_project(FULL_CONFIG, USER_CONFIG)
    res = run(proj)
    check("full: exit 0", res.returncode == 0, res.stderr)
    data = json.loads(res.stdout)
    check("full: target versions", data["psm_target_versions"] == "1.7.8,8.1,9.1", res.stdout)
    check("full: tag map", data["psm_flashlight_tag_map"] == "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx", res.stdout)
    # Path di-EKSPANSI sebelum meninggalkan resolver: yang keluar dari sini dipakai
    # langsung sbg argumen CLI, dan token yang lolos ke titik pakai tak ditolak siapa pun
    # (ps-plan-layers exit 0 sambil melihat folder harfiah '{project-root}/...').
    check("full: modules_dir diekspansi ke path nyata",
          data["psm_modules_dir"] == f"{proj}/modules", res.stdout)
    check("full: reports_dir diekspansi ke path nyata",
          data["psm_reports_dir"] == f"{proj}/_bmad-output/psm-validate", res.stdout)


def test_missing_psm_keys_get_defaults():
    proj = make_project(BARE_CONFIG)  # tak ada key psm, tak ada user.yaml
    res = run(proj)
    check("default: exit 0", res.returncode == 0, res.stderr)
    data = json.loads(res.stdout)
    check("default: target versions kanonik", data["psm_target_versions"] == "1.7.8,8.1,9.1", res.stdout)
    check("default: tag map kanonik", data["psm_flashlight_tag_map"] == "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx", res.stdout)
    check("default: flashlight orchestrator kanonik", data["psm_flashlight_orchestrator"] == "auto", res.stdout)
    check("default: flashlight db_image kanonik", data["psm_flashlight_db_image"] == "mariadb:lts", res.stdout)
    check("default: flashlight ps_domain kanonik", data["psm_flashlight_ps_domain"] == "localhost:8000", res.stdout)
    check("default: flashlight startup_timeout kanonik", data["psm_flashlight_startup_timeout"] == "180", res.stdout)
    check("default: e2e_enabled kanonik", data["psm_e2e_enabled"] == "true", res.stdout)
    check("default: e2e_browsers kanonik (selaras DEFAULT_BROWSERS skrip)",
          data["psm_e2e_browsers"] == "chromium,firefox", res.stdout)
    check("default: e2e_slots kanonik (selaras DEFAULT_E2E_SLOTS ps-run-layer)",
          data["psm_e2e_slots"] == "6", res.stdout)
    check("default: e2e_warm_ttl kanonik (selaras DEFAULT_E2E_WARM_TTL ps-run-layer)",
          data["psm_e2e_warm_ttl"] == "60", res.stdout)
    check("default: e2e_browser_mode kanonik (selaras DEFAULT_E2E_BROWSER_MODE ps-run-layer)",
          data["psm_e2e_browser_mode"] == "isolated", res.stdout)
    check("default: incremental_classes kosong (mode bayangan saja)",
          data["psm_incremental_classes"] == "", res.stdout)
    check("default: e2e_canary kosong (= versi terbaru x chromium, dinormalisasi skrip)",
          data["psm_e2e_canary"] == "", res.stdout)
    check("default: reports_dir kanonik (diekspansi)",
          data["psm_reports_dir"] == f"{proj}/_bmad-output/psm-validate", res.stdout)
    check("default: communication_language kanonik", data["communication_language"] == "Indonesia", res.stdout)
    check("default: multistore_default kanonik tidak",
          data.get("psm_multistore_default") == "tidak", res.stdout)
    # Invarian yang menutup KELASNYA: tak satu pun nilai boleh membawa token keluar dari
    # sini, apa pun key-nya — termasuk key path yang ditambahkan nanti.
    leaked = [k for k, v in data.items() if isinstance(v, str) and "{project-root}" in v]
    check("tak ada key yang membocorkan token {project-root} ke titik pakai",
          leaked == [], f"bocor: {leaked}")


def test_layers():
    """config.user.toml > custom/config.toml > config.toml, per key."""
    proj = make_project(
        FULL_CONFIG + 'communication_language = "French"\npsm_language_guard_words = "xx"\n',
        user='[modules.psm]\ncommunication_language = "English"\npsm_language_guard_words = "aa, bb"\n',
        custom='[modules.psm]\ncommunication_language = "Spanish"\npsm_e2e_slots = "3"\n')
    data = json.loads(run(proj).stdout)
    check("lapis: config.user.toml menang", data["communication_language"] == "English", data)
    check("lapis: custom/config.toml menang atas config.toml", data["psm_e2e_slots"] == "3", data)
    check("lapis: kata penjaga pribadi menang", data["psm_language_guard_words"] == "aa, bb", data)
    check("lapis: key lain tetap dari config.toml",
          data["psm_flashlight_tag_map"].endswith("9.1=9.1.4-nginx"), data)


def test_languages_separate():
    # Bahasa dokumen dan percakapan keluar apa adanya, tak saling menimpa.
    proj = make_project(FULL_CONFIG.replace('language = "English"', 'language = "Spanish"'), USER_CONFIG)
    data = json.loads(run(proj).stdout)
    check("bahasa: dokumen dari config.toml", data["document_output_language"] == "Spanish", data)
    check("bahasa: percakapan tetap terpisah", data["communication_language"] == "Indonesia", data)
    data = json.loads(run(make_project(BARE_CONFIG)).stdout)
    check("bahasa: default dokumen English", data["document_output_language"] == "English", data)


def test_legacy_section_warns():
    """Config 1.x yang belum dipindahkan tak berlaku diam-diam: JSON menandainya, --key menolak."""
    proj = make_project(FULL_CONFIG)
    check("legacy: tanpa config.yaml tak ada peringatan", run(proj).stderr.strip() == "", run(proj).stderr)
    (proj / "_bmad" / "config.yaml").write_text("bmb:\n  a: 1\n", encoding="utf-8")
    res = run(proj)
    data = json.loads(res.stdout)
    check("legacy: config.yaml milik modul lain diam, JSON tanpa field keadaan",
          "Warning" not in res.stderr and not {"legacy_config_pending", "warnings", "kb_seed"} & set(data),
          res.stderr + res.stdout)
    (proj / "_bmad" / "config.yaml").write_text("psm:\n  psm_e2e_slots: '2'\n", encoding="utf-8")
    res = run(proj)
    check("legacy: section psm tersisa -> exit 1, tanpa JSON default, perintah migrasi di stderr",
          res.returncode == 1 and res.stdout == "" and "migrate-config.py" in res.stderr,
          res.stdout + res.stderr)
    res = run(proj, "--graceful")
    data = json.loads(res.stdout)
    check("legacy + --graceful: exit 0, peringatan + perintah migrasi di stderr",
          res.returncode == 0 and "migrate-config.py" in res.stderr, res.stderr)
    check("legacy + --graceful: JSON membawa legacy_config_pending dan perintah migrasi di warnings",
          data.get("legacy_config_pending") is True
          and any("migrate-config.py" in w for w in data.get("warnings", [])), res.stdout)
    for extra in (("--key", "psm_target_versions"), ("--key", "psm_target_versions", "--graceful")):
        res = run(proj, *extra)
        check(f"legacy: {extra} -> exit 1, tanpa nilai di stdout, perintah migrasi di stderr",
              res.returncode == 1 and res.stdout == "" and "migrate-config.py" in res.stderr,
              res.stdout + res.stderr)


def test_unreadable_config_never_defaults():
    """Config yang ada tetapi rusak tak pernah diganti default, juga dengan --graceful."""
    proj = make_project("[modules.psm\npsm_target_versions = ")
    for extra in ((), ("--graceful",), ("--key", "psm_target_versions")):
        res = run(proj, *extra)
        check(f"rusak {extra}: exit 1, stdout kosong, sebabnya di stderr",
              res.returncode == 1 and res.stdout == "" and "tak terbaca" in res.stderr
              and "config.toml" in res.stderr, res.stdout + res.stderr)
    check("rusak: knowledge base tak disentuh", not (proj / "_bmad" / "psm").exists())
    (proj / "_bmad" / "config.toml").unlink()  # skrip BMad ada, config belum: belum disiapkan
    res = run(proj, "--graceful")
    check("config.toml absen + --graceful -> config_missing, bukan galat",
          res.returncode == 0 and json.loads(res.stdout).get("config_missing") is True, res.stderr)
    check("config.toml absen tanpa --graceful -> exit 1", run(proj).returncode == 1)


def test_kb_seeded_once():
    """Project yang belum punya catatan bibit diisi sekali; file yang ada tak ditimpa."""
    seeds = sorted(p.relative_to(RESOLVER.parent / "kb-seed").as_posix()
                   for p in (RESOLVER.parent / "kb-seed").rglob("*.md"))
    proj = make_project(FULL_CONFIG)
    memory = proj / "_bmad" / "psm" / "memory"
    (memory / "tech").mkdir(parents=True)
    (memory / "tech" / "hooks.md").write_text("catatan project\n", encoding="utf-8")
    (memory / "projects").mkdir()
    (memory / "projects" / "modul.md").write_text("profil\n", encoding="utf-8")
    res = run(proj)
    data = json.loads(res.stdout)
    seed = data.get("kb_seed") or {}
    check("kb: run pertama mengisi dan melaporkannya di JSON",
          res.returncode == 0 and seed.get("status") == "seeded" and seed.get("added") == len(seeds) - 1
          and seed.get("local") == ["tech/hooks.md"] and seed.get("memory") == str(memory),
          res.stdout + res.stderr)
    check("kb: semua file bibit ada, file project tak ditimpa, projects/ utuh",
          all((memory / rel).is_file() for rel in seeds)
          and (memory / "tech" / "hooks.md").read_text(encoding="utf-8") == "catatan project\n"
          and (memory / "projects" / "modul.md").read_text(encoding="utf-8") == "profil\n")
    check("kb: setelan tetap keluar utuh di run yang mengisi",
          data["psm_target_versions"] == "1.7.8,8.1,9.1" and "warnings" not in data, res.stdout)
    (memory / "tech" / "persistence.md").unlink()
    res = run(proj)
    check("kb: run berikutnya diam (sekali per project), file yang dihapus tak diisi ulang di sini",
          res.returncode == 0 and "kb_seed" not in json.loads(res.stdout) and res.stderr == ""
          and not (memory / "tech" / "persistence.md").exists(), res.stdout + res.stderr)

    proj = make_project(FULL_CONFIG)
    res = run(proj, "--key", "psm_target_versions")
    check("kb: mode --key ikut mengisi; stdout tetap satu nilai, laporannya di stderr",
          res.returncode == 0 and res.stdout.strip() == "1.7.8,8.1,9.1"
          and "Knowledge base diisi" in res.stderr
          and (proj / "_bmad" / "psm" / "memory" / ".seed-manifest.json").is_file(), res.stdout + res.stderr)

    proj = make_project(FULL_CONFIG)
    (proj / "_bmad" / "psm").mkdir()
    (proj / "_bmad" / "psm" / "memory").write_text("bukan folder\n", encoding="utf-8")
    res = run(proj)
    seed = json.loads(res.stdout).get("kb_seed") or {}
    check("kb: gagal mengisi tak menggagalkan resolve; sebab dan perintah ulang di JSON",
          res.returncode == 0 and seed.get("status") == "failed" and seed.get("error")
          and "seed-kb.py" in seed.get("retry", "") and "gagal diisi" in res.stderr
          and json.loads(res.stdout)["psm_target_versions"] == "1.7.8,8.1,9.1", res.stdout + res.stderr)
    res = run(proj, "--key", "psm_target_versions")
    check("kb: gagal di mode --key -> nilai tetap keluar, peringatan di stderr",
          res.returncode == 0 and res.stdout.strip() == "1.7.8,8.1,9.1" and "gagal diisi" in res.stderr,
          res.stdout + res.stderr)

    tmp = Path(tempfile.mkdtemp())  # tanpa _bmad/: tak ada yang dibuat
    res = run(tmp, "--graceful")
    check("kb: BMad belum disiapkan -> tak mengisi, tak membuat _bmad/",
          res.returncode == 0 and "kb_seed" not in json.loads(res.stdout) and not (tmp / "_bmad").exists(),
          res.stdout)

    proj = make_project(FULL_CONFIG)  # resolver tanpa seed-kb.py di sebelahnya (salinan lama)
    alone = Path(tempfile.mkdtemp()) / "resolve-psm-config.py"
    shutil.copy2(RESOLVER, alone)
    res = subprocess.run([sys.executable, str(alone), "--project-root", str(proj)],
                         capture_output=True, text=True)
    check("kb: tanpa seed-kb.py di sebelah resolver -> resolve biasa, tak ada yang ditulis",
          res.returncode == 0 and "kb_seed" not in json.loads(res.stdout)
          and not (proj / "_bmad" / "psm").exists(), res.stdout + res.stderr)


def test_single_key():
    proj = make_project(FULL_CONFIG, USER_CONFIG)
    res = run(proj, "--key", "psm_target_versions")
    check("key: exit 0", res.returncode == 0, res.stderr)
    check("key: nilai tunggal", res.stdout.strip() == "1.7.8,8.1,9.1", res.stdout)


def test_unknown_key_errors():
    proj = make_project(FULL_CONFIG)
    res = run(proj, "--key", "nonexistent")
    check("key: unknown -> exit 1", res.returncode == 1, res.stdout)


def test_missing_config_errors():
    tmp = Path(tempfile.mkdtemp())  # tak ada _bmad/ sama sekali
    res = run(tmp)
    check("missing: exit non-zero", res.returncode != 0, res.stdout)
    check("missing: pesan ke stderr", "config" in res.stderr.lower(), res.stderr)


def test_graceful_missing_config():
    tmp = Path(tempfile.mkdtemp())  # tak ada _bmad/ sama sekali
    res = run(tmp, "--graceful")
    check("graceful: exit 0", res.returncode == 0, res.stderr)
    data = json.loads(res.stdout)
    check("graceful: config_missing true", data.get("config_missing") is True, res.stdout)
    check("graceful: default kanonik terisi", data["psm_target_versions"] == "1.7.8,8.1,9.1", res.stdout)
    check("graceful: comm_lang default", data["communication_language"] == "Indonesia", res.stdout)


def test_graceful_present_config():
    proj = make_project(FULL_CONFIG, USER_CONFIG)
    res = run(proj, "--graceful")
    check("graceful+present: exit 0", res.returncode == 0, res.stderr)
    data = json.loads(res.stdout)
    check("graceful+present: config_missing false", data.get("config_missing") is False, res.stdout)


def test_e2e_config_override():
    """Key psm_e2e_* di config menang atas default kanonik."""
    override = '[modules.psm]\npsm_e2e_enabled = "false"\npsm_e2e_browsers = "chromium"\n'
    proj = make_project(override)
    res = run(proj)
    data = json.loads(res.stdout)
    check("e2e override: enabled=false menang", data["psm_e2e_enabled"] == "false", res.stdout)
    check("e2e override: browsers=chromium menang", data["psm_e2e_browsers"] == "chromium", res.stdout)


def test_e2e_extra_modules_absolute():
    """psm_e2e_extra_modules: relatif -> absolut thd root project; absolut & {project-root} utuh;
    kosong tetap kosong (ps-e2e-run/plan jalan dgn cwd apa pun; relatif = mount compose kosong)."""
    cfg = ('[modules.psm]\npsm_e2e_extra_modules = '
           '"../bankwire/modules/bankwire, /abs/x ,{project-root}/vendor/y"\n')
    proj = make_project(cfg)
    res = run(proj)
    data = json.loads(res.stdout)
    want = ",".join([str(proj / "../bankwire/modules/bankwire"), "/abs/x", f"{proj}/vendor/y"])
    check("extra modules: relatif jadi absolut thd root project, spasi dibuang",
          data["psm_e2e_extra_modules"] == want, res.stdout)
    proj = make_project(BARE_CONFIG)
    data = json.loads(run(proj).stdout)
    check("extra modules: default kosong", data["psm_e2e_extra_modules"] == "", str(data))


def multistore_config(raw_value: str) -> str:
    """config.toml dengan psm_multistore_default bernilai literal TOML `raw_value`."""
    return f"[modules.psm]\npsm_multistore_default = {raw_value}\n"


def test_multistore_default_normalized():
    """psm_multistore_default dinormalisasi ke ya|tidak; resolver satu-satunya penjaga
    (jawaban setup tersimpan apa adanya; suntingan tangan bisa jadi bool/int)."""
    cases = (
        ('"ya"', "ya", False),
        ('"Ya"', "ya", False),
        ('" TIDAK "', "tidak", False),
        ("true", "ya", False),       # bool TOML
        ("false", "tidak", False),
        ('"yes"', "ya", False),
        ('"no"', "tidak", False),
        ('"Ya."', "ya", False),      # tanda baca di ujung dibuang (aturan jawaban skill)
        ('"nggak"', "tidak", False),  # kosakata jawaban skill
        ('"gak"', "tidak", False),
        ("1", "ya", False),          # int TOML
        ("0", "tidak", False),
        ('"maybe"', "tidak", True),  # tak dikenal -> tidak + satu peringatan stderr
    )
    for raw, expected, warns in cases:
        proj = make_project(multistore_config(raw))
        res = run(proj)
        check(f"multistore {raw}: exit 0", res.returncode == 0, res.stderr)
        try:
            value = json.loads(res.stdout).get("psm_multistore_default")
        except json.JSONDecodeError:
            value = None
        check(f"multistore {raw} -> {expected}", value == expected, res.stdout)
        warn_lines = [ln for ln in res.stderr.splitlines() if "psm_multistore_default" in ln]
        check(f"multistore {raw}: peringatan stderr {'satu' if warns else 'tak ada'}",
              len(warn_lines) == (1 if warns else 0), res.stderr)
        listed = [w for w in json.loads(res.stdout).get("warnings", []) if "psm_multistore_default" in w]
        check(f"multistore {raw}: warnings di JSON {'memuatnya' if warns else 'tak ada'}",
              len(listed) == (1 if warns else 0) and (not warns or "'maybe'" in listed[0]), res.stdout)
        res_key = run(proj, "--key", "psm_multistore_default")
        check(f"multistore {raw} via --key: exit 0", res_key.returncode == 0, res_key.stderr)
        check(f"multistore {raw} via --key -> {expected}",
              res_key.stdout.strip() == expected, res_key.stdout)
        key_warns = [ln for ln in res_key.stderr.splitlines() if "psm_multistore_default" in ln]
        check(f"multistore {raw} via --key: peringatan stderr {'satu' if warns else 'tak ada'}",
              len(key_warns) == (1 if warns else 0), res_key.stderr)
    res = run(make_project(multistore_config('"maybe"')), "--key", "psm_target_versions")
    check("multistore tak dikenal: --key key lain tanpa peringatan",
          res.returncode == 0 and "psm_multistore_default" not in res.stderr, res.stderr)
    res = run(make_project(BARE_CONFIG), "--key", "psm_multistore_default")
    check("multistore absen via --key -> tidak",
          res.returncode == 0 and res.stdout.strip() == "tidak", res.stdout + res.stderr)


def test_defaults_sync_record():
    """Anti-drift: bmod.toml (yang di-seed `bmad setup`) dan resolver mendeklarasikan default yang
    sama. Key yang hanya ada di satu sisi tak pernah di-seed, atau di-seed tanpa pembaca."""
    spec = importlib.util.spec_from_file_location("resolve_psm_config", RESOLVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    record = tomllib.loads(RECORD.read_text(encoding="utf-8"))["bmod"]
    asked = {q["key"]: q["default"] for q in record["config_questions"]}
    languages = {k: v for k, v in asked.items() if k in mod.LANGUAGE_DEFAULTS}
    settings = {k: v for k, v in asked.items() if k not in mod.LANGUAGE_DEFAULTS}
    seeded = record["config_defaults"]
    check("drift: satu setelan tak sekaligus default diam-diam dan pertanyaan",
          not set(seeded) & set(settings), str(set(seeded) & set(settings)))
    check("drift: config_defaults + pertanyaan psm_* == PSM_DEFAULTS", {**seeded, **settings} == mod.PSM_DEFAULTS,
          str(set({**seeded, **settings}.items()) ^ set(mod.PSM_DEFAULTS.items())))
    check("drift: pertanyaan bahasa == LANGUAGE_DEFAULTS", languages == mod.LANGUAGE_DEFAULTS, str(languages))
    check("drift: pertanyaan setup == ASKED_KEYS, urutan sama (bahasa lebih dulu)",
          tuple(asked) == mod.ASKED_KEYS and mod.ASKED_KEYS[:2] == tuple(mod.LANGUAGE_DEFAULTS), str(list(asked)))
    check("setup: enam setelan project ditanyakan", len(settings) == 6, str(sorted(settings)))


def test_skills_state_language_rule():
    """Setiap skill psm menyatakan aturan bahasa: percakapan dari `communication_language`,
    dokumen dari `document_output_language`, dan pesan commit ikut bahasa dokumen. Skill yang
    kehilangan kalimat itu diam-diam mengikuti bahasa SKILL.md-nya sendiri."""
    skills = sorted(RECORD.parent.parent.glob("psm-*/SKILL.md"))
    check("bahasa: skill psm ditemukan", len(skills) >= 10, str(len(skills)))
    for skill in skills:
        text = skill.read_text(encoding="utf-8")
        name = skill.parent.name
        check(f"bahasa: {name} memuat kedua setelan",
              "communication_language" in text and "document_output_language" in text)
        check(f"bahasa: {name} menyebut pesan commit",
              "pesan commit" in text or "commit messages" in text)


def test_skills_read_project_index():
    """Pengetahuan khusus project hanya ditemukan lewat `project-index.md`. Skill psm yang merancang,
    mengubah, atau menilai module harus membacanya; psm-module-context hanya mencatat konteks module."""
    for skill in sorted(RECORD.parent.parent.glob("psm-*/SKILL.md")):
        name = skill.parent.name
        if name == "psm-module-context":
            continue
        texts = [skill.read_text(encoding="utf-8")]
        texts += [f.read_text(encoding="utf-8") for f in sorted((skill.parent / "references").glob("*.md"))]
        check(f"indeks project: {name} membaca project-index.md", any("project-index.md" in t for t in texts))


def main():
    for test in (
        test_full_config_all_keys,
        test_missing_psm_keys_get_defaults,
        test_e2e_extra_modules_absolute,
        test_layers,
        test_languages_separate,
        test_legacy_section_warns,
        test_unreadable_config_never_defaults,
        test_kb_seeded_once,
        test_single_key,
        test_unknown_key_errors,
        test_missing_config_errors,
        test_graceful_missing_config,
        test_graceful_present_config,
        test_e2e_config_override,
        test_multistore_default_normalized,
        test_defaults_sync_record,
        test_skills_state_language_rule,
        test_skills_read_project_index,
    ):
        print(f"{test.__name__}:")
        test()
    print()
    if _fail:
        print(f"{len(_fail)} gagal:")
        for f in _fail:
            print(f"  - {f}")
        sys.exit(1)
    print("semua lolos")
    sys.exit(0)


if __name__ == "__main__":
    main()
