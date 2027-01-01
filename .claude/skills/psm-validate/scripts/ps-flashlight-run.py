#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Jalankan validasi module di dalam Docker prestashop-flashlight, per versi.

Lapisan akurasi #2: menguji module terhadap PrestaShop core ASLI tiap versi —
instalasi module + analisis statis (phpstan) di dalam core yang benar-benar boot.
Deterministik per (module, versi, image). Output JSON per versi.

PENTING — flashlight butuh DATABASE. Image `prestashop/prestashop-flashlight`
adalah web-tier saja (nginx + php-fpm), TANPA server MySQL: entrypoint-nya menunggu
host DB bernama `mysql`/sesuai `MYSQL_HOST` selamanya. Karena itu skrip ini TIDAK
menjalankan `docker run` telanjang (yang pasti gagal "no database"), melainkan
membangun DB + flashlight berpasangan:
  - orchestrator `compose` : generate docker-compose ephemeral (mariadb + flashlight,
    di-gate lewat healthcheck DB) lalu `docker compose up -d`.
  - orchestrator `manual`  : `docker network` + dua `docker run` (mariadb lalu
    flashlight) pada network yang sama; hanya butuh CLI `docker`.
  - `auto` (default)       : compose bila tersedia, jika tidak manual.

Tiap container/network dicap label kepemilikan (`psm.run`/`psm.owner-pid`/`psm.owner-host`).
Run normal membongkar miliknya sendiri; run yang di-kill paksa meninggalkan artefak yatim —
`--cleanup-orphans` menghapus HANYA yang proses pemiliknya sudah mati, jadi run sesi lain
yang sedang jalan dilewati (dilaporkan beserta alasannya), bukan dibunuh. Folder compose
`<tmp>/psm-fl-*` membawa label yang sama di `psm-owner.json` dan direklaim dgn aturan sama.

Env runtime flashlight yang dibaca: MYSQL_HOST/PORT/USER/PASSWORD/DATABASE + PS_DOMAIN
(bukan DB_SERVER/DB_NAME — itu milik image produksi prestashop/prestashop, diabaikan).
Kesiapan diukur dari HEALTHCHECK container flashlight (status `healthy`), bukan port.

Coding-standard: image punya `phpstan` (canonical PrestaShop), BUKAN `phpcs`. Bila
module membawa `phpstan.neon`(.dist) sendiri, hasilnya KONKLUSIF (memblok bila error).
Bila tidak, skrip meng-auto-generate neon yang menyertakan extension resmi PrestaShop
(`ps-module-extension.neon`: stub Module/Tab + bootstrap, akurat; fallback
scanDirectories bila absen). Hasil auto-neon bersifat ADVISORY (errors=0, tak memblok)
— kita tak menjatuhkan rilis atas config buatan sendiri, hanya surface sebagai warning.

GABUNGAN LAPIS 2 + 5 (`--with-scenarios <path>`, diset `ps-run-layer.py --layer
flashlight,scenario`): keduanya boot & install module yang sama, jadi satu container per versi
cukup — boot, `install`, lalu `snapshot-db` Lapis 5 (keadaan pasca-install, SEBELUM phpstan),
`phpstan`, `phpstan-residue` (file module yang disentuh phpstan — baseline salinan & canary —
dipulihkan ke keadaan source), lalu tiap skenario `tests/scenarios/*.json` (restore snapshot +
kuras var/cache per skenario, persis run Lapis 5 mandiri). Output Lapis 2 ke `-o` dan Lapis 5 ke
`<path>`, masing-masing berbentuk run mandiri. Penjaga residu gagal / phpstan timeout = Lapis 5
tak konklusif (galat), bukan skenario yang dinilai di atas keadaan lain.

Bila Docker/compose tak tersedia, keluar dengan status terstruktur (`skipped` /
`skipped_image`) — bukan crash — supaya pemanggil bisa degrade ke ps-static-scan.
Pemetaan tag default mengikuti tag resmi Docker Hub prestashop/prestashop-flashlight.
"""
import argparse
import atexit
import ipaddress
import json
import os
import pathlib
import random
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_TAG_MAP = {"1.7.8": "1.7.8.11", "8.1": "8.1.6-nginx", "9.1": "9.1.5-nginx",
                   "9.2": "9.2.1-nginx"}
# Kontrol positif cakupan phpstan. Namanya dipakai DUA sisi — INNER_SH menulis filenya,
# parse_phpstan mengenalinya di laporan — jadi ia disulih ke INNER_SH lewat token di bawah,
# bukan diketik ulang di sana. Mengetiknya ulang membuat komentar ini bohong: rename konstanta
# akan memalsukan error yang memblok (temuan canary tak dikenali lalu dihitung sbg milik module)
# SEKALIGUS memvoidkan cakupan (canary "tak muncul") — dua cacat dari satu refactor yang tampak
# tak berbahaya, persis kelas rename CONTAINER_PREFIX.
CANARY_BASENAME = "psm-coverage-canary.php"
_CANARY_TOKEN = "__PSM_CANARY_BASENAME__"
# Shim autoloader PS9 untuk neon auto-generate (lihat INNER_SH). Satu sumber: file aset yang
# sama yang disalin module ber-neon sendiri, disulih ke heredoc ber-delimiter kutip (isi literal).
PS9_SHIM_PATH = pathlib.Path(__file__).resolve().parent.parent / "assets" / "phpstan-ps9-shim.php"
PS9_SHIM_SRC = PS9_SHIM_PATH.read_text(encoding="utf-8").rstrip("\n")
_PS9_SHIM_TOKEN = "__PSM_PS9_SHIM__"
IMAGE = "prestashop/prestashop-flashlight"
DEFAULT_DB_IMAGE = "mariadb:lts"
DEFAULT_PS_DOMAIN = "localhost:8000"
DEFAULT_STARTUP_TIMEOUT = 180  # detik menunggu container jadi healthy
DEFAULT_ORCHESTRATOR = "auto"   # auto = compose bila ada, else manual
# Kredensial DB — harus cocok di sisi flashlight & DB; nilai internal, bukan setelan.
DB_USER = "prestashop"
DB_PASSWORD = "prestashop"
DB_NAME = "prestashop"

# Awalan SEMUA sentinel fase phpstan (PSM_PHPSTAN_GEN=/_JSON_START/_JSON_END/_ABSENT). Dipakai
# untuk memotong ekor phpstan dari log install; dinamai supaya kopling ke awalannya terlihat,
# dan dikunci test yang memeriksa tiap sentinel fase itu benar-benar berawalan ini.
PHPSTAN_SENTINEL_PREFIX = "PSM_PHPSTAN"

# Blok install yang dijalankan DI DALAM container. Dipakai KEDUA lapis: Lapis 2 (INNER_SH, +
# phpstan) dan Lapis 4 (ps-e2e-run.INSTALL_SH, tanpa phpstan). SATU konstanta, karena sentinel
# di sini berpasangan dengan parse_install di bawah. Seam-nya dulu asimetris — reader dibagi
# lewat impor, writer disalin — jadi rename satu sentinel di satu sisi bikin install dilaporkan
# GAGAL untuk module yang sebenarnya sukses, lalu jatuh jadi tak-konklusif berbentuk infra dan
# `ready` turun tanpa ada yang menyebut sebabnya. $MOD_NAME dari env; $SRC (opsional) = titik
# mount sumbernya — module PENDAMPING Lapis 4 memakai mount-nya sendiri (extra_mount_path),
# module yang diuji jatuh ke /ps-module-src.
INSTALL_BLOCK_SH = r'''
if ! cp -r "${SRC:-/ps-module-src}" "/var/www/html/modules/$MOD_NAME" 2>&1; then echo PSM_COPY_FAIL; fi
cd /var/www/html || echo PSM_NO_PSROOT
if [ ! -f bin/console ]; then
  echo PSM_NO_CONSOLE
elif php -d memory_limit=-1 bin/console prestashop:module --no-interaction install "$MOD_NAME" 2>&1; then
  echo PSM_INSTALL_OK
else
  echo PSM_INSTALL_FAIL
fi
'''

# Verifikasi HASIL install, bukan cuma exit code console. Console PrestaShop (diuji di 8.1/9.1)
# pulang exit 0 + "Install action on module X succeeded" walau install() module mengembalikan
# false; module yang membersihkan dirinya saat install separuh gagal (bankwire 1.0.25:
# uninstallDb + parent::uninstall) lalu hilang tanpa jejak di ps_module, dan PSM_INSTALL_OK
# menjual module itu sebagai terpasang — skenario `requires_modules` lalu MERAH palsu.
# Nama module lewat env: kode PHP dibungkus petik satu sh, jadi $MOD_NAME tak bisa menempel.
VERIFY_INSTALL_SH = r'''
cd /var/www/html || { echo PSM_NO_PSROOT; exit 0; }
[ -f config/config.inc.php ] || { echo PSM_NO_CONFIG; exit 0; }
php -r 'require "config/config.inc.php"; $n = getenv("MOD_NAME"); $c = (int) Db::getInstance()->getValue("SELECT COUNT(*) FROM "._DB_PREFIX_."module WHERE name=\"" . pSQL($n) . "\""); echo $c ? "PSM_REGISTERED\n" : "PSM_NOT_REGISTERED\n";' 2>&1
'''

# Skrip yang dijalankan DI DALAM container flashlight setelah healthy: salin module,
# install via PS console, lalu phpstan (neon module bila ada, else auto-generate).
# Bagian phpstan berdiri sendiri (_PHPSTAN_BODY) supaya run gabungan Lapis 2+5
# (`--with-scenarios`) bisa menyisipkan snapshot Lapis 5 DI ANTARA install dan phpstan;
# INNER_SH = konkatenasi yang sama persis dgn sebelum pemisahan.
_PHPSTAN_BODY = r'''
NEON=""
for c in "modules/$MOD_NAME/phpstan.neon" "modules/$MOD_NAME/phpstan.neon.dist"; do
  if [ -f "$c" ]; then NEON="$c"; break; fi
done
GEN=0
if [ -z "$NEON" ]; then
  GEN=1
  NEON=/tmp/psm-phpstan.neon
  EXT=/var/opt/prestashop/coding-standards/phpstan/ps-module-extension.neon
  if [ -f "$EXT" ]; then
    # Extension resmi PrestaShop (stub Module/Tab + bootstrap) -> analisis akurat.
    printf 'includes:\n    - %s\nparameters:\n    level: 2\n    paths:\n        - /var/www/html/modules/%s\n' "$EXT" "$MOD_NAME" > "$NEON"
    # Shim autoloader PS9. Bootstrap extension mendaftarkan autoloader toko; nama yang tak
    # terselesaikan PHPStan (mis. `class_exists('PrestaShop' . 'Autoload')` — cabang lintas
    # versi yang wajar) diteruskan ke PrestaShop\Autoload\Autoloader::loadClassAlias(), yang
    # meng-eval alias utk kelas global PrestaShopAutoload yang DIHAPUS di 9.x. Eval itu
    # melempar, PHPStan membatalkan SELURUH analisis ("Internal error: Class
    # "PrestaShopAutoload" not found"), canary hilang, dan cakupan CS tak terbukti — padahal
    # module-nya benar. Terreproduksi di 9.1.4 atas mycarrier_rj (Des 2026); 1.7.8/8.1 tidak.
    # Hanya dipasang bila core TAK punya kelasnya (9.x): di 1.7/8 kelas asli ada, jadi tak ada
    # deklarasi ganda. Ditulis di /tmp, di luar path analisis. Konsekuensi jujur: referensi
    # STATIS ke PrestaShopAutoload di 9.x tak lagi dilaporkan phpstan — Lapis 1
    # (cls-prestashopautoload) yang memegangnya.
    if [ ! -f classes/PrestaShopAutoload.php ]; then
      cat > /tmp/psm-phpstan-ps9-shim.php <<'PSM_SHIM'
__PSM_PS9_SHIM__
PSM_SHIM
      printf '    bootstrapFiles:\n        - /tmp/psm-phpstan-ps9-shim.php\n' >> "$NEON"
      echo PSM_PHPSTAN_PS9_SHIM
    fi
  else
    # Fallback bila extension resmi tak ada: scanDirectories (best-effort, bisa noisy).
    printf 'parameters:\n    level: 2\n    paths:\n        - /var/www/html/modules/%s\n    scanDirectories:\n        - /var/www/html/classes\n        - /var/www/html/src\n        - /var/www/html/vendor/prestashop\n' "$MOD_NAME" > "$NEON"
  fi
fi
if command -v phpstan >/dev/null 2>&1; then
  echo "PSM_PHPSTAN_GEN=$GEN"
  # Baseline per versi: neon module meng-include baseline dgn NAMA TETAP
  # ("phpstan-baseline.neon") sebab neon tak punya nilai versi untuk dicabangi, jadi
  # file baseline milik versi yang sedang diuji disalin ke nama itu di salinan pohon
  # module, tepat sebelum `phpstan analyse`. Kandidatnya dikirim runner lewat env
  # (paling spesifik dulu); module tanpa baseline berjalan dgn neon-nya saja, dan neon
  # auto-generate (GEN=1) tidak pernah membaca baseline karena ia tak meng-include apa
  # pun. Sentinel melaporkan baseline yang benar-benar dipakai -> parse_phpstan di bawah.
  if [ "$GEN" = "0" ] && [ -n "$PSM_BASELINE_CANDIDATES" ]; then
    for v in $PSM_BASELINE_CANDIDATES; do
      BL="modules/$MOD_NAME/phpstan-baseline-$v.neon"
      if [ -f "$BL" ]; then
        if cp "$BL" "modules/$MOD_NAME/phpstan-baseline.neon"; then
          echo "PSM_PHPSTAN_BASELINE=$v"
        else
          echo PSM_PHPSTAN_BASELINE_COPY_FAIL
        fi
        break
      fi
    done
  fi
  # CANARY / kontrol positif. Laporan JSON phpstan TAK bisa membedakan "bersih" dari "tak
  # menganalisis apa-apa": map `files` hanya memuat file YANG BER-ERROR, jadi module bersih dan
  # module yang neon-nya mengecualikan dirinya sendiri sama-sama menghasilkan files:{} &
  # file_errors:0 — dan yang kedua dulu diklaim "coding standard bersih, konklusif". File ini
  # dijamin ber-error di level berapa pun (fungsi tak dikenal); kalau ia TAK muncul di laporan,
  # berarti phpstan tak menyentuh pohon module dan vonis CS tak boleh diklaim. Ditulis ke
  # SALINAN dalam container (module di-cp di atas), jadi pohon module di host tak tersentuh.
  printf '<?php\npsm_canary_undefined_fn_xyz();\n' > "modules/$MOD_NAME/__PSM_CANARY_BASENAME__"
  echo PSM_PHPSTAN_JSON_START
  phpstan analyse --no-progress --error-format=json --memory-limit=-1 -c "$NEON" "modules/$MOD_NAME" 2>/dev/null || true
  echo PSM_PHPSTAN_JSON_END
  rm -f "modules/$MOD_NAME/__PSM_CANARY_BASENAME__"
else
  echo PSM_PHPSTAN_ABSENT
fi
'''.replace(_CANARY_TOKEN, CANARY_BASENAME).replace(_PS9_SHIM_TOKEN, PS9_SHIM_SRC)
INNER_SH = INSTALL_BLOCK_SH + _PHPSTAN_BODY
# Bagian phpstan sebagai exec TERPISAH (run gabungan): cwd docroot dipasang sendiri, karena
# INSTALL_BLOCK_SH yang biasanya meng-`cd` sudah jalan di exec sebelumnya.
PHPSTAN_SH = "cd /var/www/html || exit 0\n" + _PHPSTAN_BODY

# Penjaga run gabungan Lapis 2+5: phpstan menyalin `phpstan-baseline-<v>.neon` ke
# `modules/<mod>/phpstan-baseline.neon` (bila module ber-neon sendiri & punya baseline versi
# itu) dan menulis/menghapus file canary di salinan module dalam container. Run Lapis 5
# mandiri tak pernah melihat sisa itu, jadi sebelum skenario folder module dipulihkan ke
# keadaan pasca-install untuk file-file milik phpstan saja: baseline kembali ke isi source
# (atau dihapus bila source tak punya), canary dihapus. Sisa lain phpstan (neon/shim/cache
# phpstan) ada di /tmp, di luar docroot; DB & var/cache dipulihkan tiap skenario dari snapshot
# yang diambil SEBELUM phpstan (ps-scenario-run.prepare_version + restore_db).
PHPSTAN_RESIDUE_SH = r'''
cd "/var/www/html/modules/$MOD_NAME" || { echo PSM_RESIDUE_NO_MODULE; exit 0; }
rm -f "__PSM_CANARY_BASENAME__"
SRCD="${SRC:-/ps-module-src}"
if [ -f "$SRCD/phpstan-baseline.neon" ]; then
  cp "$SRCD/phpstan-baseline.neon" phpstan-baseline.neon || { echo PSM_RESIDUE_FAIL; exit 0; }
else
  rm -f phpstan-baseline.neon || { echo PSM_RESIDUE_FAIL; exit 0; }
fi
echo PSM_RESIDUE_OK
'''.replace(_CANARY_TOKEN, CANARY_BASENAME)


def docker_available():
    if not shutil.which("docker"):
        return False
    try:
        r = subprocess.run(["docker", "info"], capture_output=True, timeout=20)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def compose_available():
    """True bila plugin `docker compose` (v2) tersedia."""
    try:
        r = subprocess.run(["docker", "compose", "version"], capture_output=True, timeout=20)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def image_present(image_ref):
    """True bila image sudah ada lokal (tak perlu pull)."""
    try:
        r = subprocess.run(["docker", "image", "inspect", image_ref],
                           capture_output=True, timeout=20)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


def _parse_pairs(raw):
    """'1.7.8=1.7.8.11,8.1=8.1.6-nginx' -> dict. Tanpa pasangan valid -> {}."""
    out = {}
    for pair in (raw or "").split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def parse_tag_map(raw, extra=None):
    """Peta versi->tag. `raw` MENGGANTI peta default; `extra` MENAMBAH di atasnya.

    Dua kanal karena dua maksud berbeda: --tag-map memasang peta lengkap (mis. dari
    config psm_flashlight_tag_map), --extra-tag-map menambal satu-dua versi tanpa
    menjatuhkan sisanya. Dulu hanya ada kanal pengganti, sehingga satu tag tambahan
    membuang tag versi lain -> tag telanjang -> image tak ada -> lapis void diam-diam.
    """
    base = _parse_pairs(raw) or dict(DEFAULT_TAG_MAP)
    base.update(_parse_pairs(extra))
    return base


def resolve_tag(tag_map, full_ver):
    """Tag image untuk satu versi target: cocokkan versi penuh, lalu bentuk yang dipendekkan.

    Satu pemilik untuk aturan ini. Ekspresinya sempat disalin di dua main() (flashlight & e2e),
    dan pra-pass kesegaran butuh jawaban yang SAMA untuk tahu apakah file lapis diproduksi image
    yang sama — implementasi ketiga yang mendrift akan membuat gerbangnya menolak reuse yang sah
    atau, lebih buruk, menerima bukti dari core yang lain.
    """
    return tag_map.get(full_ver) or tag_map.get(full_ver.rsplit(".", 1)[0]) or full_ver


def baseline_candidates(full_ver):
    """Key nama file baseline module, paling spesifik dulu: '1.7.8.11' -> ['1.7.8.11','1.7.8','1.7','1'].

    Satu pemilik aturan penamaan `phpstan-baseline-<versi>.neon` (kontrak §C15-12: module
    menamai filenya per versi pendek 1.7.8 / 8.1 / 9.1). Versi penuh dicoba lebih dulu biar
    module yang menamai per tambalan tetap terpilih; shell hanya menghitung daftar ini.
    """
    parts = [p for p in (full_ver or "").split(".") if p]
    return [".".join(parts[:n]) for n in range(len(parts), 0, -1)]


def parse_install(out):
    """Baca penanda hasil install dari output inner-script.

    `no_console`/`no_psroot` = kondisi INFRASTRUKTUR (image tanpa bin/console, PS root
    tak ada): pemanggil memperlakukannya tak konklusif, bukan module gagal install.
    Keduanya benar-benar diemit inner-script — sentinel yang dibaca tapi tak pernah
    ditulis = jalur degrade mati, dan infra jatuh jadi vonis memblok palsu.

    `no_verdict` = installer TAK PERNAH mencapai vonisnya: baik PSM_INSTALL_OK maupun
    PSM_INSTALL_FAIL absen (docker exec mati sesudah healthy / output terpotong / sh gagal).
    Dulu PSM_INSTALL_FAIL DITULIS tapi tak pernah DIBACA — jadi 'exec mati' dan 'installer
    menolak module' jatuh ke ok=False yang sama, dan infra murni dijual sbg vonis memblok
    'modul gagal install di core asli'. Membaca PSM_INSTALL_FAIL memisahkan keduanya: hanya
    ia bukti installer BENAR-BENAR menjalankan lalu menolak (satu-satunya yang boleh memblok).
    """
    if "PSM_COPY_FAIL" in out:
        return {"ok": False, "no_console": False, "no_psroot": False,
                "copy_fail": True, "no_verdict": False}
    ran = ("PSM_INSTALL_OK" in out) or ("PSM_INSTALL_FAIL" in out)
    return {"ok": "PSM_INSTALL_OK" in out, "no_console": "PSM_NO_CONSOLE" in out,
            "no_psroot": "PSM_NO_PSROOT" in out, "copy_fail": False, "no_verdict": not ran}


def install_module(session, mod_name, timeout):
    """Salin + install module via PS console di container. Return (info, err_or_None).

    Pemilik tunggal install TANPA phpstan, dipakai Lapis 4 (ps-e2e-run) dan Lapis 5
    (ps-scenario-run). Writer (INSTALL_BLOCK_SH), reader (parse_install), dan pemanggilnya
    tinggal di satu file — dulu tiap lapis punya salinan fungsi ini sendiri, padahal kelas cacat
    di komentar INSTALL_BLOCK_SH lahir persis dari seam yang separuh dibagi, separuh disalin.

    `info` memuat SEMUA penanda parse_install yang relevan (ok/no_console/no_psroot/no_verdict);
    pemanggil yang merekam bentuk lebih ringkas memproyeksikannya sendiri — bentuk rekaman tiap
    lapis adalah kontraknya masing-masing, bukan urusan fungsi ini. Error (timeout / salin gagal)
    -> ({"ok": False}, pesan).
    """
    try:
        with phase("install", timeout):
            cp = _exec(session, {"MOD_NAME": mod_name}, INSTALL_BLOCK_SH, timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False}, "timeout menjalankan install di container"
    out = (cp.stdout or "") + (cp.stderr or "")
    inst = parse_install(out)
    if inst.get("copy_fail"):
        return {"ok": False}, "gagal menyalin module ke dalam container"
    return {"ok": inst["ok"], "no_console": inst.get("no_console", False),
            "no_psroot": inst.get("no_psroot", False),
            "no_verdict": inst.get("no_verdict", False)}, None


def utc_now():
    """Timestamp sel/rekaman: UTC ISO-8601 bermikrodetik (`+00:00`), bentuk yang ditulis ke
    histori dan dibaca ps-plan-layers.parse_utc. Satu writer untuk Lapis 4 (ps-e2e-run) dan
    orkestrator (ps-run-layer) — dua salinan yang kebetulan sama tak menahan drift format."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def parse_registered(out):
    """Baca penanda VERIFY_INSTALL_SH.

    Hanya `not_registered` bukti bahwa install tak meninggalkan module terdaftar — itu vonis.
    `no_psroot`/`no_config`/sentinel absen = verifikasi tak berjalan (infra): pemanggil
    membiarkan vonis console apa adanya, bukan menukar 'tak terbukti' dengan 'gagal install'.
    """
    return {"registered": "PSM_REGISTERED" in out,
            "not_registered": "PSM_NOT_REGISTERED" in out,
            "no_psroot": "PSM_NO_PSROOT" in out, "no_config": "PSM_NO_CONFIG" in out}


