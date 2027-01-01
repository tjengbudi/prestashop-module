#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Resolve config psm untuk keluarga skill psm-* -> JSON di stdout.

Membaca `[modules.psm]` yang sudah digabung `_bmad/scripts/resolve_config.py` (BMad v7) dari
`_bmad/config.toml`, `_bmad/custom/config.toml`, dan `_bmad/custom/config.user.toml` — termasuk
fallback worktree dan workspace luar — lalu menerapkan default kanonik, menormalkan nilai, dan
mengekspansi `{project-root}`. Skill cukup membaca JSON-nya, tak mem-parse file config sendiri.

Di samping setelan, JSON memuat field berikut hanya saat ada yang perlu diketahui pemanggil:
- `config_missing`         (dengan --graceful) BMad belum disiapkan; nilai = default;
- `legacy_config_pending`  (dengan --graceful) config psm 1.x masih di `_bmad/config.yaml` dan
                           belum berlaku; tanpa --graceful keadaan ini exit 1;
- `warnings`               daftar kalimat: nilai yang dinormalkan paksa, config lama tertinggal;
- `kb_seed`                knowledge base baru saja diisi dari bibit module (atau gagal diisi).

Knowledge base: project yang belum punya catatan bibit (`_bmad/psm/memory/.seed-manifest.json`)
diisi sekali lewat `seed-kb.py` di sebelah skrip ini. Resolver dipilih sebagai tempatnya karena
setiap skill psm menjalankannya saat aktivasi; tanpa ini project yang baru dipasang bekerja tanpa
knowledge base sampai seseorang ingat mengisinya. File yang sudah ada tak pernah ditimpa, dan
kegagalan mengisi tak menggagalkan resolve.

Pemakaian:
  uv run resolve-psm-config.py --project-root /abs/path/to/project
  uv run resolve-psm-config.py --project-root ... --key psm_target_versions

