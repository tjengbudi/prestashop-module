#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# ///
"""Jalankan SATU lapis mahal (2 flashlight / 4 e2e / 5 scenario) untuk BANYAK versi serentak.

Lapis 2 & 5 menulis satu file lapis KANONIK (atau file per-versi dgn --per-version) — bentuknya
sama persis dengan run multi-versi serial. Lapis 4 (e2e) TIDAK menulis file lapis: ia menambah
HISTORI per sel `<reports>/<module>-e2e-<ver>-<browser>.jsonl` (lihat "LAPIS E2E" di bawah).

Kenapa skrip, bukan fan-out subagent: penggabungan bukti punya satu jawaban benar, dan
"file mana yang jadi input" ditentukan sepenuhnya oleh (module, lapis, versi target) yang
sudah dipegang pemanggil. Begitu daftar input diketik model, gerbang-gerbang yang menjaga
file lapis kehilangan pijakan: skrip penggabung tak lagi tahu module/lapis/versi apa yang
seharusnya ada, jadi ia tak bisa memeriksa kesegaran, identitas, maupun kelengkapan. Skrip
ini memegang keempatnya by construction:

  - KESEGARAN — bukti diproduksi lalu ditulis oleh proses yang sama, jadi mtime file kanonik
    jujur dan gerbang mtime ps-plan-layers tetap berlaku (file hasil penggabungan terpisah
    selalu tampak lebih muda dari module, apa pun umur buktinya).
  - IDENTITAS — satu module, satu lapis, satu peta flag untuk semua anak, dan nama file
    lapis DITURUNKAN dari (folder laporan, module, lapis) alih-alih diketik: bukti tak bisa
    mendarat di file module lain atau lapis lain.
  - KELENGKAPAN — versi yang tak menghasilkan bukti DIHILANGKAN dari `versions`, tak pernah
    dikarang jadi vonis. ps-aggregate menandainya tak konklusif dan `ready` jatuh; itu
    degrade jujur, bukan kegagalan yang memblok.
  - ISOLASI — file per-versi hidup di direktori temp dan ikut terhapus, jadi tak ada artefak
    setengah jadi yang menetap di folder laporan dengan nama yang mirip bukti sah.

GABUNGAN `--layer flashlight,scenario`: Lapis 2 + 5 dalam SATU container per versi — tiap anak
`ps-flashlight-run.py --versions V -o <L2> --with-scenarios <L5>` (install, snapshot DB Lapis 5,
phpstan, penjaga residu, skenario), lalu gerbang bentuk/cap/bayangan/persist dijalankan PER LAPIS:
tiap lapis menulis file buktinya sendiri (kanonik atau `--per-version`) dgn bentuk yang sama
persis dgn `--layer flashlight` / `--layer scenario`. Module tanpa `tests/scenarios/*.json` =
Lapis 2 saja (Lapis 5 dilewati bersih, tak ada file buktinya). `--merge-only` tetap per lapis.
Exit: 2 bila salah satu lapis 2, else 1 bila salah satu 1, else 0.

SHARD LAPIS 5 (`--scenario-shards auto|N`, lapis scenario & gabungan): skenario satu versi dibagi
ke N container (default `auto` = min(psm_e2e_slots / jumlah versi, ceil(skenario / 40))). Shard
0 = anak utama versi itu (`--scenario-shard 0/N` pada flashlight gabungan, `--shard 0/N` pada
ps-scenario-run), shard 1..N-1 = anak `ps-scenario-run.py --shard k/N` dgn log
`<module>-scenario-<ver>-s<k>.progress.log`, job sama. Baris `SHARDS` di log versi menyebut log
shard (ps-watch mengikutinya). Hasil digabung (ps-scenario-run.merge_shards) SEBELUM gerbang
lapis, jadi file bukti berbentuk sama dgn run tanpa shard; shard tanpa bukti = versi itu tak
berbukti Lapis 5 (tak digabung separuh). Lebar eksekusi = --jobs x N. Di run gabungan shard 0
juga menjalankan phpstan, jadi ia melewati COMBINED_SHARD0_SKIP putaran pertama pembagian
(`k/N/h`, ps-scenario-run.shard_of) supaya semua shard selesai berdekatan.

Skrip lapisnya sendiri TIDAK disentuh: tiap anak adalah `ps-<lapis>-run.py <module>
--versions <satu>` persis di mode single-versi yang sudah teruji. Flag lapis diteruskan apa
adanya sesudah `--`, jadi flag baru di skrip lapis tak perlu didaftarkan ulang di sini.

`--config <psm-config.json>` berlaku untuk SEMUA lapis dan diteruskan apa adanya ke tiap anak
(Lapis 2/5 tak memvalidasinya). `--config`, `--browsers`, `--engines`, `--run-id`, `--slot-cost`,
`--progress-append`, `--sequential-browsers`, `--engine-worker`, `--tier`, `--scenarios`,
`--keep-warm`, `--use-warm`, `--warm-owner`, `--warm-ttl` (dan flag lain milik skrip ini, termasuk
singkatan awalan >= 4 karakter, mis. `--slo`; khusus `--tier` baru mulai `--tie`, karena `--ti`
adalah singkatan `--timeout` anak yang sah, dan `--scenarios` baru mulai `--sce`, supaya `--scr…`
tetap sampai ke `--screenshot-dir` anak) DILARANG di passthrough sesudah `--`.

Lapis 2/5 — exit 2 = error input (lapis tak paralel, flag milik skrip ini ada di passthrough,
token path belum diresolve, anak menolak inputnya, bukti tak konsisten) — bukti per-versi
dipertahankan di direktori temp yang disebut pesannya supaya kegagalan bisa didiagnosis.
exit 1 = ada versi yang gagal atau tak menghasilkan bukti. exit 0 = semua versi menghasilkan
bukti dan lolos, ATAU lapisnya memang tak tersedia (Docker absen) — degrade jujur.

LAPIS E2E (cell-contract.md > Evidence record, Runner):
  - Cakupan: TEPAT SATU dari `--cells <ver>:<browser>[+<browser>],...` atau `--versions`
    (= versi itu x SEMUA browser terkonfigurasi). Himpunan terkonfigurasi = psm_target_versions
    x psm_e2e_browsers dari `--config` (default skrip bila absen); sel di luarnya = exit 2.
    `--session <[a-z0-9]{16}>` WAJIB (dari ps-plan-layers.py --new-session). `--tier 0|1` WAJIB
    (= `e2e_tier` dari ps-plan-layers; absen atau selain `0`/`1` = exit 2) dan distempel sebagai
    bilangan bulat JSON `tier` di SETIAP rekaman yang ditulis run ini (hasil sel anak, `crash`,
    `browser-unavailable`, `no-slots`, `not-run`). `--tier` dgn `--merge-only` atau lapis lain =
    exit 2. `psm_e2e_canary` di `--config` divalidasi (normalizer ps-flashlight-run; tak sah =
    exit 2 menyebut key-nya, apa pun `psm_e2e_enabled`). `--per-version`
    atau `--jobs` (juga dgn --merge-only) = exit 2. Browser dipilih lewat `--cells`/config,
    BUKAN `--browsers` sesudah `--` (anak menerima `--engines` dari skrip ini).
  - MODE BROWSER (`psm_e2e_browser_mode` di `--config`; kosong/absen = `isolated`; selain
    `isolated`/`shared` = exit 2): `isolated` = SATU container per sel — tiap (versi, browser)
    anak satu-engine sendiri (biaya 1, tanpa `--sequential-browsers`), sel-sel serentak di bawah
    cap slot; tak ada snapshot/lock/barrier/rerun-seq, rekaman `browser_mode: isolated`, log
    kemajuan per sel `<module>-e2e-<ver>-<browser>.progress.log`. `shared` (opt-in) = satu
    container per versi, browser berbagi toko (CAP-7, aturan admisi biaya n / sekuensial di
    bawah), log per versi. Fail-fast, not-run dan no-slots berlaku per anak di kedua mode.
  - SLOT (CAP-3/CAP-7): admisi per slot SEDAEMON — N = `--slots` (override manual), else
    `psm_e2e_slots` dari `--config` (divalidasi walau --slots diberikan; kosong = default),
    else 6; bukan bilangan bulat >= 1 = exit 2. Terpakai = jumlah label `psm.slots` semua
    container running/restarting/created di daemon (satu `docker ps`, SEBELUM slots.lock;
    gagal/timeout = penuh) + klaim `slot_claims` entri registry hidup lain, atau entri mati yang
    Job ID-nya masih punya entri hidup (anaknya masih boot), dan klaim sendiri yang
    container-nya belum jalan, dibaca di bawah `<tmp>/psm-locks/slots.lock`; ditambah 1 slot
    cadangan per run hidup lain yang menunggu lebih lama (`slot_wait_since`, FIFO antar-run).
    Tiap versi antre = fase `wait-slots` di log kemajuannya (dibuka begitu run mulai; ALIVE
    menyebut isi cap; tak pernah SLOW); di dalamnya `--cleanup-orphans` jalan sebelum hitungan
    pertama lalu paling sering tiap CLEANUP_REPEAT dtk selagi masih antre (hanya yang
    pemiliknya terbukti mati). Kepala antrean (urutan tertulis) diadmisi selama muat (cell-contract.md > Parallel
    browsers > Slots): versi yang men-drive n engine berbiaya n (browser paralel dalam satu
    boot, anak TANPA `--sequential-browsers`) bila n slot bebas; selain itu, bila 1 slot bebas,
    biaya 1 dengan `--sequential-browsers` bila n > 1 (n = 1: biaya 1, tanpa flag); tak satu
    slot pun bebas = tunggu. Versi yang salah satu sel terkonfigurasinya (browser terkonfigurasi
    x versi itu) punya rekaman TERBARU ber-reason `parallel-unconfirmed` SELALU diadmisi biaya 1
    sekuensial, berapa pun slot bebas — histori dibaca SEKALI sebelum admisi; histori tak
    terbaca atau ber-ekor rusak (rekaman terbaru tak diketahui) juga dipaksa sekuensial, dengan
    satu baris log. Cap penuh selama `psm_e2e_slot_wait` menit (default 60; `--startup-timeout`
    passthrough menang, dalam detik; dihitung hanya saat tak ada anak sendiri yang jalan), atau
    `docker ps` gagal terus selama batas startup (psm_flashlight_startup_timeout, else 180 s)
    -> tiap sel yang masih antre = rekaman `inconclusive`, reason `no-slots` (`errors` = isi cap).
  - FAIL-FAST: begitu anak yang di-reap (urutan selesai) meng-append rekaman `fail`, tak ada
    versi antre yang dimulai; anak yang sedang jalan ditunggu; tiap sel yang belum dimulai =
    rekaman `not-run`, reason `fail-fast after <ver>:<browser>`. Anak exit 2 dengan sentinel
    input-error di `-o` sama, reason `input-error after <ver>` (versi itu sendiri tanpa
    rekaman); exit 2 TANPA sentinel = kegagalan `uv run` (sel diadmisi `crash`, run lanjut).
    Log versi yang tak satu sel pun
    mulai = satu baris `DONE rc=not-run <reason>`.
  - Tiap anak `ps-e2e-run.py --versions <ver> --engines <engine versi itu> --run-id <klaim>
    --progress-append --slot-cost <biaya admisi> [--sequential-browsers]` (+ `--config`), argv
    disusun SAAT admisi; klaim slot membawa biaya yang sama. Begitu anak di-reap,
    satu rekaman per sel yang diadmisi di-APPEND ke histori selnya: hasil sel anak + field
    level-versi + `session`, `source_fingerprint` (dihitung SEKALI sebelum admisi), `job_id`,
    `run_id` (= klaim), `state/conclusive/reason`, `phase_durations.wait-slots`. Sel tanpa hasil:
    `browser-unavailable` (engine di-drop probe binary), `stopped` (anak exit 143/-15) atau
    `crash`. State yang DISET anak
    dipertahankan apa adanya (tanpa derive_state): `not-run` (fail-fast antar-engine) dan
    `inconclusive` ber-reason `crash` (worker), `parallel-unconfirmed` atau `sequential-reset`;
    `errors` level-sel dua yang terakhir (sub-fase yang gagal) ditambahkan SESUDAH `errors`
    level-versi rekaman sel itu saja. Tak ada `<module>-e2e*.json`.
  - FAILED-ONLY (CAP-4, plan `e2e_scenarios: failed-only`): `--scenarios-from-failed` hanya
    lapis e2e, bukan `--merge-only`, dan `--cells`/`--versions` harus meresolusi TEPAT SATU sel
    (selain itu exit 2). Sesudah cek Docker dan sebelum admisi, histori sel itu dibaca (rekaman
    valid saja): rekaman TERBARU ber-`scenario_set: full` (boot & kesegaran apa pun) -> failed set
    (`findings[].scenario` + `inconclusive[].scenario`), diurutkan, diteruskan ke anak sebagai SATU
    token `--scenarios=<nama,...>`. Tak ada rekaman full, failed set kosong, nama ber-`,` atau
    ber-whitespace di tepi, atau histori tak terbaca -> tanpa `--scenarios` (skenario penuh), satu
    baris alasan di stderr. Anak memilih seed + `requires` + smoke dan mencap `scenario_set`
    (`partial`|`full`); runner menyalinnya apa adanya. Anak tak pernah membaca histori.
  - WARM (CAP-5, cell-contract.md > Warm container; interaktif saja, plan `e2e_warm: true`):
    `--warm` hanya lapis e2e, TEPAT SATU sel, bukan `--merge-only` (selain itu exit 2);
    `psm_e2e_warm_ttl` (menit idle keeper, kosong = 60) divalidasi di SETIAP run e2e non-merge.
    Owner keeper = `--session`. Di wait-slots pertama: cleanup-orphans, lalu TEARDOWN (ALIVE
    `stopping keepers`): run tanpa `--warm` menghentikan keeper owner ini untuk module ini (semua
    versi), run `--warm` yang versi lain — lalu lookup `<tmp>/psm-warm-<euid>/<warm-id>/` (session.json,
    else `starting`) atas (realpath module, V, owner). Tak ada keeper = kind `keeper`: diadmisi
    biaya 1, lookup diulang di bawah slots.lock, lalu keeper `ps-e2e-run.py --keep-warm --job-id
    <warm-id> --run-id <klaim> --slot-cost 1 --warm-ttl <ttl> --warm-owner <session> -o
    <tmp>/psm-warm-<euid>/<warm-id>.result.json` (passthrough + --config) di-spawn sesi baru, lalu fase
    `keeper-wait` (ALIVE menyebut `<reports>/<warm-id>.progress.log`) sampai session.json ada.
    Keeper hidup = kind `attach` (tanpa admisi; masih `starting` = keeper-wait dulu). Attach =
    flock non-blocking `lease`, pre-iteration check (keeper hidup, container healthy, tag, nilai
    DIMINTA orchestrator/ps_domain/db_image/admin_path = `warm_requested` ps-e2e-run, module,
    versi, inode module), lalu anak `--use-warm <warm-id>` (RUN_ID baru, tanpa --slot-cost)
    selama lease dipegang. Job ID run ini & warm Job ID dicetak di SATU baris log (stderr).
    Fallback dingin (lease sibuk, keeper-gone/-dead/-foreign/-stopped, mismatch [keeper
    dihentikan], warm-dir-untrusted, warm-error/lease-error [health container `unknown` / daemon
    tak terjangkau: keeper dibiarkan]) = diantre ulang dgn admisi normal (`wait-slots#2`,
    rekaman `boot: cold`). Keeper keluar sebelum session.json = rekaman `inconclusive`
    `keeper-start` (errors/boot_phases dari `-o`; rc 143/-15/137/-9 = dihentikan pihak lain:
    tanpa rekaman, fallback; rc bukan-nol tanpa berkas `-o` = keeper-gone, fallback; rc 2 =
    exit 2). Stop run saat keeper-wait = rekaman `stopped` lalu keeper dihentikan (terbatas
    WARM_STOP_BOUND, di bawah tenggat --stop-job); run yang meledak menghentikan keeper yang ia
    telurkan selama belum ada session.json. Reset gagal (`warm-reset`) / iterasi hilang = keeper dihentikan (kecuali run ini
    sendiri sedang dihentikan). Rekaman iterasi run yang menelurkan keeper membawa `keeper_boot`;
    `phase_durations` sel memuat `keeper-wait` bila fase itu jalan. Bukti warm TAK PERNAH
    gate-grade. Hentikan keeper: `ps-flashlight-run.py --stop-job <warm-id>`.
  - SPLIT CELLS (ps-e2e-parts.py; `psm_e2e_shards` or `--scenario-shards`, `auto` by default;
    `isolated` mode, not with `--warm`/`--headed`): a long cell runs in several containers, each a
    child of its own (claim, slot, `-o`, log `<module>-e2e-<ver>-<browser>-s<k>.progress.log`) that
    gets its share as `--scenarios=`. Every share is closed under `requires`; a spec without the
    key takes everything before it along. The cell's log opens with `SHARDS`, so ps-watch follows
    the others. One record per cell (`shards` lists the parts). A part without a result makes the
    cell inconclusive, or `fail` + `partial` when another part has a finding. A started cell runs
    all its parts: fail-fast skips only cells of which nothing started, and `no-slots` waits
    E2E_SHARD_WAIT instead of the startup limit.
  - PARTIAL RERUN (`--scenario-reuse`, plan `e2e_scenario_reuse`): only `tests/e2e/*.json` changed
    since the newest full cold record of a cell -> the child drives the changed specs, the ones
    that failed, their dependents and prerequisites; the other results come from that record
    (`scenario_reuse` in the new one). Otherwise every spec runs (reason on stderr). Such a record
    never counts for a release (ps-plan-layers.release_view).
  - Baris terakhir stdout: satu JSON `{"e2e_status": "ran"|"skipped", "reason",
    "appended": ["<ver>:<browser>", ...], "cells": {"<ver>:<browser>": {"state", "reason",
    "history"}}, "source_fingerprint"}` — dicetak di setiap exit kecuali error input pra-spawn
    dan stop. `cells` = vonis rekaman run INI per sel + path histori .jsonl-nya (satu-satunya
    bukti; file `<module>-e2e-*.json` lain bukan bukti).
  - exit 3 = ada rekaman `fail`; 1 = ada rekaman inconclusive/not-run/no-slots; 0 = semua
    pass, atau `skipped` (Docker absen / anak melaporkan skipped, tanpa `fail`); 2 = error
    input (sebelum spawn, tanpa baris output) ATAU anak exit 2 ber-sentinel (sel antre not-run,
    baris output `ran`); 143 = dihentikan `--stop-job` (rekaman yang sudah di-append tetap; sel
    diadmisi yang anaknya belum di-reap = rekaman `stopped`, ditulis tanpa menunggu anak; tanpa
    baris output).
  - `--merge-only --layer e2e` (hanya `--module`, `--reports-dir`, `--config`) menulis TAMPILAN
    laporan `<module>-e2e.json` = {module, view: true, cells: {ver: {browser: rekaman terbaru|null}}}
    — bukan bukti; plan & agregat membaca histori.

Contoh:
  uv run scripts/ps-run-layer.py --layer e2e --module modules/mymod --session <token> \\
      --tier 1 --cells 1.7.8:chromium+firefox,9.1:firefox --reports-dir reports \\
      --config reports/psm-config.json -- --tag-map 1.7.8=1.7.8.11,8.1=8.1.6-nginx,9.1=9.1.5-nginx,9.2=9.2.1-nginx
  uv run scripts/ps-run-layer.py --layer e2e --module modules/mymod --session <token> \\
      --tier 0 --cells 9.1:chromium --warm --reports-dir reports --config reports/psm-config.json
  uv run scripts/ps-run-layer.py --layer flashlight --module modules/mymod \\
      --versions 9.1 --reports-dir reports --config reports/psm-config.json
"""
import argparse
import contextlib
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent

# Lapis yang memang dijalankan per versi. static murah dan sekali jalan di orkestrator;
# adversarial adalah judgment satu reviewer atas seluruh cakupan — memaralelkan keduanya
# bukan optimasi, dan file-nya tak berbentuk {versi: {...}} yang bisa disatukan.
PARALLEL_LAYERS = {"flashlight": "ps-flashlight-run.py", "e2e": "ps-e2e-run.py",
                   "scenario": "ps-scenario-run.py"}
# Lapis 2 + Lapis 5 dalam SATU container per versi (anak ps-flashlight-run `--with-scenarios`):
# keduanya boot & install module yang sama dan basi bersama (fingerprint "layers" yang sama),
# jadi menggabungkannya menghemat satu boot + install per versi. Tiap lapis tetap menulis file
# buktinya sendiri dgn bentuk tak berubah. Module tanpa tests/scenarios/*.json -> Lapis 2 saja.
COMBINED_LAYER = "flashlight,scenario"
COMBINED_LAYERS = ("flashlight", "scenario")
COMBINED_JOB_LABEL = "fl-scenario"   # segmen lapis Job ID (<= 12 karakter, make_job_id)
WITH_SCENARIOS_FLAG = "--with-scenarios"
# Lapis 5 dibagi ke beberapa container per versi (ps-scenario-run.merge_shards). Skenario saling
# terisolasi, jadi pembagian tak mengubah vonis — hanya waktu tunggu: bankwire 9.1 (185 skenario
# x ~20 dtk) = 60 menit dalam satu container vs ~45 dtk boot + install + snapshot per container
# tambahan. `auto` = min(anggaran slot / versi, ceil(skenario / SCENARIO_SHARD_MIN)).
SCENARIO_SHARDS_FLAG = "--scenario-shards"
SCENARIO_SHARD_FLAG = "--scenario-shard"   # = ps-flashlight-run SCENARIO_SHARD_FLAG (shard 0)
SCENARIO_CHILD_SHARD_FLAG = "--shard"      # = ps-scenario-run --shard (shard 1..N-1)
SCENARIO_SHARD_MIN = 40  # skenario minimum per shard: di bawahnya boot tambahan tak sepadan
# Run Lapis 5 sebagian (run-phases.md > Pakai ulang per skenario): bila sejak bukti lama hanya spec
# tests/scenarios/*.json yang berubah, hanya spec berubah/baru + yang dulu tak lulus dijalankan;
# hasil lama lainnya digabung ke bukti baru (ps-scenario-run.merge_reused) sebelum dicap.
SCENARIO_REUSE_FLAG = "--scenario-reuse"
SCENARIO_ONLY_FLAG = "--scenario-only-file"   # = ps-flashlight-run (anak gabungan)
SCENARIO_CHILD_ONLY_FLAG = "--only-file"      # = ps-scenario-run
# Run gabungan: container shard 0 juga menjalankan phpstan (bankwire 9.1 ~25 dtk ≈ 1-2 skenario),
# jadi ia melewati sekian putaran pertama pembagian (ps-scenario-run.shard_of) — semua shard
# selesai berdekatan alih-alih shard 0 tertinggal ~1 menit.
COMBINED_SHARD0_SKIP = 2
# Flag passthrough yang dikenal ps-scenario-run — run gabungan meneruskan passthrough
# flashlight ke container shard Lapis 5 hanya lewat saringan ini (flag milik Lapis 2 saja akan
# membuat argparse ps-scenario-run menolak anaknya).
SCENARIO_PASSTHROUGH = ("--tag-map", "--extra-tag-map", "--orchestrator", "--db-image",
                        "--ps-domain", "--startup-timeout", "--timeout", "--allow-image-pull",
                        "--config", "--slow-after")
SCENARIO_VALUELESS = ("--allow-image-pull",)
SERIAL_LAYERS = {
    "static": "lapis static murah dan dijalankan sekali di orkestrator untuk semua versi",
    "adversarial": "lapis adversarial adalah satu reviewer atas seluruh cakupan, bukan per versi",
}

# Flag yang dimiliki skrip ini. Diteruskan lagi lewat passthrough = dua sumber kebenaran
# untuk hal yang sama, dan anak akan menimpa apa yang sudah dijamin di sini.
# `--cleanup-orphans` bukan milik skrip ini tapi MENGGANTI pekerjaan anak: tiap anak akan
# menjalankan pembersihan destruktif alih-alih memvalidasi, lalu keluar 0 — dan operator cuma
# diberitahu "versi tak berbukti", tak pernah bahwa mode lain yang jalan.
# `--config`, `--browsers`, `--engines`: ps-run-layer meneruskan `--config` sendiri ke tiap anak
# dan memilih engine tiap versi (`--engines`) dari `--cells`/config — salinan di passthrough
# akan diam-diam mengganti himpunan yang di-drive di bawah himpunan yang dicatat di histori.
# `--run-id`, `--slot-cost`, `--progress-append`, `--sequential-browsers`: diset skrip ini pada
# tiap anak E2E (klaim slot, biaya, log wait-slots, mode sekuensial) — salinan di passthrough
# memalsukan klaim/biaya yang dihitung seluruh daemon.
# `--engine-worker`: mode internal anak (subproses per engine milik proses versi, CAP-7) —
# dari passthrough ia akan menjalankan anak sebagai worker tanpa spec, bukan sebagai versi.
# `--tier`: distempel skrip ini di tiap rekaman histori; anak tak mengenalnya, jadi salinan di
# passthrough hanya bisa jadi salah ketik yang menyesatkan pembaca log.
# `--scenarios`: seed failed-only diset skrip ini dari histori sel (`--scenarios-from-failed`,
# CAP-4) — salinan di passthrough akan menyempitkan run tanpa jejak di sisi runner.
# `--keep-warm`, `--use-warm`, `--warm-owner`, `--warm-ttl`: flag warm (CAP-5) yang diset skrip ini
# SAJA (`--warm`) — dari passthrough ia akan menjadikan anak keeper/iterasi tanpa lookup, lease,
# maupun pre-iteration check (satu-satunya penjaga identitas container warm).
RESERVED_PASSTHROUGH = ("--versions", "-o", "--output", "--cleanup-orphans", "--progress-file",
                        "--job-id", "--stop-job", "--list-jobs", "--config", "--browsers",
                        "--engines", "--run-id", "--slot-cost", "--progress-append",
                        "--sequential-browsers", "--engine-worker", "--tier", "--scenarios",
                        "--keep-warm", "--use-warm", "--warm-owner", "--warm-ttl",
                        WITH_SCENARIOS_FLAG, SCENARIO_SHARD_FLAG, SCENARIO_CHILD_SHARD_FLAG,
                        SCENARIO_ONLY_FLAG, SCENARIO_CHILD_ONLY_FLAG, SCENARIO_REUSE_FLAG)
# Panjang singkatan awalan MINIMUM per flag reserved (default 4, mis. `--co`). `--tier` baru
# tertangkap mulai `--tie`: `--ti` adalah singkatan `--timeout` milik anak yang sah dan harus
# tetap sampai ke anak. `--scenarios` baru mulai `--sce`, supaya `--scr…` tetap sampai ke
# `--screenshot-dir` anak.
RESERVED_MIN_PREFIX = {"--tier": len("--tie"), "--scenarios": len("--sce"),
                       SCENARIO_CHILD_SHARD_FLAG: len("--sha"),
                       SCENARIO_SHARD_FLAG: len("--scenario-"),
                       SCENARIO_ONLY_FLAG: len("--scenario-"),
                       SCENARIO_REUSE_FLAG: len("--scenario-")}