def parse_phpstan(out):
    """Ambil hitungan error EXACT dari laporan JSON phpstan (bukan tebak substring).

    phpstan --error-format=json -> {"totals":{"file_errors":N,...}, "files":{...}, "errors":[...]}.
    Neon auto-generate (GEN=1) bersifat ADVISORY: errors dipetakan ke warnings agar
    TAK memblok vonis (tanpa bootstrap module, phpstan bisa false-positive). Neon milik
    module (GEN=0) bersifat konklusif: errors tetap errors (memblok).

    `baseline` = kunci versi file baseline yang BENAR-BENAR disalin ke nama tetap yang
    di-include neon module (sentinel dari INNER_SH di atas). Tanpanya run "hijau" bisa
    berarti baseline versi lain yang mendarat, atau tak ada baseline sama sekali.
    """
    if "PSM_PHPSTAN_ABSENT" in out:
        return {"available": False}
    if "PSM_PHPSTAN_JSON_START" not in out or "PSM_PHPSTAN_JSON_END" not in out:
        return {"available": True, "parse_ok": False, "note": "penanda laporan phpstan tak ditemukan"}
    generated = "PSM_PHPSTAN_GEN=1" in out
    baseline = None
    if "PSM_PHPSTAN_BASELINE=" in out:
        baseline = out.split("PSM_PHPSTAN_BASELINE=", 1)[1].split()[0]
    baseline_info = {"baseline": baseline,
                     "baseline_copy_fail": "PSM_PHPSTAN_BASELINE_COPY_FAIL" in out,
                     # shim PS9 benar-benar dipasang ke neon auto-generate (INNER_SH)
                     "ps9_shim": "PSM_PHPSTAN_PS9_SHIM" in out}
    raw = out.split("PSM_PHPSTAN_JSON_START", 1)[1].split("PSM_PHPSTAN_JSON_END", 1)[0].strip()
    start = raw.find("{")
    if start == -1:
        return {"available": True, "parse_ok": False, "generated_config": generated,
                "note": "JSON phpstan kosong/tak valid", **baseline_info}
    try:
        report = json.loads(raw[start:])
    except json.JSONDecodeError:
        return {"available": True, "parse_ok": False, "generated_config": generated,
                "note": "gagal parse JSON phpstan", **baseline_info}
    totals = report.get("totals", {}) or {}
    generic = report.get("errors", []) or []  # error non-file (mis. neon/bootstrap)
    files = report.get("files", {}) or {}
    messages = []
    canary_hits = 0
    for path, fdata in files.items():
        msgs = fdata.get("messages", []) or []
        # Temuan canary BUKAN temuan module: ia cuma membuktikan phpstan benar-benar menyentuh
        # pohon module. Disaring dari vonis lalu dikurangkan dari hitungan supaya kontrol positif
        # ini tak pernah bocor jadi error yang memblok.
        if CANARY_BASENAME in str(path):
            canary_hits += len(msgs)
            continue
        for m in msgs:
            messages.append({"line": m.get("line"), "source": "phpstan",
                             "message": (m.get("message") or "")[:160], "file": path})
    for g in generic:
        messages.append({"line": 0, "source": "phpstan", "message": str(g)[:160]})
    count = totals.get("file_errors", 0) - canary_hits + len(generic)
    # "Internal error" = PHPStan MEMBATALKAN analisis, bukan temuan atas kode module. Dicatat
    # terpisah supaya agregat bisa menyebut sebab sebenarnya alih-alih menebak "neon
    # mengecualikan module" saat canary hilang. Hitungannya tak diubah (tetap error utk neon
    # module): vonis tetap konservatif, yang berubah hanya penjelasannya.
    aborted = [str(g) for g in generic if "Internal error" in str(g)]
    if aborted:
        baseline_info["abort_reason"] = aborted[0].split("\n", 1)[0][:200]
    # Canary tak muncul = phpstan tak menganalisis satu file pun dari module (mis. neon module
    # meng-excludePaths dirinya sendiri). 0 error di situ bukan "bersih" — itu "tak diukur".
    coverage_ok = canary_hits > 0
    if generated:
        return {"available": True, "parse_ok": True, "generated_config": True,
                "coverage_ok": coverage_ok, "errors": 0, "warnings": count,
                "error_messages": messages[:50], **baseline_info,
                "note": "phpstan pakai neon auto-generate (advisory — tak memblok)"}
    return {"available": True, "parse_ok": True, "generated_config": False,
            "coverage_ok": coverage_ok, "errors": count, "warnings": 0,
            "error_messages": messages[:50], **baseline_info}


# --- log kemajuan -----------------------------------------------------------
# Uji Docker bisa diam belasan menit (pull, boot, install+phpstan per versi), dan saat banyak
# sesi berbagi satu daemon, run yang MACET tak bisa dibedakan dari run yang LAMBAT. Skrip
# lapis Docker (flashlight/e2e/scenario) menulis satu baris bertimestamp per kejadian ke file
# log kemajuan supaya pemanggil bisa memantau tanpa menunggu hasil akhir:
#   <iso-waktu> job=<job-id> pid=<pid> run=<id> v=<versi> <TOKEN> <fase> <detail>
# TOKEN (kontrak, dibaca pemanggil — jangan diganti):
#   START  fase mulai            ALIVE  fase masih jalan (denyut tiap PROGRESS_HEARTBEAT detik)
#   SLOW   fase melewati ambang lambat (diduga macet; uji tetap jalan sampai batas waktunya)
#   END    fase selesai (ok|timeout|error|<status>)   DONE  proses selesai (rc=<kode>|crash)
# Tak ada baris baru > ~3 menit tanpa DONE = proses menggantung di luar fase atau mati.
# Log kemajuan tak pernah menggagalkan uji: error tulis ditelan.
PROGRESS_HEARTBEAT = 15          # detik antar denyut ALIVE/SLOW
PROGRESS_SLOW_AFTER = 180        # detik sebelum fase ditandai SLOW
PROGRESS_SLOW_AFTER_PHASE = {"pull": 900}  # unduh image multi-GB memang lama
# Fase TUNGGU (cell-contract.md > Phase timings): lamanya = lamanya fase yang ditunggu, yang
# punya batasnya sendiri — jadi TAK PERNAH ditandai SLOW, apa pun --slow-after.
# `idle` = keeper warm (CAP-5) menahan container di antara iterasi; ALIVE = sisa TTL.
WAIT_PHASES = ("wait-slots", "keeper-wait", "idle")
WAIT_PHASE_PREFIXES = ("lock-wait:", "barrier-wait:")
DOCKER_CMD_TIMEOUT = 120         # perintah docker pendek (run/network/inspect/rm/down) —
                                 # tanpa batas, daemon yang tersendat menggantung run selamanya
_PROGRESS = {"path": None, "version": "-", "slow_after": None}
_PROGRESS_LOCK = threading.Lock()


def is_wait_phase(name):
    """True untuk fase tunggu (wait-slots, keeper-wait, idle, lock-wait:<e>, barrier-wait:<e>)."""
    base = (name or "").split("#", 1)[0]
    return base in WAIT_PHASES or base.startswith(WAIT_PHASE_PREFIXES)


def progress_init(path, slow_after=None, truncate=True):
    """Aktifkan log kemajuan ke `path`. None = nonaktif (no-op).

    `truncate` True (default) mengosongkan file dulu; False (`--progress-append`, anak yang
    dimulai ps-run-layer) mempertahankan baris yang sudah ditulis pemanggil (`wait-slots`).
    """
    _PROGRESS["path"] = Path(path) if path else None
    _PROGRESS["slow_after"] = slow_after
    if path:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            if truncate:
                Path(path).write_text("", encoding="utf-8")
        except OSError:
            _PROGRESS["path"] = None


def progress_version(full_ver):
    _PROGRESS["version"] = full_ver or "-"


def progress_attach(path, version, slow_after=None):
    """Sambung ke log kemajuan yang SUDAH dibuka proses lain (worker engine ps-e2e-run, CAP-7):
    set path, versi, dan ambang SLOW — TANPA mengosongkan file. Bukan progress_init: hanya
    proses versi yang membuka (dan menutup dgn DONE) log-nya. None = nonaktif."""
    _PROGRESS["path"] = Path(path) if path else None
    _PROGRESS["version"] = version or "-"
    _PROGRESS["slow_after"] = slow_after


def progress_line(version, token, phase_name="", detail=""):
    """Satu baris log kemajuan (tanpa newline) — format kontrak di komentar di atas."""
    parts = [datetime.now().isoformat(timespec="seconds"), f"job={_JOB['id'] or '-'}",
             f"pid={OWNER_PID}", f"run={RUN_ID}", f"v={version or '-'}", token, phase_name, detail]
    return " ".join(p for p in parts if p)


