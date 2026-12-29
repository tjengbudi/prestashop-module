#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.66.0"]
# ///
"""Lapis 4 — uji perilaku browser (E2E) module PrestaShop, per versi & per browser.

Men-drive PrestaShop core ASLI yang boot di Docker flashlight lewat Playwright di
Chromium & Firefox: jalankan smoke universal (module ter-install → FO home render
tanpa fatal/white-screen → BO module manager tanpa fatal) plus skenario klik/use-case
yang di-authored module (`<module>/tests/e2e/*.json`). Output JSON temuan per versi,
setara lapis lain untuk ps-aggregate.py.

Meniru pola ps-flashlight-run.py: SELF-CONTAINED — membangun DB+flashlight (dengan
port HTTP terpublish agar Playwright bisa menjangkaunya), install module,
drive browser, teardown. Browsernya juga di Docker: image resmi Playwright (BROWSER_IMAGE),
satu container per pass engine, jadi pass yang serentak tak berebut browser; hanya `--headed`
yang memakai browser host. Orkestrasi Docker DIPAKAI-ULANG lewat impor sibling
ps-flashlight-run.py (satu implementasi, tak diduplikasi).

DEGRADE JUJUR (tak pernah mengklaim lolos atas yang tak diuji):
  - Playwright tak terpasang           → status `skipped` (vonis jatuh ke lapis lain).
  - Docker tak tersedia                → status `skipped`.
  - image flashlight belum ada lokal   → `skipped_image` (tak auto-pull tanpa izin).
  - image browser belum ada lokal      → `skipped_browser` (tak auto-pull tanpa izin; browser
                                         host TIDAK dipakai diam-diam sebagai gantinya).
  - container tak `healthy` / PS tak terjangkau / module gagal install / timeout
                                       → infra error (versi itu TAK KONKLUSIF, tak memblok).

KONKLUSIF MEMBLOK: bila browser+container naik bersih & module ter-install, lalu
sebuah assertion (smoke/skenario) gagal → temuan severity `error` yang memblok versi
itu — persis seperti flashlight install-fail. Assertion di area BO hanya konklusif bila
login admin berhasil; bila gagal login, temuan BO jadi `inconclusive` (tak memblok).
Peran lapis dijaga rapi: install/coding-standard divonis Lapis 2 (flashlight); Lapis 4
memvonis PERILAKU browser.

VERIFIKASI VISUAL ("cek web asli" — lihat render seperti user, bukan cuma assertion):
  - `--screenshot-dir DIR` → simpan PNG per halaman (sesudah goto) & pada kegagalan;
    path terkumpul di hasil (`screenshots`) untuk dilihat mata / dinilai model-vision.
  - error JS/console (`console`+`pageerror`) ditangkap per skenario: dihitung & disurface
    sebagai advisory (`console_errors`, browser_notes) — TAK memblok; pakai aksi
    `expect_no_console_error` di skenario bila mau menegakkan (konklusif → memblok).
    Tiap error diberi `scope`: hanya 'page' (origin toko, termasuk override module di
    /themes/<theme>/modules/, dan error tanpa URL sumber) yang dinilai; 'third-party' (origin
    lain) dan 'theme' (aset theme/core) tetap dilaporkan tapi tak memblok.
  - `--headed` → browser TAMPIL live (headless=False) untuk inspeksi manual; memakai browser
    HOST (`--install-browsers`), butuh display, opt-in eksplisit, JANGAN di headless/CI (tanpa
    display → skipped_browser).

OUTPUT PER SEL & EXIT CODE (cell-contract.md > Evidence record, Runner):
  - tiap versi memancarkan `cells.<engine>` untuk tiap engine yang lolos probe (juga saat
    boot/install gagal) plus field level-versi (`run_id`, `boot`, `boot_id`, `image_tag`,
    `boot_phases`, `boot_wall_clock`, ...); ps-run-layer menggabungkannya jadi rekaman histori.
  - exit 0 = E2E skipped, atau tiap sel yang dipancarkan `pass`; 3 = ada sel `fail`;
    1 = selain itu (infra / sel inconclusive / versi tanpa sel); 2 = input error.

FLAG ANAK (diset ps-run-layer, cell-contract.md > Runner > Child flags; CAP-3):
  - `--run-id <hex12>` = RUN_ID klaim slot yang sudah dibuat ps-run-layer; dipasang sebagai
    RUN_ID proses SEBELUM log kemajuan, registry job, maupun label (`psm.run`). Bukan
    `[0-9a-f]{12}` = exit 2.
  - `--slot-cost <n>` (int >= 1) dicap apa adanya sebagai label `psm.slots=<n>` di container PS
    SAJA. Absen (run langsung) = jumlah engine yang di-drive PARALEL, atau 1 bila satu engine /
    `--sequential-browsers` — run langsung ikut terhitung di slot seluruh daemon (tapi melewati
    admisi). Bukan int >= 1 = exit 2.
  - `--progress-append` = log kemajuan TIDAK dikosongkan (baris `wait-slots` milik ps-run-layer).
  - `--sequential-browsers` = engine di-drive berurutan (admisi cost 1) dgn fail-fast antar-engine:
    sesudah `fail` satu engine, engine berikutnya tak dimulai dan selnya `state: not-run`,
    `reason: fail-fast after <ver>:<engine>`. Dgn > 1 engine: `snapshot-db` sesudah `warmup-bo`,
    lalu reset penuh (`reset-db`, `reset-files`, `reset-opcache`, `wait-http`, `warmup-bo`)
    sebelum tiap engine berikutnya; snapshot/reset gagal = engine yang belum jalan
    `inconclusive`, reason `sequential-reset`, sub-fase gagal di `errors` sel itu.

BROWSER PARALEL (CAP-7, cell-contract.md > Parallel browsers):
  - >= 2 engine terprobe tanpa `--sequential-browsers` (run langsung termasuk) = mode paralel
    (`browser_mode: parallel`): proses versi mengambil `snapshot-db`, lalu menelurkan satu
    subproses `--engine-worker <spec.json>` per engine (Job ID & RUN_ID sama, ctx sendiri,
    screenshot `<shots>/<ver>/<engine>`, baris log kemajuan ke log versi, tak pernah `DONE`).
    Satu engine / `--sequential-browsers` = di-drive dalam proses (`browser_mode: sequential`).
  - Worker: tiap skenario memegang `flock` `<tmp>/psm-locks/<job>-<ver>.bo.lock` (LOCK_EX bila
    ada `goto` BO, else LOCK_SH; tunggu = fase `lock-wait:<engine>`) dan maju lockstep per
    skenario lewat penanda `<job>-<ver>.step/<engine>.<k>` (tunggu = `barrier-wait:<engine>`).
    Kedua tunggu tanpa batas waktu sendiri, tak pernah SLOW. Worker tanpa hasil terbaca = sel
    `inconclusive`, reason `crash`, exit code di `browser_notes`.
  - Konfirmasi sekuensial sesudah semua worker selesai (urut `psm_e2e_browsers`, maks satu pass
    per engine, tiap pass diawali reset penuh ke snapshot): login BO engine gagal sementara
    engine lain sukses → pass ulang `browser:<engine>#2` yang menggantikan pass pertama; engine
    bertemuan, atau yang men-drive skenario bertemuan di engine mana pun → `rerun-seq:<engine>`.
    Temuan paralel yang tak terulang pindah ke `parallel_only` (tak memblok); snapshot/health/
    reset gagal, atau rerun tanpa temuan yang tak menilai langkah temuan paralel (login BO rerun
    gagal / skenario tak ter-drive) = `inconclusive`, reason `parallel-unconfirmed`. Exit code
    melihat hasil terkonfirmasi.

CONTAINER WARM (CAP-5, cell-contract.md > Warm container; flag diset ps-run-layer --warm SAJA):
  - `--keep-warm --job-id <warm-id> --warm-owner <token> --warm-ttl <menit> -o <hasil>` (tepat
    satu versi; tanpa --engines/--scenarios/--progress-append/--sequential-browsers) = KEEPER:
    terdaftar di Job ID warm, `pull`/`bring-up` (label psm.slots = --slot-cost, 1 bila absen)/
    `wait-healthy`, lalu `baseline` (skrip snapshot-db). Lalu `<WARM_DIR>/<warm-id>/lease` dan
    `session.json` (owner, keeper_pid, module realpath, module_inode [st_dev, st_ino], version,
    image_tag, requested, resolved, session, progress_file, boot_id, boot_phases, wall_clock),
    dan menahan container di fase tunggu `idle` (tak pernah SLOW, ALIVE = sisa TTL). TTL idle
    dihitung dari max(mtime session.json, mtime lease); sesudah TTL keeper mengambil lease
    (sibuk = terus menunggu). SIGTERM/TTL: hapus direktori warm lalu bongkar (exit 143/0).
    Keluar sebelum session.json: bongkar lalu `-o` = {errors, boot_phases} (exit 1; SIGTERM 143).
    Tanpa Playwright.
  - `--use-warm <warm-id>` (tepat satu versi & satu engine; tanpa --sequential-browsers/
    --slot-cost) = ITERASI: baca session.json, `reset-db`, `reset-files` (tanpa salinan module),
    `reset-opcache`, `install`, `wait-http`, `warmup-bo`, engine. Tak pernah boot/teardown. Sel
    `boot: warm`, `boot_id: <boot_id keeper>#<RUN_ID>`. Reset gagal = `inconclusive` reason
    `warm-reset`; container hilang (session.json lenyap, atau health `gone` saat Docker
    terjangkau) = reason `stopped`. Keduanya: findings/inconclusive/parallel_only/scenario_set null.

Format spec skenario authored (`<module>/tests/e2e/*.json`):
  {"name": "configure-save",
   "requires": ["bo-activate-country"],
   "steps": [
     {"action": "goto", "area": "bo", "path": "/index.php/improve/modules/manage"},
     {"action": "expect_no_fatal"},
     {"action": "expect_no_console_error"},
     {"action": "fill", "selector": "#PSM_FIELD", "value": "42"},
     {"action": "click", "selector": "button[name=submitSave]"},
     {"action": "click_optional", "selector": "#warn-close"},
     {"action": "expect_text", "text": "successful"},
     {"action": "screenshot"},
     {"action": "goto", "area": "fo", "path": "/"},
     {"action": "expect_visible", "selector": "#header"}
   ]}
Kunci per aksi (selain `action`, dan `note` = komentar bebas): goto [area fo|bo, path '/...'
| url, retries 0..5 opsional = ulangi HANYA bila 5xx, status 100..599 opsional = status yang HARUS
dibalas: selain itu gagal, dan 5xx yang diminta bukan kegagalan — juga bagi expect_no_fatal (body
tetap dinilai) dan expect_no_console_error (baris browser tentang status itu saja)]; expect_visible [selector, timeout_ms opsional], click, click_optional,
dispatch_click, click_force, hover [selector, hover: timeout_ms opsional; `no_retry: true`
mematikan retry], press [value = nama tombol, selector opsional]; pointer [selector, points =
list [x, y] dalam persen kotak elemen (-50..150), press opsional = false]: satu titik = klik di
sana, lebih dari satu = seret dgn tombol ditekan, `press: false` = kursor hanya bergerak ke sana;
upload [selector, file = path di dalam folder module, "" = kosongkan field file]; expect_absent,
expect_attached [selector, timeout_ms opsional]; expect_text [text]; expect_no_text [text,
timeout_ms opsional]; expect_value [selector, value — "" = field harus kosong, timeout_ms
opsional]; expect_html / expect_no_html [text — markup MENTAH di body respons, bukan DOM];
fill [selector, value — "" boleh]; select [selector, value, by label|value|index opsional];
wait_for_text [text, timeout_ms opsional]; php [code]; expect_no_fatal, console_error_mark
(= alias reset_console_baseline), reset_console_baseline, screenshot [—];
viewport [width, height — bilangan bulat 200..4000 px]; expect_no_overflow [selector, timeout_ms
opsional — tanpa selector = seluruh dokumen; scrollWidth <= clientWidth + 1];
expect_no_request [text = potongan URL — sejak `goto` terakhir halaman (termasuk worker-nya) tak
meminta alamat yang memuatnya; `{mod}` dkk disubstitusi];
expect_no_console_error [ignore
opsional = regex pesan yang ditoleransi, tetap dihitung di laporan]. Kunci
lain, kunci wajib yang absen/kosong, atau placeholder tak dikenal = spec dilewati dgn
catatan (terbaca sebelum boot). `code` langkah `php` = potongan PHP tanpa `<?php`,
di-exec MENTAH di container PS — placeholder tak disubstitusi di sana, `require`
config.inc.php (atau init.php) ditulis oleh spec sendiri bila butuh kerangka PrestaShop.
Spec boleh membawa `requires_modules` / `absent_modules` (nama atau list nama module PENDAMPING):
per versi, spec yang prasyaratnya tak terpenuhi oleh module yang BENAR-BENAR ter-install tak
di-drive dan tercatat di `skipped_scenarios`. Pendamping = psm_e2e_extra_modules (--config) /
--extra-module-path, di-mount read-only & di-install sebelum module yang diuji.
Spec boleh membawa `given`: kondisi yang ditanam di container PS sebelum langkah browser,
bentuk identik Lapis 5 (string = SQL dgn `{prefix}`, {"sh": "..."} = perintah shell). Entri
gagal = skenario TIDAK KONKLUSIF, langkah browser-nya tak dijalankan (apply_given). `note`
(atau `notes`) = komentar bebas penulis. Kunci tingkat atas di luar SPEC_KEYS = spec dilewati
dgn catatan.
Placeholder yang disubstitusi di `path`/`url`/`text`/`value`: {mod} {fo} {bo} {browser}.
`selector` TIDAK disubstitusi — placeholder di sana ditolak.
Area default `fo`. {browser} = engine aktif — pakai untuk nama data unik per-browser
(dalam satu step lockstep engine berbagi satu DB; duplikat data = temuan memblok palsu).
Hanya di pass konfirmasi sesudah run paralel (`rerun-seq`, fallback login BO) {browser} =
`<engine>-seq`, supaya data pass itu tak bertabrakan dgn pass pertama.

PRASYARAT `requires` & URUTAN JALAN (CAP-4, cell-contract.md > Scenario prerequisites):
  - `requires` (opsional) = list nama skenario (nama efektif: `name` string tak kosong, else stem
    file) yang menyiapkan state yang dibutuhkan spec ini. `psm-universal-smoke` di dalamnya = no-op.
  - Urutan jalan: smoke universal dulu, lalu Kahn atas `requires` yang selalu mengambil spec siap
    dgn nama file terkecil (tanpa `requires` di mana pun = urutan nama file seperti dulu).
  - Satu konteks browser per engine dipakai SEMUA spec berurutan: cookie, login, keranjang dan
    alamat tersimpan spec sebelumnya masih ada. Spec yang butuh pengunjung baru logout dulu
    (`goto /index.php?mylogout=`); `requires` tak menjamin spec itu jalan TEPAT sebelum spec ini.
  - Dilewati dgn catatan `<file>: <alasan> — dilewati`: nama efektif ganda atau =
    `psm-universal-smoke`; `requires` bukan list string / menyebut spec tak ada / dirinya sendiri;
    anggota siklus; prasyaratnya dilewati (transitif).

SELEKSI `--scenarios <nama,...>` (diset ps-run-layer `--scenarios-from-failed`, CAP-4):
  - seed = nama yang gagal; di-drive seed + `requires` transitifnya + smoke, dalam urutan jalan
    di atas. Seed TANPA kunci `requires` juga menarik tiap spec sah yang nama filenya lebih kecil
    (beserta prasyaratnya); `"requires": []` tak menarik apa pun.
  - Sel dicap `scenario_set: partial`, atau `full` bila himpunan yang di-drive = set penuh.
  - Seed kosong / nama selain smoke yang tak cocok spec sah = set penuh (`full`), satu baris log
    kemajuan `END select-scenarios fallback-full: <alasan>` + stderr; tak pernah ke field rekaman.

Prasyarat browser (sekali per mesin): `docker pull mcr.microsoft.com/playwright:v<PLAYWRIGHT_VERSION>-noble`,
atau `--allow-image-pull` sekali. Chromium, Firefox & WebKit sudah di dalamnya, dan tag-nya mengikuti
versi playwright yang dikunci di header PEP723 (PLAYWRIGHT_VERSION), jadi build browser selalu cocok.
Khusus `--headed`: `uv run scripts/ps-e2e-run.py --install-browsers chromium,firefox` memasang build
browser host lewat playwright env skrip INI (versi terkunci yang sama).
"""
import argparse
import contextlib
import fcntl
import heapq
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

# Pakai-ulang orkestrasi Docker dari sibling ps-flashlight-run.py (impor by-path
# karena nama file ber-tanda-hubung) — satu implementasi spin/wait/exec/teardown.
_FL_PATH = Path(__file__).resolve().parent / "ps-flashlight-run.py"
_spec = importlib.util.spec_from_file_location("ps_flashlight_run", _FL_PATH)
assert _spec and _spec.loader, f"tak bisa memuat sibling {_FL_PATH}"
fl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fl)

DEFAULT_BROWSERS = "chromium,firefox"
# Kunci playwright = header PEP723 di atas (test menjaga keduanya sama). Naikkan keduanya
# bersamaan, lalu tarik image browser versi baru sekali per mesin.
PLAYWRIGHT_VERSION = "1.66.0"
# Browsers run in the official Playwright image; its tag must match the client version. Their
# limits live in fl.CONTAINER_LIMITS["browser"] (memory: psm_e2e_browser_memory); a kill at the
# limit is reported as infra, never as a finding.
BROWSER_IMAGE = f"mcr.microsoft.com/playwright:v{PLAYWRIGHT_VERSION}-noble"
BROWSER_PORT = 3000            # inside the container; the host port is ephemeral, loopback only
BROWSER_START_TIMEOUT = 60     # seconds until the Playwright server answers
INSTALL_BROWSERS_FLAG = "--install-browsers"
RUN_ID_RE = re.compile(r"^[0-9a-f]{12}$")  # bentuk fl.RUN_ID (uuid4 hex 12)
SUPPORTED_ENGINES = fl.SUPPORTED_ENGINES  # pemilik tunggal: ps-flashlight-run (normalizer sel)
SUPPORTED_ACTIONS = ("goto", "expect_no_fatal", "expect_visible", "expect_absent",
                     "expect_text", "expect_no_console_error",
                     # Keberadaan di DOM, nilai input, dan ketiadaan teks: tiga sumbu yang tak
                     # bisa dinyatakan expect_visible/expect_text (input hidden, nilai hasil
                     # autofill JS, opsi yang harus lenyap). Dibuat di project mycarrier_rj
                     # (Jul 2026) setelah alamat yang tak pernah tersimpan lolos dua ronde
                     # validasi, lalu hilang tanpa jejak di sana — kini dipegang pusat.
                     "expect_attached", "expect_value", "expect_no_text",
                     "click", "click_optional", "dispatch_click", "click_force", "hover",
                     "press", "fill", "select", "wait_for_text", "screenshot",
                     # `pointer` = klik/seret/gerak kursor di titik persen elemen (area di atas
                     # foto, gambar bebas, geser carousel); `upload` = isi field file;
                     # `expect_no_request` = aset berat tak dimuat sebelum dibutuhkan. Dari
                     # kbshopthelookcarousel siklus free-hotspots (Des 2026).
                     "pointer", "upload", "expect_no_request",
                     "expect_html", "expect_no_html",
                     # `viewport` = ubah ukuran halaman (uji responsif 375/820/1440 px);
                     # `expect_no_overflow` = tak ada scroll horizontal di selector (atau seluruh
                     # dokumen). Dari kbshopthelookcarousel Fase 5b (Des 2026): tata letak di
                     # lebar HP tak bisa dibuktikan lewat keterlihatan atau teks saja.
                     "viewport", "expect_no_overflow",
                     # `console_error_mark` = nama lama `reset_console_baseline` yang dipakai
                     # spec authored; keduanya punya cabang dan arti yang sama, dan keduanya
                     # BUKAN assertion sehingga tak masuk ASSERT_ACTIONS.
                     "console_error_mark",
                     # `reset_console_baseline` = pindahkan baseline error console ke titik
                     # langkah (cabangnya di `run_steps`): infrastruktur pengukuran, BUKAN
                     # assertion — ia tak masuk ASSERT_ACTIONS sebab tak menegakkan apa pun.
                     "reset_console_baseline",
                     # `php` = pasang premis di container PS (cabangnya di `run_steps`):
                     # bukan assertion browser, jadi tak masuk ASSERT_ACTIONS, tapi
                     # kegagalannya tetap VONIS — premis yang tak terpasang = uji yang gagal.
                     "php")
# Aksi yang benar-benar MENEGAKKAN sesuatu. goto/click/fill/screenshot menggerakkan browser
# tapi tak menyatakan apa pun soal benar/salah — `click` cuma membuktikan tombolnya ADA, bukan
# hasilnya benar. Diturunkan dari SUPPORTED_ACTIONS supaya aksi expect_* yang ditambahkan nanti
# ikut terhitung tanpa daftar kedua yang bisa melenceng.
ASSERT_ACTIONS = tuple(a for a in SUPPORTED_ACTIONS
                       if a.startswith("expect_") or a in ("wait_for_text",))
# `wait_for_text` ikut dihitung MESKI tak berawalan expect_: ia gagal bila teksnya tak pernah
# muncul dalam batas waktu, jadi ia menegakkan sesuatu persis seperti expect_text — hanya
# dengan kesabaran. Meninggalkannya di luar akan mengecilkan authored_assertions dan melemahkan
# gerbang e2e_smoke_only tepat pada skenario paling berharga (konfirmasi pembayaran).
# Aksi yang menilai RESPONS server (status + fatal) di URL yang dituju: konklusif tanpa login
# BO. Dulu konklusivitas dikunci per-AREA, jadi BO yang 500-fatal → login gagal → bo_authed
# False → SETIAP assertion BO tak konklusif, TERMASUK expect_no_fatal yang ada persis untuk
# menangkap fatal itu → pass palsu atas BO mati. BO PS sehat me-redirect request tanpa-auth ke
# AdminLogin (200/302, tanpa fatal), jadi goto/expect_no_fatal tak false-block tanpa login.
# SENGAJA TAK memuat expect_no_console_error: ia menilai console HALAMAN YANG TERMUAT — saat
# login gagal itu halaman login, bukan halaman BO module → memblok atas derau console login =
# misattribusi. Ia konklusif hanya lewat bo_authed (halaman authed benar-benar tercapai).
# Sisanya (expect_visible/expect_text/click/fill) butuh sesi & tetap tak konklusif tanpa auth.
# `php` & `reset_console_baseline` BUKAN aksi browser: langkahnya memutuskan sendiri
# konklusivitasnya di cabangnya (eksekusi container / geser indeks ctx), jadi mereka
# tak butuh — dan tak boleh — masuk daftar ini.
# `expect_html` / `expect_no_html` menilai body MENTAH respons (cabangnya di `run_steps`), jadi
# konklusif tanpa login BO: markup `<link>`/`<script>` tak punya box layout — tak bisa dinilai
# lewat keluarganya expect_visible — tapi ada di body yang captured.
SESSION_INDEPENDENT_ACTIONS = ("goto", "expect_no_fatal", "expect_html", "expect_no_html")
# Ambang SLOW fase `browser:<engine>` = detik per skenario (minimal PROGRESS_SLOW_AFTER). Dulu
# fase ini memakai 180 dtk umum, padahal 14 skenario sehat butuh ±250 dtk — SLOW palsu tiap run,
# dan orkestrator yang patuh "SLOW = tawarkan hentikan" bertanya ke operator lalu menunggu
# jawaban walau job selesai semenit kemudian (whatsappchat, Des 2026: rata-rata ±18 dtk/skenario).
E2E_SLOW_PER_SCENARIO = 30


def browser_slow_after(n_scenarios):
    """Ambang SLOW fase browser untuk `n_scenarios` skenario (detik)."""
    return max(fl.PROGRESS_SLOW_AFTER, int(n_scenarios) * E2E_SLOW_PER_SCENARIO)
# Aksi PENGGERAK yang membangun state yang dipakai langkah sesudahnya (form terisi, tombol
# tertekan, premis DB terpasang). Bila salah satunya GAGAL, sisa langkah skenario itu menilai
# halaman yang keadaannya tak dimaksud spec — dulu tiap langkah tetap dieksekusi dan
# masing-masing menunggu timeout penuh (±76 dtk per klik/isian), jadi satu langkah yang
# meleset jadi puluhan temuan turunan dan puluhan menit per browser (whatsappchat, Des 2026:
# interstitial token terlewat di langkah 22 -> ±45 langkah gagal berantai). Kini sisa langkah
# DILEWATI: masing-masing tercatat tak konklusif dengan kunci (skenario, step, aksi) miliknya,
# sehingga rekonsiliasi rerun paralel membacanya "tak dinilai", bukan "hilang". Assertion
# (expect_*, wait_for_text) dan goto TAK memicu ini: kegagalannya vonis, dan langkah sesudahnya
# tetap bermakna (mis. expect_no_fatal sesudah goto 500).
CASCADE_ACTIONS = ("click", "click_optional", "dispatch_click", "click_force", "hover",
                   "press", "fill", "select", "php", "viewport", "pointer", "upload")
# Kunci langkah per aksi: (wajib, opsional) selain `action` dan `note` (komentar bebas). Dicek
# discover_scenarios SEBELUM boot — dulu langkah tanpa `selector`, kunci salah ketik
# (`selecter`), atau `area` "FO" (terbaca BO) baru ketahuan sesudah container boot, atau tak
# pernah: `text` kosong cocok dgn halaman mana pun. Kunci di luar daftar aksinya = salah ketik
# atau aksi yang salah pilih (mis. `text` pada expect_visible), jadi ditolak, tak diabaikan.
STEP_KEYS = {
    "goto": ((), ("area", "path", "url", "retries", "status")),
    "expect_no_fatal": ((), ()),
    "expect_visible": (("selector",), ("timeout_ms",)),
    "expect_absent": (("selector",), ("timeout_ms",)),
    "expect_attached": (("selector",), ("timeout_ms",)),
    "expect_text": (("text",), ()),
    "expect_value": (("selector", "value"), ("timeout_ms",)),
    "expect_no_text": (("text",), ("timeout_ms",)),
    "expect_html": (("text",), ()),
    "expect_no_html": (("text",), ()),
    "expect_no_console_error": ((), ("ignore",)),
    "console_error_mark": ((), ()),
    "reset_console_baseline": ((), ()),
    # `no_retry` (bool) pada aksi interaksi = matikan retry untuk klik yang TIDAK boleh
    # diulang: timeout pada klik submit bisa datang SESUDAH POST mendarat, dan mengirim
    # form dua kali menambah baris ganda (lihat `_run_interaction`).
    "click": (("selector",), ("no_retry",)),
    "click_optional": (("selector",), ("no_retry",)),
    "dispatch_click": (("selector",), ()),
    "click_force": (("selector",), ("no_retry",)),
    "hover": (("selector",), ("timeout_ms", "no_retry")),
    "press": (("value",), ("selector", "timeout_ms", "no_retry")),
    "fill": (("selector", "value"), ("no_retry",)),
    "select": (("selector", "value"), ("by", "no_retry")),
    "wait_for_text": (("text",), ("timeout_ms",)),
    "screenshot": ((), ()),
    "php": (("code",), ()),
    # `width`/`height` bilangan bulat (px), dicek di step_problems — bukan string.
    "viewport": (("width", "height"), ()),
    "expect_no_overflow": ((), ("selector", "timeout_ms")),
    # `points` list [x, y] (persen), `press` boolean — dicek di step_problems.
    "pointer": (("selector", "points"), ("press",)),
    "upload": (("selector", "file"), ()),
    "expect_no_request": (("text",), ()),
}
POINTER_MIN, POINTER_MAX = -50, 150      # persen kotak elemen; di luar 0..100 = seret melewati tepi
POINTER_STEPS = 8                        # gerak antara per ruas, supaya pendengar pointermove terpicu
CONSOLE_SAMPLE_CHARS = 200                # panjang cuplikan tiap error console di pesan
VIEWPORT_MIN, VIEWPORT_MAX = 200, 4000   # batas `viewport.width/height` (px)
# expect_no_overflow: [scrollWidth, clientWidth] dari elemen pertama yang cocok dgn selector,
# atau elemen dokumen bila tanpa selector; null = tak ada yang cocok.
OVERFLOW_JS = ("(sel) => { const el = sel ? document.querySelector(sel) "
               ": document.documentElement; return el ? [el.scrollWidth, el.clientWidth] : null; }")
STEP_COMMON_KEYS = ("action", "note")
AREAS = ("fo", "bo")
SELECT_BY = ("label", "value", "index")   # `select.by`; default label
GOTO_MAX_RETRIES = 5                      # `goto.retries` — opt-in, dibatasi supaya 5xx yang
                                          # memang rusak tak ditunggu tanpa ujung
PLACEHOLDERS = ("mod", "fo", "bo", "browser")       # yang diganti substitute()
SUBSTITUTED_KEYS = ("path", "url", "text", "value")  # `selector` TIDAK disubstitusi
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Tombol "lanjut" interstitial "Invalid token" BO: legacy 1.7/8 `a.btn-continue`, Symfony
# "I understand the risk(s)" (9.x). Dipakai smoke universal; spec authored boleh menyalinnya.
BO_TOKEN_INTERSTITIAL_CONTINUE = 'a.btn-continue, :is(a,button):has-text("I understand the risk")'
CONTAINER_HTTP_PORT = 80          # nginx/apache flashlight mendengarkan di 80
DEFAULT_HOST_PORT = 8000
# Default admin flashlight (BO folder `admin-dev`); override lewat flag. Login BO
# bersifat best-effort — gagal login TAK memvonis, hanya menandai BO tak konklusif.
DEFAULT_ADMIN_PATH = "admin-dev"
DEFAULT_ADMIN_EMAIL = "admin@prestashop.com"
DEFAULT_ADMIN_PASSWORD = "prestashop"
DEFAULT_NAV_TIMEOUT_S = 60        # timeout per navigasi/aksi Playwright; flashlight dingin
                                  # butuh >20s di load pertama (kompilasi Smarty/Symfony)
WAIT_TEXT_TIMEOUT_MS = 15000      # default `wait_for_text`; step boleh menimpanya via timeout_ms
WAIT_TEXT_POLL_MS = 250           # jeda antar-cek; polling dipilih agar permukaan `page` yang
                                  # dituntut tetap sama dengan aksi lain (count() saja), jadi
                                  # logika ini tetap teruji dengan page-tiruan.
REFETCH_TIMEOUT_MS = 15000        # batas `expect_no_fatal` mengambil ulang body mentah lewat
                                  # APIRequestContext bila listener `response` melewatkan
                                  # navigasi yang dipicu klik
INTERACTION_MAX_ATTEMPTS = 2      # maksimum percobaan satu AKSI INTERAKSI (click / click_force /
                                  # hover / press / fill / select); assertion tak lewat jalur ini
                                  # sebab `expect_*` dan `wait_for_text` sudah menunggu sendiri
INTERACTION_RETRY_DELAY_MS = 750  # jeda antar percobaan; cukup untuk form BO yang baru di-render
                                  # ulang, tetap jauh di bawah timeout Playwright per aksi (60s)
INTERACTION_RETRY_TIMEOUT_MS = 15000  # batas waktu PERCOBAAN KEDUA: percobaan pertama sudah
                                      # menghabiskan nav_timeout (60 s), retry tidak boleh
                                      # membayar 60 s lagi — tanpa ini satu langkah mati
                                      # memakan ~121 s, bukan per run

