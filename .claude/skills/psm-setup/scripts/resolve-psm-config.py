#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyyaml"]
# ///
"""Resolve shared psm config for the psm-* skill family -> JSON on stdout.

Deterministik: parse `_bmad/config.yaml` (+ overlay `_bmad/config.user.yaml`),
terapkan default kanonik, emit satu objek JSON. Menggantikan parse-YAML manual
yang dulu diulang inline di tiap SKILL.md (psm-scaffold/develop/cross-version/
validate/optimize) — model tinggal baca vonis JSON, tak perlu parse config.

Section `psm` di config.yaml memegang setting keluarga (target versions, tag map,
folder module & laporan). Core keys (communication_language, document_output_language, user_name) hidup di
root config, dengan config.user.yaml sebagai overlay yang menang untuk scalar.
Default di sini adalah satu-satunya sumber kebenaran untuk nilai yang absen.

Pemakaian:
  uv run resolve-psm-config.py --project-root /abs/path/to/project
  uv run resolve-psm-config.py --project-root ... --key psm_target_versions

Exit codes: 0=success, 1=validation error (config.yaml hilang), 2=runtime error.
"""

import argparse
import json
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    print("Error: pyyaml is required (PEP 723 dependency)", file=sys.stderr)
    sys.exit(2)


# Default kanonik keluarga psm — dipakai bila key absen dari config.
# Satu sumber kebenaran; menggantikan default yang dulu tersebar di lima prompt.
PSM_DEFAULTS = {
    "psm_target_versions": "1.7.8,8.1,9.1",
    "psm_flashlight_tag_map": "1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx",
    # Setelan docker flashlight — dikenali langsung oleh psm-validate; override lewat
    # config.yaml section psm. Flashlight = web-tier saja (butuh DB terpisah), jadi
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
    # normalize_multistore — jawaban setup tersimpan apa adanya, dan suntingan tangan bisa
    # berupa bool/int YAML.
    "psm_multistore_default": "tidak",
    # Penjaga bahasa omp (write-agent-rules.py -> .omp/rules/psm-language-guard.md): kata penanda
    # bahasa/dialek yang TIDAK diminta, dipisah koma. Kosong = tak ada penjaga. Isinya milik
    # pengguna (skill tak memuat daftar kata bahasa apa pun). Tak ditanyakan saat install; tulis
    # di config.user.yaml (root, di samping communication_language) — overlay itu menang dan
    # bertahan saat setup diulang (key section psm kini juga bertahan: dideklarasikan di module.yaml).
    "psm_language_guard_words": "",
    "psm_modules_dir": "{project-root}/modules",
    "psm_reports_dir": "{project-root}/_bmad-output/psm-validate",
}
CORE_DEFAULTS = {
    "communication_language": "Indonesia",
    # Bahasa dokumen/artefak — terpisah dari bahasa percakapan; selaras default merge-config.
    "document_output_language": "English",
    "user_name": None,
}

# Key psm yang di-surface (metadata name/description/version section tak relevan bagi skill).
_PSM_KEYS = tuple(PSM_DEFAULTS.keys())
# Key psm yang juga boleh ditimpa dari root config.user.yaml (preferensi pribadi pengguna).
_PSM_USER_OVERLAY_KEYS = ("psm_language_guard_words",)
# Core key yang di-surface dari root config (+ overlay user).
_CORE_KEYS = tuple(CORE_DEFAULTS.keys())


def load_yaml_file(path: Path, required: bool = False, graceful: bool = False) -> dict:
    """Load a YAML file. Empty dict if absent (unless required).

    Bila required tapi absen: exit 1 (default), atau — bila graceful — kembalikan
    dict kosong agar pemanggil bisa terapkan default & tandai config hilang.
    """
    if not path.exists():
        if required and not graceful:
            print(f"Error: config tak ditemukan: {path}", file=sys.stderr)
            sys.exit(1)
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = yaml.safe_load(f)
    except yaml.YAMLError as error:
        print(f"Error: gagal parse YAML {path}: {error}", file=sys.stderr)
        sys.exit(2)
    return content if isinstance(content, dict) else {}