Exit: 0 selesai; 1 config BMad tak ada (tanpa --graceful) atau tak terbaca, config psm lama
belum dipindah (tanpa --graceful, atau mode --key), atau key tak dikenal; 2 argumen salah.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# Default kanonik keluarga psm — dipakai bila key absen dari config.
# Satu sumber kebenaran; `[bmod.config_defaults]` plus pertanyaan `psm_*` di bmod.toml dijaga
# identik oleh test (setelan yang biasanya beda per project ditanyakan setup, sisanya diisi diam-diam).
PSM_DEFAULTS = {
    "psm_target_versions": "1.7.8,8.1,9.1",
    "psm_flashlight_tag_map": "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx",
    # Setelan docker flashlight — dikenali langsung oleh psm-validate; override lewat
    # `[modules.psm]` di _bmad/custom/config.toml. Flashlight = web-tier saja (butuh DB terpisah), jadi
    # skrip uji membangun DB+flashlight berpasangan; nilai di bawah menyetel caranya.
    "psm_flashlight_orchestrator": "auto",        # auto | compose | manual
    "psm_flashlight_db_image": "mariadb:lts",     # image server DB untuk flashlight
    "psm_flashlight_ps_domain": "localhost:8000",  # PS_DOMAIN container; Lapis 4 pakai host-nya, port mengambang (bebas-bind)
    "psm_flashlight_startup_timeout": "180",      # maks detik tunggu container healthy
    # Resource limits of the two test containers (ps = flashlight web tier, db = its database).
    # Memory: a size with unit (2g, 512m); swap is pinned to the same value. CPUs: a number
    # (2, 1.5). Empty or 0 = no limit. Read by ps-flashlight-run.py (DEFAULT_CONTAINER_LIMITS).
    "psm_flashlight_ps_memory": "2g",
    "psm_flashlight_ps_cpus": "2",
    "psm_flashlight_db_memory": "1g",
    "psm_flashlight_db_cpus": "1",
    # Setelan Lapis 4 (browser E2E) psm-validate — dikonsumsi ps-e2e-run.py; base URL
    # memakai ulang HOST psm_flashlight_ps_domain (port dipilih dinamis). Selaras DEFAULT_BROWSERS.
    "psm_e2e_enabled": "true",                    # gerbang Lapis 4; "false" utk melewati
    "psm_e2e_browsers": "chromium,firefox",       # engine Playwright dipisah koma
    # Cap slot Lapis 4 SEDAEMON (ps-run-layer.py --slots): jumlah label psm.slots semua
    # container E2E yang jalan di daemon Docker, lintas run/sesi. Bilangan bulat >= 1.
    "psm_e2e_slots": "6",
    # Minutes a queued Layer 4 cell waits while other runs hold every slot, before it is recorded
    # as `no-slots`. Whole number >= 1. Read by ps-run-layer.py (DEFAULT_E2E_SLOT_WAIT).
    "psm_e2e_slot_wait": "60",
    # Sel canary tier 0 `<versi>:<browser>`. Kosong = versi target terbaru x chromium (browser
    # terkonfigurasi pertama bila chromium tak dikonfigurasi). Dinormalisasi satu pemilik:
    # ps-flashlight-run.normalize_canary (salah bentuk = exit 2, apa pun psm_e2e_enabled).
    "psm_e2e_canary": "",
    # Menit idle sebelum keeper container warm (CAP-5, fix-loop interaktif) membongkar dirinya.
    # Bilangan bulat >= 1; dipetakan ps-run-layer ke --warm-ttl keeper (selaras DEFAULT_E2E_WARM_TTL).
    "psm_e2e_warm_ttl": "60",
    # Mode browser Lapis 4: `isolated` = satu container per sel (versi, browser), sel serentak
    # di bawah psm_e2e_slots (default); `shared` = mode CAP-7 lama, browser satu versi berbagi
    # satu toko (snapshot/lock/barrier + konfirmasi sekuensial). Selaras DEFAULT_E2E_BROWSER_MODE.
    "psm_e2e_browser_mode": "isolated",
    # Containers per Layer 4 cell (isolated mode): `auto` = split a long cell over the free part of
    # psm_e2e_slots, or a whole number >= 1; 1 = never split. Read by ps-run-layer.py.
    "psm_e2e_shards": "auto",
    # Memory limit of one Layer 4 browser container; same form as psm_flashlight_ps_memory.
    "psm_e2e_browser_memory": "4g",
    # Module PENDAMPING Lapis 4 (prasyarat runtime module yang diuji, mis. bankwire bagi module
    # konfirmasi pembayaran): folder module dipisah koma, relatif terhadap root project atau
    # absolut (root checkout ber-`modules/<nama>` diterima). ps-e2e-run me-mount & meng-install
    # tiap folder SEBELUM module yang diuji; spec `requires_modules`/`absent_modules` disaring
    # terhadap yang benar-benar ter-install, dan sidik pendamping ikut kesegaran bukti E2E.
    # Kosong = tanpa pendamping (perilaku lama).
    "psm_e2e_extra_modules": "",
    # Kelas perubahan (psm-validate assets/change-classes.json: css-js, tpl) yang boleh
    # melewati rerun Lapis 2/5 di mode harian. Kosong = mode bayangan saja (plan mencatat apa
    # yang AKAN dipakai ulang, run tetap penuh). Nyalakan per kelas setelah shadow_summary
    # agregat menunjukkan ready_to_enable. Tak pernah berlaku di mode rilis.
    "psm_incremental_classes": "",
    # Default dukungan multistore untuk module yang belum punya keputusan `multistore=` di
    # psm:keputusan (keputusan module selalu menang). Dinormalisasi ke ya|tidak oleh
    # normalize_multistore, karena suntingan tangan bisa berupa bool/int.
    "psm_multistore_default": "tidak",
    # Penjaga bahasa omp (write-agent-rules.py -> .omp/rules/psm-language-guard.md): kata penanda
    # bahasa/dialek yang TIDAK diminta, dipisah koma. Kosong = tak ada penjaga. Isinya milik
    # pengguna (skill tak memuat daftar kata bahasa apa pun). Tak ditanyakan saat setup; tulis di
    # `[modules.psm]` pada _bmad/custom/config.user.toml (pribadi, menang atas file lain).
    "psm_language_guard_words": "",
    "psm_modules_dir": "{project-root}/modules",
    "psm_reports_dir": "{project-root}/_bmad-output/psm-validate",
}
LANGUAGE_DEFAULTS = {
    "communication_language": "Indonesia",
    # Bahasa dokumen/artefak — terpisah dari bahasa percakapan.
    "document_output_language": "English",
}
DEFAULTS = {**PSM_DEFAULTS, **LANGUAGE_DEFAULTS}
# Setelan yang ditanyakan `bmad setup` (`[[bmod.config_questions]]` di bmod.toml, urutan sama; test
# menjaga keduanya identik). Sisanya diisi diam-diam dari `[bmod.config_defaults]`. migrate-config.py
# memindahkan jawaban lama untuk key ini walau sama dengan default, supaya tak ditanyakan ulang.
ASKED_KEYS = ("communication_language", "document_output_language", "psm_target_versions",
              "psm_modules_dir", "psm_multistore_default", "psm_e2e_enabled", "psm_e2e_browsers",
              "psm_reports_dir")


