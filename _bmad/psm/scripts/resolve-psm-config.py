#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Resolve config psm untuk keluarga skill psm-* -> JSON di stdout.

Membaca `[modules.psm]` yang sudah digabung `_bmad/scripts/resolve_config.py` (BMad v7) dari
`_bmad/config.toml`, `_bmad/custom/config.toml`, dan `_bmad/custom/config.user.toml` — termasuk
fallback worktree dan workspace luar — lalu menerapkan default kanonik, menormalkan nilai, dan
mengekspansi `{project-root}`. Skill cukup membaca JSON-nya, tak mem-parse file config sendiri.

Pemakaian:
  uv run resolve-psm-config.py --project-root /abs/path/to/project
  uv run resolve-psm-config.py --project-root ... --key psm_target_versions

Exit codes: 0=success, 1=config BMad tak ada atau key tak dikenal, 2=runtime error.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# Default kanonik keluarga psm — dipakai bila key absen dari config.
# Satu sumber kebenaran; `[bmod.config_defaults]` di bmod.toml dijaga identik oleh test.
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
    # Setelan Lapis 4 (browser E2E) psm-validate — dikonsumsi ps-e2e-run.py; base URL
    # memakai ulang HOST psm_flashlight_ps_domain (port dipilih dinamis). Selaras DEFAULT_BROWSERS.
    "psm_e2e_enabled": "true",                    # gerbang Lapis 4; "false" utk melewati
    "psm_e2e_browsers": "chromium,firefox",       # engine Playwright dipisah koma
    # Cap slot Lapis 4 SEDAEMON (ps-run-layer.py --slots): jumlah label psm.slots semua
    # container E2E yang jalan di daemon Docker, lintas run/sesi. Bilangan bulat >= 1.
    "psm_e2e_slots": "6",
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


class ConfigMissing(Exception):
    """BMad v7 belum disiapkan di project ini."""


def read_psm_table(project_root: Path) -> dict:
    """`[modules.psm]` gabungan semua lapis config. {} bila tabelnya belum ada."""
    script = project_root / "_bmad" / "scripts" / "resolve_config.py"
    if not script.is_file():
        raise ConfigMissing(f"config BMad tak ditemukan: {script} (jalankan `/bmad setup`)")
    cp = subprocess.run([sys.executable, str(script), "--project-root", str(project_root),
                         "--key", "modules.psm"], capture_output=True, text=True)
    if cp.returncode != 0:
        raise ConfigMissing(f"config BMad tak terbaca: {cp.stderr.strip() or cp.stdout.strip()}")
    table = json.loads(cp.stdout).get("modules.psm")
    return table if isinstance(table, dict) else {}


def legacy_section_left(project_root: Path) -> bool:
    """Config psm format lama masih menunggu dipindahkan migrate-config.py."""
    old = project_root / "_bmad" / "config.yaml"
    return old.is_file() and re.search(
        r"^psm:", old.read_text(encoding="utf-8", errors="replace"), re.M) is not None


_MULTISTORE_YA = {"ya", "iya", "yes", "y", "true", "1"}
_MULTISTORE_TIDAK = {"tidak", "nggak", "gak", "no", "n", "false", "0"}


def normalize_multistore(value, warn: bool = True) -> str:
    """Normalisasi psm_multistore_default ke `ya`/`tidak` (resolver = satu-satunya penjaga).

    bool -> ya/tidak; int/string di-str-kan, di-trim, di-lowercase, tanda baca ujung dibuang, lalu
    dipetakan (kosakata selaras aturan jawaban psm-develop); selain itu `tidak` + satu baris
    peringatan stderr bila `warn` (exit tetap 0 — default aman, bukan kegagalan).
    """
    if isinstance(value, bool):
        return "ya" if value else "tidak"
    text = str(value).strip().lower().rstrip(".,!?;:")
    if text in _MULTISTORE_YA:
        return "ya"
    if text in _MULTISTORE_TIDAK:
        return "tidak"
    if warn:
        print(f"Warning: psm_multistore_default tak dikenal: {value!r} -> 'tidak' "
              "(pakai ya/tidak)", file=sys.stderr)
    return "tidak"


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
    """Config psm dengan default diterapkan.

    graceful: config BMad hilang -> default penuh ber-`config_missing: true`, bukan ConfigMissing.
    """
    config_missing = False
    try:
        table = read_psm_table(project_root)
    except ConfigMissing:
        if not graceful:
            raise
        table, config_missing = {}, True
    if legacy_section_left(project_root):
        print("Warning: config psm lama masih di _bmad/config.yaml dan belum berlaku. Pindahkan: uv run "
              f"{Path(__file__).resolve().parent / 'migrate-config.py'} --project-root {project_root}",
              file=sys.stderr)

    resolved = {key: table.get(key, default) for key, default in DEFAULTS.items()}
    resolved["psm_multistore_default"] = normalize_multistore(
        resolved["psm_multistore_default"], warn=warn_ms_default)
    resolved = expand_project_root(resolved, project_root)
    resolved["psm_e2e_extra_modules"] = absolutize_path_list(
        resolved["psm_e2e_extra_modules"], project_root)
    if graceful:
        resolved["config_missing"] = config_missing
    return resolved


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
        help="Bila config BMad hilang, emit default penuh + config_missing:true "
        "(exit 0) alih-alih exit 1. Untuk pemanggil dengan degradasi anggun.",
    )
    args = parser.parse_args()

    # Peringatan nilai multistore hanya bila nilai itu memang diminta (bukan --key lain).
    try:
        resolved = resolve(Path(args.project_root).resolve(), graceful=args.graceful,
                           warn_ms_default=args.key in (None, "psm_multistore_default"))
    except ConfigMissing as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)

    if args.key:
        if args.key not in resolved:
            print(
                f"Error: key tak dikenal: {args.key} "
                f"(pilihan: {', '.join(resolved.keys())})",
                file=sys.stderr,
            )
            sys.exit(1)
        value = resolved[args.key]
        print("" if value is None else value)
    else:
        print(json.dumps(resolved, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