def progress_to(path, version, token, phase_name="", detail="", *, truncate=False):
    """Tulis satu baris ke log `path` atas nama `version` — path & versi PER PANGGILAN.

    Dipakai ps-run-layer, yang menulis log tiap versi yang diantre (`wait-slots`, `DONE`)
    tanpa mengaktifkan log global proses. `truncate` = kosongkan file lalu tulis baris itu
    saja. None = no-op; error tulis ditelan (log tak pernah menggagalkan uji).
    """
    if not path:
        return
    line = progress_line(version, token, phase_name, detail)
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with _PROGRESS_LOCK, open(path, "w" if truncate else "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush()
    except OSError:
        pass


def progress_reset(path):
    """Kosongkan log `path` (buat foldernya bila perlu). Error ditelan."""
    if not path:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with _PROGRESS_LOCK:
            Path(path).write_text("", encoding="utf-8")
    except OSError:
        pass


def progress(token, phase_name="", detail=""):
    progress_to(_PROGRESS["path"], _PROGRESS["version"], token, phase_name, detail)


class wait_phase:
    """Fase tunggu ke log `path` atas nama `version`: START, denyut ALIVE tiap
    PROGRESS_HEARTBEAT, END <outcome>. TAK PERNAH SLOW (apa pun --slow-after).

    `detail` boleh string atau callable tanpa argumen (dihitung ulang tiap denyut, mis.
    "last pass 3s ago"); boleh diganti selama fase. `end(outcome)` menghentikan denyut,
    MENUNGGU thread-nya selesai, lalu menulis END — jadi tak ada ALIVE sesudah END — dan
    mengembalikan {seconds, outcome}; panggilan berikutnya mengembalikan hasil yang sama.
    Dipakai juga sebagai context manager (exception -> outcome `cancelled`).
    """

    def __init__(self, path, version, name, detail=""):
        self.path, self.version, self.name, self.detail = path, version, name, detail
        self._stop = threading.Event()
        self._thread = None
        self._t0 = None
        self.result = None

    def _detail(self):
        d = self.detail
        if callable(d):
            try:
                d = d()
            except Exception:  # noqa: BLE001 — detail log tak boleh mematikan denyut
                d = ""
        return d or ""

    def _beat(self):
        while not self._stop.wait(PROGRESS_HEARTBEAT):
            elapsed = int(time.monotonic() - self._t0)
            progress_to(self.path, self.version, "ALIVE", self.name,
                        f"{elapsed}s {self._detail()}".rstrip())

    def start(self):
        self._t0 = time.monotonic()
        progress_to(self.path, self.version, "START", self.name, self._detail())
        if self.path:
            self._thread = threading.Thread(target=self._beat, daemon=True)
            self._thread.start()
        return self

    def end(self, outcome="ok"):
        if self.result is not None:
            return self.result
        self._stop.set()
        # ident None = start() terputus (mis. JobStopped) sebelum thread denyut sempat jalan;
        # join thread yang belum di-start melempar RuntimeError.
        if self._thread is not None and self._thread.ident is not None:
            # Berbatas: denyut yang tersangkut di FS macet tak boleh membekukan admisi
            # (end() dipanggil di bawah slots.lock).
            self._thread.join(timeout=PROGRESS_HEARTBEAT + 2)
        seconds = time.monotonic() - (self._t0 if self._t0 is not None else time.monotonic())
        progress_to(self.path, self.version, "END", self.name, f"{outcome} {int(seconds)}s")
        self.result = {"seconds": round(seconds, 3), "outcome": outcome}
        return self.result

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.end("ok" if exc_type is None else "cancelled")
        return False


# --- Sink durasi fase (CAP-6) ---------------------------------------------------
# Log kemajuan dikosongkan tiap run, jadi durasi fase yang mau dibawa ke rekaman bukti
# diukur timer dalam-proses. Sink NONAKTIF secara default: Lapis 2/5 (dan tiap skrip yang
# tak mengaktifkannya) berperilaku persis seperti dulu. ps-e2e-run mengaktifkan satu sink
# per panggilan run_one_version (timing_activate) lalu mengambilnya (timing_deactivate).
# Fase `browser:<engine>` masuk ke phase_durations engine itu, selainnya ke boot_phases;
# fase yang berulang dalam satu sink diberi akhiran `#2`, `#3`, ... (mis. `pull#2` utk
# image DB, `bring-up#2` sesudah retry port).
# CELL_PHASE_PREFIX tetap `browser:` saja: ps-plan-layers `_driven` membacanya — hanya
# `browser:<engine>` yang menandai sel ter-drive. CELL_PHASE_PREFIXES = semua fase milik SEL
# (cell-contract.md > Phase timings, CAP-7): ikut ke phase_durations[<engine>], bukan boot_phases.
CELL_PHASE_PREFIX = "browser:"
CELL_PHASE_PREFIXES = (CELL_PHASE_PREFIX, "lock-wait:", "barrier-wait:", "rerun-seq:")
_TIMING = {"sink": None}
_TIMING_LOCK = threading.Lock()


class TimingSink:
    """Penampung durasi fase satu boot: `boot_phases` + `phase_durations[<engine>]`.

    Tiap entri = {"seconds": float (monotonic, 3 desimal), "outcome": status END}.
    Fase yang tak terjadi tak pernah muncul (bukan 0). Fase berawalan CELL_PHASE_PREFIXES
    (`browser:`, `lock-wait:`, `barrier-wait:`, `rerun-seq:`) masuk ke phase_durations engine
    yang namanya mengikuti awalan itu. `events` = [(nama, detik, outcome)] TANPA akhiran, urut
    catat — worker engine (ps-e2e-run CAP-7) mengirimnya ke proses versi, yang mencatat ulang
    ke sink-nya sendiri sehingga akhiran #n berlanjut di sana.
    """

    def __init__(self):
        self.boot_phases = {}
        self.phase_durations = {}
        self.events = []
        self._counts = {}

    def record(self, name, seconds, outcome):
        with _TIMING_LOCK:
            n = self._counts.get(name, 0) + 1
            self._counts[name] = n
            key = name if n == 1 else f"{name}#{n}"
            secs = round(float(seconds), 3)
            entry = {"seconds": secs, "outcome": outcome}
            self.events.append((name, secs, outcome))
            prefix = next((p for p in CELL_PHASE_PREFIXES if name.startswith(p)), None)
            if prefix is not None:
                engine = name[len(prefix):]
                self.phase_durations.setdefault(engine, {})[key] = entry
            else:
                self.boot_phases[key] = entry

    def as_dict(self):
        return {"boot_phases": dict(self.boot_phases),
                "phase_durations": {e: dict(p) for e, p in self.phase_durations.items()}}


def timing_activate():
    """Aktifkan sink baru (menggantikan yang aktif, bila ada) dan kembalikan sink itu."""
    sink = TimingSink()
    _TIMING["sink"] = sink
    return sink


def timing_current():
    """Sink yang sedang aktif (None bila tak ada) — dibaca di tengah boot, mis. fail-fast
    antar-engine ps-e2e-run yang menilai sel sebelum sink diambil."""
    return _TIMING["sink"]


def timing_deactivate():
    """Nonaktifkan sink aktif dan kembalikan sink itu (None bila tak ada yang aktif)."""
    sink, _TIMING["sink"] = _TIMING["sink"], None
    return sink


class phase:
    """Context manager satu fase: START, denyut ALIVE/SLOW di thread latar, lalu END.

    `ph.detail` boleh diperbarui selama fase (mis. status health terakhir) — denyut
    menyertakannya; `ph.status` (opsional) menggantikan 'ok' di baris END. Bila sink durasi
    aktif (timing_activate), tiap fase — gagal sekalipun — dicatat {seconds, outcome}
    dengan outcome = status END; baris log kemajuan tak berubah.
    """

    def __init__(self, name, timeout=None, detail="", slow_after=None):
        self.name, self.timeout, self.detail, self.status = name, timeout, detail, None
        # Ambang SLOW khusus fase ini (mis. browser E2E sebanding jumlah skenario); --slow-after
        # operator tetap menang, lalu PROGRESS_SLOW_AFTER_PHASE, lalu PROGRESS_SLOW_AFTER.
        self.slow_after = slow_after
        self._stop = threading.Event()
        self._thread = None

    def _elapsed(self):
        return int(time.monotonic() - self._t0)

    def _budget(self):
        return f"{self._elapsed()}s" + (f"/{self.timeout}s" if self.timeout else "")

    def _beat(self):
        slow = (_PROGRESS["slow_after"] or self.slow_after
                or PROGRESS_SLOW_AFTER_PHASE.get(self.name, PROGRESS_SLOW_AFTER))
        never_slow = is_wait_phase(self.name)
        while not self._stop.wait(PROGRESS_HEARTBEAT):
            token = ("SLOW" if not never_slow and time.monotonic() - self._t0 >= slow
                     else "ALIVE")
            progress(token, self.name, f"{self._budget()} {self.detail}".rstrip())

    def __enter__(self):
        self._t0 = time.monotonic()
        progress("START", self.name, (f"batas {self.timeout}s " if self.timeout else "") + self.detail)
        if _PROGRESS["path"]:
            self._thread = threading.Thread(target=self._beat, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if exc_type is None:
            st = self.status or "ok"
        elif issubclass(exc_type, subprocess.TimeoutExpired):
            st = "timeout"
        else:
            st = f"error({exc_type.__name__})"
        progress("END", self.name, f"{st} {self._elapsed()}s")
        sink = _TIMING["sink"]
        if sink is not None:
            sink.record(self.name, time.monotonic() - self._t0, st)
        return False


def run_main_with_progress(main_fn):
    """Bungkus main() skrip lapis: baris DONE selalu ditulis, juga saat crash / dihentikan."""
    try:
        rc = main_fn()
    except JobStopped:
        # --stop-job: finally/_teardown di jalur run sudah jalan saat exception ini naik.
        progress("DONE", "", "rc=stopped")
        print(f"dihentikan: job {_JOB['id']} (SIGTERM dari --stop-job)", file=sys.stderr)
        return 143
    except BaseException:
        progress("DONE", "", "rc=crash")
        raise
    progress("DONE", "", f"rc={rc}")
    return rc


# --- Job ID -------------------------------------------------------------------
# Satu pemanggilan = satu JOB yang TERLIHAT: `<module>-<lapis>-<HHMM>-<4hex>`. ps-run-layer
# membuat satu ID dan semua anak per-versinya memakainya. ID ini dicap ke label `psm.job`,
# ke NAMA container/project (terbaca di `docker ps`), ke tiap baris log kemajuan, dan ke
# registry proses lokal. Tujuannya satu: menghentikan run secara TERARAH lewat
# `--stop-job <id>` — bukan lewat pkill/`docker rm` berbasis nama yang ikut membunuh job
# lain (satu sesi banyak job, atau banyak sesi berbagi daemon).
LABEL_JOB = "psm.job"
JOB_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")
JOB_REGISTRY = Path(tempfile.gettempdir()) / "psm-jobs"
JOB_STOP_GRACE = 60   # detik menunggu job membongkar dirinya sendiri sebelum SIGKILL
_JOB = {"id": None, "entry_path": None, "entry": None}
# Kunci lintas proses (cell-contract.md > Config keys > psm_e2e_slots): `slots.lock` dipegang
# ps-run-layer selama hitung-lalu-klaim slot. Di luar psm-jobs/ (yang *.json-nya entri proses).
LOCK_DIR = Path(tempfile.gettempdir()) / "psm-locks"
# Keeper container warm (cell-contract.md > Warm container, CAP-5): `<WARM_DIR>/<warm-id>/`
# memuat `starting`, `lease` dan `session.json`; `<WARM_DIR>/<warm-id>.result.json` = `-o`
# keeper yang keluar sebelum session.json. Di luar psm-jobs/ (yang *.json-nya entri proses);
# tes mengalihkannya bersama JOB_REGISTRY & LOCK_DIR. Per euid (`psm-warm-<euid>`): isinya state
# milik satu pengguna, jadi folder uid lain (mis. sekali run lewat sudo) tak mematikan warm
# pengguna ini; psm-jobs/psm-locks tetap bersama karena kuota slot berlaku se-daemon.
WARM_DIR = Path(tempfile.gettempdir()) / f"psm-warm-{os.geteuid()}"
WARM_SESSION = "session.json"
WARM_STARTING = "starting"
WARM_LEASE = "lease"


class JobStopped(BaseException):
    """SIGTERM dari --stop-job, dilempar di thread utama. BaseException supaya tak ditelan
    `except Exception`; subprocess.run membunuh anaknya, lalu finally/_teardown jalan."""


def _slug(text, limit):
    out = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:limit].strip("-")
    return out or "x"


def make_job_id(module, layer):
    return f"{_slug(module, 20)}-{_slug(layer, 12)}-{datetime.now():%H%M}-{uuid.uuid4().hex[:4]}"


def valid_job_id(job_id):
    return bool(job_id) and JOB_RE.match(job_id) is not None


def _name_infix():
    """Sisipan nama container/project: `<job>-` bila job aktif, else kosong."""
    return f"{_JOB['id']}-" if _JOB["id"] else ""


def _on_sigterm(signum, frame):
    """SIGTERM pertama: abaikan SIGTERM berikutnya (SIG_IGN), lalu JobStopped. SIGTERM kedua
    itu nyata — `--stop-job` menyinyal anak terdaftar langsung DAN ps-run-layer meneruskan
    SIGTERM lewat `uv run` saat ia sendiri dihentikan — dan tanpa SIG_IGN ia melempar
    JobStopped lagi DI TENGAH finally/_teardown, memutus pembongkaran container. Tenggat
    SIGKILL `--stop-job` tetap menjamin proses berakhir."""
    try:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    except (ValueError, OSError):
        pass
    raise JobStopped()


def _script_token():
    """Token pengenal proses diri — harus nama yang EKSAK muncul di cmdline.

    `python -m <mod>` menaruh '__main__.py' di argv[0] (atau `.../pytest/__main__.py`);
    nama file itu tidak pernah tertulis di cmdline, sehingga entry_state() membaca
    prosesnya sendiri sebagai 'dead (pid-reused)'. Yang tertulis di cmdline adalah
    nama modul -m-nya — ambil dari spec, lalu shorten ke segmen titik pertama, dan
    verifikasi terhadap cmdline sendiri sebelum dipakai.
    """
    name = Path(sys.argv[0]).name
    if name == "__main__.py" or name == "__main__":
        spec = getattr(sys.modules.get("__main__"), "__spec__", None)
        mod = getattr(spec, "name", "") or ""
        candidates = [mod, mod.split(".", 1)[0]]
        cmd = _proc_cmdline(OWNER_PID) or ""
        for cand in candidates:
            if cand and cand in cmd:
                return cand
    return name


def _job_unregister():
    path = _JOB.get("entry_path")
    if not path:
        return
    try:
        path.unlink(missing_ok=True)
        path.parent.rmdir()  # hanya bila kosong — job lain/anak lain masih terdaftar
    except OSError:
        pass


def _write_entry_atomic(path, entry):
    """Tulis entri registry secara atomik: temp `.<pid>.json.tmp` di folder yang SAMA (tak
    pernah cocok `*.json`, jadi pembaca registry tak pernah melihat entri setengah jadi)
    lalu `os.replace`. OSError merambat ke pemanggil."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{OWNER_PID}.json.tmp"
    try:
        tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def job_register(job_id, *, module, layer, versions=""):
    """Aktifkan job untuk proses ini: label, nama, registry, penangkap SIGTERM.

    Registry `<tmp>/psm-jobs/<job>/<pid>.json` hidup selama proses hidup — --stop-job
    memakainya untuk menemukan PROSES job (container belum ada saat pull/bring-up).
    """
    _JOB["id"] = job_id
    entry = {"job": job_id, "pid": OWNER_PID, "run": RUN_ID, "host": OWNER_HOST,
             "boot": OWNER_BOOT, "ns": OWNER_NS, "script": _script_token(),
             "module": module, "layer": layer, "versions": versions,
             "started": datetime.now().isoformat(timespec="seconds"),
             # cwd + path mutlak: dua worktree atas module yang sama (kerja paralel) bernama
             # module dan ber-path relatif sama persis — hanya ini yang membedakannya.
             "cwd": os.getcwd(),
             "progress_file": os.path.abspath(_PROGRESS["path"]) if _PROGRESS["path"] else None}
    _JOB["entry"] = entry
    path = JOB_REGISTRY / job_id / f"{OWNER_PID}.json"
    try:
        _write_entry_atomic(path, entry)
        _JOB["entry_path"] = path
        atexit.register(_job_unregister)
    except OSError:
        _JOB["entry_path"] = None
    try:
        signal.signal(signal.SIGTERM, _on_sigterm)
    except (ValueError, OSError):
        pass  # bukan thread utama / platform tanpa SIGTERM — stop-job jatuh ke SIGKILL
    print(f"JOB {job_id}  (hentikan terarah: ps-flashlight-run.py --stop-job {job_id})",
          file=sys.stderr)


def job_update(**fields):
    """Tulis ulang entri registry MILIK proses ini dengan `fields` digabung (mis.
    `slot_claims` ps-run-layer), atomik seperti job_register. Return True bila tertulis;
    False bila job belum terdaftar atau tulis gagal (pemanggil memperingatkan, tak gagal)."""
    entry = _JOB.get("entry")
    if not _JOB.get("id") or entry is None:
        return False
    entry.update(fields)
    path = JOB_REGISTRY / _JOB["id"] / f"{OWNER_PID}.json"
    try:
        _write_entry_atomic(path, entry)
    except OSError:
        return False
    if _JOB.get("entry_path") is None:
        _JOB["entry_path"] = path
        atexit.register(_job_unregister)
    return True


def _registry_entries(job_id=None):
    """{job: [entry...]} dari registry lokal; file rusak dilewati."""
    out = {}
    dirs = [JOB_REGISTRY / job_id] if job_id else (
        sorted(JOB_REGISTRY.iterdir()) if JOB_REGISTRY.is_dir() else [])
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                e = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(e, dict):
                e["_file"] = str(f)
                out.setdefault(d.name, []).append(e)
    return out


def _proc_cmdline(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return None


def entry_state(entry):
    """('alive'|'dead'|'foreign', alasan) untuk satu proses terdaftar.

    Hanya 'alive' yang boleh disinyal. PID baru bermakna bila host, boot, dan PID namespace
    sama dengan pemanggil; cmdline harus masih menyebut skripnya (PID daur-ulang = 'dead').
    """
    if entry.get("host") != OWNER_HOST:
        return "foreign", "foreign-host"
    if OWNER_BOOT and entry.get("boot") and entry.get("boot") != OWNER_BOOT:
        return "dead", "owner-boot-gone"
    if OWNER_NS and entry.get("ns") and entry.get("ns") != OWNER_NS:
        return "foreign", "foreign-pid-ns"
    pid = entry.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return "foreign", "bad-pid"
    if not _pid_alive(pid):
        return "dead", "pid-gone"
    cmd = _proc_cmdline(pid)
    if cmd is not None and entry.get("script") and entry["script"] not in cmd:
        return "dead", "pid-reused"
    return "alive", "alive"


def _job_artifacts(job_id):
    """({'container': [nama], 'network': [nama]}, error) — EKSAK per label psm.job."""
    found, errs = {"container": [], "network": []}, []
    for kind, base in (("container", ["docker", "ps", "-a"]), ("network", ["docker", "network", "ls"])):
        fmt = "{{.Names}}" if kind == "container" else "{{.Name}}"
        try:
            r = subprocess.run([*base, "--filter", f"label={LABEL_JOB}={job_id}", "--format", fmt],
                               capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
        except (subprocess.SubprocessError, OSError) as e:
            errs.append(f"gagal melisting {kind}: {str(e)[-200:]}")
            continue
        if r.returncode != 0:
            errs.append(f"gagal melisting {kind}: {(r.stderr or '').strip()[-200:]}")
            continue
        found[kind] = [n.strip() for n in (r.stdout or "").splitlines() if n.strip()]
    return found, ("; ".join(errs) or None)


def _labelled_artifacts():
    """{job: {'container': [nama], 'network': [nama]}} SEMUA artefak berlabel psm.job (termasuk
    yang prosesnya sudah tiada), dari SATU listing per jenis — bukan dua panggilan docker per
    job: dengan ratusan entri registry, listing per job memakan puluhan menit. Listing yang
    gagal dilewati (jenis itu kosong), seperti _labelled_jobs dulu."""
    out = {}
    for kind, base in (("container", ["docker", "ps", "-a"]), ("network", ["docker", "network", "ls"])):
        name_field = "{{.Names}}" if kind == "container" else "{{.Name}}"
        try:
            r = subprocess.run([*base, "--filter", f"label={LABEL_JOB}",
                                "--format", f'{{{{.Label "{LABEL_JOB}"}}}}\t{name_field}'],
                               capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
        except (subprocess.SubprocessError, OSError):
            continue
        if r.returncode != 0:
            continue
        for line in (r.stdout or "").splitlines():
            job, _, name = line.partition("\t")
            job, name = job.strip(), name.strip()
            if not valid_job_id(job):
                continue
            arts = out.setdefault(job, {"container": [], "network": []})
            if name:
                arts[kind].append(name)
    return out


def prune_dead_registry():
    """Hapus entri registry `<JOB_REGISTRY>/<job>/<pid>.json` yang `entry_state`-nya `dead`
    (PID hilang, PID daur-ulang, atau boot lain), lalu folder job yang jadi kosong. Return jumlah
    entri yang terhapus. `alive` dan `foreign` tak pernah disentuh; gagal hapus (mis. milik uid
    lain) dilewati. Entri mati tak membawa informasi: container yatimnya tetap berlabel pemilik,
    jadi --cleanup-orphans tetap bisa memvonisnya. Tanpa ini proses yang mati tanpa atexit
    (SIGKILL, crash) meninggalkan entri selamanya."""
    pruned = 0
    for job, entries in _registry_entries().items():
        for e in entries:
            try:
                state = entry_state(e)[0]
            except Exception:  # noqa: BLE001 — entri aneh: biarkan, jangan putus sapuan
                continue
            if state != "dead":
                continue
            try:
                Path(e["_file"]).unlink()
                pruned += 1
            except OSError:
                continue
        try:
            (JOB_REGISTRY / job).rmdir()  # hanya bila kosong
        except OSError:
            pass
    return pruned


COMPOSE_DIR_PREFIX = "psm-fl-"          # mkdtemp jalur compose: <tmp>/psm-fl-XXXX
COMPOSE_OWNER_FILE = "psm-owner.json"   # owner_labels() run pembuatnya, ditulis sesudah mkdtemp
_OWNER_FILE_MAX = 4096


def _read_owner_file(path):
    """Label pemilik dari `psm-owner.json` (dict str->str), else None. lstat + O_NOFOLLOW:
    symlink / bukan file biasa / terlalu besar / bukan JSON = tak menamai siapa pun."""
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > _OWNER_FILE_MAX:
            return None
        data = json.loads(os.read(fd, _OWNER_FILE_MAX).decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                             for k, v in data.items()):
        return None
    return data


def prune_dead_compose_dirs():
    """Hapus `<tmp>/psm-fl-*` (folder compose run Lapis 2/4/5) yang pemiliknya terbukti mati.
    Return jumlah folder yang terhapus.

    Run compose yang di-kill paksa tak sempat `_teardown` → folder mkdtemp-nya tertinggal.
    Vonisnya SAMA dgn container: label `psm-owner.json` dinilai `cleanup_decision` — hanya
    `owner-dead`/`owner-boot-gone` yang menghapus. Folder tanpa file itu (run lama, atau run
    hidup yang belum sempat menulisnya), symlink, bukan folder, atau milik uid lain dilewati.
    """
    removed = 0
    root = Path(tempfile.gettempdir())
    try:
        cands = sorted(root.glob(COMPOSE_DIR_PREFIX + "*"))
    except OSError:
        return 0
    euid = os.geteuid() if hasattr(os, "geteuid") else None
    for d in cands:
        try:
            st = os.lstat(d)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode) or (euid is not None and st.st_uid != euid):
            continue
        labels = _read_owner_file(d / COMPOSE_OWNER_FILE)
        if labels is None:
            continue
        try:
            remove = cleanup_decision(labels)[0]
        except Exception:  # noqa: BLE001 — label dari disk, apa pun bisa masuk
            continue
        if not remove:
            continue
        shutil.rmtree(d, ignore_errors=True)
        if not os.path.lexists(d):
            removed += 1
    return removed


# --- Direktori warm (CAP-5): kepercayaan & baca/tulis privat ------------------------
# /tmp dipakai bersama (WSL multi-user): WARM_DIR hanya dipercaya bila direktori NYATA (bukan
# symlink) milik euid ini tanpa bit group/other. Entri di bawahnya dibaca lstat/O_NOFOLLOW;
# entri milik uid lain atau nama yang gagal JOB_RE tak menamai siapa pun.
def warm_dir_status(create=False):
    """('trusted'|'missing'|'untrusted', alasan) untuk fl.WARM_DIR.

    `create` (hanya lookup run `--warm`): buat dgn `os.mkdir(WARM_DIR, 0o700)` lalu `os.chmod`
    0o700 HANYA bila panggilan itu yang membuatnya (umask); path yang sudah ada tak pernah
    di-chmod. Lalu, selalu: `os.lstat` harus direktori nyata ber-`st_uid == os.geteuid()` dan
    `mode & 0o077 == 0`. Cek gagal atau OSError dari mkdir/chmod/lstat = 'untrusted'. Tanpa
    `create`, path yang tak ada = 'missing' (= tak ada keeper).
    """
    if create:
        try:
            os.mkdir(WARM_DIR, 0o700)
            created = True
        except FileExistsError:
            created = False
        except OSError as e:
            return "untrusted", f"mkdir: {e}"
        if created:
            try:
                os.chmod(WARM_DIR, 0o700)
            except OSError as e:
                return "untrusted", f"chmod: {e}"
    try:
        st = os.lstat(WARM_DIR)
    except FileNotFoundError:
        return ("untrusted", "lstat: hilang") if create else ("missing", "tak ada")
    except OSError as e:
        return "untrusted", f"lstat: {e}"
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return "untrusted", "bukan direktori nyata (symlink/berkas)"
    if st.st_uid != os.geteuid():
        return "untrusted", f"milik uid {st.st_uid}, bukan {os.geteuid()}"
    if st.st_mode & 0o077:
        # Milik euid ini (dicek di atas): beri perintah perbaikannya — path yang sudah ada TAK
        # pernah di-chmod skrip ini (bisa saja milik/dipakai pihak lain dengan sengaja).
        return "untrusted", (f"mode {oct(st.st_mode & 0o777)} punya bit group/other — perbaiki: "
                             f"chmod 700 {WARM_DIR}")
    return "trusted", "ok"


def warm_entry_dir(warm_id):
    """`<WARM_DIR>/<warm-id>` bila namanya lolos JOB_RE dan lstat-nya direktori nyata milik
    euid ini; else None (tak menamai siapa pun). Kepercayaan WARM_DIR sendiri dicek pemanggil
    (warm_dir_status)."""
    if not valid_job_id(warm_id):
        return None
    path = WARM_DIR / warm_id
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        return None
    return path


def read_private_json(path):
    """Objek JSON (dict) dari `path` dibuka O_NOFOLLOW: berkas reguler milik euid ini. Symlink,
    milik uid lain, bukan dict, tak terbaca/tak ter-parse = None."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
            return None
        with os.fdopen(fd, "rb") as f:
            fd = None
            data = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        if fd is not None:
            os.close(fd)
    return data if isinstance(data, dict) else None


def write_private_json(path, data):
    """Tulis JSON atomik & privat: tmp bernama unik di folder yang SAMA, dibuka
    `O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW` mode 0600, lalu `os.replace` ke nama final
    (`session.json`, `starting`, `<warm-id>.result.json`). OSError merambat; tmp dibersihkan."""
    path = Path(path)
    tmp = path.parent / f".{path.name}.{OWNER_PID}.{uuid.uuid4().hex[:8]}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def warm_info(warm_id):
    """Isi `session.json`, else `starting`, keeper `warm_id` (dict) — None bila direktorinya tak
    menamai siapa pun atau keduanya tak ter-parse. Hanya membaca; kepercayaan WARM_DIR dicek
    pemanggil."""
    d = warm_entry_dir(warm_id)
    if d is None:
        return None
    for name in (WARM_SESSION, WARM_STARTING):
        info = read_private_json(d / name)
        if info is not None:
            return info
    return None


def _warm_owner_module(job, status):
    """{owner, module} level-job utk job yang punya `<WARM_DIR>/<job>`; None bila tak punya."""
    if status == "missing" or not os.path.lexists(WARM_DIR / job):
        return None
    info = warm_info(job) if status == "trusted" else None
    info = info or {}
    owner, module = info.get("owner"), info.get("module")
    return {"owner": owner if isinstance(owner, str) else None,
            "module": module if isinstance(module, str) else None}


def list_jobs():
    """Ringkas job psm di host ini: proses terdaftar (+status) dan container berlabel.

    Job yang punya `<WARM_DIR>/<job>/` (keeper warm, CAP-5) mendapat `owner` dan `module`
    (realpath, beda dari `processes[].module` yang berupa nama) level-job dari `session.json`,
    else `starting` (null bila keduanya tak ter-parse atau WARM_DIR tak dipercaya). Job lain tak
    punya keduanya: `processes[].cwd` (folder kerja proses) dan `progress_file` mutlak yang
    membedakan dua worktree atas module yang sama. Hanya membaca — tak pernah menghapus.
    """
    reg = _registry_entries()
    docker_ok = docker_available()
    labelled = _labelled_artifacts() if docker_ok else {}
    jobs = sorted(set(reg) | set(labelled))
    warm_status = warm_dir_status()[0]
    out = {"mode": "list-jobs", "host": OWNER_HOST, "docker_available": docker_ok, "jobs": []}
    for job in jobs:
        procs = []
        for e in reg.get(job, []):
            state, reason = entry_state(e)
            procs.append({k: e.get(k) for k in ("pid", "script", "layer", "module", "versions",
                                                "started", "cwd", "progress_file")}
                         | {"state": state, "reason": reason})
        arts = labelled.get(job) or {"container": [], "network": []}
        item = {"job": job, "active": any(p["state"] == "alive" for p in procs),
                "processes": procs, "containers": arts["container"],
                "networks": arts["network"]}
        warm = _warm_owner_module(job, warm_status)
        if warm is not None:
            item.update(warm)
        out["jobs"].append(item)
    return out


def stop_job(job_id, grace=JOB_STOP_GRACE, poll=1.0):
    """Hentikan SATU job: SIGTERM ke prosesnya (bongkar sendiri), SIGKILL bila lewat tenggat,
    lalu hapus artefak berlabel psm.job=<job_id>. Job lain tak tersentuh — pencocokan eksak."""
    res = {"mode": "stop-job", "job": job_id, "signaled": [], "killed": [], "skipped": [],
           "removed": [], "errors": []}
    if not valid_job_id(job_id):
        res["status"] = "rejected"
        res["errors"].append(f"job id tak valid: {job_id!r} (bentuk <module>-<lapis>-<HHMM>-<hex>)")
        return res
    entries = _registry_entries(job_id).get(job_id, [])
    targets = []
    for e in entries:
        state, reason = entry_state(e)
        rec = {"pid": e.get("pid"), "script": e.get("script"), "reason": reason}
        if state != "alive":
            res["skipped"].append(rec)
            if state == "dead":
                try:
                    Path(e["_file"]).unlink(missing_ok=True)
                except OSError:
                    pass
            continue
        try:
            os.kill(e["pid"], signal.SIGTERM)
            res["signaled"].append(rec)
            targets.append(e)
        except ProcessLookupError:
            res["skipped"].append(rec | {"reason": "pid-gone"})
        except OSError as err:
            res["errors"].append(rec | {"error": str(err)})
    deadline = time.monotonic() + grace
    while targets and time.monotonic() < deadline:
        targets = [e for e in targets if entry_state(e)[0] == "alive"]
        if targets:
            time.sleep(poll)
    for e in targets:  # masih hidup sesudah tenggat — cek ulang identitas sebelum SIGKILL
        if entry_state(e)[0] == "alive":
            try:
                os.kill(e["pid"], signal.SIGKILL)
                res["killed"].append({"pid": e["pid"], "script": e.get("script")})
            except OSError:
                pass
    if targets:
        time.sleep(2)
    if docker_available():
        arts, err = _job_artifacts(job_id)
        if err:
            res["errors"].append({"error": err})
        for kind in ("container", "network"):  # container dulu: network tak lepas selama ditempeli
            for name in arts[kind]:
                status, rerr = _remove_artifact(kind, name)
                if status == "error":
                    res["errors"].append({"kind": kind, "name": name, "error": rerr})
                elif status == "removed":
                    res["removed"].append({"kind": kind, "name": name})
    try:
        (JOB_REGISTRY / job_id).rmdir()
    except OSError:
        pass
    if not (res["signaled"] or res["removed"] or res["killed"]):
        res["status"] = "not-found"
    else:
        res["status"] = "partial" if res["errors"] else "stopped"
    return res


def pull_image(image, timeout):
    """`docker pull` berlog kemajuan. Return pesan error, atau None bila sukses."""
    with phase("pull", timeout, image) as ph:
        try:
            p = subprocess.run(["docker", "pull", image], capture_output=True, text=True,
                               timeout=timeout)
        except subprocess.TimeoutExpired:
            ph.status = "timeout"
            return f"timeout pull {image}"
        if p.returncode != 0:
            ph.status = "gagal"
            return f"gagal pull {image}: {p.stderr.strip()[-300:]}"
    return None


def _health_status(container):
    """Status health container: 'healthy'|'unhealthy'|'starting'|'nohealth'|'gone'|'unknown'."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "--format",
             "{{if .State.Health}}{{.State.Health.Status}}{{else}}nohealth{{end}}", container],
            capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "unknown"  # daemon tersendat — poll berikutnya mencoba lagi sampai deadline
    if r.returncode != 0:
        return "gone"
    return (r.stdout or "").strip() or "unknown"


def wait_healthy(container, timeout, poll=3.0):
    """Poll status health sampai 'healthy' / 'unhealthy' / timeout. Return (ok, status)."""
    with phase("wait-healthy", timeout, container) as ph:
        deadline = time.monotonic() + timeout
        last = "unknown"
        while time.monotonic() < deadline:
            last = _health_status(container)
            ph.detail = f"{container} {last}"
            if last == "healthy":
                return True, "healthy"
            if last in ("unhealthy", "gone"):
                ph.status = last
                return False, last
            time.sleep(poll)
        ph.status = f"timeout({last})"
        return False, f"timeout ({last})"


def _logs(container):
    try:
        r = subprocess.run(["docker", "logs", container], capture_output=True, text=True,
                           timeout=DOCKER_CMD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "(docker logs timeout)"
    return (r.stdout or "") + (r.stderr or "")


EXTRA_MOUNT_PREFIX = "/ps-extra-src-"


def extra_mount_path(index):
    """Titik mount read-only module PENDAMPING ke-`index` (Lapis 4, `psm_e2e_extra_modules`).

    Terpisah dari /ps-module-src: module yang DIUJI tetap satu-satunya yang menempati mount itu,
    pendamping di-install dari mount-nya sendiri ($SRC INSTALL_BLOCK_SH)."""
    return f"{EXTRA_MOUNT_PREFIX}{int(index)}"


def parse_extra_modules(raw):
    """Daftar folder module PENDAMPING -> ([{"name", "path"}], None) | (None, pesan).

    `raw` = list path atau string dipisah koma (psm_e2e_extra_modules). Satu pemilik untuk
    runner (mount + install) dan plan/agregat (sidik), jadi keduanya melihat folder yang sama:
    - path disimpan ABSOLUT: bentuk relatif jadi bind source file compose di mkdtemp() dan Docker
      me-resolve-nya terhadap folder compose -> mount KOSONG -> 8.1/9.1 pulang 0 tanpa meng-install
      apa pun (terbukti 2026-11-29, bankwire 9.1.4). Relatif = terhadap cwd pemanggil; resolver
      config sudah mengubahnya jadi absolut terhadap root project.
    - root checkout (tanpa `config.xml`/`<nama>.php`) yang punya `modules/<nama>` diturunkan ke
      folder module sungguhan: menyalin root sebagai modules/<nama> membentuk pohon tanpa
      config.xml -> 1.7.8 gagal ("could not be found on Addons"), 8.x/9.x diam-diam MENGUNDUH
      module resmi dan dunia yang diuji bukan yang ditunjuk (2026-11-23).
    Nama module = nama folder (konvensi PS); nama ganda di-install sekali. Folder tak ada =
    kesalahan PANGGIL (exit 2), bukan vonis lapis."""
    if raw is None:
        return [], None
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    out, seen = [], set()
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        d = Path(item.strip()).expanduser().resolve()
        if not d.is_dir():
            return None, f"folder module pendamping tak ada: {item.strip()}"
        inner = d / "modules" / d.name
        if not ((d / "config.xml").is_file() or (d / f"{d.name}.php").is_file()) and inner.is_dir():
            d = inner
        if d.name in seen:
            continue
        seen.add(d.name)
        out.append({"name": d.name, "path": str(d)})
    return out, None


# --- Container resource limits -----------------------------------------------------------
# Every flashlight boot (Layers 2/4/5, fact and perf probes, warm keepers) goes through the two
# bring-up paths below, so the limits live here. Without them one runaway PHP or MariaDB process
# can take the whole host while several sessions share a daemon. Swap is pinned to the memory
# value (no extra swap): a container that outgrows its limit gets an OOM kill that `_teardown`
# reports, instead of quietly slowing every other run. Empty or 0 = no limit for that value.
# Defaults mirror PSM_DEFAULTS of the config resolver (a drift test keeps them equal).
DEFAULT_PS_MEMORY = "2g"
DEFAULT_PS_CPUS = "2"
DEFAULT_DB_MEMORY = "1g"
DEFAULT_DB_CPUS = "1"
# Layer 4 browser. A module can load heavy code in the page (an AI model in a worker): a real one
# passed 2g with a single spec. Its CPU limit has no config key.
DEFAULT_BROWSER_MEMORY = "4g"
BROWSER_CPUS = "2"
DEFAULT_CONTAINER_LIMITS = {"ps": {"memory": DEFAULT_PS_MEMORY, "cpus": DEFAULT_PS_CPUS},
                            "db": {"memory": DEFAULT_DB_MEMORY, "cpus": DEFAULT_DB_CPUS},
                            "browser": {"memory": DEFAULT_BROWSER_MEMORY, "cpus": BROWSER_CPUS}}
CONTAINER_LIMITS = {svc: dict(v) for svc, v in DEFAULT_CONTAINER_LIMITS.items()}
LIMIT_CONFIG_KEYS = {
    "psm_flashlight_ps_memory": ("ps", "memory"),
    "psm_flashlight_ps_cpus": ("ps", "cpus"),
    "psm_flashlight_db_memory": ("db", "memory"),
    "psm_flashlight_db_cpus": ("db", "cpus"),
    "psm_e2e_browser_memory": ("browser", "memory"),
}
_LIMIT_MEMORY_RE = re.compile(r"^[1-9][0-9]*[kmg]$")  # a unit is required: a bare "2" is 2 bytes
_LIMIT_CPUS_RE = re.compile(r"^[0-9]+(\.[0-9]+)?$")


def normalize_limit(key, raw):
    """One limit value from config -> the string handed to docker; "" = no limit.

    A value docker would reject, or would read as something else, raises CellConfigError.
    """
    kind = LIMIT_CONFIG_KEYS[key][1]
    val = "" if raw is None else str(raw).strip().lower()
    if val in ("", "0"):
        return ""
    if kind == "memory":
        if not _LIMIT_MEMORY_RE.match(val):
            raise CellConfigError(f"{key}: {raw!r} bukan ukuran memori seperti 2g atau 512m "
                                  "(kosong atau 0 = tanpa batas)")
        return val
    if not _LIMIT_CPUS_RE.match(val) or float(val) <= 0:
        raise CellConfigError(f"{key}: {raw!r} bukan jumlah CPU seperti 2 atau 1.5 "
                              "(kosong atau 0 = tanpa batas)")
    return val


def set_container_limits(cfg):
    """Apply the limit keys present in a resolved config; absent keys keep their current value.

    All values are checked before any is applied. Bad value -> CellConfigError.
    """
    new = {key: normalize_limit(key, cfg[key]) for key in LIMIT_CONFIG_KEYS if key in cfg}
    for key, val in new.items():
        svc, kind = LIMIT_CONFIG_KEYS[key]
        CONTAINER_LIMITS[svc][kind] = val


def _limit_flags(service):
    """`docker run` flags for one service (`ps`, `db` or `browser`)."""
    lim = CONTAINER_LIMITS.get(service, {})
    flags = []
    if lim.get("memory"):
        flags += ["--memory", lim["memory"], "--memory-swap", lim["memory"]]
    if lim.get("cpus"):
        flags += ["--cpus", lim["cpus"]]
    return flags


def _compose_limits_yaml(service):
    """The same limits as service-level compose keys (4-space indent)."""
    lim = CONTAINER_LIMITS.get(service, {})
    out = ""
    if lim.get("memory"):
        out += f"    mem_limit: {lim['memory']}\n    memswap_limit: {lim['memory']}\n"
    if lim.get("cpus"):
        out += f"    cpus: {lim['cpus']}\n"
    return out


def _oom_services(session):
    """Services of this session whose container had a process killed at its memory limit.

    Docker sets State.OOMKilled on any OOM kill inside the container, also when the victim is an
    exec'd process and the container keeps running. Any docker trouble here reads as "none".
    """
    try:
        if session.get("mode") == "compose":
            if not session.get("compose_file"):
                return []
            q = subprocess.run(["docker", "compose", "-f", session["compose_file"], "-p",
                                session["project"], "ps", "-a", "-q"],
                               capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
            ids = q.stdout.split() if q.returncode == 0 else []
        else:
            ids = [c for c in (session.get("ps_container"), session.get("db")) if c]
        if not ids:
            return []
        r = subprocess.run(["docker", "inspect", "--format",
                            "{{.Name}} {{.State.OOMKilled}}", *ids],
                           capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return []
    hit = []
    for line in (r.stdout or "").splitlines():
        name, _, flag = line.strip().rpartition(" ")
        if flag == "true":
            svc = "db" if re.search(r"-db-", name) else "ps"
            if svc not in hit:
                hit.append(svc)
    return sorted(hit)


# Docker hands every new network a large block of its default address pools, about thirty in all.
# Many shops at once empty them, and the next boot failed although the machine had room (prestawp
# 2026-12-31, one of six browser containers). Then a network asks for a small block by itself, out
# of a range reserved for tests (RFC 2544; its first half is left to VPN tools that use it).
POOLS_EMPTY_RE = re.compile(r"address pools? (have|has) been fully subnetted|"
                            r"could not find an available,? non-overlapping IPv4 address pool", re.I)
SUBNET_TAKEN_RE = re.compile(r"pool overlaps with other one", re.I)
SPARE_RANGE = ipaddress.ip_network("198.19.0.0/16")
SPARE_TRIES = 5


def spare_subnet():
    """A random /28 (13 containers) of SPARE_RANGE. Runs do not see each other's choice; one that
    is taken makes docker refuse, and the caller draws again."""
    block = random.randrange(SPARE_RANGE.num_addresses // 16)
    return f"{SPARE_RANGE[block * 16]}/28"


def with_spare_subnet(attempt):
    """`attempt(subnet)` -> CompletedProcess: first with None (docker chooses), and with spare
    subnets only after docker said its pools are empty. Returns the last result."""
    cp = attempt(None)
    for _ in range(SPARE_TRIES):
        err = cp.stderr or ""
        if cp.returncode == 0 or not (POOLS_EMPTY_RE.search(err) or SUBNET_TAKEN_RE.search(err)):
            break
        cp = attempt(spare_subnet())
    return cp


def _compose_file_text(db_image, image_ref, ps_domain, module_dir, publish=None, *,
                       slot_cost=None, extra_module_dirs=None, subnet=None):
    """docker-compose ephemeral: mariadb (healthcheck) + flashlight (depends_on healthy).

    `publish` (opsional, mis. '8000:80') memetakan port HTTP flashlight ke host —
    dipakai pemanggil yang perlu menjangkau PS dari luar container (mis. Lapis 4
    browser E2E lewat Playwright). Default None = tak ada port terpublish (perilaku
    lama; uji phpstan cukup lewat `docker exec`).

    `slot_cost` (keyword) = label `psm.slots=<n>` di service `ps:` SAJA (slot_labels) —
    diberi hanya oleh ps-e2e-run; DB, network dan Lapis 2/5 tak pernah dihitung.

    `extra_module_dirs` (keyword) = folder module PENDAMPING (path absolut), di-mount read-only
    ke extra_mount_path(i); yang meng-install-nya pemanggil (Lapis 4).

    `subnet` (keyword) = address block of the network, None = docker chooses (with_spare_subnet).
    """
    return (
        "services:\n"
        "  db:\n"
        f"    image: {db_image}\n"
        + _compose_labels_yaml(4)
        + _compose_limits_yaml("db") +
        "    healthcheck:\n"
        '      test: ["CMD", "healthcheck.sh", "--connect"]\n'
        "      interval: 5s\n"
        "      timeout: 10s\n"
        "      retries: 20\n"
        "    environment:\n"
        f"      MYSQL_USER: {DB_USER}\n"
        f"      MYSQL_PASSWORD: {DB_PASSWORD}\n"
        f"      MYSQL_ROOT_PASSWORD: {DB_PASSWORD}\n"
        f"      MYSQL_DATABASE: {DB_NAME}\n"
        "  ps:\n"
        f"    image: {image_ref}\n"
        + _compose_labels_yaml(4, slot_labels(slot_cost))
        + _compose_limits_yaml("ps") +
        "    depends_on:\n"
        "      db:\n"
        "        condition: service_healthy\n"
        "    environment:\n"
        f"      PS_DOMAIN: {ps_domain}\n"
        "      MYSQL_HOST: db\n"
        '      MYSQL_PORT: "3306"\n'
        f"      MYSQL_USER: {DB_USER}\n"
        f"      MYSQL_PASSWORD: {DB_PASSWORD}\n"
        f"      MYSQL_DATABASE: {DB_NAME}\n"
        + (f'    ports:\n      - "{publish}"\n' if publish else "")
        + "    volumes:\n"
        f"      - {module_dir}:/ps-module-src:ro\n"
        + "".join(f"      - {d}:{extra_mount_path(i)}:ro\n"
                  for i, d in enumerate(extra_module_dirs or []))
        # Network default compose diberi label yang sama: `docker compose down -v` memang
        # membereskannya di jalur normal, tapi run yang di-kill paksa meninggalkannya —
        # dan tanpa label, pembersih tak punya bukti untuk menghapusnya.
        + "networks:\n"
        "  default:\n"
        + _compose_labels_yaml(4)
        + (f"    ipam:\n      config:\n        - subnet: {subnet}\n" if subnet else "")
    )


CONTAINER_PREFIX = "psm-fl"  # SATU prefix untuk KEDUA orkestrator — lihat _project_name

# Label kepemilikan — jawaban mesin untuk "run MANA yang memiliki artefak ini".
# Nama container hanya bisa menjawab "milik psm-validate" (prefix), TAK PERNAH "milik run ini":
# itu sebabnya perintah pembersih lama (`--filter name=psm-fl | xargs docker rm -f`) ikut
# membunuh run sesi lain yang sedang jalan. Tiga label ini yang membuat cleanup_orphans() bisa
# MEMBUKTIKAN kepemilikan sebelum menghapus — prefix cuma menyaring kandidat, label yang memvonis.
LABEL_RUN = "psm.run"                # id run, unik per proses
LABEL_OWNER_PID = "psm.owner-pid"    # PID proses pemilik — probe hidup/mati
LABEL_OWNER_HOST = "psm.owner-host"  # host penulis label; PID lokal tak bermakna lintas host
# PID hanya identitas bila DUA konteks ini sama. Hostname saja TIDAK membuktikannya:
# dua distro WSL2 memakai hostname Windows yang sama dan berbagi satu daemon Docker, tapi
# PID namespace-nya terpisah — PID 4242 yang hidup di distro A tak terlihat dari distro B,
# jadi run yang sedang jalan akan divonis "mati" dan dibunuh (kelas arch-9 yang sama, cuma
# lewat pintu lain). boot-id memisahkan sebelum/sesudah reboot: PID dari boot yang sudah
# lewat MUSTAHIL masih hidup, jadi artefaknya bisa direklaim alih-alih tersangkut selamanya
# karena PID-nya kebetulan didaur-ulang proses lain.
LABEL_OWNER_BOOT = "psm.owner-boot"  # boot-id kernel — beda boot = pemilik pasti sudah mati
LABEL_OWNER_NS = "psm.owner-ns"      # inode PID namespace — beda ns = PID tak bisa dinilai
# Biaya slot Lapis 4 (cell-contract.md > Config keys > psm_e2e_slots): HANYA di container PS
# yang di-boot ps-e2e-run (`--slot-cost`). Dijumlah lintas SELURUH daemon oleh ps-run-layer.
LABEL_SLOTS = "psm.slots"
CLEANUP_FLAG = "--cleanup-orphans"   # disulih ke argparse & dikunci gerbang prosa (lihat test)
RUN_ID = uuid.uuid4().hex[:12]
OWNER_PID = os.getpid()
OWNER_HOST = socket.gethostname()


def _read_boot_id():
    """boot-id kernel, atau None bila platform tak menyediakannya (mis. non-Linux)."""
    try:
        return pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    except OSError:
        return None


def _read_pid_ns():
    """Inode PID namespace proses ini, atau None bila tak terbaca."""
    try:
        return str(os.stat("/proc/self/ns/pid").st_ino)
    except OSError:
        return None


OWNER_BOOT = _read_boot_id()
OWNER_NS = _read_pid_ns()


def owner_labels():
    """Label kepemilikan run INI — satu sumber untuk kedua orkestrator.

    Compose dan manual WAJIB memakai fungsi ini, bukan menuliskan pasangan label sendiri:
    satu jalur yang tercecer = artefaknya tak bisa dibuktikan mati, lalu bocor selamanya
    (pembersih menolak menghapus apa yang tak berlabel — lihat cleanup_decision).
    """
    lab = {LABEL_RUN: RUN_ID, LABEL_OWNER_PID: str(OWNER_PID), LABEL_OWNER_HOST: OWNER_HOST}
    if _JOB["id"]:
        lab[LABEL_JOB] = _JOB["id"]  # target --stop-job; bukan syarat cleanup_decision
    # Hanya dicap bila platform ini bisa menghasilkannya — supaya syarat kelengkapan di
    # cleanup_decision menuntut persis yang bisa ditulis di sini, tak lebih.
    if OWNER_BOOT:
        lab[LABEL_OWNER_BOOT] = OWNER_BOOT
    if OWNER_NS:
        lab[LABEL_OWNER_NS] = OWNER_NS
    return lab


def slot_labels(slot_cost):
    """Label `psm.slots=<cost>` untuk container PS SAJA, TERPISAH dari owner_labels().

    Hanya proses yang menjalankan bring-up Lapis 4 (ps-e2e-run, `--slot-cost`, default 1)
    yang memberi cost; Lapis 2/5 memanggil tanpa cost -> {} (container mereka tak pernah
    dihitung). Hitungan slot sedaemon (daemon_slot_usage) menjumlah label ini.
    """
    if slot_cost is None:
        return {}
    return {LABEL_SLOTS: str(slot_cost)}


def _label_flags(extra=None):
    """owner_labels() (+ `extra`) sebagai argumen CLI docker (`--label k=v` berulang)."""
    flags = []
    for k, v in {**owner_labels(), **(extra or {})}.items():
        flags += ["--label", f"{k}={v}"]
    return flags


def _compose_labels_yaml(indent, extra=None):
    """owner_labels() (+ `extra`) sebagai blok `labels:` YAML pada indentasi tertentu."""
    pad = " " * indent
    out = f"{pad}labels:\n"
    for k, v in {**owner_labels(), **(extra or {})}.items():
        out += f"{pad}  {k}: {json.dumps(v)}\n"
    return out


def _project_name(full_ver):
    """Nama project compose — ber-prefix sama dgn jalur manual (CONTAINER_PREFIX).

    Dulu compose memakai `psmfl<ver><uid>` sementara jalur manual memakai `psm-fl-ps-<uid>`:
    dua konvensi untuk satu pertanyaan ("container mana milik skrip ini"). Akibatnya perintah
    pembersihan port-bocor `--filter name=psmfl` TIDAK cocok dgn container jalur manual —
    justru jalur yang dipakai saat `docker compose` absen, dan yang memegang port host. Satu
    prefix = satu filter (`--filter name=psm-fl`) menangkap keduanya.
    """
    v = re.sub(r"[^a-z0-9]", "", full_ver.lower())
    return f"{CONTAINER_PREFIX}-{_name_infix()}{v}-{uuid.uuid4().hex[:8]}"


# Tanda docker gagal bind port host — sesi/versi lain menyambar port di jendela race (TOCTOU)
# antara probe socket ditutup dan docker mem-bind. Pemanggil (ps-e2e-run) mundur ke port
# ephemeral dan mengulang sekali; END fase dicap `port-bentrok`, bukan `gagal`, supaya log
# kemajuan tak membaca retry rutin sebagai error.
PORT_CONFLICT_SIGNS = ("already allocated", "address already in use",
                       "ports are not available", "failed to bind host port",
                       "bind: address already in use")


def is_port_conflict(err):
    """True bila pesan error bring-up menandakan tabrakan port host (bukan kegagalan lain)."""
    low = (err or "").lower()
    return any(sign in low for sign in PORT_CONFLICT_SIGNS)


def _bring_up_status(err):
    """Status END fase bring-up yang gagal: `port-bentrok` (retry rutin) atau `gagal`."""
    return "port-bentrok" if is_port_conflict(err) else "gagal"


def _bring_up_compose(module_dir, full_ver, image_ref, db_image, ps_domain, op_timeout, publish=None,
                      *, slot_cost=None, extra_module_dirs=None):
    with phase("bring-up", op_timeout, "compose") as ph:
        session, err = _bring_up_compose_inner(module_dir, full_ver, image_ref, db_image,
                                               ps_domain, op_timeout, publish,
                                               slot_cost=slot_cost,
                                               extra_module_dirs=extra_module_dirs)
        if err:
            ph.status = _bring_up_status(err)
        return session, err


def _bring_up_compose_inner(module_dir, full_ver, image_ref, db_image, ps_domain, op_timeout,
                            publish=None, *, slot_cost=None, extra_module_dirs=None):
    proj = _project_name(full_ver)
    tmpdir = tempfile.mkdtemp(prefix=COMPOSE_DIR_PREFIX)
    # Label pemilik DULU (sebelum file compose): run yang di-kill paksa sesudah titik ini
    # meninggalkan folder yang bisa direklaim --cleanup-orphans (prune_dead_compose_dirs).
    (Path(tmpdir) / COMPOSE_OWNER_FILE).write_text(json.dumps(owner_labels()), encoding="utf-8")
    compose_path = Path(tmpdir) / "docker-compose.yml"

    def up_with(subnet):
        compose_path.write_text(_compose_file_text(db_image, image_ref, ps_domain, module_dir, publish,
                                                   slot_cost=slot_cost, subnet=subnet,
                                                   extra_module_dirs=extra_module_dirs),
                                encoding="utf-8")
        return subprocess.run(["docker", "compose", "-f", str(compose_path), "-p", proj, "up", "-d"],
                              capture_output=True, text=True, timeout=op_timeout)

    session = {"mode": "compose", "project": proj, "compose_file": str(compose_path),
               "tmpdir": tmpdir, "ps_container": None}
    try:
        up = with_spare_subnet(up_with)
    except subprocess.TimeoutExpired:
        return session, f"timeout docker compose up ({op_timeout}s) — daemon Docker tersendat?"
    if up.returncode != 0:
        return session, f"docker compose up gagal: {up.stderr.strip()[-300:]}"
    try:
        q = subprocess.run(["docker", "compose", "-f", str(compose_path), "-p", proj, "ps", "-q", "ps"],
                           capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return session, "timeout docker compose ps — daemon Docker tersendat?"
    cid = [c for c in (q.stdout or "").strip().splitlines() if c]
    if not cid:
        return session, "tak bisa resolve container flashlight dari compose"
    session["ps_container"] = cid[0]
    return session, None


def _bring_up_manual(module_dir, image_ref, db_image, ps_domain, startup_timeout, publish=None,
                     *, slot_cost=None, extra_module_dirs=None):
    with phase("bring-up", None, "manual") as ph:
        try:
            session, err = _bring_up_manual_inner(module_dir, image_ref, db_image, ps_domain,
                                                  startup_timeout, publish, slot_cost=slot_cost,
                                                  extra_module_dirs=extra_module_dirs)
        except subprocess.TimeoutExpired as e:
            # Sesi parsial (network/DB sudah dibuat) tetap dibongkar pemanggil lewat _teardown;
            # nama-namanya deterministik dari uid, jadi direkonstruksi di _MANUAL_PARTIAL.
            session = _MANUAL_PARTIAL.pop("session", None)
            err = f"timeout perintah docker ({' '.join(map(str, e.cmd[:3]))}) — daemon Docker tersendat?"
        if err:
            ph.status = _bring_up_status(err)
        return session, err


_MANUAL_PARTIAL = {}


def _bring_up_manual_inner(module_dir, image_ref, db_image, ps_domain, startup_timeout, publish=None,
                           *, slot_cost=None, extra_module_dirs=None):
    uid = uuid.uuid4().hex[:8]
    session = {"mode": "manual", "network": f"{CONTAINER_PREFIX}-{_name_infix()}net-{uid}",
               "db": f"{CONTAINER_PREFIX}-{_name_infix()}db-{uid}", "ps_container": f"{CONTAINER_PREFIX}-{_name_infix()}ps-{uid}"}
    _MANUAL_PARTIAL["session"] = session
    n = with_spare_subnet(lambda subnet: subprocess.run(
        ["docker", "network", "create", *_label_flags(), *(["--subnet", subnet] if subnet else []),
         session["network"]],
        capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT))
    if n.returncode != 0:
        return session, f"gagal buat network: {n.stderr.strip()[-200:]}"
    db = subprocess.run(
        ["docker", "run", "-d", "--name", session["db"], *_label_flags(), *_limit_flags("db"),
         "--network", session["network"], "--network-alias", "db",
         "-e", f"MYSQL_USER={DB_USER}", "-e", f"MYSQL_PASSWORD={DB_PASSWORD}",
         "-e", f"MYSQL_ROOT_PASSWORD={DB_PASSWORD}", "-e", f"MYSQL_DATABASE={DB_NAME}",
         "--health-cmd", "healthcheck.sh --connect", "--health-interval", "5s",
         "--health-timeout", "10s", "--health-retries", "20", db_image],
        capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    if db.returncode != 0:
        return session, f"gagal start DB: {db.stderr.strip()[-200:]}"
    ok, status = wait_healthy(session["db"], startup_timeout)
    if not ok:
        return session, f"DB tak jadi healthy ({status})"
    ps = subprocess.run(
        ["docker", "run", "-d", "--name", session["ps_container"],
         *_label_flags(slot_labels(slot_cost)), *_limit_flags("ps"),
         "--network", session["network"],
         "-e", f"PS_DOMAIN={ps_domain}", "-e", "MYSQL_HOST=db", "-e", "MYSQL_PORT=3306",
         "-e", f"MYSQL_USER={DB_USER}", "-e", f"MYSQL_PASSWORD={DB_PASSWORD}",
         "-e", f"MYSQL_DATABASE={DB_NAME}",
         *(["-p", publish] if publish else []),
         "-v", f"{module_dir}:/ps-module-src:ro",
         *[a for i, d in enumerate(extra_module_dirs or [])
           for a in ("-v", f"{d}:{extra_mount_path(i)}:ro")],
         image_ref],
        capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    _MANUAL_PARTIAL.pop("session", None)
    if ps.returncode != 0:
        return session, f"gagal start flashlight: {ps.stderr.strip()[-200:]}"
    return session, None


def _exec(session, env, inner, timeout):
    env_args = []
    for k, v in env.items():
        env_args += ["-e", f"{k}={v}"]
    if session["mode"] == "compose":
        cmd = ["docker", "compose", "-f", session["compose_file"], "-p", session["project"],
               "exec", "-T", *env_args, "ps", "sh", "-c", inner]
    else:
        cmd = ["docker", "exec", *env_args, session["ps_container"], "sh", "-c", inner]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _teardown_cmd(cmd, ph):
    """Satu perintah bongkar berbatas waktu. Timeout tak fatal: artefak berlabel milik run ini
    jadi yatim setelah proses keluar, dan `--cleanup-orphans` yang membereskannya."""
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    except subprocess.TimeoutExpired:
        note = "timeout(sisa-artefak: jalankan --cleanup-orphans)"
        ph.status = f"{ph.status}; {note}" if str(ph.status).startswith("oom(") else note


def _teardown(session):
    if not session:
        return
    with phase("teardown", None, session.get("mode", "")) as ph:
        # Read before anything is removed: the flag dies with the container. The END line of
        # this phase is where the run's reader learns that a result may come from a killed
        # process (phpstan, install, a PHP snippet) and which setting to raise.
        oom = _oom_services(session)
        if oom:
            ph.status = "oom(" + ",".join(
                f"{svc}: batas {CONTAINER_LIMITS[svc]['memory'] or 'tanpa batas'}, naikkan "
                f"psm_flashlight_{svc}_memory" for svc in oom) + ")"
            print("PERINGATAN: proses di container " + "/".join(oom) + " dimatikan karena batas "
                  "memori — hasil run ini bisa tak lengkap; naikkan "
                  + ", ".join(f"psm_flashlight_{svc}_memory" for svc in oom)
                  + " di config project lalu ulangi.", file=sys.stderr)
        if session.get("mode") == "compose":
            if session.get("compose_file"):
                # `-t 0`: container + DB-nya dibuang utuh (`-v`), jadi tenggat stop yang sopan
                # (default 10 dtk per container) cuma menunggu shutdown yang hasilnya tak
                # dipakai siapa pun — ±20 dtk di jalur kritis tiap boot. Jalur manual sudah
                # setara (`docker rm -f -v`, SIGKILL langsung).
                _teardown_cmd(["docker", "compose", "-f", session["compose_file"],
                               "-p", session["project"], "down", "-v", "-t", "0"], ph)
            if session.get("tmpdir"):
                shutil.rmtree(session["tmpdir"], ignore_errors=True)
        else:
            # `-v` (lewat _rm_command, sama dgn --cleanup-orphans) setara `compose down -v`: tanpa
            # itu tiap run manual meninggalkan volume anonim DB ~200 MB tak berlabel yang tak
            # bisa direklaim siapa pun selain `prune` (dilarang).
            for c in (session.get("ps_container"), session.get("db")):
                if c:
                    _teardown_cmd(_rm_command("container", c), ph)
            if session.get("network"):
                _teardown_cmd(["docker", "network", "rm", session["network"]], ph)


def _pid_alive(pid):
    """True bila proses `pid` masih hidup di host ini.

    Ketidakpastian dibaca sebagai HIDUP: probe yang tak bisa memutuskan (izin, OSError)
    membuat pembersih melewati artefak itu. Arah gagalnya sengaja: PID daur-ulang cuma
    menyisakan sampah, sedangkan menebak "mati" berarti membunuh run yang sedang jalan.
    """
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except (PermissionError, OSError, OverflowError, ValueError):
        # OverflowError (PID di luar jangkauan C) BUKAN OSError: tanpa disebut di sini ia
        # menembus pemanggil & mematikan seluruh sweep di tengah jalan — sesudah sebagian
        # artefak terlanjur dihapus tapi belum dilaporkan.
        return True


def cleanup_decision(labels):
    """(hapus?, alasan) untuk satu artefak — SATU tempat aturan kepemilikan hidup.

    Default TOLAK: hanya `owner-dead` yang menghapus. Tiap alasan lain adalah kalimat jujur
    tentang APA yang tak bisa dibuktikan, bukan kegagalan.
    """
    if not labels.get(LABEL_RUN):
        return False, "no-owner-label"
    if labels.get(LABEL_OWNER_HOST) != OWNER_HOST:
        return False, "foreign-host"      # PID di label tak bermakna di host ini
    # Konteks PID diperiksa SEBELUM PID-nya sendiri: angka yang sama menunjuk proses berbeda
    # di boot lain / namespace lain. Syaratnya dituntut hanya untuk konteks yang platform ini
    # sendiri bisa tulis (lihat owner_labels), jadi artefak kita sendiri tak pernah tersangkut.
    if OWNER_BOOT:
        boot = labels.get(LABEL_OWNER_BOOT)
        if not boot:
            return False, "incomplete-owner-labels"
        if boot != OWNER_BOOT:
            # Mesin sudah reboot sejak artefak dibuat: pemiliknya MUSTAHIL masih hidup, dan
            # PID-nya kini bisa saja dipakai proses lain — membacanya "hidup" justru salah.
            return True, "owner-boot-gone"
    if OWNER_NS:
        ns = labels.get(LABEL_OWNER_NS)
        if not ns:
            return False, "incomplete-owner-labels"
        if ns != OWNER_NS:
            return False, "foreign-pid-ns"   # PID namespace lain — liveness tak terbaca dari sini
    raw = labels.get(LABEL_OWNER_PID) or ""
    # isdecimal, bukan isdigit: "²".isdigit() True tapi int("²") melempar ValueError — fungsi
    # yang tugasnya MENGKLASIFIKASI label rusak justru mati oleh salah satunya. pid <= 0 juga
    # ditolak: os.kill(0, 0) menyasar process group PEMANGGIL dan selalu sukses, jadi "0" akan
    # dibaca owner-alive selamanya dengan alasan yang bohong.
    if not raw.isdecimal() or int(raw) <= 0:
        return False, "bad-owner-pid"
    if _pid_alive(int(raw)):
        return False, "owner-alive"       # run sesi lain (atau run ini sendiri) masih jalan
    return True, "owner-dead"


OWNER_LABEL_KEYS = (LABEL_RUN, LABEL_OWNER_PID, LABEL_OWNER_HOST, LABEL_OWNER_BOOT,
                    LABEL_OWNER_NS)


def _list_artifacts(kind):
    """([{name, labels}], error) artefak psm-fl — container atau network.

    Prefix nama hanya MENYARING kandidat (batasi ke wilayah psm-validate); yang memvonis
    hapus/lewati tetap label lewat cleanup_decision. Artefak lama tanpa label ikut terjaring
    justru supaya bisa dilaporkan, bukan supaya bisa dihapus.

    Label diambil per-key lewat `{{.Label "k"}}`, BUKAN dengan mem-parse `{{.Labels}}` yang
    menggabungkan semua label (termasuk warisan image) jadi satu string dipisah koma: nilai
    yang memuat koma di sana memecah diri jadi pasangan palsu, dan pasangan palsu bernama
    `psm.*` berarti kepemilikan bisa dikarang.
    """
    name_field = "{{.Names}}" if kind == "container" else "{{.Name}}"
    fmt = "\t".join([name_field] + [f'{{{{.Label "{k}"}}}}' for k in OWNER_LABEL_KEYS])
    if kind == "container":
        cmd = ["docker", "ps", "-a", "--filter", f"name={CONTAINER_PREFIX}", "--format", fmt]
    else:
        cmd = ["docker", "network", "ls", "--filter", f"name={CONTAINER_PREFIX}", "--format", fmt]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (subprocess.SubprocessError, OSError) as e:
        return [], f"gagal melisting {kind}: {str(e)[-200:]}"
    if r.returncode != 0:
        return [], f"gagal melisting {kind}: {(r.stderr or '').strip()[-200:]}"
    items = []
    for line in (r.stdout or "").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        name = parts[0].strip()
        # `--filter name=` docker adalah pencocokan SUBSTRING: container pihak ketiga bernama
        # `my-psm-fl-notes` ikut terjaring. Ia takkan pernah dihapus (tak berlabel), tapi tanpa
        # saringan ini ia muncul di laporan lengkap dengan saran `docker rm -f` — laporan yang
        # menganjurkan menghapus milik orang lain.
        if not name.startswith(CONTAINER_PREFIX + "-"):
            continue
        labels = {k: v.strip() for k, v in zip(OWNER_LABEL_KEYS, parts[1:]) if v.strip()}
        items.append({"name": name, "labels": labels})
    return items, None


def _rm_command(kind, name):
    # `-v` mencerminkan `compose down -v` di jalur teardown normal: container DB membawa
    # volume anonim dari image-nya, dan tanpa ini tiap orphan meninggalkan volume ratusan MB
    # yang tak berlabel, tak terlihat di `docker ps`, dan tak bisa direklaim pembersih ini lagi.
    return (["docker", "rm", "-f", "-v", name] if kind == "container"
            else ["docker", "network", "rm", name])


def _remove_artifact(kind, name):
    """(status, error): 'removed' | 'already-gone' | 'error'."""
    try:
        r = subprocess.run(_rm_command(kind, name), capture_output=True, text=True, timeout=60)
    except (subprocess.SubprocessError, OSError) as e:
        return "error", str(e)[-200:]
    if r.returncode == 0:
        return "removed", None
    err = (r.stderr or "").strip()
    # Balapan normal, bukan kegagalan: run pemilik membongkar sendiri antara kita melisting
    # dan menghapus. Tanpa cabang ini ia mendarat di `errors` dan membuat run sehat tampak rusak.
    if "no such" in err.lower():
        return "already-gone", None
    return "error", err[-200:] or "gagal menghapus"


def cleanup_orphans():
    """Hapus HANYA jejak run yang terbukti mati di host ini; laporkan sisanya + alasannya.

    Pengganti perintah sapuan berbasis prefix yang dulu didokumentasikan: sapuan itu
    menghapus atas dasar NAMA, jadi ia ikut membunuh Lapis 2/4 sesi lain yang sedang jalan.
    Container dulu, baru network — network tak bisa dilepas selama masih ada yang menempel.
    """
    result = {"mode": "cleanup-orphans", "host": OWNER_HOST,
              "removed": [], "skipped": [], "errors": []}
    # Entri registry proses yang terbukti mati ikut dibuang (tanpa Docker pun) — kalau tidak,
    # --list-jobs dan pembaca registry lain makin lambat oleh sampah yang tak bisa disinyal.
    try:
        result["registry_pruned"] = prune_dead_registry()
    except OSError as e:
        result["registry_pruned"] = 0
        result["errors"].append({"kind": "registry", "error": str(e)[-200:]})
    # Folder compose `<tmp>/psm-fl-*` run mati (aturan kepemilikan sama, lewat psm-owner.json).
    try:
        result["tmpdirs_pruned"] = prune_dead_compose_dirs()
    except OSError as e:
        result["tmpdirs_pruned"] = 0
        result["errors"].append({"kind": "tmpdir", "error": str(e)[-200:]})
    if not docker_available():
        result["status"] = "skipped"
        result["reason"] = "Docker tidak tersedia — tak ada yang bisa dibersihkan."
        return result
    result["status"] = "ran"
    for kind in ("container", "network"):
        items, err = _list_artifacts(kind)
        if err:
            result["errors"].append({"kind": kind, "error": err})
            continue
        for art in items:
            entry = {"kind": kind, "name": art["name"]}
            run = art["labels"].get(LABEL_RUN)
            if run:
                entry["run"] = run
            # Satu record aneh tak boleh membatalkan sisa sweep: tanpa penjaga ini, artefak
            # yang sudah terhapus tak pernah dilaporkan dan network tak pernah diproses.
            try:
                remove, reason = cleanup_decision(art["labels"])
            except Exception as e:  # noqa: BLE001 — label dari luar, apa pun bisa masuk
                entry["reason"] = "undecidable"
                entry["error"] = f"{type(e).__name__}: {str(e)[-120:]}"
                result["errors"].append(entry)
                continue
            entry["reason"] = reason
            if not remove:
                # Alasan yang butuh keputusan MANUSIA diberi perintah persisnya supaya operator
                # tak buntu. `owner-alive` sengaja TIDAK: menyodorkan perintah bunuh untuk run
                # yang sedang jalan adalah persis tindakan yang mode ini ada untuk mencegah.
                if reason != "owner-alive":
                    entry["manual_command"] = " ".join(_rm_command(kind, art["name"]))
                result["skipped"].append(entry)
                continue
            status, rerr = _remove_artifact(kind, art["name"])
            if status == "error":
                entry["error"] = rerr
                result["errors"].append(entry)
            elif status == "already-gone":
                entry["reason"] = "already-gone"   # pemilik membongkar sendiri saat kita jalan
                result["skipped"].append(entry)
            else:
                result["removed"].append(entry)
    if result["errors"]:
        # Exit tetap 0 (artefak yang tak terbukti mati BUKAN kegagalan — kontrak yang disetujui),
        # tapi konsumen mesin harus bisa membedakan "bersih" dari "ada yang tak tergarap".
        result["status"] = "partial"
    return result


def slot_cost_value(raw):
    """Biaya slot yang sah (int >= 1) dari label/klaim, else None (dihitung 1, tampil `=?`)."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if raw >= 1 else None
    if isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw.strip()):  # ASCII saja
        n = int(raw.strip())
        return n if n >= 1 else None
    return None


