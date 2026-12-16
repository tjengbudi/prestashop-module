#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""Unit test untuk resolve-psm-config.py — verifikasi resolve/overlay/default.

Jalankan: uv run scripts/tests/test-resolve-psm-config.py
Exit 0 = semua lolos, 1 = ada yang gagal.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RESOLVER = Path(__file__).resolve().parent.parent / "resolve-psm-config.py"

FULL_CONFIG = """\
document_output_language: English
psm:
  name: PrestaShop Module Builder
  psm_target_versions: 1.7.8,8.1,9.1
  psm_flashlight_tag_map: 1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.4-nginx
  psm_modules_dir: '{project-root}/modules'
  psm_reports_dir: '{project-root}/_bmad-output/psm-validate'
"""
# config.yaml tanpa key psm apa pun (memicu default kanonik)
BARE_CONFIG = """\
document_output_language: English
psm:
  name: PrestaShop Module Builder
"""
USER_CONFIG = """\
user_name: Budi
communication_language: Indonesia
"""

_failures = []


def make_project(config_yaml: str, user_yaml: str | None = None) -> Path:
    """Bikin tmpdir dengan _bmad/config.yaml (+ optional config.user.yaml)."""
    tmp = Path(tempfile.mkdtemp())
    bmad = tmp / "_bmad"
    bmad.mkdir()
    (bmad / "config.yaml").write_text(config_yaml, encoding="utf-8")
    if user_yaml is not None:
        (bmad / "config.user.yaml").write_text(user_yaml, encoding="utf-8")
    return tmp


def run(project_root: Path, *extra) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["uv", "run", str(RESOLVER), "--project-root", str(project_root), *extra],
        capture_output=True,
        text=True,
    )


def check(name: str, cond: bool, detail: str = ""):
    if cond:
        print(f"  ok: {name}")
    else:
        _failures.append(f"{name} — {detail}")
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


def test_user_overlay_wins():
    user = "user_name: Budi\ncommunication_language: English\n"
    proj = make_project(FULL_CONFIG, user)
    res = run(proj)
    data = json.loads(res.stdout)
    check("overlay: user comm_lang menang", data["communication_language"] == "English", res.stdout)
    check("overlay: user_name terisi", data["user_name"] == "Budi", res.stdout)
    check("default: psm_language_guard_words kosong (tak ada penjaga)",
          data["psm_language_guard_words"] == "", res.stdout)
    user2 = user + "psm_language_guard_words: 'aa, bb'\n"
    proj2 = make_project(FULL_CONFIG.replace("psm:\n", "psm:\n  psm_language_guard_words: 'xx'\n", 1), user2)
    res2 = run(proj2)
    data2 = json.loads(res2.stdout)
    check("overlay: psm_language_guard_words dari config.user.yaml menang atas section psm",
          data2["psm_language_guard_words"] == "aa, bb", res2.stdout)


def test_document_language_separate():
    # Bahasa dokumen hidup di root config.yaml, terpisah dari bahasa percakapan di
    # config.user.yaml — keduanya harus keluar apa adanya, tak saling menimpa.
    cfg = FULL_CONFIG.replace("document_output_language: English", "document_output_language: Spanish")
    proj = make_project(cfg, "user_name: Budi\ncommunication_language: Indonesia\n")
    data = json.loads(run(proj).stdout)
    check("doc_lang: dari root config", data["document_output_language"] == "Spanish", data)
    check("doc_lang: comm_lang tetap terpisah", data["communication_language"] == "Indonesia", data)


def test_document_language_default():
    cfg = FULL_CONFIG.replace("document_output_language: English\n", "")
    data = json.loads(run(make_project(cfg)).stdout)
    check("doc_lang: default kanonik English", data["document_output_language"] == "English", data)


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
    """Key psm_e2e_* di config.yaml section psm menang atas default kanonik."""
    override = ("document_output_language: English\n"
                "psm:\n"
                "  name: PrestaShop Module Builder\n"
                "  psm_e2e_enabled: 'false'\n"
                "  psm_e2e_browsers: chromium\n")
    proj = make_project(override)
    res = run(proj)
    data = json.loads(res.stdout)
    check("e2e override: enabled=false menang", data["psm_e2e_enabled"] == "false", res.stdout)
    check("e2e override: browsers=chromium menang", data["psm_e2e_browsers"] == "chromium", res.stdout)