DEFAULT_JOBS = 3  # Lapis 2/5: tiap job mem-boot container PS + DB
# Lapis 4: admisi per SLOT sedaemon (cell-contract.md > Config keys > psm_e2e_slots), bukan
# --jobs. Default dikunci ke PSM_DEFAULTS resolver lewat test drift.
DEFAULT_E2E_SLOTS = 6
SLOT_POLL = 5  # detik antar-pass admisi bila tak ada anak yang selesai
CLEANUP_REPEAT = 300  # cleanup-orphans diulang paling sering tiap ini selagi versi antre (B1)
# Keeper warm (CAP-5, cell-contract.md > Config keys > psm_e2e_warm_ttl): menit idle sebelum
# keeper membongkar dirinya. Default dikunci ke PSM_DEFAULTS resolver lewat test drift.
DEFAULT_E2E_WARM_TTL = 60
# Mode browser Lapis 4 (cell-contract.md > Runner > Browser mode, disetujui Budi 2026-12-13):
# `isolated` (default) = SATU container per sel (versi, browser) — tiap sel anak satu-engine
# sendiri, berbiaya 1 slot, sel-sel jalan serentak di bawah cap slot; tanpa snapshot/lock/
# barrier/rerun-seq. `shared` (opt-in) = mode CAP-7 lama: satu container per versi, browser
# paralel (atau berurutan) di dalamnya + konfirmasi sekuensial. Default dikunci ke PSM_DEFAULTS
# resolver lewat test drift.
# Containers per E2E cell (ps-e2e-parts.pick_split): `auto` or a whole number >= 1; 1 = one container.
E2E_SHARDS_KEY = "psm_e2e_shards"
# A cell that has started keeps waiting for slots for its other shards this long (seconds): giving
# up after the usual startup limit would throw away the shards that already ran.
E2E_SHARD_WAIT = 3600
# Minutes a queued cell waits while other runs hold every slot. A full browser run keeps its slots
# for 25-45 minutes, so the startup limit of 180 s that used to apply here ended 20 runs as
# `no-slots` in two days (carousel and prestawp, 2026-12-31 / 2027-01-01, several worktrees).
SLOT_WAIT_KEY = "psm_e2e_slot_wait"
DEFAULT_E2E_SLOT_WAIT = 60
BROWSER_MODE_KEY = "psm_e2e_browser_mode"
E2E_BROWSER_MODES = ("isolated", "shared")
DEFAULT_E2E_BROWSER_MODE = "isolated"
ISOLATED_MODE = "isolated"  # nilai `browser_mode` rekaman sel yang di-drive di container sendiri
KEEPER_WAIT_TICK = 1.0   # detik antar-cek fase keeper-wait (<= 1 s; test mengecilkannya)
WARM_STOP_SETTLE = 2.0   # detik menunggu Event stop run sebelum rc STOPPED iterasi = Iteration lost
# Keeper stop di jalur stop/crash run ini sendiri: dibatasi jauh di bawah fl.JOB_STOP_GRACE
# (--stop-job luar men-SIGKILL runner sesudah tenggat itu): SIGTERM, tunggu <= WARM_STOP_BOUND,
# SIGKILL bila masih hidup, lalu fl.stop_job ber-grace WARM_STOP_JOB_GRACE (hapus container).
WARM_STOP_BOUND = 10.0
WARM_STOP_JOB_GRACE = 5

# --- Penggabungan bukti per-versi ---------------------------------------------------------
# Aturannya tinggal di sini, bersama satu-satunya yang menggabungkan. Sebelumnya ia CLI
# tersendiri yang menerima daftar file yang diketik model; bentuk itu melucuti tiap gerbang
# yang menjaga file lapis (penggabung yang cuma diberi path tak tahu module/lapis/versi apa
# yang seharusnya ada) dan file kanonik hasilnya selalu ber-mtime baru, yang membatalkan
# gerbang kesegaran ps-plan-layers atas bukti selama apa pun.
_AND_KEYS = ("pass",)                                    # AND: lolos hanya bila semua lolos
_OR_KEYS = ("e2e_available", "docker_available")         # OR: lapis tersedia bila ADA yang bisa
_PREFER_RAN_KEYS = ("status",)                           # "ran" bila ada satu pun yang jalan
# UNION: kunci yang SAH berbeda antar invokasi orkestrator, jadi konflik skalar salah alamat.
# `screenshot_dir` distempel run-<ts> BARU tiap invokasi (ps-e2e-run.run_shot_dir), dan alur
# terdokumentasi mengonvergensikan versi SATU PER SATU — jadi N versi = N invokasi = N stempel,
# lalu --merge-only meledak exit 2 atas bukti yang justru sehat, tanpa input yang bisa diperbaiki.
# Dikumpulkan jadi daftar: tiap folder run tetap terjangkau peninjau visual, nol yang dibuang.
_UNION_KEYS = ("screenshot_dir",)

_agg = None
_e2e = None


def _sibling(name, modname):
    """Muat skrip sibling by-path lewat pemuat milik ps-aggregate (satu pemilik aturannya)."""
    global _agg
    if _agg is None:
        import importlib.util
        path = _HERE / "ps-aggregate.py"
        try:
            spec = importlib.util.spec_from_file_location("ps_aggregate", path)
            if not (spec and spec.loader):
                raise ImportError(f"spec tak terbentuk untuk {path}")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _agg = mod
        except (OSError, ImportError, SyntaxError) as e:
            print(f"error: skrip sibling tak bisa dimuat: {path.name} ({e})", file=sys.stderr)
            print("skrip psm-validate saling bergantung — salin folder scripts/ utuh", file=sys.stderr)
            sys.exit(2)
    if name == "ps-aggregate.py":
        return _agg
    return _agg.load_sibling(_HERE / name, modname)


def aggregate():
    return _sibling("ps-aggregate.py", "ps_aggregate")


def plan_layers():
    """ps-plan-layers milik ps-aggregate (satu salinan: fingerprint, histori, aturan State)."""
    agg = aggregate()
    pl = getattr(agg, "pl", None)
    if pl is None:
        pl = _sibling("ps-plan-layers.py", "ps_plan_layers")
        agg.pl = pl
    return pl


def flashlight():
    """ps-flashlight-run yang SAMA dengan milik ps-plan-layers — satu salinan per proses, jadi
    stub test (mis. docker_available) dan JobStopped berlaku di semua jalur."""
    return plan_layers().fl


def _canon(v):
    """Representasi kanonik untuk perbandingan kesetaraan (urut kunci stabil)."""
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def merge_versions_field(payloads):
    """Union `versions` lintas payload. Versi bertumpuk dengan isi BEDA = konflik (raise).

    Urutan kunci mengikuti kemunculan pertama supaya output deterministik. Payload tanpa
    `versions` (lapis skipped, mis. Docker absen) tak menyumbang versi — sah, bukan error.
    """
    merged, order = {}, []
    for idx, p in enumerate(payloads):
        versions = p.get("versions")
        if versions is None:
            continue
        if not isinstance(versions, dict):
            raise ValueError(f"input[{idx}]: 'versions' bertipe {type(versions).__name__}, "
                             "harus object {versi: {...}}")
        for ver, entry in versions.items():
            if ver in merged:
                if _canon(merged[ver]) != _canon(entry):
                    raise ValueError(
                        f"versi '{ver}' muncul di >1 bukti dengan isi BERBEDA — bukti tak "
                        "konsisten (dua run atas core/kode beda?); jalankan ulang versi itu "
                        "sekali, jangan gabungkan dua vonis yang bertentangan")
                continue  # duplikat identik: sah, pertahankan
            merged[ver] = entry
            order.append(ver)
    return {k: merged[k] for k in order}


def merge_toplevel(payloads, merged_versions):
    """Rekonsiliasi kunci top-level (selain `versions`) jadi satu dict deterministik."""
    out = {}
    keys = []
    for p in payloads:
        for k in p:
            if k != "versions" and k not in keys:
                keys.append(k)
    for k in keys:
        present = [p[k] for p in payloads if k in p]
        if not present:
            continue
        if k in _AND_KEYS:
            out[k] = all(bool(v) for v in present)
        elif k in _OR_KEYS:
            out[k] = any(bool(v) for v in present)
        elif k in _PREFER_RAN_KEYS:
            out[k] = "ran" if any(v == "ran" for v in present) else present[0]
        elif k in _UNION_KEYS:
            seen, acc = set(), []
            for v in present:
                for item in (v if isinstance(v, list) else [v]):
                    if item is None:
                        continue
                    c = _canon(item)
                    if c not in seen:
                        seen.add(c)
                        acc.append(item)
            out[k] = acc
        elif any(isinstance(v, list) for v in present):
            seen, acc = set(), []
            for v in present:
                for item in (v if isinstance(v, list) else [v]):
                    c = _canon(item)
                    if c not in seen:
                        seen.add(c)
                        acc.append(item)
            out[k] = acc
        else:
            # Skalar. null = tak dilaporkan (dilewati). Dua nilai berbeda = dua klaim yang
            # bertentangan tentang run yang sama; memilih salah satunya diam-diam membuang
            # yang lain, dan untuk kunci seperti screenshot_dir yang dibuang itu adalah letak
            # bukti yang justru disuruh ditinjau vonis.
            vals, seen = [], set()
            for v in present:
                if v is None:
                    continue
                c = _canon(v)
                if c not in seen:
                    seen.add(c)
                    vals.append(v)
            if len(vals) > 1:
                raise ValueError(
                    f"kunci top-level '{k}' berbeda antar bukti versi: {vals!r} — bukti tak "
                    "konsisten; semuanya mestinya berasal dari satu run atas satu module "
                    "dengan setelan yang sama")
            out[k] = vals[0] if vals else None
    out["versions"] = merged_versions
    return out


def e2e_module():
    global _e2e
    if _e2e is None:
        _e2e = _sibling("ps-e2e-run.py", "ps_e2e_run")
    return _e2e


def parse_versions(raw):
    """Daftar versi target, urut kemunculan & tanpa duplikat. Himpunan kosong = error input.

    Dedup bukan kosmetik: dua entri versi yang sama berarti dua anak menulis file bukti yang
    sama DAN mem-boot container ber-nama proyek yang sama secara serentak.
    """
    out = []
    for v in (raw or "").split(","):
        v = v.strip()
        if v and v not in out:
            out.append(v)
    return out


def reserved_in_passthrough(extra):
    """Flag milik skrip ini yang muncul di passthrough — pelanggaran, bukan preferensi.

    Anak menerima --versions dan -o dari skrip ini; meneruskannya lagi berarti versi yang
    dijalankan atau tempat bukti ditulis tak lagi bisa dipastikan siapa yang menentukan.
    Bentuk yang harus tertangkap bukan cuma `--versions x` — argparse anak juga menerima
    `-o/path` yang menempel, `--output=path`, dan singkatan awalan (`--version`, `--outp`).
    Yang menempel adalah yang paling berbahaya: ia pernah lolos gerbang lalu MENIMPA file
    lapis lain di folder laporan.
    """
    hits = []
    for tok in extra:
        head = tok.split("=", 1)[0]
        if head in RESERVED_PASSTHROUGH:
            hits.append(head)
        elif tok.startswith("-o") and len(tok) > 2 and not tok.startswith("--"):
            hits.append("-o")  # bentuk menempel: -o/path/file.json
        elif head.startswith("--") and len(head) >= 4:
            # Seluruh tuple, bukan daftar tangan: tiap flag milik skrip ini juga terjangkau
            # lewat singkatan awalan yang argparse anak terima (`--conf`, `--brow`, `--eng`).
            for full in RESERVED_PASSTHROUGH:
                if (full.startswith("--") and full.startswith(head)
                        and len(head) >= RESERVED_MIN_PREFIX.get(full, 4)):
                    hits.append(full)
                    break
    return hits


def split_screenshot_dir(extra):
    """Angkat `--screenshot-dir <base>` keluar dari passthrough. Return (sisa, base|None).

    Folder screenshot harus SATU untuk seluruh run: tiap anak yang menstempel folder run-nya
    sendiri akan memecah bukti visual jadi N folder, dan hanya satu yang sampai ke vonis.
    """
    rest, base = [], None
    i = 0
    while i < len(extra):
        tok = extra[i]
        head = tok.split("=", 1)[0]
        # argparse anak juga menerima singkatan awalan (`--screenshot-d`, `--screen`); yang
        # lolos dari sini melewati stempel run & gerbang path-di-dalam-module. Ambang 4 karakter
        # sama dgn reserved_in_passthrough.
        if len(head) >= 4 and "--screenshot-dir".startswith(head) and head.startswith("--"):
            if "=" in tok:
                base = tok.split("=", 1)[1]
                i += 1
                continue
            if i + 1 < len(extra):
                base = extra[i + 1]
                i += 2
                continue
        rest.append(tok)
        i += 1
    return rest, base


def layer_file(reports_dir, module_path, layer):
    """Path file lapis kanonik — DITURUNKAN dari (folder laporan, module, lapis).

    Dulu ini argumen `-o` yang diketik pemanggil, tak terikat ke `--module` maupun `--layer`.
    Akibatnya bukti module A bisa mendarat di `<module-B>-e2e.json`, atau bukti e2e di file
    flashlight, tanpa satu pun gerbang menyadarinya: ps-plan-layers lalu melewati lapis mahal
    untuk module B dan ps-aggregate mengkredit vonis module A kepadanya. Nama yang diturunkan
    membuat kelas itu tak punya permukaan.
    """
    return str(Path(reports_dir) / f"{Path(module_path).resolve().name}-{layer}.json")


def per_version_file(reports_dir, module_path, layer, ver):
    """Path file lapis PER-VERSI — `<reports>/<module>-<lapis>-<versi>.json`, DITURUNKAN.

    Cermin per_version_path di ps-plan-layers (pembacanya). Sama seperti layer_file, nama tak
    bisa diketik pemanggil: bukti versi V tak bisa mendarat di file versi/lapis/module lain.
    Segmen versi selalu ada, jadi tak pernah bentrok dgn nama kanonik `<module>-<lapis>.json`.
    """
    return str(Path(reports_dir) / f"{Path(module_path).resolve().name}-{layer}-{ver}.json")


def progress_file(reports_dir, module_path, layer, ver):
    """Path log kemajuan anak — `<reports>/<module>-<lapis>-<versi>.progress.log`, DITURUNKAN.

    Bukti anak mendarat di folder temp, tapi log kemajuan harus terlihat pemanggil SELAMA run
    (untuk memantau macet), jadi ia ditulis di reports dir dengan nama yang bisa ditebak.
    Akhiran `.progress.log` tak pernah dibaca agregat/plan sebagai file lapis.
    """
    return str(Path(reports_dir) / f"{Path(module_path).resolve().name}-{layer}-{ver}.progress.log")


def e2e_progress_file(reports_dir, module_path, ver, engine=None):
    """Log kemajuan unit Lapis 4: per versi (`<module>-e2e-<ver>.progress.log`, mode `shared`)
    atau per SEL (`<module>-e2e-<ver>-<engine>.progress.log`, mode `isolated` — dua container
    satu versi tak berbagi log; tak bentrok dgn histori `.jsonl` maupun nama per-versi)."""
    return progress_file(reports_dir, module_path, "e2e", f"{ver}-{engine}" if engine else ver)


def plan_children(script, module_path, versions, out_dir, extra, progress=None, job_id=None):
    """(versi, cmd, out_path) untuk tiap versi. Murni — bisa diuji tanpa men-spawn apa pun.

    `progress` = (reports_dir, layer) → tiap anak diberi `--progress-file` turunan.
    `job_id` → SEMUA anak berbagi satu job, supaya `--stop-job` menghentikan seluruh
    pemanggilan ini (dan hanya ini)."""
    plan = []
    for ver in versions:
        out = str(Path(out_dir) / f"{ver}.json")
        cmd = ["uv", "run", str(script), str(module_path),
               "--versions", ver, "-o", out, *extra]
        if progress:
            cmd += ["--progress-file", progress_file(progress[0], module_path, progress[1], ver)]
        if job_id:
            cmd += ["--job-id", job_id]
        plan.append((ver, cmd, out))
    return plan


# --- Anak `uv run` yang sedang jalan (dihentikan saat run ini stop / crash) -----------------
# `--stop-job` hanya menjangkau proses yang SUDAH terdaftar di registry job. Anak yang masih di
# `uv` env sync (atau sebelum job_register) belum terdaftar: tanpa pelacak ini ia lolos, lalu
# menjalankan lapis penuh sebagai yatim sesudah run-nya dihentikan. `uv run` men-spawn
# interpreter sebagai anaknya dan meneruskan SIGTERM ke sana; uv yang masih sync mati oleh
# SIGTERM sebelum interpreter lahir. SIGTERM kedua ke anak yang sudah disinyal --stop-job
# diabaikan (fl._on_sigterm memasang SIG_IGN), jadi pembongkarannya tak terputus.
_CHILDREN = {"procs": set(), "stopping": False}
_CHILDREN_LOCK = threading.Lock()
CHILD_STOP_WAIT = 45.0   # detik menunggu anak yang disinyal keluar (< fl.JOB_STOP_GRACE = 60)


def children_reset():
    """Awal tiap run: lupakan status `stopping` run sebelumnya di proses yang sama (test)."""
    with _CHILDREN_LOCK:
        _CHILDREN["stopping"] = False


def stop_children(log=None):
    """SIGTERM ke tiap anak `_spawn` yang masih jalan; sesudahnya `_spawn` tak menelurkan anak
    baru (rc -15 = dihentikan). Return jumlah anak yang disinyal."""
    with _CHILDREN_LOCK:
        _CHILDREN["stopping"] = True
        live = [p for p in _CHILDREN["procs"] if p.poll() is None]
    sent = 0
    for proc in live:
        try:
            proc.send_signal(signal.SIGTERM)
            sent += 1
        except OSError:
            pass
    if sent and log:
        log(f"menghentikan {sent} anak yang masih jalan (SIGTERM lewat uv run)")
    return sent


def wait_children(timeout=CHILD_STOP_WAIT):
    """Tunggu anak `_spawn` keluar, paling lama `timeout` detik. Return jumlah yang masih hidup."""
    deadline = time.monotonic() + timeout
    while True:
        with _CHILDREN_LOCK:
            live = [p for p in _CHILDREN["procs"] if p.poll() is None]
        if not live or time.monotonic() >= deadline:
            return len(live)
        time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))


def _stop_children_on(exc, log=None):
    """Jalur stop/crash: hentikan anak, KECUALI KeyboardInterrupt — Ctrl-C terminal sudah
    mengirim SIGINT ke seluruh process group (anak ikut) dan SIGTERM susulan akan memutus
    pembongkaran yang sedang mereka jalankan."""
    if isinstance(exc, KeyboardInterrupt):
        with _CHILDREN_LOCK:
            _CHILDREN["stopping"] = True
        return 0
    return stop_children(log)


def _spawn(cmd):
    """Runner nyata: jalankan anak, kembalikan exit code-nya. Diganti test lewat injeksi.

    stdout anak dialihkan ke stderr: bukti anak ditulis ke `-o`, dan stdout skrip ini memikul
    baris output JSON Lapis 4 yang dibaca orkestrator. Anak dilacak di _CHILDREN selama hidup;
    Popen di bawah kunci yang sama dgn stop_children, jadi tak ada anak yang lahir sesudah stop."""
    try:
        out = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):
        out = None
    with _CHILDREN_LOCK:
        if _CHILDREN["stopping"]:
            return -int(signal.SIGTERM)  # STOPPED_CODES: run ini sedang berhenti, anak tak dimulai
        proc = subprocess.Popen(cmd, stdout=out)
        _CHILDREN["procs"].add(proc)
    try:
        return proc.wait()
    finally:
        with _CHILDREN_LOCK:
            _CHILDREN["procs"].discard(proc)


def execute(plan, jobs, runner=None, log=None):
    """Jalankan tiap anak (paling banyak `jobs` serentak). Return {versi: exit_code}.

    Anak adalah proses OS terpisah, jadi thread di sini hanya menunggu I/O — dan Playwright
    sync yang tak thread-safe tetap sendirian di prosesnya masing-masing.
    """
    runner = runner or _spawn  # diikat saat panggil, bukan saat def, supaya bisa diinjeksi test
    width = max(1, min(jobs, len(plan)))
    codes = {}
    children_reset()
    with ThreadPoolExecutor(max_workers=width) as ex:
        futures = {ex.submit(runner, cmd): ver for ver, cmd, _ in plan}
        try:
            for fut, ver in futures.items():
                try:
                    codes[ver] = fut.result()
                except Exception as e:  # runner meledak = versi itu tak berbukti, bukan vonis
                    codes[ver] = None
                    if log:
                        log(f"versi {ver}: runner gagal ({e})")
        except BaseException as e:
            # JobStopped / crash: anak yang belum terdaftar (uv sync) tak dijangkau --stop-job;
            # versi antre tak dimulai. `with` lalu menunggu anak yang sedang membongkar diri.
            _stop_children_on(e, log or (lambda m: print(m, file=sys.stderr)))
            raise
    return codes