class ConfigError(Exception):
    """Config psm tak bisa di-resolve."""


class ConfigMissing(ConfigError):
    """BMad v7 belum disiapkan di project ini."""


class ConfigUnreadable(ConfigError):
    """Config BMad ada tetapi tak terbaca. Tak pernah diganti default: setelan project yang
    hilang diam-diam (versi target, bahasa) lebih mahal daripada berhenti."""


def read_psm_table(project_root: Path) -> dict:
    """`[modules.psm]` gabungan semua lapis config. {} bila tabelnya belum ada."""
    script = project_root / "_bmad" / "scripts" / "resolve_config.py"
    config = project_root / "_bmad" / "config.toml"
    for needed in (script, config):
        if not needed.is_file():
            raise ConfigMissing(f"config BMad tak ditemukan: {needed} (jalankan `/bmad setup`)")
    cp = subprocess.run([sys.executable, str(script), "--project-root", str(project_root),
                         "--key", "modules.psm"], capture_output=True, text=True)
    if cp.returncode != 0:
        raise ConfigUnreadable(f"config BMad tak terbaca: {cp.stderr.strip() or cp.stdout.strip()}")
    try:
        table = json.loads(cp.stdout).get("modules.psm")
    except (ValueError, AttributeError) as error:
        raise ConfigUnreadable(f"keluaran {script} bukan JSON yang dikenal: {error}") from None
    return table if isinstance(table, dict) else {}


def legacy_section_left(project_root: Path) -> bool:
    """Config psm format lama masih menunggu dipindahkan migrate-config.py."""
    old = project_root / "_bmad" / "config.yaml"
    return old.is_file() and re.search(
        r"^psm:", old.read_text(encoding="utf-8", errors="replace"), re.M) is not None


_MULTISTORE_YA = {"ya", "iya", "yes", "y", "true", "1"}
_MULTISTORE_TIDAK = {"tidak", "nggak", "gak", "no", "n", "false", "0"}


def parse_multistore(value) -> str | None:
    """psm_multistore_default -> `ya`/`tidak`, atau None bila nilainya tak dikenal.

    bool -> ya/tidak; int/string di-str-kan, di-trim, di-lowercase, tanda baca ujung dibuang, lalu
    dipetakan (kosakata selaras aturan jawaban psm-develop).
    """
    if isinstance(value, bool):
        return "ya" if value else "tidak"
    text = str(value).strip().lower().rstrip(".,!?;:")
    if text in _MULTISTORE_YA:
        return "ya"
    if text in _MULTISTORE_TIDAK:
        return "tidak"
    return None