def test_e2e_extra_modules_absolute():
    """psm_e2e_extra_modules: relatif -> absolut thd root project; absolut & {project-root} utuh;
    kosong tetap kosong (ps-e2e-run/plan jalan dgn cwd apa pun; relatif = mount compose kosong)."""
    cfg = ("document_output_language: English\n"
           "psm:\n"
           "  name: PrestaShop Module Builder\n"
           "  psm_e2e_extra_modules: '../bankwire/modules/bankwire, /abs/x ,{project-root}/vendor/y'\n")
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
    """config.yaml dengan psm_multistore_default bernilai literal YAML `raw_value`."""
    return ("document_output_language: English\n"
            "psm:\n"
            "  name: PrestaShop Module Builder\n"
            f"  psm_multistore_default: {raw_value}\n")


def test_multistore_default_normalized():
    """psm_multistore_default dinormalisasi ke ya|tidak; resolver satu-satunya penjaga
    (jawaban setup tersimpan apa adanya; suntingan tangan bisa jadi bool/int YAML)."""
    cases = (
        ("ya", "ya", False),
        ("Ya", "ya", False),
        ("' TIDAK '", "tidak", False),
        ("true", "ya", False),       # bool YAML
        ("false", "tidak", False),   # bool YAML
        ("'yes'", "ya", False),      # string ber-kutip (suntingan tangan)
        ("'no'", "tidak", False),
        ("'Ya.'", "ya", False),      # tanda baca di ujung dibuang (aturan jawaban skill)
        ("nggak", "tidak", False),   # kosakata jawaban skill
        ("gak", "tidak", False),
        ("1", "ya", False),          # int YAML
        ("0", "tidak", False),
        ("maybe", "tidak", True),    # tak dikenal -> tidak + satu peringatan stderr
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
        res_key = run(proj, "--key", "psm_multistore_default")
        check(f"multistore {raw} via --key: exit 0", res_key.returncode == 0, res_key.stderr)
        check(f"multistore {raw} via --key -> {expected}",
              res_key.stdout.strip() == expected, res_key.stdout)
        key_warns = [ln for ln in res_key.stderr.splitlines() if "psm_multistore_default" in ln]
        check(f"multistore {raw} via --key: peringatan stderr {'satu' if warns else 'tak ada'}",
              len(key_warns) == (1 if warns else 0), res_key.stderr)
    res = run(make_project(multistore_config("maybe")), "--key", "psm_target_versions")
    check("multistore tak dikenal: --key key lain tanpa peringatan",
          res.returncode == 0 and "psm_multistore_default" not in res.stderr, res.stderr)
    res = run(make_project(BARE_CONFIG), "--key", "psm_multistore_default")
    check("multistore absen via --key -> tidak",
          res.returncode == 0 and res.stdout.strip() == "tidak", res.stdout + res.stderr)


def test_defaults_sync_module_yaml():
    """Anti-drift: default bersama PSM_DEFAULTS harus identik dengan assets/module.yaml.

    Dua file mendeklarasikan default yang sama (resolver untuk runtime, module.yaml
    untuk prompt setup); divergensi harus menggagalkan test, bukan muncul di runtime.
    """
    import importlib.util
    import yaml

    spec = importlib.util.spec_from_file_location("resolve_psm_config", RESOLVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    module_yaml_path = Path(__file__).resolve().parent.parent.parent / "assets" / "module.yaml"
    module_yaml = yaml.safe_load(module_yaml_path.read_text(encoding="utf-8"))
    shared = {k: v["default"] for k, v in module_yaml.items()
              if isinstance(v, dict) and "default" in v}
    check("drift: ada key bersama untuk dibandingkan", len(shared) >= 4, str(sorted(shared)))
    for key, default in sorted(shared.items()):
        check(f"drift: {key} selaras PSM_DEFAULTS",
              key in mod.PSM_DEFAULTS and mod.PSM_DEFAULTS[key] == default,
              f"module.yaml={default!r} vs PSM_DEFAULTS={mod.PSM_DEFAULTS.get(key)!r}")


def main():
    for test in (
        test_full_config_all_keys,
        test_missing_psm_keys_get_defaults,
        test_e2e_extra_modules_absolute,
        test_user_overlay_wins,
        test_document_language_separate,
        test_document_language_default,
        test_single_key,
        test_unknown_key_errors,
        test_missing_config_errors,
        test_graceful_missing_config,
        test_graceful_present_config,
        test_e2e_config_override,
        test_multistore_default_normalized,
        test_defaults_sync_module_yaml,
    ):
        print(f"{test.__name__}:")
        test()
    print()
    if _failures:
        print(f"{len(_failures)} gagal:")
        for f in _failures:
            print(f"  - {f}")
        sys.exit(1)
    print("semua lolos")
    sys.exit(0)


if __name__ == "__main__":
    main()