def daemon_slot_usage():
    """Jumlah `psm.slots` atas SEMUA container berstatus running, restarting atau created di
    daemon (satu `docker ps`) — created ikut, supaya boot compose yang `ps`-nya masih menunggu
    DB sehat (tanpa klaim, mis. ps-e2e-run.py langsung) sudah terhitung (grup B, B6).

    Return (used, counted, error): `counted` = [{job, host, run, cost}] per container
    berlabel (`cost` None bila label bukan int >= 1 — dihitung 1); `used` = jumlahnya.
    `error` None, atau ekor kegagalan (stderr; teks exception pada timeout/OSError) — maka
    used None & counted [] (pemanggil membacanya "cap penuh"). Container tanpa label tak
    dihitung (skrip lama); yatim berlabel TETAP dihitung sampai dibersihkan.
    """
    fmt = "\t".join(f'{{{{.Label "{k}"}}}}' for k in (LABEL_SLOTS, LABEL_JOB, LABEL_OWNER_HOST,
                                                     LABEL_RUN))
    try:
        r = subprocess.run(["docker", "ps", "--filter", f"label={LABEL_SLOTS}",
                            "--filter", "status=running", "--filter", "status=restarting",
                            "--filter", "status=created", "--format", fmt],
                           capture_output=True, text=True, timeout=DOCKER_CMD_TIMEOUT)
    except (subprocess.SubprocessError, OSError) as e:
        return None, [], str(e) or type(e).__name__
    if r.returncode != 0:
        return None, [], (r.stderr or "").strip() or f"docker ps exit {r.returncode}"
    counted = []
    for line in (r.stdout or "").splitlines():
        if not line.strip():
            continue
        parts = (line.split("\t") + ["", "", "", ""])[:4]
        cost = slot_cost_value(parts[0])
        counted.append({"job": parts[1].strip() or None, "host": parts[2].strip() or None,
                        "run": parts[3].strip() or None, "cost": cost})
    return sum(c["cost"] or 1 for c in counted), counted, None