def multistore_warning(value) -> str:
    return f"psm_multistore_default tak dikenal: {value!r} -> 'tidak' (pakai ya/tidak)"


def normalize_multistore(value, warn: bool = True) -> str:
    """Normalisasi psm_multistore_default ke `ya`/`tidak` (resolver = satu-satunya penjaga).

    Nilai tak dikenal -> `tidak` + satu baris peringatan stderr bila `warn` (exit tetap 0:
    default aman, bukan kegagalan).
    """
    parsed = parse_multistore(value)
    if parsed is None and warn:
        print(f"Warning: {multistore_warning(value)}", file=sys.stderr)
    return parsed or "tidak"


def expand_project_root(resolved: dict, project_root: Path) -> dict:
    """Ekspansi `{project-root}` SEBELUM nilai meninggalkan resolver.

    File config menyimpan bentuk ber-token (portabel antar-mesin), tapi yang keluar dari
    sini dipakai LANGSUNG sebagai argumen CLI (--reports-dir, -o, --screenshot-dir), dan
    token yang lolos ke titik pakai tak pernah ditolak siapa pun: ps-plan-layers exit 0
    sambil melihat folder harfiah `{project-root}/...`, melaporkan "file lapis belum ada"
    dengan percaya diri, lalu setiap lapis mahal dijalankan ulang; mkdir(parents=True)
    bahkan membuat pohon sampah.
    """
    root = str(project_root)
    return {k: (v.replace("{project-root}", root) if isinstance(v, str) else v)
            for k, v in resolved.items()}


def absolutize_path_list(value, project_root: Path) -> str:
    """Daftar path dipisah koma -> path absolut (relatif = terhadap root project), dipisah koma.

    Pemakai nilainya (ps-e2e-run, ps-plan-layers, ps-aggregate) jalan dengan cwd apa pun, dan
    path relatif yang lolos ke bind mount compose di-resolve Docker terhadap folder file compose
    (mount kosong, module pendamping tak pernah ter-install). Daftar TOML juga diterima."""
    items = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    out = []
    for item in items:
        item = str(item).strip()
        if item:
            path = Path(item).expanduser()
            out.append(str(path if path.is_absolute() else (project_root / path)))
    return ",".join(out)


def resolve(project_root: Path, graceful: bool = False, warn_ms_default: bool = True) -> dict:
    """Config psm dengan default diterapkan, plus field keadaan (lihat docstring modul).

    graceful: BMad belum disiapkan -> default penuh ber-`config_missing: true`, bukan
    ConfigMissing. Config yang ada tetapi tak terbaca tetap ConfigUnreadable.
    """
    config_missing, warnings = False, []
    try:
        table = read_psm_table(project_root)
    except ConfigMissing:
        if not graceful:
            raise
        table, config_missing = {}, True
    legacy = legacy_section_left(project_root)
    if legacy:
        warnings.append(
            "config psm lama masih di _bmad/config.yaml dan belum berlaku. Pindahkan: uv run "
            f"{Path(__file__).resolve().parent / 'migrate-config.py'} --project-root {project_root}")
        print(f"Warning: {warnings[-1]}", file=sys.stderr)

    resolved = {key: table.get(key, default) for key, default in DEFAULTS.items()}
    if parse_multistore(resolved["psm_multistore_default"]) is None:
        warnings.append(multistore_warning(resolved["psm_multistore_default"]))
    resolved["psm_multistore_default"] = normalize_multistore(
        resolved["psm_multistore_default"], warn=warn_ms_default)
    resolved = expand_project_root(resolved, project_root)
    resolved["psm_e2e_extra_modules"] = absolutize_path_list(
        resolved["psm_e2e_extra_modules"], project_root)
    if graceful:
        resolved["config_missing"] = config_missing
    if legacy:
        resolved["legacy_config_pending"] = True
    if warnings:
        resolved["warnings"] = warnings
    return resolved