SETTLE_TIMEOUT_MS = 15000         # batas tunggu settle (networkidle login BO / 'load'
                                  # sebelum expect_text) — BO polling XHR, jangan tunggu selamanya

# `dispatch_click`: event `click` di-dispatch LANGSUNG ke elemen, tanpa actionability /
# hit-testing Playwright. Kontrol yang dekorasi CSS-nya menelan pointer — switch Yes/No
# HelperForm contohnya, knob `<a class="slide-button btn">` plus label berposisi absolut —
# bikin `page.click` menunggu "receives events" selamanya sementara `expect_visible` dengan
# senang hati menyebut elemen itu visible. MouseEvent ditulis eksplisit (bukan
# page.dispatch_event) supaya bubbles/cancelable/view tegas: listener ter-delegasi di
# document — cara BO PrestaShop memasang handler-nya — ikut kepicu.
DISPATCH_CLICK_JS = ("(el) => el.dispatchEvent(new MouseEvent('click', "
                     "{bubbles: true, cancelable: true, view: window}))")

# --- Browser paralel (CAP-7, cell-contract.md > Parallel browsers) -------------------------
WORKER_FLAG = "--engine-worker"
# Perintah worker engine; path spec.json ditambahkan di belakangnya. Seam test: diganti wrapper
# yang memuat skrip ini, men-stub drive_engine, lalu memanggil worker_main yang asli.
WORKER_CMD = [sys.executable, str(Path(__file__).resolve()), WORKER_FLAG]
LOCKSTEP_POLL = 0.25          # detik antar-poll kunci BO & barrier lockstep
WORKER_REAP_GRACE = 10        # detik total menunggu worker sesudah SIGTERM sebelum SIGKILL —
                              # jauh di dalam JOB_STOP_GRACE stop_job
# Sel yang state-nya DISET anak dan dipertahankan apa adanya (tanpa derive_state).
CHILD_SET_REASONS = ("crash", "parallel-unconfirmed", "sequential-reset", "warm-reset", "stopped")
# Warm (CAP-5, cell-contract.md > Warm container). Unit TTL & poll keeper = konstanta modul
# supaya tes bisa mengecilkannya; nilai produksi: menit, poll <= 5 s.
WARM_TTL_UNIT = 60            # detik per menit `--warm-ttl`
WARM_IDLE_POLL = 5            # detik antar-cek jam idle keeper (<= 5 s)
SESSION_TOKEN_RE = re.compile(r"^[a-z0-9]{16}$")  # token sesi validasi (`--warm-owner`)
PS_DOCROOT = "/var/www/html"  # docroot flashlight (sama dgn INSTALL_BLOCK_SH)

# Tanda PHP fatal / error server yang bikin "shop rusak" (white-screen / 500).
FATAL_SIGNS = (
    "Fatal error", "PrestaShopException", "There was an error",
    "Whoops, looks like something went wrong", "500 Internal Server Error",
    "Uncaught Error", "Parse error", "syntax error, unexpected",
)
_SCRIPT_RE = re.compile(r"<script\b.*?</script>", re.IGNORECASE | re.DOTALL)


def fatal_sign_in(raw_body):
    """Tanda fatal pertama di body respons MENTAH, atau None.

    WAJIB diberi body mentah (`response.text()`), BUKAN `page.content()`.
    content() adalah DOM TERSERIALISASI: parser menutup setiap tag yang terbuka,
    jadi fatal yang memotong render di tengah `<script>` justru ikut tersapu regex
    di bawah dan terbaca "tak ada fatal" — lolos konklusif atas toko rusak.
    Di body mentah, script terpotong TAK punya `</script>` sehingga tak match
    _SCRIPT_RE dan fatalnya tetap terlihat.

    Blok script yang benar-benar tertutup dibuang: halaman PS sehat meng-embed
    kamus terjemahan/JSON yang bisa memuat frasa ini — match di sana = temuan
    memblok palsu atas module sehat.
    """
    visible = _SCRIPT_RE.sub("", raw_body or "")
    for s in FATAL_SIGNS:
        if s in visible:
            return s
    return None


def _track_document(sink, resp):
    """Simpan body MENTAH tiap respons dokumen, dikunci URL-nya, ke `sink`.

    Dikunci URL supaya expect_no_fatal mengambil body milik halaman yang SEDANG
    dibuka (page.url) — bukan body basi navigasi sebelumnya, bukan body iframe
    (URL-nya beda). Ini jalur BEST-EFFORT untuk navigasi yang dipicu klik; jalur
    utama (goto) menyimpan body langsung lewat _capture_body, karena Playwright
    sync baru mendispatch event saat ada panggilan API yang memompa event loop —
    listener saja TAK deterministik.
    """
    try:
        if resp.request.resource_type != "document":
            return
        sink[resp.url] = resp.text()
    except Exception:  # noqa: BLE001 — body tak tersedia; degrade jujur di titik pakai
        pass


def _capture_body(ctx, resp):
    """Ambil body MENTAH langsung dari respons goto — deterministik, tanpa event."""
    sink = ctx.get("doc")
    if sink is None or resp is None:
        return
    try:
        sink[resp.url] = resp.text()
    except Exception:  # noqa: BLE001 — body tak terbaca (redirect/non-teks); degrade jujur
        pass


def _refetch_document(page, ctx):
    """Body MENTAH URL halaman saat ini lewat APIRequestContext, atau None.

    Dipakai hanya bila navigasi yang dipicu KLIK tidak meninggalkan body di `ctx['doc']`:
    `_track_document` (listener `response`) best-effort, karena Playwright sync baru
    mendispatch event saat ada panggilan API yang memompa event loop — memompa lewat
    `wait_for_load_state` di titik pakai kadang tak cukup, dan `expect_no_fatal` lalu jatuh
    tak-konklusif (versi `ready` ikut jatuh atas sesuatu yang sebenarnya tak diukur).

    `page.context.request` memakai cookie jar konteks yang sama, jadi halaman bersesi (BO,
    halaman order, guest tracking) dirender sama; yang dibaca `APIResponse.text()` — body
    MENTAH, BUKAN `page.content()` — karena DOM terserialisasi menutup tag yang terbuka, sehingga
    fatal yang memotong render justru tak terbaca (lihat `fatal_sign_in`).

    Degradasi sadar: URL yang hanya lahir dari POST (form sekali-pakai dengan pesan flash) bisa
    dirender beda dari respons aslinya — ini permintaan GET ulang, bukan respons navigasi tadi,
    jadi pemakainya MENANDAI hasilnya di pesan langkah. Ambil gagal (URL kosong, timeout,
    non-teks) -> None.
    """
    url = getattr(page, "url", None)
    request = getattr(getattr(page, "context", None), "request", None)
    if not url or request is None:
        return None
    try:
        text = request.get(url, timeout=REFETCH_TIMEOUT_MS).text()
    except Exception:  # noqa: BLE001 — tanpa body tak ada yang dinilai
        return None
    sink = ctx.get("doc")
    if sink is not None and text is not None:
        sink[url] = text
    return text

# Dijalankan DI DALAM container flashlight setelah healthy: salin + install module
# (TANPA phpstan — coding-standard adalah wilayah Lapis 2). $MOD_NAME dari env.
# Blok yang SAMA dengan yang dipakai Lapis 2, dari pemiliknya — bukan salinan. Sentinelnya
# berpasangan dgn fl.parse_install yang sudah kita impor: reader dibagi, jadi writer-nya
# harus dibagi juga. Dua salinan yang kebetulan cocok tak menahan apa pun.
INSTALL_SH = fl.INSTALL_BLOCK_SH


# ---------------------------------------------------------------------------
# Fungsi murni (teruji tanpa Playwright/Docker)
# ---------------------------------------------------------------------------
def parse_browsers(raw, key="--browsers"):
    """'chromium,firefox' -> ['chromium','firefox'] lewat normalizer sel bersama.

    Huruf kecil, dedup, urutan tertulis. Engine tak didukung atau daftar kosong ->
    fl.CellConfigError (main: exit 2). Dulu jatuh diam-diam ke default, jadi typo
    `--browsers firefx` menjalankan chromium+firefox dan terbaca sebagai cakupan yang diminta.
    """
    return fl.normalize_engines(raw, key=key)


def host_port_from_domain(ps_domain, default=DEFAULT_HOST_PORT):
    """Ambil port host dari PS_DOMAIN 'localhost:8000' -> 8000. Tanpa port -> default."""
    if ps_domain and ":" in ps_domain:
        tail = ps_domain.rsplit(":", 1)[1]
        if tail.isdigit():
            return int(tail)
    return default


def host_from_domain(ps_domain, default="localhost"):
    """Ambil komponen host dari PS_DOMAIN 'shop.local:9100' -> 'shop.local'. Kosong -> default.

    PS_DOMAIN dipakai PrestaShop untuk membangun URL absolut (link, cookie domain), jadi host
    yang di-set operator adalah domain yang dikira toko itu miliknya. Lapis 4 harus men-drive
    host YANG SAMA — kalau tidak, ia menguji toko yang dikonfigurasi berbeda dari yang di-boot.
    Hanya PORT yang mengambang (bebas-bind); host dipertahankan.
    """
    if not ps_domain:
        return default
    return ps_domain.rsplit(":", 1)[0] if ":" in ps_domain else ps_domain


def pick_free_host_port(preferred=0):
    """Port host yang BEBAS: pakai `preferred` bila kosong, else port ephemeral OS.

    Dua sesi validasi paralel dulu sama-sama menurunkan port dari
    psm_flashlight_ps_domain (default 8000) → keduanya publish `:8000` → sesi kedua
    gagal `docker` bind. Port harus dipilih SEBELUM boot karena PrestaShop membangun
    URL absolut dari PS_DOMAIN saat container dibuat, dan Playwright mengikuti link
    nyata: host:port publish HARUS sama dengan PS_DOMAIN. Port ephemeral yang baru
    diketahui SESUDAH boot (docker `-p :80`) tak bisa dipakai — PS sudah memancarkan
    link ke port yang salah. Jadi kita bind socket di muka untuk menemukan port bebas.

    `preferred=0` (atau port yang sedang terpakai) → OS memilih port ephemeral bebas
    lewat bind(('', 0)). Socket ditutup sebelum return; ada jendela race kecil (TOCTOU)
    antara tutup socket & docker bind — pemanggil menutupnya dengan satu retry.
    """
    if preferred:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", preferred))
            return s.getsockname()[1]
        except OSError:
            pass  # preferred terpakai → jatuh ke ephemeral di bawah
        finally:
            s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("", 0))
        return s.getsockname()[1]
    finally:
        s.close()


# Deteksi tabrakan port tinggal di ps-flashlight-run (fase bring-up mencap END-nya
# `port-bentrok`); alias di sini untuk pemanggil & test lama.
_PORT_CONFLICT_SIGNS = fl.PORT_CONFLICT_SIGNS
_is_port_conflict = fl.is_port_conflict


def version_port_offset(full_ver):
    """Offset port host per versi: major*10 + minor (1.7.x→17, 8.1→81, 9.1→91, 10.0→100).

    Versi-versi satu run E2E boot serentak (ps-run-layer, satu proses per versi) dan dulu
    semuanya mem-probe port dasar yang SAMA (8000): probe lolos untuk semua karena belum ada
    yang mem-bind, lalu docker menolak semua kecuali satu → bring-up gagal ±40 dtk + retry
    per versi. Port dasar + offset deterministik memisahkan mereka sejak percobaan pertama
    (dan mudah dibaca: 8091 = 9.1). Versi tak terbaca → 0 (port dasar apa adanya)."""
    nums = re.findall(r"\d+", str(full_ver or ""))
    if len(nums) < 2:
        return 0
    return int(nums[0]) * 10 + int(nums[1])


def preferred_host_port(ps_domain, full_ver):
    """Port pilihan pertama satu versi: port dari PS_DOMAIN + offset versinya (≤ 65535)."""
    base = host_port_from_domain(ps_domain)
    port = base + version_port_offset(full_ver)
    return port if port <= 65535 else base


def base_urls(ps_domain, admin_path):
    """(fo_base, bo_base) dari PS_DOMAIN + folder admin flashlight."""
    host = ps_domain or f"localhost:{DEFAULT_HOST_PORT}"
    fo = f"http://{host}"
    bo = f"{fo}/{(admin_path or DEFAULT_ADMIN_PATH).strip('/')}"
    return fo, bo


def substitute(text, ctx):
    """Substitusi placeholder {mod}/{fo}/{bo}/{browser} di string spec.

    {browser} = engine aktif (ctx['engine']) — dipakai spec pembuat data supaya
    nama unik per-browser: dalam satu step lockstep engine berbagi satu DB, data
    duplikat dari browser pertama bikin browser kedua gagal palsu (memblok). Pass
    konfirmasi (`rerun-seq`, fallback login BO) memasang ctx['browser_token'] =
    `<engine>-seq`, satu-satunya yang membacanya adalah substitusi ini.
    """
    if not text:
        return text
    return (text.replace("{mod}", ctx["mod"])
                .replace("{fo}", ctx["fo"])
                .replace("{bo}", ctx["bo"])
                .replace("{browser}", ctx.get("browser_token") or ctx.get("engine", "")))


def universal_smoke():
    """Skenario built-in yang berlaku ke SEMUA module: shop tak rusak dgn module aktif.

    FO home (no-auth, selalu konklusif) + BO module manager. Di BO, goto/expect_no_fatal
    menilai RESPONS server (status + fatal) → konklusif tanpa login: BO PS sehat me-redirect
    request tanpa-auth ke AdminLogin (200, tanpa fatal), jadi hanya BO yang benar-benar 500/
    fatal yang memblok. Assertion isi ber-auth (expect_visible/expect_text) butuh login berhasil.
    Placeholder {mod} tersedia untuk skenario authored, bukan smoke ini.

    Module manager lewat route Symfony `improve/modules/manage` (ada di 1.7.8/8.1/9.1);
    `controller=AdminModules` tak ada lagi di 9.1 ("controller AdminModules is missing or
    invalid", 200 tanpa fatal — smoke lolos tanpa pernah memuat module manager). Tanpa token,
    BO menampilkan interstitial "Invalid token" (legacy `a.btn-continue`; Symfony "I understand
    the risk") — controller-nya baru jalan sesudah diklik, jadi smoke mengkliknya lalu menilai
    fatal di halaman module manager itu sendiri.
    """
    return {
        "name": "psm-universal-smoke",
        "source": "builtin",
        "steps": [
            {"action": "goto", "area": "fo", "path": "/"},
            {"action": "expect_no_fatal"},
            {"action": "expect_visible", "selector": "body"},
            {"action": "goto", "area": "bo", "path": "/index.php/improve/modules/manage"},
            {"action": "expect_no_fatal"},
            {"action": "click_optional", "selector": BO_TOKEN_INTERSTITIAL_CONTINUE},
            {"action": "expect_no_fatal"},
        ],
    }


def deleted_specs(module_dir):
    """Spec E2E yang git tahu ada, tapi tak ada di working tree. Return daftar nama file.

    Spec yang merah membuat vonis jujur: `ready` jatuh karena ada coverage yang diniatkan
    tapi tak jalan. Hapus filenya dan catatannya ikut mati bersamanya — jadi `ready` NAIK
    justru karena uji berkurang. Satu-satunya yang masih mengingat spec itu pernah ada
    adalah git, jadi ke sanalah kita bertanya.

    Lingkupnya sengaja penghapusan yang BELUM di-commit (staged maupun tidak): itulah
    jendela tempat "hapus uji yang merah lalu jalankan ulang validasi" terjadi. Penghapusan
    yang sudah di-commit adalah keputusan yang terekam dan bisa ditinjau lewat diff-nya —
    itu urusan review, bukan skrip ini, dan menandainya selamanya cuma bikin bising.

    Bukan repo git / git tak terpasang / tests/e2e tak pernah dilacak -> [] (tak bisa tahu;
    jangan menebak).
    """
    module_dir = Path(module_dir)
    try:
        r = subprocess.run(["git", "-C", str(module_dir), "status", "--porcelain",
                            "--untracked-files=no", "--", "tests/e2e"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    gone = set()
    for line in r.stdout.splitlines():
        # porcelain v1: "XY <path>" — X=index, Y=working tree. 'D' di salah satunya =
        # file yang dilacak git hilang dari disk.
        if len(line) > 3 and "D" in line[:2]:
            name = Path(line[3:].strip().strip('"')).name
            if name.endswith(".json"):
                gone.add(name)
    return sorted(gone)


# Kunci tingkat atas spec E2E yang sah. Kunci lain = spec dilewati dgn catatan (discover_scenarios).
# `note` = komentar bebas penulis, seperti di skenario Lapis 5; ejaan jamak `notes` dinormalisasi
# ke `note` oleh pemilik aturan yang sama (`ps-scenario-run._normalize_note_key`).
# `requires_modules` / `absent_modules` = prasyarat module PENDAMPING (lihat
# filter_scenarios_by_modules): satu container hanya bisa mewakili satu dunia.
SPEC_KEYS = ("name", "description", "steps", "requires", "given", "note",
             "requires_modules", "absent_modules")
MODULE_PREREQ_KEYS = ("requires_modules", "absent_modules")
SMOKE_NAME = "psm-universal-smoke"  # nama smoke built-in: dicadangkan, selalu jalan pertama


def step_problems(step):
    """Masalah isi satu langkah (aksinya sudah dikenal) — list teks, kosong = sah.

    Pemilik aturan bentuk langkah; `run_steps` tak mengulanginya (spec yang lolos ke sana
    sudah sah). Pasangan: STEP_KEYS, AREAS, PLACEHOLDERS.
    """
    action = step["action"]
    req, opt = STEP_KEYS[action]
    out = []
    extra = sorted(k for k in step if k not in STEP_COMMON_KEYS and k not in req and k not in opt)
    if extra:
        allowed = ", ".join(req + opt) or "tak ada selain action/note"
        out.append(f"kunci tak dikenal ({', '.join(extra)}; sah: {allowed})")
    for k in req:
        v = step.get(k)
        if action == "viewport":
            if isinstance(v, bool) or not isinstance(v, int) or not VIEWPORT_MIN <= v <= VIEWPORT_MAX:
                out.append(f"`{k}` wajib bilangan bulat {VIEWPORT_MIN}..{VIEWPORT_MAX} (dapat {v!r})")
            continue
        if action == "pointer" and k == "points":
            ok = isinstance(v, list) and v and all(
                isinstance(pt, list) and len(pt) == 2
                and all(isinstance(n, (int, float)) and not isinstance(n, bool)
                        and POINTER_MIN <= n <= POINTER_MAX for n in pt) for pt in v)
            if not ok:
                out.append("`points` wajib list titik [x, y] berupa persen "
                           f"{POINTER_MIN}..{POINTER_MAX}, minimal satu")
            continue
        if not isinstance(v, str):
            out.append(f"`{k}` wajib (string)")
        elif not v and not ((action in ("fill", "expect_value") and k == "value")
                            or (action == "upload" and k == "file")):
            # fill "" = mengosongkan field; expect_value "" = field harus kosong;
            # upload "" = berkas diambil kembali
            out.append(f"`{k}` kosong")
    for k in opt:
        # `timeout_ms`/`retries`/`status` bilangan, `no_retry` boolean — punya cek sendiri.
        if k in step and k not in ("timeout_ms", "retries", "status", "no_retry", "press") and not isinstance(step[k], str):
            out.append(f"`{k}` harus string")
        if k in step and k == "press" and not isinstance(step[k], bool):
            out.append(f"`press` harus boolean (dapat {step[k]!r})")
        if k in step and k == "no_retry" and not isinstance(step[k], bool):
            out.append(f"`no_retry` harus boolean (dapat {step[k]!r})")
    if action == "goto":
        if "area" in step and step["area"] not in AREAS:
            out.append(f"`area` {step['area']!r} tak dikenal (sah: {', '.join(AREAS)})")
        if "path" in step and "url" in step:
            out.append("`path` dan `url` bersamaan — `url` menang, `path` diabaikan; pilih satu")
        path = step.get("path")
        if isinstance(path, str) and path and not path.startswith("/"):
            out.append(f"`path` {path!r} harus diawali '/'")
        if "retries" in step:
            r = step["retries"]
            if isinstance(r, bool) or not isinstance(r, int) or not 0 <= r <= GOTO_MAX_RETRIES:
                out.append(f"`retries` harus bilangan bulat 0..{GOTO_MAX_RETRIES} (dapat {r!r})")
        if "status" in step:
            s = step["status"]
            if isinstance(s, bool) or not isinstance(s, int) or not 100 <= s <= 599:
                out.append(f"`status` harus bilangan bulat 100..599 (dapat {s!r})")
    if action == "select" and "by" in step:
        if step["by"] not in SELECT_BY:
            out.append(f"`by` {step['by']!r} tak dikenal (sah: {', '.join(SELECT_BY)})")
        elif step["by"] == "index" and not (isinstance(step.get("value"), str)
                                             and step["value"].isdigit()):
            out.append("`by` index butuh `value` berupa angka (posisi opsi, mulai 0)")
    if "timeout_ms" in step:
        t = step["timeout_ms"]
        if isinstance(t, bool) or not isinstance(t, int) or t < 1:
            out.append(f"`timeout_ms` harus bilangan bulat >= 1 (dapat {t!r})")
    for k in ("selector",) + SUBSTITUTED_KEYS:
        v = step.get(k)
        if not isinstance(v, str):
            continue
        names = _PLACEHOLDER_RE.findall(v)
        if k == "selector" and names:
            out.append(f"`selector` memuat placeholder ({', '.join('{' + n + '}' for n in names)}) "
                       "— selector tak disubstitusi, jadi tertulis apa adanya")
            continue
        bad = [n for n in names if n not in PLACEHOLDERS]
        if bad:
            out.append(f"placeholder tak dikenal di `{k}` ({', '.join('{' + n + '}' for n in bad)}; "
                       f"sah: {' '.join('{' + n + '}' for n in PLACEHOLDERS)})")
    return out


def _effective_name(f, data):
    """Nama efektif spec: `name` bila isi file objek JSON ber-`name` string tak kosong, else stem
    file (juga untuk file yang gagal dibaca/di-parse atau isinya bukan objek JSON)."""
    if isinstance(data, dict) and isinstance(data.get("name"), str) and data["name"]:
        return data["name"]
    return f.stem


def _clean_requires(raw):
    """`requires` yang sudah dicek list string -> daftar bersih (urutan deklarasi): entri
    `psm-universal-smoke` dibuang (no-op, smoke selalu jalan), duplikat diringkas (yang pertama)."""
    out = []
    for r in raw:
        if r != SMOKE_NAME and r not in out:
            out.append(r)
    return out


def _tarjan(nodes, edges):
    """Komponen terhubung kuat (Tarjan, iteratif) atas `nodes` dgn `edges[n]` = daftar tetangga
    (sudah dibatasi ke `nodes`). Return list komponen (list node)."""
    index, low, on_stack, stack, comps = {}, {}, set(), [], []
    counter = [0]
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(edges[root]))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            advanced = False
            for nxt in it:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]
                    counter[0] += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(edges[nxt])))
                    advanced = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                comps.append(comp)
    return comps