def collect(plan, codes):
    """Baca bukti tiap anak. Return (payloads, missing, rejected).

    `missing` = versi tanpa bukti yang bisa dipercaya (anak mati, file tak ada, JSON rusak).
    `rejected` = anak menolak inputnya (exit 2) atau melaporkan versi di luar yang diminta —
    itu error input, bukan vonis, dan tak boleh dibungkus jadi "versi gagal".
    """
    pairs, missing, rejected = [], [], []
    for ver, _cmd, out in plan:
        code = codes.get(ver)
        if code == 2:
            rejected.append((ver, "anak menolak input (exit 2) — baca stderr-nya"))
            continue
        try:
            payload = json.loads(Path(out).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            missing.append(ver)
            continue
        if not isinstance(payload, dict):
            missing.append(ver)
            continue
        got = payload.get("versions")
        if isinstance(got, dict):
            stray = sorted(set(got) - {ver})
            if stray:
                rejected.append((ver, f"anak melaporkan versi di luar yang diminta: {stray}"))
                continue
        # Payload tanpa entri untuk versinya sendiri = tak ada bukti per-versi. Bentuk ini
        # NYATA di produksi: anak yang tak menemukan Docker/Playwright mengemit
        # {"status": "skipped", "versions": {}} lalu exit 0. Kalau ini dianggap sukses, versi
        # itu lenyap dari file kanonik tanpa sepatah kata pun sementara file yang sama tetap
        # berkata "ran"/pass — vonis yang isinya membantah dirinya sendiri.
        if not (got or {}):
            missing.append(ver)
            pairs.append((ver, payload))  # tetap dipakai: ia membawa alasan skip-nya
            continue
        pairs.append((ver, payload))
    return pairs, missing, rejected


def merge_only(reports_dir, module_path, layer, versions, log):
    """Sweep rilis: satukan file per-versi persisten jadi kanonik, TANPA menjalankan lapis.

    Input tiap versi = `<reports>/<module>-<lapis>-<versi>.json` (nama DITURUNKAN, sama seperti
    yang ditulis mode --per-version) — bukan daftar yang diketik, jadi gerbang identitas berlaku.
    Versi tanpa file per-versi DIHILANGKAN (degrade jujur; agregat menandainya tak konklusif,
    ready jatuh), bukan dikarang jadi vonis. mtime kanonik = mtime bukti TERTUA supaya kanonik tak
    pernah tampak lebih segar dari bukti terbasi yang menyusunnya — gerbang kesegaran ps-plan-layers
    tetap menyala bila source diedit sesudah salah satu versi dikonvergensi.
    """
    agg = aggregate()
    ss = agg.load_sibling(_HERE / "ps-static-scan.py", "ps_static_scan")
    bad = ss.unresolved_path_args([("--reports-dir", reports_dir), ("--module", module_path)])
    for name, val in bad:
        log(f"error: token '{{project-root}}' belum diresolve di {name}: {val}")
        log("ini path filesystem, bukan nilai config — resolve dulu di pemanggil")
    if bad:
        return 2
    output = layer_file(reports_dir, module_path, layer)
    pairs, missing = [], []
    for ver in versions:
        pvf = per_version_file(reports_dir, module_path, layer, ver)
        try:
            payload = json.loads(Path(pvf).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            missing.append(ver)
            continue
        if not isinstance(payload, dict):
            missing.append(ver)
            continue
        # Gerbang bentuk sama seperti sebelum merge run nyata: file per-versi yang terpotong
        # (proses di-kill saat menulis) tak boleh menyelinap jadi kanonik lalu meledak di agregat.
        notes = agg.validate_layer_shape(payload, ())
        if notes:
            log(f"error: file per-versi {ver} tak lolos gerbang bentuk ({pvf}):")
            for n in notes:
                log(f"  - {n}")
            return 2
        got = payload.get("versions")
        # IDENTITAS pada BACA: file per-versi hanya boleh memuat versinya sendiri. Versi asing =
        # file salah-label (stale, atau ditaruh manual) — error input, bukan vonis. Nama file
        # diturunkan by construction, tapi merge-only sengaja memakan file yang tak ditulisnya
        # dalam proses ini, jadi klaim identitas HARUS ditegakkan di sini (cermin collect()).
        if isinstance(got, dict):
            stray = sorted(set(got) - {ver})
            if stray:
                log(f"error: file per-versi {ver} memuat versi di luar yang diminta: {stray} "
                    f"({pvf}) — file salah-label, bukan bukti versi {ver}")
                return 2
        try:
            mtime = Path(pvf).stat().st_mtime
        except OSError:
            missing.append(ver)
            continue
        # Bukti kosong (versions {}) = anak melewatkan lapis: versi ini TAK berbukti. Persis
        # collect(): masuk `missing` (ready jatuh, bukan diam-diam hilang dengan exit 0) TAPI
        # payload skip tetap ikut merge — ia membawa status/alasan skip untuk kasus "seluruh
        # lapis tak tersedia" di bawah.
        if not (got or {}):
            missing.append(ver)
        pairs.append((ver, payload, mtime))
    for ver in missing:
        log(f"versi {ver}: file per-versi tak ada/kosong — dihilangkan dari kanonik "
            "(agregat menandainya tak konklusif, ready jatuh)")
    if not pairs:
        log(f"error: tak ada file per-versi yang bisa digabung untuk lapis '{layer}' — "
            "jalankan lapis per versi (--per-version) dulu")
        return 1
    payloads = [p for _v, p, _m in pairs]
    try:
        result = merge_toplevel(payloads, merge_versions_field(payloads))
    except ValueError as e:
        log(f"error: {e}")
        return 2
    try:
        Path(output).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        log(f"error: gagal menulis {output}: {e}")
        return 2
    oldest = min(m for _v, _p, m in pairs)
    try:
        os.utime(output, (oldest, oldest))
    except OSError:
        pass
    log(f"ditulis: {output} (gabung {len(pairs)} versi, mtime = bukti tertua)")
    # Exit MENGIKUTI run serial (docstring: "bentuk & exit code identik"): seluruh lapis tak
    # tersedia (semua skip/hilang, tak ada 'pass') -> 0 degrade jujur; ada versi tanpa bukti -> 1;
    # lengkap -> 0 bila lolos, 1 bila tidak. `return 1 if missing else 0` dulu MENGABAIKAN pass:
    # kanonik ber-pass:false tanpa versi hilang lolos sebagai exit 0 (gerbang CI terbaca hijau).
    if "pass" not in result and len(missing) == len(versions):
        return 0
    if missing:
        return 1
    return 0 if result.get("pass") else 1


# --- Lapis E2E: histori per sel (cell-contract.md > Evidence record, Runner) ----------------
# Satu rekaman = TEPAT kunci Fields kontrak + `boot_wall_clock` & `boot_log` (tambahan yang
# disetujui Budi). Urutan di sini = urutan kunci di baris histori.
RECORD_KEYS = (
    "version", "browser", "started_at", "finished_at", "boot", "boot_id", "session",
    "browser_mode", "scenario_set", "scenarios_run", "source_fingerprint", "image_tag", "run_id",
    "job_id", "tier", "state", "conclusive", "reason", "errors", "install", "launch_error",
    "bo_authed", "findings", "inconclusive", "authored_assertions", "scenario_notes",
    "browser_notes", "parallel_only", "console_errors", "screenshots", "scenario_spans",
    "phase_durations", "boot_phases", "keeper_boot", "wall_clock", "extra_modules",
    "skipped_scenarios", "boot_wall_clock", "boot_log", "code_fingerprint",
    # Layer 4 in parts (ps-e2e-parts.py): per-spec counts and spec hashes let a later run reuse
    # results; `scenario_reuse` / `shards` say how this record was put together (else null).
    "scenario_counts", "spec_files", "spec_free_fingerprint", "scenario_reuse", "shards")
# Field level-versi anak, disalin ke SETIAP rekaman versi itu (browser-unavailable termasuk).
VERSION_KEYS = ("run_id", "boot", "boot_id", "boot_phases", "boot_wall_clock", "boot_log",
                "image_tag", "browser_mode", "errors", "install", "scenario_notes",
                "extra_modules", "skipped_scenarios")
# Field per sel dari `cells.<engine>` anak.
CELL_KEYS = ("started_at", "finished_at", "scenario_set", "scenarios_run", "findings",
             "inconclusive", "authored_assertions", "bo_authed", "launch_error", "browser_notes",
             "console_errors", "screenshots", "phase_durations", "scenario_spans", "parallel_only",
             "scenario_counts")
# State sel yang DISET anak (ps-e2e-run CHILD_SET_REASONS): `inconclusive` ber-reason ini
# dipertahankan apa adanya, tanpa derive_state (seperti `not-run`). Hanya CELL_ERROR_REASONS
# yang membawa `errors` level-sel (sub-fase yang gagal); `warm-reset`/`stopped` = iterasi warm
# (CAP-5).
CHILD_SET_REASONS = ("crash", "parallel-unconfirmed", "sequential-reset", "warm-reset", "stopped")
CELL_ERROR_REASONS = ("parallel-unconfirmed", "sequential-reset", "warm-reset")
UNCONFIRMED_REASON = "parallel-unconfirmed"  # rekaman terbaru begini -> admisi biaya 1 sekuensial
# Rekaman terbaru ber-`browser_mode: parallel` dgn reason ini (worker crash / gagal luncur, mis.
# RAM saat dua browser diluncurkan bersamaan) juga -> admisi biaya 1 sekuensial.
PARALLEL_LAUNCH_REASONS = ("crash", "launch-error")
STOPPED_CODES = (143, -15)  # anak yang di-reap dgn SIGTERM = dihentikan, tak pernah `crash`
KILLED_CODES = (137, -9)    # keeper yang di-SIGKILL (mis. sesudah tenggat stop run lain)
DOCKER_SKIP_REASON = "Docker tidak tersedia — Lapis 4 butuh flashlight; lewati, andalkan lapis lain."
_CELL_TOKEN = re.compile(r"^([^:+,\s]+):([^:+,\s]+(?:\+[^:+,\s]+)*)$")


def sequential_cause(rec):
    """Sebab rekaman terbaru sebuah sel memaksa versinya diadmisi sekuensial, atau None:
    `parallel-unconfirmed` (mode apa pun), atau `parallel <reason>` untuk rekaman ber-
    `browser_mode: parallel` ber-reason di PARALLEL_LAUNCH_REASONS. Crash anak seutuhnya
    (tanpa hasil versi, `browser_mode` null) tak memaksa: mode & sebabnya tak diketahui."""
    reason = rec.get("reason")
    if reason == UNCONFIRMED_REASON:
        return reason
    if rec.get("browser_mode") == "parallel" and reason in PARALLEL_LAUNCH_REASONS:
        return f"parallel {reason}"
    return None


class InputError(Exception):
    """Error input pra-spawn Lapis 4: pesan ke stderr, exit 2, TANPA baris output."""


def utc_now():
    """Timestamp rekaman: UTC ISO-8601 bermikrodetik (`+00:00`). Writer tunggalnya milik
    ps-flashlight-run (dibagi dgn sel Lapis 4) — bukan salinan yang bisa mendrift formatnya."""
    return flashlight().utc_now()


def parse_cells(raw, cfg_versions, cfg_browsers):
    """`--cells` -> [(ver, [engine...])] urut tertulis; engine diurut psm_e2e_browsers.

    Error input (InputError): token kosong / bukan `<ver>:<browser>[+<browser>]...`, browser
    berulang dalam satu sel, versi berulang, atau sel di luar himpunan terkonfigurasi (versi
    harus PERSIS string terkonfigurasi).
    """
    out, seen = [], set()
    for tok in raw.split(","):
        tok = tok.strip()
        if not tok:
            raise InputError("--cells: token kosong — bentuk <ver>:<browser>[+<browser>],...")
        m = _CELL_TOKEN.match(tok)
        if not m:
            raise InputError(f"--cells: token {tok!r} bukan bentuk <ver>:<browser>[+<browser>]")
        ver, engines = m.group(1), [e.lower() for e in m.group(2).split("+")]
        if len(set(engines)) != len(engines):
            raise InputError(f"--cells: browser berulang di sel {tok!r}")
        if ver in seen:
            raise InputError(f"--cells: versi {ver} berulang — satu token per versi "
                             "(gabungkan browsernya dgn '+')")
        seen.add(ver)
        if ver not in cfg_versions:
            raise InputError(f"--cells: versi {ver} bukan versi terkonfigurasi — harus PERSIS "
                             f"salah satu dari: {', '.join(cfg_versions)}")
        outside = [e for e in engines if e not in cfg_browsers]
        if outside:
            raise InputError(f"--cells: sel {', '.join(f'{ver}:{e}' for e in outside)} di luar "
                             f"himpunan terkonfigurasi (browser: {', '.join(cfg_browsers)})")
        out.append((ver, [b for b in cfg_browsers if b in engines]))
    return out


def _passthrough_value(extra, full, min_len=5):
    """Nilai TERAKHIR flag `full` di passthrough (bentuk `--f v`, `--f=v`, singkatan awalan)."""
    val = None
    i = 0
    while i < len(extra):
        tok = extra[i]
        head, eq, rest = tok.partition("=")
        if head.startswith("--") and len(head) >= min_len and full.startswith(head):
            if eq:
                val = rest
            elif i + 1 < len(extra):
                val = extra[i + 1]
                i += 1
        i += 1
    return val


def read_e2e_config(path, fl):
    """Peta key ps-run-layer atas `--config` (bukan apply_config_file): himpunan sel,
    `psm_flashlight_tag_map`, `psm_flashlight_startup_timeout`, `psm_e2e_slots` (kosong =
    default; bukan bilangan bulat >= 1 = error, juga bila --slots diberikan), `psm_e2e_canary`
    (normalizer bersama ps-flashlight-run; tak sah = error menyebut key-nya, apa pun
    `psm_e2e_enabled` — run ini tak membacanya), `psm_e2e_warm_ttl` (seperti psm_e2e_slots:
    kosong/absen = DEFAULT_E2E_WARM_TTL; bukan bilangan bulat >= 1 = error, warm atau tidak —
    tak ada keeper yang dimulai), `psm_e2e_slot_wait` (same form, empty = DEFAULT_E2E_SLOT_WAIT), `psm_e2e_browser_mode` (`isolated`|`shared`, strip + huruf
    kecil; kosong/absen = DEFAULT_E2E_BROWSER_MODE; lain itu = error). Error -> InputError."""
    try:
        cfg = fl.read_config_json(path) if path else {}
        versions = fl.normalize_versions(cfg.get("psm_target_versions"))
        browsers = fl.normalize_engines(cfg.get("psm_e2e_browsers"))
    except fl.CellConfigError as e:
        raise InputError(f"himpunan sel terkonfigurasi tak sah: {e}") from None
    try:
        canary = fl.normalize_canary(cfg.get(fl.CANARY_KEY), versions, browsers)
    except fl.CellConfigError as e:
        raise InputError(f"--config: {e}") from None
    tag_map = cfg.get("psm_flashlight_tag_map")
    if tag_map is not None and not isinstance(tag_map, str):
        raise InputError(f"--config: psm_flashlight_tag_map={tag_map!r} harus string versi=tag,...")
    timeout = cfg.get("psm_flashlight_startup_timeout")
    if timeout is not None:
        try:
            if isinstance(timeout, bool):
                raise ValueError
            timeout = int(timeout)
        except (TypeError, ValueError):
            raise InputError(f"--config: psm_flashlight_startup_timeout={timeout!r} bukan "
                             "bilangan") from None
    slots = cfg.get("psm_e2e_slots")
    if isinstance(slots, str) and not slots.strip():
        slots = None  # kosong = default
    if slots is not None:
        try:
            slots = parse_slots(slots)
        except ValueError:
            raise InputError(f"--config: psm_e2e_slots={cfg.get('psm_e2e_slots')!r} harus "
                             "bilangan bulat >= 1") from None
    minutes = {}
    for key, default in (("psm_e2e_warm_ttl", DEFAULT_E2E_WARM_TTL),
                         (SLOT_WAIT_KEY, DEFAULT_E2E_SLOT_WAIT)):
        raw = cfg.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):  # kosong = default
            minutes[key] = default
            continue
        try:
            minutes[key] = parse_slots(raw)
        except ValueError:
            raise InputError(f"--config: {key}={raw!r} harus bilangan bulat >= 1 (menit)") from None
    try:
        shards = parse_scenario_shards(cfg.get(E2E_SHARDS_KEY) or "auto")
    except InputError:
        raise InputError(f"--config: {E2E_SHARDS_KEY}={cfg.get(E2E_SHARDS_KEY)!r} harus auto atau "
                         "bilangan bulat >= 1 (kosong = auto)") from None
    mode = cfg.get(BROWSER_MODE_KEY)
    if mode is not None and not isinstance(mode, str):
        raise InputError(f"--config: {BROWSER_MODE_KEY}={mode!r} harus "
                         f"{'|'.join(E2E_BROWSER_MODES)}")
    mode = (mode or "").strip().lower() or DEFAULT_E2E_BROWSER_MODE  # kosong = default
    if mode not in E2E_BROWSER_MODES:
        raise InputError(f"--config: {BROWSER_MODE_KEY}={cfg.get(BROWSER_MODE_KEY)!r} harus "
                         f"{'|'.join(E2E_BROWSER_MODES)} (kosong = {DEFAULT_E2E_BROWSER_MODE})")
    return {"versions": versions, "browsers": browsers, "tag_map": tag_map,
            "startup_timeout": timeout, "slots": slots, "canary": canary,
            "warm_ttl": minutes["psm_e2e_warm_ttl"], "slot_wait": minutes[SLOT_WAIT_KEY] * 60,
            "browser_mode": mode, "shards": shards}


def parse_slots(raw):
    """Nilai slot (str/int) -> int >= 1. Bukan bilangan bulat / < 1 -> ValueError."""
    if isinstance(raw, bool):
        raise ValueError(raw)
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str) and re.fullmatch(r"\s*-?[0-9]+\s*", raw):
        val = int(raw)
    else:
        raise ValueError(raw)
    if val < 1:
        raise ValueError(raw)
    return val


def parse_tier(raw):
    """`--tier` run Lapis 4 -> int 0/1 (= `e2e_tier` plan). Absen / selain `0`/`1` -> InputError."""
    if raw is None:
        raise InputError("--tier wajib untuk lapis e2e — beri `e2e_tier` dari ps-plan-layers.py "
                         "(0 = fix loop, 1 = gerbang rilis)")
    if raw not in ("0", "1"):
        raise InputError(f"--tier {raw!r} harus 0 atau 1 (`e2e_tier` dari ps-plan-layers.py)")
    return int(raw)


def resolve_tags(extra, cfg_tag_map, versions, fl):
    """Tag image tiap versi: `--tag-map` passthrough, else psm_flashlight_tag_map; + `--extra-tag-map`."""
    raw = _passthrough_value(extra, "--tag-map")
    if raw is None:
        raw = cfg_tag_map
    tag_map = fl.parse_tag_map(raw, _passthrough_value(extra, "--extra-tag-map"))
    return {v: fl.resolve_tag(tag_map, v) for v in versions}


def _inside(path_real, root_real):
    rel = os.path.relpath(path_real, root_real)
    return not (rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel))


def check_e2e_paths(module, reports_dir, shot_base):
    """psm_reports_dir == akar module, atau --screenshot-dir di dalam module tapi di luar
    psm_reports_dir -> InputError (fingerprint tak bisa memisahkan bukti dari source)."""
    root = os.path.realpath(module)
    rep = os.path.realpath(reports_dir)
    if rep == root:
        raise InputError(f"psm_reports_dir sama dengan akar module ({root}) — taruh laporan di "
                         "luar module atau di sub-foldernya")
    if shot_base:
        shot = os.path.realpath(shot_base)
        if _inside(shot, root) and not _inside(shot, rep):
            raise InputError(f"--screenshot-dir {shot_base} berada di dalam module tapi di luar "
                             f"psm_reports_dir ({reports_dir}) — screenshot akan mengubah "
                             "source_fingerprint")


def child_shape_ok(payload, ver):
    """Bentuk sah: objek JSON yang `versions` = {ver: {..., cells: {engine: {...}}}} PERSIS."""
    if not isinstance(payload, dict):
        return False
    versions = payload.get("versions")
    if not isinstance(versions, dict) or set(versions) != {ver}:
        return False
    vres = versions[ver]
    if not isinstance(vres, dict):
        return False
    cells = vres.get("cells")
    return isinstance(cells, dict) and all(isinstance(c, dict) for c in cells.values())


def build_record(pl, ver, engine, *, vres, cell, reason, admitted, ctx, run_id=None,
                 state="inconclusive", errors=None, wait=None, phases=None, keeper_boot=None):
    """Satu rekaman histori (RECORD_KEYS persis). `reason` terisi = sel tanpa hasil anak
    (`crash`/`browser-unavailable`/`no-slots` dgn `state` inconclusive, atau `not-run`).
    State yang DISET anak dipertahankan apa adanya, tanpa derive_state: `not-run` (fail-fast
    antar-engine) dan `inconclusive` ber-reason CHILD_SET_REASONS (`crash` worker,
    `parallel-unconfirmed`, `sequential-reset`); selain itu state dihitung dgn derive_state.
    `errors` level-sel anak (hanya `parallel-unconfirmed`/`sequential-reset`) ditambahkan
    SESUDAH `errors` level-versi — tak pernah menggantinya, tak pernah ke sel saudara.

    `run_id` = RUN_ID klaim versi yang diadmisi (semua rekamannya, crash termasuk); tanpa itu
    `ctx["run_id"]` (milik ps-run-layer: not-run/no-slots). `wait` = hasil `wait-slots`
    ({seconds, outcome}) yang digabung ke `phase_durations` (dict baru bila null). `tier` =
    `ctx["tier"]` (int `--tier`) di SETIAP jenis rekaman — semua lewat fungsi ini.
    `phases` = fase tunggu lain sel ini (`keeper-wait`, `wait-slots#2`; CAP-5) yang digabung
    SESUDAH `wait-slots`; `keeper_boot` = boot keeper ({boot_id, boot_phases, wall_clock}) yang
    dibawa iterasi warm dari run yang menelurkan keeper (selain itu null).
    """
    rec = dict.fromkeys(RECORD_KEYS)
    if vres is not None:
        for k in VERSION_KEYS:
            rec[k] = vres.get(k)
    else:
        rec["run_id"] = ctx["run_id"]
        rec["image_tag"] = ctx["tags"][ver]
    if run_id:
        rec["run_id"] = run_id
    if errors is not None:
        rec["errors"] = list(errors)
    if cell is not None:
        for k in CELL_KEYS:
            rec[k] = cell.get(k)
    rec.update(version=ver, browser=engine, session=ctx["session"],
               source_fingerprint=ctx["fingerprint"],
               code_fingerprint=ctx.get("code_fingerprint"), job_id=ctx["job_id"],
               tier=ctx["tier"], keeper_boot=keeper_boot, spec_files=ctx.get("spec_files"),
               spec_free_fingerprint=ctx.get("spec_free_fingerprint"))
    child_set = cell is not None and (
        cell.get("state") == "not-run"
        or (cell.get("state") == "inconclusive" and cell.get("reason") in CHILD_SET_REASONS))
    if child_set and cell.get("reason") in CELL_ERROR_REASONS \
            and isinstance(cell.get("errors"), list):
        base = rec["errors"] if isinstance(rec["errors"], list) else []
        rec["errors"] = [*base, *cell["errors"]]
    if reason:
        rec.update(state=state, conclusive=False, reason=reason)
    elif child_set:
        rec.update(state=cell["state"], conclusive=False, reason=cell.get("reason"))
    else:
        st = pl.derive_state(rec, engine)
        rec.update(state=st["state"], conclusive=st["conclusive"], reason=st["reason"])
    if wait is not None or phases:
        pd = rec["phase_durations"]
        pd = dict(pd) if isinstance(pd, dict) else {}
        if wait is not None:
            pd["wait-slots"] = wait
        pd.update(phases or {})
        rec["phase_durations"] = pd
    # Sel yang engine-nya tak pernah jalan: started_at = saat diadmisi, finished_at = saat ditulis.
    if pl.parse_utc(rec["started_at"]) is None:
        rec["started_at"] = admitted
    if pl.parse_utc(rec["finished_at"]) is None:
        rec["finished_at"] = utc_now()
    t0, t1 = pl.parse_utc(rec["started_at"]), pl.parse_utc(rec["finished_at"])
    # Sel `not-run` tak pernah menjalankan engine: wall_clock 0 (timestamp tetap = kapan
    # diadmisi & kapan diputuskan), bukan selebar run versinya (grup B, B4).
    rec["wall_clock"] = 0.0 if rec["state"] == "not-run" else round((t1 - t0).total_seconds(), 3)
    return rec


def is_input_error(payload):
    """Sentinel input-error anak ps-e2e-run (Runner > Output) di berkas `-o`-nya."""
    return isinstance(payload, dict) and payload.get("status") == "input-error"


def records_for_child(pl, ver, engines, payload, admitted, ctx, log, *, run_id=None, wait=None,
                      phases=None, keeper_boot=None, missing="crash", isolated=False):
    """Rekaman untuk satu anak yang selesai (bukan exit 2/skipped). Return [record].
    `missing` = reason sel diadmisi yang tak ditinggali hasil anak: `crash`, atau `stopped`
    untuk anak yang dihentikan SIGTERM (Evidence record > Storage). `isolated` (mode browser
    `isolated`: anak ini men-drive SATU engine di container-nya sendiri) -> `browser_mode` tiap
    rekaman yang membawa hasil versi anak = `isolated` (anak sendiri mencap `sequential` untuk
    satu engine; sel tanpa hasil versi tetap null)."""
    kw = {"admitted": admitted, "ctx": ctx, "run_id": run_id, "wait": wait, "phases": phases,
          "keeper_boot": keeper_boot}
    if not child_shape_ok(payload, ver):
        if missing == "crash":
            log(f"versi {ver}: output anak tak ada/tak terbaca/salah bentuk — sel diadmisi = crash")
        return [build_record(pl, ver, e, vres=None, cell=None, reason=missing, **kw)
                for e in engines]
    vres = payload["versions"][ver]
    cells = vres["cells"]
    available = payload.get("browsers_available")
    stray = [e for e in cells if e not in engines]
    if stray:
        log(f"versi {ver}: anak memancarkan sel di luar yang diadmisi ({', '.join(stray)}) — "
            "tak di-append")
    out = []
    for e in engines:
        if e in cells:
            out.append(build_record(pl, ver, e, vres=vres, cell=cells[e], reason=None, **kw))
        else:
            why = ("browser-unavailable" if isinstance(available, list) and e not in available
                   else missing)
            out.append(build_record(pl, ver, e, vres=vres, cell=None, reason=why, **kw))
    if isolated:
        for rec in out:
            rec["browser_mode"] = ISOLATED_MODE
    return out


def _e2e_input(args, extra, fl, log):
    """Validasi input run Lapis 4 (semua sebelum spawn). Return dict konteks; InputError."""
    if args.per_version:
        raise InputError("--per-version tak berlaku untuk lapis e2e — buktinya histori per sel, "
                         "bukan file per-versi")
    if bool(args.cells) == bool(args.versions):
        raise InputError("lapis e2e butuh TEPAT SATU dari --cells atau --versions")
    tier = parse_tier(args.tier)
    if args.session is None:
        raise InputError("--session wajib untuk lapis e2e — buat token sekali per run dengan "
                         "`ps-plan-layers.py --new-session`")
    pl = plan_layers()
    if not pl.valid_session(args.session):
        raise InputError(f"--session tak valid: {args.session!r} — harus [a-z0-9]{{16}} "
                         "(dari ps-plan-layers.py --new-session)")
    try:
        fl.require_config(args.config, args.reports_dir)
    except fl.CellConfigError as e:
        raise InputError(str(e)) from None
    cfg = read_e2e_config(args.config, fl)
    if args.slots is not None:
        try:
            slots = parse_slots(args.slots)
        except ValueError:
            raise InputError(f"--slots {args.slots!r} harus bilangan bulat >= 1") from None
    else:
        slots = cfg["slots"] if cfg["slots"] is not None else DEFAULT_E2E_SLOTS
    if args.cells:
        cells = parse_cells(args.cells, cfg["versions"], cfg["browsers"])
    else:
        versions = parse_versions(args.versions)
        if not versions:
            raise InputError("--versions kosong — tak ada sel yang bisa dijalankan")
        outside = [v for v in versions if v not in cfg["versions"]]
        if outside:
            raise InputError(f"--versions {', '.join(outside)} bukan versi terkonfigurasi — tiap "
                             f"entri harus PERSIS salah satu dari: {', '.join(cfg['versions'])}")
        cells = [(v, list(cfg["browsers"])) for v in versions]
    n_cells = sum(len(b) for _v, b in cells)
    if args.scenarios_from_failed and n_cells != 1:
        raise InputError(f"--scenarios-from-failed butuh TEPAT SATU sel (--cells/--versions "
                         f"meresolusi {n_cells}) — failed set dibaca per sel")
    if args.warm and n_cells != 1:
        raise InputError(f"--warm butuh TEPAT SATU sel (--cells/--versions meresolusi {n_cells}) "
                         "— keeper warm melayani satu (versi, browser)")
    extra, shot_base = split_screenshot_dir(extra)
    # Batas startup kontrak: --startup-timeout passthrough, else psm_flashlight_startup_timeout,
    # else default skrip. <= 0 diterima (tanpa jatah tunggu). The wait for a free slot has its own
    # limit (psm_e2e_slot_wait), unless the caller gave --startup-timeout: that one rules both.
    slot_wait = cfg["slot_wait"]
    raw_timeout = _passthrough_value(extra, "--startup-timeout")
    if raw_timeout is not None:
        try:
            startup_timeout = slot_wait = int(raw_timeout)
        except ValueError:
            raise InputError(f"--startup-timeout {raw_timeout!r} (passthrough) bukan bilangan "
                             "bulat") from None
    elif cfg["startup_timeout"] is not None:
        startup_timeout = cfg["startup_timeout"]
    else:
        startup_timeout = fl.DEFAULT_STARTUP_TIMEOUT
    agg = aggregate()
    ss = agg.load_sibling(_HERE / "ps-static-scan.py", "ps_static_scan")
    bad = ss.unresolved_path_args([("--reports-dir", args.reports_dir),
                                   ("--screenshot-dir", shot_base), ("--module", args.module),
                                   ("--config", args.config)])
    if bad:
        raise InputError("; ".join(f"token '{{project-root}}' belum diresolve di {n}: {v} — "
                                   "resolve dulu di pemanggil" for n, v in bad))
    check_e2e_paths(args.module, args.reports_dir, shot_base)
    tags = resolve_tags(extra, cfg["tag_map"], [v for v, _e in cells], fl)
    # Pendamping yang AKAN dipakai anak (passthrough --extra-module-path / --no-extra-modules
    # menang atas psm_e2e_extra_modules) — sidiknya ikut fingerprint bukti; satu jawaban milik
    # ps-e2e-run, jadi aturan path & penurunan root repo tak digandakan di sini.
    try:
        extras = e2e_module().requested_extra_modules(
            [args.module, *extra, *(["--config", args.config] if args.config else [])])
    except SystemExit:
        raise InputError("module pendamping ditolak ps-e2e-run (lihat pesan di atas)") from None
    try:
        fingerprint = pl.e2e_fingerprint(args.module, args.reports_dir, extras)
        e2e_manifest = pl.file_manifest(args.module, args.reports_dir, scope="e2e")[1]
        # Sidik tanpa file kelas inert-E2E (scenario-spec): plan/agregat memakai ulang rekaman
        # ini lintas perubahan spec skenario saja bila kelasnya dinyalakan.
        code_fingerprint = pl.e2e_code_fingerprint(args.module, args.reports_dir, extras)
        spec_files, spec_free_fp = pl.e2e_spec_split(args.module, args.reports_dir, extras)
    except pl.PlanInputError as e:
        raise InputError(str(e)) from None
    requested = None
    if args.warm:
        # Nilai DIMINTA (sebelum `auto` di-resolve / port mengambang) yang dibandingkan
        # pre-iteration check dgn `requested` session.json — SATU fungsi milik ps-e2e-run, jadi
        # default tak pernah digandakan di sini. Dihitung sekali, sebelum admisi.
        (wver, _wb), = cells
        wargv = [args.module, "--versions", wver, *extra,
                 *(["--config", args.config] if args.config else [])]
        try:
            requested = e2e_module().warm_requested(wargv)
        except SystemExit:
            raise InputError("--warm: passthrough/--config ditolak parser ps-e2e-run (lihat pesan "
                             "di atas) — nilai yang diminta keeper tak bisa dihitung") from None
        except Exception as e:  # noqa: BLE001 — config tak terbaca dsb. = error input
            raise InputError(f"--warm: nilai yang diminta keeper tak bisa dihitung: {e}") from None
    return {"cells": cells, "extra": extra, "shot_base": shot_base, "tags": tags,
            "fingerprint": fingerprint, "code_fingerprint": code_fingerprint,
            "manifest": e2e_manifest,
            "slots": slots, "startup_timeout": startup_timeout, "slot_wait": slot_wait,
            "tier": tier, "browsers": list(cfg["browsers"]), "warm_ttl": cfg["warm_ttl"],
            "warm_requested": requested, "browser_mode": cfg["browser_mode"],
            "spec_files": spec_files, "spec_free_fingerprint": spec_free_fp,
            "shards": (parse_scenario_shards(args.scenario_shards)
                       if args.scenario_shards is not None else cfg["shards"])}