def seed_kb_once(project_root: Path) -> dict | None:
    """Isi knowledge base dari bibit bila project belum pernah menerimanya.

    None = tak ada yang dilakukan (sudah pernah diisi, atau seed-kb.py/bibit tak ada di sebelah
    skrip ini). Selain itu laporan ringkas; kegagalan dilaporkan, tak dilempar.
    """
    seeder = Path(__file__).resolve().parent / "seed-kb.py"
    memory = project_root / "_bmad" / "psm" / "memory"
    if (memory / ".seed-manifest.json").exists() or not seeder.is_file() \
            or not (seeder.parent / "kb-seed").is_dir():
        return None
    cp = subprocess.run([sys.executable, str(seeder), "--project-root", str(project_root)],
                        capture_output=True, text=True)
    try:
        if cp.returncode != 0:
            raise ValueError(cp.stderr.strip() or f"seed-kb.py exit {cp.returncode}")
        report = json.loads(cp.stdout)
        return {"status": "seeded", "added": len(report["added"]), "local": report["local"],
                "memory": report["memory"]}
    except (ValueError, KeyError, TypeError) as error:
        return {"status": "failed", "error": str(error),
                "retry": f"uv run {seeder} --project-root {project_root}"}


def main():
    parser = argparse.ArgumentParser(
        description="Resolve shared psm config -> JSON on stdout."
    )
    parser.add_argument(
        "--project-root",
        default=".",
        help="Root direktori project (berisi _bmad/). Default: cwd.",
    )
    parser.add_argument(
        "--key",
        help="Emit satu nilai key ini alih-alih seluruh objek JSON.",
    )
    parser.add_argument(
        "--graceful",
        action="store_true",
        help="Bila BMad belum disiapkan, emit default penuh + config_missing:true "
        "(exit 0) alih-alih exit 1. Config yang ada tetapi tak terbaca tetap exit 1.",
    )
    args = parser.parse_args()

    # Peringatan nilai multistore hanya bila nilai itu memang diminta (bukan --key lain).
    project_root = Path(args.project_root).resolve()
    try:
        resolved = resolve(project_root, graceful=args.graceful,
                           warn_ms_default=args.key in (None, "psm_multistore_default"))
    except ConfigError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    kb_seed = None if resolved.get("config_missing") else seed_kb_once(project_root)
    if resolved.get("legacy_config_pending") and (args.key or not args.graceful):
        # Nilai yang keluar sekarang adalah default, bukan setelan project (versi target, bahasa,
        # multistore): skill yang meneruskannya bekerja di luar yang dikonfigurasi. Hanya pemanggil
        # --graceful yang menerima JSON bertanda. Perintah migrasinya sudah dicetak resolve().
        print("Error: config psm lama belum dipindahkan; setelan project belum berlaku.",
              file=sys.stderr)
        sys.exit(1)

    if kb_seed and kb_seed["status"] == "failed":
        # Juga ke stderr: pemanggil yang mengalihkan stdout ke file tak melihat field JSON-nya.
        print(f"Warning: knowledge base gagal diisi dari bibit: {kb_seed['error']}", file=sys.stderr)

    if args.key:
        if kb_seed and kb_seed["status"] == "seeded":  # mode --key tak mencetak JSON
            print("Knowledge base diisi dari bibit module.", file=sys.stderr)
        if args.key not in resolved or args.key == "warnings":
            print(
                f"Error: key tak dikenal: {args.key} "
                f"(pilihan: {', '.join(k for k in resolved if k != 'warnings')})",
                file=sys.stderr,
            )
            sys.exit(1)
        value = resolved[args.key]
        print("" if value is None else value)
    else:
        if kb_seed:
            resolved["kb_seed"] = kb_seed
        print(json.dumps(resolved, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