def discover_scenarios(module_dir):
    """Muat spec authored dari <module>/tests/e2e/*.json. Return (scenarios, notes).

    Spec tak valid (JSON rusak / tanpa 'steps' list / aksi tak dikenal / isi langkah cacat
    menurut `step_problems`) DILEWATI dengan catatan — tak crash, tak diam-diam hilang. Validasi aksi di sini supaya
    typo (mis. 'expect_visable') tak pernah terbaca hijau. Spec yang DIHAPUS tapi masih
    tercatat git juga dicatat: kalau tidak, menghapus uji yang merah menaikkan `ready`.

    Prasyarat `requires` (cell-contract.md > Scenario prerequisites, CAP-4) — pemilik tunggal
    keabsahan spec, jadi pra-pass ps-plan-layers memancarkan catatannya sebelum boot. Sesudah
    cek per-file, berurutan (tiap spec yang dilewati dapat SATU catatan, dari cek pertama yang
    melewatinya): (1) nama efektif dipakai > 1 spec, atau = `psm-universal-smoke` -> semua file
    bernama itu dilewati, satu catatan per nama; (2) `requires` bukan list string, menyebut spec
    yang tak ada, atau dirinya sendiri; (3) anggota siklus (Tarjan atas sisa Kahn); (4) prasyarat
    langsungnya dilewati (transitif). Entri `psm-universal-smoke` di `requires` = no-op.

    Return spec sah dalam URUTAN JALAN: Kahn atas `requires`, selalu mengambil spec siap dgn nama
    file terkecil (basename penuh, urutan `str`). Tiap dict membawa `requires`: None bila kunci
    absen, else daftar bersih (tanpa smoke, tanpa duplikat).
    """
    notes = []
    for name in deleted_specs(module_dir):
        notes.append(f"{name}: spec dihapus dari working tree tapi masih tercatat git — "
                     "pulihkan (git checkout) atau commit penghapusannya sbg keputusan sadar")
    e2e_dir = Path(module_dir) / "tests" / "e2e"
    if not e2e_dir.is_dir():
        return [], notes
    # Catatan per-file dalam urutan file: (file, teks). Teks None = catatan "tanpa expect_*"
    # yang tertunda — dipertahankan hanya bila spec itu lolos cek (1)-(4).
    per_file, noexpect = [], {}
    dropped_names = set()    # nama efektif file yang GUGUR cek per-file atau cek (1)
    cands = []               # spec yang lolos cek per-file, urut nama file
    for f in sorted(e2e_dir.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            per_file.append((f.name, f"{f.name}: gagal parse ({str(e)[:80]}) — dilewati"))
            dropped_names.add(f.stem)
            continue
        note_bad = _scenario_run()._normalize_note_key(data) if isinstance(data, dict) else None
        if note_bad:
            per_file.append((f.name, f"{f.name}: {note_bad} — dilewati"))
            dropped_names.add(_effective_name(f, data))
            continue
        extra = (sorted(str(k) for k in data if k not in SPEC_KEYS)
                 if isinstance(data, dict) else [])
        if extra:
            # Kunci tingkat atas yang tak dikenal DILEWATI, bukan diabaikan: `givne` (atau
            # runner lama yang tak kenal `given`) berarti kondisinya tak pernah ditanam, dan
            # langkah browser-nya akan menilai keadaan yang bukan yang dimaksud penulisnya.
            per_file.append((f.name, f"{f.name}: kunci tak dikenal ({', '.join(extra)}) — "
                             f"dilewati; sah: {', '.join(SPEC_KEYS)}"))
            dropped_names.add(_effective_name(f, data))
            continue
        steps = data.get("steps") if isinstance(data, dict) else None
        if not isinstance(steps, list) or not steps:
            per_file.append((f.name, f"{f.name}: tak ada 'steps' list — dilewati "
                             '(bentuk: {"name": "...", "steps": [{"action": "goto", ...}]})'))
            dropped_names.add(_effective_name(f, data))
            continue
        # Catatan menyebut kosakata yang SAH, bukan cuma yang salah: spec adalah satu-satunya
        # input yang ditulis tangan manusia, dan tanpa daftar ini penulisnya harus menebak
        # atau membuka --help — padahal SUPPORTED_ACTIONS ada tepat di sini.
        unknown = sorted({str((s.get("action") if isinstance(s, dict) else None) or "?")
                          for s in steps
                          if not isinstance(s, dict) or s.get("action") not in SUPPORTED_ACTIONS})
        if unknown:
            per_file.append((f.name, f"{f.name}: aksi tak dikenal ({', '.join(unknown)}) — "
                             f"dilewati; sah: {', '.join(SUPPORTED_ACTIONS)}"))
            dropped_names.add(_effective_name(f, data))
            continue
        bad_steps = [f"langkah {i} ({s['action']}): {'; '.join(probs)}"
                     for i, s in enumerate(steps) for probs in [step_problems(s)] if probs]
        # `upload.file` = path di dalam folder module: dicek dan dimutlakkan di sini, satu-satunya
        # tempat yang tahu folder module-nya (run warm & worker hanya menerima langkahnya).
        root = Path(module_dir).resolve()
        for i, s in enumerate(steps):
            if s["action"] == "upload" and isinstance(s.get("file"), str) and s["file"]:
                target = (root / s["file"]).resolve()
                if root not in target.parents or not target.is_file():
                    bad_steps.append(f"langkah {i} (upload): berkas {s['file']!r} tak ada di folder module")
        if bad_steps:
            per_file.append((f.name, f"{f.name}: {' | '.join(bad_steps)} — dilewati"))
            dropped_names.add(_effective_name(f, data))
            continue
        steps = [dict(s, file=str((root / s["file"]).resolve()))
                 if s["action"] == "upload" and s["file"] else s for s in steps]
        # `given`: bentuknya milik Lapis 5 (`given_problem`), satu aturan untuk dua lapis.
        given_bad = _scenario_run().given_problem(data["given"]) if "given" in data else None
        if given_bad:
            per_file.append((f.name, f"{f.name}: {given_bad} — dilewati"))
            dropped_names.add(_effective_name(f, data))
            continue
        prereq_bad = [k for k in MODULE_PREREQ_KEYS if k in data and module_names(data[k]) is None]
        if prereq_bad:
            per_file.append((f.name, f"{f.name}: {', '.join(prereq_bad)} harus nama module "
                             "(string) atau list nama module — dilewati"))
            dropped_names.add(_effective_name(f, data))
            continue
        # Spec tanpa satu pun aksi expect_* tak menegakkan apa pun — ia tetap DIJALANKAN
        # (sebuah `goto` yang kena HTTP 500 tetap temuan yang memblok), tapi tak dihitung
        # sebagai cakupan uji perilaku. Catatannya lahir di sini, pemilik tunggal aturan
        # "spec mana yang sah", supaya pra-pass ps-plan-layers ikut memancarkannya SEBELUM
        # container boot — dulu penulisnya baru tahu sesudah N versi x M browser terbakar.
        if not any(isinstance(s, dict) and s.get("action") in ASSERT_ACTIONS for s in steps):
            per_file.append((f.name, None))
            noexpect[f.name] = (f"{f.name}: tak ada aksi expect_* — skenario ini tak menegakkan "
                                f"apa pun, jadi tak dihitung sebagai cakupan uji perilaku (tetap "
                                f"dijalankan); assertion yang sah: {', '.join(ASSERT_ACTIONS)}")
        cands.append({"name": _effective_name(f, data), "source": f.name, "steps": steps,
                      "_data": data, "_given": data.get("given") or [],
                      "_mods": {k: module_names(data.get(k)) or [] for k in MODULE_PREREQ_KEYS}})

    # (1) nama efektif ganda / nama smoke yang dicadangkan.
    by_name = {}
    for c in cands:
        by_name.setdefault(c["name"], []).append(c)
    notes1, surv = [], {}
    for name, group in by_name.items():
        if len(group) > 1 or name == SMOKE_NAME:
            files = ", ".join(c["source"] for c in group)
            why = (f"nama {name!r} dicadangkan untuk smoke universal" if name == SMOKE_NAME
                   else f"nama {name!r} dipakai lebih dari satu spec")
            notes1.append((group[0]["source"], f"{files}: {why} — dilewati"))
            dropped_names.add(name)
        else:
            surv[name] = group[0]
    survivors = sorted(surv.values(), key=lambda c: c["source"])

    # Bersihkan & resolusikan `requires` SEKALI, sebelum cek (2)-(4).
    skipped = {}             # nama -> cek yang melewatinya (2/3/4)
    notes2, notes3, notes4 = [], [], []
    for c in survivors:
        data = c.pop("_data")
        c["requires"] = None
        c["_edges"], c["_dropped_req"] = [], []
        if "requires" not in data:
            continue
        raw = data["requires"]
        if not isinstance(raw, list) or not all(isinstance(r, str) for r in raw):
            notes2.append((c["source"], f"{c['source']}: requires bukan list string — dilewati"))
            skipped[c["name"]] = 2
            continue
        c["requires"] = _clean_requires(raw)
        bad = []
        for r in c["requires"]:
            if r == c["name"] or (r not in surv and r not in dropped_names):
                bad.append(r)   # dirinya sendiri / tak ada (termasuk "")
            elif r in surv:
                c["_edges"].append(r)
            else:
                c["_dropped_req"].append(r)  # hanya cocok file yang gugur -> cek (4)
        if bad:
            notes2.append((c["source"], f"{c['source']}: requires menyebut spec yang tak ada atau "
                           f"dirinya sendiri ({', '.join(repr(r) for r in bad)}) — dilewati"))
            skipped[c["name"]] = 2

    # Kahn (pemutus seri: nama file terkecil) atas spec yang lolos (1)-(2), edge antar-mereka saja.
    live = {c["name"]: c for c in survivors if c["name"] not in skipped}
    deps = {n: [r for r in c["_edges"] if r in live] for n, c in live.items()}
    indeg = {n: len(d) for n, d in deps.items()}
    dependents = {n: [] for n in live}
    for n, d in deps.items():
        for r in d:
            dependents[r].append(n)
    heap = [(live[n]["source"], n) for n, k in indeg.items() if k == 0]
    heapq.heapify(heap)
    order = []
    while heap:
        _src, n = heapq.heappop(heap)
        order.append(n)
        for m in dependents[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                heapq.heappush(heap, (live[m]["source"], m))
    # (3) sisa Kahn: anggota komponen kuat >= 2 spec = siklus; sisanya bergantung pada siklus (4).
    left = sorted((n for n in live if indeg[n] > 0), key=lambda n: live[n]["source"])
    leftset = set(left)
    for comp in _tarjan(left, {n: [r for r in deps[n] if r in leftset] for n in left}):
        if len(comp) < 2:
            continue
        files = ", ".join(sorted(live[n]["source"] for n in comp))
        for n in comp:
            skipped[n] = 3
            notes3.append((live[n]["source"],
                           f"{live[n]['source']}: bagian dari siklus requires ({files}) — dilewati"))
    # (4) prasyarat langsung dilewati (cek mana pun, termasuk entri yang hanya cocok file gugur),
    # transitif sampai titik tetap.
    changed = True
    while changed:
        changed = False
        for n, c in live.items():
            if n in skipped:
                continue
            if c["_dropped_req"] or any(r in skipped for r in c["_edges"]):
                skipped[n] = 4
                changed = True
    for c in survivors:
        if skipped.get(c["name"]) != 4:
            continue
        gone = [r for r in c["requires"] if r in c["_dropped_req"] or r in skipped]
        notes4.append((c["source"], f"{c['source']}: prasyarat dilewati ({', '.join(gone)}) — "
                       "dilewati"))

    kept = {c["source"] for c in survivors if c["name"] not in skipped}
    for src, text in per_file:
        if text is not None:
            notes.append(text)
        elif src in kept:
            notes.append(noexpect[src])
    for group in (notes1, notes2, notes3, notes4):
        notes.extend(text for _src, text in sorted(group, key=lambda x: x[0]))
    found = []
    for n in order:
        if n in skipped:
            continue
        c = live[n]
        found.append({"name": c["name"], "source": c["source"], "steps": c["steps"],
                      "requires": c["requires"], "given": list(c["_given"]), **c["_mods"]})
    return found, notes


def module_names(raw):
    """Nilai `requires_modules`/`absent_modules` -> daftar nama bersih, atau None bila bentuknya
    salah (bukan string / list string). Absen (None) = daftar kosong. Duplikat diringkas."""
    if raw is None:
        return []
    items = [raw] if isinstance(raw, str) else raw
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        return None
    out = []
    for x in items:
        x = x.strip()
        if x and x not in out:
            out.append(x)
    return out


def filter_scenarios_by_modules(scenarios, installed):
    """Pisah skenario yang prasyarat module PENDAMPING-nya terpenuhi. Return (jalan, dilewati).

    Satu container hanya bisa mewakili SATU dunia: "bankwire tak terpasang -> halaman menampilkan
    peringatan" dan "bankwire terpasang -> daftar ter-render" mustahil hijau berdua di toko yang
    sama. Dinilai terhadap module yang BENAR-BENAR ter-install di container versi ini (`installed`,
    sudah diverifikasi ke ps_module), bukan yang diminta — install bisa gagal:
      requires_modules -> semua harus ada, kalau tidak dilewati;
      absent_modules   -> satu pun ada = dilewati.
    Skenario yang `requires`-nya (urutan) menunjuk skenario yang dilewati ikut dilewati: ia
    dirancang berjalan sesudah prasyarat itu. Smoke universal tak punya kunci ini, jadi tak pernah
    tersaring. Yang dilewati dicatat beralasan (`skipped_scenarios`), bukan dianggap lolos —
    dan tidak masuk `scenario_notes` (itu catatan statis spec; plan membandingkannya)."""
    have = set(installed or [])
    run, skipped, gone = [], [], set()
    for sc in scenarios:
        missing = [m for m in sc.get("requires_modules") or [] if m not in have]
        present = [m for m in sc.get("absent_modules") or [] if m in have]
        after = [r for r in sc.get("requires") or [] if r in gone]
        if missing:
            why = f"butuh module pendamping yang tak ter-install: {', '.join(missing)}"
        elif present:
            why = f"menuntut module pendamping ABSEN, tapi terpasang: {', '.join(present)}"
        elif after:
            why = f"prasyarat skenario dilewati: {', '.join(after)}"
        else:
            run.append(sc)
            continue
        gone.add(sc.get("name"))
        skipped.append({"scenario": sc.get("name"), "source": sc.get("source"), "reason": why})
    return run, skipped


def select_scenarios(authored, seed):
    """Pilih skenario untuk `--scenarios <seed>` (cell-contract.md > Failed-only rerun, CAP-4).

    `authored` = keluaran discover_scenarios (sudah urut jalan); `seed` = nilai mentah flag.
    Return (spec terpilih dalam urutan jalan, None), atau (authored, "<alasan>") saat fallback ke
    set penuh. Seed dipecah di `,`, tiap fragmen di-strip, fragmen kosong dibuang, duplikat
    diringkas; tak bersisa = `empty seed`. Fragmen `psm-universal-smoke` cocok dgn smoke yang
    selalu didahulukan `main` (tak pernah tak-cocok); fragmen lain harus nama efektif spec sah,
    else `unknown: <repr>, ...`. Terpilih = seed + `requires` transitifnya; seed TANPA kunci
    `requires` juga menarik setiap spec sah yang nama filenya lebih kecil (aturan itu hanya
    untuk seed: prasyarat yang tertarik hanya menyumbang `requires` deklarasinya). Urutan tak
    pernah diubah — hasil = `authored` yang disaring. Smoke tak ada di daftar.
    """
    frags = []
    for part in seed.split(","):
        part = part.strip()
        if part and part not in frags:
            frags.append(part)
    if not frags:
        return authored, "empty seed"
    by_name = {s["name"]: s for s in authored}
    unknown = [f for f in frags if f != SMOKE_NAME and f not in by_name]
    if unknown:
        return authored, "unknown: " + ", ".join(repr(f) for f in unknown)
    want, stack = set(), []
    for f in frags:
        if f == SMOKE_NAME:
            continue
        s = by_name[f]
        stack.append(f)
        if s["requires"] is None:
            stack.extend(o["name"] for o in authored if o["source"] < s["source"])
    while stack:
        n = stack.pop()
        if n in want:
            continue
        want.add(n)
        stack.extend(by_name[n]["requires"] or [])
    return [s for s in authored if s["name"] in want], None


def _needs_bo(scenarios):
    """True bila ada langkah goto ke area 'bo' — memicu login admin best-effort."""
    for sc in scenarios:
        for step in sc.get("steps", []):
            if step.get("action") == "goto" and step.get("area") == "bo":
                return True
    return False


def _res(action, ok, conclusive, message, location):
    return {"action": action, "ok": bool(ok), "conclusive": bool(conclusive),
            "message": message, "location": location}


def _is_expected_status_error(entry, expected):
    """The browser's own "Failed to load resource ... status of 503" for a document whose status
    the spec asked for (`goto.status`). Nothing else on that page is excused."""
    text = entry.get("text") or ""
    return any(entry.get("source") == url and f"status of {status}" in text
               for url, status in expected)


def _fatal_message(status, raw_body):
    if status is not None and status >= 500:
        return f"HTTP {status} (server error)"
    sign = fatal_sign_in(raw_body)
    return f"tanda fatal: '{sign}'" if sign else "tak ada fatal"


def _resolve_url(step, ctx, area):
    if step.get("url"):
        return substitute(step["url"], ctx)
    base = ctx["fo"] if area == "fo" else ctx["bo"]
    return base + substitute(step.get("path", ""), ctx)


_RUN_DIR_STAMP = re.compile(r"^run-\d{8}-\d{6}$")


def run_shot_dir(base):
    """Subfolder screenshot khusus run ini — `<base>/run-<YYYYMMDD-HHMMSS>`.

    Idempoten: `base` yang SUDAH berstempel dikembalikan apa adanya. Orkestrator multi-versi
    (ps-run-layer.py) menstempel sekali lalu memberi folder yang sama ke tiap anak; tanpa ini
    tiap anak menstempel ulang, bukti visual N versi pecah jadi N folder, dan hanya satu yang
    sampai ke vonis — persis kelas yang pemisahan per-run ini ada untuk dicegah.

    Idempotensi ini AMAN dari kelas PNG-basi hanya karena stempel dibuat SEGAR tiap invokasi
    orkestrator: ps-run-layer memanggil run_shot_dir dengan base TANPA stempel (dari
    `--screenshot-dir <psm_reports_dir>/e2e-shots`), jadi dua run berbeda selalu dapat folder
    berbeda; anak-anak SATU run memakai ulang stempel induknya. Yang tak boleh: mengumpankan
    balik nilai `screenshot_dir` dari file lapis LAMA (sudah berstempel run lampau) ke run
    baru — itu akan menaruh PNG run baru di folder run lama. Tak ada jalur terdokumentasi yang
    melakukannya (reuse ps-plan-layers tak menjalankan ulang E2E), jadi kelasnya tetap tertutup;
    catat di sini supaya penambah fitur tak membuka seam itu tanpa sadar.

    Nama file screenshot deterministik (`<ver>/<engine>-<skenario>-<label>.png`) dan tak
    pernah dibersihkan, jadi satu folder datar menumpuk PNG dari run-run sebelumnya —
    termasuk versi yang tak lagi dalam cakupan run sekarang. Verifikasi visual Lapis 4
    menyuruh model MEMVONIS dari gambar itu, jadi folder datar membuka jalan: layout rusak
    dari run minggu lalu ditulis jadi `error` yang MEMBLOK module, atas bukti dari run yang
    sudah tak ada. Memisahkan per-run menghapus kelasnya di sumber — lebih baik daripada
    menaruh gotcha yang harus diingat model.
    """
    if not base:
        return None
    if _RUN_DIR_STAMP.match(Path(base).name):
        return str(Path(base))
    # Stempel BARU = satu-satunya titik yang tahu sebuah run dimulai: retensi dijalankan di sini,
    # bukan di jalur idempoten (anak orkestrator), supaya satu run memangkas sekali.
    prune_shot_runs(base)
    return str(Path(base) / f"run-{datetime.now():%Y%m%d-%H%M%S}")


# Retensi folder screenshot per-run (`<base>/run-<stempel>`). Tanpa ini setiap run menambah
# folder baru selamanya — satu project menumpuk 98 run / 1,7 GB PNG yang tak dibaca siapa pun:
# verifikasi visual hanya memvonis dari run SEKARANG (lihat run_shot_dir). Disimpan N run
# terbaru; folder yang masih disentuh dalam SHOT_RUN_MIN_AGE_S tak pernah dihapus, apa pun
# urutannya — run lain yang sedang jalan paralel (atau baru saja selesai dan sedang diperiksa)
# memakai folder itu. `PSM_E2E_SHOT_RUNS_KEEP=0` = simpan semua.
SHOT_RUNS_KEEP = 10
SHOT_RUN_MIN_AGE_S = 24 * 3600


def _newest_mtime(d):
    newest = d.stat().st_mtime
    for p in d.rglob("*"):
        try:
            newest = max(newest, p.stat().st_mtime)
        except OSError:
            pass
    return newest


def git_tracked_children(base):
    """Nama anak langsung `base` yang memuat file ter-track git (set kosong bila bukan repo /
    git tak ada). Folder run yang di-track = baseline yang sengaja dikapalkan project: menghapusnya
    membuat penghapusan diam-diam ikut commit berikutnya (paymentconfirmation 2026-12-15: commit
    artefak membawa 2323 penghapusan e2e-shots/run-* yang tak disebut siapa pun)."""
    try:
        cp = subprocess.run(["git", "-C", str(base), "ls-files", "-z", "--", "."],
                            capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return set()
    if cp.returncode != 0:
        return set()
    return {f.split("/", 1)[0] for f in cp.stdout.decode("utf-8", "replace").split("\0")
            if "/" in f}


def prune_shot_runs(base, keep=None, min_age_s=SHOT_RUN_MIN_AGE_S, now=None):
    """Hapus folder `run-<stempel>` lama di `base`, sisakan `keep` terbaru. Return yang dihapus.

    Hanya anak LANGSUNG `base` yang namanya cocok _RUN_DIR_STAMP yang disentuh — file lain di
    `base` milik orang lain. Urutan = nama (stempel waktu), bukan mtime. Best-effort: kegagalan
    baca/hapus tak pernah menggagalkan run E2E.
    """
    if keep is None:
        try:
            keep = int(os.environ.get("PSM_E2E_SHOT_RUNS_KEEP", SHOT_RUNS_KEEP))
        except ValueError:
            keep = SHOT_RUNS_KEEP
    if keep <= 0:
        return []
    now = time.time() if now is None else now
    try:
        runs = sorted((d for d in Path(base).iterdir()
                       if d.is_dir() and _RUN_DIR_STAMP.match(d.name)), key=lambda d: d.name)
    except OSError:
        return []
    removed, tracked_skipped = [], []
    tracked = git_tracked_children(base) if runs else set()
    # `keep - 1`: run yang AKAN dibuat sesudah ini ikut terhitung dalam N.
    for d in runs[:max(0, len(runs) - (keep - 1))]:
        if d.name in tracked:
            tracked_skipped.append(d.name)
            continue
        try:
            if now - _newest_mtime(d) < min_age_s:
                continue
            shutil.rmtree(d)
            removed.append(d.name)
        except OSError:
            continue
    if removed:
        print(f"e2e-shots: {len(removed)} folder run lama dihapus (simpan {keep} terbaru; "
              f"PSM_E2E_SHOT_RUNS_KEEP=0 = simpan semua)", file=sys.stderr)
    if tracked_skipped:
        print(f"e2e-shots: {len(tracked_skipped)} folder run lama ter-track git TIDAK dihapus "
              f"(mis. {tracked_skipped[0]}) — `git rm -r` sendiri bila memang tak dikapalkan",
              file=sys.stderr)
    return removed


def _snap(page, ctx, label):
    """Simpan screenshot bila ctx['screenshot_dir'] diset — best-effort, tak pernah gagalkan step.

    Artefak visual untuk 'cek web asli' (lihat render seperti user). Nama file:
    <engine>-<scenario>-<label>.png; path terkumpul di ctx['_shots'].
    """
    sdir = ctx.get("screenshot_dir")
    if not sdir:
        return
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{ctx.get('engine', '?')}-{ctx.get('scenario', '?')}-{label}")
    path = str(Path(sdir) / f"{safe}.png")
    try:
        page.screenshot(path=path, full_page=True)
        ctx.setdefault("_shots", []).append(path)
    except Exception:  # noqa: BLE001 — screenshot best-effort, jangan gagalkan skenario
        pass


def _is_timeout_error(exc):
    """True bila exception kelas timeout (Playwright: 'TimeoutError' / pesan 'Timeout ...').

    Hanya kelas ini yang diulang pada aksi interaksi; selector tak ketemu, JS exception, atau
    kegagalan validasi harus langsung jadi temuan, bukan dicoba dua kali.
    """
    return "timeout" in (type(exc).__name__ + " " + str(exc)).lower()


def _run_interaction(page, action, sel, value="", repeatable=True, by="label"):
    """Jalankan satu aksi interaksi dengan retry terbatas; return jumlah percobaan terpakai.

    Satu timeout transien di form BO pernah menggugurkan belasan langkah pada satu sel
    sementara stack identik lulus di sel lain. Assertion TIDAK lewat sini — `expect_*` /
    `wait_for_text` sudah menunggu sendiri. `repeatable=False` (langkah `no_retry: true` di
    spec) mematikan retry untuk aksi yang tak bisa diulang tanpa efek samping.
    """
    attempts = 0
    while True:
        attempts += 1
        try:
            # Percobaan kedua memakai batas waktunya sendiri, bukan default 60 s.
            kw = {} if attempts == 1 else {"timeout": INTERACTION_RETRY_TIMEOUT_MS}
            if action == "fill":
                page.fill(sel, value, **kw)
            elif action == "select":
                # `by` (label|value|index) = sumbu pemilihan opsi, lihat SELECT_BY.
                if by == "value":
                    page.select_option(sel, value=value, **kw)
                elif by == "index":
                    page.select_option(sel, index=int(value), **kw)
                else:
                    page.select_option(sel, label=value, **kw)
            elif action == "click_force":
                page.click(sel, force=True, **kw)
            elif action == "hover":
                page.hover(sel, **kw)
            elif action == "press":
                if sel:
                    page.locator(sel).press(value, **kw)
                else:
                    page.keyboard.press(value)
            else:
                page.click(sel, **kw)
            return attempts
        except Exception as exc:  # noqa: BLE001 — keputusan retry bergantung kelas exception
            if ((not repeatable) or attempts >= INTERACTION_MAX_ATTEMPTS
                    or not _is_timeout_error(exc)):
                raise
            time.sleep(INTERACTION_RETRY_DELAY_MS / 1000.0)


def _note(message, attempts):
    """Tandai langkah yang butuh lebih dari satu percobaan: '(coba=2)' di laporan.

    Keberhasilan karena percobaan kedua harus tetap terbaca sebagai keberhasilan Percobaan 2,
    bukan sebagai langkah yang bersih.
    """
    return message if attempts <= 1 else f"{message} (coba={attempts})"


def run_steps(page, steps, ctx):
    """Eksekusi langkah skenario terhadap `page` (Playwright-like). Return list hasil.

    `page` cukup mengekspos goto()->response(status), url, content()->str, locator(sel)
    (.first.is_visible()/.count()), get_by_text(txt).filter(visible=True)(.count()),
    click(sel), fill(sel,val), select_option(sel, label=) — sehingga logika ini teruji
    dengan page-tiruan. `wait_for_text` sengaja MEM-POLL count() alih-alih memakai API
    tunggu Playwright, supaya permukaan yang dituntut tak melebar dan ia tetap teruji.
    `expect_no_fatal` menilai body MENTAH dari ctx['doc'][page.url] (diisi
    _track_document lewat listener response); tanpa body itu ia TAK menilai (tak
    konklusif) alih-alih menebak dari DOM. `click_optional` = klik bila elemen ada,
    lewati tanpa gagal bila tidak (interstitial yang muncul hanya di sebagian versi).
    Assertion di area BO konklusif hanya bila ctx['bo_authed'] True. `expect_no_console_error`
    membaca error JS/console yang ditangkap drive_engine (ctx['console_sink'] sejak
    ctx['console_base']). Screenshot otomatis diambil sesudah goto & pada kegagalan bila
    ctx['screenshot_dir'] diset; aksi eksplisit `screenshot` juga tersedia.
    `expect_absent` = kebalikan `expect_visible`: yang dinilai KETIADAAN yang BERTAHAN, jadi
    pemindaian berjalan sepanjang batas (`timeout_ms`, default SETTLE_TIMEOUT_MS).
    `expect_no_text` = kebalikan `expect_text` dengan pengamatan sepanjang batas yang sama.
    `expect_attached` = elemen ada di DOM (tak harus terlihat); `expect_value` = properti
    `.value` input sama dgn `value` (sesudah strip) — keduanya mem-poll sampai batas.
    `expect_visible` settle `load` lebih dulu lalu mem-poll keterlihatan sepanjang
    `timeout_ms` — satu baca `is_visible()` kalah balapan pada engine yang menyelesaikan
    navigasi belakangan, jadi `visible=False` padahal elemennya tergambar.
    `dispatch_click` = event `click` di-dispatch langsung ke elemen lewat DISPATCH_CLICK_JS,
    tanpa hit-testing. `reset_console_baseline` = geser ctx['console_base'] ke titik langkah.
    `php` = pasang premis di container PS lewat ctx['shop_exec'] (descriptor eksekusi
    JSON-safe dari sesi yang di-boot runner); exit != 0 = gagal KONKLUSIF, tanpa eksekutor =
    tak menilai. Aksi non-browser (`php`, `reset_console_baseline`) konklusivitasnya tak
    bergantung login BO.
    Aksi penggerak (CASCADE_ACTIONS) yang gagal menghentikan skenario: sisa langkahnya
    tercatat tak konklusif "dilewati: prasyarat langkah N (<aksi>) gagal" tanpa dieksekusi.
    """
    results = []
    area = "fo"
    last_status = None
    expected_status = None  # `status` of the last goto, when the spec asks for one
    expected_errors = set()  # (url, status) the browser logs as an error although the spec asked for it
    blocked = None  # (idx, aksi) penggerak pertama yang gagal
    for idx, step in enumerate(steps):
        first = len(results)
        action = step.get("action")
        if blocked is not None:
            where = step.get("selector") or step.get("path") or step.get("url") or step.get("text") or ""
            r = _res(action or "?", False, False,
                     f"dilewati: prasyarat langkah {blocked[0]} ({blocked[1]}) gagal", where)
            r["step"] = idx
            results.append(r)
            continue
        if action == "goto":
            area = step.get("area", area)
        conclusive = ((area != "bo") or ctx.get("bo_authed", False)
                      or action in SESSION_INDEPENDENT_ACTIONS)
        try:
            if action == "goto":
                url = _resolve_url(step, ctx, area)
                # `retries` (opsional, default 0, opt-in per langkah) untuk halaman yang
                # KEBAGIAN ekor permintaan sebelumnya: tulis BO yang berat (simpan currency
                # memutar dataset CLDR tiap bahasa) bisa memegang satu-satunya worker PHP-FPM
                # lebih lama dari fastcgi_read_timeout flashlight (30 dtk) sementara PHP terus
                # jalan — tulisannya selesai, tapi permintaan berikutnya dapat 504 dari
                # gateway, kegagalan yang tak menyatakan apa pun soal module. Hanya 5xx yang
                # diulang dan hanya percobaan TERAKHIR yang divonis; status tiap percobaan
                # dilaporkan supaya retry tak menyamarkan halaman yang memang lambat. Sengaja
                # tak otomatis: retry diam-diam di semua goto menelan 500 module yang flaky.
                attempts = int(step.get("retries", 0)) + 1
                # `status`: a page that must answer 503 (maintenance, a paused connection) used to
                # be a finding on every goto, so specs reached it with a click (prestawp, Dec 2026).
                expected_status = step.get("status")
                tried = []
                if ctx.get("request_sink") is not None:
                    ctx["request_base"] = len(ctx["request_sink"])
                for _ in range(attempts):
                    resp = page.goto(url)
                    last_status = getattr(resp, "status", None) if resp is not None else None
                    _capture_body(ctx, resp)
                    tried.append(last_status)
                    if last_status is None or last_status < 500 or last_status == expected_status:
                        break
                detail = f"status={last_status}"
                if expected_status is None:
                    ok = last_status is None or last_status < 500
                else:
                    ok = last_status == expected_status
                    detail += f" (diminta {expected_status})"
                    if ok and last_status >= 400:
                        expected_errors.add((getattr(resp, "url", None) or url, last_status))
                if len(tried) > 1:
                    detail += " (percobaan: " + ", ".join(str(t) for t in tried) + ")"
                results.append(_res(action, ok, conclusive, detail, url))
                _snap(page, ctx, f"{idx:02d}-goto")
            elif action == "expect_no_fatal":
                unasked = last_status if last_status != expected_status else None
                if unasked is not None and unasked >= 500:
                    results.append(_res(action, False, conclusive, f"HTTP {last_status} (server error)", area))
                else:
                    try:
                        # Memompa event loop (Playwright sync mendispatch event hanya
                        # saat ada panggilan API) supaya body navigasi-lewat-klik sempat
                        # tertangkap listener, sekaligus menunggu dokumen selesai.
                        page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
                    except Exception:  # noqa: BLE001 — pompa best-effort
                        pass
                    body = (ctx.get("doc") or {}).get(getattr(page, "url", None))
                    via = ""
                    if body is None:
                        body = _refetch_document(page, ctx)
                        via = " (via ulang-ambil GET)" if body is not None else ""
                    if body is None:
                        # Tanpa body mentah halaman ini, tak ada penilaian jujur —
                        # jangan menebak dari page.content() (lihat fatal_sign_in).
                        results.append(_res(action, False, False,
                                            "body respons mentah tak tertangkap — fatal tak dinilai", area))
                    else:
                        results.append(_res(action, fatal_sign_in(body) is None, conclusive,
                                            _fatal_message(unasked, body) + via, area))
            elif action == "expect_visible":
                # Satu baca `is_visible()` kalah balapan: `expect_text` dan `expect_absent`
                # sudah settle/mem-poll duluan, `expect_visible` belum — Firefox 9.1
                # menyelesaikan navigasi form BO lebih lambat dan jawabannya `visible=False`
                # padahal form-nya tergambar di screenshot kegagalan. Settle `load` lalu poll
                # keterlihatan, sama bentuknya dengan dua aksi itu; `timeout_ms` spec menyusul.
                sel = step.get("selector", "")
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap dievaluasi
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                vis = False
                while True:
                    try:
                        vis = bool(page.locator(sel).first.is_visible())
                    except Exception:  # noqa: BLE001 — selector tak cocok = belum terlihat
                        vis = False
                    if vis or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, vis, conclusive, f"visible={vis} sel={sel}", sel))
            elif action == "expect_absent":
                # Kebalikan expect_visible: "tak boleh muncul". Yang dinilai adalah KETIADAAN
                # yang BERTAHAN, jadi pemindaian berjalan SEPANJANG batas, bukan satu baca di
                # detik pertama — BO 8/9 dan app FO React menyelipkan opsi setelah dokumen
                # selesai, dan membaca sekali akan hijau persis pada opsi yang ternyata muncul
                # 2 detik kemudian. Spec boleh memperpendek lewat timeout_ms (menunggu
                # ketiadaan = membayar jeda tanpa bukti ekstra bila halaman sudah stabil).
                sel = step.get("selector", "")
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap jalan
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                present = False
                while True:
                    try:
                        # filter(visible=True): yang display:none bukan kehadiran — template
                        # BO dan FO menaruh kandidat opsi tersembunyi.
                        present = page.locator(sel).filter(visible=True).count() > 0
                    except Exception:  # noqa: BLE001 — selector tak cocok = memang absent
                        present = False
                    if present or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, not present, conclusive,
                                    f"absent={not present} sel={sel}", sel))
            elif action == "expect_text":
                try:
                    # Settle pasca submit/redirect: tanpa ini konten halaman LAMA
                    # terbaca -> false-fail timing yang menggerus kepercayaan run merah.
                    page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap dievaluasi
                    pass
                txt = substitute(step.get("text", ""), ctx)
                # Teks yang BENAR-BENAR TERLIHAT. get_by_text saja tak cukup: ia
                # mencocokkan node teks apa pun termasuk yang display:none, dan BO
                # PrestaShop membawa template growl/modal tersembunyi — 'successful'
                # di sana bikin simpan yang GAGAL terbaca lolos konklusif.
                present = page.get_by_text(txt).filter(visible=True).count() > 0
                results.append(_res(action, present, conclusive, f"text present={present}: {txt[:50]}", area))
            elif action == "expect_attached":
                # Keberadaan di DOM, BUKAN keterlihatan. expect_visible mustahil dipenuhi
                # <input type="hidden"> (Playwright selalu melaporkan is_visible()=False),
                # begitu pula radio/checkbox `:checked` yang tersembunyi di balik switch
                # HelperForm — memakai expect_visible di sana = merah yang tak berarti apa-apa.
                # Bentuk sama dgn expect_visible: settle `load`, lalu poll sampai batas.
                sel = step.get("selector", "")
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap dievaluasi
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                attached = False
                while True:
                    try:
                        attached = page.locator(sel).count() > 0
                    except Exception:  # noqa: BLE001 — selector tak cocok = belum ada
                        attached = False
                    if attached or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, attached, conclusive,
                                    f"attached={attached} sel={sel}", sel))
            elif action == "viewport":
                # Bukan assertion dan tak terikat sesi: ubah ukuran berlaku di halaman mana pun.
                w, h = int(step["width"]), int(step["height"])
                page.set_viewport_size({"width": w, "height": h})
                results.append(_res(action, True, True, f"viewport {w}x{h}", f"{w}x{h}"))
            elif action == "expect_no_overflow":
                # Overflow horizontal = scrollWidth > clientWidth (+1 px untuk pembulatan
                # sub-piksel). Di-poll seperti expect_attached: tata letak bisa baru stabil sesudah
                # font, gambar, atau init JS. Selector yang tak pernah cocok = merah, bukan lulus.
                sel = step.get("selector", "")
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion still evaluated
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                dims = None
                while True:
                    try:
                        dims = page.evaluate(OVERFLOW_JS, sel or None)
                    except Exception:  # noqa: BLE001 — evaluation error = not measurable yet
                        dims = None
                    ok = bool(dims) and int(dims[0]) <= int(dims[1]) + 1
                    if ok or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                where = sel or "document"
                if not dims:
                    msg = f"overflow tak terukur: selector tak cocok ({where})"
                else:
                    msg = f"scrollWidth={dims[0]} clientWidth={dims[1]} ({where})"
                results.append(_res(action, ok, conclusive, msg, where))
            elif action == "expect_value":
                # Nilai input yang diisi JS hidup di PROPERTI .value, bukan atribut value:
                # selector [value="..."] tak pernah cocok dan expect_text tak melihatnya.
                # Satu-satunya cara menegakkan hasil autofill (kode pos/tujuan dari
                # autocomplete) dan nilai yang benar-benar tersimpan di form BO. Di-poll
                # karena autofill menyusul round-trip AJAX; dibandingkan sesudah strip.
                sel = step.get("selector", "")
                want = substitute(step.get("value", ""), ctx)
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap dievaluasi
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                got = None
                while True:
                    try:
                        loc = page.locator(sel)
                        got = loc.first.input_value() if loc.count() > 0 else None
                    except Exception:  # noqa: BLE001 — bukan elemen input / selector rusak
                        got = None
                    matched = got is not None and got.strip() == want.strip()
                    if matched or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, matched, conclusive,
                                    f"value={got!r} want={want!r} sel={sel}", sel))
            elif action == "expect_no_text":
                # Kebalikan expect_text, dengan settle + filter(visible) yang SAMA, dan —
                # seperti expect_absent — ketiadaan yang BERTAHAN: pemindaian berjalan
                # sepanjang batas. Membaca sekali lolos gratis di halaman yang belum
                # selesai render (opsi kurir yang menyusul lewat AJAX checkout).
                txt = substitute(step.get("text", ""), ctx)
                limit_ms = int(step.get("timeout_ms", SETTLE_TIMEOUT_MS))
                try:
                    page.wait_for_load_state("load", timeout=limit_ms)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap jalan
                    pass
                deadline = time.monotonic() + (limit_ms / 1000.0)
                present = False
                while True:
                    try:
                        present = page.get_by_text(txt).filter(visible=True).count() > 0
                    except Exception:  # noqa: BLE001 — locator gagal = tak terlihat
                        present = False
                    if present or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, not present, conclusive,
                                    f"text present={present} (harus absen): {txt[:50]}", area))
            elif action in ("expect_html", "expect_no_html"):
                # Markup MENTAH, bukan DOM: tag <link> / <script> tak punya box layout, jadi
                # keluarganya expect_visible tidak bisa dipakai walau asetnya ada.
                try:
                    # Pompa event loop + tunggu dokumen, sama seperti expect_no_fatal: body
                    # navigasi yang dipicu klik baru tertangkap listener saat ada panggilan API.
                    page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 — settle best-effort, assertion tetap dievaluasi
                    pass
                txt = substitute(step.get("text", ""), ctx)
                body = (ctx.get("doc") or {}).get(getattr(page, "url", None))
                if body is None:
                    body = _refetch_document(page, ctx)
                if body is None:
                    results.append(_res(action, False, False,
                                        "body respons mentah tak tertangkap — markup tak dinilai",
                                        area))
                else:
                    present = txt in body
                    want = (action == "expect_html")
                    results.append(_res(action, present == want, conclusive,
                                        f"markup present={present} (diharapkan={want}): {txt[:50]}",
                                        area))
            elif action == "expect_no_console_error":
                window = [e for e in ctx.get("console_sink", [])[ctx.get("console_base", 0):]
                          if not _is_expected_status_error(e, expected_errors)]
                # Hanya error milik halaman/module yang dinilai; yang bersumber dari origin
                # pihak ketiga atau aset theme/core tetap tercatat di console_errors (advisory)
                # dan disebut jumlahnya di pesan — tak ada yang lenyap tanpa jejak.
                errs = [e for e in window if e.get("scope", "page") == "page"]
                out_scope = len(window) - len(errs)
                # `ignore` = pola regex (case-insensitive) atas PESAN yang ditoleransi: derau
                # lingkungan sandbox (host luar tanpa DNS, widget pihak-ketiga, stringifikasi
                # objek oleh Playwright), bukan cacat halaman. `reset_console_baseline`
                # memisahkan WAKTU, `ignore` memisahkan IDENTITAS pesan; keduanya dihitung, jadi
                # tak ada pesan yang lenyap tanpa jejak. Regex rusak = TAK menilai, bukan lulus.
                ignore = step.get("ignore")
                pat = None
                if ignore:
                    try:
                        pat = re.compile(str(ignore), re.IGNORECASE)
                    except re.error:
                        results.append(_res(action, False, False,
                                            f"`ignore` bukan regex sah: {ignore} — error console "
                                            "tak dinilai", "browser-console"))
                if pat is not None or not ignore:
                    kept = [e for e in errs if pat is None or not pat.search(e.get("text") or "")]
                    skipped = len(errs) - len(kept)
                    # 200, bukan 60: pesan error JS biasanya baru menyebut penyebabnya sesudah
                    # nama kelas/fungsinya (carousel 2026-12-19: "TypeError: Cannot read
                    # properties of undefined (reading '...')" terpotong sebelum nama propertinya).
                    sample = "; ".join(
                        (e.get("text", "") or "")[:CONSOLE_SAMPLE_CHARS]
                        + (f" [{e.get('type')} @ {e['source'][:160]}]" if e.get("source") else f" [{e.get('type')}, no source]")
                        for e in kept[:3])
                    # Sumber yang tak dinilai disebut namanya, bukan cuma jumlahnya: "3 tak dinilai"
                    # tak memberi tahu apakah itu ps_accounts, theme, atau gateway pembayaran
                    # (diangkat dari patch lokal midtrans 2026-12-16).
                    labels = []
                    for e in window:
                        if e.get("scope", "page") != "page":
                            lab = out_of_scope_label(e)
                            if lab not in labels:
                                labels.append(lab)
                    results.append(_res(action, len(kept) == 0, conclusive,
                                        f"{len(kept)} error console/JS"
                                        + (f" ({skipped} diabaikan oleh ignore)" if skipped else "")
                                        + (f" ({out_scope} dari pihak ketiga/theme/module lain tak dinilai: "
                                           f"{', '.join(labels[:5])}{', …' if len(labels) > 5 else ''})"
                                           if out_scope else "")
                                        + (f": {sample}" if kept else ""),
                                        "browser-console"))
            elif action == "console_error_mark":
                # Titik nol untuk expect_no_console_error berikutnya — sama persis arti
                # `reset_console_baseline`, hanya memakai nama lama yang sudah dipakai spec
                # authored. BUKAN assertion: menggerakkan state tanpa menegakkan benar/salah.
                sink = ctx.get("console_sink")
                if sink is None:
                    results.append(_res(action, False, False,
                                        "mesin tanpa penangkap console — baseline tak dipindah",
                                        "browser-console"))
                else:
                    ctx["console_base"] = len(sink)
                    results.append(_res(action, True, True,
                                        f"baseline error console dimuat ulang di {len(sink)} pesan",
                                        "browser-console"))
            elif action == "reset_console_baseline":
                # Pindahkan baseline error console ke SINI: derau yang sudah lewat (mis. aset
                # 404 dari halaman install) berhenti dihitung, TANPA membutkan halaman dari
                # error baru sesudahnya. Hanya menggeser indeks ctx — bukan interaksi browser,
                # jadi konklusivitasnya tak bergantung login BO; tanpa penangkap console ia
                # TAK menilai, bukan pura-pura sukses.
                sink = ctx.get("console_sink")
                if sink is None:
                    results.append(_res(action, False, False,
                                        "mesin tanpa penangkap console — baseline tak dipindah",
                                        "browser-console"))
                else:
                    ctx["console_base"] = len(sink)
                    results.append(_res(action, True, True,
                                        f"baseline error console dimuat ulang di {len(sink)} pesan",
                                        "browser-console"))
            elif action == "click":
                sel = step.get("selector", "")
                attempts = _run_interaction(page, "click", sel,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive, _note("clicked", attempts), sel))
            elif action == "click_optional":
                # Utk elemen yang hanya muncul di sebagian versi (mis. interstitial
                # "Invalid security token" BO legacy 1.7/8, absen di Symfony 9):
                # klik bila ada, lewati TANPA gagal bila tidak.
                sel = step.get("selector", "")
                if page.locator(sel).count() > 0:
                    attempts = _run_interaction(page, "click", sel,
                                                repeatable=not step.get("no_retry", False))
                    results.append(_res(action, True, conclusive,
                                        _note("clicked (elemen ada)", attempts), sel))
                else:
                    results.append(_res(action, True, conclusive, "dilewati — elemen tak ada", sel))
            elif action == "dispatch_click":
                # Klik TANPA actionability/hit-testing: `click` di-dispatch langsung ke elemen
                # lewat DISPATCH_CLICK_JS, BUKAN page.click. Switch Yes/No HelperForm
                # contohnya — knob `<a class="slide-button btn">` + label berposisi absolut —
                # membuat page.click menunggu "receives events" selamanya sementara
                # expect_visible dengan senang hati menyebutnya visible. Aktivasi tetap jalan
                # (radio tercentang, `change` terpicu, form terkirim nilai), yang dilewati
                # hanya hit-testing koordinat. Locator.evaluate: selector Playwright (mis.
                # `text=`) tetap sah dan hanya "attached" yang ditunggu, bukan actionable.
                sel = step.get("selector", "")
                page.locator(sel).evaluate(DISPATCH_CLICK_JS)
                results.append(_res(action, True, conclusive,
                                    "clicked (dispatch, tanpa hit-testing)", sel))
            elif action == "click_force":
                # Klik tanpa hit-testing koordinat (Playwright `force=True`): elemen yang
                # aksinya sah tapi dekorasi CSS-nya menelan pointer. Aktivasi tetap jalan.
                sel = step.get("selector", "")
                attempts = _run_interaction(page, "click_force", sel,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive,
                                    _note("clicked (force)", attempts), sel))
            elif action == "hover":
                sel = step.get("selector", "")
                attempts = _run_interaction(page, "hover", sel,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive, _note("hovered", attempts), sel))
            elif action == "press":
                # Tombol keyboard, mis. "Escape" untuk menutup modal. `selector` opsional:
                # tanpa selector tombol dikirim ke page.keyboard (fokus halaman).
                sel = step.get("selector", "")
                key = substitute(step.get("value", ""), ctx)
                attempts = _run_interaction(page, "press", sel, key,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive,
                                    _note(f"pressed {key}", attempts), sel or "keyboard"))
            elif action == "pointer":
                # Kursor sungguhan di titik persen elemen: hit-testing, :hover, pointer capture
                # dan akhir seret berlaku seperti pada pengunjung. Kotak dibaca sesudah elemen
                # tampak dan digulir ke layar; Playwright menunggu ia diam.
                sel = step.get("selector", "")
                loc = page.locator(sel).first
                loc.scroll_into_view_if_needed()
                box = loc.bounding_box()
                if not box:
                    results.append(_res(action, False, conclusive, "elemen tak punya kotak di layar", sel))
                else:
                    pts = [(box["x"] + box["width"] * x / 100.0, box["y"] + box["height"] * y / 100.0)
                           for x, y in step["points"]]
                    held = step.get("press", True)
                    page.mouse.move(*pts[0])
                    if held:
                        page.mouse.down()
                    try:
                        for pt in pts[1:]:
                            page.mouse.move(pt[0], pt[1], steps=POINTER_STEPS)
                    finally:
                        if held:
                            page.mouse.up()
                    what = "moved" if not held else ("clicked" if len(pts) == 1 else "dragged")
                    results.append(_res(action, True, conclusive, f"{what} ({len(pts)} titik)", sel))
            elif action == "upload":
                sel = step.get("selector", "")
                path = step.get("file", "")
                page.set_input_files(sel, path if path else [])
                results.append(_res(action, True, conclusive,
                                    f"file {Path(path).name}" if path else "file dikosongkan", sel))
            elif action == "expect_no_request":
                txt = substitute(step.get("text", ""), ctx)
                sink = ctx.get("request_sink")
                if sink is None:
                    results.append(_res(action, False, False,
                                        "mesin tanpa penangkap permintaan — tak dinilai", area))
                else:
                    try:
                        page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
                    except Exception:  # noqa: BLE001 — pompa event best-effort
                        pass
                    hits = [u for u in sink[ctx.get("request_base", 0):] if txt in u]
                    results.append(_res(action, not hits, conclusive,
                                        f"{len(hits)} permintaan memuat {txt[:50]}"
                                        + (f": {hits[0][:120]}" if hits else ""), area))
            elif action == "fill":
                sel = step.get("selector", "")
                val = substitute(step.get("value", ""), ctx)
                attempts = _run_interaction(page, "fill", sel, val,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive, _note("filled", attempts), sel))
            elif action == "select":
                # Dipilih lewat LABEL (teks yang dilihat manusia), bukan value: spec ditulis
                # operator yang membaca dropdown, dan value-nya id numerik yang berbeda antar
                # instalasi (id_country Indonesia tak sama di tiap fixture). Playwright
                # auto-wait pada select_option, jadi field yang baru muncul setelah form
                # di-render ulang (mis. provinsi sesudah ganti negara) tak perlu didahului
                # expect_visible yang menilai seketika.
                # `by: "value"` untuk dropdown yang labelnya ikut bahasa toko tapi id-nya
                # dipatok fixture (id_country/id_state pada alamat uji); `index` = posisi.
                sel = step.get("selector", "")
                val = substitute(step.get("value", ""), ctx)
                by = step.get("by", "label")
                attempts = _run_interaction(page, "select", sel, val, by=by,
                                            repeatable=not step.get("no_retry", False))
                results.append(_res(action, True, conclusive,
                                    _note(f"selected {by}={val}", attempts), sel))
            elif action == "wait_for_text":
                txt = substitute(step.get("text", ""), ctx)
                limit_ms = int(step.get("timeout_ms", WAIT_TEXT_TIMEOUT_MS))
                deadline = time.monotonic() + (limit_ms / 1000.0)
                present = False
                while True:
                    # Sama seperti expect_text: hanya yang BENAR-BENAR TERLIHAT. BO PrestaShop
                    # membawa template growl/modal tersembunyi, jadi node teks yang display:none
                    # akan meloloskan halaman yang sebenarnya belum sampai.
                    present = page.get_by_text(txt).filter(visible=True).count() > 0
                    if present or time.monotonic() >= deadline:
                        break
                    time.sleep(WAIT_TEXT_POLL_MS / 1000.0)
                results.append(_res(action, present, conclusive,
                                    f"text present={present} dalam {limit_ms}ms: {txt[:50]}", area))
            elif action == "screenshot":
                _snap(page, ctx, f"{idx:02d}-shot")
                results.append(_res(action, True, conclusive, "screenshot diambil", ctx.get("screenshot_dir", "")))
            elif action == "php":
                # INFRASTRUKTUR premis, bukan assertion browser: menjalankan potongan PHP
                # (tanpa `<?php`, boleh multi-baris) di CONTAINER PS yang sama dengan sesi
                # browser ini — ctx['shop_exec'] = descriptor eksekusi JSON-safe yang dibangun
                # runner dari sesi yang ia boot, jadi worker paralel memakai container yang
                # sama tanpa menyalakan sesi baru. Spec butuh ini untuk state yang tak pernah
                # terbentuk lewat browser (baris ps_configuration, marker, trigger DB) atau
                # yang bentuk BO-nya beda total antar versi. Exit != 0 / PHP fatal = premis
                # uji TAK terpasang → gagal KONKLUSIF: memasang premis adalah bagian dari
                # test, bukan scaffolding yang layak dimaafkan. Tanpa eksekutor (mode manual
                # tanpa handle container) ia TAK menilai. `code` dipakai MENTAH: whitelist
                # substitusi tetap `path`/`url`/`text`/`value` saja.
                code = step.get("code", "")
                exec_spec = ctx.get("shop_exec")
                if not code.strip():
                    results.append(_res(action, False, False,
                                        "langkah php tanpa `code` — tak dieksekusi", "shop"))
                elif not exec_spec:
                    results.append(_res(action, False, False,
                                        "mesin tanpa eksekutor container — langkah php tak "
                                        "dijalankan", "shop"))
                else:
                    ok, out = _exec_in_shop(exec_spec, code, int(exec_spec.get("timeout", 120)))
                    results.append(_res(action, bool(ok), True,
                                        "php ok" if ok else f"php gagal: {php_fail_detail(out)}",
                                        "shop"))
            else:
                # Backstop discover_scenarios: aksi tak dikenal TIDAK boleh terbaca lolos —
                # ok=False + conclusive=False -> masuk kanal inconclusive, bukan silent pass.
                results.append(_res(action or "?", False, False, "aksi tak dikenal — tak dieksekusi", ""))
        except Exception as e:  # noqa: BLE001 — selector timeout / nav gagal = assertion gagal
            results.append(_res(action or "?", False, conclusive, f"exception: {str(e)[:120]}", ""))
        # Indeks 0-based langkah di list `steps` spec — temuan membawanya (Evidence record >
        # Producers: tiap temuan dapat `action` + `step`), jadi (skenario, step, aksi) unik.
        for r in results[first:]:
            r["step"] = idx
        if results and not results[-1]["ok"]:
            _snap(page, ctx, f"{idx:02d}-FAIL-{action or 'x'}")
            if action in CASCADE_ACTIONS and len(results) > first:
                blocked = (idx, action)
    return results