def plan_e2e_parts(pl, args, inp, module_name, log):
    """How each cell of this run is driven: {(ver, engine): {"seeds", "reuse", "authored"}}.

    `seeds` = one `--scenarios` value per container (None = every spec); more than one = the cell
    is split (ps-e2e-parts.pick_split). `reuse` = the subset of `--scenario-reuse`, else None.
    Empty for `shared` mode, `--warm` and `--headed`: one container, every spec, as before."""
    if inp["browser_mode"] != ISOLATED_MODE or args.warm or "--headed" in inp["extra"]:
        if args.scenario_reuse:
            log("scenario-reuse: only for the isolated browser mode without --warm/--headed — "
                "every spec runs")
        return {}
    parts, e2e = pl.e2e_parts(), e2e_module()
    authored, _notes = e2e.discover_scenarios(Path(args.module))
    if not authored:
        return {}
    names = [s["name"] for s in authored]
    n_cells = sum(len(b) for _v, b in inp["cells"])
    out, warned = {}, False
    for ver, engines in inp["cells"]:
        for engine in engines:
            cell = f"{ver}:{engine}"
            try:
                records, tail = pl.read_history(
                    pl.history_path(args.reports_dir, module_name, ver, engine), ver, engine)
            except pl.PlanInputError as e:
                log(f"{cell}: {e}")
                records, tail = [], True
            seed, run, sub = inp.get("scenarios"), names, None
            if seed:
                run = [s["name"] for s in e2e.select_scenarios(authored, seed)[0]]
            elif args.scenario_reuse:
                sub, why = ((None, "the history ends in a damaged line") if tail else
                            pl.e2e_reuse_subset(records, authored, inp["spec_files"],
                                                inp["spec_free_fingerprint"], inp["tags"][ver]))
                if sub is not None and parts.seed_problem(sub["run"]):
                    sub, why = None, "a spec name holds a comma or outer spaces"
                if sub is None:
                    log(f"{cell}: every spec runs ({why})")
                else:
                    run = sub["run"]
                    log(f"{cell}: {len(run)} specs run, {len(sub['reuse'])} keep the result of "
                        f"{sub['from_started_at']} (changed: {', '.join(sub['changed'][:5])}"
                        + (" ..." if len(sub["changed"]) > 5 else "") + ")")
            secs = parts.seconds_of(authored, parts.known_seconds(records))
            split = [run]
            if inp["shards"] != 1 and not parts.seed_problem(run):
                split = parts.pick_split(authored, run, secs, n_cells, inp["slots"], inp["shards"])
            if len(split) > 1:
                seeds = [",".join(p) for p in split]
                mins = [sum(secs[n] for n in p) / 60 for p in split]
                log(f"{cell}: {len(run)} specs over {len(split)} containers, estimated "
                    f"{' + '.join(f'{m:.0f}' for m in mins)} min side by side instead of "
                    f"{sum(secs[n] for n in run) / 60:.0f} min")
            elif sub is not None:
                seeds = [",".join(run) or parts.SMOKE_NAME]
            else:
                seeds = [seed]
            loose = parts.undeclared(authored, run)
            if loose and not warned and inp["shards"] != 1 and len(run) > 1:
                warned = True
                log(f"{len(loose)} specs have no `requires` key ({', '.join(loose[:5])}"
                    + (" ..." if len(loose) > 5 else "") + "): each one stays in one container "
                    "with every spec before it; write `\"requires\": []` in a spec that needs none")
            out[(ver, engine)] = {"seeds": seeds, "reuse": sub, "authored": authored}
    return out


def resolve_failed_seed(pl, reports_dir, module_name, ver, browser, log):
    """`--scenarios-from-failed` (cell-contract.md > Failed-only rerun, CAP-4): seed `--scenarios`
    dari histori SATU sel. Return string `nama,nama` (urut) atau None = run skenario penuh.

    Rekaman acuan = rekaman valid TERBARU ber-`scenario_set: full` yang konklusif (pass/fail;
    boot & kesegaran apa pun; `pl.failed_set_record`, aturan yang sama dgn plan);
    seed = `failed_set`-nya, diurutkan. None (satu baris alasan ke stderr) bila: histori tak
    terbaca, tak ada rekaman full, failed set kosong, atau ada nama ber-`,` / ber-whitespace di
    tepi (tak bisa pulang-pergi lewat seed berpemisah koma). Ekor rusak tak mengubah apa pun
    (hanya rekaman valid, seperti dibaca plan)."""
    cell = f"{ver}:{browser}"
    path = pl.history_path(reports_dir, module_name, ver, browser)
    try:
        records, _tail = pl.read_history(path, ver, browser)
    except pl.PlanInputError as e:
        log(f"scenarios-from-failed: {e} — run skenario penuh")
        return None
    rec = pl.failed_set_record(records)
    if rec is None:
        log(f"scenarios-from-failed: {cell} belum punya rekaman scenario_set full yang "
            f"konklusif ({path}) — run skenario penuh")
        return None
    names = sorted(pl.failed_set(rec))
    if not names:
        log(f"scenarios-from-failed: failed set rekaman full konklusif terbaru {cell} kosong "
            "— run skenario penuh")
        return None
    bad = [n for n in names if "," in n or n != n.strip()]
    if bad:
        log(f"scenarios-from-failed: nama skenario gagal {', '.join(repr(n) for n in bad)} memuat "
            "',' atau whitespace di tepi (tak bisa jadi seed --scenarios) — run skenario penuh")
        return None
    return ",".join(names)


def _count_error_tail(err):
    """Ekor galat hitungan docker: 200 karakter terakhir, whitespace diringkas jadi satu spasi."""
    return " ".join(str(err).split())[-200:]


# --- Keeper warm (CAP-5, cell-contract.md > Warm container) ---------------------------------
def keeper_liveness(fl, warm_id, info):
    """'live'|'foreign'|'dead' untuk keeper `warm_id` (Design Notes > Lookup and liveness) —
    SATU helper untuk lookup, pre-iteration check dan Teardown (test men-stub-nya).

    live: entri registry Job ID warm `alive` (entry_state), atau — selama belum ada entri —
    `keeper_pid` di `info` (`starting`/session.json) hidup dan cmdline-nya memuat `--keep-warm`
    dan warm-id. foreign: entrinya `foreign` (tak pernah di-attach, dihapus, atau dihentikan).
    dead: selain itu."""
    try:
        entries = fl._registry_entries(warm_id).get(warm_id, [])
    except OSError:
        entries = []
    if entries:
        states = []
        for e in entries:
            try:
                states.append(fl.entry_state(e)[0])
            except Exception:  # noqa: BLE001 — entri rusak = tak hidup
                states.append("dead")
        if "alive" in states:
            return "live"
        return "foreign" if "foreign" in states else "dead"
    pid = (info or {}).get("keeper_pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and fl._pid_alive(pid):
        cmd = fl._proc_cmdline(pid) or ""
        if "--keep-warm" in cmd and warm_id in cmd:
            return "live"
    return "dead"


def warm_candidates(fl, owner, module_real, version_ok):
    """[(warm_id, info, punya session.json?)] direktori `<WARM_DIR>/<warm-id>/` yang session.json-
    nya, else `starting`-nya, menamai `owner`, `module_real` dan versi yang lolos `version_ok`.
    Nama yang gagal JOB_RE, entri bukan milik euid ini, atau direktori tanpa file yang ter-parse
    tak menamai siapa pun. Kepercayaan WARM_DIR dicek pemanggil (warm_dir_status)."""
    out = []
    try:
        names = sorted(os.listdir(fl.WARM_DIR))
    except OSError:
        return out
    for name in names:
        d = fl.warm_entry_dir(name)
        if d is None:
            continue
        sess = fl.read_private_json(d / fl.WARM_SESSION)
        info = sess if sess is not None else fl.read_private_json(d / fl.WARM_STARTING)
        if not info or info.get("owner") != owner or info.get("module") != module_real:
            continue
        ver = info.get("version")
        if isinstance(ver, str) and version_ok(ver):
            out.append((name, info, sess is not None))
    return out


def delete_warm(fl, warm_id):
    """Hapus `<WARM_DIR>/<warm-id>/` dan `<WARM_DIR>/<warm-id>.result.json` (keeper mati / keluar
    sebelum session.json). Container dibiarkan ke `--cleanup-orphans`."""
    if fl.warm_entry_dir(warm_id) is not None:
        shutil.rmtree(fl.WARM_DIR / warm_id, ignore_errors=True)
    try:
        (fl.WARM_DIR / f"{warm_id}.result.json").unlink(missing_ok=True)
    except OSError:
        pass


WARM_STALE_AGE = 24 * 3600     # folder warm tanpa file terbaca / -o yatim: dihapus sesudah ini
KEEPER_LOG_RETENTION = 7 * 86400  # log keeper <reports>/<warm-id>.{progress,stderr}.log


def sweep_dead_warm(fl, now=None, skip_owner=None):
    """Sapu `<WARM_DIR>` (milik euid ini) dari sisa keeper SESI MANA PUN yang mati
    (cell-contract.md > Warm container > Garbage): folder ber-session.json/starting terbaca
    yang keeper_liveness-nya `dead`; folder tanpa file terbaca yang tak `live`/`foreign` dan
    berumur > WARM_STALE_AGE (menjaga jendela mkdir -> `starting`); `<warm-id>.result.json`
    tanpa folder berumur > WARM_STALE_AGE (spawner yang masih hidup membacanya lebih dulu).
    `live`/`foreign` tak pernah disentuh; folder ber-owner `skip_owner` (sesi pemanggil, sudah
    dinilai pindaiannya sendiri) dilewati. Pemanggil memegang slots.lock & sudah mengecek
    kepercayaan WARM_DIR. Return daftar warm-id yang dihapus."""
    now = time.time() if now is None else now
    removed = []
    try:
        names = sorted(os.listdir(fl.WARM_DIR))
    except OSError:
        return removed

    def old(path):
        try:
            return now - os.lstat(path).st_mtime > WARM_STALE_AGE
        except OSError:
            return False
    for name in names:
        if name.endswith(".result.json"):
            wid = name[:-len(".result.json")]
            path = fl.WARM_DIR / name
            if (fl.valid_job_id(wid) and not os.path.lexists(fl.WARM_DIR / wid)
                    and old(path)):
                try:
                    path.unlink()
                    removed.append(wid)
                except OSError:
                    pass
            continue
        d = fl.warm_entry_dir(name)
        if d is None:
            continue
        sess = fl.read_private_json(d / fl.WARM_SESSION)
        info = sess if sess is not None else fl.read_private_json(d / fl.WARM_STARTING)
        if info and skip_owner is not None and info.get("owner") == skip_owner:
            continue
        if not info and not old(d):
            continue
        if keeper_liveness(fl, name, info) == "dead":
            delete_warm(fl, name)
            removed.append(name)
    return removed


def prune_keeper_logs(reports_dir, module_name, now=None):
    """Hapus log keeper module ini (`<reports>/<module>-e2e-warm-*.progress.log` / `.stderr.log`)
    yang mtime-nya > KEEPER_LOG_RETENTION. Keeper hidup menulis ALIVE tiap heartbeat, jadi lognya
    tak pernah setua itu. Return jumlah berkas yang dihapus."""
    now = time.time() if now is None else now
    n = 0
    for suffix in (".progress.log", ".stderr.log"):
        for f in Path(reports_dir).glob(f"{module_name}-e2e-warm-*{suffix}"):
            try:
                if f.is_file() and not f.is_symlink() \
                        and now - f.stat().st_mtime > KEEPER_LOG_RETENTION:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    return n


@contextlib.contextmanager
def sigterm_deferred():
    """Tunda SIGTERM selama blok (thread utama): sinyal yang datang dicatat, handler lama
    dipulihkan di akhir, lalu dipanggil (JobStopped) bila ada yang tertunda. Untuk jendela
    mkdir -> Popen keeper -> `starting`: JobStopped di tengahnya (sesudah fork, sebelum handle
    Popen disimpan) membuat keeper yatim sampai TTL karena jalur stop tak tahu PID-nya.
    Bukan thread utama: tanpa penundaan."""
    got = []
    try:
        prev = signal.signal(signal.SIGTERM, lambda signum, frame: got.append(signum))
    except (ValueError, OSError):
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, prev)
        if got:
            if callable(prev):
                prev(signal.SIGTERM, None)
            elif prev == signal.SIG_DFL:
                os.kill(os.getpid(), signal.SIGTERM)


def _keeper_popen(cmd, stderr):
    """Spawn keeper (diganti test): Popen PID = PID keeper (interpreter langsung, seperti
    WORKER_CMD ps-e2e-run), sesi baru, stdin/stdout DEVNULL, stderr ke `<reports>/<warm-id>.stderr.log`."""
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=stderr, start_new_session=True)


def _keeper_result(fl, path, rc):
    """(`errors`, `boot_phases`) dari `-o` keeper yang keluar sebelum session.json (dibaca
    O_NOFOLLOW, milik euid ini). Hilang / bukan objek ber-`errors` list dan `boot_phases`
    dict-atau-null -> errors `keeper exited rc=<rc> without result`, boot_phases null."""
    data = fl.read_private_json(path)
    if (isinstance(data, dict) and isinstance(data.get("errors"), list)
            and (data.get("boot_phases") is None or isinstance(data.get("boot_phases"), dict))):
        return list(data["errors"]), data.get("boot_phases")
    return [f"keeper exited rc={rc} without result"], None


def _with_run_id(cmd, run_id):
    """argv dgn nilai `--run-id` diganti `run_id` (klaim baru / RUN_ID iterasi)."""
    out = list(cmd)
    i = out.index("--run-id")
    out[i + 1] = run_id
    return out


WARM_SESSION_TYPES = {"owner": str, "module": str, "version": str, "image_tag": str,
                      "boot_id": str}
WARM_REQUESTED_KEYS = ("orchestrator", "ps_domain", "db_image", "admin_path", "extra_modules")


class _WarmTransient(Exception):
    """Pre-iteration check tak bisa memutuskan (health `unknown` / daemon tak terjangkau):
    fallback dingin `warm-error`, keeper TAK dihentikan."""