def _new_version_res(full_ver, tag, db_image):
    return {"version": full_ver, "tag": tag, "image": f"{IMAGE}:{tag}", "orchestrator": None,
            "db_image": db_image, "install": None, "coding_standard": None,
            "errors": [], "pass": False}


def _boot_version(res, module_dir, full_ver, *, orchestrator, db_image, ps_domain,
                  startup_timeout, op_timeout, allow_pull):
    """Orchestrator, gerbang image, bring-up. Return session, atau None (galat di `res`;
    sisa bring-up yang gagal sudah dibongkar)."""
    image_ref = res["image"]
    mode = orchestrator
    if mode == "auto":
        mode = "compose" if compose_available() else "manual"
    elif mode == "compose" and not compose_available():
        res["errors"].append("orchestrator=compose diminta tapi 'docker compose' tak tersedia")
        return None
    res["orchestrator"] = mode

    # Gerbang unduh image (flashlight multi-GB + DB) — degrade jujur bila tak diizinkan.
    missing = [i for i in (image_ref, db_image) if not image_present(i)]
    if missing:
        if not allow_pull:
            res["skipped_image"] = True
            res["errors"].append(
                f"image belum ada lokal & pull tak diizinkan: {', '.join(missing)} — lewati versi ini")
            return None
        for i in missing:
            perr = pull_image(i, op_timeout)
            if perr:
                res["errors"].append(perr)
                return None

    if mode == "compose":
        session, err = _bring_up_compose(module_dir, full_ver, image_ref, db_image, ps_domain, op_timeout)
    else:
        session, err = _bring_up_manual(module_dir, image_ref, db_image, ps_domain, startup_timeout)
    if err:
        res["errors"].append(err)
        _teardown(session)
        return None
    return session