def count_authored_assertions(driven):
    """Berapa assertion authored yang BENAR-BENAR dinilai di versi ini — fakta yang DIHITUNG.

    Dulu pertanyaan "module ini punya uji perilaku?" dijawab dari NAMA skenario: ada `source`
    yang bukan `builtin:` berarti ya. Itu premis STRUKTURAL, dan sebuah spec berisi dua
    `screenshot` — nol assertion — menjawabnya "ya" juga, jadi `ready` naik dari false ke true
    karena sebuah FILE ada. Insentifnya terbalik: cara termurah dapat siap-rilis justru menulis
    spec kosong, kebalikan dari tekanan menuju TDD yang jadi alasan gerbang ini dipilih.

    Yang dihitung: hasil dari skenario authored (bukan builtin), aksinya keluarga expect_*, DAN
    konklusif — assertion yang tak konklusif (mis. area BO tanpa login) tak membuktikan apa pun,
    sejalan aturan "jangan percaya sesi rusak" yang sudah berlaku di seam lain.
    """
    n = 0
    for eng in driven:
        for sc in eng.get("scenarios", []):
            if str(sc.get("source", "")).startswith("builtin"):
                continue
            for r in sc.get("results", []):
                if r.get("action") in ASSERT_ACTIONS and r.get("conclusive"):
                    n += 1
    return n


def scenario_counts(eng):
    """{scenario: {assertions, console_errors}} of one engine: the per-spec share of the cell's
    totals, so a split or partial run can add them up without counting a spec twice."""
    return {sc["name"]: {"assertions": count_authored_assertions([{"scenarios": [sc]}]),
                         "console_errors": len(sc.get("console_errors") or [])}
            for sc in eng.get("scenarios", [])}


def assemble_findings(full_ver, driven):
    """Dari hasil tiap engine, pisahkan temuan konklusif (memblok) vs inconclusive.

    driven = list dict per engine: {"browser", "scenarios":[{name,source,results}]}.
    """
    findings, inconclusive = [], []
    for eng in driven:
        engine = eng["browser"]
        for sc in eng.get("scenarios", []):
            for r in sc["results"]:
                if r["ok"]:
                    continue
                if r["conclusive"]:
                    findings.append({
                        "id": f"e2e-{sc['name']}-{r['action']}",
                        "severity": "error",
                        "message": f"[{engine}/{sc['name']}] {r['action']}: {r['message']}",
                        "location": r["location"],
                        "fix": "periksa perilaku module di versi ini / perbaiki skenario E2E",
                        "browser": engine, "scenario": sc["name"], "source": sc["source"],
                        "action": r["action"], "step": r.get("step"),
                        "versions": [full_ver],
                    })
                else:
                    inconclusive.append({
                        "browser": engine, "scenario": sc["name"], "action": r["action"],
                        "step": r.get("step"),
                        "message": r["message"], "location": r["location"],
                    })
    return findings, inconclusive


# ---------------------------------------------------------------------------
# Jembatan runtime (butuh Docker / Playwright) — impor lazy agar unit test bersih
# ---------------------------------------------------------------------------
def playwright_available():
    """True bila paket playwright terpasang (bukan berarti binary browser sudah di-install).

    Catatan: dijalankan lewat `uv run`, paket ini auto-provisioned (header PEP 723),
    jadi degrade nyata biasanya di tingkat BINARY browser (lihat browser_available) —
    yaitu `playwright install chromium firefox` yang belum dijalankan.
    """
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


def host_browser_available(engine):
    """True bila binary engine HOST sudah di-`playwright install` — probe murah tanpa launch.
    Hanya untuk `--headed`."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:  # noqa: BLE001
        return False
    try:
        with sync_playwright() as p:
            btype = getattr(p, engine, None)
            if btype is None:
                return False
            path = btype.executable_path  # path terhitung; file ADA hanya bila terpasang
            return bool(path) and Path(path).exists()
    except Exception:  # noqa: BLE001
        return False


def browser_available(engine, headed=False):
    """Prerequisite gate for one engine, checked BEFORE the shop boots: a flashlight boot must not
    be spent only to find out that there is no browser. Headless = the browser image is present
    (it carries every supported engine); `--headed` = the host binary is installed."""
    if headed:
        return host_browser_available(engine)
    return engine in SUPPORTED_ENGINES and fl.image_present(BROWSER_IMAGE)


class BrowserServerError(Exception):
    """The browser container did not start, or its Playwright server never answered."""


def _browser_run_cmd(name, package_dir, secret):
    """`docker run` command of one Playwright server.

    The image ships browsers but no Playwright package, so the package of this script's own
    environment is mounted read-only: server and client are then the same build, and nothing is
    fetched from npm. Labels are the shared ownership labels (--stop-job, --cleanup-orphans);
    never `psm.slots`, which counts shops. The random path keeps other local users out.
    """
    return ["docker", "run", "-d", "--pull", "never", "--init", "--name", name, *fl._label_flags(),
            *fl._limit_flags("browser"), "--shm-size", "1g", "--user", "pwuser", "-p", f"127.0.0.1::{BROWSER_PORT}",
            "-v", f"{package_dir}:/opt/playwright:ro", BROWSER_IMAGE,
            "node", "/opt/playwright/cli.js", "run-server", "--host", "0.0.0.0",
            "--port", str(BROWSER_PORT), "--path", f"/{secret}"]


def _docker_out(*args):
    """(ok, stdout, stderr) of one short docker command; docker trouble = not ok."""
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True,
                           timeout=fl.DOCKER_CMD_TIMEOUT)
    except (subprocess.SubprocessError, OSError) as e:
        return False, "", str(e)
    return r.returncode == 0, (r.stdout or "").strip(), (r.stderr or "").strip()


def _answers_http(port):
    """True once the server on this loopback port sends any HTTP response."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3):  # noqa: S310
            return True
    except urllib.error.HTTPError:
        return True
    except (OSError, ValueError):
        return False
    except Exception:  # noqa: BLE001 — half-open port while the server starts
        return False


def _wait_browser_server(name, timeout, poll=0.1, check_every=3.0):
    """Host port of the running server. Exited or silent container -> BrowserServerError.

    The port is polled over HTTP; docker itself is asked only every `check_every` seconds, because
    one docker call can cost most of a second.
    """
    deadline = time.monotonic() + timeout
    next_check = time.monotonic() + check_every
    port = None
    while time.monotonic() < deadline:
        if port is None:
            ok, out, _err = _docker_out("port", name, f"{BROWSER_PORT}/tcp")
            m = re.search(r":([0-9]+)$", out.splitlines()[0]) if ok and out else None
            port = int(m.group(1)) if m else None
        if port is not None and _answers_http(port):
            return port
        if port is None or time.monotonic() >= next_check:
            ok, running, _err = _docker_out("inspect", "--format", "{{.State.Running}}", name)
            if ok and running != "true":
                break
            next_check = time.monotonic() + check_every
        time.sleep(poll)
    raise BrowserServerError(f"server Playwright di container tak menjawab: {fl._logs(name)[-120:]}")


def browser_container_trouble(name):
    """Why results of this container cannot be trusted, or None. A browser killed at the memory
    limit makes steps fail in ways that look like module findings."""
    ok, out, err = _docker_out("inspect", "--format", "{{.State.Running}} {{.State.OOMKilled}}", name)
    if not ok:
        return f"container browser hilang: {err[-120:]}"
    running, _, oom = out.partition(" ")
    if oom == "true":
        return ("proses browser dimatikan karena batas memori container "
                f"({fl.CONTAINER_LIMITS['browser']['memory'] or 'tanpa batas'}); naikkan "
                "psm_e2e_browser_memory")
    return None if running == "true" else "container browser berhenti di tengah run"


@contextlib.contextmanager
def browser_server(engine):
    """One Playwright server container for one engine pass. Yields (container name, ws URL);
    always removed on exit (stop signals included). Start failure -> BrowserServerError."""
    import playwright
    package_dir = Path(playwright.__file__).resolve().parent / "driver" / "package"
    name = f"{fl.CONTAINER_PREFIX}-{fl._name_infix()}browser-{engine}-{uuid.uuid4().hex[:8]}"
    secret = uuid.uuid4().hex
    try:
        cmd = _browser_run_cmd(name, package_dir, secret)
        ok, _out, err = _docker_out(*cmd[1:])
        if not ok:
            raise BrowserServerError(f"container browser gagal start: {err[-150:]}")
        port = _wait_browser_server(name, BROWSER_START_TIMEOUT)
        yield name, f"ws://127.0.0.1:{port}/{secret}"
    finally:
        _docker_out(*fl._rm_command("container", name)[1:])


def wait_http(url, timeout, poll=2.0):
    """Poll GET url sampai respons < 500 (200/redirect) / timeout. Return (ok, status, responded).

    `responded` True begitu server membalas HTTP apa pun — TERMASUK 5xx: nginx+kernel PS
    menjawab, jadi port jelas terpublish & boot berhasil. 5xx yang BERTAHAN sepanjang timeout
    (500 saat cold-start akan resolve jadi 200 lewat poll) adalah bukti MODULE merusak toko,
    bukan infra — pemanggil harus membiarkan browser + expect_no_fatal memvonisnya, jangan
    menyapunya ke kanal infra. `responded` False hanya bila TAK ada respons TCP sama sekali
    (connection refused / timeout tanpa HTTP) = port publish / boot memang gagal.
    """
    deadline = time.monotonic() + timeout
    last = "no-response"
    responded = False
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=10) as r:  # noqa: S310 (localhost)
                return True, r.status, True
        except urllib.error.HTTPError as e:
            responded = True
            if e.code < 500:
                return True, e.code, True
            last = f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            last = str(e)[:80]
        time.sleep(poll)
    return False, last, responded


# Salin + install module: implementasinya milik ps-flashlight-run (writer INSTALL_BLOCK_SH,
# reader parse_install, dan pemanggilnya di satu tempat — dibagi dgn Lapis 5). Nama level-modul
# tetap ada: pemanggil di bawah mencarinya lewat global, jadi seam test `mod.install_module`
# tetap berlaku. Return (info, err_or_None); info memuat ok/no_console/no_psroot/no_verdict.
install_module = fl.install_module


def _console_tail(cp, limit=500):
    """Ekor keluaran exec install/verifikasi: sebab gagal terbaca TANPA boot ulang (±3 menit)."""
    text = "\n".join(p for p in ((cp.stdout, cp.stderr) if cp else ()) if p).strip()
    return text[-limit:] if text else None


def install_extra_modules(session, extras, timeout):
    """Install module PENDAMPING (`[{name, path}]`, urutan config) di container yang sudah hidup,
    SEBELUM module yang diuji — seperti toko nyata, dan sama di boot dingin maupun keeper warm
    (baseline keeper memuatnya). Return `[{name, path, ok, error, detail}]`.

    Lewat INSTALL_BLOCK_SH yang sama dengan mount-nya sendiri ($SRC = fl.extra_mount_path(i)).
    Gagal TIDAK membatalkan versi: namanya tak ikut terpasang, jadi skenario yang membutuhkannya
    dilewati beralasan — bukan merah, bukan lolos diam-diam. Console yang bilang sukses
    diverifikasi ke ps_module (fl.VERIFY_INSTALL_SH): `not_registered` = gagal; verifier yang tak
    berjalan (infra) mempertahankan vonis console."""
    out = []
    for i, extra in enumerate(extras or []):
        row = {"name": extra["name"], "path": extra["path"], "ok": False, "error": None,
               "detail": None}
        try:
            with fl.phase("install-extra", timeout, extra["name"]):
                cp = fl._exec(session, {"MOD_NAME": extra["name"], "SRC": fl.extra_mount_path(i)},
                              fl.INSTALL_BLOCK_SH, timeout)
        except subprocess.TimeoutExpired:
            out.append({**row, "error": f"timeout {timeout}s meng-install module pendamping"})
            continue
        inst = fl.parse_install((cp.stdout or "") + (cp.stderr or ""))
        if inst.get("copy_fail"):
            out.append({**row, "error": "gagal menyalin module pendamping dari mount-nya",
                        "detail": _console_tail(cp)})
            continue
        if not inst.get("ok"):
            out.append({**row, "error": "core menolak install module pendamping",
                        "detail": _console_tail(cp)})
            continue
        try:
            vcp = fl._exec(session, {"MOD_NAME": extra["name"]}, fl.VERIFY_INSTALL_SH, timeout)
            reg = fl.parse_registered((vcp.stdout or "") + (vcp.stderr or ""))
        except subprocess.TimeoutExpired:
            vcp, reg = None, {}
        if reg.get("not_registered"):
            out.append({**row, "error": "console melaporkan install berhasil, tapi module tidak "
                                        "terdaftar di ps_module (install() pulang false)",
                        "detail": "\n".join(t for t in (_console_tail(cp), _console_tail(vcp)) if t)})
        else:
            out.append({**row, "ok": True})
    return out


def installed_extra_names(results):
    """Nama module pendamping yang benar-benar ter-install dari hasil install_extra_modules."""
    return [r["name"] for r in results or [] if isinstance(r, dict) and r.get("ok")]