class _SlotRun:
    """Satu run Lapis 4 di bawah admisi slot sedaemon (cell-contract.md > Config keys >
    psm_e2e_slots, Runner > Fail-fast, not-run (CAP-3)).

    Antrean = urutan tertulis `--cells`/`--versions`. Tiap versi yang diantre: log kemajuannya
    dikosongkan lalu fase `wait-slots` dibuka (START, denyut ALIVE, tak pernah SLOW). Di dalam
    fase itu `--cleanup-orphans` jalan SEKALI, lalu loop: reap anak yang selesai (urutan
    selesai; satu batch urut rencana), lalu — selama belum ada pemicu fail-fast/exit 2/galat
    append — pegang `slots.lock`, baca klaim registry, hitung sekali, dan admisi kepala antrean
    selama muat (klaim ditulis dulu, `END wait-slots ok`, lalu spawn; biaya n paralel bila n
    slot bebas, else biaya 1 sekuensial — lihat `_admit_cost`). Jam `no-slots` satu
    akumulator sepanjang run: maju hanya saat ada versi menunggu dan tak ada anak sendiri yang
    jalan; habis (`_time_left`) -> tiap sel yang masih antre `no-slots`.

    UNIT antrean (satu anak, satu klaim, satu log kemajuan): mode `shared` = satu unit per versi
    (kunci = string versi, engine versi itu di satu container). Mode `isolated` (default) = satu
    unit per SEL: kunci `<ver>:<engine>` bila versi itu men-drive > 1 engine di run ini, else
    string versi (run satu sel — termasuk `--warm` — tetap berkunci versi); tiap unit anak
    satu-engine (biaya 1, tanpa `--sequential-browsers`), log `<module>-e2e-<ver>-<engine>
    .progress.log`. `ver_of[unit]` = versi aslinya (label log, rekaman, `--versions` anak).

    SHARDS (`inp["parts"]`, plan_e2e_parts): a split cell is several units, `<unit>` and
    `<unit>#s<k>`, each with its own child, claim, slot and log (`...-s<k>.progress.log`).
    `base_of[unit]` = the cell's first unit, `shards_of[base]` = all of them. The cell gets ONE
    record, once its last shard is reaped (`_finish_cell`). A cell that has started runs all its
    shards: fail-fast and `no-slots` only drop cells of which nothing has started.
    """

    def __init__(self, args, inp, extra, script, job_id, module_name, log, fl, pl):
        self.args, self.log, self.fl, self.pl = args, log, fl, pl
        self.module_name = module_name
        self.isolated = inp.get("browser_mode", "shared") == ISOLATED_MODE
        self.units, self.ver_of, self.engines_of = [], {}, {}
        self.base_of, self.shards_of, self.part_of, self.seed_of = {}, {}, {}, {}
        self.shard_out = {}          # unit of a split cell -> {"payload"} or {"missing"}
        self.finished = set()        # split cells whose record is written (or that get none)
        for ver, engines in inp["cells"]:
            if self.isolated and len(engines) > 1:
                pieces = [(f"{ver}:{e}", [e]) for e in engines]
            else:
                pieces = [(ver, list(engines))]
            for base, es in pieces:
                part = (inp.get("parts") or {}).get((ver, es[0])) if self.isolated else None
                seeds = part["seeds"] if part else [inp.get("scenarios")]
                self.part_of[base] = part
                self.shards_of[base] = [f"{base}#s{k}" if k else base for k in range(len(seeds))]
                for k, unit in enumerate(self.shards_of[base]):
                    self.units.append(unit)
                    self.ver_of[unit] = ver
                    self.engines_of[unit] = es
                    self.base_of[unit] = base
                    self.seed_of[unit] = seeds[k]
        self.order = {u: i for i, u in enumerate(self.units)}
        self.slots = inp["slots"]
        self.limit = max(0, inp["startup_timeout"])
        self.slot_wait = max(0, inp["slot_wait"])
        self.count_failing_since = None  # first of the unbroken row of failed docker counts
        self.ctx = {"session": args.session, "fingerprint": inp["fingerprint"],
                    "code_fingerprint": inp.get("code_fingerprint"),
                    "spec_files": inp.get("spec_files"),
                    "spec_free_fingerprint": inp.get("spec_free_fingerprint"),
                    "job_id": job_id, "run_id": fl.RUN_ID, "tags": inp["tags"],
                    "tier": inp["tier"]}
        self.claim_of = {u: uuid.uuid4().hex[:12] for u in self.units}
        self.logs = {u: e2e_progress_file(args.reports_dir, args.module, self.ver_of[u],
                                          self.engines_of[u][0] + u[len(self.base_of[u]):]
                                          .replace("#", "-") if self.isolated else None)
                     for u in self.units}
        self.tmp = tempfile.mkdtemp(prefix="psm-layer-")
        # argv dasar; `--slot-cost <biaya>` (+ `--sequential-browsers`) ditambahkan SAAT admisi.
        self.base_cmds, self.cmds, self.outs = {}, {}, {}
        for unit in self.units:
            ver = self.ver_of[unit]
            # Bentuk argv = plan_children (satu versi); -o & --progress-file per UNIT, supaya dua
            # anak satu versi (mode isolated) tak berbagi berkas output maupun log.
            out = str(Path(self.tmp) / f"{unit.replace(':', '-')}.json")
            cmd = ["uv", "run", str(script), str(args.module), "--versions", ver, "-o", out,
                   *extra, "--progress-file", self.logs[unit], "--job-id", job_id]
            self.base_cmds[unit] = [*cmd, "--engines", ",".join(self.engines_of[unit]),
                                    "--run-id", self.claim_of[unit], "--progress-append"]
            if self.seed_of[unit]:
                # SATU token `--scenarios=<seed>`: nama berawalan `-` tetap utuh sampai ke anak.
                self.base_cmds[unit].append(f"--scenarios={self.seed_of[unit]}")
            self.outs[unit] = out
        # Mode isolated: tiap unit men-drive satu engine — tak ada admisi sekuensial yang bisa
        # dipaksa, jadi histori tak dibaca untuk itu.
        self.forced_seq = set() if self.isolated else self._unconfirmed_versions(inp["browsers"])
        self.waits, self.wait_res = {}, {}
        self.queue = []
        self.running = {}            # future -> versi
        self.reaped = {}             # versi -> rc anak (None = runner meledak)
        self.settled = set()         # versi diadmisi yang hasilnya sudah final (rekaman/tanpa)
        self.done_written = set()    # versi yang log-nya sudah diberi DONE oleh skrip ini
        self.own_claims = {}         # versi -> {"run", "cost"} (memori; tak dibaca ulang dari file)
        self.admitted = {}
        self.trigger = None
        self.appended, self.states, self.skipped, self.child_stopped = [], [], [], []
        self.cells = {}  # "<ver>:<browser>" -> {state, reason, history} rekaman run ini
        self.exit2 = self.keep = False
        self.append_error = None
        self.registry_warned = False
        self.note = None             # detail ALIVE sebelum hitungan pertama
        self.tokens = []
        self.budget, self.accum, self.last_tick, self.last_pass = 0.0, False, None, None
        # B3 (FIFO antar-run): sejak kapan run ini menunggu slot (epoch, dipublikasikan sebagai
        # `slot_wait_since` di entri registry selama ada versi antre) dan nilai terpublikasi.
        self.wait_since, self.published_wait = None, None
        self.last_cleanup = None
        self.ex = None
        # --- container warm (CAP-5): satu sel; rantai lookup -> start/keeper-wait -> attach ---
        self.warm = bool(getattr(args, "warm", False))
        self.module_real = os.path.realpath(args.module)
        self.extra, self.script = list(extra), script
        self.warm_ttl = inp.get("warm_ttl") or DEFAULT_E2E_WARM_TTL
        self.requested = inp.get("warm_requested")
        self.wait_name = {}                          # versi -> nama fase tunggu yang terbuka
        self.more = {u: {} for u in self.units}      # fase sel lain: keeper-wait, wait-slots#2
        self.rec_run_id, self.rec_keeper_boot = {}, {}
        # `--warm` = tepat satu sel, jadi kuncinya selalu string versi (unit == versi).
        self.warm_ver = self.units[0] if self.warm else None
        self.warm_kind = None                        # keeper | attach | cold
        self.warm_id = self.warm_info = self.warm_proc = None
        self.warm_spawned = False                    # run ini yang menelurkan keeper
        self.warm_future = None
        self.keeper_boot = None
        self.iter_run_id = None
        self.stop_event = threading.Event()          # diset pada JobStopped run ini
        self.kw_lock = threading.Lock()              # tutup keeper-wait vs set Event: satu menang
        self.kw_window = self.kw_closed = False
        self.kw_phase = None
        self.warm_flag = threading.Event()           # session.json terlihat / keeper keluar

    def _unconfirmed_versions(self, cfg_browsers):
        """Versi yang WAJIB diadmisi biaya 1 sekuensial: salah satu sel terkonfigurasinya
        (browser terkonfigurasi x versi itu, bukan cuma engine yang diminta `--cells`) punya
        rekaman TERBARU yang `sequential_cause`-nya terisi: reason `parallel-unconfirmed`
        (cell-contract.md > Parallel browsers > Parallel-only failures), atau mode paralel dgn
        reason `crash`/`launch-error` (> Slots). Dibaca SEKALI, sebelum admisi.

        Histori tak terbaca, atau ber-ekor rusak (rekaman terbaru sel itu tak diketahui),
        juga memaksa sekuensial — mode yang temuannya tak butuh konfirmasi, jadi tebakan yang
        salah hanya memperlambat, tak pernah menyembunyikan temuan — dengan satu baris log."""
        forced = set()
        for ver in self.units:
            for b in cfg_browsers:
                path = self.pl.history_path(self.args.reports_dir, self.module_name, ver, b)
                try:
                    records, tail = self.pl.read_history(path, ver, b)
                except self.pl.PlanInputError as e:
                    self.log(f"peringatan: {e} — versi {ver} diadmisi biaya 1 sekuensial")
                    forced.add(ver)
                    break
                if tail:
                    self.log(f"peringatan: histori {ver}:{b} berekor rusak ({path}) — rekaman "
                             f"terbarunya tak diketahui; versi {ver} diadmisi biaya 1 sekuensial")
                    forced.add(ver)
                    break
                why = sequential_cause(records[-1]) if records else None
                if why is not None:
                    self.log(f"versi {ver}: rekaman terbaru {ver}:{b} = {why} — "
                             "diadmisi biaya 1 sekuensial (--sequential-browsers)")
                    forced.add(ver)
                    break
        return forced

    def _admit_cost(self, ver, free):
        """(biaya, sekuensial?) untuk kepala antrean dgn `free` slot bebas; None = tak muat.
        n engine: biaya n paralel bila n slot bebas (dan versi tak dipaksa sekuensial), else
        biaya 1 — `--sequential-browsers` bila n > 1."""
        n = len(self.engines_of[ver])
        if n > 1 and ver not in self.forced_seq and free >= n:
            return n, False
        if free >= 1:
            return 1, n > 1
        return None

    # --- log & detail ------------------------------------------------------------------
    def _budget_now(self):
        extra = (time.monotonic() - self.last_tick) if (self.accum and self.last_tick) else 0.0
        return self.budget + extra

    def _wait_detail(self):
        if self.note:
            return self.note
        base = ", ".join(self.tokens) or "-"
        if self.running:
            tail = "own queue"
        else:
            tail = f"budget {max(0, int(self._time_left()))}s left"
        ago = int(time.monotonic() - self.last_pass) if self.last_pass else 0
        return f"{base}; {tail}; last pass {ago}s ago"

    def _close_wait(self, ver, outcome):
        w = self.waits.get(ver)
        if w is None:
            return None
        res = w.end(outcome)
        name = self.wait_name.get(ver, "wait-slots")
        if name != "wait-slots":
            # tunggu kedua (fallback dingin CAP-5): `wait-slots#2`, bukan pengganti wait-slots
            return self.more[ver].setdefault(name, res)
        self.wait_res.setdefault(ver, res)
        return self.wait_res[ver]

    def _done_line(self, ver, detail, truncate=False):
        self.fl.progress_to(self.logs[ver], self.ver_of.get(ver, ver), "DONE", "", detail,
                            truncate=truncate)
        self.done_written.add(ver)

    # --- registry & lock ----------------------------------------------------------------
    @contextlib.contextmanager
    def _slots_lock(self):
        """`<tmp>/psm-locks/slots.lock`, flock blok. OSError = ps-run-layer sendiri meledak."""
        lock_dir = self.fl.LOCK_DIR
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock_path = lock_dir / "slots.lock"
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o666)
        # /tmp dibagi lintas user: tanpa ini user kedua tak bisa membuka lock (umask 022) dan
        # tiap run E2E-nya crash. Best-effort — hanya pemilik yang bisa chmod.
        for path, mode in ((lock_dir, 0o1777), (lock_path, 0o666)):
            try:
                os.chmod(path, mode)
            except OSError:
                pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # menutup fd melepas flock

    def _write_claims(self):
        claims = [dict(self.own_claims[u]) for u in self.units if u in self.own_claims]
        if not self.fl.job_update(slot_claims=claims) and not self.registry_warned:
            self.registry_warned = True
            self.log("peringatan: klaim slot gagal ditulis ke registry job — run lain baru "
                     "melihat klaim ini begitu container-nya jalan")

    def _foreign_claims(self):
        """[(job, run, cost)] klaim entri registry selain milik proses ini: entri HIDUP, atau
        entri ps-run-layer MATI yang Job ID-nya masih punya entri hidup lain (anaknya masih
        boot, belum ada container yang membawa klaim itu; grup B, B2)."""
        out = []
        try:
            registry = self.fl._registry_entries()
        except OSError as e:  # registry tak terbaca: klaim asing tak terlihat, admisi jalan terus
            if not self.registry_warned:
                self.registry_warned = True
                self.log(f"peringatan: registry job tak terbaca ({e}) — klaim run lain tak dihitung")
            return out
        for job, entries in registry.items():
            states = [self._entry_alive(e) for e in entries]
            for i, e in enumerate(entries):
                claims = e.get("slot_claims")
                if e.get("pid") == self.fl.OWNER_PID or not isinstance(claims, list) or not claims:
                    continue
                if not states[i] and not any(st for j, st in enumerate(states) if j != i):
                    continue
                for c in claims:
                    if isinstance(c, dict) and c.get("run"):
                        out.append((e.get("job") or job, str(c["run"]), c.get("cost")))
        return out

    def _entry_alive(self, e):
        try:
            return self.fl.entry_state(e)[0] == "alive"
        except Exception:  # noqa: BLE001 — entri asing rusak tak boleh mematikan admisi
            return False

    def _older_waiters(self):
        """[job] run ps-run-layer HIDUP lain yang menunggu slot lebih lama dari run ini
        (`slot_wait_since` lebih kecil; seri diputus PID) — tiap satu mendapat 1 slot cadangan
        (grup B, B3: FIFO antar-run, penunggu tertua pasti dapat slot berikutnya)."""
        if self.wait_since is None:
            return []
        try:
            registry = self.fl._registry_entries()
        except OSError:
            return []
        mine = (self.wait_since, self.fl.OWNER_PID)
        out = []
        for job, entries in registry.items():
            for e in entries:
                since = e.get("slot_wait_since")
                if e.get("pid") == self.fl.OWNER_PID or isinstance(since, bool) \
                        or not isinstance(since, (int, float)):
                    continue
                pid = e.get("pid") if isinstance(e.get("pid"), int) else 0
                if (since, pid) < mine and self._entry_alive(e):
                    out.append(e.get("job") or job)
        return out

    def _publish_wait(self):
        """`slot_wait_since` di entri registry = sejak kapan run ini menunggu, selama ada versi
        antre & admisi berjalan; None begitu antrean kosong (B3)."""
        want = self.wait_since if (self.queue and self._admitting()) else None
        if want != self.published_wait:
            if self.fl.job_update(slot_wait_since=want) or want is None:
                self.published_wait = want

    # --- rekaman ------------------------------------------------------------------------
    def _append(self, rec, force=False):
        """Append satu rekaman. Sesudah galat append pertama hanya `force` (rekaman anak yang
        di-reap) yang masih dicoba; not-run/no-slots tidak lagi."""
        if self.append_error and not force:
            return False
        path = self.pl.history_path(self.args.reports_dir, self.module_name, rec["version"],
                                    rec["browser"])
        try:
            self.pl.append_record(path, rec)
        except self.pl.PlanInputError as e:
            if self.append_error is None:
                self.append_error = str(e)
                # Admisi berhenti; tak ada not-run/no-slots menyusul; tunggu terbuka = cancelled.
                for v in list(self.queue):
                    self._close_wait(v, "cancelled")
                self.queue = []
            return False
        self.appended.append(f"{rec['version']}:{rec['browser']}")
        self.states.append(rec["state"])
        self.cells[f"{rec['version']}:{rec['browser']}"] = {
            "state": rec["state"], "reason": rec.get("reason"), "history": str(path)}
        if self.args.verbose:
            self.log(f"  {rec['version']}:{rec['browser']} -> {rec['state']}"
                     + (f" ({rec['reason']})" if rec["reason"] else ""))
        return True

    def _unstarted_records(self, reason, state, errors=None, outcome="cancelled"):
        """Rekaman tiap sel yang masih antre (urutan rencana); antrean dikosongkan. Return
        [(versi, semua-tertulis?)]. A split cell gets one record, from its first unit; the other
        queued shards of it only close their wait. Shards of a cell that has started are not
        touched here (see `_drop_started`)."""
        out = []
        for ver in [u for u in self.queue if not self._started(u)]:
            if self.append_error:
                break
            self._close_wait(ver, outcome)
            if ver != self.base_of[ver]:
                out.append((ver, True))
                continue
            self.finished.add(ver)
            decided = utc_now()
            ok = True
            for e in self.engines_of[ver]:
                rec = build_record(self.pl, self.ver_of[ver], e, vres=None, cell=None,
                                   reason=reason,
                                   admitted=decided, ctx=self.ctx, state=state, errors=errors,
                                   wait=self.wait_res.get(ver), phases=self.more.get(ver))
                ok = self._append(rec) and ok
            out.append((ver, ok))
        self.queue = [] if self.append_error else [u for u in self.queue if self._started(u)]
        return out

    def _started(self, unit):
        """True once any shard of this unit's SPLIT cell was admitted (a cold fallback of a warm
        cell is queued again too, but it is one unit and keeps the ordinary rules)."""
        shards = self.shards_of[self.base_of[unit]]
        return len(shards) > 1 and any(u in self.admitted for u in shards)

    def _drop_started(self, reason, outcome):
        """Take the queued shards of started cells out of the queue; their cells end without them."""
        dropped, self.queue = list(self.queue), []
        for unit in dropped:
            self._close_wait(unit, outcome)
            self.shard_out[unit] = {"missing": reason}
            self._done_line(unit, f"rc={reason.split()[0]}")
        for base in dict.fromkeys(self.base_of[u] for u in dropped):
            self._finish_cell(base)

    def _fire(self, reason):
        """Pemicu fail-fast / exit 2: sel yang belum dimulai -> not-run (alasan PERTAMA menang)."""
        if self.trigger is not None:
            if self.exit2:  # nothing is admitted any more: the kept shards must leave the queue
                self._drop_started(reason, "cancelled")
            return
        self.trigger = reason
        if self.append_error:
            return
        n = sum(1 for u in self.queue if not self._started(u))
        self.log(f"{reason}: {n} versi antre tak dimulai (not-run); anak yang "
                 "sedang jalan ditunggu")
        for ver, ok in self._unstarted_records(reason, "not-run"):
            if ok:
                # wait-slots (cancelled) sudah ditutup; log versi yang tak satu sel pun mulai
                # dikosongkan jadi satu baris DONE, tanpa sisa baris run lain.
                self._done_line(ver, f"rc=not-run {reason}", truncate=True)
        if self.exit2:
            self._drop_started(reason, "cancelled")

    def _no_slots(self):
        errors = list(self.tokens)
        self.log(f"no-slots: cap {self.slots} slot penuh selama {int(self._budget_now())}s — "
                 f"{len(self.queue)} versi tak dimulai ({', '.join(errors) or '-'})")
        for ver, ok in self._unstarted_records("no-slots", "inconclusive", errors=errors,
                                               outcome="no-slots"):
            if ok:
                self._done_line(ver, "rc=no-slots")
        self._drop_started("no-slots", "no-slots")

    def _time_left(self):
        """Seconds until `no-slots`. Slots held by other runs come free in time, so that wait is
        long; a daemon that cannot even be counted gets the startup limit, counted from the
        first failure in a row. Longer while a started cell still waits for its other shards."""
        failing = self.count_failing_since is not None
        limit = self.limit if failing else self.slot_wait
        if any(self._started(u) for u in self.queue):
            limit = max(limit, E2E_SHARD_WAIT)
        waited = time.monotonic() - self.count_failing_since if failing else self._budget_now()
        return limit - waited

    # --- reap ---------------------------------------------------------------------------
    def _release_claim(self, ver):
        if ver in self.own_claims:
            try:
                with self._slots_lock():
                    del self.own_claims[ver]
                    self._write_claims()
            except OSError as e:
                # Lock tak bisa dibuka: klaim tetap dilepas di memori; rekaman anak tetap di-append.
                self.own_claims.pop(ver, None)
                self.log(f"peringatan: klaim slot {ver} dilepas tanpa slots.lock ({e})")

    def _child_payload(self, ver, rc):
        if rc is None:
            return None
        try:
            return json.loads(Path(self.outs[ver]).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None

    def _child_records(self, ver, payload, missing="crash"):
        return records_for_child(self.pl, self.ver_of[ver], self.engines_of[ver], payload,
                                 self.admitted[ver], self.ctx, self.log,
                                 run_id=self.rec_run_id.get(ver, self.claim_of[ver]),
                                 wait=self.wait_res.get(ver), phases=self.more.get(ver),
                                 keeper_boot=self.rec_keeper_boot.get(ver), missing=missing,
                                 isolated=self.isolated)

    def _on_reaped(self, ver, rc):
        self.settled.add(ver)
        self.reaped[ver] = rc
        self._release_claim(ver)
        if len(self.shards_of[self.base_of[ver]]) > 1:
            self._on_shard_reaped(ver, rc)
            return
        if rc in STOPPED_CODES:
            # SIGTERM ke SATU anak (bukan --stop-job pemanggil ini) hanya membuat versi itu tak
            # berbukti: saudaranya tetap jalan & di-append. Hanya JobStopped milik proses ini
            # sendiri yang menghentikan seluruh run (exit 143). Sel diadmisi yang tak ditinggali
            # hasil anak = `stopped` (Evidence record > Storage).
            self.log(f"versi {ver}: anak dihentikan (rc={rc}) — sel tanpa hasil = stopped")
            self.child_stopped.append(ver)
            for rec in self._child_records(ver, self._child_payload(ver, rc), missing="stopped"):
                self._append(rec, force=True)
            return
        payload = self._child_payload(ver, rc)
        if rc == 2 and is_input_error(payload):
            self.log(f"error: versi {ver}: anak menolak input (exit 2) — baca stderr-nya; tak ada "
                     "anak baru dimulai")
            self.exit2 = self.keep = True
            self._fire(f"input-error after {self.ver_of[ver]}")
            return
        if rc == 2:
            # Tanpa sentinel: exit 2 milik `uv run` sendiri (resolve/cache/izin) — infra, bukan
            # input. Sel diadmisi = crash (folder output disimpan); anak berikutnya tetap jalan.
            self.log(f"versi {ver}: anak exit 2 TANPA sentinel input-error — kegagalan `uv run` "
                     "(resolve/cache/izin), sel diadmisi = crash")
            payload = None
        if isinstance(payload, dict) and payload.get("status") == "skipped":
            reason = payload.get("reason")
            self.log(f"versi {ver}: anak melaporkan skipped ({reason}) — tak ada rekaman")
            self.skipped.append(reason)
            return
        records = self._child_records(ver, payload)
        for rec in records:
            self._join_reused(ver, rec)
        if any(r["reason"] == "crash" for r in records):
            self.keep = True
        failed = None
        for rec in records:
            # Rekaman anak yang di-reap tetap DICOBA walau append lain sudah gagal.
            if self._append(rec, force=True) and rec["state"] == "fail" and failed is None:
                failed = rec["browser"]  # engine gagal pertama, urutan psm_e2e_browsers
        if failed is not None:
            self._fire(f"fail-fast after {self.ver_of[ver]}:{failed}")

    # --- split cells (ps-e2e-parts.py) ---------------------------------------------------
    def _on_shard_reaped(self, unit, rc):
        """One shard of a split cell is done: keep its result, and write the cell's record once
        no shard of it is queued or running. A shard with findings fires fail-fast at once."""
        base, ver = self.base_of[unit], self.ver_of[unit]
        engine = self.engines_of[unit][0]
        payload = self._child_payload(unit, rc)
        if rc == 2 and is_input_error(payload):
            self.log(f"error: versi {unit}: anak menolak input (exit 2) — baca stderr-nya; tak ada "
                     "anak baru dimulai")
            self.finished.add(base)
            self.exit2 = self.keep = True
            self._fire(f"input-error after {ver}")
            return
        missing = "crash"
        if rc in STOPPED_CODES:
            self.log(f"versi {unit}: anak dihentikan (rc={rc}) — shard tanpa hasil = stopped")
            self.child_stopped.append(unit)
            missing = "stopped"
        out = {"missing": missing}
        if rc == 2:
            self.log(f"versi {unit}: anak exit 2 TANPA sentinel input-error — kegagalan `uv run` "
                     "(resolve/cache/izin), shard ini = crash")
        elif isinstance(payload, dict) and payload.get("status") == "skipped":
            out["skipped"] = payload.get("reason")
        elif child_shape_ok(payload, ver):
            vres = payload["versions"][ver]
            if engine in vres["cells"]:
                out = {"vres": vres, "cell": vres["cells"][engine], "missing": None}
            elif engine not in (payload.get("browsers_available") or [engine]):
                out = {"missing": "browser-unavailable"}
        if out["missing"] == "crash" and "skipped" not in out:
            self.keep = True
        self.shard_out[unit] = out
        if (out.get("cell") or {}).get("findings"):
            self._fire(f"fail-fast after {ver}:{engine}")
        self._finish_cell(base)

    def _finish_cell(self, base):
        """Write the one record of a split cell, if all its shards are done."""
        units = self.shards_of[base]
        if base in self.finished or any(u in self.queue for u in units) \
                or any(u in units for u in self.running.values()):
            return
        self.finished.add(base)
        ver, engine = self.ver_of[base], self.engines_of[base][0]
        outs = [self.shard_out.get(u) or {"missing": "not-run"} for u in units]
        if all("skipped" in o for o in outs):
            self.log(f"versi {base}: anak melaporkan skipped ({outs[0]['skipped']}) — tak ada rekaman")
            self.skipped.append(outs[0]["skipped"])
            return
        parts, part = self.pl.e2e_parts(), self.part_of[base]
        one = parts.merge_cell(engine, outs, part["authored"], self.pl.derive_state)
        waits = {f"wait-slots#s{k}": self.wait_res[u]
                 for k, u in enumerate(units) if k and self.wait_res.get(u)}
        rec = build_record(self.pl, ver, engine, vres=one["vres"], cell=one["cell"],
                           reason=one["reason"], admitted=self.admitted.get(base) or utc_now(),
                           ctx=self.ctx, run_id=self.claim_of[base],
                           wait=self.wait_res.get(base), phases=waits)
        if one["vres"] is not None:
            rec["browser_mode"] = ISOLATED_MODE
        rec["shards"] = [
            {"run_id": self.claim_of[u], "missing": o["missing"],
             "scenarios": len((o.get("cell") or {}).get("scenarios_run") or []),
             "seconds": self._cell_seconds(o.get("cell"))} for u, o in zip(units, outs)]
        self._join_reused(base, rec)
        lost = [f"{u} ({o['missing']})" for u, o in zip(units, outs) if o["missing"]]
        self.log(f"{ver}:{engine}: {len(units)} containers joined -> {rec['state']}"
                 + (f"; without a result: {', '.join(lost)}" if lost else ""))
        if self._append(rec, force=True) and rec["state"] == "fail":
            self._fire(f"fail-fast after {ver}:{engine}")

    def _cell_seconds(self, cell):
        t0, t1 = (self.pl.parse_utc((cell or {}).get(k)) for k in ("started_at", "finished_at"))
        return round((t1 - t0).total_seconds(), 1) if t0 and t1 else None

    def _join_reused(self, unit, rec):
        """`--scenario-reuse`: complete the record with the old results of the specs left out."""
        part = self.part_of.get(self.base_of[unit])
        if not part or part.get("reuse") is None:
            return
        why = self.pl.e2e_parts().merge_reused(rec, part["reuse"], part["authored"])
        if why:
            self.log(f"{rec['version']}:{rec['browser']}: old results not joined ({why}) — the "
                     "record stays partial")

    def _reap(self, fut):
        ver = self.running.pop(fut)
        if fut is self.warm_future:
            self._on_warm_reaped(ver, fut)
        else:
            self._reap_rc(ver, fut)

    def stop_in_flight(self):
        """JobStopped run ini (thread utama, sesudah anak disinyal & on_stop, sebelum finish):
        tiap versi diadmisi yang hasilnya belum final mendapat rekamannya SEKARANG — `--stop-job`
        men-SIGKILL runner sesudah JOB_STOP_GRACE, jadi tak menunggu anak keluar. Future yang
        sudah selesai di-reap biasa (anak yang selesai tepat sebelum stop tetap tercatat; task
        warm hanya tahap `child`); selain itu tiap sel diadmisinya `stopped`. Versi yang future-
        nya masih jalan tetap di `running`, jadi finish() tak menulis DONE selagi anaknya masih
        menulis log."""
        fut_of = {v: f for f, v in self.running.items()}
        for ver in self.units:
            if ver in self.settled or ver in self.queue or ver not in self.admitted:
                continue
            fut = fut_of.get(ver)
            try:
                if fut is not None and fut.done():
                    if fut is not self.warm_future:
                        self.running.pop(fut)
                        self._reap_rc(ver, fut)
                        continue
                    if not fut.exception() and fut.result()[0] == "child":
                        self.running.pop(fut)
                        self._on_warm_reaped(ver, fut)
                        continue
                self.settled.add(ver)
                base = self.base_of[ver]
                if base in self.finished:
                    continue
                if len(self.shards_of[base]) > 1:
                    self.finished.add(base)  # one `stopped` record for the whole cell
                warm = fut is not None and fut is self.warm_future
                run_id = (self.iter_run_id if warm and self.iter_run_id
                          else self.rec_run_id.get(ver, self.claim_of[ver]))
                boot = self.keeper_boot if warm and self.warm_spawned else None
                self.log(f"dihentikan: versi {ver} belum selesai — sel "
                         f"{', '.join(self.engines_of[ver])} = stopped")
                for e in self.engines_of[ver]:
                    self._append(build_record(self.pl, self.ver_of[ver], e, vres=None, cell=None,
                                              reason="stopped", admitted=self.admitted[ver],
                                              ctx=self.ctx, run_id=run_id,
                                              wait=self.wait_res.get(ver),
                                              phases=self.more.get(ver), keeper_boot=boot),
                                 force=True)
            except Exception as e:  # noqa: BLE001 — stop tetap berakhir 143
                self.log(f"peringatan: rekaman stopped versi {ver} gagal ({e})")
        # A split cell whose running shards all ended just now while others were still queued.
        for base, units in self.shards_of.items():
            if len(units) > 1 and base not in self.finished and self._started(base):
                self.finished.add(base)
                try:
                    self._append(build_record(
                        self.pl, self.ver_of[base], self.engines_of[base][0], vres=None, cell=None,
                        reason="stopped", admitted=self.admitted.get(base) or utc_now(),
                        ctx=self.ctx, run_id=self.claim_of[base], wait=self.wait_res.get(base)),
                        force=True)
                except Exception as e:  # noqa: BLE001 - the stop still ends with 143
                    self.log(f"peringatan: rekaman stopped versi {base} gagal ({e})")

    def _reap_rc(self, ver, fut):
        try:
            rc = fut.result()
        except Exception:  # runner meledak = anak tanpa output (crash), bukan crash kita
            rc = None
        self._on_reaped(ver, rc)

    # --- admisi -------------------------------------------------------------------------
    def _admitting(self):
        # After a fail-fast the queue holds only shards of started cells: those still run.
        return self.append_error is None and not self.exit2 \
            and (self.trigger is None or bool(self.queue))

    def _pass(self, ex):
        """Satu pass admisi: SATU hitungan docker SEBELUM slots.lock (daemon lambat tak membuat
        sesi lain antre di lock), lalu di bawah lock: klaim dibaca ulang, admisi kepala antrean.
        Hitungan basi hanya keliru ke arah aman: container yang mulai sesudah hitungan punya
        klaim yang dibaca di bawah lock (terhitung lewat klaim), container yang berhenti tetap
        terhitung (grup B, B5)."""
        used, counted, err = self.fl.daemon_slot_usage()
        with self._slots_lock():
            claims = self._foreign_claims()
            self.last_pass = time.monotonic()
            self.note = None
            if err is None or self.running:
                self.count_failing_since = None
            elif self.count_failing_since is None:
                self.count_failing_since = self.last_pass
            if err is not None:
                # Hitungan gagal/timeout = cap penuh (tak ada yang diadmisi).
                self.tokens = [f"docker count failed: {_count_error_tail(err)}"]
                return
            live_runs = {c["run"] for c in counted if c.get("run")}
            tokens = [f"{c.get('job') or '?'}@{c.get('host') or '?'}={c['cost'] or '?'}"
                      for c in counted]
            total = used
            own = [(self.ctx["job_id"], c["run"], c["cost"]) for c in self.own_claims.values()]
            for job, run, cost in claims + own:
                if run in live_runs:
                    continue  # container-nya sudah jalan & terhitung lewat psm.slots
                val = self.fl.slot_cost_value(cost)
                total += val or 1
                tokens.append(f"claim:{job}/{run}={val or '?'}")
            older = self._older_waiters()
            if older:
                tokens.extend(f"reserve:{job}=1" for job in older)
            reserve = len(older)
            while self.queue:
                ver = self.queue[0]
                adm = self._admit_cost(ver, self.slots - total - reserve)
                if adm is None:
                    break
                cost, seq = adm
                # Admisi = bagian kritis: JobStopped antara pop antrean dan `running[...] = ver`
                # membuat sel diadmisi (anak mungkin sudah lahir) tanpa rekaman `stopped`.
                with sigterm_deferred():
                    total += self._admit_one(ex, ver, cost, seq, total, tokens)
            self.tokens = tokens

    def _admit_one(self, ex, ver, cost, seq, total, tokens):
        """Admisi kepala antrean (slots.lock dipegang). Return slot yang dibebankan."""
        self.queue.pop(0)
        if self.warm and ver == self.warm_ver and self.warm_kind == "keeper":
            charged = self._admit_keeper(ver, tokens)
            if charged is not None:
                return charged
            # WARM_DIR tak tepercaya di lookup ulang: sel dingin biasa (kind `cold`).
        self.cmds[ver] = [*self.base_cmds[ver], "--slot-cost", str(cost),
                          *(["--sequential-browsers"] if seq else [])]
        if seq and ver not in self.forced_seq:
            self.log(f"versi {ver}: {self.slots - total} slot bebas < "
                     f"{len(self.engines_of[ver])} engine — diadmisi biaya 1, browser "
                     "berurutan (--sequential-browsers)")
        self.own_claims[ver] = {"run": self.claim_of[ver], "cost": cost}
        self._write_claims()
        tokens.append(f"claim:{self.ctx['job_id']}/{self.claim_of[ver]}={cost}")
        self._close_wait(ver, "ok")
        self.admitted[ver] = utc_now()
        self.running[ex.submit(_spawn, self.cmds[ver])] = ver
        return cost

    def _cleanup(self):
        """`--cleanup-orphans` di dalam wait-slots: sebelum hitungan pertama, lalu diulang paling
        sering tiap CLEANUP_REPEAT dtk selagi versi masih antre (B1). Hanya menghapus yang
        pemiliknya terbukti mati; galatnya tak pernah menggagalkan run."""
        self.last_cleanup = time.monotonic()
        try:
            res = self.fl.cleanup_orphans()
            self.log(f"cleanup-orphans otomatis: {res.get('status')} — dihapus "
                     f"{len(res.get('removed') or [])}, dilewati {len(res.get('skipped') or [])}, "
                     f"galat {len(res.get('errors') or [])}, entri registry mati dibuang "
                     f"{res.get('registry_pruned') or 0}, folder compose mati dibuang "
                     f"{res.get('tmpdirs_pruned') or 0}")
        except Exception as e:  # noqa: BLE001 — pembersihan tak boleh menggagalkan run
            self.log(f"cleanup-orphans otomatis gagal (diabaikan): {e}")

    def _tick(self):
        now = time.monotonic()
        if self.accum and self.last_tick is not None:
            self.budget += now - self.last_tick
        self.last_tick = now

    def loop(self):
        """Jalankan run; JobStopped/exception merambat ke pemanggil (finish() menutup log)."""
        # Tiap log versi antre dikosongkan lalu LANGSUNG membuka wait-slots, jadi log antre tak
        # pernah sunyi; pembersihan jalan di dalam fase itu (di luar jam no-slots).
        self.note = "cleanup-orphans running"
        for ver in self.units:
            self.fl.progress_reset(self.logs[ver])
            others = self.shards_of.get(ver, [])[1:]
            if others:
                # ps-watch follows the logs named here, so the watch command stays one per cell.
                self.fl.progress_to(self.logs[ver], self.ver_of[ver], "SHARDS",
                                    str(len(others) + 1), ",".join(self.logs[u] for u in others))
            self.queue.append(ver)
            # Daftarkan DULU baru start(): JobStopped di tengah start() tetap ditutup finish().
            self.waits[ver] = self.fl.wait_phase(self.logs[ver], self.ver_of[ver], "wait-slots",
                                                 self._wait_detail)
            self.waits[ver].start()
        self._cleanup()
        self.wait_since = time.time()
        self.ex = ThreadPoolExecutor(max_workers=max(1, len(self.units)))
        # Teardown (CAP-5): keeper owner ini untuk module ini — run tanpa --warm: semua versi;
        # run --warm: versi lain — dihentikan DI DALAM wait-slots pertama, sebelum hitungan
        # pertama; lalu lookup run --warm yang menetapkan kind sel.
        self.note = "stopping keepers"
        self._teardown_keepers()
        if self.warm:
            self._warm_first_lookup()
        self.note = "first count pending"
        first = True
        while self.queue or self.running:
            if not first:
                if self.running:
                    wait(list(self.running), timeout=SLOT_POLL, return_when=FIRST_COMPLETED)
                else:
                    time.sleep(SLOT_POLL)
            first = False
            self._tick()
            if self.warm and self.warm_flag.is_set():
                # session.json terlihat / keeper keluar: klaim keeper dilepas di thread utama.
                self.warm_flag.clear()
                self._release_claim(self.warm_ver)
            done = sorted((f for f in self.running if f.done()),
                          key=lambda f: self.order[self.running[f]])
            for fut in done:
                # Reap = bagian kritis: JobStopped di tengahnya (sesudah pop, sebelum/di antara
                # append) membuat sel tanpa rekaman atau dobel dengan rekaman `stopped`.
                with sigterm_deferred():
                    self._reap(fut)
            if self.queue and self._admitting():
                self._publish_wait()
                self._pass(self.ex)
                if self.queue and self._admitting() \
                        and time.monotonic() - self.last_cleanup >= CLEANUP_REPEAT:
                    # B1: container yang bocor di tengah run (pemilik mati) tak menahan slot
                    # sampai run berikutnya — cleanup diulang selagi masih ada yang antre.
                    self.note = "cleanup-orphans running"
                    self._cleanup()
                    self.note = None
            if self.queue and self._admitting() and not self.running \
                    and self._time_left() <= 0:
                self._no_slots()
            self._publish_wait()
            self.accum = bool(self.queue) and not self.running and self._admitting()

    # --- container warm (CAP-5, cell-contract.md > Warm container) ------------------------
    def _lookup(self):
        """Lookup keeper owner ini untuk (module realpath, V). Return (status, warm_id|alasan,
        info, punya session.json?) — status `untrusted` (WARM_DIR, `create`), `live` atau `none`.
        Keeper `dead` dihapus direktorinya (container ke --cleanup-orphans) dan tak dihitung;
        `foreign` tak pernah disentuh. Pemanggil memegang slots.lock."""
        fl = self.fl
        status, why = fl.warm_dir_status(create=True)
        if status != "trusted":
            return "untrusted", why, None, False
        ver = self.warm_ver
        for wid, info, has_s in warm_candidates(fl, self.args.session, self.module_real,
                                                lambda v: v == ver):
            state = keeper_liveness(fl, wid, info)
            if state == "live":
                return "live", wid, info, has_s
            if state == "dead":
                delete_warm(fl, wid)
        return "none", None, None, False

    def _teardown_keepers(self):
        """Teardown: keeper HIDUP owner ini (`--session`) untuk module ini — semua versi, atau
        versi selain V pada run `--warm` — dihentikan satu per satu (Keeper stop). Pindai di
        bawah slots.lock (dilepas selama menghentikan); yang mati dihapus direktorinya, lalu
        sisa keeper mati sesi mana pun disapu (`sweep_dead_warm`) dan log keeper module ini
        yang > 7 hari dipangkas (`prune_keeper_logs`)."""
        fl = self.fl
        version_ok = (lambda v: v != self.warm_ver) if self.warm else (lambda v: True)
        stops = []
        with self._slots_lock():
            if fl.warm_dir_status()[0] == "trusted":
                for wid, info, _s in warm_candidates(fl, self.args.session, self.module_real,
                                                     version_ok):
                    state = keeper_liveness(fl, wid, info)
                    if state == "live":
                        stops.append((wid, info))
                    elif state == "dead":
                        delete_warm(fl, wid)
                swept = sweep_dead_warm(fl, skip_owner=self.args.session)
                if swept:
                    self.log(f"teardown: {len(swept)} sisa keeper mati (sesi mana pun) dihapus "
                             f"dari {fl.WARM_DIR}: {', '.join(swept)}")
        pruned = prune_keeper_logs(self.args.reports_dir, self.module_name)
        if pruned:
            self.log(f"teardown: {pruned} log keeper > {KEEPER_LOG_RETENTION // 86400} hari "
                     "dihapus dari folder laporan")
        for wid, info in stops:
            self.log(f"teardown: keeper {wid} (versi {info.get('version')}) milik sesi ini "
                     "dihentikan sebelum hitungan slot")
            self._keeper_stop(wid, info)

    def _keeper_stop(self, wid, info=None, proc=None, bounded=False):
        """Keeper stop: `fl.stop_job(warm-id)`. Keeper yang menelurkan run ini disinyal & ditunggu
        lewat Popen-nya dulu; keeper yang hidup HANYA lewat `starting` (belum ada entri registry)
        di-SIGTERM `keeper_pid`-nya (dicek ulang aturan live), ditunggu <= JOB_STOP_GRACE, SIGKILL
        sesudahnya. Galat dilog, tak pernah fatal.

        `bounded` (jalur stop / crash run ini sendiri): tunggu <= WARM_STOP_BOUND (bukan
        JOB_STOP_GRACE) dan `fl.stop_job(grace=WARM_STOP_JOB_GRACE)`, supaya runner masih sampai
        `finish` & exit 143 sebelum --stop-job luar men-SIGKILL-nya."""
        fl = self.fl
        grace = WARM_STOP_BOUND if bounded else fl.JOB_STOP_GRACE
        try:
            if proc is not None:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=grace)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=2 if bounded else 10)
                        except subprocess.TimeoutExpired:
                            pass
            elif info is not None:
                try:
                    has_entry = bool(fl._registry_entries(wid).get(wid))
                except OSError:
                    has_entry = False
                pid = info.get("keeper_pid")
                if not has_entry and keeper_liveness(fl, wid, info) == "live":
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except OSError as e:
                        self.log(f"peringatan: SIGTERM keeper {wid} (pid {pid}) gagal ({e})")
                    deadline = time.monotonic() + grace
                    while time.monotonic() < deadline and keeper_liveness(fl, wid, info) == "live":
                        time.sleep(0.2)
                    if keeper_liveness(fl, wid, info) == "live":
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except OSError:
                            pass
            res = fl.stop_job(wid, grace=WARM_STOP_JOB_GRACE) if bounded else fl.stop_job(wid)
            self.log(f"keeper {wid} dihentikan (--stop-job: {res.get('status')})")
        except Exception as e:  # noqa: BLE001 — keeper stop tak boleh mematikan run
            self.log(f"peringatan: keeper {wid} gagal dihentikan ({e})")

    def _log_job_ids(self):
        self.log(f"warm: job {self.ctx['job_id']} + warm job {self.warm_id} (keeper "
                 f"{self.warm_ver}; hentikan: ps-flashlight-run.py --stop-job {self.warm_id})")

    def _submit_warm(self):
        self.warm_future = self.ex.submit(self._warm_task)
        self.running[self.warm_future] = self.warm_ver

    def _to_attach(self, wid, info, has_session):
        """Sel `attach`: keeper hidup ada — tak diadmisi slot; wait-slots ditutup `ok` & sel
        dianggap diadmisi SAAT itu. Tanpa session.json (keeper masih `starting`) = keeper-wait."""
        ver = self.warm_ver
        with self.kw_lock:
            self.warm_kind = "attach"
            self.warm_id, self.warm_info = wid, info
            self.kw_window = not has_session
        self._close_wait(ver, "ok")
        self.admitted[ver] = utc_now()
        self._log_job_ids()
        self._submit_warm()

    def _warm_first_lookup(self):
        """Lookup pertama (di wait-slots pertama, sesudah cleanup & Teardown) yang menetapkan kind."""
        ver = self.warm_ver
        with self._slots_lock():
            status, wid, info, has_s = self._lookup()
            if status == "untrusted":
                self.log(f"warm-dir-untrusted: {self.fl.WARM_DIR} ({wid}) — sel {ver} boot dingin, "
                         "tanpa keeper")
                self.warm_kind = "cold"
            elif status == "live":
                self.queue.remove(ver)
                self._to_attach(wid, info, has_s)
            else:
                self.warm_kind = "keeper"

    def _warm_record(self, ver, reason, errors, boot_phases, boot_id, run_id):
        """Rekaman `keeper-start` / `stopped` keeper-wait: `boot: warm`, fase wait-slots (+
        keeper-wait), `errors`/`boot_phases` diberikan, `keeper_boot` null."""
        rec = build_record(self.pl, ver, self.engines_of[ver][0], vres=None, cell=None,
                           reason=reason, admitted=self.admitted.get(ver) or utc_now(),
                           ctx=self.ctx, run_id=run_id, errors=errors,
                           wait=self.wait_res.get(ver), phases=self.more.get(ver))
        rec.update(boot="warm", boot_id=boot_id, boot_phases=boot_phases)
        return rec

    def _admit_keeper(self, ver, tokens):
        """Admisi sel `keeper` (biaya 1) di bawah slots.lock. Lookup diulang: keeper ditemukan ->
        `attach` (klaim tak diambil, return 0); WARM_DIR tak tepercaya -> None (sel dingin biasa);
        else spawn keeper (return biaya yang tetap diklaim)."""
        status, wid, info, has_s = self._lookup()
        if status == "untrusted":
            self.log(f"warm-dir-untrusted: {self.fl.WARM_DIR} ({wid}) — sel {ver} boot dingin, "
                     "tanpa keeper")
            self.warm_kind = "cold"
            return None
        if status == "live":
            self._to_attach(wid, info, has_s)
            return 0
        return self._spawn_keeper(ver, tokens)

    def _spawn_keeper(self, ver, tokens):
        """Spawn keeper di bawah slots.lock: klaim RUN_ID (biaya 1), direktori warm dibuat SEBELUM
        Popen, `starting` ditulis SESUDAHNYA. Gagal buat direktori / log stderr / Popen: direktori
        dihapus, klaim dilepas, rekaman `keeper-start` (tanpa keeper-wait). Return biaya diklaim."""
        fl = self.fl
        wid = fl.make_job_id(self.module_name, "e2e-warm")
        claim = self.claim_of[ver]
        self.own_claims[ver] = {"run": claim, "cost": 1}
        self._write_claims()
        tokens.append(f"claim:{self.ctx['job_id']}/{claim}=1")
        self._close_wait(ver, "ok")
        self.admitted[ver] = utc_now()
        with self.kw_lock:  # warm-id disimpan SEBELUM Popen: JobStopped sejak kini = keeper-wait
            self.warm_kind = "keeper"
            self.warm_id, self.warm_spawned, self.kw_window = wid, True, True
        d = fl.WARM_DIR / wid
        reports = Path(self.args.reports_dir)
        cmd = [sys.executable, str(self.script), self.args.module, "--versions", ver,
               "--keep-warm", "--job-id", wid, "--run-id", claim, "--slot-cost", "1",
               "--progress-file", str(reports / f"{wid}.progress.log"),
               "--warm-ttl", str(self.warm_ttl), "--warm-owner", self.args.session,
               "-o", str(fl.WARM_DIR / f"{wid}.result.json"), *self.extra]
        created = False
        # SIGTERM ditunda dari mkdir sampai warm_proc/warm_info tersimpan: JobStopped sesudahnya
        # menemukan handle Popen keeper (on_stop -> Keeper stop), bukan keeper yatim sampai TTL.
        with sigterm_deferred():
            try:
                os.mkdir(d, 0o700)
                created = True
                with open(reports / f"{wid}.stderr.log", "ab") as err_fh:
                    self.warm_proc = _keeper_popen(cmd, err_fh)
            except OSError as e:
                if created:
                    shutil.rmtree(d, ignore_errors=True)
                with self.kw_lock:
                    self.kw_window = False
                self.own_claims.pop(ver, None)
                self._write_claims()
                self.log(f"keeper-start: keeper {wid} gagal di-spawn ({e})")
                self._append(self._warm_record(ver, "keeper-start",
                                               [f"keeper spawn failed: {e}"], None, claim, claim))
                return 0
            starting = {"owner": self.args.session, "module": self.module_real, "version": ver,
                        "keeper_pid": self.warm_proc.pid}
            try:
                fl.write_private_json(d / fl.WARM_STARTING, starting)
            except OSError as e:
                self.log(f"peringatan: `starting` keeper {wid} gagal ditulis ({e}) — run lain "
                         "baru mengenali keeper ini begitu session.json ada")
            self.warm_info = starting
        self._log_job_ids()
        self._submit_warm()
        return 1

    # task executor: keeper-wait -> attach -> pre-iteration check -> iterasi
    def _fallback(self, reason, detail):
        self.log(f"{reason}: {detail} — sel {self.warm_ver} boot dingin (fallback)")
        return ("fallback", reason)

    def _close_kw(self, outcome):
        """Tutup keeper-wait (task) — hanya bila Event stop BELUM diset (satu kunci dgn thread
        utama: tepat satu menang). Lalu tandai versi (klaim keeper dilepas thread utama)."""
        with self.kw_lock:
            if self.stop_event.is_set():
                return False
            if self.kw_phase is not None:
                self.more[self.warm_ver]["keeper-wait"] = self.kw_phase.end(outcome)
            self.kw_closed, self.kw_window = True, False
        self.warm_flag.set()
        return True

    def _warm_task(self):
        """Satu task executor. Return ("child", rc) | ("keeper-start", errors, boot_phases) |
        ("fallback", alasan) | ("input-error", rc) | ("stopped",) (Event: tanpa efek samping)."""
        try:
            if self.kw_window:
                out = self._keeper_wait()
                if out is not None:
                    return out
            return self._attach_run()
        except Exception as e:  # noqa: BLE001 — jaring terakhir: galat executor = fallback
            self.log(f"warm-error: {type(e).__name__}: {e}")
            return ("fallback", "warm-error")

    def _keeper_wait(self):
        """Fase `keeper-wait` (log versi, ALIVE menyebut log keeper). Tick <= KEEPER_WAIT_TICK:
        Event -> kembali tanpa efek; session.json DICEK SEBELUM keluarnya keeper. None = lanjut
        attach."""
        fl, ver, wid = self.fl, self.warm_ver, self.warm_id
        d = fl.WARM_DIR / wid
        keeper_log = str(Path(self.args.reports_dir) / f"{wid}.progress.log")
        try:
            with self.kw_lock:
                if self.stop_event.is_set():
                    return ("stopped",)
                self.kw_phase = fl.wait_phase(self.logs[ver], ver, "keeper-wait",
                                              f"keeper {wid} log {keeper_log}")
                self.kw_phase.start()
            while True:
                if self.stop_event.is_set():
                    return ("stopped",)
                if os.path.lexists(d / fl.WARM_SESSION):
                    return None if self._close_kw("ok") else ("stopped",)
                if self.warm_proc is not None:
                    rc = self.warm_proc.poll()
                    if rc is not None:
                        return self._keeper_exited(rc)
                elif keeper_liveness(fl, wid, self.warm_info) != "live":
                    if not self._close_kw("keeper-gone"):
                        return ("stopped",)
                    return self._fallback("keeper-gone", f"keeper {wid} keluar sebelum "
                                          "session.json")
                time.sleep(KEEPER_WAIT_TICK)
        except Exception as e:  # noqa: BLE001 — galat executor (Runner chain)
            if not self._close_kw("warm-error"):
                return ("stopped",)
            self.log(f"warm-error: keeper-wait: {type(e).__name__}: {e} — keeper {wid} dibiarkan "
                     "(Teardown / stop keeper orkestrator / TTL)")
            return ("fallback", "warm-error")

    def _keeper_exited(self, rc):
        """Keeper yang DITELURKAN run ini keluar sebelum session.json: rc 2 = input-error; rc di
        STOPPED_CODES atau KILLED_CODES (SIGKILL, mis. sesudah tenggat stop run lain) = dihentikan
        pihak lain (`keeper-stopped`, fallback dingin, tanpa rekaman); rc bukan-nol TANPA berkas
        `-o` = keeper sudah melewati session.json (ia menulis `-o` hanya sebelumnya) -> `keeper-gone`
        (fallback dingin, tanpa rekaman); selain itu `keeper-start` (errors/boot_phases dari `-o`).
        `-o` & direktori dihapus."""
        fl, wid = self.fl, self.warm_id
        result = fl.WARM_DIR / f"{wid}.result.json"
        if rc == 2:
            outcome = "input-error"
        elif rc in STOPPED_CODES or rc in KILLED_CODES:
            outcome = "keeper-stopped"
        elif rc != 0 and not os.path.lexists(result):
            outcome = "keeper-gone"
        else:
            outcome = "keeper-start"
        errors, boot_phases = (_keeper_result(fl, result, rc)
                               if outcome == "keeper-start" else (None, None))
        if not self._close_kw(outcome):
            return ("stopped",)
        delete_warm(fl, wid)
        if outcome == "input-error":
            return ("input-error", rc)
        if outcome == "keeper-stopped":
            return self._fallback("keeper-stopped", f"keeper {wid} dihentikan pihak lain (rc={rc}) "
                                  "sebelum session.json")
        if outcome == "keeper-gone":
            return self._fallback("keeper-gone", f"keeper {wid} keluar rc={rc} tanpa -o — sudah "
                                  "melewati session.json")
        self.log(f"keeper-start: keeper {wid} keluar rc={rc} sebelum session.json")
        return ("keeper-start", errors, boot_phases)

    def _precheck(self, sess):
        """Pre-iteration check (di bawah lease) atas session.json. Return alasan mismatch | None.
        Health `unknown`, atau `gone` saat daemon tak terjangkau, = _WarmTransient (bukan
        Mismatch: keeper tak dihentikan)."""
        if not isinstance(sess, dict):
            return "session.json tak terbaca / bukan objek"
        ver = self.warm_ver
        for k, typ in WARM_SESSION_TYPES.items():
            if not isinstance(sess.get(k), typ):
                return f"session.json: `{k}` hilang / salah tipe"
        expect = {"owner": self.args.session, "module": self.module_real, "version": ver,
                  "image_tag": self.ctx["tags"][ver]}
        for k, v in expect.items():
            if sess[k] != v:
                return f"{k} berbeda (keeper {sess[k]!r}, diminta {v!r})"
        req = sess.get("requested")
        if not isinstance(req, dict):
            return "session.json: `requested` hilang / salah tipe"
        for k in WARM_REQUESTED_KEYS:
            if not isinstance(req.get(k), str):
                return f"session.json: `requested.{k}` hilang / salah tipe"
            if req[k] != (self.requested or {}).get(k):
                return (f"requested {k} berbeda (keeper {req[k]!r}, diminta "
                        f"{(self.requested or {}).get(k)!r})")
        resolved = sess.get("resolved")
        if not isinstance(resolved, dict) or not isinstance(resolved.get("ps_domain"), str):
            return "session.json: `resolved.ps_domain` hilang / salah tipe"
        inode = sess.get("module_inode")
        if not (isinstance(inode, list) and len(inode) == 2
                and all(isinstance(x, int) and not isinstance(x, bool) for x in inode)):
            return "session.json: `module_inode` hilang / salah tipe"
        try:
            st = os.stat(self.module_real)
        except OSError as e:
            return f"module {self.module_real} tak bisa di-stat ({e}) — module_inode tak terbandingkan"
        if inode != [st.st_dev, st.st_ino]:
            return (f"module_inode berbeda (keeper {inode}, kini {[st.st_dev, st.st_ino]}) — "
                    "direktori module diganti, bind mount masih pohon lama")
        container = sess.get("session")
        if not isinstance(container, dict) or not isinstance(container.get("ps_container"), str):
            return "session.json: `session.ps_container` hilang / salah tipe"
        health = self.fl._health_status(container["ps_container"])
        if health == "unknown" or (health == "gone" and not self.fl.docker_available()):
            # docker inspect timeout / daemon tak terjangkau: sementara, bukan bukti mismatch —
            # keeper dibiarkan (warm-error, fallback dingin).
            raise _WarmTransient(f"health container {health} (docker inspect timeout / daemon "
                                 "tak terjangkau)")
        if health != "healthy":
            return f"container tak healthy ({health})"
        return None

    def _maybe_keeper_stop(self, wid, info, why):
        """Keeper stop dari task (Mismatch / Reset fails / Iteration lost) — dilewati bila run ini
        sendiri sedang dihentikan (Event): keeper diserahkan ke stop keeper orkestrator / TTL."""
        if self.stop_event.is_set():
            self.log(f"keeper {wid}: tak dihentikan ({why}) — run ini sendiri sedang dihentikan")
            return
        self.log(f"keeper {wid} dihentikan: {why}")
        self._keeper_stop(wid, info, proc=self.warm_proc)

    def _after_iteration(self, rc, wid, info):
        """Sesudah anak iterasi di-reap (lease masih dipegang): Iteration lost (rc None, rc di
        STOPPED_CODES — sesudah menunggu Event <= WARM_STOP_SETTLE — atau hasil tak terbaca) atau
        sel `warm-reset` -> Keeper stop. Anak exit 2 (input ditolak, container tak disentuh) dan
        `skipped` tak menghentikan keeper."""
        ver = self.warm_ver
        if rc == 2:
            return
        payload = None
        if rc is not None:
            try:
                payload = json.loads(Path(self.outs[ver]).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, ValueError):
                payload = None
        if isinstance(payload, dict) and payload.get("status") == "skipped":
            return
        if rc is None or rc in STOPPED_CODES or not child_shape_ok(payload, ver):
            if rc in STOPPED_CODES:
                self.stop_event.wait(WARM_STOP_SETTLE)
            self._maybe_keeper_stop(wid, info, f"Iteration lost (rc={rc}) — container bisa "
                                    "setengah ter-reset")
            return
        cells = payload["versions"][ver]["cells"]
        if any(isinstance(c, dict) and c.get("reason") == "warm-reset" for c in cells.values()):
            self._maybe_keeper_stop(wid, info, "warm-reset (reset iterasi gagal)")

    def _attach_run(self):
        """Attach di bawah lease non-blocking, pre-iteration check, lalu anak `--use-warm`."""
        fl, ver, wid = self.fl, self.warm_ver, self.warm_id
        if self.stop_event.is_set():
            return ("stopped",)
        d = fl.WARM_DIR / wid
        fd, locked, spawned, sess = None, False, False, None
        try:
            try:
                fd = os.open(d / fl.WARM_LEASE, os.O_RDWR | os.O_NOFOLLOW)
            except FileNotFoundError:
                return self._fallback("keeper-gone", f"lease keeper {wid} tak ada")
            except OSError as e:
                return self._fallback("lease-error", f"open lease: {e}")
            try:
                if os.fstat(fd).st_uid != os.geteuid():
                    return self._fallback("lease-error", "lease bukan milik euid ini")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return self._fallback("lease-held", f"lease keeper {wid} dipegang iterasi lain")
            except OSError as e:
                return self._fallback("lease-error", f"flock lease: {e}")
            locked = True
            try:
                os.utime(fd)
            except OSError as e:
                return self._fallback("lease-error", f"utime lease: {e}")
            if not os.path.lexists(d / fl.WARM_SESSION):
                return self._fallback("keeper-gone", f"session.json keeper {wid} tak ada sesudah "
                                      "flock")
            state = keeper_liveness(fl, wid, self.warm_info)
            if state == "dead":
                delete_warm(fl, wid)
                return self._fallback("keeper-dead", f"keeper {wid} tak hidup lagi — direktori "
                                      "sesi dihapus, container ke --cleanup-orphans")
            if state != "live":  # `foreign`: tak pernah dihapus/dihentikan (seperti _lookup)
                return self._fallback("keeper-foreign", f"keeper {wid} kini {state} — tak "
                                      "di-attach, direktori dibiarkan")
            sess = fl.read_private_json(d / fl.WARM_SESSION)
            try:
                why = self._precheck(sess)
            except _WarmTransient as e:
                return self._fallback("warm-error", f"pre-iteration check keeper {wid}: {e} — "
                                      "keeper tak dihentikan")
            if why is not None:
                if self.stop_event.is_set():
                    return ("stopped",)
                self.log(f"keeper {wid} dihentikan: mismatch")
                self._keeper_stop(wid, sess or self.warm_info, proc=self.warm_proc)
                return self._fallback("mismatch", why)
            if self.warm_spawned:
                bid, bph, wall = (sess.get("boot_id"), sess.get("boot_phases"),
                                  sess.get("wall_clock"))
                self.keeper_boot = {
                    "boot_id": bid if isinstance(bid, str) else None,
                    "boot_phases": bph if isinstance(bph, dict) else None,
                    "wall_clock": (wall if isinstance(wall, (int, float))
                                   and not isinstance(wall, bool) else None)}
            if self.stop_event.is_set():
                return ("stopped",)
            self.iter_run_id = uuid.uuid4().hex[:12]
            cmd = [*_with_run_id(self.base_cmds[ver], self.iter_run_id), "--use-warm", wid]
            self.cmds[ver] = cmd
            self.log(f"warm: iterasi {ver} di keeper {wid} (run {self.iter_run_id})")
            spawned = True
            rc = _spawn(cmd)
            self._after_iteration(rc, wid, sess)
            return ("child", rc)
        except Exception as e:  # noqa: BLE001 — galat executor (Runner chain)
            if spawned:
                self.log(f"versi {ver}: iterasi warm meledak sesudah spawn ({e}) — Iteration lost")
                self._maybe_keeper_stop(wid, sess or self.warm_info, "Iteration lost (exception)")
                return ("child", None)
            self.log(f"warm-error: {type(e).__name__}: {e}")
            return ("fallback", "warm-error")
        finally:
            if fd is not None:
                if locked:
                    try:
                        os.utime(fd)  # jam idle keeper dihitung dari lepas lease terakhir
                    except OSError as e:
                        self.log(f"peringatan: utime lease sebelum unlock gagal ({e})")
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(fd)

    # thread utama
    def _on_warm_reaped(self, ver, fut):
        self.settled.add(ver)  # fallback dingin membukanya lagi (_requeue_cold)
        try:
            res = fut.result()
        except Exception as e:  # noqa: BLE001
            self.log(f"warm-error: task warm meledak ({e})")
            res = ("fallback", "warm-error")
        self.warm_future = None
        self._release_claim(ver)  # klaim keeper (bila masih ada) dilepas SEBELUM klaim baru
        self.warm_flag.clear()
        kind = res[0]
        if kind == "child":
            self.rec_run_id[ver] = self.iter_run_id
            if self.warm_spawned:
                self.rec_keeper_boot[ver] = self.keeper_boot
            self._on_reaped(ver, res[1])
        elif kind == "keeper-start":
            claim = self.claim_of[ver]
            self._append(self._warm_record(ver, "keeper-start", res[1], res[2], claim, claim),
                         force=True)
        elif kind == "input-error":
            self.log(f"error: versi {ver}: keeper {self.warm_id} menolak input (exit 2) — baca "
                     f"{Path(self.args.reports_dir) / (self.warm_id + '.stderr.log')}")
            self.exit2 = self.keep = True
            self._fire(f"input-error after {ver}")
        elif kind == "fallback":
            self._requeue_cold(ver, res[1])

    def _requeue_cold(self, ver, reason):
        """Fallback dingin: diantre ulang dgn admisi normal & klaim RUN_ID baru; log versi tak
        dikosongkan lagi; tunggu kedua = `wait-slots#2` (cleanup-orphans lagi sebelum hitungan
        pertamanya; akumulator no-slots yang sama)."""
        if self.warm_spawned:
            self.log(f"versi {ver}: fallback dingin ({reason}) — keeper_boot keeper "
                     f"{self.warm_id} tak dibawa rekaman")
        self.keeper_boot = None
        self.warm_kind = "cold"
        self.settled.discard(ver)
        self.claim_of[ver] = uuid.uuid4().hex[:12]
        self.base_cmds[ver] = _with_run_id(self.base_cmds[ver], self.claim_of[ver])
        self.wait_name[ver] = "wait-slots#2"
        self.note = "cleanup-orphans running"
        self.waits[ver] = self.fl.wait_phase(self.logs[ver], ver, "wait-slots#2",
                                             self._wait_detail)
        self.waits[ver].start()
        self.queue.append(ver)
        self._cleanup()
        self.note = "first count pending"

    def on_stop(self):
        """JobStopped run ini (thread utama, sebelum finish): set Event di bawah kunci keeper-wait.
        Event menang (keeper-wait belum ditutup task) = kasus Stopped in keeper-wait: tunggu task
        kembali, tutup keeper-wait `stopped`, append rekaman `stopped`, Keeper stop, buang task
        dari `running`. Selain itu tak ada rekaman/keeper stop."""
        if not self.warm:
            return
        with self.kw_lock:
            self.stop_event.set()
            won = self.kw_window and not self.kw_closed and self.warm_id is not None
        fut = self.warm_future
        try:
            if not won:
                if fut is not None:
                    wait([fut], timeout=2 * KEEPER_WAIT_TICK + 1)
                    if fut.done() and not fut.exception() and fut.result()[0] != "child":
                        res = fut.result()
                        if res[0] == "keeper-start" and fut in self.running:
                            # Task sudah kembali `keeper-start` tapi loop belum me-reap-nya:
                            # rekaman tetap di-append (force), tak dibuang diam-diam.
                            claim = self.claim_of[self.warm_ver]
                            self.settled.add(self.warm_ver)
                            self._append(self._warm_record(self.warm_ver, "keeper-start", res[1],
                                                           res[2], claim, claim), force=True)
                        elif res[0] == "input-error":
                            self.settled.add(self.warm_ver)  # exit 2 = tanpa rekaman (Storage)
                        # Selain itu (`stopped`/`fallback`): sel diadmisi tanpa anak -> rekaman
                        # `stopped` dari stop_in_flight.
                        self.running.pop(fut, None)  # tanpa anak: DONE rc=stopped dari finish
                return
            ver, wid = self.warm_ver, self.warm_id
            if fut is not None:
                wait([fut], timeout=2 * KEEPER_WAIT_TICK + 1)
            if self.kw_phase is not None:
                self.more[ver]["keeper-wait"] = self.kw_phase.end("stopped")
            boot_id = None
            try:
                entries = self.fl._registry_entries(wid).get(wid) or []
                boot_id = next((e.get("run") for e in entries if e.get("run")), None)
            except OSError:
                pass
            run_id = self.claim_of[ver] if self.warm_spawned else self.fl.RUN_ID
            self.log(f"dihentikan di keeper-wait: sel {ver}:{self.engines_of[ver][0]} = stopped; "
                     f"keeper {wid} dihentikan")
            self.settled.add(ver)
            self._append(self._warm_record(ver, "stopped", [], None, boot_id, run_id))
            self._keeper_stop(wid, self.warm_info, proc=self.warm_proc, bounded=True)
            if self.warm_spawned and not os.path.lexists(self.fl.WARM_DIR / wid
                                                         / self.fl.WARM_SESSION):
                delete_warm(self.fl, wid)  # belum ada session.json: direktori milik run ini
            if fut is not None:
                self.running.pop(fut, None)
        except Exception as e:  # noqa: BLE001 — stop tetap berakhir 143
            self.log(f"peringatan: penanganan stop warm gagal ({e})")

    def on_crash(self):
        """Run ini meledak (exception / KeyboardInterrupt, sebelum finish("crash")): keeper yang
        DITELURKAN run ini dan belum menulis session.json (direktori masih milik run ini)
        dihentikan (terbatas, seperti jalur stop) dan direktorinya dihapus, supaya tak yatim
        sampai TTL. Keeper ber-session.json dibiarkan (stop keeper orkestrator / TTL)."""
        if not self.warm:
            return
        with self.kw_lock:
            self.stop_event.set()  # task warm kembali tanpa efek samping
        wid, proc = self.warm_id, self.warm_proc
        try:
            fut = self.warm_future
            if fut is not None:
                wait([fut], timeout=2 * KEEPER_WAIT_TICK + 1)
                if fut.done() and not fut.exception() and fut.result()[0] != "child":
                    self.running.pop(fut, None)  # tanpa anak: DONE rc=crash dari finish
            if not (self.warm_spawned and wid and proc is not None):
                return
            sess = self.fl.WARM_DIR / wid / self.fl.WARM_SESSION
            if os.path.lexists(sess):
                return
            self.log(f"run meledak: keeper {wid} (belum ada session.json) dihentikan")
            self._keeper_stop(wid, self.warm_info, proc=proc, bounded=True)
            if not os.path.lexists(sess):
                delete_warm(self.fl, wid)
        except Exception as e:  # noqa: BLE001 — crash asli tetap yang merambat
            self.log(f"peringatan: keeper {wid} gagal dihentikan saat crash ({e})")

    def finish(self, mode, run_rc=None):
        """Tutup tunggu yang masih terbuka, lalu beri DONE pada log yang skrip ini kosongkan
        dan belum ber-DONE — hanya bila tak ada anak versi itu yang masih jalan."""
        if mode != "normal":
            # Task warm yang masih jalan (keeper-wait / attach) kembali tanpa efek samping.
            self.stop_event.set()
        if self.kw_phase is not None:
            self.kw_phase.end("stopped" if mode == "stopped" else "cancelled")  # idempoten
        in_flight = set(self.running.values())
        for ver in self.units:
            if ver in self.done_written or ver in in_flight:
                continue
            self._close_wait(ver, "stopped" if mode == "stopped" else "cancelled")
            if self._log_has_done(ver):
                continue
            if ver in self.reaped:
                rc = self.reaped[ver]
                if rc in STOPPED_CODES:
                    detail = "rc=stopped"
                elif rc is None or rc < 0 or rc > 128:
                    detail = "rc=crash"
                else:
                    detail = f"rc={rc}"
            else:
                detail = {"stopped": "rc=stopped", "crash": "rc=crash"}.get(mode, f"rc={run_rc}")
            self._done_line(ver, detail)
        ex = getattr(self, "ex", None)
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)

    def _log_has_done(self, ver):
        try:
            text = Path(self.logs[ver]).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        # Baris: <iso> job=.. pid=.. run=.. v=.. TOKEN ... -> token di kolom ke-6.
        return any(ln.split()[5:6] == ["DONE"] for ln in text.splitlines())