def _fill_flashlight(res, out):
    """Isi `install`/`coding_standard`/`pass` dari output gabungan install+phpstan. Return
    False bila salin module gagal (galat di `res`)."""
    inst = parse_install(out)
    if inst.get("copy_fail"):
        res["errors"].append("gagal menyalin module ke dalam container")
        return False
    res["install"] = {"ok": inst["ok"], "no_console": inst.get("no_console", False),
                      "no_psroot": inst.get("no_psroot", False),
                      "no_verdict": inst.get("no_verdict", False),
                      "log": out.split(PHPSTAN_SENTINEL_PREFIX, 1)[0][-2000:]}
    res["coding_standard"] = parse_phpstan(out)
    cs = res["coding_standard"]
    res["pass"] = bool(res["install"]["ok"]) and \
        (not cs.get("available") or cs.get("parse_ok") is False or cs.get("errors", 0) == 0)
    return True


def run_one_version(module_dir, mod_name, full_ver, tag, *, orchestrator, db_image,
                    ps_domain, startup_timeout, op_timeout, allow_pull):
    """Bangun DB+flashlight untuk satu versi, install module, jalankan phpstan.

    Kegagalan infrastruktur (image absen tanpa izin pull, compose/DB/boot gagal,
    timeout) → degrade jujur lewat `errors`/`skipped_image` (tak konklusif, tak
    memblok). Install ditolak / phpstan-error (neon module) → sinyal konklusif.
    """
    progress_version(full_ver)
    res = _new_version_res(full_ver, tag, db_image)
    session = _boot_version(res, module_dir, full_ver, orchestrator=orchestrator,
                            db_image=db_image, ps_domain=ps_domain,
                            startup_timeout=startup_timeout, op_timeout=op_timeout,
                            allow_pull=allow_pull)
    if session is None:
        return res

    try:
        ok, status = wait_healthy(session["ps_container"], startup_timeout)
        if not ok:
            res["errors"].append(
                f"flashlight tak jadi 'healthy' ({status}) — DB/boot gagal, degrade jujur")
            res["boot_log"] = _logs(session["ps_container"])[-2000:]
            return res
        try:
            with phase("install+phpstan", op_timeout):
                # Baseline versi INI ikut dikirim: INNER_SH menyalinnya ke nama tetap
                # yang di-include neon module sebelum `phpstan analyse` (lihat §C15-12).
                cp = _exec(session, {"MOD_NAME": mod_name,
                                     "PSM_BASELINE_CANDIDATES": " ".join(
                                         baseline_candidates(full_ver))},
                           INNER_SH, op_timeout)
        except subprocess.TimeoutExpired:
            res["errors"].append(f"timeout menjalankan uji di container ({res['image']})")
            return res
        _fill_flashlight(res, (cp.stdout or "") + (cp.stderr or ""))
        return res
    finally:
        _teardown(session)