def _bo_login(page, ctx):
    """Login BO best-effort (form AdminLogin: input email/passwd stabil 1.7/8/9).

    Tombol submit — verified vs flashlight 1.7.8.11/8.1.6/9.1.4: NAME `submitLogin`
    di 1.7 & 8 (form legacy; dan cocok ke DUA tombol — login + "Send reset link"),
    `submit_login` di 9 (Symfony). ID `#submit_login` sama di ketiganya — klik via id,
    satu-satunya selector yang jalan di ketiga versi.

    Sukses = sinyal STRUKTURAL ganda, bukan absen substring di HTML terserialisasi
    (halaman 500 / interstitial token juga tanpa field passwd → cek substring lama
    lapor sukses palsu → assertion BO jadi konklusif-memblok atas kegagalan infra):
    field passwd hilang (locator count 0) DAN URL sudah meninggalkan halaman login
    (`_left_login`: `controller=AdminLogin` 1.7/8, path `…/login` Symfony 9).
    Dicoba 2x — POST+redirect pertama flaky di cold-container 1.7/8 (verified).

    Penantian settle DIBATASI dan tak pernah menggugurkan percobaan: dashboard 9.1 pertama
    sesudah boot dingin bisa > 90 dtk sebelum event `load` (verified live 9.1.4, chromium yang
    login duluan) padahal login sudah sukses — cek struktural tetap dijalankan. Percobaan yang
    membuka AdminLogin tapi dialihkan ke BO ber-auth (sesi sudah login dari percobaan
    sebelumnya) = sukses, bukan mencari field email yang tak ada.
    """
    for _ in range(2):
        try:
            page.goto(ctx["bo"] + "/index.php?controller=AdminLogin")
            if _bo_authed(page):
                return True
            page.fill("input[name=email]", ctx["admin_email"])
            page.fill("input[name=passwd]", ctx["admin_password"])
            page.click("#submit_login")
            try:
                # Login 1.7/8 = POST AJAX lalu redirect via JS: di Firefox networkidle bisa
                # tercapai SEBELUM redirect itu (verified 8.1.6 — sesi sudah login, URL masih
                # AdminLogin) → negatif palsu. Tunggu (berbatas) URL meninggalkan AdminLogin dulu.
                page.wait_for_url(_left_login,
                                  timeout=SETTLE_TIMEOUT_MS)
            except Exception:  # noqa: BLE001 — login gagal / page tiruan: cek struktural di bawah
                pass
            try:
                # BO punya polling XHR — networkidle bisa tak pernah tercapai; batasi,
                # lalu fallback ke "load" (juga dibatasi: timeout-nya bukan kegagalan login).
                page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT_MS)
            except Exception:  # noqa: BLE001
                try:
                    page.wait_for_load_state("load", timeout=SETTLE_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 — halaman lambat: nilai strukturnya saja
                    pass
            if _bo_authed(page):
                return True
        except Exception:  # noqa: BLE001 — attempt gagal (nav/selector) → coba sekali lagi
            pass
    return False


def _left_login(url):
    """URL sudah meninggalkan halaman login BO: tanpa `controller=AdminLogin` (1.7/8) dan path-nya
    tak berakhir `/login` (Symfony 9: AdminLogin dialihkan ke `…/index.php/login`)."""
    u = url or ""
    path = urllib.parse.urlsplit(u).path.rstrip("/")
    return "controller=AdminLogin" not in u and not path.endswith("/login")


def _bo_authed(page):
    """Cek struktural sesi BO: field passwd tak ada DAN URL sudah meninggalkan halaman login."""
    return (page.locator("input[name=passwd]").count() == 0
            and _left_login(getattr(page, "url", "") or ""))


def shop_origins(ctx):
    """(scheme, netloc) FO & BO toko — origin yang error console-nya milik halaman yang diuji."""
    out = set()
    for key in ("fo", "bo"):
        url = urllib.parse.urlsplit(str(ctx.get(key) or ""))
        if url.scheme and url.netloc:
            out.add((url.scheme.lower(), url.netloc.lower()))
    return out


def console_scope(source_url, origins, module=None):
    """Cakupan satu error console menurut URL sumbernya (location.url Playwright).

    'page'        — milik halaman/module yang diuji: dinilai expect_no_console_error.
    'third-party' — script dari origin lain (CDN, widget/halaman pembayaran pihak ketiga).
    'theme'       — aset theme/core di bawah /themes/ origin toko, KECUALI override module
                    (/themes/<theme>/modules/...) yang tetap 'page'.
    'other-module' — aset module LAIN di origin toko (/modules/<lain>/, atau override-nya di
                    /themes/<theme>/modules/<lain>/), hanya bila `module` (module yang diuji)
                    diberikan. Diangkat dari kbshopthelookcarousel 2026-12-16: notifications.js
                    ps_accounts (bawaan image 9.1) melempar TypeError di Firefox pada halaman tanpa
                    aset module yang diuji, dan memblok module itu.
    Tanpa URL sumber (script inline, eval) atau URL tanpa origin (blob:, data:) = 'page':
    yang tak bisa dibuktikan berasal dari luar tak boleh dibuang. Diangkat dari patch lokal
    midtrans 2026-12-16 (checkout memuat script Midtrans/CDN yang mencatat error sendiri).
    """
    raw = str(source_url or "")
    if not raw:
        return "page"
    url = urllib.parse.urlsplit(raw)
    if not url.scheme or not url.netloc:
        return "page"
    if (url.scheme.lower(), url.netloc.lower()) not in origins:
        return "third-party"
    path = url.path or ""
    if module:
        owner = re.match(r"/(?:themes/[^/]+/)?modules/([^/]+)/", path)
        if owner and owner.group(1).lower() != str(module).lower():
            return "other-module"
    if path.startswith("/themes/") and not re.match(r"/themes/[^/]+/modules/", path):
        return "theme"
    return "page"


# Pesan font bawaan Firefox datang tanpa location; URL font-nya hanya ada di teks pesan.
_FONT_ERROR = re.compile(r'^\[JavaScript Error: "downloadable font: .*? source: (https?://[^\s"]+)', re.S)


def console_source(location_url, text):
    """URL sumber satu pesan console: location bila ada, else URL di pesan font Firefox.

    Hanya awalan pesan browser itu yang dibaca — URL di teks lain bukan bukti asal. Diangkat dari
    kbshopthelookcarousel 2026-12-26: font Google di BO 9.1 yang unduhannya batal saat halaman
    berpindah (NS_BINDING_ABORTED) menjatuhkan sel Firefox atas nama module.
    """
    if location_url:
        return location_url
    found = _FONT_ERROR.match(str(text or ""))
    return found.group(1) if found else ""


_STACK_URL = re.compile(r"(https?://[^\s()]+?):\d+:\d+")
_ANY_URL = re.compile(r"https?://[^\s()|]+")


def out_of_scope_label(entry):
    """Label pendek sumber satu error yang tak dinilai: 'module <nama>', 'theme', atau host
    pihak ketiga. `source` = URL console atau baris stack pageerror; URL pertama yang dipakai."""
    scope = entry.get("scope") or "?"
    found = _ANY_URL.search(str(entry.get("source") or ""))
    url = urllib.parse.urlsplit(found.group(0)) if found else None
    if scope == "other-module" and url is not None:
        owner = re.match(r"/(?:themes/[^/]+/)?modules/([^/:]+)", url.path or "")
        if owner:
            return f"module {owner.group(1)}"
    if scope == "third-party" and url is not None and url.netloc:
        return url.netloc
    return scope




def pageerror_scope(err, origins, module=None):
    """Cakupan satu pageerror (exception tak tertangkap) menurut URL di stack-nya.

    Hanya diturunkan dari 'page' bila SEMUA frame ber-URL berada di luar cakupan halaman
    (aset theme/core di /themes/, module lain, atau origin pihak ketiga) — cakupan frame
    teratas dipakai.
    Stack tanpa URL, atau satu saja frame ber-cakupan 'page' (module, override module di
    /themes/<theme>/modules/, script inline), tetap 'page': yang tak terbukti dari luar tak
    boleh dibuang. Diangkat dari kbshopthelookcarousel 2026-12-16: theme.js Hummingbird 9.1.5
    melempar TypeError di Firefox pada halaman tanpa markup/aset module, dan pageerror yang
    selalu 'page' memblok module atas error theme.
    """
    urls = _STACK_URL.findall(str(getattr(err, "stack", None) or ""))
    if not urls:
        return "page"
    scopes = [console_scope(u, origins, module) for u in urls]
    if "page" in scopes:
        return "page"
    return scopes[0]


# Steps that touch neither the page nor its address: they may stand before the first `goto`.
PAGE_FREE_ACTIONS = ("php", "viewport", "console_error_mark", "reset_console_baseline")


def _leave_page(page, steps):
    """Leave the previous scenario's page before this one plants its data.

    All scenarios of an engine share one page. Left open, the old one keeps loading while the next
    scenario replaces its data: its late 404s count as console errors of the next scenario, and an
    open full screen makes `set_viewport_size` fail (carousel, Dec 2026). Cookies stay: a chain of
    `requires` may need the login or the cart. A scenario that does not begin with a `goto` works
    on the page it inherits and keeps it.
    """
    first = next((s.get("action") for s in steps if s.get("action") not in PAGE_FREE_ACTIONS), None)
    if first != "goto" or getattr(page, "url", "") in ("", "about:blank"):
        return
    try:
        page.goto("about:blank")
    except Exception:  # noqa: BLE001 - best effort: the scenario's own goto reports a dead page
        pass


def _drive_page(browser, engine, scenarios, ctx):
    """Setup context/page + listener console + jalankan semua skenario. Return (scenarios, bo_authed).

    Terpisah dari drive_engine agar jalur setelah-launch (new_context/new_page/listener/
    _bo_login) teruji dengan browser-tiruan; kegagalannya diangkat & ditangani drive_engine.
    `ctx['scenario_hook']` (opsional) = callable `(k, skenario) -> context manager` yang
    membungkus run tiap skenario k (0-based): span `scenario_spans` pass pertama, dan di worker
    paralel juga kunci lintas-engine + barrier lockstep. `_bo_login` berjalan di luarnya.
    """
    context = browser.new_context(ignore_https_errors=True)
    page = context.new_page()
    page.set_default_timeout(ctx["nav_timeout"])
    console_sink = []
    origins = shop_origins(ctx)

    def _on_console(m):
        if getattr(m, "type", "") != "error":
            return
        location = getattr(m, "location", None) or {}
        source = console_source(location.get("url") if isinstance(location, dict) else None, m.text)
        console_sink.append({"type": m.type, "text": (m.text or "")[:200],
                             "scope": console_scope(source, origins, ctx.get("mod")),
                             "source": source})

    page.on("console", _on_console)
    # pageerror = exception tak tertangkap di halaman itu sendiri -> selalu 'page'.
    # Cakupannya dari URL di stack (pageerror_scope): hanya stack yang seluruhnya theme/core
    # atau pihak ketiga yang diturunkan; selain itu tetap 'page'.
    page.on("pageerror", lambda e: console_sink.append({
        "type": "pageerror", "text": str(e)[:200], "scope": pageerror_scope(e, origins, ctx.get("mod")),
        "source": " | ".join(str(getattr(e, "stack", None) or "").strip().splitlines()[:3])[:300]}))
    # Body respons MENTAH per URL — satu-satunya masukan sah expect_no_fatal.
    doc_sink = {}
    page.on("response", lambda r: _track_document(doc_sink, r))
    # Alamat tiap permintaan halaman, untuk expect_no_request.
    request_sink = []
    page.on("request", lambda r: request_sink.append(r.url))
    base = dict(ctx)
    base["engine"] = engine
    base["console_sink"] = console_sink
    base["doc"] = doc_sink
    base["request_sink"] = request_sink
    # Hook per skenario (ScenarioSpans / LockstepHook) — objek proses, tak pernah ke spec.json;
    # dicabut dari base supaya tak ikut ke ctx lokal skenario.
    hook = base.pop("scenario_hook", None)
    base["bo_authed"] = _bo_login(page, base) if _needs_bo(scenarios) else False
    # Halaman dipakai bersama semua skenario satu engine: tanpa reset, ukuran dari langkah
    # `viewport` bocor ke skenario berikutnya (tata letak HP 375 px meruntuhkan alert BO).
    default_vp = getattr(page, "viewport_size", None)
    out = []
    for k, sc in enumerate(scenarios):
        _leave_page(page, sc["steps"])
        if isinstance(default_vp, dict) and getattr(page, "viewport_size", None) != default_vp:
            page.set_viewport_size(dict(default_vp))
        start = len(console_sink)
        local = dict(base)
        local["scenario"] = sc["name"]
        local["console_base"] = start
        local["request_base"] = len(request_sink)
        local["_shots"] = []
        with (hook(k, sc) if hook is not None else contextlib.nullcontext()):
            results = []
            if sc.get("given"):
                results = apply_given(local.get("shop_exec"), sc["given"])
            if all(r["ok"] for r in results):
                results += run_steps(page, sc["steps"], local)
        out.append({
            "name": sc["name"], "source": sc["source"], "results": results,
            "console_errors": console_sink[start:], "screenshots": local["_shots"],
        })
    return out, base["bo_authed"]


def drive_engine(engine, scenarios, ctx, headed=False):
    """Jalankan semua skenario di satu engine Playwright. Return hasil per engine.

    Tanpa `headed` browsernya jalan di container (browser_server); `headed=True` menampilkan
    browser HOST untuk inspeksi visual manual — butuh display; opt-in eksplisit, JANGAN di
    headless/CI. Menangkap error console/JS (`console`+`pageerror`) per skenario. Kegagalan
    start (container/binary/display) ATAU browser mati sesudahnya -> launch_error (upstream:
    skipped_browser) — degrade engine ini, JANGAN crash seluruh run multi-versi.
    """
    result = {"browser": engine, "scenarios": [], "launch_error": None, "bo_authed": False}
    if headed:
        _drive_browser(result, engine, scenarios, ctx, lambda bt: bt.launch(headless=False))
        return result
    try:
        with browser_server(engine) as (name, ws):
            # expose_network="*": every request leaves through this process, so the browser sees
            # the network exactly as a host browser would (shop on localhost:<port>, hosts file).
            _drive_browser(result, engine, scenarios, ctx,
                           lambda bt: bt.connect(ws, expose_network="*"))
            trouble = browser_container_trouble(name)
            if trouble:
                result.update(launch_error=trouble, scenarios=[], bo_authed=False)
    except BrowserServerError as e:
        result["launch_error"] = str(e)[:300]
    return result


def _drive_browser(result, engine, scenarios, ctx, open_browser):
    """Buka browser lewat `open_browser(browser_type)`, drive, tutup; mengisi `result`."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        btype = getattr(p, engine, None)
        if btype is None:
            result["launch_error"] = f"engine tak dikenal: {engine}"
            return
        try:
            browser = open_browser(btype)
        except Exception as e:  # noqa: BLE001 — binary absent / gagal luncur / headed tanpa display
            result["launch_error"] = str(e)[:200]
            return
        try:
            result["scenarios"], result["bo_authed"] = _drive_page(browser, engine, scenarios, ctx)
        except Exception as e:  # noqa: BLE001 — gagal SETELAH launch -> degrade engine ini, jangan crash
            result["launch_error"] = f"gagal setelah launch: {str(e)[:180]}"
            result["scenarios"] = []  # jangan percayai hasil parsial dari sesi browser yang rusak
        finally:
            try:
                browser.close()
            except Exception:  # noqa: BLE001 — menutup browser mati bisa raise; abaikan
                pass


# Timestamp sel: UTC ISO-8601 bermikrodetik (`+00:00`) — writer tunggal milik ps-flashlight-run
# (dibagi dgn ps-run-layer). Nama level-modul dipertahankan utk pemanggil & test.
utc_now = fl.utc_now


def _new_cell():
    """Sel satu engine sebelum engine-nya jalan. Field yang belum diproduksi engine = None.

    Dipancarkan untuk tiap engine yang lolos probe di SETIAP jalur return (boot/install gagal
    termasuk, dengan started_at/finished_at None — ps-run-layer mengisinya). `scenario_spans`
    diisi pass pertama engine; `parallel_only` = [] di mode paralel (sel ber-hasil worker),
    else tetap None. Sel ini tak punya kunci `errors` (hanya sel parallel-unconfirmed /
    sequential-reset yang mendapatkannya).
    """
    return {"started_at": None, "finished_at": None, "scenario_set": "full",
            "scenarios_run": None, "findings": None, "inconclusive": None,
            "authored_assertions": None, "bo_authed": None, "launch_error": None,
            "browser_notes": [], "console_errors": None, "screenshots": None,
            "phase_durations": {}, "scenario_spans": None, "scenario_counts": None,
            "parallel_only": None}


def _not_run_cell(reason):
    """Sel engine yang TAK PERNAH dimulai karena fail-fast antar-engine (--sequential-browsers).

    Semua kunci _new_cell null (scenario_set/browser_notes/phase_durations termasuk) +
    `state: not-run`, `conclusive: false`, `reason`. ps-run-layer mempertahankan state ini
    (tanpa derive_state) dan mengisi sisanya seperti sel yang tak pernah di-drive.
    """
    cell = dict.fromkeys(_new_cell())
    cell.update(state="not-run", conclusive=False, reason=reason)
    return cell


def _fill_cell(cell, eng, full_ver, scenarios):
    """Isi sel dari hasil drive SATU engine — helper yang sama dgn rollup versi, satu engine."""
    findings, inconclusive = assemble_findings(full_ver, [eng])
    scs = eng.get("scenarios", [])
    cell.update({
        # Engine yang gagal luncur tak men-drive apa pun — jangan klaim cakupan skenario.
        "scenarios_run": [] if eng.get("launch_error") else [sc["name"] for sc in scenarios],
        "findings": findings, "inconclusive": inconclusive,
        "authored_assertions": count_authored_assertions([eng]),
        "scenario_counts": scenario_counts(eng),
        "bo_authed": bool(eng.get("bo_authed")),
        "launch_error": eng.get("launch_error"),
        "console_errors": sum(len(sc.get("console_errors", [])) for sc in scs),
        "screenshots": [s for sc in scs for s in sc.get("screenshots", [])],
    })


# ---------------------------------------------------------------------------
# Lockstep lintas-engine (CAP-7): kunci BO + barrier step. Helper ber-path EKSPLISIT, tanpa
# fase/sink/log — yang membungkusnya dgn fase tunggu adalah LockstepHook di worker.
# ---------------------------------------------------------------------------
def lockstep_paths(full_ver, job_id=None):
    """Path kunci & penanda lockstep satu versi di fl.LOCK_DIR: {lock, holders, step}.

    `<job>-<ver>.bo.lock` (flock lintas-engine), `<job>-<ver>.bo.holders/<engine>` (siapa
    memegangnya, utk detail `lock-wait`), `<job>-<ver>.step/<engine>.<k>` (barrier).
    """
    job = job_id or fl._JOB.get("id") or f"run-{fl.RUN_ID}"
    base = f"{job}-{re.sub(r'[^A-Za-z0-9_.-]', '_', full_ver)}"
    d = Path(fl.LOCK_DIR)
    return {"lock": d / f"{base}.bo.lock", "holders": d / f"{base}.bo.holders",
            "step": d / f"{base}.step"}


def bo_lock_try(lock_path, exclusive):
    """Satu percobaan flock NON-blocking pada `lock_path` (LOCK_EX bila `exclusive`, else
    LOCK_SH). Return fd (kunci dipegang; lepas = os.close) atau None (dipegang engine lain)."""
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


def bo_lock_wait(lock_path, exclusive, poll_hook=None):
    """Poll bo_lock_try tiap LOCKSTEP_POLL sampai dapat. Tanpa batas waktu sendiri: lamanya =
    skenario engine lain yang memegangnya (dibatasi timeout langkahnya). `poll_hook()`
    dipanggil di tiap poll yang masih menunggu (boleh raise utk keluar). Return fd."""
    while True:
        fd = bo_lock_try(lock_path, exclusive)
        if fd is not None:
            return fd
        if poll_hook is not None:
            poll_hook()
        time.sleep(LOCKSTEP_POLL)


def lock_holders(holders_dir):
    """Engine yang penanda pemegangnya ada di `holders_dir` (urut nama); error baca = []."""
    try:
        return sorted(p.name for p in Path(holders_dir).iterdir())
    except OSError:
        return []


def holder_mark(holders_dir, engine):
    """Penanda pemegang `<holders_dir>/<engine>` — best-effort, error diabaikan."""
    try:
        (Path(holders_dir) / engine).touch()
    except OSError:
        pass


def holder_unmark(holders_dir, engine):
    """Hapus penanda pemegang — best-effort, error diabaikan."""
    try:
        (Path(holders_dir) / engine).unlink(missing_ok=True)
    except OSError:
        pass


class LockstepBroken(BaseException):
    """Penanda step tak bisa ditulis (mis. /tmp penuh): worker keluar 1 tanpa hasil (sel `crash`).
    BaseException supaya tak ditelan `except Exception` drive_engine (yang akan menjadikannya
    launch_error palsu). Tanpa ini engine lain menunggu penanda itu di barrier selamanya — dan
    worker ini sendiri lalu menunggu mereka di barrier berikutnya (deadlock tanpa tenggat)."""


def step_mark(step_dir, engine, k):
    """Penanda `<step_dir>/<engine>.<k>`: engine ini selesai step k (apa pun hasilnya).
    Return True bila tertulis. Gagal tulis = False; LockstepHook lalu melempar LockstepBroken."""
    try:
        (Path(step_dir) / f"{engine}.{k}").touch()
        return True
    except OSError:
        return False


def step_done(step_dir, engine):
    """Penanda `<engine>.done` (dibuat proses versi saat worker-nya keluar / gagal ditelurkan)
    = setiap step engine itu selesai, jadi barrier tak pernah menunggu worker yang sudah tiada.
    Return True bila tertulis; False = barrier engine lain tak bisa dilepas (pemanggil memanen)."""
    try:
        (Path(step_dir) / f"{engine}.done").touch()
        return True
    except OSError:
        return False


def barrier_pending(step_dir, engines, engine, k):
    """Engine LAIN yang belum selesai step k (tanpa `<e>.<k>` maupun `<e>.done`)."""
    d = Path(step_dir)
    return [e for e in engines if e != engine
            and not (d / f"{e}.{k}").exists() and not (d / f"{e}.done").exists()]


def barrier_wait(step_dir, engines, engine, k, poll_hook=None):
    """Poll tiap LOCKSTEP_POLL sampai tiap engine lain selesai step k — tanpa batas waktu
    sendiri. `poll_hook(pending)` dipanggil di tiap poll yang masih menunggu (boleh raise)."""
    while True:
        pending = barrier_pending(step_dir, engines, engine, k)
        if not pending:
            return
        if poll_hook is not None:
            poll_hook(pending)
        time.sleep(LOCKSTEP_POLL)


class ScenarioSpans:
    """Hook skenario pass PERTAMA dalam proses (satu engine / fallback sekuensial): catat
    `scenario_spans` saja, distempel tepat di sekitar run skenario.

    `spans` = {nama skenario: [start_ns, end_ns]} dari time.monotonic_ns() — jam seluruh host,
    sebanding lintas proses. Pass konfirmasi tak memakai hook (tak mencatat span).
    """

    def __init__(self):
        self.spans = {}

    @contextlib.contextmanager
    def __call__(self, k, sc):
        start = time.monotonic_ns()
        yield
        self.spans[sc["name"]] = [start, time.monotonic_ns()]


class ParentGone(BaseException):
    """Proses versi pemilik worker sudah tiada (os.getppid() berubah): worker keluar 1 tanpa hasil."""


class LockstepHook(ScenarioSpans):
    """Hook skenario worker paralel (cell-contract.md > Parallel browsers > lock, Lockstep).

    Per skenario k: tunggu tiap engine lain selesai step k-1 (`barrier-wait:<engine>`), ambil
    kunci BO (LOCK_EX bila skenario punya `goto` BO, else LOCK_SH; fase `lock-wait:<engine>`
    hanya bila percobaan non-blocking gagal), buat penanda pemegang, start_ns, run, end_ns,
    hapus penanda, tutup fd, lalu tulis penanda step k (gagal tulis = LockstepBroken). Lepas
    kunci di `finally`. Skenario yang
    melempar tak menulis penanda step (drive batal; `<engine>.done` melepas barrier engine
    lain). Sesudah penanda step terakhir tak ada tunggu. Di tiap poll tunggu: proses versi
    hilang → ParentGone.
    """

    def __init__(self, engine, engines, lock, holders_dir, step_dir, parent_pid=None):
        super().__init__()
        self.engine, self.engines = engine, list(engines)
        self.lock, self.holders_dir, self.step_dir = lock, holders_dir, step_dir
        self.parent_pid = parent_pid

    def _check_parent(self, *_):
        if self.parent_pid is not None and os.getppid() != self.parent_pid:
            holder_unmark(self.holders_dir, self.engine)
            raise ParentGone()

    def _barrier(self, k):
        pending = barrier_pending(self.step_dir, self.engines, self.engine, k)
        if not pending:
            return
        with fl.phase(f"barrier-wait:{self.engine}", None,
                      f"step {k} belum selesai: {', '.join(pending)}") as ph:
            def poll(waiting):
                self._check_parent()
                ph.detail = f"step {k} belum selesai: {', '.join(waiting)}"
            barrier_wait(self.step_dir, self.engines, self.engine, k, poll_hook=poll)

    def _acquire(self, exclusive):
        fd = bo_lock_try(self.lock, exclusive)
        if fd is not None:
            return fd
        mode = "LOCK_EX" if exclusive else "LOCK_SH"

        def detail():
            return f"{mode}; dipegang: {', '.join(lock_holders(self.holders_dir)) or '?'}"
        with fl.phase(f"lock-wait:{self.engine}", None, detail()) as ph:
            def poll():
                self._check_parent()
                ph.detail = detail()
            return bo_lock_wait(self.lock, exclusive, poll_hook=poll)

    @contextlib.contextmanager
    def __call__(self, k, sc):
        if k > 0:
            self._barrier(k - 1)
        fd = self._acquire(_needs_bo([sc]))
        try:
            holder_mark(self.holders_dir, self.engine)
            start = time.monotonic_ns()
            yield
            self.spans[sc["name"]] = [start, time.monotonic_ns()]
        finally:
            holder_unmark(self.holders_dir, self.engine)
            os.close(fd)
        if not step_mark(self.step_dir, self.engine, k):
            raise LockstepBroken(f"penanda step {k} engine {self.engine} gagal ditulis di "
                                 f"{self.step_dir}")


def _write_json_atomic(path, data):
    """Tulis JSON atomik: temp di folder yang sama lalu os.replace (pembaca tak melihat setengah)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _worker_on_sigterm(signum, frame):
    """Handler SIGTERM worker: abaikan SIGTERM berikutnya, lalu hentikan (JobStopped)."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise fl.JobStopped()


def worker_main(spec_path):
    """Worker engine `ps-e2e-run.py --engine-worker <spec.json>`: drive SATU engine lockstep.

    Dipanggil __main__ SEBELUM run_main_with_progress, jadi worker tak pernah menulis DONE.
    Urutan: fl.RUN_ID = run_id; progress_attach (log versi, tanpa truncate); job_register (Job
    ID yang sama → --stop-job menjangkaunya); timing_activate; ctx sendiri dgn screenshot_dir
    dari spec (null = tanpa screenshot); fase `browser:<engine>` membungkus drive_engine dgn
    LockstepHook, started_at/finished_at distempel tepat di dalamnya. Hasil ditulis atomik ke
    spec['result'] = {engine, started_at, finished_at, result, scenario_spans, timings}
    (timings = events sink, dicatat ulang proses versi). JobStopped: SIGTERM berikutnya
    diabaikan, tanpa hasil, exit 143. Proses versi hilang (ParentGone): tanpa hasil, exit 1.
    """
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    engine = spec["engine"]
    fl.RUN_ID = spec["run_id"]
    fl.CONTAINER_LIMITS["browser"].update(spec.get("browser_limits") or {})
    fl.progress_attach(spec.get("progress_file"), spec["version"], spec.get("slow_after"))
    ctx = dict(spec["ctx"])
    if spec.get("job_id"):
        fl.job_register(spec["job_id"], module=ctx["mod"], layer="e2e", versions=spec["version"])
    # Sesudah job_register (yang memasang fl._on_sigterm): SIGTERM pertama langsung memasang
    # SIG_IGN sebelum JobStopped dilempar — SIGTERM kedua (--stop-job + reap proses versi)
    # tak boleh memotong browser.close()/finally LockstepHook/END fase yang sedang berjalan.
    signal.signal(signal.SIGTERM, _worker_on_sigterm)
    try:
        sink = fl.timing_activate()
        ctx["screenshot_dir"] = spec.get("screenshot_dir")
        hook = LockstepHook(engine, spec["engines"], spec["lock"], spec["holders_dir"],
                            spec["step_dir"], spec.get("parent_pid"))
        ctx["scenario_hook"] = hook
        scenarios = spec["scenarios"]
        with fl.phase(f"browser:{engine}", None, f"{len(scenarios)} skenario (worker paralel)",
                      slow_after=browser_slow_after(len(scenarios))):
            started = utc_now()
            eng = drive_engine(engine, scenarios, ctx, headed=bool(spec.get("headed")))
            finished = utc_now()
        _write_json_atomic(spec["result"], {
            "engine": engine, "started_at": started, "finished_at": finished, "result": eng,
            "scenario_spans": hook.spans, "timings": [list(ev) for ev in sink.events]})
    except fl.JobStopped:
        return 143
    except ParentGone:
        holder_unmark(spec["holders_dir"], engine)
        return 1
    except LockstepBroken as e:
        print(f"worker {engine}: {e} — keluar tanpa hasil (barrier engine lain dilepas lewat "
              "<engine>.done)", file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------------------
# Proses versi, mode paralel: telurkan & panen worker
# ---------------------------------------------------------------------------
def _mkdir_best_effort(path):
    """Buat folder (parents) best-effort. Return path str, atau None bila gagal (screenshot
    dilewati, run tak gagal) — perlakuan yang sama dgn folder screenshot versi."""
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        return str(path)
    except OSError:
        return None


def read_worker_result(path, engine):
    """Hasil worker bila TERBACA: objek JSON dgn semua kunci kontrak dan `engine` = engine
    worker itu (`result` dict, `timings` list). Selain itu None → sel `crash`."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    keys = ("engine", "started_at", "finished_at", "result", "scenario_spans", "timings")
    if not isinstance(data, dict) or any(k not in data for k in keys) or data["engine"] != engine:
        return None
    if not isinstance(data["result"], dict) or not isinstance(data["timings"], list):
        return None
    return data


def _absorb_timings(timings):
    """Catat ulang durasi fase worker ke sink proses versi — akhiran #n berlanjut di sana dan
    tiap fase lockstep mendahului fase pass sekuensial. Entri cacat dilewati."""
    sink = fl.timing_current()
    if sink is None:
        return
    for ev in timings:
        if isinstance(ev, (list, tuple)) and len(ev) == 3 and isinstance(ev[0], str):
            try:
                sink.record(ev[0], float(ev[1]), ev[2])
            except (TypeError, ValueError):
                continue


def reap_workers(procs, grace=None):
    """SATU-SATUNYA cara mengakhiri worker yang masih hidup (finally proses versi, jalur stop
    termasuk): SIGTERM, tunggu total <= WORKER_REAP_GRACE detik, SIGKILL sisanya, lalu tunggu."""
    grace = WORKER_REAP_GRACE if grace is None else grace
    live = [p for p in procs if p.poll() is None]
    for p in live:
        with contextlib.suppress(OSError):
            p.send_signal(signal.SIGTERM)
    deadline = time.monotonic() + grace
    for p in live:
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(timeout=max(0.0, deadline - time.monotonic()))
    for p in live:
        if p.poll() is None:
            with contextlib.suppress(OSError):
                p.kill()
            p.wait()


def _cleanup_lockstep(paths, workdir):
    """Hapus file kunci, folder pemegang & step, dan folder kerja — sesudah SEMUA worker keluar."""
    with contextlib.suppress(OSError):
        Path(paths["lock"]).unlink(missing_ok=True)
    for d in (paths["holders"], paths["step"], workdir):
        if d:
            shutil.rmtree(d, ignore_errors=True)


def run_parallel_workers(full_ver, engines, scenarios, ctx, *, ver_shot_dir=None, headed=False):
    """Pass lockstep paralel: satu worker WORKER_CMD per engine terhadap container yang sama.

    Return {engine: {"result": hasil terbaca | None, "rc": exit code | None, "spawn_error":
    str | None}}. Proses versi sendiri tak men-drive browser dan tak membuka fase `browser:`.
    Sebelum menelurkan: folder kerja privat (mkdtemp, 0700) berisi `<engine>.spec.json` &
    `<engine>.result.json`, folder pemegang & step (dikosongkan: sisa run lama tak boleh
    melepas barrier), dan `<shots>/<ver>/<engine>` (best-effort). Worker berjalan dgn stdout
    DEVNULL dan stderr diwarisi. Dipanen urut selesai (semua di-poll): tiap yang keluar dapat
    `<engine>.done`, penanda pemegangnya dihapus, hasilnya dibaca, durasi fasenya dicatat ulang
    ke sink versi. Worker yang gagal ditelurkan langsung `.done`, yang lain jalan terus.
    Setup (folder kerja/kunci/step) gagal OSError: tak ada worker, tiap engine `spawn_error`.
    `.done` gagal ditulis selagi worker lain hidup: worker tersisa dipanen (tanpa hasil) supaya
    barrier tak menunggu selamanya. `finally` (jalur stop termasuk): reap_workers lalu
    _cleanup_lockstep.
    """
    paths = lockstep_paths(full_ver)
    workdir, procs = None, {}
    out = {e: {"result": None, "rc": None, "spawn_error": None} for e in engines}
    try:
        try:
            workdir = Path(tempfile.mkdtemp(prefix="psm-e2e-workers-"))
            Path(fl.LOCK_DIR).mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                os.chmod(fl.LOCK_DIR, 0o1777)  # /tmp dibagi lintas user (seperti slots.lock)
            for d in (paths["holders"], paths["step"]):
                shutil.rmtree(d, ignore_errors=True)
                d.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            # Folder kerja / kunci / step tak bisa dibuat (mis. /tmp penuh): tak ada worker yang
            # ditelurkan — tiap engine = gagal ditelurkan (sel `crash`), bukan versi yang crash.
            why = f"setup lockstep gagal: {str(err)[:160]}"
            for e in engines:
                out[e]["spawn_error"] = why
            return out
        shots = {e: (_mkdir_best_effort(Path(ver_shot_dir) / e) if ver_shot_dir else None)
                 for e in engines}
        base = {"version": full_ver, "engines": list(engines), "scenarios": scenarios,
                "ctx": ctx, "job_id": fl._JOB.get("id"), "run_id": fl.RUN_ID,
                "parent_pid": os.getpid(),
                "progress_file": str(fl._PROGRESS["path"]) if fl._PROGRESS.get("path") else None,
                "slow_after": fl._PROGRESS.get("slow_after"), "lock": str(paths["lock"]),
                "holders_dir": str(paths["holders"]), "step_dir": str(paths["step"]),
                "headed": bool(headed), "browser_limits": fl.CONTAINER_LIMITS["browser"]}
        unreleased = []   # engine yang `.done`-nya gagal ditulis
        for e in engines:
            spec_path = workdir / f"{e}.spec.json"
            spec = dict(base, engine=e, screenshot_dir=shots[e],
                        result=str(workdir / f"{e}.result.json"))
            try:
                spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
                procs[e] = subprocess.Popen([*WORKER_CMD, str(spec_path)],
                                            stdout=subprocess.DEVNULL)
            except (OSError, ValueError, TypeError) as err:
                out[e]["spawn_error"] = f"worker gagal ditelurkan: {str(err)[:180]}"
                if not step_done(paths["step"], e):
                    unreleased.append(e)
        live = dict(procs)
        while live:
            if unreleased:
                # `<e>.done` tak tertulis: barrier engine lain bisa menunggu e selamanya. Worker
                # yang tersisa dipanen sekarang (keluar tanpa hasil = sel `crash`, tak konklusif).
                print(f"lockstep {full_ver}: penanda .done {', '.join(unreleased)} gagal ditulis "
                      f"— worker {', '.join(live)} dihentikan", file=sys.stderr)
                reap_workers(list(live.values()))
            for e, proc in list(live.items()):
                rc = proc.poll()
                if rc is None:
                    continue
                del live[e]
                if not step_done(paths["step"], e) and live:
                    unreleased.append(e)
                holder_unmark(paths["holders"], e)
                out[e]["rc"] = rc
                res = read_worker_result(workdir / f"{e}.result.json", e)
                out[e]["result"] = res
                if res is not None:
                    _absorb_timings(res["timings"])
            if live:
                time.sleep(LOCKSTEP_POLL)
    finally:
        reap_workers(list(procs.values()))
        _cleanup_lockstep(paths, workdir)
    return out


# ---------------------------------------------------------------------------
# Snapshot & reset ke snapshot (shell di container PS) — rutin reset BERSAMA dipakai pass
# konfirmasi paralel dan fallback sekuensial serta jalur warm CAP-5 (`baseline` keeper, reset iterasi)
# ---------------------------------------------------------------------------
# Kepala tiap skrip: `sh` bisa dash — tanpa pipe yang statusnya penting, tanpa process
# substitution; LC_ALL=C supaya `sort` dan `comm` sepakat soal urutan.
_SH_HEAD = r'''set -e
: "${MOD_NAME:?}"
export LC_ALL=C
'''
SNAPSHOT_SQL = "/tmp/psm-e2e-snapshot.sql"      # di luar docroot; terpisah dari baseline Lapis 5
SNAPSHOT_FILES = "/tmp/psm-e2e-snapshot.files"
SNAPSHOT_MODULE = "/tmp/psm-e2e-snapshot-module.tar"  # modules/<mod> saat snapshot-db (CAP-7)
CURRENT_FILES = "/tmp/psm-e2e-current.files"
NEW_FILES = "/tmp/psm-e2e-new.files"
# Daftar docroot (file & folder; nama ber-newline tak didukung), dijalankan DI docroot.
_LIST_DOCROOT_SH = r'''find . \( -path ./var/cache -o -path "./modules/$MOD_NAME" \) -prune -o -print > /tmp/psm-e2e-list.tmp
sort /tmp/psm-e2e-list.tmp > @OUT@
'''
_DB_CREDS = "-h $DBH -P $DBPORT -u $DBU -p$DBPW"


def _list_docroot_sh(out):
    return _LIST_DOCROOT_SH.replace("@OUT@", out)


def snapshot_db_sh(prelude, archive_module=False):
    """`snapshot-db`: dump DB (--databases: dump-nya membuat ulang DB) + daftar docroot.

    `archive_module` True (snapshot-db CAP-7, sesudah install): `modules/<mod>` diarsip ke
    SNAPSHOT_MODULE — reset-files memulihkannya apa adanya, termasuk file yang ditulis install()
    di folder module sendiri. Folder module absen = gagal (install sukses mustahil tanpanya).
    False (`baseline` keeper CAP-5, SEBELUM install): tanpa arsip — iterasi meng-install ulang."""
    archive = ""
    if archive_module:
        archive = (f'rm -f {SNAPSHOT_MODULE}\n[ -d "modules/$MOD_NAME" ]\n'
                   f'tar -C modules -cf {SNAPSHOT_MODULE} "$MOD_NAME"\n')
    return (_SH_HEAD + prelude + f"cd {PS_DOCROOT}\n"
            + f"$MYSQLDUMP_BIN {_DB_CREDS} --single-transaction --routines --databases $DBN"
              f" > {SNAPSHOT_SQL}\n"
            + _list_docroot_sh(SNAPSHOT_FILES) + archive + "echo PSM_SNAPSHOT_DB_OK\n")


def reset_db_sh(prelude):
    """`reset-db`: DROP DATABASE lalu muat dump (yang membuat ulang DB). Dump harus ada dulu."""
    return (_SH_HEAD + prelude + f"[ -s {SNAPSHOT_SQL} ]\n"
            + f'$MYSQL_BIN {_DB_CREDS} -e "DROP DATABASE \\`$DBN\\`"\n'
            + f"$MYSQL_BIN {_DB_CREDS} < {SNAPSHOT_SQL}\n" + "echo PSM_RESET_DB_OK\n")


# `reset-files`: buang modules/<mod>, hapus apa pun yang lahir sesudah snapshot, kosongkan
# var/cache (foldernya tetap), lalu pulihkan modules/<mod> dari arsip snapshot-db TANPA install —
# DB yang dipulihkan sudah memuat state ter-install, dan arsip memuat file yang install() tulis
# di folder module (salinan segar dari sumber akan kehilangannya). File docroot yang ADA saat
# snapshot lalu diubah tak dipulihkan.
_RESTORE_MODULE_SH = (f"[ -s {SNAPSHOT_MODULE} ]\n"
                      f"tar -C modules -xf {SNAPSHOT_MODULE}\n")


def reset_files_sh(restore_module=True):
    """Skrip `reset-files`. `restore_module` False (iterasi warm, CAP-5): tanpa pemulihan module
    di akhir — `install` sesudahnya yang menyalin (baseline keeper tak mengarsip module).
    Arsip absen/kosong saat `restore_module` = gagal. Sentinel sama."""
    return (_SH_HEAD + f"cd {PS_DOCROOT}\n" + 'rm -rf "modules/$MOD_NAME"\n'
            + _list_docroot_sh(CURRENT_FILES)
            + f"comm -13 {SNAPSHOT_FILES} {CURRENT_FILES} > {NEW_FILES}\n"
            + f'while IFS= read -r p; do rm -rf -- "$p"; done < {NEW_FILES}\n'
            + "if [ -d var/cache ]; then find var/cache -mindepth 1 -maxdepth 1"
              " -exec rm -rf -- {} +; fi\n"
            + (_RESTORE_MODULE_SH if restore_module else "")
            + "echo PSM_RESET_FILES_OK\n")


RESET_FILES_SH = reset_files_sh()  # konstanta CAP-7 (pass sekuensial / fallback), byte-identik

# `reset-opcache`: USR2 ke master php-fpm — SATU proses ber-comm php-fpm* yang induknya (PPid
# dari /proc/<pid>/status; 0 / tak terbaca = bukan php-fpm) bukan php-fpm. Kandidat yang
# comm/status-nya lenyap dilewati. php-fpm jalan tapi master tak tunggal = gagal; tanpa
# php-fpm: `apachectl -k graceful`; selain itu gagal. USR2 asinkron: sesudahnya skrip menunggu
# (<= 10 dtk) sampai tiap worker lama lenyap dan tepat satu master php-fpm hidup — tanpa itu
# worker lama (opcache basi) bisa melayani langkah pertama, atau 502 saat reload terbaca temuan
# module. PID master BOLEH berganti: flashlight menjalankan `php-fpm -D`, jadi re-exec USR2
# mem-fork daemon baru dan master lama keluar (terbukti live di 1.7.8/8.1).
RESET_OPCACHE_SH = _SH_HEAD + r'''any=0; n=0; master=""
scan_master() {
  any=0; n=0; master=""
  for d in /proc/[0-9]*; do
    p=${d#/proc/}
    c=$(cat "/proc/$p/comm" 2>/dev/null) || continue
    case "$c" in php-fpm*) ;; *) continue ;; esac
    any=1
    pp=$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$p/status" 2>/dev/null) || continue
    [ -n "$pp" ] || continue
    pc=""
    if [ "$pp" != "0" ]; then pc=$(cat "/proc/$pp/comm" 2>/dev/null) || pc=""; fi
    case "$pc" in php-fpm*) continue ;; esac
    master=$p; n=$((n + 1))
  done
}
scan_master
if [ "$any" = "1" ]; then
  if [ "$n" != "1" ]; then echo "master php-fpm tak tunggal ($n)" >&2; exit 1; fi
  old_master=$master
  old=""
  for d in /proc/[0-9]*; do
    p=${d#/proc/}
    pp=$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$p/status" 2>/dev/null) || continue
    if [ "$pp" = "$old_master" ]; then old="$old $p"; fi
  done
  kill -USR2 "$old_master"
  i=0
  while :; do
    left=""
    for p in $old; do
      c=$(cat "/proc/$p/comm" 2>/dev/null) || continue
      case "$c" in php-fpm*) left="$left $p" ;; esac
    done
    scan_master
    if [ -z "$left" ] && [ "$n" = "1" ]; then break; fi
    i=$((i + 1))
    if [ "$i" -gt 20 ]; then
      echo "reload php-fpm tak selesai dalam 10 dtk (worker lama:${left:- -}; master $old_master -> ${master:--} n=$n)" >&2
      exit 1
    fi
    sleep 0.5
  done
elif command -v apachectl >/dev/null 2>&1; then
  apachectl -k graceful
else
  echo "tak ada php-fpm maupun apachectl" >&2; exit 1
fi
echo PSM_RESET_OPCACHE_OK
'''

# ps-scenario-run.py (Lapis 5) memiliki DB_PRELUDE dan aturan bentuk `given`; dimuat MALAS by-path
# seperti _plan_layers (fl milik ps-e2e-run tetap yang menjalankan _exec/phase).
_SCENARIO_RUN = {}


def _scenario_run():
    if "module" not in _SCENARIO_RUN:
        path = Path(__file__).resolve().parent / "ps-scenario-run.py"
        spec = importlib.util.spec_from_file_location("ps_scenario_run", path)
        if not (spec and spec.loader):
            raise ImportError(f"tak bisa memuat sibling {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SCENARIO_RUN["module"] = module
    return _SCENARIO_RUN["module"]


def _db_prelude():
    return _scenario_run().DB_PRELUDE


def _step_error(sub_phase, reason):
    """Entri errors `<sub-phase>: <alasan>` — alasan dipadatkan, maks 200 karakter."""
    return f"{sub_phase}: {' '.join(str(reason).split())[:200]}"


DEPRECATED_LINE = re.compile(r"^\s*(?:PHP\s+)?Deprecated:")
PHP_FAIL_DETAIL_LIMIT = 400


def php_fail_detail(out, limit=PHP_FAIL_DETAIL_LIMIT):
    """Detail langkah `php` yang gagal: baris `Deprecated:` dibuang (dihitung), sisanya dari
    EKOR — fatal/exception PHP ada di akhir. paymentconfirmation 2026-12-15: 160 karakter pertama
    hanya berisi Deprecated psshipping/Raven, sebab sebenarnya baru terlihat di sandbox buatan
    agen (~10 menit). Pola sama dgn ps-scenario-run._step_detail."""
    lines = str(out or "").splitlines()
    keep = [ln for ln in lines if not DEPRECATED_LINE.match(ln)]
    dropped = len(lines) - len(keep)
    body = "\n".join(keep).strip()
    note = f"[{dropped} baris Deprecated dibuang] " if dropped else ""
    room = max(0, limit - len(note))
    return note + (("…" + body[-(room - 1):]) if len(body) > room else body)


def _exec_in_shop(exec_spec, code, timeout):
    """Jalankan potongan PHP (tanpa `<?php`) di container PS — infrastruktur langkah `php`.

    Return (ok, output). Badan PHP naik lewat env (`-e PSM_PHP_CODE=...`) lalu dipanggil
    `php -r "$PSM_PHP_CODE"`: ekspansi parameter shell TIDAK rekursif, jadi `$` di badan PHP
    aman tanpa quoting, dan `php -r` tak meninggalkan file sementara di container.
    `exec_spec` = descriptor dari `_shop_exec_spec`; hanya kunci yang benar-benar dibaca
    `fl._exec` yang terisi.
    """
    try:
        cp = fl._exec(exec_spec, {"PSM_PHP_CODE": code}, 'php -r "$PSM_PHP_CODE"', timeout)
    except subprocess.TimeoutExpired:
        return False, f"timeout {timeout}s menjalankan php di container"
    # Ekor lebar: pemanggil (php_fail_detail) membuang Deprecated dulu baru memotong — dipotong
    # 400 di sini, ekor itu bisa berisi Deprecated saja.
    return cp.returncode == 0, ((cp.stdout or "") + (cp.stderr or "")).strip()[-20000:]


# Satu entri SQL `given`: `{prefix}` diganti prefix tabel instalasi ($DBX dari DB_PRELUDE) di
# DALAM container, lalu disuapkan ke klien mysql lewat stdin. SQL naik lewat env (`-e PSM_SQL`),
# jadi kutip di pernyataannya tak pernah melewati quoting shell. Prefix kosong padahal spec
# memakai `{prefix}` = kondisi tak bisa dibentuk — dikatakan di sini, bukan lewat error SQL.
GIVEN_SQL_SH = r'''
case "$PSM_SQL" in *'{prefix}'*)
  if [ -z "$DBX" ]; then echo "prefix tabel DB tak terbaca dari container" >&2; exit 3; fi;;
esac
printf '%s\n' "$PSM_SQL" | sed "s/{prefix}/$DBX/g" | $MYSQL 2>&1
'''


def apply_given(exec_spec, given, timeout=None):
    """Tanam kondisi `given` satu skenario di container PS. Return list hasil (_res).

    Bentuk identik Lapis 5 (`given_problem`): string = SQL, {"sh": ...} = perintah shell,
    keduanya lewat `fl._exec` dengan descriptor `exec_spec` yang sama dengan langkah `php`
    (JSON-safe, jadi worker paralel menanam di container yang sama). Dijalankan per run
    skenario, SEBELUM langkah browser-nya — sesudah reset DB antar-engine, jadi tiap engine
    menilai kondisi yang sama.

    Entri PERTAMA yang gagal menghentikan sisanya dan menghasilkan SATU hasil gagal TAK
    KONKLUSIF: kondisi rusaknya tak terbentuk, jadi memvonis module di atasnya akan
    melaporkan keadaan yang bukan yang dimaksud — itu kegagalan alat penanam, bukan temuan.
    Berbeda dgn langkah `php` (gagal = konklusif): `given` adalah kondisi awal skenario,
    bukan langkah yang diuji. Tanpa eksekutor (mode manual) juga tak konklusif. Sukses =
    satu hasil ok yang mencatat jumlah langkah, sebagai jejak bahwa kondisinya ditanam.
    """
    if not exec_spec:
        return [_res("given", False, False,
                     "mesin tanpa eksekutor container — `given` tak ditanam, langkah browser "
                     "tak dijalankan", "container")]
    limit = int(timeout or exec_spec.get("timeout", 120))
    for i, entry in enumerate(given):
        if isinstance(entry, dict):
            label, env, script = f"sh: {entry['sh'][:60]}", {}, entry["sh"]
        else:
            label, env = f"sql: {entry[:60]}", {"PSM_SQL": entry}
            script = _db_prelude() + "\n" + GIVEN_SQL_SH
        try:
            cp = fl._exec(exec_spec, env, script, limit)
            ok = cp.returncode == 0
            detail = " ".join(((cp.stdout or "") + " " + (cp.stderr or "")).split())[-200:]
        except subprocess.TimeoutExpired:
            ok, detail = False, f"timeout {limit}s"
        if not ok:
            return [_res("given", False, False,
                         f"kondisi tak terbentuk — langkah {i} ({label}) gagal"
                         + (f": {detail}" if detail else ""), "container")]
    return [_res("given", True, True, f"kondisi ditanam ({len(given)} langkah)", "container")]


def _shop_exec_spec(session, timeout):
    """Descriptor eksekusi container yang BISA menyeberang ke worker paralel (serial JSON-safe).

    ctx diserialisasi ke `<engine>.spec.json` (pass lockstep), jadi ia tak boleh membawa
    closure maupun objek session hidup: yang dibawa cuma kunci yang dibaca `fl._exec`, lalu
    tiap worker mengeksekusi di container yang sama dari situ. `session` None (tanpa handle
    container) -> None, dan langkah `php` menandai dirinya tak menilai alih-alih pura-pura
    sukses.
    """
    if not session:
        return None
    return {"mode": session.get("mode") or "docker",
            "ps_container": session.get("ps_container"),
            "compose_file": session.get("compose_file"),
            "project": session.get("project"),
            "timeout": int(timeout)}


def container_step(session, name, script_fn, timeout, mod_name, sentinel=None):
    """Satu sub-fase snapshot/reset = SATU fl._exec di fase `name` (timeout `--timeout`, env
    MOD_NAME). Return None bila sukses, else entri errors. Gagal = timeout, exception (memuat
    DB_PRELUDE termasuk, SystemExit juga), exit non-nol, atau sentinel absen; `ph.status` =
    `timeout` saat timeout, else `gagal` (END & boot_phases menunjukkannya). `sentinel` default
    diturunkan dari nama fase (`PSM_<SUB_PHASE>_OK`); `baseline` keeper (CAP-5) memakai skrip
    `snapshot-db` apa adanya, jadi memberi `PSM_SNAPSHOT_DB_OK`.
    """
    if sentinel is None:
        sentinel = "PSM_" + name.upper().replace("-", "_") + "_OK"
    with fl.phase(name, timeout) as ph:
        try:
            cp = fl._exec(session, {"MOD_NAME": mod_name}, script_fn(), timeout)
        except subprocess.TimeoutExpired:
            ph.status = "timeout"
            return _step_error(name, f"timeout ({timeout}s)")
        except (Exception, SystemExit) as e:  # noqa: BLE001 — sub-fase gagal, bukan crash run
            ph.status = "gagal"
            return _step_error(name, f"{type(e).__name__}: {e}")
        if cp.returncode != 0 or sentinel not in (cp.stdout or ""):
            ph.status = "gagal"
            tail = " ".join((cp.stderr or cp.stdout or "").split())[-150:]
            why = f"rc={cp.returncode}" if cp.returncode != 0 else f"{sentinel} tak tercetak"
            return _step_error(name, f"{why} {tail}".strip())
    return None


def snapshot_db(session, mod_name, timeout):
    """Fase `snapshot-db` sesudah `warmup-bo` (hanya boot yang men-drive > 1 engine)."""
    return container_step(session, "snapshot-db",
                          lambda: snapshot_db_sh(_db_prelude(), archive_module=True),
                          timeout, mod_name)


def _wait_http_phase(fo, startup_timeout, fail_status=None, fail_5xx=False):
    """Fase `wait-http` boot pertama, dipakai ulang rutin reset (yang memberi `fail_status`
    `gagal` saat tak ada respons sama sekali, dan — bila `fail_5xx` — saat 5xx bertahan).
    Return (ok, status, responded)."""
    with fl.phase("wait-http", startup_timeout, fo) as ph:
        reach_ok, rstatus, responded = wait_http(fo + "/", startup_timeout)
        if fail_status and (not responded or (fail_5xx and not reach_ok)):
            ph.status = fail_status
    return reach_ok, rstatus, responded


def _warmup_bo(bo, scenarios, startup_timeout):
    """Warm-up BO sebelum browser men-drive (verified: login cold-container 1.7/8 flaky karena
    kompilasi halaman login lambat) — best-effort, gagal tak memvonis."""
    if _needs_bo(scenarios):
        with fl.phase("warmup-bo", startup_timeout):
            wait_http(f"{bo}/index.php?controller=AdminLogin", startup_timeout)


HEALTH_RETRY_WINDOW = 15.0   # detik: health sementara (starting/unhealthy/unknown) dicoba ulang
HEALTH_RETRY_POLL = 3.0
HEALTH_RETRY_STATES = ("starting", "unhealthy", "unknown")


def reset_health(container):
    """Health container PS sebelum reset: `healthy` langsung; `starting`/`unhealthy`/`unknown`
    dicoba ulang tiap HEALTH_RETRY_POLL selama <= HEALTH_RETRY_WINDOW (daemon tersendat / probe
    yang sedang berganti status bukan reset yang gagal); `gone`/`nohealth` langsung gagal.
    Return status terakhir."""
    deadline = time.monotonic() + HEALTH_RETRY_WINDOW
    while True:
        status = fl._health_status(container)
        if status not in HEALTH_RETRY_STATES or time.monotonic() >= deadline:
            return status
        time.sleep(min(HEALTH_RETRY_POLL, max(0.0, deadline - time.monotonic())))



def reset_routine(session, mod_name, fo, bo, scenarios, *, op_timeout, startup_timeout,
                  full_ver="", first_http_ok=False):
    """Rutin reset BERSAMA ke snapshot: health (`healthy`, dicoba ulang singkat lewat
    reset_health), `reset-db`, `reset-files`, `reset-opcache`, `wait-http`, `warmup-bo`
    (best-effort). `wait-http` gagal bila tanpa respons, atau bila 5xx bertahan padahal boot
    pertama sudah < 500 (`first_http_ok`): toko rusak OLEH reset, bukan temuan module. 5xx yang
    sudah ada sejak boot pertama tetap best-effort (bukti module, divonis browser). Berhenti di
    kegagalan pertama. Return None bila sukses, else entri errors (`health: <status>`,
    `wait-http: no response`, `wait-http: <status> after reset (first boot < 500)`,
    `<sub>: <alasan>`) yang juga dicetak ke stderr. Tak pernah menyentuh `errors` level-versi.
    """
    status = reset_health(session["ps_container"])
    err = None if status == "healthy" else _step_error("health", status)
    steps = (("reset-db", lambda: reset_db_sh(_db_prelude())),
             ("reset-files", lambda: RESET_FILES_SH),
             ("reset-opcache", lambda: RESET_OPCACHE_SH))
    for name, fn in steps:
        if err is not None:
            break
        err = container_step(session, name, fn, op_timeout, mod_name)
    if err is None:
        ok, st, responded = _wait_http_phase(fo, startup_timeout, fail_status="gagal",
                                             fail_5xx=first_http_ok)
        if not responded:
            err = "wait-http: no response"
        elif not ok and first_http_ok:
            err = f"wait-http: {st} after reset (first boot < 500)"
        else:
            _warmup_bo(bo, scenarios, startup_timeout)
    if err is not None:
        print(f"versi {full_ver}: reset ke snapshot gagal — {err}", file=sys.stderr)
    return err


# ---------------------------------------------------------------------------
# Sel & pass per mode (proses versi)
# ---------------------------------------------------------------------------
def _add_note(res, engines, text):
    """Catatan per-browser: daftar lama (run langsung) + sel engine bersangkutan saja. Engine
    yang di-drop probe tak punya sel, jadi catatannya tak mendarat di sel mana pun."""
    res["browser_notes"].append(text)
    for e in engines:
        if e in res["cells"]:
            res["cells"][e]["browser_notes"].append(text)


def _launch_note(res, engine, launch_error, headed):
    # Gagal luncur SATU engine = masalah per-browser -> browser_notes (BUKAN errors). Jangan
    # cemari kanal infra version-level: temuan konklusif engine lain harus tetap.
    _add_note(res, [engine],
              f"browser {engine} gagal diluncurkan: {launch_error}"
              + (f" (jalankan '{install_hint([engine], True)}' / --headed butuh display)"
                 if headed else ""))


def _child_state(cell, reason, errors=None):
    """Sel ber-state yang DISET anak (CHILD_SET_REASONS): inconclusive + reason; `errors` sel
    hanya utk `parallel-unconfirmed`/`sequential-reset` (sub-fase yang gagal)."""
    cell.update(state="inconclusive", conclusive=False, reason=reason)
    if errors is not None:
        cell["errors"] = list(errors)
    return cell


def _finding_key(item):
    return (item.get("scenario"), item.get("step"), item.get("action"))


def _unconfirmed(cell, entry):
    """Temuan paralel yang tak bisa dikonfirmasi: `findings: []`, temuan itu ke `parallel_only`,
    entri kegagalan di `errors` sel; field lain pass paralel dipertahankan."""
    cell["parallel_only"] = list(cell.get("findings") or [])
    cell["findings"] = []
    _child_state(cell, "parallel-unconfirmed", [entry])


def _merge_rerun(cell, eng, full_ver, scenarios, finished):
    """Gabung `rerun-seq` ke sel (Confirmation merge): pass rerun memasok scenarios_run,
    authored_assertions, bo_authed, launch_error, console_errors, screenshots, finished_at;
    started_at & scenario_spans tetap dari lockstep. `findings` = temuan rerun; temuan paralel
    yang (skenario, step, aksi)-nya tak ada di sana pindah ke `parallel_only`; `inconclusive` =
    pass pertama ∪ rerun (dedup pada kunci itu).

    Temuan paralel yang langkahnya TAK DINILAI rerun (kuncinya ada di `inconclusive` rerun
    sendiri, mis. login BO gagal, atau skenarionya tak ada di `scenarios_run` rerun, mis. gagal
    luncur) tak terbukti hilang: bila rerun tak punya temuan sama sekali, sel jadi
    `inconclusive` reason `parallel-unconfirmed` (semua temuan paralel ke `parallel_only`,
    entri `rerun-seq: …` di `errors`), sehingga run berikutnya versi ini sekuensial. Bila rerun
    punya temuan, sel `fail` seperti biasa dan temuan tak-dinilai itu ikut `parallel_only`."""
    first_findings = list(cell.get("findings") or [])
    first_inc = list(cell.get("inconclusive") or [])
    _fill_cell(cell, eng, full_ver, scenarios)
    cell["finished_at"] = finished
    confirmed = {_finding_key(f) for f in cell["findings"]}
    rerun_inc = {_finding_key(i) for i in cell["inconclusive"]}
    rerun_ran = set(cell.get("scenarios_run") or [])
    cell["parallel_only"] = [f for f in first_findings if _finding_key(f) not in confirmed]
    unjudged = [f for f in cell["parallel_only"]
                if _finding_key(f) in rerun_inc or f.get("scenario") not in rerun_ran]
    seen, merged = set(), []
    for item in first_inc + cell["inconclusive"]:
        if _finding_key(item) not in seen:
            seen.add(_finding_key(item))
            merged.append(item)
    cell["inconclusive"] = merged
    if unjudged and not cell["findings"]:
        keys = ", ".join(f"{f.get('scenario')}#{f.get('step')} {f.get('action')}"
                         for f in unjudged[:5])
        more = f" (+{len(unjudged) - 5} lagi)" if len(unjudged) > 5 else ""
        _child_state(cell, "parallel-unconfirmed",
                     [f"rerun-seq: {len(unjudged)} langkah temuan paralel tak dinilai: "
                      f"{keys}{more}"])


def _confirmation_plan(cells, first, scenarios):
    """Pass sekuensial yang dibutuhkan tiap engine ber-hasil-paralel sah (`first`: tanpa crash /
    launch_error). Return ({engine: 'fallback'|'rerun'}, engine yang login BO-nya sukses).

    fallback = login BO-nya gagal (skenario butuh BO, bo_authed false) sementara engine lain
    sukses; rerun = ia punya temuan, atau men-drive (scenario_spans lockstep) skenario yang
    bertemuan di pass paralel engine mana pun (pass pertama yang dibuang termasuk)."""
    needs_bo = _needs_bo(scenarios)
    login_ok = [e for e, eng in first.items() if eng.get("bo_authed")]
    bad = {f.get("scenario") for e in first for f in (cells[e].get("findings") or [])}
    plan = {}
    for e, eng in first.items():
        if needs_bo and not eng.get("bo_authed") and login_ok:
            plan[e] = "fallback"
        elif cells[e].get("findings") or set(cells[e].get("scenario_spans") or {}) & bad:
            plan[e] = "rerun"
    return plan, login_ok


def _confirm_ctx(ctx, engine, ver_shot_dir):
    """ctx pass konfirmasi: `{browser}` = `<engine>-seq`, screenshot ke `<shots>/<ver>/<engine>-seq`."""
    c = dict(ctx, bo_authed=False, browser_token=f"{engine}-seq")
    c["screenshot_dir"] = (_mkdir_best_effort(Path(ver_shot_dir) / f"{engine}-seq")
                           if ver_shot_dir else None)
    return c


def _drive_parallel(res, full_ver, browsers, scenarios, ctx, *, headed, ver_shot_dir, reset,
                    snapshot_err):
    """Mode paralel: pass lockstep lewat worker, lalu pass konfirmasi sekuensial (Design Notes
    CAP-7 > Confirmation passes/merge). `reset()` = rutin reset bersama; `snapshot_err` = entri
    kegagalan `snapshot-db` (pass lockstep tetap jalan, tiap engine yang butuh pass jadi
    `parallel-unconfirmed`)."""
    runs = run_parallel_workers(full_ver, browsers, scenarios, ctx, ver_shot_dir=ver_shot_dir,
                                headed=headed)
    first = {}
    for engine in browsers:
        cell, run = res["cells"][engine], runs.get(engine) or {}
        parsed = run.get("result")
        if parsed is None:
            why = run.get("spawn_error") or f"exit code {run.get('rc')}"
            _child_state(cell, "crash")
            _add_note(res, [engine], f"worker {engine} keluar tanpa hasil terbaca ({why}) — sel crash")
            continue
        eng = parsed["result"]
        _fill_cell(cell, eng, full_ver, scenarios)
        cell.update(started_at=parsed["started_at"], finished_at=parsed["finished_at"],
                    scenario_spans=parsed["scenario_spans"], parallel_only=[])
        if eng.get("launch_error"):
            _launch_note(res, engine, eng["launch_error"], headed)
        else:
            first[engine] = eng

    plan, login_ok = _confirmation_plan(res["cells"], first, scenarios)
    fail_entry = snapshot_err
    for engine in browsers:
        kind = plan.get(engine)
        if kind is None:
            continue
        cell = res["cells"][engine]
        if fail_entry is not None:  # snapshot / reset sebelumnya gagal: tak ada reset lagi
            _unconfirmed(cell, fail_entry)
            continue
        cctx = _confirm_ctx(ctx, engine, ver_shot_dir)
        if kind == "rerun":
            with fl.phase(f"rerun-seq:{engine}", None,
                          f"konfirmasi sekuensial: reset + {len(scenarios)} skenario") as ph:
                fail_entry = reset()
                if fail_entry is not None:
                    ph.status = f"{fail_entry.split(':', 1)[0]}-failed"
                else:
                    eng = drive_engine(engine, scenarios, cctx, headed=headed)
                    finished = utc_now()
            if fail_entry is not None:
                _unconfirmed(cell, fail_entry)
                continue
            _merge_rerun(cell, eng, full_ver, scenarios, finished)
        else:
            fail_entry = reset()
            if fail_entry is not None:
                _unconfirmed(cell, fail_entry)
                continue
            msg = (f"fallback login BO: login {engine} gagal di pass paralel sementara "
                   f"{', '.join(login_ok)} sukses — pass pertama dibuang, {engine} di-drive "
                   "ulang sendiri")
            print(f"versi {full_ver}: {msg}", file=sys.stderr)
            with fl.phase(f"browser:{engine}", None, msg,
                          slow_after=browser_slow_after(len(scenarios))):
                eng = drive_engine(engine, scenarios, cctx, headed=headed)
            finished = utc_now()
            _fill_cell(cell, eng, full_ver, scenarios)  # temuan & inconclusive pass ini saja
            cell["finished_at"] = finished
        if eng.get("launch_error"):
            _launch_note(res, engine, eng["launch_error"], headed)


def sequential_notice(engines):
    """Catatan mode sekuensial (stderr sekali per run; detail START `browser:` pertama tiap versi)."""
    return (f"mode browser sekuensial: {', '.join(engines)} di-drive berurutan dalam satu boot, "
            "reset ke snapshot sebelum tiap engine berikutnya; sesudah engine `fail`, engine "
            "berikutnya not-run")


def _drive_sequential(res, full_ver, browsers, scenarios, ctx, *, headed, sequential_browsers,
                      reset, snapshot_err):
    """Satu engine, atau fallback `--sequential-browsers`: engine di-drive dalam proses, urut.

    Fallback dgn > 1 engine: reset ke snapshot sebelum tiap engine sesudah yang pertama;
    snapshot/reset gagal = engine itu & sisanya `sequential-reset` (snapshot gagal: semua).
    Fail-fast: sesudah `fail` satu engine, sisanya `not-run` tanpa reset. Pass pertama tiap
    engine mencatat `scenario_spans`.
    """
    notice = sequential_notice(browsers) if sequential_browsers and len(browsers) > 1 else ""
    fail_entry = snapshot_err
    for idx, engine in enumerate(browsers):
        if fail_entry is None and idx > 0:
            fail_entry = reset()
        if fail_entry is not None:
            for rest in browsers[idx:]:
                res["cells"][rest] = _child_state(_new_cell(), "sequential-reset", [fail_entry])
            break
        cell = res["cells"][engine]
        spans = ScenarioSpans()
        detail = f"{len(scenarios)} skenario" + (f"; {notice}" if idx == 0 and notice else "")
        cell["started_at"] = utc_now()
        with fl.phase(f"browser:{engine}", None, detail,
                      slow_after=browser_slow_after(len(scenarios))):
            eng = drive_engine(engine, scenarios, dict(ctx, scenario_hook=spans), headed=headed)
        cell["finished_at"] = utc_now()
        _fill_cell(cell, eng, full_ver, scenarios)
        if eng.get("launch_error"):
            cell["scenario_spans"] = {}
            _launch_note(res, engine, eng["launch_error"], headed)
            continue
        cell["scenario_spans"] = spans.spans
        if sequential_browsers and _engine_failed(res, engine):
            # Fail-fast antar-engine (cell-contract.md > Runner > Fail-fast): engine
            # berikutnya tak dimulai (tanpa reset); selnya not-run dgn sel penyebab.
            why = f"fail-fast after {full_ver}:{engine}"
            for rest in browsers[idx + 1:]:
                res["cells"][rest] = _not_run_cell(why)
            break


def _counted(cell):
    """Engine yang pass penghitungnya jalan tanpa launch_error (bukan crash / sequential-reset /
    not-run / tak ter-drive) — dasar field lama level-versi."""
    if cell.get("state") == "not-run" or cell.get("reason") in ("crash", "sequential-reset",
                                                                "warm-reset", "stopped"):
        return False
    return cell.get("scenarios_run") is not None and not cell.get("launch_error")


def _rollup(res):
    """Field lama level-versi dibangun ulang dari sel FINAL (semua mode): `browsers`, `findings`,
    `inconclusive`, `screenshots`, `console_errors`, `authored_assertions`, `pass` (ada engine,
    tanpa temuan, tanpa sel parallel-unconfirmed), `skipped_browser` (tak ada engine teruji,
    kecuali semua sel tak terhitung ber-reason `warm-reset`/`stopped`).

    Error console SENGAJA TIDAK masuk `browser_notes`: field itu memikul CELAH CAKUPAN yang
    memang menjatuhkan `ready`; error console adalah OBSERVASI yang tak memblok (yang mau
    menegakkan memakai aksi `expect_no_console_error`, konklusif per skenario).
    """
    engines = [e for e, c in res["cells"].items() if _counted(c)]
    cells = [res["cells"][e] for e in engines]
    res["browsers"] = engines
    res["findings"] = [f for c in cells for f in (c.get("findings") or [])]
    res["inconclusive"] = [i for c in cells for i in (c.get("inconclusive") or [])]
    res["screenshots"] = [s for c in cells for s in (c.get("screenshots") or [])]
    res["console_errors"] = sum(c.get("console_errors") or 0 for c in cells)
    res["authored_assertions"] = sum(c.get("authored_assertions") or 0 for c in cells)
    unconfirmed = any(c.get("reason") == "parallel-unconfirmed" for c in res["cells"].values())
    res["pass"] = bool(engines) and not res["findings"] and not unconfirmed
    # Sel tak terhitung yang SEMUANYA `warm-reset`/`stopped` (iterasi warm) bukan browser yang
    # dilewati: engine-nya ada, container-nya yang gagal di-reset / lenyap.
    uncounted = [c for e, c in res["cells"].items() if e not in engines]
    warm_only = bool(uncounted) and all(c.get("reason") in ("warm-reset", "stopped")
                                        for c in uncounted)
    res["skipped_browser"] = not engines and not warm_only


def run_one_version(module_dir, mod_name, full_ver, tag, browsers, scenarios, *,
                    scenario_notes=(), scenario_set="full", **kwargs):
    """Satu boot versi + durasi fasenya (cell-contract.md > Phase timings).

    Satu sink durasi per panggilan: diaktifkan di sini, lalu `boot_wall_clock` diukur dari
    masuk sampai fungsi dalam kembali — SESUDAH `_teardown` di `finally`-nya selesai, jadi
    masa hidup container (browser termasuk) terhitung penuh. Fase sel (`browser:`,
    `lock-wait:`, `barrier-wait:`, `rerun-seq:` + engine, `#n`) masuk ke `phase_durations` sel
    engine itu, sisanya ke `boot_phases` (`{}` bila tak ada fase yang jalan). `scenario_notes`
    (catatan spec level-run) disalin ke tiap versi.

    `scenario_set` (`full`|`partial`, dihitung `main` dari himpunan yang DIPILIH untuk run ini,
    sama untuk tiap versi — CAP-4) dicap di tiap sel yang `scenario_set`-nya tak null: semua sel
    dari `_new_cell` (di-drive, boot/install gagal, launch error, crash, sequential-reset,
    parallel-unconfirmed). Sel `not-run` tetap null, jadi tak pernah jadi "rekaman full terbaru".
    """
    t0 = time.monotonic()
    sink = fl.timing_activate()
    try:
        res = _run_one_version_inner(module_dir, mod_name, full_ver, tag, browsers, scenarios,
                                     **kwargs)
    finally:
        wall = time.monotonic() - t0
        fl.timing_deactivate()
    return _finalize_version(res, sink, wall, scenario_notes, scenario_set)


def _finalize_version(res, sink, wall, scenario_notes, scenario_set):
    """Salin sink durasi ke versi & sel (boot_phases, boot_wall_clock, phase_durations sel yang
    tak not-run), salin scenario_notes, cap scenario_set di sel yang tak null. Bersama: boot
    dingin (run_one_version) dan iterasi warm (run_warm_iteration)."""
    timing = sink.as_dict()
    res["boot_phases"] = timing["boot_phases"]
    res["boot_wall_clock"] = round(wall, 3)
    res["scenario_notes"] = list(scenario_notes)
    for cell in res["cells"].values():
        if cell.get("scenario_set") is not None:
            cell["scenario_set"] = scenario_set
    for engine, cell in res["cells"].items():
        if cell.get("state") == "not-run":
            continue  # engine tak pernah dimulai: phase_durations tetap null
        cell["phase_durations"] = timing["phase_durations"].get(engine, {})
    return res


def _run_one_version_inner(module_dir, mod_name, full_ver, tag, browsers, scenarios, *,
                           requested_browsers=None, orchestrator, db_image, ps_domain, admin_path,
                           admin_email, admin_password, startup_timeout, op_timeout, nav_timeout,
                           allow_pull, headed=False, screenshot_dir=None, slot_cost=1,
                           sequential_browsers=False, extra_modules=None):
    """Bangun flashlight (port publish) utk satu versi, install module, drive tiap browser.

    `browsers` = engine yang benar-benar akan di-drive (binary terpasang); `requested_browsers`
    = daftar diminta penuh (utk laporan coverage). Kegagalan infrastruktur SELURUH versi
    (image/DB/boot/install/http) → `errors` (tak konklusif, tak memblok). Masalah PER-BROWSER
    (binary absent / gagal luncur satu engine) → `browser_notes` (coverage, TAK memblok & TAK
    membatalkan temuan konklusif engine lain — itu bug false-pass yang harus dihindari).
    Assertion konklusif gagal saat ≥1 browser jalan & module ter-install → temuan yang memblok.

    Selain field lama (run langsung, bukan bukti), tiap versi memancarkan field level-versi
    untuk rekaman histori (`run_id`, `boot`, `boot_id`, `image_tag`, `browser_mode`, `errors`,
    `install`, `boot_log`) dan `cells.<engine>` untuk tiap engine yang lolos probe, di setiap
    jalur return (cell-contract.md > Evidence record > Producers).

    Mode (CAP-7): >= 2 engine tanpa `sequential_browsers` = paralel (worker per engine +
    konfirmasi sekuensial), selain itu in-process berurutan. Boot yang men-drive > 1 engine
    mengambil `snapshot-db` sesudah `warmup-bo`.
    """
    requested_browsers = requested_browsers if requested_browsers is not None else list(browsers)
    image_ref = f"{fl.IMAGE}:{tag}"
    parallel = len(browsers) >= 2 and not sequential_browsers
    fl.progress_version(full_ver)
    res = _version_res(full_ver, tag, browsers, parallel, boot="cold", boot_id=fl.RUN_ID)
    if _browser_gate(res, browsers, requested_browsers, headed):
        return res

    keep = {}
    try:
        session = _boot_container(res, module_dir, full_ver, image_ref, keep=keep,
                                  orchestrator=orchestrator, db_image=db_image,
                                  ps_domain=ps_domain, startup_timeout=startup_timeout,
                                  op_timeout=op_timeout, allow_pull=allow_pull,
                                  slot_cost=slot_cost, extra_modules=extra_modules)
        if session is None:
            return res
        return _post_boot(res, session, mod_name, full_ver, browsers, scenarios,
                          ps_domain=res["ps_domain"], admin_path=admin_path,
                          admin_email=admin_email, admin_password=admin_password,
                          startup_timeout=startup_timeout, op_timeout=op_timeout,
                          nav_timeout=nav_timeout, headed=headed, screenshot_dir=screenshot_dir,
                          parallel=parallel, sequential_browsers=sequential_browsers,
                          extra_modules=extra_modules)
    finally:
        if keep.get("session"):
            fl._teardown(keep["session"])


def _version_res(full_ver, tag, browsers, parallel, *, boot, boot_id):
    """Hasil satu versi sebelum apa pun jalan: field lama + level-versi + `cells` per engine."""
    return {"version": full_ver, "tag": tag, "image": f"{fl.IMAGE}:{tag}", "orchestrator": None,
            "browsers": [], "install": None, "findings": [], "inconclusive": [],
            "errors": [], "browser_notes": [], "console_errors": 0, "screenshots": [],
            "skipped_browser": False, "pass": False,
            "run_id": fl.RUN_ID, "boot": boot, "boot_id": boot_id, "image_tag": tag,
            "browser_mode": "parallel" if parallel else "sequential", "boot_phases": {},
            "boot_wall_clock": None, "boot_log": None,
            "extra_modules": [], "skipped_scenarios": [],
            "cells": {e: _new_cell() for e in browsers}}


def _browser_gate(res, browsers, requested_browsers, headed=False):
    """Catat engine yang di-drop probe; True bila TAK ada engine sama sekali (versi selesai)."""
    # Engine diminta tapi tak lolos probe (di-drop di main) — catat coverage, tak memblok.
    probe_missed = [e for e in requested_browsers if e not in browsers]
    if probe_missed:
        _add_note(res, probe_missed,
             f"engine tak dijalankan (browser belum tersedia — jalankan '{install_hint(probe_missed, headed)}'): "
             f"{','.join(probe_missed)}")

    # Gerbang browser DULU (termurah): tanpa browser sama sekali, boot container sia-sia.
    if not browsers:
        res["skipped_browser"] = True
        res["browser_notes"].append(
            f"tak ada browser yang bisa dipakai — jalankan '{install_hint(requested_browsers, headed)}'")
        return True
    return False


def _boot_container(res, module_dir, full_ver, image_ref, *, keep, orchestrator, db_image,
                    ps_domain, startup_timeout, op_timeout, allow_pull, slot_cost,
                    extra_modules=None):
    """Separuh BOOT satu versi (dingin & keeper warm): orchestrator `auto`, gerbang image
    (`--allow-image-pull`), pilih port + satu retry, bring-up, `wait-healthy` (+ `boot_log`).

    Mengisi `res` (`orchestrator`, `ps_domain`, `errors`, `skipped_image`, `boot_log`). Return
    session yang healthy, else None. Bring-up yang gagal dibongkar DI SINI (seperti dulu);
    begitu bring-up sukses, session ditaruh di `keep["session"]` SEBELUM `wait-healthy` —
    sejak itu pemanggil yang membongkarnya (di `finally`-nya), juga saat tak healthy.
    """
    mode = orchestrator
    if mode == "auto":
        mode = "compose" if fl.compose_available() else "manual"
    elif mode == "compose" and not fl.compose_available():
        res["errors"].append("orchestrator=compose diminta tapi 'docker compose' tak tersedia")
        return None
    res["orchestrator"] = mode

    # Gerbang unduh image (flashlight multi-GB + DB) — degrade jujur bila tak diizinkan.
    missing = [i for i in (image_ref, db_image) if not fl.image_present(i)]
    if missing:
        if not allow_pull:
            res["skipped_image"] = True
            res["errors"].append(
                f"image belum ada lokal & pull tak diizinkan: {', '.join(missing)} — lewati versi ini")
            return None
        for i in missing:
            perr = fl.pull_image(i, op_timeout)
            if perr:
                res["errors"].append(perr[:300])
                return None

    # Port host dipilih dinamis SEBELUM boot: PS_DOMAIN & publish memakai port yang SAMA
    # (PrestaShop membangun URL absolut dari PS_DOMAIN; Playwright mengikuti link nyata).
    # Basis = port ps_domain config + offset versi (preferred_host_port: versi serentak satu
    # run tak memperebutkan port yang sama), jatuh ke port ephemeral bila terpakai → dua sesi
    # paralel tak rebutan bind. Satu retry menutup jendela race (TOCTOU): bila docker gagal
    # bind karena tabrakan port, pilih port ephemeral baru lalu ulang sekali.
    preferred_port = preferred_host_port(ps_domain, full_ver)
    host = host_from_domain(ps_domain)  # host dipertahankan; hanya port yang mengambang
    extra_dirs = [e["path"] for e in extra_modules or []]  # mount read-only pendamping
    session, err, ps_domain_eff = None, None, None
    for attempt in range(2):
        host_port = pick_free_host_port(preferred_port if attempt == 0 else 0)
        ps_domain_eff = f"{host}:{host_port}"
        publish = f"{host_port}:{CONTAINER_HTTP_PORT}"
        if mode == "compose":
            session, err = fl._bring_up_compose(module_dir, full_ver, image_ref, db_image,
                                                ps_domain_eff, op_timeout, publish,
                                                slot_cost=slot_cost,
                                                extra_module_dirs=extra_dirs)
        else:
            session, err = fl._bring_up_manual(module_dir, image_ref, db_image, ps_domain_eff,
                                               startup_timeout, publish, slot_cost=slot_cost,
                                               extra_module_dirs=extra_dirs)
        if err and _is_port_conflict(err) and attempt == 0:
            fl._teardown(session)  # port disambar sesi lain di jendela race → coba port lain
            continue
        break
    res["ps_domain"] = ps_domain_eff
    if err:
        res["errors"].append(err)
        fl._teardown(session)
        return None

    keep["session"] = session  # sejak sini pemanggil yang membongkar
    ok, status = fl.wait_healthy(session["ps_container"], startup_timeout)
    if not ok:
        res["errors"].append(f"flashlight tak jadi 'healthy' ({status}) — DB/boot gagal, degrade jujur")
        res["boot_log"] = fl._logs(session["ps_container"])[-1500:]
        return None
    return session


def _post_boot(res, session, mod_name, full_ver, browsers, scenarios, *, ps_domain, admin_path,
               admin_email, admin_password, startup_timeout, op_timeout, nav_timeout, headed,
               screenshot_dir, parallel, sequential_browsers, extra_modules=None,
               extra_results=None):
    """Separuh SESUDAH boot (dingin & iterasi warm): `install-extra` (module pendamping, boot
    dingin), `install`, `wait-http`, `warmup-bo`, `snapshot-db` (boot yang men-drive > 1 engine),
    drive tiap engine, rollup. Kegagalan install / tanpa respons HTTP = `errors`/`install` (aturan
    state dingin), return dini. Tak pernah membongkar container (itu milik pemanggil).

    `extra_modules` = pendamping yang di-install di sini (boot dingin); `extra_results` = hasil
    install yang sudah dilakukan keeper warm (iterasi tak meng-install ulang: baseline memuatnya).
    Skenario disaring terhadap yang benar-benar terpasang (filter_scenarios_by_modules)."""
    if extra_results is not None:
        res["extra_modules"] = list(extra_results)
    elif extra_modules:
        res["extra_modules"] = install_extra_modules(session, extra_modules, op_timeout)
    scenarios, res["skipped_scenarios"] = filter_scenarios_by_modules(
        scenarios, [mod_name] + installed_extra_names(res["extra_modules"]))
    install, ierr = install_module(session, mod_name, op_timeout)
    res["install"] = {"ok": install["ok"], "no_console": install.get("no_console", False),
                      "no_psroot": install.get("no_psroot", False),
                      "no_verdict": install.get("no_verdict", False)}
    if ierr or not install["ok"]:
        # Install adalah wilayah vonis Lapis 2; di sini cuma prasyarat E2E → tak konklusif.
        # Bedakan infra (image tanpa bin/console / PS root, atau installer tak mencapai
        # vonisnya) dari module ditolak core: keduanya tak memblok di sini, tapi alasannya
        # harus jujur, bukan disamarkan.
        if install.get("no_console") or install.get("no_psroot"):
            res["errors"].append(
                "image tak punya bin/console / PS root — module tak bisa di-install, E2E tak bisa menilai perilaku")
        elif install.get("no_verdict"):
            res["errors"].append(
                "installer tak mencapai vonis di container (exec/output gagal) — E2E tak bisa menilai perilaku")
        else:
            res["errors"].append(
                ierr or "module gagal install — E2E tak bisa menilai perilaku (Lapis 2 flashlight yang memvonis install)")
        return res

    fo, bo = base_urls(ps_domain, admin_path)
    reach_ok, rstatus, responded = _wait_http_phase(fo, startup_timeout)
    if not reach_ok and not responded:
        # Tak ada respons TCP sama sekali → port publish / boot memang gagal (infra jujur).
        res["errors"].append(f"PS tak terjangkau di {fo} ({rstatus}) — port publish/boot gagal")
        return res
    # reach_ok False TAPI responded True (mis. 5xx bertahan): nginx+kernel menjawab, port
    # terpublish → JANGAN return. Biarkan smoke universal (goto '/' + expect_no_fatal)
    # men-drive & memvonis toko yang rusak — itu justru yang Lapis 4 ada untuk menangkap.

    # Warm-up BO sebelum browser men-drive — login tetap best-effort di _bo_login (+ retry).
    _warmup_bo(bo, scenarios, startup_timeout)

    # Snapshot hanya bila boot ini men-drive > 1 engine (paralel atau fallback sekuensial).
    # Gagal: dicetak SEKALI di sini, tak pernah ke `errors` level-versi.
    snapshot_err = None
    if len(browsers) > 1:
        snapshot_err = snapshot_db(session, mod_name, op_timeout)
        if snapshot_err is not None:
            print(f"versi {full_ver}: snapshot gagal — {snapshot_err}", file=sys.stderr)

    ver_shot_dir = None
    if screenshot_dir:
        # gagal buat folder -> lewati screenshot, jangan gagalkan run
        ver_shot_dir = _mkdir_best_effort(
            Path(screenshot_dir) / re.sub(r"[^A-Za-z0-9_.-]", "_", full_ver))
    ctx = {"fo": fo, "bo": bo, "mod": mod_name, "nav_timeout": nav_timeout,
           "admin_email": admin_email, "admin_password": admin_password, "bo_authed": False,
           "screenshot_dir": ver_shot_dir,
           # Eksekutor container untuk langkah `php`: SESI YANG SAMA dengan yang di-drive
           # browser ini (descriptor JSON-safe, bukan objek session — ctx ikut terserialisasi
           # ke <engine>.spec.json milik worker paralel). Runner tak pernah menyalakan
           # container kedua; tanpa sesi (mode manual) None => langkah `php` tak menilai.
           "shop_exec": _shop_exec_spec(session, op_timeout)}

    def reset():
        return reset_routine(session, mod_name, fo, bo, scenarios, op_timeout=op_timeout,
                             startup_timeout=startup_timeout, full_ver=full_ver,
                             first_http_ok=reach_ok)
    if parallel:
        _drive_parallel(res, full_ver, browsers, scenarios, ctx, headed=headed,
                        ver_shot_dir=ver_shot_dir, reset=reset, snapshot_err=snapshot_err)
    else:
        _drive_sequential(res, full_ver, browsers, scenarios, ctx, headed=headed,
                          sequential_browsers=sequential_browsers, reset=reset,
                          snapshot_err=snapshot_err)
    # Cakupan, temuan & artefak visual level-versi DIHITUNG dari sel final (semua mode).
    _rollup(res)
    return res


# ---------------------------------------------------------------------------
# Container warm (CAP-5, cell-contract.md > Warm container): keeper & iterasi
# ---------------------------------------------------------------------------
_WARM_NULL_KEYS = ("findings", "inconclusive", "parallel_only", "scenario_set")


def baseline(session, mod_name, timeout):
    """Fase `baseline` keeper: skrip `snapshot-db` CAP-7 TANPA arsip module (dump `--databases`
    lewat DB_PRELUDE + daftar docroot; baseline jalan sebelum install), sentinel
    `PSM_SNAPSHOT_DB_OK`, batas `--timeout`."""
    return container_step(session, "baseline", lambda: snapshot_db_sh(_db_prelude()), timeout,
                          mod_name, sentinel="PSM_SNAPSHOT_DB_OK")


def _create_lease(warm_dir):
    """Buat `lease` (kosong, 0600) SEBELUM session.json; tak pernah mengikuti symlink."""
    fd = os.open(Path(warm_dir) / fl.WARM_LEASE,
                 os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(fd)


def _mtime(path):
    try:
        return os.stat(path, follow_symlinks=False).st_mtime
    except OSError:
        return None


_LEASE_BUSY = object()


def _try_lease(lease_path):
    """flock non-blocking `lease`: fd terkunci, `_LEASE_BUSY`, atau None bila `lease` hilang
    (tak ada yang bisa attach lagi = setara diperoleh)."""
    try:
        fd = os.open(lease_path, os.O_RDWR | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return _LEASE_BUSY
    except BaseException:
        os.close(fd)
        raise
    return fd


def idle_detail(remaining_s):
    """Detail ALIVE fase `idle` keeper: sisa TTL selama > 0; sesudah TTL lewat keeper masih
    menunggu lease dilepas (iterasi berjalan) — jangan tampilkan hitung mundur 0/negatif."""
    if remaining_s > 0:
        return f"ttl {int(remaining_s)}s left"
    return "ttl elapsed, waiting for lease"


def _idle_hold(warm_dir, ttl_s, written_at, progress_path, version):
    """Fase tunggu `idle` keeper (fl.wait_phase, tak pernah SLOW, ALIVE = sisa TTL).

    Jam idle = `now - max(mtime session.json, mtime lease)` (lease hilang = mtime session.json;
    session.json hilang = waktu tulisnya). Poll tiap <= WARM_IDLE_POLL; lease TAK pernah
    disentuh sebelum TTL. Sesudah TTL: flock non-blocking — sibuk = terus menunggu; diperoleh =
    hitung ulang umur idle dari mtime terkini: masih >= TTL -> keluar dgn lease TETAP dipegang
    (return fd, atau None bila lease hilang), END `ttl`; else lepas & terus menunggu. Keluar
    lain (SIGTERM = JobStopped, exception) = END `stopped`, exception merambat.
    """
    sess_p, lease_p = Path(warm_dir) / fl.WARM_SESSION, Path(warm_dir) / fl.WARM_LEASE

    def remaining():
        s_m = _mtime(sess_p)
        s_m = written_at if s_m is None else s_m
        l_m = _mtime(lease_p)
        return ttl_s - (time.time() - max(s_m, s_m if l_m is None else l_m))

    wp = fl.wait_phase(progress_path, version, "idle", detail=lambda: idle_detail(remaining()))
    outcome = "stopped"
    try:
        # start() DI DALAM try: SIGTERM (JobStopped) tepat sesudah START idle ditulis tetap
        # menutup fase (END idle stopped), bukan lolos tanpa END.
        wp.start()
        while True:
            left = remaining()
            if left > 0:
                time.sleep(min(WARM_IDLE_POLL, left))
                continue
            fd = _try_lease(lease_p)
            if fd is _LEASE_BUSY:
                time.sleep(WARM_IDLE_POLL)
                continue
            if remaining() <= 0:
                outcome = "ttl"
                return fd
            if fd is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
    finally:
        wp.end(outcome)


def _keeper_on_sigterm(signum, frame):
    """Handler SIGTERM keeper: abaikan SIGTERM berikutnya (SIG_IGN), lalu hentikan (JobStopped)
    — SIGTERM kedua tak bisa memutus `finally` (rmtree, teardown, tulis -o)."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise fl.JobStopped()


def keeper_main(args, argv, module_dir, mod_name, full_ver, tag, slot_cost, extras=None):
    """`--keep-warm`: boot (pull, bring-up ber-`--slot-cost`, wait-healthy), `baseline`, lalu
    `lease` + `session.json` dan tahan container di fase `idle` sampai TTL / SIGTERM.

    Tanpa Playwright & browser. Sebelum session.json: tiap keluar membongkar apa yang sudah
    naik, lalu menulis `-o` atomik `{errors, boot_phases}` (teardown termasuk) — direktori warm
    TAK pernah dihapus (milik run yang menelurkan). Sesudahnya: SATU `finally` (SIGTERM, TTL,
    exception di idle) menghapus `<WARM_DIR>/<warm-id>/` lalu membongkar; `-o` tak ditulis.
    Ada-tidaknya session.json dibaca dari disk SEKALI saat `finally` mulai; sejak itu SIGTERM
    berikutnya diabaikan. Return 0 (TTL), 1 (gagal sebelum session.json); SIGTERM = JobStopped
    merambat (rc 143 lewat run_main_with_progress).
    """
    warm_id = args.job_id
    warm_dir = fl.WARM_DIR / warm_id
    ttl_s = fl.slot_cost_value(args.warm_ttl) * WARM_TTL_UNIT
    fl.progress_version(full_ver)
    res = {"errors": [], "orchestrator": None, "ps_domain": None, "boot_log": None}
    keep, lease_fd, rc = {}, None, 1
    try:
        # SIG_IGN sebelum JobStopped dilempar (seperti _worker_on_sigterm): SIGTERM kedua tak
        # memutus jalur bongkar.
        signal.signal(signal.SIGTERM, _keeper_on_sigterm)
    except (ValueError, OSError):
        pass
    t0 = time.monotonic()
    sink = fl.timing_activate()
    try:
        requested = warm_requested(argv)
        st = os.stat(module_dir)  # direktori yang dipin bind mount /ps-module-src, SEBELUM bring-up
        module_inode = [st.st_dev, st.st_ino]
        if not fl.docker_available():
            res["errors"].append("Docker tidak tersedia — keeper warm butuh flashlight")
            return rc
        # Gagal cepat SEBELUM boot: direktori warm tak tepercaya / tak ada = keeper tak berguna.
        status, why = fl.warm_dir_status()
        if status != "trusted" or fl.warm_entry_dir(warm_id) is None:
            res["errors"].append(f"direktori warm {warm_dir} tak ada / tak tepercaya ({why})")
            return rc
        session = _boot_container(res, module_dir, full_ver, f"{fl.IMAGE}:{tag}", keep=keep,
                                  orchestrator=args.orchestrator, db_image=args.db_image,
                                  ps_domain=args.ps_domain, startup_timeout=args.startup_timeout,
                                  op_timeout=args.timeout, allow_pull=args.allow_image_pull,
                                  slot_cost=slot_cost, extra_modules=extras)
        if session is None:
            return rc
        # Pendamping di-install SEBELUM baseline: dump & daftar docroot baseline memuatnya, jadi
        # tiap iterasi (reset ke baseline lalu install module yang diuji) melihat dunia yang sama
        # dengan boot dingin. Gagal install = skenario bersyarat dilewati, keeper tetap berguna.
        extra_results = install_extra_modules(session, extras, args.timeout) if extras else []
        err = baseline(session, mod_name, args.timeout)
        if err is not None:
            res["errors"].append(err)
            return rc
        status, why = fl.warm_dir_status()
        if status != "trusted" or fl.warm_entry_dir(warm_id) is None:
            res["errors"].append(f"direktori warm {warm_dir} tak ada / tak tepercaya ({why})")
            return rc
        _create_lease(warm_dir)
        payload = {
            "owner": args.warm_owner, "keeper_pid": os.getpid(), "module": str(module_dir),
            "module_inode": module_inode, "version": full_ver, "image_tag": tag,
            "requested": requested,
            "resolved": {"orchestrator": res["orchestrator"], "ps_domain": res["ps_domain"],
                         "port": host_port_from_domain(res["ps_domain"])},
            "session": session, "extra_modules": extra_results,
            "progress_file": str(fl._PROGRESS["path"]) if fl._PROGRESS["path"] else None,
            "boot_id": fl.RUN_ID, "boot_phases": sink.as_dict()["boot_phases"],
            "wall_clock": round(time.monotonic() - t0, 3)}
        written_at = time.time()
        fl.write_private_json(warm_dir / fl.WARM_SESSION, payload)
        fl.timing_deactivate()  # interim: idle & teardown keeper tak pernah diukur
        sink = None
        lease_fd = _idle_hold(warm_dir, ttl_s, written_at, fl._PROGRESS["path"], full_ver)
        rc = 0
        return rc
    except Exception as e:  # noqa: BLE001 — keeper gagal: -o / finally yang melapor
        res["errors"].append(f"keeper: {type(e).__name__}: {e}")
        return rc
    finally:
        try:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)  # jalur bongkar tak boleh terputus
        except (ValueError, OSError):
            pass
        has_session = os.path.lexists(warm_dir / fl.WARM_SESSION)  # dari disk, SEKALI
        if has_session:
            shutil.rmtree(warm_dir, ignore_errors=True)
        if keep.get("session"):
            fl._teardown(keep["session"])
        if lease_fd is not None:
            os.close(lease_fd)
        if not has_session:
            boot_phases = sink.as_dict()["boot_phases"] if sink is not None else None
            try:
                fl.write_private_json(args.output, {"errors": list(res["errors"]),
                                                    "boot_phases": boot_phases})
            except OSError as e:
                print(f"keeper: gagal menulis -o {args.output}: {e}", file=sys.stderr)
            for msg in res["errors"]:
                print(f"keeper {warm_id}: {msg}", file=sys.stderr)
        if sink is not None:
            fl.timing_deactivate()


def _valid_warm(info):
    """session.json yang bisa dipakai iterasi: `session` (dict ber-`ps_container`), `boot_id`,
    `resolved.ps_domain` dan `requested.admin_path` (str). Selain itu = container lenyap."""
    if not isinstance(info, dict):
        return False
    sess, res, req = info.get("session"), info.get("resolved"), info.get("requested")
    return (isinstance(sess, dict) and isinstance(sess.get("ps_container"), str)
            and isinstance(info.get("boot_id"), str) and info["boot_id"] != ""
            and isinstance(res, dict) and isinstance(res.get("ps_domain"), str)
            and isinstance(req, dict) and isinstance(req.get("admin_path"), str))


def warm_container_gone(warm_id, session):
    """Container PS iterasi warm dianggap HILANG bila `<WARM_DIR>/<warm-id>/session.json` sudah
    tak ada saat cek, atau `fl._health_status` container PS = `gone` DAN `fl.docker_available()`
    benar (`gone` saat daemon tak terjangkau tak dihitung)."""
    if not os.path.lexists(fl.WARM_DIR / warm_id / fl.WARM_SESSION):
        return True
    ps = (session or {}).get("ps_container")
    return bool(ps) and fl._health_status(ps) == "gone" and fl.docker_available()


def _mark_warm_cells(res, reason, errors=None):
    """Tiap sel -> `inconclusive` ber-reason `warm-reset` (sub-fase gagal di `errors` sel) atau
    `stopped` (menimpa warm-reset, reason dingin & temuan). `findings`, `inconclusive`,
    `parallel_only`, `scenario_set` null (seperti not-run: tak pernah jadi rekaman full terbaru);
    field lain tetap seperti biasa. Field lama level-versi dihitung ulang."""
    for cell in res["cells"].values():
        _child_state(cell, reason, errors)
        if errors is None:
            cell.pop("errors", None)
        for k in _WARM_NULL_KEYS:
            cell[k] = None
    _rollup(res)


def run_warm_iteration(mod_name, full_ver, tag, browsers, scenarios, *, scenario_notes=(),
                       scenario_set="full", **kwargs):
    """Iterasi `--use-warm`: satu sink durasi seperti run_one_version, TANPA teardown — boot
    iterasi = reset + install + wait-http + warmup-bo (Phase timings)."""
    t0 = time.monotonic()
    sink = fl.timing_activate()
    try:
        res = _warm_iteration_inner(mod_name, full_ver, tag, browsers, scenarios, **kwargs)
    finally:
        wall = time.monotonic() - t0
        fl.timing_deactivate()
    return _finalize_version(res, sink, wall, scenario_notes, scenario_set)


def _warm_iteration_inner(mod_name, full_ver, tag, browsers, scenarios, *, warm_id, warm,
                          requested_browsers=None, admin_email, admin_password, startup_timeout,
                          op_timeout, nav_timeout, headed=False, screenshot_dir=None):
    """Attach ke container keeper dari `warm` (session.json), lalu urut: `reset-db`,
    `reset-files` (tanpa salinan module), `reset-opcache`, `install`, `wait-http`, `warmup-bo`,
    lalu engine tunggal. Tak pernah pull/bring-up/wait-healthy/teardown, juga saat dihentikan.

    Sel `boot: warm`, `boot_id: <boot_id keeper>#<RUN_ID iterasi>`. Reset gagal = `warm-reset`;
    install/wait-http/warmup-bo memakai jalur & aturan dingin (_post_boot). Sesudah langkah
    yang gagal, dan sekali sesudah engine, cek container hilang (warm_container_gone) -> tiap
    sel `stopped`. session.json tak ada / rusak = kasus container lenyap, `boot_id` null.
    """
    requested_browsers = requested_browsers if requested_browsers is not None else list(browsers)
    fl.progress_version(full_ver)
    valid = _valid_warm(warm)
    res = _version_res(full_ver, tag, browsers, False, boot="warm",
                       boot_id=f"{warm['boot_id']}#{fl.RUN_ID}" if valid else None)
    res["warm_id"] = warm_id
    if valid:
        res["orchestrator"] = warm["resolved"].get("orchestrator")
        res["ps_domain"] = warm["resolved"]["ps_domain"]
    if _browser_gate(res, browsers, requested_browsers, headed):
        return res
    if not valid:
        print(f"versi {full_ver}: session.json keeper {warm_id} tak ada / rusak — container "
              "warm lenyap", file=sys.stderr)
        _mark_warm_cells(res, "stopped")
        return res
    session = warm["session"]
    err = None
    for name, fn in (("reset-db", lambda: reset_db_sh(_db_prelude())),
                     ("reset-files", lambda: reset_files_sh(restore_module=False)),
                     ("reset-opcache", lambda: RESET_OPCACHE_SH)):
        err = container_step(session, name, fn, op_timeout, mod_name)
        if err is not None:
            break
    if err is None:
        _post_boot(res, session, mod_name, full_ver, browsers, scenarios,
                   ps_domain=warm["resolved"]["ps_domain"],
                   admin_path=warm["requested"]["admin_path"], admin_email=admin_email,
                   admin_password=admin_password, startup_timeout=startup_timeout,
                   op_timeout=op_timeout, nav_timeout=nav_timeout, headed=headed,
                   screenshot_dir=screenshot_dir, parallel=False, sequential_browsers=False,
                   extra_results=[r for r in warm.get("extra_modules") or []
                                  if isinstance(r, dict)])
    if warm_container_gone(warm_id, session):
        print(f"versi {full_ver}: container warm {warm_id} hilang — sel stopped", file=sys.stderr)
        _mark_warm_cells(res, "stopped")
    elif err is not None:
        print(f"versi {full_ver}: reset warm gagal — {err}", file=sys.stderr)
        _mark_warm_cells(res, "warm-reset", [err])
    return res


# Aturan State per sel dimiliki ps-plan-layers (derive_state, dipakai ps-run-layer saat merge).
# Dimuat MALAS di sini: ps-plan-layers memuat ps-e2e-run hanya di dalam _e2e_scenario_notes,
# jadi tak ada siklus impor, dan run langsung yang skipped tak perlu memuatnya sama sekali.
_PLAN_LAYERS = {}


def _plan_layers():
    if "mod" not in _PLAN_LAYERS:
        path = Path(__file__).resolve().parent / "ps-plan-layers.py"
        spec = importlib.util.spec_from_file_location("ps_plan_layers", path)
        if not (spec and spec.loader):
            raise ImportError(f"tak bisa memuat sibling {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PLAN_LAYERS["mod"] = module
    return _PLAN_LAYERS["mod"]


def cell_state(vres, engine):
    """State-rule satu sel yang dipancarkan, dgn field level-versi (`errors`, `install`)
    digabung seperti ps-run-layer menggabungkannya ke rekaman. Return {state, conclusive, reason}.
    Sel ber-state yang DISET anak dipertahankan apa adanya (tanpa derive_state), seperti di
    ps-run-layer: `not-run` (fail-fast antar-engine) dan `inconclusive` ber-reason `crash`,
    `parallel-unconfirmed` atau `sequential-reset`."""
    cell = vres.get("cells", {}).get(engine) or {}
    if cell.get("state") == "not-run" or (cell.get("state") == "inconclusive"
                                          and cell.get("reason") in CHILD_SET_REASONS):
        return {"state": cell["state"], "conclusive": False, "reason": cell.get("reason")}
    merged = {"errors": vres.get("errors"), "install": vres.get("install")}
    merged.update(cell)
    return _plan_layers().derive_state(merged, engine)


def _engine_failed(vres, engine):
    """`fail` engine ini SEKARANG, di tengah loop engine. Sink durasi baru disalin ke sel
    sesudah _run_one_version_inner kembali, jadi tanpa salinan ini tiap sel terbaca
    `not-driven`: salin dulu `browser:<engine>` dari sink aktif, baru nilai dgn cell_state."""
    sink = fl.timing_current()
    if sink is not None:
        vres["cells"][engine]["phase_durations"] = dict(sink.phase_durations.get(engine, {}))
    return cell_state(vres, engine)["state"] == "fail"


def exit_code(result):
    """Exit code run yang tak skipped (cell-contract.md > Runner).

    3 bila ada sel `fail` (apa pun state engine lain); 0 bila tiap versi memancarkan ≥1 sel
    dan setiap sel `pass`; selain itu 1 (infra / sel inconclusive / versi tanpa sel).
    """
    states, every_version_has_cells = [], True
    for vres in result.get("versions", {}).values():
        cells = vres.get("cells") or {}
        if not cells:
            every_version_has_cells = False
        states.extend(cell_state(vres, e)["state"] for e in cells)
    if "fail" in states:
        return 3
    if states and every_version_has_cells and all(s == "pass" for s in states):
        return 0
    return 1


def _emit(result, output):
    out = json.dumps(result, indent=2, ensure_ascii=False)
    if output:
        Path(output).write_text(out, encoding="utf-8")
        print(fl.written_line(output), file=sys.stderr)
    else:
        print(out)


def build_parser():
    """Parser CLI (dipakai main dan warm_requested — satu sumber default)."""
    ap = argparse.ArgumentParser(
        description="Lapis 4 — uji perilaku browser (E2E) module di Docker flashlight, per versi & browser.",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module_path", help="Path folder module PrestaShop")
    ap.add_argument("--versions", default="1.7.8,8.1,9.1", help="Versi target dipisah koma")
    ap.add_argument("--config", help="JSON hasil resolve-psm-config.py — setelan keluarga (tag map, image DB, ps-domain, orchestrator, timeout, versi, browser) diisi dari sini untuk argumen yang tak diberikan eksplisit. Flag eksplisit selalu menang.")
    ap.add_argument("--browsers", default=DEFAULT_BROWSERS,
                    help=f"Engine Playwright dipisah koma (default: {DEFAULT_BROWSERS}; didukung: {','.join(SUPPORTED_ENGINES)})")
    ap.add_argument("--engines",
                    help="Engine versi ini, diset ps-run-layer (mode histori). Menang atas --browsers "
                         "dan --config; engine tak didukung / daftar kosong = exit 2.")
    ap.add_argument("--tag-map", default="", help="Peta LENGKAP versi=tag dipisah koma (MENGGANTI default)")
    ap.add_argument("--extra-tag-map", default="", help="Tag TAMBAHAN versi=tag (MENAMBAH di atas peta)")
    ap.add_argument("--orchestrator", choices=["auto", "compose", "manual"], default=fl.DEFAULT_ORCHESTRATOR,
                    help="Cara menghidupkan DB+flashlight (default: auto)")
    ap.add_argument("--db-image", default=fl.DEFAULT_DB_IMAGE, help=f"Image server DB (default: {fl.DEFAULT_DB_IMAGE})")
    ap.add_argument("--ps-domain", default=fl.DEFAULT_PS_DOMAIN,
                    help=f"PS_DOMAIN flashlight — HOST yang di-drive Playwright; PORT-nya dipilih "
                         f"dinamis per sesi (bebas-bind) dari port di sini + offset versi "
                         f"(major*10+minor, mis. 9.1 → +91), jadi port di sini hanya preferensi "
                         f"(default: {fl.DEFAULT_PS_DOMAIN})")
    ap.add_argument("--admin-path", default=DEFAULT_ADMIN_PATH, help=f"Folder BO flashlight (default: {DEFAULT_ADMIN_PATH})")
    ap.add_argument("--admin-email", default=DEFAULT_ADMIN_EMAIL, help="Email admin BO (best-effort login)")
    ap.add_argument("--admin-password", default=DEFAULT_ADMIN_PASSWORD, help="Password admin BO (best-effort login)")
    ap.add_argument("--startup-timeout", type=int, default=fl.DEFAULT_STARTUP_TIMEOUT,
                    help=f"Maks detik menunggu container healthy / PS terjangkau (default: {fl.DEFAULT_STARTUP_TIMEOUT})")
    ap.add_argument("--nav-timeout", type=int, default=DEFAULT_NAV_TIMEOUT_S,
                    help=f"Timeout per navigasi/aksi Playwright, detik (default: {DEFAULT_NAV_TIMEOUT_S})")
    ap.add_argument("--allow-image-pull", action="store_true",
                    help="Izinkan unduh image bila belum ada lokal (default: lewati versi itu, degrade jujur).")
    ap.add_argument("--headed", action="store_true",
                    help="Tampilkan browser HOST (headless=False) utk inspeksi visual manual — butuh display "
                         f"dan `{INSTALL_BROWSERS_FLAG}`; tanpa flag ini browser jalan di container. "
                         "Opt-in eksplisit; JANGAN dipakai di headless/CI. Tanpa display -> skipped_browser.")
    ap.add_argument("--screenshot-dir", help="Bila diset, simpan screenshot per halaman & pada kegagalan ke "
                                             "folder ini (artefak visual '<ver>/<engine>-<scenario>-...png').")
    ap.add_argument("--timeout", type=int, default=600, help="Timeout operasi per versi (detik): pull/up/exec")
    ap.add_argument("--extra-module-path", action="append", default=[], metavar="PATH",
                    help="Folder module PENDAMPING (prasyarat runtime, mis. bankwire) yang di-mount "
                         "read-only & di-install SEBELUM module yang diuji; boleh diulang. Menimpa "
                         "psm_e2e_extra_modules dari --config. Spec dgn requires_modules/"
                         "absent_modules disaring terhadap yang benar-benar ter-install")
    ap.add_argument("--no-extra-modules", action="store_true",
                    help="Abaikan psm_e2e_extra_modules (dunia TANPA pendamping, mis. bukti spec "
                         "absent_modules) — pakai --reports-dir terpisah; bukti utama mengikuti config")
    ap.add_argument("-o", "--output", help="File output JSON (default: stdout)")
    ap.add_argument("--run-id", help="Diset ps-run-layer: RUN_ID klaim slot [0-9a-f]{12} — dipakai "
                                     "untuk label psm.run, registry job & log kemajuan")
    ap.add_argument("--slot-cost", default=None,
                    help="Biaya slot yang dicap sbg label psm.slots di container PS (int >= 1). "
                         "Absen (run langsung): jumlah engine yang di-drive paralel, atau 1 bila "
                         "satu engine / --sequential-browsers")
    ap.add_argument("--progress-append", action="store_true",
                    help="Diset ps-run-layer: jangan kosongkan --progress-file (baris wait-slots)")
    ap.add_argument("--sequential-browsers", action="store_true",
                    help="Diset ps-run-layer (admisi cost 1): drive engine berurutan, reset ke "
                         "snapshot sebelum tiap engine berikutnya; sesudah engine `fail`, engine "
                         "sisanya tak dimulai (sel not-run)")
    ap.add_argument("--scenarios", default=None,
                    help="Diset ps-run-layer (--scenarios-from-failed): seed nama skenario dipisah "
                         "koma — di-drive seed + `requires` transitifnya + smoke universal "
                         "(scenario_set partial, atau full bila sama dgn set penuh). Seed kosong / "
                         "nama tak dikenal = set penuh + satu baris log kemajuan select-scenarios")
    ap.add_argument("--keep-warm", action="store_true",
                    help="Diset ps-run-layer --warm (CAP-5): jadi KEEPER container warm — boot, "
                         "baseline, lalu tahan container (fase idle) sampai --warm-ttl / --stop-job. "
                         "Butuh tepat satu versi, --job-id, --warm-owner, --warm-ttl, -o")
    ap.add_argument("--use-warm", default=None, metavar="WARM_ID",
                    help="Diset ps-run-layer --warm (CAP-5): iterasi di container keeper WARM_ID "
                         "(reset + install + satu engine, tanpa boot/teardown). Tepat satu versi "
                         "& satu engine")
    ap.add_argument("--warm-owner", default=None,
                    help="Token sesi [a-z0-9]{16} pemilik keeper (hanya dgn --keep-warm)")
    ap.add_argument("--warm-ttl", default=None,
                    help="Menit idle sebelum keeper membongkar dirinya (int >= 1, hanya dgn --keep-warm)")
    fl.add_progress_args(ap)
    ap.add_argument("--verbose", action="store_true")
    return ap


def warm_requested(argv):
    """Nilai yang DIMINTA (sebelum `auto` di-resolve / port mengambang) untuk dibandingkan
    pre-iteration check: `{orchestrator, ps_domain, db_image, admin_path}`. build_parser +
    fl.apply_config_file seperti main, atas `argv` (mis. `[module, --versions V] + passthrough +
    --config`). Argumen / --config tak sah = SystemExit (pemanggil: exit 2)."""
    ap = build_parser()
    args = ap.parse_args(list(argv))
    if args.config:
        fl.apply_config_file(args, ap, args.config)
    extras, err = extra_modules_from_args(args)
    if err:
        print(f"error: {err}", file=sys.stderr)
        raise SystemExit(2)
    return {"orchestrator": args.orchestrator, "ps_domain": args.ps_domain,
            "db_image": args.db_image, "admin_path": args.admin_path,
            # Dunia keeper: set pendamping beda = baseline beda, jangan dipakai ulang.
            "extra_modules": ",".join(e["path"] for e in extras)}


def extra_modules_from_args(args):
    """Module PENDAMPING yang diminta: `--no-extra-modules` -> []; `--extra-module-path` (menang);
    else `psm_e2e_extra_modules` dari --config. Return ([{name, path}], None) | (None, pesan).
    Satu jawaban untuk runner, keeper (warm_requested) dan sidik ps-run-layer."""
    if getattr(args, "no_extra_modules", False):
        return [], None
    raw = args.extra_module_path or None
    if raw is None and args.config:
        try:
            cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            return None, f"gagal baca --config {args.config}: {e}"
        raw = cfg.get("psm_e2e_extra_modules") if isinstance(cfg, dict) else None
    extras, err = fl.parse_extra_modules(raw)
    return (None, f"module pendamping: {err}") if err else (extras, None)


def requested_extra_modules(argv):
    """Pendamping yang AKAN dipakai anak untuk `argv` (`[module, --versions V] + passthrough +
    --config`) — ps-run-layer memasukkan sidiknya ke fingerprint bukti. Input salah = SystemExit."""
    ap = build_parser()
    args = ap.parse_args(list(argv))
    extras, err = extra_modules_from_args(args)
    if err:
        print(f"error: {err}", file=sys.stderr)
        raise SystemExit(2)
    return extras


def _versions_list(raw):
    return [v.strip() for v in (raw or "").split(",")]


def warm_input_error(args, requested):
    """Pesan input error flag warm (exit 2), else None. Dipanggil sesudah --config & engine."""
    versions = _versions_list(args.versions)
    one_version = len(versions) == 1 and versions[0] != ""
    if args.warm_owner is not None and not args.keep_warm:
        return "--warm-owner hanya dgn --keep-warm"
    if args.warm_ttl is not None and not args.keep_warm:
        return "--warm-ttl hanya dgn --keep-warm"
    if args.keep_warm:
        if args.use_warm is not None:
            return "--use-warm tak boleh bersama --keep-warm"
        if not one_version:
            return "--keep-warm butuh tepat satu versi"
        if not args.job_id:
            return "--keep-warm butuh --job-id (Job ID warm)"
        if args.warm_owner is None:
            return "--keep-warm butuh --warm-owner"
        if not SESSION_TOKEN_RE.fullmatch(args.warm_owner):
            return f"--warm-owner tak valid: {args.warm_owner!r} — harus token sesi [a-z0-9]{{16}}"
        if not args.output:
            return "--keep-warm butuh -o (hasil keeper yang keluar sebelum session.json)"
        if args.warm_ttl is None or fl.slot_cost_value(args.warm_ttl) is None:
            return f"--keep-warm butuh --warm-ttl bilangan bulat >= 1 (dapat {args.warm_ttl!r})"
        for flag, on in (("--engines", args.engines is not None),
                         ("--scenarios", args.scenarios is not None),
                         ("--progress-append", args.progress_append),
                         ("--sequential-browsers", args.sequential_browsers)):
            if on:
                return f"--keep-warm tak boleh bersama {flag}"
    if args.warm_owner is not None and not SESSION_TOKEN_RE.fullmatch(args.warm_owner):
        return f"--warm-owner tak valid: {args.warm_owner!r} — harus token sesi [a-z0-9]{{16}}"
    if args.use_warm is not None:
        if not fl.valid_job_id(args.use_warm):
            return f"--use-warm tak valid: {args.use_warm!r} — bukan Job ID"
        for flag, on in (("--sequential-browsers", args.sequential_browsers),
                         ("--slot-cost", args.slot_cost is not None)):
            if on:
                return f"--use-warm tak boleh bersama {flag}"
        if not one_version or len(requested) != 1:
            return "--use-warm butuh tepat satu versi dan tepat satu engine"
    return None


def install_hint(engines, headed=False):
    """The command that makes the browsers available: pull the image, or for `--headed` install the
    host builds that match this script's own playwright."""
    if not headed:
        return f"docker pull {BROWSER_IMAGE}"
    return f"uv run {Path(__file__).resolve()} {INSTALL_BROWSERS_FLAG} {','.join(engines)}"


def install_browsers(raw):
    """`--install-browsers [engine,...]`: `playwright install` lewat interpreter skrip ini —
    playwright PLAYWRIGHT_VERSION yang sama yang men-drive run, jadi build browser pasti cocok.
    Browser host ini hanya dipakai `--headed`. Return exit code."""
    try:
        engines = parse_browsers(raw or DEFAULT_BROWSERS, INSTALL_BROWSERS_FLAG)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"playwright {PLAYWRIGHT_VERSION}: install {' '.join(engines)}", file=sys.stderr)
    return subprocess.run([sys.executable, "-m", "playwright", "install", *engines]).returncode


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == INSTALL_BROWSERS_FLAG:
        return install_browsers(argv[1] if len(argv) > 1 else None)
    ap = build_parser()
    args = ap.parse_args(argv)
    # --run-id dipasang SEBELUM apa pun memakai RUN_ID (log kemajuan, registry, label).
    if args.run_id is not None:
        if not RUN_ID_RE.fullmatch(args.run_id):
            print(f"error: --run-id tak valid: {args.run_id!r} — harus [0-9a-f]{{12}}",
                  file=sys.stderr)
            return 2
        fl.RUN_ID = args.run_id
    slot_cost = fl.slot_cost_value(args.slot_cost) if args.slot_cost is not None else 0
    if slot_cost is None:
        print(f"error: --slot-cost tak valid: {args.slot_cost!r} — harus bilangan bulat >= 1",
              file=sys.stderr)
        return 2
    fl.apply_target_config(args, ap, args.module_path)
    # --engines di luar CONFIG_KEY_TO_DEST: --config tak pernah menyentuhnya, jadi bila diset
    # ia menang atas --browsers maupun psm_e2e_browsers.
    try:
        requested = (fl.normalize_engines(args.engines, key="--engines") if args.engines is not None
                     else parse_browsers(args.browsers))
    except fl.CellConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    # Flag warm (CAP-5) — diset ps-run-layer saja. psm_e2e_warm_ttl di luar CONFIG_KEY_TO_DEST
    # (seperti --engines): keeper menerimanya hanya lewat --warm-ttl eksplisit.
    werr = warm_input_error(args, requested)
    if werr:
        print(f"error: {werr}", file=sys.stderr)
        return 2

    module_dir = Path(args.module_path).resolve()
    if not module_dir.is_dir():
        print(f"error: bukan folder: {module_dir}", file=sys.stderr)
        return 2
    mod_name = module_dir.name
    extras, xerr = extra_modules_from_args(args)
    if xerr:
        print(f"error: {xerr}", file=sys.stderr)
        return 2
    if any(e["name"] == mod_name for e in extras):
        print(f"error: module pendamping {mod_name!r} sama dengan module yang diuji", file=sys.stderr)
        return 2
    fl.progress_init(args.progress_file, args.slow_after, truncate=not args.progress_append)
    if not fl.job_start(args, mod_name, "e2e-warm" if args.keep_warm else "e2e"):
        return 2

    tag_map = fl.parse_tag_map(args.tag_map, args.extra_tag_map)
    if args.keep_warm:
        # Keeper tak men-drive browser: cabangnya SEBELUM cek Playwright.
        full_ver = _versions_list(args.versions)[0]
        return keeper_main(args, argv, module_dir, mod_name, full_ver,
                           fl.resolve_tag(tag_map, full_ver), slot_cost or 1, extras=extras)

    if not playwright_available():
        _emit({"module": mod_name, "e2e_available": False, "status": "skipped",
               "reason": "Playwright tak terpasang — lewati Lapis 4 (jalankan skrip ini lewat `uv run`). "
                         "Vonis bersandar pada lapis lain.",
               "versions": {}}, args.output)
        return 0  # degrade terkontrol

    if not fl.docker_available():
        _emit({"module": mod_name, "e2e_available": True, "status": "skipped",
               "reason": "Docker tidak tersedia — Lapis 4 butuh flashlight; lewati, andalkan lapis lain.",
               "versions": {}}, args.output)
        return 0

    # Probe browser SEKALI di muka — versi mewarisi daftar yang benar-benar tersedia.
    if args.allow_image_pull and not args.headed and not fl.image_present(BROWSER_IMAGE):
        perr = fl.pull_image(BROWSER_IMAGE, args.timeout)
        if perr:
            print(f"peringatan: {perr}", file=sys.stderr)
    usable = [e for e in requested if browser_available(e, args.headed)]
    if not slot_cost:
        # Run langsung tanpa --slot-cost: label = engine yang di-drive PARALEL, else 1.
        slot_cost = len(usable) if len(usable) >= 2 and not args.sequential_browsers else 1
    if args.sequential_browsers and len(usable) > 1:
        # Sekali saja; tak pernah ke browser_notes/errors (bukan celah cakupan).
        print(sequential_notice(usable), file=sys.stderr)
    authored, notes = discover_scenarios(module_dir)
    # --scenarios (CAP-4): seed -> seleksi; fallback (seed kosong / nama tak dikenal) = set penuh,
    # alasannya SEKALI ke log kemajuan & stderr — tak pernah ke scenario_notes atau field rekaman
    # lain (scenario_notes tak kosong membuat pass fallback penuh tak lagi passing).
    driven, scenario_set = authored, "full"
    if args.scenarios is not None:
        driven, why = select_scenarios(authored, args.scenarios)
        if why is not None:
            fl.progress("END", "select-scenarios", f"fallback-full: {why}")
            print(f"select-scenarios: fallback-full: {why}", file=sys.stderr)
        elif len(driven) != len(authored):
            scenario_set = "partial"  # seleksi = subset authored (urutan & isi dari authored)
    scenarios = [universal_smoke()] + driven

    shot_dir = run_shot_dir(args.screenshot_dir)
    result = {"module": mod_name, "e2e_available": True, "status": "ran",
              "orchestrator": args.orchestrator, "browsers": requested, "browsers_available": usable,
              "headed": args.headed, "screenshot_dir": shot_dir,
              "scenario_sources": ["builtin:psm-universal-smoke"] + [s["source"] for s in driven],
              "scenario_notes": notes, "extra_modules": [e["name"] for e in extras],
              "versions": {}}
    overall_pass = True
    if args.use_warm is not None:
        # Iterasi warm: percaya --use-warm (lookup & pre-iteration check milik ps-run-layer).
        full_ver = _versions_list(args.versions)[0]
        # WARM_DIR tak tepercaya / direktori keeper tak sah = container lenyap (sel stopped,
        # boot_id null) — session.json tak dibaca.
        warm = None
        if fl.warm_dir_status()[0] == "trusted" and fl.warm_entry_dir(args.use_warm) is not None:
            warm = fl.read_private_json(fl.WARM_DIR / args.use_warm / fl.WARM_SESSION)
        r = run_warm_iteration(mod_name, full_ver, fl.resolve_tag(tag_map, full_ver), usable,
                               scenarios, warm_id=args.use_warm, warm=warm,
                               requested_browsers=requested, admin_email=args.admin_email,
                               admin_password=args.admin_password,
                               startup_timeout=args.startup_timeout, op_timeout=args.timeout,
                               nav_timeout=args.nav_timeout * 1000, headed=args.headed,
                               screenshot_dir=shot_dir, scenario_notes=notes,
                               scenario_set=scenario_set)
        result["versions"][full_ver] = r
        result["pass"] = r["pass"]
        _emit(result, args.output)
        return exit_code(result)
    for full_ver in _versions_list(args.versions):
        tag = fl.resolve_tag(tag_map, full_ver)
        if args.verbose:
            print(f"versi {full_ver} -> {fl.IMAGE}:{tag} | browser tersedia: {','.join(usable) or '(none)'}",
                  file=sys.stderr)
        r = run_one_version(module_dir, mod_name, full_ver, tag, usable, scenarios,
                            requested_browsers=requested,
                            orchestrator=args.orchestrator, db_image=args.db_image,
                            ps_domain=args.ps_domain, admin_path=args.admin_path,
                            admin_email=args.admin_email, admin_password=args.admin_password,
                            startup_timeout=args.startup_timeout, op_timeout=args.timeout,
                            nav_timeout=args.nav_timeout * 1000, allow_pull=args.allow_image_pull,
                            headed=args.headed, screenshot_dir=shot_dir, scenario_notes=notes,
                            scenario_set=scenario_set, slot_cost=slot_cost, sequential_browsers=args.sequential_browsers,
                            extra_modules=extras)
        result["versions"][full_ver] = r
        overall_pass = overall_pass and r["pass"]
    result["pass"] = overall_pass  # field lama run langsung; exit code memakai State per sel

    _emit(result, args.output)
    return exit_code(result)


# Sentinel input-error (cell-contract.md > Runner > Output): sebelum exit 2 skrip ini menulisnya
# ke `-o` (galat argparse termasuk). `uv run` juga keluar 2 pada galatnya sendiri (resolve, cache,
# izin) — tanpa sentinel, ps-run-layer membaca exit 2 sebagai kegagalan infra (`crash`), bukan
# input yang ditolak.
INPUT_ERROR_SENTINEL = {"status": "input-error"}


def _output_arg(argv):
    """`-o`/`--output` dari argv mentah (parser mini; dipakai saat parser utama gagal)."""
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("-o", "--output")
    try:
        ns, _rest = p.parse_known_args(argv)
    except SystemExit:
        return None
    return ns.output


def mark_input_error(argv):
    out = _output_arg(argv)
    if not out:
        return
    try:
        Path(out).write_text(json.dumps(INPUT_ERROR_SENTINEL), encoding="utf-8")
    except OSError as e:
        print(f"peringatan: sentinel input-error tak tertulis ke {out}: {e}", file=sys.stderr)


def _entry(argv):
    """Titik masuk skrip: `--engine-worker <spec.json>` (argv[1]) = worker engine CAP-7, TANPA
    run_main_with_progress (worker tak pernah menulis DONE); selain itu run biasa. Exit 2 (return
    atau SystemExit argparse) = sentinel input-error ke `-o` dulu."""
    if len(argv) > 1 and argv[1] == WORKER_FLAG:
        if len(argv) != 3:
            print(f"error: {WORKER_FLAG} butuh tepat satu path spec.json", file=sys.stderr)
            return 2
        return worker_main(argv[2])
    try:
        rc = fl.run_main_with_progress(main)
    except SystemExit as e:
        if e.code == 2:
            mark_input_error(argv[1:])
        raise
    if rc == 2:
        mark_input_error(argv[1:])
    return rc


if __name__ == "__main__":
    sys.exit(_entry(sys.argv))