def run_e2e(args, extra, log):
    """Mode histori Lapis 4. Return exit code (0/1/2/3/143)."""
    fl = flashlight()
    pl = plan_layers()
    try:
        inp = _e2e_input(args, extra, fl, log)
    except InputError as e:
        log(f"error: {e}")
        return 2
    script = _HERE / PARALLEL_LAYERS["e2e"]
    if not script.is_file():
        log(f"error: skrip lapis tak ada: {script}")
        return 2
    module_name = Path(args.module).resolve().name
    job_id = args.job_id or fl.make_job_id(module_name, "e2e")
    if not fl.valid_job_id(job_id):
        log(f"error: --job-id tak valid: {job_id!r} — huruf kecil/angka/'-', 3-63 karakter")
        return 2

    def emit(status, reason, appended, cells=None):
        # `cells`: vonis per sel run INI + path histori-nya (bukti satu-satunya). pengiriman
        # 2026-12-15: tanpa ini agen membaca `<module>-e2e-9.1.json` 24 Nov (12 temuan lama) dan
        # file /tmp anak yang sudah dihapus, lalu mengira E2E gagal.
        print(json.dumps({"e2e_status": status, "reason": reason, "appended": appended,
                          "cells": cells or {},
                          "source_fingerprint": inp["fingerprint"]}, ensure_ascii=False),
              flush=True)

    # Docker absen: dicek PERTAMA — sebelum registrasi job, pengosongan log, wait-slots atau
    # pembersihan; run yang dilewati tak menyentuh log kemajuan mana pun.
    if not fl.docker_available():
        log(f"lapis e2e tak dijalankan: {DOCKER_SKIP_REASON}")
        emit("skipped", DOCKER_SKIP_REASON, [])
        return 0

    extra = list(inp["extra"])
    if inp["shot_base"]:
        # Distempel SEKALI; semua anak menerima folder yang sama (run_shot_dir anak idempoten).
        shot_dir = e2e_module().run_shot_dir(inp["shot_base"])
        extra += ["--screenshot-dir", shot_dir]
        log(f"screenshots: {shot_dir}")
    if args.config:
        extra += ["--config", args.config]
    if args.scenarios_from_failed:
        # Sesudah skip Docker & sebelum _SlotRun: run yang exit 2 / dilewati tak membaca histori.
        (ver, (browser,)), = inp["cells"]
        inp["scenarios"] = resolve_failed_seed(pl, args.reports_dir, module_name, ver, browser,
                                               log)
        if inp["scenarios"]:
            log(f"scenarios-from-failed: {ver}:{browser} -> --scenarios={inp['scenarios']}")
    inp["parts"] = plan_e2e_parts(pl, args, inp, module_name, log)

    fl.job_register(job_id, module=module_name, layer="e2e",
                    versions=",".join(v for v, _e in inp["cells"]))
    run = _SlotRun(args, inp, extra, script, job_id, module_name, log, fl, pl)
    log(f"log kemajuan: {e2e_progress_file(args.reports_dir, args.module, '<versi>', '<browser>' if run.isolated else None)}")
    log(f"mode browser: {inp['browser_mode']} — "
        + ("satu container per sel (versi, browser), sel serentak di bawah cap slot"
           if run.isolated else "satu container per versi, browser berbagi toko (CAP-7)"))
    if args.verbose:
        log(f"lapis e2e: {len(run.units)} unit, {run.slots} slot sedaemon, batas tunggu "
            f"{run.limit}s")
    children_reset()
    stopping = False
    try:
        try:
            run.loop()
        except BaseException as e:
            # Anak in-flight (termasuk yang masih uv sync, belum terdaftar) dihentikan DULU;
            # tanpa ini mereka jalan terus tanpa pengawas (crash) atau lolos dari --stop-job.
            _stop_children_on(e, log)
            stopping = True
            if type(e).__name__ != "JobStopped":
                run.on_crash()
                run.finish("crash")
                raise
            run.on_stop()
            run.stop_in_flight()
            run.finish("stopped")
            log("dihentikan: job ini (--stop-job) — rekaman yang sudah di-append tetap")
            return 143
        warn_if_changed(inp.get("manifest"),
                        _manifest_now(pl, args.module, args.reports_dir, scope="e2e"),
                        "e2e", log, pl)
        rc = _e2e_exit(run, emit, log)
        run.finish("normal", rc)
        return rc
    finally:
        if stopping and wait_children():
            # Folder -o anak yang masih membongkar diri tak dihapus dari bawah kakinya.
            run.keep = True
            log(f"anak masih jalan sesudah {CHILD_STOP_WAIT:.0f}s — folder output dibiarkan")
        # Dipertahankan hanya bila ada output anak yang bisa didiagnosis (crash / exit 2).
        if run.keep and any(Path(run.tmp).iterdir()):
            log(f"bukti per-versi DIPERTAHANKAN untuk diagnosis: {run.tmp}")
        else:
            shutil.rmtree(run.tmp, ignore_errors=True)