def run_one_version_with_scenarios(module_dir, mod_name, full_ver, tag, scen, scenarios, *,
                                   orchestrator, db_image, ps_domain, startup_timeout,
                                   op_timeout, allow_pull, sharded=False):
    """Lapis 2 + Lapis 5 dalam SATU container per versi (`--with-scenarios`). Return (res, sres):
    hasil versi Lapis 2 dan Lapis 5 dgn bentuk PERSIS run mandiri masing-masing.

    Urutan: boot -> `install` (INSTALL_BLOCK_SH, sama dgn kedua lapis mandiri) -> Lapis 5
    `snapshot-db` (prepare_version, hanya bila install sukses & ada skenario) -> `phpstan`
    (PHPSTAN_SH) -> `phpstan-residue` (PHPSTAN_RESIDUE_SH) -> skenario (tiap skenario restore
    snapshot + kuras var/cache, seperti mandiri). Snapshot diambil SEBELUM phpstan, jadi DB &
    cache yang dilihat skenario = keadaan pasca-install run Lapis 5 mandiri; file module yang
    disentuh phpstan dipulihkan penjaga residu. phpstan memberi error yang memblok -> skenario
    dilewati (Lapis 5 tak konklusif): tambalannya membasikan Lapis 5 atas isi ini — KECUALI
    `sharded` (shard lain jalan di container terpisah): melewati bagian container ini tak
    mempercepat apa pun (lamanya run = shard terlama) dan hanya menghilangkan sepertiga hasil
    skenario, jadi skenarionya tetap jalan. Penjaga gagal =
    Lapis 5 tak konklusif (galat),
    bukan skenario yang dinilai di atas pohon yang berbeda. Galat boot/health/install = galat
    kedua lapis. `scen` = modul ps-scenario-run (fl-nya diarahkan ke modul ini)."""
    sres = scen.new_version_res(full_ver, tag)
    if not scenarios:
        # Sama dgn Lapis 5 mandiri: tanpa skenario tak ada yang di-boot untuknya.
        scen.no_scenarios(sres)
        return run_one_version(module_dir, mod_name, full_ver, tag, orchestrator=orchestrator,
                               db_image=db_image, ps_domain=ps_domain,
                               startup_timeout=startup_timeout, op_timeout=op_timeout,
                               allow_pull=allow_pull), sres
    progress_version(full_ver)
    res = _new_version_res(full_ver, tag, db_image)
    session = _boot_version(res, module_dir, full_ver, orchestrator=orchestrator,
                            db_image=db_image, ps_domain=ps_domain,
                            startup_timeout=startup_timeout, op_timeout=op_timeout,
                            allow_pull=allow_pull)
    sres["orchestrator"] = res["orchestrator"]
    if session is None:
        sres["errors"].extend(res["errors"])
        if res.get("skipped_image"):
            sres["skipped_image"] = True
        if sres["orchestrator"] is None:
            sres.pop("orchestrator")
        return res, sres

    env = {"MOD_NAME": mod_name,
           "PSM_BASELINE_CANDIDATES": " ".join(baseline_candidates(full_ver))}
    try:
        ok, status = wait_healthy(session["ps_container"], startup_timeout)
        if not ok:
            res["errors"].append(
                f"flashlight tak jadi 'healthy' ({status}) — DB/boot gagal, degrade jujur")
            res["boot_log"] = _logs(session["ps_container"])[-2000:]
            sres["errors"].append(f"flashlight tak jadi 'healthy' ({status}) — degrade jujur")
            return res, sres
        try:
            with phase("install", op_timeout):
                cpi = _exec(session, env, INSTALL_BLOCK_SH, op_timeout)
        except subprocess.TimeoutExpired:
            res["errors"].append(f"timeout menjalankan uji di container ({res['image']})")
            sres["install"] = {"ok": False}
            sres["errors"].append("timeout menjalankan install di container")
            return res, sres
        inst = parse_install((cpi.stdout or "") + (cpi.stderr or ""))
        if inst.get("copy_fail"):
            res["errors"].append("gagal menyalin module ke dalam container")
            sres["install"] = {"ok": False}
            sres["errors"].append("gagal menyalin module ke dalam container")
            return res, sres
        sres["install"] = {"ok": inst["ok"], "no_console": inst.get("no_console", False)}
        ctx = None
        if inst["ok"]:
            ctx = scen.prepare_version(sres, session, module_dir, op_timeout)
        else:
            sres["errors"].append("install module gagal — skenario tak bisa dinilai")
        try:
            with phase("phpstan", op_timeout):
                cpp = _exec(session, env, PHPSTAN_SH, op_timeout)
        except subprocess.TimeoutExpired:
            res["errors"].append(f"timeout menjalankan uji di container ({res['image']})")
            if ctx is not None:
                # phpstan bisa masih jalan di container (hanya klien exec yang diputus) dan
                # menulis ke folder module selagi skenario jalan: container tak dipakai.
                sres["errors"].append("phpstan melewati batas waktu di container gabungan — "
                                      "skenario tak dijalankan di atasnya")
            return res, sres
        # Urutan sama dgn satu exec INNER_SH: semua stdout, lalu semua stderr.
        _fill_flashlight(res, (cpi.stdout or "") + (cpp.stdout or "")
                         + (cpi.stderr or "") + (cpp.stderr or ""))
        if ctx is None:
            return res, sres
        cs = res.get("coding_standard") or {}
        if (not sharded and cs.get("available") and cs.get("parse_ok") is not False
                and cs.get("errors", 0) > 0):
            # Error phpstan yang memblok -> source akan ditambal, jadi skenario atas isi ini
            # basi sebelum sempat dipakai: lewati (tak konklusif, plan menjadwalkannya ulang).
            # midtrans 2026-12-15: 7 error phpstan, lalu 29 skenario tetap jalan ~7,7 menit.
            # Bershard: shard lain tetap jalan penuh di container-nya sendiri (iqitelementor
            # 2026-12-16: 2 shard 24 menit), jadi melewati bagian ini tak menghemat waktu dan
            # cuma membuang hasilnya — skenario tetap jalan.
            sres["errors"].append(f"skenario dilewati: Lapis 2 menemukan {cs['errors']} error "
                                  f"phpstan di container ini — tambal dulu, plan berikutnya "
                                  f"menjadwalkan Lapis 5 ulang")
            return res, sres
        try:
            with phase("phpstan-residue", op_timeout):
                cpr = _exec(session, env, PHPSTAN_RESIDUE_SH, op_timeout)
            residue_ok = "PSM_RESIDUE_OK" in (cpr.stdout or "")
        except subprocess.TimeoutExpired:
            residue_ok = False
        if not residue_ok:
            sres["errors"].append("sisa phpstan di modules/<mod> (baseline/canary) tak bisa "
                                  "dipulihkan — skenario tak terisolasi dari Lapis 2")
            return res, sres
        scen.drive_scenarios(sres, session, scenarios, mod_name, ctx, op_timeout)
        return res, sres
    finally:
        _teardown(session)


class _SelfModule:
    """Akses-atribut ke modul INI (globals hidup), untuk diumpankan ke ps-scenario-run sebagai
    `fl`-nya: fase & exec skenario lalu menulis ke log kemajuan, registry job, dan RUN_ID proses
    ini — bukan salinan ps-flashlight-run kedua yang dimuat sibling dan tak pernah diinisialisasi."""

    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


def scenario_module():
    """Muat ps-scenario-run (lazy: ia sendiri memuat skrip ini sebagai sibling) dan arahkan
    `fl`-nya ke modul ini."""
    import importlib.util
    path = Path(__file__).resolve().parent / "ps-scenario-run.py"
    spec = importlib.util.spec_from_file_location("ps_scenario_run_for_flashlight", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.fl = _SelfModule()
    return mod


WITH_SCENARIOS_FLAG = "--with-scenarios"
SCENARIO_SHARD_FLAG = "--scenario-shard"
SCENARIO_ONLY_FLAG = "--scenario-only-file"

# Peta key config resolved -> dest argparse. Satu definisi, dipakai ketiga skrip yang
# menerima setelan keluarga (flashlight, e2e, plan).
CONFIG_KEY_TO_DEST = {
    "psm_target_versions": "versions",
    "psm_flashlight_tag_map": "tag_map",
    "psm_flashlight_orchestrator": "orchestrator",
    "psm_flashlight_db_image": "db_image",
    "psm_flashlight_ps_domain": "ps_domain",
    "psm_flashlight_startup_timeout": "startup_timeout",
    "psm_e2e_browsers": "browsers",
}

# --- Sel terkonfigurasi (cell-contract.md > Configured cells) ---------------------
# Himpunan sel WAJIB untuk `ready` = psm_target_versions x psm_e2e_browsers, dibaca LANGSUNG
# dari JSON --config (bukan lewat apply_config_file: flag --versions/--browsers cuma
# membentuk apa yang dijalankan, tak pernah menyusutkan himpunan wajib). Satu normalizer,
# dipakai plan, runner dan agregat. Default skrip dikunci ke PSM_DEFAULTS resolver lewat
# test drift; literal argparse lama & DEFAULT_BROWSERS ps-e2e-run tetap ada.
SUPPORTED_ENGINES = ("chromium", "firefox", "webkit")
DEFAULT_TARGET_VERSIONS = "1.7.8,8.1,9.1"
DEFAULT_E2E_BROWSERS = "chromium,firefox"
_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")  # ASCII saja: \d menerima digit Unicode


class CellConfigError(ValueError):
    """Input himpunan sel tak sah — pemanggil CLI mencetak pesannya dan exit 2."""


def version_key(ver):
    """Kunci urut NUMERIK versi bertitik: '10.0' > '9.1' (bukan leksikal).

    Nol di ekor dibuang, jadi dua versi yang setara numerik ('9.1', '9.1.0') berkunci sama —
    normalizer menolak pasangan seperti itu.
    """
    parts = [int(p) for p in str(ver).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def _config_items(raw, default, key):
    """String koma (bentuk tulisan resolver) atau list string -> item ter-strip, tanpa kosong.

    None -> default skrip. Tipe lain / item non-string -> CellConfigError.
    """
    if raw is None:
        raw = default
    if isinstance(raw, str):
        items = raw.split(",")
    elif isinstance(raw, list):
        if not all(isinstance(x, str) for x in raw):
            raise CellConfigError(f"{key}: tiap item harus string, dapat {raw!r}")
        items = raw
    else:
        raise CellConfigError(f"{key}: harus string dipisah koma atau list string, dapat {raw!r}")
    return [x.strip() for x in items if x.strip()]


def normalize_versions(raw, key="psm_target_versions"):
    """Versi terkonfigurasi -> list string unik, URUT NUMERIK. Error -> CellConfigError.

    Duplikat persis dibuang; list kosong, versi bukan digit-bertitik (`\\d+(\\.\\d+)*`), atau
    dua versi setara numerik ('9.1' & '9.1.0') adalah input error. String versi dipakai apa
    adanya (nama file histori memakai string terkonfigurasi).
    """
    out = []
    for v in _config_items(raw, DEFAULT_TARGET_VERSIONS, key):
        if not _VERSION_RE.match(v):
            raise CellConfigError(f"{key}: versi {v!r} bukan digit bertitik (mis. 9.1, 1.7.8)")
        if v not in out:
            out.append(v)
    if not out:
        raise CellConfigError(f"{key}: daftar versi kosong")
    seen = {}
    for v in out:
        k = version_key(v)
        if k in seen:
            raise CellConfigError(f"{key}: {seen[k]!r} dan {v!r} setara numerik — sebut satu saja")
        seen[k] = v
    return sorted(out, key=version_key)


def normalize_engines(raw, key="psm_e2e_browsers"):
    """Engine terkonfigurasi -> list unik, urutan tertulis, huruf kecil. Error -> CellConfigError.

    Engine di luar SUPPORTED_ENGINES atau list kosong adalah input error — menggantikan
    fallback diam-diam parse_browsers ke default.
    """
    out = []
    for b in _config_items(raw, DEFAULT_E2E_BROWSERS, key):
        b = b.lower()
        if b not in SUPPORTED_ENGINES:
            raise CellConfigError(f"{key}: engine {b!r} tak didukung "
                                  f"(didukung: {','.join(SUPPORTED_ENGINES)})")
        if b not in out:
            out.append(b)
    if not out:
        raise CellConfigError(f"{key}: daftar browser kosong")
    return out


def read_config_json(path):
    """Baca JSON --config sebagai dict. Tak terbaca / bukan objek JSON -> CellConfigError."""
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise CellConfigError(f"gagal baca --config {path}: {e}") from None
    if not isinstance(cfg, dict):
        raise CellConfigError(f"--config {path} bukan objek JSON")
    return cfg


CONFIG_BASENAME = "psm-config.json"  # config resolved yang ditulis orkestrator di psm_reports_dir


def require_config(config_path, reports_dir):
    """Tolak run tanpa --config bila `<reports>/psm-config.json` ADA. Error -> CellConfigError.

    Tanpa --config himpunan sel wajib jatuh ke default skrip; proyek yang menargetkan versi lain
    (mis. menambah 1.7.6) lalu lupa --config akan mendapat `ready` atas himpunan yang lebih sempit
    tanpa satu pun error — penyempitan diam-diam yang dilarang hukum kejujuran. Bila file config
    resolved ada di folder laporan, pemanggil jelas punya config: wajibkan ia diteruskan.
    Tanpa folder laporan / tanpa file itu -> default skrip tetap sah (runner tanpa resolver).
    """
    if config_path or not reports_dir:
        return
    cand = Path(reports_dir) / CONFIG_BASENAME
    if cand.is_file():
        raise CellConfigError(
            f"--config tak diberikan padahal {cand} ada — tanpa --config himpunan sel wajib jatuh "
            f"ke default skrip ({DEFAULT_TARGET_VERSIONS} × {DEFAULT_E2E_BROWSERS}) dan bisa "
            f"menyempit diam-diam; ulangi dengan --config {cand}")


CONFIRMED_BY_KEY = "psm_target_versions_confirmed_by"  # ditulis ps-run-config.py --confirmed-by


def find_project_root(*starts):
    """Leluhur pertama (dari tiap titik awal, berurutan) yang punya `_bmad/config.toml`, else None."""
    for start in starts:
        if not start:
            continue
        here = Path(start).resolve()
        for d in (here, *here.parents):
            if (d / "_bmad" / "config.toml").is_file():
                return d
    return None


def project_target_versions(root):
    """`psm_target_versions` project menurut resolver config psm -> list, atau None bila project
    belum memasang resolver. Resolver gagal (config rusak, config lama belum dipindah) ->
    CellConfigError: versi target yang tak diketahui tak pernah diganti default."""
    resolver = Path(root) / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
    if not resolver.is_file():
        return None
    cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(root),
                         "--key", "psm_target_versions"], capture_output=True, text=True)
    if cp.returncode != 0:
        raise CellConfigError("config project tak terbaca, versi target tak diketahui: "
                              + (cp.stderr.strip() or f"resolver exit {cp.returncode}"))
    return normalize_versions(cp.stdout.strip())


def apply_project_limits(root):
    """Container limits of the project for a run without `--config` (fact probes, loose runs).

    Reads the project's resolver in full. A project without the resolver, or one whose installed
    resolver predates the limit keys, keeps the script defaults. Bad value -> CellConfigError.
    """
    resolver = Path(root) / "_bmad" / "psm" / "scripts" / "resolve-psm-config.py"
    if not resolver.is_file():
        return
    cp = subprocess.run([sys.executable, str(resolver), "--project-root", str(root)],
                        capture_output=True, text=True)
    if cp.returncode != 0:
        return  # an unreadable project config is reported by project_target_versions
    try:
        cfg = json.loads(cp.stdout)
    except (json.JSONDecodeError, TypeError):
        return
    if isinstance(cfg, dict):
        set_container_limits(cfg)


def project_config_gate(config_path, module_path=None):
    """Tolak `--config` yang versinya melebar dari `psm_target_versions` project. Error ->
    CellConfigError.

    `--config` adalah salinan: orkestrator headless dulu menulis versi PEMANGGIL ke salinan itu,
    dan pemanggil yang menulis "ketiga versi" membuat project ber-target 9.1 tetap divalidasi di
    1.7.8/8.1/9.1 tanpa satu pun peringatan. Di sini salinan dibandingkan dengan config project
    saat ini: tiap versi harus ada di project, kecuali salinan membawa CONFIRMED_BY_KEY — tanda
    bahwa pengguna menyetujui versi di luar config untuk run ini (ps-run-config.py --confirmed-by;
    hanya psm-cross-version, yang butuh minimal dua versi). Tanpa project terlacak (runner tanpa
    resolver) tak ada yang dibandingkan.
    """
    if not config_path:
        return
    root = find_project_root(Path(config_path).resolve().parent, module_path)
    if root is None:
        return
    allowed = project_target_versions(root)
    if allowed is None:
        return
    try:
        cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CellConfigError(f"gagal baca --config {config_path}: {e}") from None
    if isinstance(cfg, dict) and cfg.get(CONFIRMED_BY_KEY):
        return
    versions, _ = configured_cells(config_path)
    outside = [v for v in versions if v not in allowed]
    if outside:
        raise CellConfigError(
            f"--config {config_path} menargetkan {', '.join(outside)}, di luar psm_target_versions "
            f"project ({', '.join(allowed)}). Versi target hanya berasal dari config project: buat "
            f"ulang salinannya dengan ps-run-config.py, atau ubah psm_target_versions di "
            f"{root / '_bmad' / 'config.toml'}")


def configured_cells(config_path=None):
    """Himpunan sel terkonfigurasi -> (versions, browsers). Error -> CellConfigError (exit 2).

    Dibaca LANGSUNG dari JSON --config: key absen atau null -> default skrip
    (DEFAULT_TARGET_VERSIONS / DEFAULT_E2E_BROWSERS); tanpa config -> keduanya default.
    `versions` urut numerik, `browsers` urut tertulis. Canary: configured_canary.
    """
    cfg = read_config_json(config_path) if config_path else {}
    return (normalize_versions(cfg.get("psm_target_versions")),
            normalize_engines(cfg.get("psm_e2e_browsers")))


# --- Canary (cell-contract.md > Config keys > psm_e2e_canary) ----------------------
# SATU normalizer canary, dipakai plan, runner dan agregat (lewat `fl` / `pl.fl`). Dinilai
# atas himpunan sel terkonfigurasi, apa pun psm_e2e_enabled — canary salah bentuk = exit 2.
CANARY_KEY = "psm_e2e_canary"