_MULTISTORE_YA = {"ya", "iya", "yes", "y", "true", "1"}
_MULTISTORE_TIDAK = {"tidak", "nggak", "gak", "no", "n", "false", "0"}


def normalize_multistore(value, warn: bool = True) -> str:
    """Normalisasi psm_multistore_default ke `ya`/`tidak` (resolver = satu-satunya penjaga).

    bool YAML -> ya/tidak; int/string di-str-kan, di-trim, di-lowercase, tanda baca ujung dibuang, lalu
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

    config.yaml menyimpan bentuk ber-token (portabel antar-mesin), tapi yang keluar dari
    sini dipakai LANGSUNG sebagai argumen CLI (--reports-dir, -o, --screenshot-dir), dan
    token yang lolos ke titik pakai tak pernah ditolak siapa pun: ps-plan-layers exit 0
    sambil melihat folder harfiah `{project-root}/...`, melaporkan "file lapis belum ada"
    dengan percaya diri, lalu setiap lapis mahal dijalankan ulang; mkdir(parents=True)
    bahkan membuat pohon sampah. Keluarga sudah menilai kegagalan ini nyata (3 skrip
    psm-setup memikul reject_unresolved_paths) — mengekspansi di sini menghapus KELASNYA
    alih-alih menambah penangkap keempat, dan membuat "baca apa adanya" benar-benar benar.
    """
    root = str(project_root)
    return {k: (v.replace("{project-root}", root) if isinstance(v, str) else v)
            for k, v in resolved.items()}


def absolutize_path_list(value, project_root: Path) -> str:
    """Daftar path dipisah koma -> path absolut (relatif = terhadap root project), dipisah koma.

    Pemakai nilainya (ps-e2e-run, ps-plan-layers, ps-aggregate) jalan dengan cwd apa pun, dan
    path relatif yang lolos ke bind mount compose di-resolve Docker terhadap folder file compose
    (mount kosong, module pendamping tak pernah ter-install). Daftar YAML juga diterima."""
    items = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    out = []
    for item in items:
        item = str(item).strip()
        if item:
            path = Path(item).expanduser()
            out.append(str(path if path.is_absolute() else (project_root / path)))
    return ",".join(out)


def resolve(project_root: Path, graceful: bool = False, warn_ms_default: bool = True) -> dict:
    """Baca config.yaml (+ overlay user), terapkan default, kembalikan objek resolved.

    Bila graceful dan config.yaml hilang: emit default kanonik penuh dengan
    `config_missing: true` alih-alih exit 1 — untuk pemanggil yang mau
    degradasi anggun (mis. psm-agent-expert menyarankan bmad-bmb-setup).
    """
    bmad_dir = project_root / "_bmad"
    config_path = bmad_dir / "config.yaml"
    config_missing = graceful and not config_path.exists()
    base = load_yaml_file(config_path, required=True, graceful=graceful)
    user = load_yaml_file(bmad_dir / "config.user.yaml")

    psm_section = base.get("psm") or {}

    resolved: dict = {}
    # psm keys: section value -> default
    for key in _PSM_KEYS:
        value = psm_section.get(key)
        resolved[key] = value if value is not None else PSM_DEFAULTS[key]
    for key in _PSM_USER_OVERLAY_KEYS:
        if user.get(key) is not None:
            resolved[key] = user[key]
    resolved["psm_multistore_default"] = normalize_multistore(
        resolved["psm_multistore_default"], warn=warn_ms_default)
    # core keys: user overlay wins -> base root -> default
    for key in _CORE_KEYS:
        if key in user and user[key] is not None:
            resolved[key] = user[key]
        elif key in base and base[key] is not None:
            resolved[key] = base[key]
        else:
            resolved[key] = CORE_DEFAULTS[key]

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
        help="Bila config.yaml hilang, emit default penuh + config_missing:true "
        "(exit 0) alih-alih exit 1. Untuk pemanggil dengan degradasi anggun.",
    )
    args = parser.parse_args()

    # Peringatan nilai multistore hanya bila nilai itu memang diminta (bukan --key lain).
    resolved = resolve(Path(args.project_root).resolve(), graceful=args.graceful,
                       warn_ms_default=args.key in (None, "psm_multistore_default"))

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