def _e2e_exit(run, emit, log):
    """Exit code + baris output atas semua rekaman yang di-append run ini."""
    if run.append_error:
        # Tanpa baris output: ini galat lingkungan (disk/izin), bukan anak yang menolak input,
        # jadi orkestrator membacanya seperti exit 2 pra-spawn (perbaiki lalu ulangi) dan tak
        # mengakhiri loop E2E. Rekaman yang sudah ter-append tetap sah.
        log(f"error: {run.append_error}")
        log(f"rekaman yang sudah di-append: {', '.join(run.appended) or '(tak ada)'}")
        return 2
    if run.exit2:
        emit("ran", None, run.appended, run.cells)
        return 2
    if "fail" in run.states:
        emit("ran", None, run.appended, run.cells)
        return 3
    if run.skipped:
        emit("skipped", run.skipped[0], run.appended, run.cells)
        return 0
    emit("ran", None, run.appended, run.cells)
    # Versi yang anaknya dihentikan tak berbukti: exit tak boleh 0 walau saudaranya lulus.
    # not-run / no-slots / inconclusive = bukan pass -> 1.
    if not run.states or run.child_stopped or any(s != "pass" for s in run.states):
        return 1
    return 0


def merge_only_e2e(args, log):
    """Tampilan laporan `<module>-e2e.json` dari histori (bukan bukti). Return exit code."""
    fl = flashlight()
    pl = plan_layers()
    agg = aggregate()
    ss = agg.load_sibling(_HERE / "ps-static-scan.py", "ps_static_scan")
    bad = ss.unresolved_path_args([("--reports-dir", args.reports_dir), ("--module", args.module),
                                   ("--config", args.config)])
    for name, val in bad:
        log(f"error: token '{{project-root}}' belum diresolve di {name}: {val}")
    if bad:
        return 2
    try:
        fl.require_config(args.config, args.reports_dir)
        cfg_versions, cfg_browsers = fl.configured_cells(args.config)
    except fl.CellConfigError as e:
        log(f"error: himpunan sel terkonfigurasi tak sah: {e}")
        return 2
    if not Path(args.module).is_dir():
        log(f"error: --module bukan folder: {args.module}")
        return 2
    module_name = Path(args.module).resolve().name
    cells = {}
    for ver in cfg_versions:
        row = {}
        for b in cfg_browsers:
            try:
                records, _tail = pl.read_history(
                    pl.history_path(args.reports_dir, module_name, ver, b), ver, b)
            except pl.PlanInputError as e:
                log(f"error: {e}")
                return 2
            row[b] = records[-1] if records else None
        cells[ver] = row
    output = layer_file(args.reports_dir, args.module, "e2e")
    view = {"module": module_name, "view": True, "cells": cells}
    try:
        Path(output).write_text(json.dumps(view, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        log(f"error: gagal menulis {output}: {e}")
        return 2
    log(f"ditulis: {output} (tampilan laporan, bukan bukti)")
    return 0


def shadow_verdict(layer, payload, ver):
    """Vonis satu (lapis, versi) yang dibandingkan mode bayangan — dihitung fungsi lapis
    ps-aggregate yang SAMA dengan vonis: (konklusif, jumlah error, temuan pemblokir)."""
    agg = aggregate()
    fn = agg.flashlight_layer if layer == "flashlight" else agg.scenario_layer
    res = fn(payload, ver)
    blocking = sorted({str(f.get("id") or f.get("message", ""))[:120]
                       for f in res.get("findings") or []
                       if isinstance(f, dict) and f.get("severity") == agg.ERROR})
    return {"conclusive": bool(res.get("conclusive")), "errors": res.get("errors", 0),
            "blocking": blocking}


def record_shadow_events(pl, args, mod_name, pairs, canonical_out, layers_fp, layers_manifest,
                         classes, run_seconds, log, layer=None):
    """Satu event per versi yang bayangannya would_reuse: hasil run penuh ini vs bukti lama.

    outcome: `match` (vonis sama — reuse akan aman), `miss` (beda — reuse akan
    menyembunyikannya), `inconclusive` (salah satu sisi tak konklusif; tak dihitung).
    Ditulis ke `<module>-shadow.jsonl` (run-phases.md > Mode bayangan). `layer` = lapis bukti
    (default `args.layer`; run gabungan flashlight,scenario memanggilnya per lapis).
    """
    layer = layer or args.layer
    if layer not in pl.SHADOW_LAYERS:
        return
    for ver, payload in pairs:
        if not (payload.get("versions") or {}):
            continue
        old_path = (per_version_file(args.reports_dir, args.module, layer, ver)
                    if args.per_version else canonical_out)
        try:
            old = json.loads(Path(old_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        sh = pl.shadow_for_payload(old, [ver], layer, layers_fp, layers_manifest,
                                   args.reports_dir, mod_name, classes)
        if not (sh and sh["would_reuse"]):
            continue
        before, after = shadow_verdict(layer, old, ver), shadow_verdict(layer,
                                                                             payload, ver)
        if not (before["conclusive"] and after["conclusive"]):
            outcome = "inconclusive"
        else:
            outcome = "match" if before == after else "miss"
        event = {"at": datetime.now(timezone.utc).isoformat(), "session": args.session,
                 "layer": layer, "version": ver, "classes": sh["classes"],
                 "changed": sh["changed"], "changed_count": sh["changed_count"],
                 "from_fingerprint": sh["from_fingerprint"], "to_fingerprint": layers_fp,
                 "outcome": outcome, "before": before, "after": after,
                 "run_seconds": round(run_seconds, 1)}
        pl.append_record(pl.shadow_log_path(args.reports_dir, mod_name), event)
        log(f"bayangan {layer} {ver}: {outcome} (kelas {', '.join(sh['classes'])})")


def main(argv=None):
    # allow_abbrev=False: `--scenarios …` yang diketik SEBELUM `--` (mestinya passthrough) akan
    # diam-diam menyalakan `--scenarios-from-failed` lewat singkatan awalan. Flag skrip ini
    # wajib ditulis lengkap; singkatan untuk anak tetap lewat passthrough sesudah `--`.
    ap = argparse.ArgumentParser(
        description="Jalankan satu lapis mahal untuk banyak versi serentak: file lapis kanonik "
                    "(Lapis 2/5) atau histori per sel (Lapis 4).",
        epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--layer", required=True,
                    help="Lapis yang dijalankan per versi: " + "|".join(PARALLEL_LAYERS)
                         + f", atau `{COMBINED_LAYER}` (Lapis 2 + 5 dalam satu container per "
                         "versi; tiap lapis tetap menulis file buktinya sendiri)")
    ap.add_argument("--module", required=True, help="Path folder module PrestaShop")
    ap.add_argument("--versions", help="Versi target, dipisah koma (wajib kecuali lapis e2e; "
                                       "e2e: versi itu x semua browser terkonfigurasi)")
    ap.add_argument("--cells", help="Lapis e2e saja: <ver>:<browser>[+<browser>],... — sel yang "
                                    "dijalankan (eksklusif dgn --versions)")
    ap.add_argument("--session", help="Token sesi validasi [a-z0-9]{16} dari ps-plan-layers.py "
                                      "--new-session. Lapis e2e: WAJIB. Lapis 2/5: opsional, "
                                      "dicap di `versions[ver].evidence.session` tiap bukti "
                                      "(gerbang rilis hanya menerima bukti sesinya sendiri)")
    ap.add_argument("--tier", help="Lapis e2e saja (WAJIB kecuali --merge-only): 0|1 = `e2e_tier` "
                                   "dari ps-plan-layers.py; distempel di tiap rekaman histori")
    ap.add_argument("--scenarios-from-failed", action="store_true",
                    help="Lapis e2e saja, TEPAT SATU sel, bukan --merge-only (CAP-4, plan "
                         "`e2e_scenarios: failed-only`): seed anak `--scenarios` = failed set "
                         "rekaman scenario_set full terbaru sel itu; tak ada / kosong = skenario "
                         "penuh (alasan di stderr)")
    ap.add_argument("--warm", action="store_true",
                    help="Lapis e2e saja, TEPAT SATU sel, bukan --merge-only (CAP-5, plan "
                         "`e2e_warm: true`, interaktif saja): iterasi di container keeper warm "
                         "owner --session ini (dimulai bila belum ada; idle TTL psm_e2e_warm_ttl)")
    ap.add_argument("--config", help="JSON psm-config (resolve-psm-config.py) — diteruskan apa "
                                     "adanya ke tiap anak. Lapis e2e membaca himpunan sel, "
                                     "psm_flashlight_tag_map dan psm_flashlight_startup_timeout")
    ap.add_argument("--jobs", type=int, default=None,
                    help=f"Lapis 2/5: versi yang boot serentak (default {DEFAULT_JOBS}; tiap job "
                         "mem-boot container PS + DB). Lapis e2e: exit 2 — pakai --slots")
    ap.add_argument("--slots",
                    help="Lapis e2e saja (override manual): cap slot SEDAEMON — jumlah label "
                         "psm.slots semua container yang jalan + klaim run lain (default "
                         f"psm_e2e_slots dari --config, else {DEFAULT_E2E_SLOTS}); bilangan bulat "
                         ">= 1")
    ap.add_argument(SCENARIO_SHARDS_FLAG, default=None,
                    help="Lapis scenario / flashlight,scenario saja: container Lapis 5 per versi — "
                         "`auto` (default: anggaran psm_e2e_slots dibagi versi run ini, >= "
                         f"{SCENARIO_SHARD_MIN} skenario per container) atau bilangan bulat >= 1 "
                         "(1 = tanpa pembagian). Bukti digabung jadi satu file per versi. "
                         f"Layer e2e: containers per cell, overrides {E2E_SHARDS_KEY}.")
    ap.add_argument(SCENARIO_REUSE_FLAG, action="store_true",
                    help="Lapis scenario / flashlight,scenario saja (bukan --merge-only; plan "
                         "`scenario_reuse`): bila sejak bukti Lapis 5 lama hanya spec "
                         "tests/scenarios/*.json yang berubah, jalankan hanya spec berubah/baru + "
                         "yang dulu tak lulus, lalu gabungkan hasil lama yang lain ke bukti baru. "
                         "Versi yang tak memenuhi syarat jalan penuh (alasan di stderr). Jangan "
                         "dipakai di mode rilis. Layer e2e (plan `e2e_scenario_reuse`): the same "
                         "for tests/e2e/*.json, per cell, on top of the newest full cold record.")
    ap.add_argument("--reports-dir", required=True,
                    help="Folder laporan (psm_reports_dir). Nama file lapis DITURUNKAN dari "
                         "module & lapis — tak bisa diketik, supaya bukti tak bisa mendarat "
                         "di file module atau lapis lain")
    ap.add_argument("--verbose", action="store_true", help="Jejak per versi ke stderr")
    ap.add_argument("--per-version", action="store_true",
                    help="Lapis 2/5: persist bukti tiap versi sebagai file lapis PER-VERSI "
                         "`<module>-<lapis>-<versi>.json` (nama diturunkan) alih-alih menulis satu "
                         "file kanonik. Lapis e2e: exit 2 (buktinya histori per sel).")
    ap.add_argument("--merge-only", action="store_true",
                    help="JANGAN jalankan lapis. Lapis 2/5: satukan file per-versi persisten "
                         "`<module>-<lapis>-<versi>.json` untuk --versions jadi kanonik (mtime = "
                         "bukti TERTUA). Lapis e2e: tulis tampilan laporan <module>-e2e.json dari "
                         "histori (hanya --module, --reports-dir, --config).")
    ap.add_argument("--job-id",
                    help="ID job (default dibuat: <module>-<lapis>-<HHMM>-<hex>) — dibagikan ke semua "
                         "anak versi; hentikan terarah: ps-flashlight-run.py --stop-job <id>")
    ap.add_argument("extra", nargs=argparse.REMAINDER,
                    help="Setelah `--`: flag yang diteruskan apa adanya ke skrip lapis")
    args = ap.parse_args(argv)

    def log(msg):
        print(msg, file=sys.stderr)

    if args.per_version and args.merge_only:
        log("error: --per-version dan --merge-only saling eksklusif — satu MEMPRODUKSI file "
            "per-versi, satu MENYATUKANNYA jadi kanonik")
        return 2

    if args.layer in SERIAL_LAYERS:
        log(f"error: lapis '{args.layer}' tak dijalankan per versi — {SERIAL_LAYERS[args.layer]}")
        log("jalankan skrip lapisnya langsung dengan seluruh daftar versi")
        return 2
    if args.layer not in PARALLEL_LAYERS and args.layer != COMBINED_LAYER:
        log(f"error: lapis '{args.layer}' tak dikenal; pilih: {', '.join(PARALLEL_LAYERS)} "
            f"atau {COMBINED_LAYER}")
        return 2
    if args.scenario_shards is not None and (args.merge_only or args.layer not in
                                             ("scenario", COMBINED_LAYER, "e2e")):
        log(f"error: {SCENARIO_SHARDS_FLAG} hanya untuk --layer scenario, {COMBINED_LAYER} atau "
            "e2e (bukan --merge-only)")
        return 2
    if args.scenario_reuse and (args.merge_only or args.layer not in
                                ("scenario", COMBINED_LAYER, "e2e")):
        log(f"error: {SCENARIO_REUSE_FLAG} hanya untuk --layer scenario, {COMBINED_LAYER} atau "
            "e2e (bukan --merge-only)")
        return 2
    if args.layer == COMBINED_LAYER and args.merge_only:
        log(f"error: --merge-only tak berlaku untuk {COMBINED_LAYER} — satukan tiap lapis "
            "sendiri (--layer flashlight --merge-only, lalu --layer scenario --merge-only)")
        return 2
    if args.layer != "e2e":
        for flag, val in (("--cells", args.cells),
                          ("--slots", args.slots), ("--tier", args.tier),
                          ("--scenarios-from-failed", args.scenarios_from_failed or None),
                          ("--warm", args.warm or None)):
            if val is not None:
                log(f"error: {flag} hanya untuk lapis e2e")
                return 2
    else:
        if args.jobs is not None:
            log("error: --jobs tak berlaku untuk lapis e2e — konkurensi E2E diatur slot sedaemon: "
                "--slots (atau psm_e2e_slots di --config)")
            return 2
        if args.slots is not None and args.merge_only:
            log("error: --slots tak berlaku dengan --merge-only (tak ada yang di-boot)")
            return 2
    if args.layer != "e2e" and args.session is not None:
        if args.merge_only:
            log("error: --session tak berlaku dengan --merge-only — merge mempertahankan cap "
                "`evidence` tiap file per-versi apa adanya")
            return 2
        if not plan_layers().valid_session(args.session):
            log(f"error: --session tak valid: {args.session!r} — harus [a-z0-9]{{16}} "
                "(dari ps-plan-layers.py --new-session)")
            return 2
    if args.jobs is not None and args.jobs < 1:
        log(f"error: --jobs harus >= 1 (diberi {args.jobs})")
        return 2
    if args.jobs is None:
        args.jobs = DEFAULT_JOBS

    extra = list(args.extra)
    if extra and extra[0] == "--":
        extra = extra[1:]

    if args.merge_only:
        if args.layer == "e2e":
            given = [f for f, v in (("--cells", args.cells), ("--versions", args.versions),
                                    ("--session", args.session), ("--tier", args.tier),
                                    ("--scenarios-from-failed",
                                     args.scenarios_from_failed or None),
                                    ("--warm", args.warm or None))
                     if v is not None]
            if extra:
                given.append("passthrough sesudah `--`")
            if given:
                log(f"error: --merge-only --layer e2e hanya menerima --module, --reports-dir, "
                    f"--config — hapus: {', '.join(given)}")
                return 2
            return merge_only_e2e(args, log)
        # Tak men-spawn apa pun: flag passthrough setelah `--` tak punya tujuan, dan menerimanya
        # diam-diam menyembunyikan salah pakai.
        if extra:
            log("error: --merge-only tak menjalankan lapis apa pun — flag passthrough setelah "
                "`--` tak bermakna; hapus")
            return 2
        versions = parse_versions(args.versions)
        if not versions:
            log("error: --versions kosong — tak ada yang bisa dijalankan maupun divonis")
            return 2
        return merge_only(args.reports_dir, args.module, args.layer, versions, log)

    hits = reserved_in_passthrough(extra)
    if hits:
        log(f"error: flag milik skrip ini ada di passthrough: {', '.join(sorted(set(hits)))}")
        log("--versions, -o, --config dan pilihan browser ditentukan di sini supaya tiap anak "
            "tak bisa menimpanya")
        return 2

    warn_unmerged_lenses(args, log)
    if args.layer == "e2e":
        return run_e2e(args, extra, log)

    versions = parse_versions(args.versions)
    if not versions:
        log("error: --versions kosong — tak ada yang bisa dijalankan maupun divonis")
        return 2
    # Lapis 1/2/5: sama ketatnya dengan e2e. Dulu --versions diteruskan tanpa dicocokkan dengan
    # --config, jadi perintah ketikan tangan mem-boot versi di luar target project.
    fl = flashlight()
    try:
        fl.require_config(args.config, args.reports_dir)
        if args.config:
            cfg_versions, _ = fl.configured_cells(args.config)
            outside = [v for v in versions if v not in cfg_versions]
            if outside:
                raise fl.CellConfigError(
                    f"--versions {', '.join(outside)} bukan versi terkonfigurasi — tiap entri harus "
                    f"PERSIS salah satu dari: {', '.join(cfg_versions)}")
            fl.project_config_gate(args.config, args.module)
    except fl.CellConfigError as e:
        log(f"error: {e}")
        return 2

    extra, shot_base = split_screenshot_dir(extra)

    agg = aggregate()
    ss = agg.load_sibling(_HERE / "ps-static-scan.py", "ps_static_scan")
    bad = ss.unresolved_path_args([("--reports-dir", args.reports_dir),
                                   ("--screenshot-dir", shot_base),
                                   ("--module", args.module),
                                   ("--config", args.config)])
    for name, val in bad:
        log(f"error: token '{{project-root}}' belum diresolve di {name}: {val}")
        log("ini path filesystem, bukan nilai config — resolve dulu di pemanggil")
    if bad:
        return 2

    if shot_base:
        # Distempel SEKALI di sini; anak menerima folder yang sudah berstempel dan
        # run_shot_dir-nya mempertahankannya, jadi semua versi mendarat di satu folder run.
        shot_dir = e2e_module().run_shot_dir(shot_base)
        extra = [*extra, "--screenshot-dir", shot_dir]
    if args.config:
        extra = [*extra, "--config", args.config]

    return run_layers(args, versions, extra, log)


def parse_scenario_shards(raw):
    """`--scenario-shards` -> "auto" atau int >= 1. Lain itu -> InputError."""
    val = str(raw).strip().lower() if raw is not None else "auto"
    if val == "auto":
        return "auto"
    try:
        return parse_slots(val)
    except ValueError:
        raise InputError(f"{SCENARIO_SHARDS_FLAG} {raw!r}: auto atau bilangan bulat >= 1") from None


def scenario_shards(n_scenarios, n_versions, slots, requested="auto"):
    """Jumlah container Lapis 5 per versi. Murni.

    `auto`: anggaran slot (psm_e2e_slots = container yang boleh jalan di host ini) dibagi rata
    ke versi run ini, lalu dipangkas supaya tiap shard memikul >= SCENARIO_SHARD_MIN skenario —
    boot + install tambahan (~45 dtk) hanya sepadan bila shard-nya cukup panjang. Angka eksplisit
    dihormati, hanya dipangkas ke jumlah skenario (shard kosong tak menilai apa pun)."""
    if n_scenarios < 2:
        return 1
    if requested != "auto":
        return max(1, min(int(requested), n_scenarios))
    budget = max(1, slots // max(1, n_versions))
    by_size = -(-n_scenarios // SCENARIO_SHARD_MIN)
    return max(1, min(budget, by_size))


def config_slots(path, fl):
    """psm_e2e_slots dari --config (anggaran container host). Absen/tak sah -> default: angka ini
    hanya membagi Lapis 5, bukan gerbang — run Lapis 4 yang memvalidasinya dgn ketat."""
    try:
        raw = (fl.read_config_json(path) if path else {}).get("psm_e2e_slots")
        return parse_slots(raw) if raw not in (None, "") else DEFAULT_E2E_SLOTS
    except Exception:  # noqa: BLE001 — config rusak dilaporkan run yang membacanya ketat
        return DEFAULT_E2E_SLOTS


def scenario_passthrough(extra):
    """Saring passthrough Lapis 2 untuk anak ps-scenario-run: hanya flag yang ia kenal
    (SCENARIO_PASSTHROUGH), beserta nilainya (`--flag nilai` atau `--flag=nilai`)."""
    out, i = [], 0
    while i < len(extra):
        tok = extra[i]
        head = tok.split("=", 1)[0]
        takes_value = ("=" not in tok and head not in SCENARIO_VALUELESS
                       and i + 1 < len(extra) and not extra[i + 1].startswith("--"))
        width = 2 if takes_value else 1
        if head in SCENARIO_PASSTHROUGH:
            out += extra[i:i + width]
        i += width
    return out


def shard_arg(k, shards, skip0=0):
    """Nilai `--shard`/`--scenario-shard`: `k/n`, atau `k/n/h` bila shard 0 melewati h putaran."""
    return f"{k}/{shards}/{skip0}" if skip0 else f"{k}/{shards}"


def plan_scenario_shards(script, module_path, versions, out_dir, extra, shards, reports_dir,
                         job_id, skip0=0, only_files=None):
    """Anak shard 1..N-1 tiap versi: [(kunci, cmd, out)], kunci `<ver>#s<k>`, plus
    {ver: [(kunci, out, log)]}. Murni. Shard 0 = anak utama versi itu (flashlight gabungan atau
    ps-scenario-run), dgn log kemajuan versi yang biasa. `shards` = int (semua versi) atau
    {ver: int}; `only_files` = {ver: path JSON list} untuk versi yang dijalankan sebagian."""
    plan, per_ver = [], {}
    for ver in versions:
        per_ver[ver] = []
        n = shards.get(ver, 1) if isinstance(shards, dict) else shards
        only = ([SCENARIO_CHILD_ONLY_FLAG, only_files[ver]]
                if only_files and ver in only_files else [])
        for k in range(1, n):
            key = f"{ver}#s{k}"
            out = str(Path(out_dir) / f"{ver}.s{k}.json")
            log_k = progress_file(reports_dir, module_path, "scenario", f"{ver}-s{k}")
            cmd = ["uv", "run", str(script), str(module_path), "--versions", ver, "-o", out,
                   *extra, *only, SCENARIO_CHILD_SHARD_FLAG, shard_arg(k, n, skip0),
                   "--progress-file", log_k,
                   "--job-id", job_id]
            plan.append((key, cmd, out))
            per_ver[ver].append((key, out, log_k))
    return plan, per_ver


def merge_scenario_shards(scen, plan, per_ver, codes, log):
    """Satukan bukti shard tiap versi ke file Lapis 5 shard 0 (path anak utama) sebelum
    settle_layer membacanya. Return {ver: kode} untuk lapis scenario: 2 bila ada shard menolak
    input; file shard 0 DIHAPUS bila ada shard tanpa bukti terbaca (versi lalu `missing` —
    bukti separuh tak boleh tampil seolah semua skenario dinilai)."""
    scodes = {}
    for ver, _cmd, out0 in plan:
        parts = [(ver, out0)] + [(key, out) for key, out, _log in per_ver.get(ver, [])]
        kc = [codes.get(key) for key, _o in parts]
        if 2 in kc:
            scodes[ver] = 2
            continue
        payloads, lost = [], []
        for key, path in parts:
            try:
                payload = json.loads(Path(path).read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("bukan objek")
                payloads.append(payload)
            except (OSError, ValueError):
                lost.append(key)
        if lost:
            log(f"versi {ver}: shard Lapis 5 tanpa bukti terbaca ({', '.join(lost)}) — versi "
                "ini tak berbukti Lapis 5 (bukti shard lain tak digabung separuh)")
            with contextlib.suppress(OSError):
                Path(out0).unlink()
            scodes[ver] = codes.get(ver)
            continue
        have = [bool((p.get("versions") or {}).get(ver)) for p in payloads]
        if any(have) and not all(have):
            gone = [key for (key, _p), h in zip(parts, have) if not h]
            log(f"versi {ver}: shard Lapis 5 tanpa entri versi ({', '.join(gone)}) — versi ini "
                "tak berbukti Lapis 5")
        merged = scen.merge_shards(payloads)
        Path(out0).write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
        scodes[ver] = 0 if merged.get("pass") else 1
    return scodes


def scenario_evidence_fresh(pl, fl, args, versions, extra, layers_fp):
    """True bila bukti Lapis 5 SEGAR untuk isi sekarang di SEMUA versi — penilaian yang sama dgn
    plan (pl.plan_layer: cap isi == layers_fp, tag image yang akan dipakai, cakupan versi). Dulu
    `--scenario-reuse` atas bukti yang sudah segar jatuh ke run PENUH ("tak ada skenario yang
    perlu dijalankan"): bankwire 2026-12-15 menjalankan ulang 223 skenario (±15 mnt) tiga menit
    sesudah run sebagian menyegarkannya. Ragu (config/tag tak terbaca) -> False = jalan biasa."""
    try:
        cfg_map = (fl.read_config_json(args.config) if args.config else {}).get(
            "psm_flashlight_tag_map")
        expect = resolve_tags(extra, cfg_map, versions, fl)
    except Exception:  # noqa: BLE001 — tak bisa memastikan image = jangan lewati
        return False
    prov = {"kind": "image", "expect": expect}
    if args.per_version:
        checks = [(per_version_file(args.reports_dir, args.module, "scenario", v), [v])
                  for v in versions]
    else:
        checks = [(layer_file(args.reports_dir, args.module, "scenario"), list(versions))]
    return bool(checks) and all(
        pl.plan_layer(path, req, 0.0, None, prov, current=layers_fp)["reuse"]
        for path, req in checks)


def scenario_reuse_plan(pl, scen, args, versions, manifest, mod_name, scenarios, log):
    """{ver: subset} versi yang Lapis 5-nya dijalankan sebagian (pl.scenario_reuse_for atas bukti
    lama yang AKAN ditimpa run ini). subset + `tag` (image bukti lama, dicek merge_reused) +
    `count` (skenario yang benar-benar terpilih). Versi lain jalan penuh; alasannya ke log."""
    out, cache = {}, {}
    for ver in versions:
        path = (per_version_file(args.reports_dir, args.module, "scenario", ver)
                if args.per_version else layer_file(args.reports_dir, args.module, "scenario"))
        if path not in cache:
            try:
                cache[path] = json.loads(Path(path).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                cache[path] = None
        payload = cache[path]
        if not isinstance(payload, dict):
            log(f"versi {ver}: Lapis 5 penuh (bukti lama tak ada/tak terbaca)")
            continue
        sub, why = pl.scenario_reuse_for(payload, [ver], manifest, args.reports_dir,
                                         mod_name)[ver]
        runnable = scen.select_only(scenarios, sub["only"]) if sub is not None else []
        if sub is not None and not runnable:
            sub, why = None, "tak satu pun spec yang perlu dijalankan lolos discover"
        if sub is None:
            log(f"versi {ver}: Lapis 5 penuh ({why})")
            continue
        sub.update(tag=((payload.get("versions") or {}).get(ver) or {}).get("tag"),
                   count=len(runnable))
        out[ver] = sub
        log(f"versi {ver}: Lapis 5 sebagian — {len(runnable)} skenario dijalankan, "
            f"{len(sub['reuse'])} dipakai ulang dari bukti {sub['from_fingerprint'][:12]} "
            f"(spec berubah/baru/dihapus: {len(sub['changed'])})")
    return out


def merge_scenario_reuse(scen, plan, subsets, codes, log):
    """Gabungkan hasil lama ke bukti Lapis 5 tiap versi sebagian (file anak utama, sesudah shard
    digabung) sebelum settle_layer mencapnya. Gagal gabung (run sebagian tak bersih, image lain)
    -> file versi itu DIHAPUS: versi `missing`, bukan bukti separuh yang tampak lengkap."""
    for ver, _cmd, out in plan:
        sub = subsets.get(ver)
        if sub is None or codes.get(ver) == 2:
            continue
        try:
            payload = json.loads(Path(out).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        why = scen.merge_reused(payload, ver, sub) if isinstance(payload, dict) else "bukan objek"
        if why:
            log(f"versi {ver}: hasil lama Lapis 5 tak digabung ({why}) — versi ini tak berbukti; "
                f"ulangi tanpa {SCENARIO_REUSE_FLAG}")
            with contextlib.suppress(OSError):
                Path(out).unlink()
            continue
        Path(out).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def warn_unmerged_lenses(args, log):
    """Ronde lensa Lapis 3 sesi ini yang belum digabung sementara isi module sudah berubah
    (pl.unmerged_lens_round) -> PERINGATAN di awal run lapis Docker: titik di mana orkestrator
    yang baru menambal dari temuan lensa melanjutkan ke Lapis 2/5/E2E. Tanpa --session diam.
    Return info atau None."""
    if not args.session:
        return None
    pl = plan_layers()
    try:
        fp, _manifest = pl.file_manifest(args.module, args.reports_dir, scope="layers")
        info = pl.unmerged_lens_round(args.reports_dir, Path(args.module).resolve().name,
                                      args.session, fp)
    except Exception:  # noqa: BLE001 — peringatan tak boleh menggagalkan run
        return None
    if info:
        log(pl.unmerged_round_note(info, pl.lenses_merge_cmd(
            args.module, args.reports_dir, args.session, args.config)))
    return info


def warn_if_changed(before_manifest, after_manifest, layer, log, pl):
    """Isi module berubah SELAMA run (diedit selagi Docker jalan): bukti run ini dicap isi saat
    mulai, jadi sudah basi begitu ditulis — katakan sekarang, bukan di plan berikutnya. bankwire
    2026-12-15: tambalan di tengah run gabungan Lapis 2+5 membuat 12 skenario `given gagal` dan
    seluruh run (±17 mnt) terbuang tanpa ada yang menyadari sebabnya. Return daftar file berubah."""
    if before_manifest is None or after_manifest is None:
        return []
    changed = pl.changed_files(before_manifest, after_manifest)
    if changed:
        more = f" (+{len(changed) - 10} lagi)" if len(changed) > 10 else ""
        log(f"PERINGATAN: isi module berubah SELAMA run {layer}: {', '.join(changed[:10])}{more} "
            "— bukti run ini dicap isi saat mulai, jadi sudah basi; hasil tak konklusif (mis. "
            "`given gagal`) bisa akibat edit ini. Jangan edit module selagi lapis Docker jalan; "
            "ulangi lapis ini sesudah edit selesai (plan menandainya basi).")
    return changed


def _manifest_now(pl, module, reports_dir, scope="layers"):
    try:
        return pl.file_manifest(module, reports_dir, scope=scope)[1]
    except pl.PlanInputError:
        return None


def has_scenario_specs(module):
    """True bila module mengapalkan `tests/scenarios/*.json` (apa pun isinya — spec cacat tetap
    dilaporkan Lapis 5 lewat `scenario_notes`, seperti run mandiri)."""
    d = Path(module) / "tests" / "scenarios"
    return d.is_dir() and any(d.glob("*.json"))


def run_layers(args, versions, extra, log):
    """Lapis 2/5, atau gabungan `flashlight,scenario` (SATU container per versi: anak
    ps-flashlight-run `--with-scenarios`), lalu gerbang + cap + bayangan + persist PER LAPIS —
    tiap lapis menulis file buktinya sendiri dgn bentuk yang sama persis dgn run mandiri.
    Return exit code (2 menang atas 1 atas 0)."""
    combined = args.layer == COMBINED_LAYER
    layers = list(COMBINED_LAYERS) if combined else [args.layer]
    if combined and not has_scenario_specs(args.module):
        # Lapis 5 menggerbang hanya bila module mengapalkan skenario: tanpanya ia dilewati
        # bersih (tak ada file bukti Lapis 5 yang ditulis), persis seperti orkestrator yang
        # tak menjalankan `--layer scenario` untuk module itu.
        log("lapis scenario dilewati: module tak punya tests/scenarios/*.json — hanya Lapis 2 "
            "(file bukti Lapis 5 tak ditulis)")
        layers = ["flashlight"]
    script = _HERE / PARALLEL_LAYERS[layers[0]]
    if not script.is_file():
        log(f"error: skrip lapis tak ada: {script}")
        return 2

    fl = flashlight()
    # Cap bukti: fingerprint ISI cakupan "layers" dihitung SEKALI sebelum anak mana pun jalan —
    # patch yang mendarat di tengah run membuat bukti run ini basi, bukan tampak segar.
    pl = plan_layers()
    agg = aggregate()
    mod_name = Path(args.module).resolve().name
    try:
        layers_fp, layers_manifest = pl.file_manifest(args.module, args.reports_dir,
                                                      scope="layers")
        change_classes = pl.load_change_classes()
    except pl.PlanInputError as e:
        log(f"error: {e}")
        return 2
    pl.save_manifest(args.reports_dir, mod_name, layers_fp, layers_manifest)

    if "scenario" in layers and args.scenario_reuse:
        fresh = scenario_evidence_fresh(pl, fl, args, versions, extra, layers_fp)
        if fresh and len(layers) == 1:
            log("lapis scenario dilewati: bukti Lapis 5 sudah segar untuk isi module ini di "
                f"semua versi ({', '.join(versions)}) — tak ada yang dijalankan, file bukti tak "
                f"disentuh (paksa run ulang: tanpa {SCENARIO_REUSE_FLAG})")
            return 0
        if fresh:
            log("Lapis 5 dilewati: bukti sudah segar untuk isi module ini di semua versi — hanya "
                "Lapis 2 yang dijalankan, file bukti Lapis 5 tak disentuh (paksa run ulang: "
                f"tanpa {SCENARIO_REUSE_FLAG})")
            layers = ["flashlight"]
    scen = scenarios = requested = None
    if "scenario" in layers:
        try:
            requested = parse_scenario_shards(args.scenario_shards)
        except InputError as e:
            log(f"error: {e}")
            return 2
        scen = _sibling("ps-scenario-run.py", "ps_scenario_run")
        scenarios = scen.discover_scenarios(Path(args.module).resolve())[0]
    label = COMBINED_JOB_LABEL if len(layers) > 1 else layers[0]
    job_id = args.job_id or fl.make_job_id(Path(args.module).resolve().name, label)
    if not fl.valid_job_id(job_id):
        log(f"error: --job-id tak valid: {job_id!r} — huruf kecil/angka/'-', 3-63 karakter")
        return 2
    # Orkestrator ikut terdaftar di job: --stop-job menyinyal anak DAN pemanggil ini.
    fl.job_register(job_id, module=Path(args.module).resolve().name, layer=label,
                    versions=",".join(versions))

    # Run Lapis 5 sebagian: dihitung SEBELUM bukti lama ditimpa (settle_layer), dgn fungsi plan
    # yang sama (pl.scenario_reuse_for) — jadi runner tak bergantung pada daftar yang diketik.
    subsets = (scenario_reuse_plan(pl, scen, args, versions, layers_manifest, mod_name,
                                   scenarios, log)
               if scen is not None and args.scenario_reuse else {})
    # Container Lapis 5 per versi: versi sebagian dihitung atas subset-nya, versi penuh atas
    # semua skenario — satu versi penuh tak boleh terjepit ke 1 container karena versi lain kecil.
    shard_by_ver = {}
    if scen is not None:
        slots = config_slots(args.config, fl)
        for ver in versions:
            n_ver = subsets[ver]["count"] if ver in subsets else len(scenarios)
            shard_by_ver[ver] = scenario_shards(n_ver, len(versions), slots, requested)
    shards = max(shard_by_ver.values(), default=1)
    n_scen = len(scenarios) if scenarios is not None else 0

    # Direktori bukti dibuat manual, bukan lewat context manager: pada kegagalan pasca-spawn
    # ia SENGAJA dipertahankan. Run empat lapis bisa berarti puluhan menit boot Docker, dan
    # membuang seluruhnya karena satu anak menulis payload cacat membuat kegagalan itu tak
    # bisa dipulihkan maupun didiagnosis. Pada jalur sukses ia dihapus.
    started = time.time()
    tmp = tempfile.mkdtemp(prefix="psm-layer-")
    keep = False
    try:
        plan = plan_children(script, args.module, versions, tmp, extra,
                             progress=(args.reports_dir, layers[0]), job_id=job_id)
        plans = {layers[0]: plan}
        if len(layers) > 1:
            sdir = Path(tmp) / "scenario"
            sdir.mkdir()
            outs = {ver: str(sdir / f"{ver}.json") for ver, _c, _o in plan}
            plan = [(ver, [*cmd, WITH_SCENARIOS_FLAG, outs[ver]], out) for ver, cmd, out in plan]
            plans = {"flashlight": plan,
                     "scenario": [(ver, cmd, outs[ver]) for ver, cmd, _o in plan]}
            log("lapis flashlight+scenario: SATU container per versi — install, snapshot DB "
                "Lapis 5, phpstan, lalu skenario; tiap lapis menulis file buktinya sendiri")
        log(f"log kemajuan: {progress_file(args.reports_dir, args.module, layers[0], '<versi>')}")
        only_files = {}
        if subsets:
            # Anak utama tiap versi sebagian menerima daftar skenarionya (gabungan: lewat
            # ps-flashlight-run; mandiri: ps-scenario-run). Shard 1..N-1 menerimanya di bawah.
            only_flag = SCENARIO_ONLY_FLAG if len(layers) > 1 else SCENARIO_CHILD_ONLY_FLAG
            for ver, sub in subsets.items():
                only_files[ver] = str(Path(tmp) / f"only-{ver}.json")
                Path(only_files[ver]).write_text(json.dumps(sub["only"]), encoding="utf-8")
            plan = [(ver, [*cmd, only_flag, only_files[ver]] if ver in only_files else cmd, out)
                    for ver, cmd, out in plan]
            plans = {**plans, layers[0]: plan}
            if len(layers) > 1:
                plans["scenario"] = [(ver, cmd, plans["scenario"][i][2])
                                     for i, (ver, cmd, _o) in enumerate(plan)]
        shard_plan, per_ver = [], {}
        if shards > 1:
            flag0 = ([SCENARIO_SHARD_FLAG] if len(layers) > 1 else [SCENARIO_CHILD_SHARD_FLAG])
            skip0 = COMBINED_SHARD0_SKIP if len(layers) > 1 else 0
            plan = [(ver, [*cmd, *flag0, shard_arg(0, shard_by_ver[ver], skip0),
                           "--progress-append"] if shard_by_ver[ver] > 1 else cmd, out)
                    for ver, cmd, out in plan]
            plans = {**plans, layers[0]: plan}
            if len(layers) > 1:
                plans["scenario"] = [(ver, cmd, plans["scenario"][i][2])
                                     for i, (ver, cmd, _o) in enumerate(plan)]
            sdir = Path(tmp) / "shards"
            sdir.mkdir()
            shard_plan, per_ver = plan_scenario_shards(
                _HERE / PARALLEL_LAYERS["scenario"], args.module, versions, sdir,
                scenario_passthrough(extra) if len(layers) > 1 else extra, shard_by_ver,
                args.reports_dir, job_id, skip0, only_files=only_files)
            for ver in versions:
                if shard_by_ver[ver] < 2:
                    continue
                # Baris pembuka log versi: ps-watch ikut memantau log shard yang disebut di sini
                # (anak utama memakai --progress-append, jadi baris ini bertahan).
                fl.progress_to(progress_file(args.reports_dir, args.module, layers[0], ver), ver,
                               "SHARDS", str(shard_by_ver[ver]),
                               ",".join(lg for _k, _o, lg in per_ver[ver]), truncate=True)
            split = (str(shards) if len(set(shard_by_ver.values())) == 1 else
                     ", ".join(f"{v}={n}" for v, n in shard_by_ver.items()))
            log(f"lapis scenario: {n_scen} skenario dibagi {split} container per versi "
                f"(anggaran slot {slots} / {len(versions)} versi, >= {SCENARIO_SHARD_MIN} "
                f"skenario per shard); log shard: "
                f"{progress_file(args.reports_dir, args.module, 'scenario', '<versi>-s<k>')}")
        if args.verbose:
            log(f"lapis {'+'.join(layers)}: {len(plan)} versi, {min(args.jobs, len(plan))} "
                "serentak")
        codes = execute(plan + shard_plan, args.jobs * shards,
                        log=log if args.verbose else None)
        warn_if_changed(layers_manifest, _manifest_now(pl, args.module, args.reports_dir),
                        "+".join(layers), log, pl)
        layer_codes = {layer: codes for layer in layers}
        if shards > 1:
            layer_codes["scenario"] = merge_scenario_shards(
                scen, plans["scenario"], per_ver, codes, log)
        if subsets:
            merge_scenario_reuse(scen, plans["scenario"], subsets, layer_codes["scenario"], log)
        rcs = []
        for layer in layers:
            rc, kept = settle_layer(args, layer, plans[layer], layer_codes[layer], versions,
                                    agg=agg, pl=pl,
                                    mod_name=mod_name, layers_fp=layers_fp,
                                    layers_manifest=layers_manifest,
                                    change_classes=change_classes, started=started, log=log)
            keep = keep or kept
            rcs.append(rc)
        return 2 if 2 in rcs else (1 if 1 in rcs else 0)
    finally:
        if keep:
            log(f"bukti per-versi DIPERTAHANKAN untuk diagnosis: {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


FAILURE_LINES_PER_VERSION = 5


def failure_lines(layer, pairs):
    """Ringkasan SEBAB lapis 2/5 tak lolos per versi, dari payload anak -> [baris]. Dulu run
    gagal hanya mencetak `ditulis:` + exit 1 dan agen merakit jq sendiri untuk mencari sebabnya,
    kadang atas bentuk yang salah (midtrans 2026-12-15: `state: null, conclusive: null`)."""
    out = []
    for ver, payload in pairs:
        res = ((payload or {}).get("versions") or {}).get(ver) or {}
        if not isinstance(res, dict) or res.get("pass") is True:
            continue
        lines = [f"galat: {e}" for e in res.get("errors") or []]
        if layer == "flashlight":
            inst = res.get("install") or {}
            if inst and inst.get("ok") is False:
                lines.append("install module gagal")
            cs = res.get("coding_standard") or {}
            if cs.get("errors"):
                msgs = cs.get("error_messages") or []
                lines.append(f"phpstan {cs['errors']} error: " + "; ".join(
                    f"{Path(str(m.get('file') or '')).name}:{m.get('line')} {m.get('message')}"
                    for m in msgs[:3]) + (" …" if len(msgs) > 3 else ""))
        elif layer == "scenario":
            bad = [sc for sc in res.get("scenarios") or [] if isinstance(sc, dict) and not sc.get("ok")]
            for sc in bad:
                step = next((st for st in sc.get("steps") or [] if not st.get("ok")), {})
                lines.append(f"skenario {sc.get('name')}: {step.get('phase', '?')} "
                             f"{str(step.get('step') or '')[:60]} -> "
                             f"{str(step.get('detail') or sc.get('note') or '')[:160]}")
        if not lines:
            continue
        more = len(lines) - FAILURE_LINES_PER_VERSION
        out += [f"GAGAL {layer} {ver}: {ln}" for ln in lines[:FAILURE_LINES_PER_VERSION]]
        if more > 0:
            out.append(f"GAGAL {layer} {ver}: … {more} lagi (rincian di file bukti)")
    return out


def settle_layer(args, layer, plan, codes, versions, *, agg, pl, mod_name, layers_fp,
                 layers_manifest, change_classes, started, log):
    """Bukti SATU lapis dari anak yang sudah selesai: tolak/gerbang bentuk, cap `evidence`,
    bayangan, gabung, persist (kanonik atau per-versi), keputusan exit. Return (rc, keep?)."""
    output = layer_file(args.reports_dir, args.module, layer)
    pairs, missing, rejected = collect(plan, codes)

    for ver, why in rejected:
        log(f"error: versi {ver}: {why}")
    if rejected:
        return 2, True

    # Gerbang bentuk SEBELUM merge: anak yang di-kill saat menulis meninggalkan file
    # terpotong, dan itu tak boleh menyelinap jadi file kanonik lalu meledak di agregat.
    for ver, payload in pairs:
        notes = agg.validate_layer_shape(payload, ())
        if notes:
            log(f"error: bukti {layer} versi {ver} tak lolos gerbang bentuk:")
            for n in notes:
                log(f"  - {n}")
            return 2, True

    for _v, payload in pairs:
        pl.stamp_versions(payload, layers_fp, args.session)
    # Mode bayangan: SEBELUM bukti lama ditimpa, bandingkan dgn bukti yang plan akan pakai
    # ulang seandainya kelas perubahannya dinyalakan. Gagal tulis log tak fatal.
    try:
        record_shadow_events(pl, args, mod_name, pairs, output, layers_fp, layers_manifest,
                             change_classes, time.time() - started, log, layer=layer)
    except pl.PlanInputError as e:
        log(f"peringatan: log bayangan tak tertulis ({e})")
    payloads = [p for _v, p in pairs]
    try:
        result = merge_toplevel(payloads, merge_versions_field(payloads))
    except ValueError as e:
        log(f"error: {e}")
        return 2, True

    # mtime = SAAT RUN MULAI, bukan saat tulis. Gerbang kesegaran ps-plan-layers memakai
    # mtime file lapis sebagai proksi "kapan bukti ini diproduksi"; run multi-versi bisa
    # berjalan puluhan menit, jadi stempel waktu-tulis membuat source yang diedit DI
    # TENGAH run terbaca lebih tua dari buktinya. Berlaku sama untuk file per-versi.
    if args.per_version:
        # Persist tiap bukti versi ke file per-versi (nama DITURUNKAN); TAK menulis kanonik.
        # Bukti tiap versi menetap sendiri, jadi menjalankan versi lain tak menimpanya — itulah
        # yang memungkinkan konvergensi per-versi. `result` tetap dihitung di atas, hanya untuk
        # keputusan exit/degrade di bawah, tak ditulis ke disk di mode ini.
        for ver, payload in pairs:
            # Payload skip (versions {}) TAK dipersist: versi ini tak berbukti, sudah masuk
            # `missing` & dilaporkan di bawah. Menuliskannya membuat file per-versi kosong yang
            # kelak dibaca merge-only sebagai "ada tapi hampa" — kelas yang justru dijaga di
            # sana; jangan produksi sumbernya. Versi tanpa file = tak berbukti, konsisten.
            if not (payload.get("versions") or {}):
                continue
            pvf = per_version_file(args.reports_dir, args.module, layer, ver)
            try:
                Path(pvf).write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                                     encoding="utf-8")
            except OSError as e:
                log(f"error: gagal menulis {pvf}: {e}")
                return 2, True
            try:
                os.utime(pvf, (started, started))
            except OSError:
                pass
            log(f"ditulis: {pvf}")
    else:
        try:
            Path(output).write_text(json.dumps(result, indent=2, ensure_ascii=False),
                                    encoding="utf-8")
        except OSError as e:
            log(f"error: gagal menulis {output}: {e}")
            return 2, True
        try:
            os.utime(output, (started, started))
        except OSError:
            pass
        log(f"ditulis: {output}")

    # Lapis tak tersedia sama sekali (Docker/browser absen di mesin ini): TIAP anak
    # melewatkannya dan tak satu pun mengeluarkan vonis. Bentuk dan exit code harus
    # mengikuti run serial — runner tanpa Docker bukan module yang gagal. Dibedakan dari
    # "sebagian versi tak berbukti", yang justru harus jatuh.
    if "pass" not in result and len(missing) == len(versions):
        log(f"lapis {layer} tak dijalankan: {result.get('reason') or 'tak tersedia'}")
        return 0, False
    for ver in missing:
        log(f"versi {ver}: tak menghasilkan bukti {layer} per-versi — dihilangkan dari file "
            "lapis (agregat menandainya tak konklusif, ready jatuh)")
    if not result.get("pass") or missing:
        for line in failure_lines(layer, pairs):
            log(line)
    if missing:
        return 1, False
    return (0 if result.get("pass") else 1), False


def _run():
    try:
        return main()
    except BaseException as e:  # JobStopped milik ps-flashlight-run (dimuat lazy)
        if type(e).__name__ == "JobStopped":
            print("dihentikan: job ini (SIGTERM dari --stop-job)", file=sys.stderr)
            return 143
        raise


if __name__ == "__main__":
    sys.exit(_run())