def normalize_canary(raw, versions, browsers, key=CANARY_KEY):
    """Nilai psm_e2e_canary -> `"<versi>:<browser>"` ternormalisasi. Error -> CellConfigError.

    `versions`/`browsers` = himpunan TERKONFIGURASI yang sudah dinormalisasi
    (normalize_versions / normalize_engines). Aturan (spec CAP-1 > Design Notes > Canary):
      - ada & bukan null tapi bukan string -> error;
      - di-strip; absen/null/kosong -> versi terbaru (numerik) x `chromium`, atau browser
        terkonfigurasi PERTAMA bila chromium tak dikonfigurasi;
      - selain itu harus terbelah TEPAT di satu `:` jadi versi ter-strip yang SAMA PERSIS dgn
        string versi terkonfigurasi, dan browser ter-strip + huruf kecil (seperti
        normalize_engines) yang ada di himpunan browser terkonfigurasi.
    Pesan error selalu menyebut key-nya.
    """
    if raw is not None and not isinstance(raw, str):
        raise CellConfigError(f"{key}: harus string <versi>:<browser>, dapat {raw!r}")
    text = (raw or "").strip()
    if not text:
        newest = max(versions, key=version_key)
        browser = "chromium" if "chromium" in browsers else browsers[0]
        return f"{newest}:{browser}"
    parts = text.split(":")
    if len(parts) != 2:
        raise CellConfigError(f"{key}: {raw!r} harus berbentuk <versi>:<browser> "
                              "(tepat satu ':'), mis. 9.1:chromium")
    ver, browser = parts[0].strip(), parts[1].strip().lower()
    if ver not in versions:
        raise CellConfigError(f"{key}: versi {ver!r} bukan versi terkonfigurasi — harus PERSIS "
                              f"salah satu dari: {', '.join(versions)}")
    if browser not in browsers:
        raise CellConfigError(f"{key}: browser {browser!r} bukan browser terkonfigurasi "
                              f"(psm_e2e_browsers: {', '.join(browsers)})")
    return f"{ver}:{browser}"


def configured_canary(config_path=None, versions=None, browsers=None):
    """Canary dari JSON --config -> `"<versi>:<browser>"`. Error -> CellConfigError (exit 2).

    Tanpa config -> canary default atas himpunan default. `versions`/`browsers` (hasil
    configured_cells) boleh diberikan supaya tak dinormalisasi ulang; absen -> dibaca dari
    config yang sama.
    """
    cfg = read_config_json(config_path) if config_path else {}
    if versions is None or browsers is None:
        versions = normalize_versions(cfg.get("psm_target_versions"))
        browsers = normalize_engines(cfg.get("psm_e2e_browsers"))
    return normalize_canary(cfg.get(CANARY_KEY), versions, browsers)


def job_start(args, module, layer):
    """Validasi/buat --job-id lalu daftarkan job. False = ID tak valid (pemanggil exit 2)."""
    job_id = args.job_id or make_job_id(module, layer)
    if not valid_job_id(job_id):
        print(f"error: --job-id tak valid: {job_id!r} — huruf kecil/angka/'-', 3-63 karakter",
              file=sys.stderr)
        return False
    job_register(job_id, module=module, layer=layer, versions=getattr(args, "versions", ""))
    return True


def add_progress_args(ap, append=False):
    """Flag log kemajuan — satu definisi untuk ketiga skrip lapis Docker. `append` menambah
    `--progress-append` (Lapis 2/5; ps-e2e-run mendefinisikan miliknya sendiri)."""
    if append:
        ap.add_argument("--progress-append", action="store_true",
                        help="Jangan kosongkan log kemajuan: ps-run-layer sudah menulis baris "
                             "pembukanya (`SHARDS` saat Lapis 5 dibagi ke beberapa container)")
    ap.add_argument("--progress-file",
                    help="Tulis log kemajuan bertimestamp ke file ini (START/ALIVE/SLOW/END/DONE; "
                         "format di komentar 'log kemajuan' skrip ini). ps-run-layer.py mengisinya "
                         "otomatis: <reports>/<module>-<lapis>-<versi>.progress.log")
    ap.add_argument("--job-id",
                    help="ID job yang terlihat (label psm.job, nama container, log kemajuan). "
                         "Default dibuat: <module>-<lapis>-<HHMM>-<hex>; ps-run-layer mengisinya "
                         "sama untuk semua versi. Hentikan terarah: ps-flashlight-run.py --stop-job <id>")
    ap.add_argument("--slow-after", type=int, default=None,
                    help=f"Detik sebelum fase ditandai SLOW (default {PROGRESS_SLOW_AFTER}; "
                         f"pull {PROGRESS_SLOW_AFTER_PHASE['pull']})")


TMP_LAYER_PREFIX = "psm-layer-"  # tempfile.mkdtemp ps-run-layer untuk output anak


def written_line(path):
    """Baris stderr sesudah menulis output. Output anak ps-run-layer (di folder sementara
    `psm-layer-*`) digabung lalu DIHAPUS: menyebutnya "ditulis:" membuat agen membacanya sebagai
    bukti (pengiriman 2026-12-15: FileNotFoundError atas /tmp/psm-layer-*/9.1-chromium.json)."""
    if any(part.startswith(TMP_LAYER_PREFIX) for part in Path(str(path)).parts):
        return (f"hasil sementara anak (digabung ps-run-layer ke bukti di reports dir lalu "
                f"dihapus — jangan dibaca): {path}")
    return f"ditulis: {path}"


def apply_config_file(args, parser, path):
    """Isi argumen yang TAK diberikan eksplisit dari JSON resolve-psm-config.py.

    Kenapa ada: langkah 1 SKILL.md sudah memuat config resolved, lalu tiap panggilan hilir
    menyatakannya ulang dengan tangan (`--tag-map` dari psm_flashlight_tag_map, `--db-image`,
    `--ps-domain`, `--orchestrator`, `--startup-timeout`). Menyalin key resolved ke flag adalah
    transform dengan satu jawaban benar, dan alur per-versi memanggil skrip lapis O(lapis x
    versi) kali — tiap pengulangan satu kesempatan menjatuhkan `--tag-map`, yang membuat plan
    salah menilai provenance dan bukti dari image lain terbaca segar.

    Flag eksplisit SELALU menang: hanya dest yang masih bernilai default parser yang diisi,
    jadi `--config` tak pernah menimpa niat pemanggil. Key tak dikenal diabaikan diam-diam —
    resolver boleh menambah key baru tanpa memecah skrip lama.
    """
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"error: gagal baca --config {path}: {e}", file=sys.stderr)
        sys.exit(2)
    if not isinstance(cfg, dict):
        print(f"error: --config {path} bukan objek JSON", file=sys.stderr)
        sys.exit(2)
    try:
        set_container_limits(cfg)  # not argparse dests: every boot path reads CONTAINER_LIMITS
    except CellConfigError as e:
        print(f"error: --config: {e}", file=sys.stderr)
        sys.exit(2)
    for key, dest in CONFIG_KEY_TO_DEST.items():
        if key not in cfg or not hasattr(args, dest):
            continue
        if getattr(args, dest) != parser.get_default(dest):
            continue  # flag eksplisit menang
        val = cfg[key]
        if val is None:
            continue
        cur = parser.get_default(dest)
        if isinstance(cur, int) and not isinstance(cur, bool):
            try:
                val = int(val)
            except (TypeError, ValueError):
                print(f"error: --config: {key}={cfg[key]!r} bukan bilangan", file=sys.stderr)
                sys.exit(2)
        setattr(args, dest, val)
    return args


def apply_target_config(args, parser, module_path=None):
    """`apply_config_file` plus satu aturan: versi target hanya berasal dari config project.

    Dipanggil tiap skrip lapis sesudah parse. Tiga jalur lama membuat project ber-target 9.1 tetap
    diuji di tiga versi: default argparse `1.7.8,8.1,9.1` saat `--config` tak diberikan,
    `--versions` yang diketik dari ingatan, dan `--config` yang ditulis tangan. Sekarang:

    - dengan `--config`: isi argumen darinya, lalu `project_config_gate` (salinan tak boleh melebar
      dari config project); `--versions` eksplisit harus bagian dari versi `--config`;
    - tanpa `--config`, di dalam project ber-resolver psm (dicari dari module): `--versions` yang
      tak diberikan diisi `psm_target_versions` project, yang eksplisit harus bagian darinya;
    - di luar project (runner lepas, tes): tak ada yang diubah.

    `--versions` yang sama dengan default skrip tak terbedakan dari "tak diberikan", jadi ikut
    diganti versi project (sama seperti perilaku `--config` sejak dulu).

    Pelanggaran atau config project tak terbaca = pesan di stderr + exit 2.
    """
    explicit = hasattr(args, "versions") and args.versions != parser.get_default("versions")
    try:
        if getattr(args, "config", None):
            apply_config_file(args, parser, args.config)
            project_config_gate(args.config, module_path)
            allowed, _ = configured_cells(args.config)
            source = f"--config {args.config}"
        else:
            root = find_project_root(module_path) if module_path else None
            allowed = project_target_versions(root) if root else None
            if root:
                apply_project_limits(root)
            source = f"psm_target_versions project ({root})"
            if allowed and hasattr(args, "versions") and not explicit:
                args.versions = ",".join(allowed)
        if explicit and allowed:
            outside = [v.strip() for v in str(args.versions).split(",")
                       if v.strip() and v.strip() not in allowed]
            if outside:
                raise CellConfigError(
                    f"--versions {', '.join(outside)} di luar versi target {source}: "
                    f"{', '.join(allowed)}. Versi target hanya berasal dari config project")
    except CellConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
    return args


def main():
    ap = argparse.ArgumentParser(
        description="Validasi module PrestaShop di Docker flashlight (DB-backed), per versi.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", nargs="?", help="Path folder module PrestaShop "
                                                   f"(tak dipakai dengan {CLEANUP_FLAG})")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py — setelan keluarga (tag map, image DB, ps-domain, orchestrator, timeout, versi, browser) diisi dari sini untuk argumen yang tak diberikan eksplisit. Flag eksplisit selalu menang.")
    ap.add_argument("--tag-map", default="", help="Peta LENGKAP versi=tag dipisah koma (MENGGANTI default), "
                                                  "mis. '1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx'")
    ap.add_argument("--extra-tag-map", default="", help="Tag TAMBAHAN versi=tag (MENAMBAH di atas peta), "
                                                        "mis. '9.2=9.2.0-nginx' — versi lain tak terpengaruh")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"], default=DEFAULT_ORCHESTRATOR,
                    help="Cara menghidupkan DB+flashlight (default: auto = compose bila ada, else manual)")
    ap.add_argument("--db-image", default=DEFAULT_DB_IMAGE, help=f"Image server DB (default: {DEFAULT_DB_IMAGE})")
    ap.add_argument("--ps-domain", default=DEFAULT_PS_DOMAIN, help=f"PS_DOMAIN flashlight (default: {DEFAULT_PS_DOMAIN})")
    ap.add_argument("--startup-timeout", type=int, default=DEFAULT_STARTUP_TIMEOUT,
                    help=f"Maks detik menunggu container healthy (default: {DEFAULT_STARTUP_TIMEOUT})")
    ap.add_argument("--allow-image-pull", action="store_true",
                    help="Izinkan unduh image bila belum ada lokal (default: lewati versi itu, degrade jujur). "
                         "Wajib utk pemanggil non-interaktif yang memang mau menarik image.")
    ap.add_argument("--timeout", type=int, default=600, help="Timeout operasi per versi (detik): pull/up/exec")
    ap.add_argument(CLEANUP_FLAG, action="store_true",
                    help="Bersihkan container/network yatim sisa run yang di-kill paksa, lalu keluar. "
                         "HANYA menghapus yang proses pemiliknya sudah mati di host ini "
                         f"(label {LABEL_OWNER_PID}); run sesi lain yang masih jalan dilewati, "
                         "bukan dibunuh. Entri registry proses yang terbukti mati (<tmp>/psm-jobs) ikut "
                         "dibuang (registry_pruned), juga tanpa Docker; begitu pula folder compose "
                         "<tmp>/psm-fl-* yang psm-owner.json-nya menunjuk pemilik mati "
                         "(tmpdirs_pruned). Eksklusif: tanpa module_path, tanpa -o (laporan ke stdout).")
    ap.add_argument("--list-jobs", action="store_true",
                    help="Tampilkan job psm di host ini (proses terdaftar + container berlabel psm.job), "
                         "lalu keluar. Eksklusif.")
    ap.add_argument("--stop-job", metavar="JOB_ID",
                    help="Hentikan SATU job secara terarah: SIGTERM ke prosesnya (bongkar sendiri), "
                         f"SIGKILL bila lewat {JOB_STOP_GRACE} dtk, lalu hapus container/network "
                         "berlabel psm.job=<JOB_ID>. Job lain tak tersentuh. Eksklusif.")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    ap.add_argument(WITH_SCENARIOS_FLAG, metavar="PATH",
                    help="Lapis 2 + Lapis 5 dalam SATU container per versi: sesudah install, "
                         "snapshot DB Lapis 5 diambil, lalu phpstan, lalu tiap skenario "
                         "tests/scenarios/*.json (restore snapshot per skenario). Output Lapis 5 "
                         "(bentuk ps-scenario-run.py -o, tak berubah) ditulis ke PATH; output "
                         "Lapis 2 tetap ke -o. Diset ps-run-layer.py --layer flashlight,scenario.")
    ap.add_argument(SCENARIO_SHARD_FLAG, metavar="K/N[/H]",
                    help=f"Dengan {WITH_SCENARIOS_FLAG}: container ini menjalankan HANYA skenario "
                         "shard K dari N (ps-scenario-run.select_shard); shard lain jalan di "
                         "container ps-scenario-run.py --shard terpisah. Diset ps-run-layer.py.")
    ap.add_argument(SCENARIO_ONLY_FLAG, metavar="PATH", action="append",
                    help=f"Dengan {WITH_SCENARIOS_FLAG}: jalankan HANYA skenario yang disebut "
                         "(bentuk sama dgn ps-scenario-run --only-file, boleh diulang; sebelum shard). Diset "
                         "ps-run-layer.py --scenario-reuse.")
    add_progress_args(ap, append=True)
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    apply_target_config(args, ap, args.module_path)

    exclusive = [f for f, on in ((CLEANUP_FLAG, args.cleanup_orphans), ("--list-jobs", args.list_jobs),
                                 ("--stop-job", args.stop_job)) if on]
    if len(exclusive) > 1:
        print(f"error: {', '.join(exclusive)} saling eksklusif", file=sys.stderr)
        return 2
    if args.list_jobs or args.stop_job:
        if args.module_path or args.output:
            print(f"error: {exclusive[0]} tak menerima module_path maupun -o/--output", file=sys.stderr)
            return 2
        if args.list_jobs:
            print(json.dumps(list_jobs(), indent=2, ensure_ascii=False))
            return 0
        r = stop_job(args.stop_job)
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 2 if r["status"] == "rejected" else 0

    if args.cleanup_orphans:
        # Mode ini eksklusif. Digabung dgn module_path, validasi diam-diam TAK PERNAH jalan
        # padahal exit 0; digabung dgn -o, laporan pembersih MENIMPA file bukti lapis (agregat
        # lalu melaporkan "Docker tidak tersedia" — sebab yang dikarang). Keduanya ditolak keras.
        if args.module_path or args.output:
            print(f"error: {CLEANUP_FLAG} tak menerima module_path maupun -o/--output "
                  "(laporan ke stdout; ia tak menjalankan validasi & tak boleh menimpa file lapis)",
                  file=sys.stderr)
            return 2
        print(json.dumps(cleanup_orphans(), indent=2, ensure_ascii=False))
        return 0  # melewati artefak yang tak terbukti mati BUKAN kegagalan

    if not args.module_path:
        print(f"error: module_path wajib (kecuali {CLEANUP_FLAG})", file=sys.stderr)
        return 2
    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    mod_name = module_dir.name
    with_scen = getattr(args, "with_scenarios", None)
    if with_scen is not None and not args.output:
        print(f"error: {WITH_SCENARIOS_FLAG} butuh -o (output Lapis 2 dan Lapis 5 terpisah)",
              file=sys.stderr)
        return 2
    progress_init(args.progress_file, args.slow_after, truncate=not args.progress_append)
    if not job_start(args, mod_name, "fl-scenario" if with_scen else "flashlight"):
        return 2
    scen = scenarios = sresult = None
    shard_raw = getattr(args, "scenario_shard", None)
    only_raw = getattr(args, "scenario_only_file", None)
    if shard_raw is not None and with_scen is None:
        print(f"error: {SCENARIO_SHARD_FLAG} hanya bersama {WITH_SCENARIOS_FLAG}", file=sys.stderr)
        return 2
    if only_raw is not None and with_scen is None:
        print(f"error: {SCENARIO_ONLY_FLAG} hanya bersama {WITH_SCENARIOS_FLAG}", file=sys.stderr)
        return 2
    only = None
    if with_scen is not None:
        scen = scenario_module()
        scenarios, notes = scen.discover_scenarios(module_dir)
        try:
            shard = scen.parse_shard(shard_raw) if shard_raw is not None else None
            only = scen.read_only_files(only_raw) if only_raw is not None else None
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        err = scen.unknown_only_error(module_dir, only) if only is not None else None
        if err:
            print(f"error: {err}", file=sys.stderr)
            return 2

    if not docker_available():
        result = {"module": mod_name, "docker_available": False, "status": "skipped",
                  "reason": "Docker tidak tersedia — lewati uji flashlight, andalkan ps-static-scan.",
                  "versions": {}}
        out = json.dumps(result, indent=2, ensure_ascii=False)
        (Path(args.output).write_text(out, encoding="utf-8") if args.output else print(out))
        if scen is not None:
            _write_json(with_scen, scen.result_shell(module_dir, scenarios, notes, False))
        return 0  # bukan error: degrade terkontrol

    tag_map = parse_tag_map(args.tag_map, args.extra_tag_map)
    result = {"module": mod_name, "docker_available": True, "status": "ran",
              "orchestrator": args.orchestrator, "versions": {}}
    if scen is not None:
        sresult = scen.result_shell(module_dir, scenarios, notes, True)
        if only is not None:
            scenarios = scen.select_only(scenarios, only)
        if shard is not None:
            scenarios = scen.select_shard(scenarios, *shard)
    overall_pass = True
    for full_ver in [v.strip() for v in args.versions.split(",")]:
        tag = resolve_tag(tag_map, full_ver)
        if args.verbose:
            print(f"versi {full_ver} -> {IMAGE}:{tag}", file=sys.stderr)
        kw = {"orchestrator": args.orchestrator, "db_image": args.db_image,
              "ps_domain": args.ps_domain, "startup_timeout": args.startup_timeout,
              "op_timeout": args.timeout, "allow_pull": args.allow_image_pull}
        if scen is not None:
            r, sr = run_one_version_with_scenarios(module_dir, mod_name, full_ver, tag, scen,
                                                   scenarios, **kw,
                                                   sharded=shard is not None and shard[1] > 1)
            sresult["versions"][full_ver] = sr
            if not sr["pass"]:
                sresult["pass"] = False
        else:
            r = run_one_version(module_dir, mod_name, full_ver, tag, **kw)
        result["versions"][full_ver] = r
        overall_pass = overall_pass and r["pass"]
    result["pass"] = overall_pass

    out = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(written_line(args.output), file=sys.stderr)
    else:
        print(out)
    if sresult is not None:
        _write_json(with_scen, sresult)
        overall_pass = overall_pass and sresult["pass"]
    return 0 if overall_pass else 1


def _write_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(written_line(path), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(run_main_with_progress(main))
