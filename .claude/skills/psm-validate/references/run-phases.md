# Tiga fase run psm-validate — perintah dan konvensi

Bentuknya ada di SKILL.md (review dini, konvergensi per versi, gerbang rilis di akhir). File ini
memegang aturan menjalankannya. Semua path relatif ke `scripts/` skill ini.

## Plan cakupan-run dan `next_commands`

Satu panggilan plan per iterasi — **plan cakupan-run** — menjawab semua yang dibutuhkan langkah
berikutnya: `per_version[V]` tiap versi cakupan (`rerun`, `phase1_reuse`, `clean`), field E2E
(`e2e_step`, `e2e_tier`, `e2e_cells_arg`, …), `adversarial` (reuse Lapis 3) dan `next_commands`
(baris perintah persis). Panggilan pertama sesi:

```bash
uv run scripts/ps-plan-layers.py <module-path> --reports-dir <psm_reports_dir> \
  --versions <versi cakupan> --browsers <browser cakupan> --per-version \
  --session <t> --config <cfg> --multistore <ya|tidak> [--release] [--headless] \
  [--tag-map …] [--extra-tag-map …] [--extra-rules …]
```

`--versions`/`--browsers` = cakupan run (boleh dihilangkan bila = semua terkonfigurasi);
`--multistore` = nilai multistore efektif (SKILL.md > On Activation #3); `--headless` hanya
mode headless. Sesudahnya selalu pakai `next_commands.plan` (flag yang sama + `--host`, di
bawah). **Jalankan perintah `next_commands` apa adanya** — nama file lapis, `--config` sebagai
flag tiap skrip (bukan sesudah `--`), `--session`, `--release`, tag-map/extra-rules, `--cells`/
`--tier`, dan flag interaktif-saja sudah dirakit skrip; mengetik sendiri adalah cara bukti
mendarat di module lain atau himpunan sel menyempit diam-diam. Plan, run E2E, dan agregat
menolak (exit 2) bila `<psm_reports_dir>/psm-config.json` ada tapi `--config` tak diberikan.
`<cfg>` = `<psm_reports_dir>/psm-config.json` (headless: salinan config, `headless.md`).

| Kunci `next_commands` | Isi |
| --- | --- |
| `plan` | plan cakupan-run berikutnya (menyematkan `--host <host>`) |
| `host` | versi tuan rumah yang dipakai perintah di bawah |
| `static` | Lapis 1 satu pass `--per-version` atas semua versi terkonfigurasi (file per-versi + kanonik); null = segar |
| `host_layers` / `host_watch` | Lapis 2/5 basi versi tuan rumah: satu entri per lapis, **Lapis 2 dulu**, dijalankan berurutan; tiap entri membawa `watch`-nya sendiri (`host_watch` = watch entri pertama) |
| `other_layers` / `other_watch` | Lapis 2/5 basi versi lain — keduanya basi → satu run gabungan `--layer flashlight,scenario` (satu container per versi, tiap lapis tetap menulis file buktinya sendiri; log = log `flashlight`), satu saja basi → perintah lapis itu (`--versions` semua versi itu) + watch |
| `e2e` | `{cmd, watch}` langkah tier plan ini; null = tak ada run |
| `spec_lint`, `lenses_merge`, `wrap_up`, `lens_files` | cek spec, gabung Lapis 3, wrap-up, path kembalian lensa |
| `lens_save` | `{lensa: perintah}` simpan kembalian lensa (stdin) ke `lens_files`-nya, sesudah cek bentuk & identitas |
| `core_src` | ekstrak source core per versi target (image flashlight lokal) ke `adversarial.core_src_dirs`; null = tak ada spawn |
| `visual_save` | `{<ver>:<browser>: perintah}` read-merge cacat visual (stdin) ke visual-pending, dicap dari rekaman sel itu |

`warnings` plan (juga di stderr) wajib ditanggapi sebelum menjalankan apa pun: ronde lensa Lapis 3
yang belum digabung (`adversarial-lens.md` > Gabung 7). Dua hal bukan peringatan lagi tetapi
**berhenti** (plan exit 2, tanpa rencana): `error: config project berubah sesudah <cfg> dibuat` —
file config `[modules.psm]` lebih baru dari `<cfg>`, jadi setelan barunya (kelas inkremental,
versi, browser) belum berlaku: jalankan perintah `ps-run-config.py` di pesan itu, lalu plan lagi
(whatsappchat 2026-12-15: kelas yang diaktifkan 14:01 tak pernah berlaku karena sesi memakai
`<cfg>` 12:19) — dan `<cfg>` yang menargetkan versi di luar `psm_target_versions` project
(salinan tulisan tangan): buat ulang dengan `ps-run-config.py`, jangan menyuntingnya. Module tanpa spec `tests/scenarios/*.json`:
`layers.scenario.not_applicable` true — Lapis 5 tak berlaku (tak menggerbang), tak pernah masuk
`rerun` atau perintah run; jangan jalankan manual.

Bentuk file lapis (diturunkan skrip, tak pernah diketik): Lapis 1/2/5 kanonik `<module>-<lapis>.json`
dan per-versi `<module>-<lapis>-<versi>.json`; Lapis 3 `<module>-adversarial.json` (satu review
lintas-versi); Lapis 4 histori append-only per sel `<module>-e2e-<ver>-<browser>.jsonl`
(`<module>-e2e.json` cuma tampilan laporan, bukan bukti).

## Kesegaran bukti & mode rilis

Bukti dinilai dari **isi** module, bukan mtime: menyentuh file tanpa mengubahnya tak membuang
bukti. Dua cakupan fingerprint, sama-sama tanpa dokumentasi (`.md`/`.markdown`/`.rst`):

| Yang berubah | Lapis 1/2/3/5 (`layers_fingerprint`) | Lapis 4 (`source_fingerprint`) |
| --- | --- | --- |
| Dokumentasi (`README.md`, `docs/*.md`, …) | segar | segar |
| Spec `tests/e2e/*.json` | segar | **basi** |
| Spec `tests/scenarios/*.json` | Lapis 1/5 **basi** (Lapis 5 sebagian); Lapis 2/3 basi selama kelas `scenario-spec` mati | **basi** selama kelas `scenario-spec` mati |
| File lain (PHP, template, aset, `config.xml`, fixture `tests/scenarios/**` non-spec, `vendor/`…) | **basi** | **basi** |

Lapis 4 juga menghitung module pendamping (`psm_e2e_extra_modules`): source pendamping yang
berubah membasikan bukti E2E, dan keeper warm dengan set pendamping lain tak dipakai ulang. Lapis
1/2/5 bercap `versions[ver].evidence` `{source_fingerprint, session}`, Lapis 3
`reviewed.layers_fingerprint`; file lama tanpa cap dinilai lewat mtime sampai lapisnya jalan lagi.

**Mode harian** (default) memakai ulang semua bukti yang isinya sama. **Mode rilis**
(`--release`, interaktif ditawarkan di On Activation; headless lewat input `release`) = validasi
**dari nol**: plan hanya memakai ulang bukti sesi `--session` ini (Lapis 1/2/5 `evidence.session`,
Lapis 3 `reviewed.session`, sel E2E hanya rekaman sesi ini — tier mulai lagi dari canary), dan
agregat `--release --session <t>` menjatuhkan `ready` bila satu lapis wajib tak memenuhinya
(`versions[ver].release_notes`), lalu memancarkan `release_grade`. Mode harian tak pernah
mengklaim `release_grade`.

### Mode bayangan (kelas perubahan)

Kelas di `assets/change-classes.json` (`css-js`: `views/css|js|img/`; `tpl`:
`views/templates/**/*.tpl`; `scenario-spec`: `tests/scenarios/**/*.json`) kemungkinan besar tak
mengubah hasil lapis yang tak disebut `stale`-nya — diuji dulu sebelum boleh melewati rerun: entri
Lapis 2/5 plan yang rerun karena isi berubah membawa `shadow` (`would_reuse`, `classes`,
`changed`, `blocking`); ps-run-layer membandingkan vonis run penuh dengan bukti lama dan mencatat
`match`/`miss`/`inconclusive` ke `<module>-shadow.jsonl`; agregat memancarkan `shadow_summary` per
kelas (`ready_to_enable` = ≥ 10 event konklusif, nol `miss`; tak pernah menggerbang `ready`).
Kelas baru melewati rerun sesudah Budi menyalakannya (`psm_incremental_classes: tpl`, dipisah
koma) — plan lalu memakai ulang lapis itu bila **semua** file berubah ada di kelas yang menyala
(`incremental: true`). Mode rilis tak pernah memakainya. Satu `miss` sesudah menyala → laporkan
dan tawarkan mematikan kelas itu.

Lapis 3 & 4 ikut saklar yang sama tanpa ukuran sendiri (review model tak punya vonis yang bisa
dibandingkan; ukurannya event Lapis 2 kelas itu), jadi hanya kelas yang file-nya tak pernah dibaca
input lapis itu yang boleh melepasnya dari `stale` — kini hanya `scenario-spec` (spec Lapis 5:
tak dimuat PHP/phpstan, indeks lensa melewati `tests/`, spec E2E tak membacanya). Lapis 3:
`adversarial.shadow` di plan, reuse `incremental: true` (tanpa spawn lensa; wrap-up memakai
keputusan yang sama). Lapis 4: tiap rekaman sel mencatat `code_fingerprint` (fingerprint E2E
**minus** file kelas yang tak membasikan E2E); bila semua kelas itu menyala, plan & agregat membaca
rekaman ber-`code_fingerprint` sama sebagai segar (`incremental_from` = cap aslinya), selain itu
sel plan membawa `shadow.would_reuse`. Rekaman lama tanpa `code_fingerprint` tak ikut.

### Pakai ulang per skenario (Lapis 5)

Skenario saling terisolasi (restore snapshot + kuras cache tiap skenario — dasar shard), jadi
vonisnya hanya bergantung pada kode module, spec-nya sendiri, dan image. Bila sejak bukti Lapis 5
lama yang berubah **hanya** spec `tests/scenarios/*.json` (tak rekursif; fixture lain = penuh),
entri `scenario` plan membawa `scenario_reuse` per versi (`run`, `reuse`, `changed`,
`from_fingerprint`; versi yang tak bisa → `scenario_reuse_skipped` beralasan) dan perintah Lapis 5
di `next_commands` membawa `--scenario-reuse`: run hanya menjalankan spec yang berubah/baru + yang
dulu tak lulus/tak konklusif, lalu menggabung hasil lama lainnya (`reused_from` per skenario,
`scenario_reuse` per versi) ke bukti yang dicap isi sekarang. Jadi **perbaikan spec skenario
cukup satu run Lapis 5 sebagian — jangan buat recheck ad-hoc di luar plan** (folder salinan,
`ps-scenario-run` langsung): hasilnya tak dicap, tak dihitung `ready`, dan memaksa run penuh lagi.
Image lain dari bukti lama, run sebagian yang tak bersih, atau kode module yang ikut berubah →
versi itu jalan penuh (atau tak berbukti, dgn pesan untuk mengulang tanpa flag). Mode rilis tak
pernah memakainya (gerbang rilis menolak entri ber-`scenario_reuse`).
Bukti Lapis 5 yang **sudah segar** untuk isi sekarang di semua versi (cap isi, image, cakupan —
penilaian yang sama dgn plan) tak dijalankan lagi oleh `--scenario-reuse`: `--layer
flashlight,scenario` jadi Lapis 2 saja, `--layer scenario` selesai tanpa anak (exit 0), file bukti
Lapis 5 tak disentuh. Dulu jatuh ke run penuh (bankwire: 223 skenario diulang tiga menit sesudah
run sebagian menyegarkannya). Paksa run ulang = tanpa `--scenario-reuse`.

### Bagi dan pakai ulang spec E2E (Lapis 4)

Mode browser `isolated` saja. Spec satu sel berbagi satu toko dan satu sesi browser, jadi keduanya
bersandar pada satu aturan: yang dibutuhkan sebuah spec = `requires`-nya (transitif); spec **tanpa**
kunci `requires` dianggap butuh setiap spec yang nama filenya lebih kecil.

- **Bagi** (`psm_e2e_shards`, default `auto`): sel yang lama dipecah ke beberapa container, tiap
  bagian lengkap dengan prasyaratnya, dibagi rata menurut lama spec di histori. Hasilnya satu
  rekaman per sel seperti biasa (`shards` di rekaman menyebut tiap bagian), sah juga untuk rilis.
  Bagian tanpa hasil tak pernah meloloskan sel. Runner mencetak perkiraan waktunya dan, bila ada,
  jumlah spec tanpa kunci `requires` yang menahan pembagian: tulis `"requires": []` di spec yang
  memang mandiri. Sel yang sudah mulai menyelesaikan semua bagiannya walau ada `fail`.
- **Merah hanya saat dibagi** = spec itu memakai sisa keadaan spec lain tanpa menyebutnya. Perbaiki
  spec-nya (tulis prasyaratnya di `requires`, atau siapkan keadaannya sendiri lewat `given`), bukan
  source module. Belum sempat → `psm_e2e_shards = "1"` untuk project itu.
- **Pakai ulang** (mode harian): bila sejak rekaman dingin penuh terakhir hanya `tests/e2e/*.json`
  yang berubah, plan membawa `e2e_scenario_reuse` per sel (`run`, `reuse`, `changed`; sel lain →
  `e2e_scenario_reuse_skipped` beralasan) dan perintahnya `--scenario-reuse`. Yang dijalankan: spec
  berubah/baru, spec yang dulu gagal, spec yang bergantung padanya, dan prasyarat mereka. Sisanya
  diambil dari rekaman lama; rekaman baru ber-`scenario_reuse` dan dihitung lulus di mode harian.
  Jalan penuh bila: kode module, fixture, atau image berubah; ada spec yang dulu gagal tapi filenya
  dan prasyaratnya tak berubah (hanya keberuntungan atau urutan yang bisa menghijaukannya); atau lebih dari
  70% waktu tetap harus dijalankan. Mode rilis tak pernah memakainya.

## Pantau run Docker

**Jangan edit module selagi lapis Docker jalan.** Bukti dicap isi saat run mulai; edit di tengah
run membuatnya basi begitu ditulis dan bisa memalsukan hasil (skenario `given gagal`). ps-run-layer
membandingkan isi di akhir run dan mencetak `PERINGATAN: isi module berubah SELAMA run <lapis>`
beserta file-nya — ulangi lapis itu sesudah edit selesai. Plan tanpa `--per-version` (mode kanonik)
tak memuat `next_commands`; alur ini selalu `--per-version`.

**Batas sumber daya container.** Tiap container uji dibatasi: flashlight `psm_flashlight_ps_memory`
(2g) dan `psm_flashlight_ps_cpus` (2), DB `psm_flashlight_db_memory` (1g) dan `psm_flashlight_db_cpus`
(1), container browser Lapis 4 `psm_e2e_browser_memory` (4g; CPU tetap 2); swap sama dengan memori.
Browser yang dimatikan karenanya membuat selnya `inconclusive` (`launch_error` menyebut key itu), tak
pernah temuan module; biasanya karena module memuat hal berat di halaman (mis. model AI). Proses yang melewati batas memori dimatikan kernel, dan run-nya
menutup dengan `END teardown oom(<ps|db>: …)` plus `PERINGATAN` di stderr. Hasil run itu bisa tak
lengkap (phpstan, install atau snippet PHP yang terputus): jangan dibaca sebagai bersih dan jangan
diperbaiki di source. Sampaikan ke Budi key mana yang perlu dinaikkan di config project (headless:
`blocked`, alasan `oom: <key>`), lalu ulangi lapis itu sesudah nilainya diubah.

Log per run: Lapis 2/5 per versi (run gabungan `flashlight,scenario` menulis log `flashlight`; Lapis 5
yang dibagi ke beberapa container menambah log shard `<module>-scenario-<versi>-s<k>.progress.log`,
disebut baris `SHARDS` di log versi dan diikuti `ps-watch` tanpa perintah tambahan); Lapis 4
mode `isolated` per **sel** `<psm_reports_dir>/<module>-e2e-<versi>-<browser>.progress.log` (`watch`
dari plan sudah menunjuknya). Run Lapis 2/4/5 di latar (mis. Claude Code: Bash `run_in_background`), lalu — di giliran yang
sama — pantau dengan `watch` pasangannya dari `next_commands` lewat monitor latar (Claude Code:
Monitor; tiap baris stdout = satu notifikasi; habis waktu → pasang lagi). `ps-watch.py` membaca
log kemajuan `<psm_reports_dir>/<module>-<lapis>-<versi>.progress.log` dan mencetak hanya `START`
fase, `END` yang bukan `ok`, `SLOW`, `STALL`/`RESUMED`, `DONE rc=…`, lalu `ALL-DONE` dan keluar
(format & aturan: `ps-watch.py --help`; watch yang dimulai terlambat → tambah `--job <id>` dari
baris `JOB` stderr run). Jangan membaca ekor log berulang. Beri Budi satu baris per fase baru
(versi, fase). Harness tanpa eksekusi latar: Lapis 2/5 satu versi per panggilan
(`--versions V --jobs 1`), dan `ps-watch.py <log> --once` di antara panggilan.

Fase tunggu tak pernah `SLOW` — lamanya = lamanya yang ditunggu: `wait-slots` (Lapis 4 menunggu
slot sedaemon sampai `psm_e2e_slot_wait` menit, default 60; penunggu terlama dilayani dulu;
`ALIVE`-nya menyebut isi cap dan sisa waktunya. Mengantre di sini cukup: jangan membuat kunci
`flock` sendiri untuk Lapis 4, dan jangan mengulang run yang masih menunggu), `keeper-wait`, `idle` (keeper warm, log sendiri
`<psm_reports_dir>/<warm-id>.progress.log`, `ALIVE idle` = sisa TTL), `lock-wait:<engine>` dan
`barrier-wait:<engine>` (hanya mode browser `shared`: menunggu kunci BO / lockstep engine lain). `END … port-bentrok`
= tabrakan port host saat `bring-up`, diulang otomatis — bukan error.

**`SLOW` atau `STALL` = diduga macet.** Laporkan ke Budi: job, versi, fase, durasi. Tawarkan:
tunggu sampai batas waktu fasenya (skrip lalu degrade jujur sendiri), atau hentikan job itu
(`--stop-job`, di bawah). **Jangan menghentikan sendiri tanpa persetujuan** — `SLOW` saat banyak
sesi berbagi daemon sering berarti lambat, bukan mati. Macet berulang di `wait-healthy`/`bring-up`
biasanya RAM/daemon penuh: Lapis 2/5 turunkan `--jobs`; Lapis 4 turunkan `psm_e2e_slots`.

## Job ID — menghentikan secara terarah

Tiap pemanggilan uji Docker = satu **job** `<module>-<lapis>-<HHMM>-<hex>` (satu ID untuk semua
versi anak `ps-run-layer.py`), dicetak di stderr awal (`JOB <id>`), di tiap baris log (`job=`),
label `psm.job`, dan nama container. **Catat ID job yang kamu mulai.**

```bash
uv run scripts/ps-flashlight-run.py --list-jobs          # job di host ini: proses + container
uv run scripts/ps-flashlight-run.py --stop-job <job-id>  # hentikan SATU job
```

Dua worktree atas module yang sama (kerja paralel) memberi job bernama module sama: bedakan
lewat ID job yang kamu catat; di `--list-jobs`, `processes[].cwd` dan `progress_file` (path
mutlak) menunjukkan worktree asalnya. `owner`/`module` level-job hanya ada pada keeper warm.

`--stop-job` mengirim SIGTERM ke proses job itu saja (identitas PID diverifikasi), skrip
membongkar container-nya sendiri (`DONE rc=stopped`); sisa sesudah 60 dtk di-SIGKILL dan
container/network berlabel persis `psm.job=<id>` dihapus. Hentikan hanya job yang kamu mulai;
job lain hanya atas izin Budi. **Dilarang**: `pkill`/`killall`/`kill` atas PID bukan dari job-mu,
`docker rm|kill|stop` berdasarkan nama/prefix `psm-fl`/`$(docker ps -q …)`, `docker compose down`
tanpa project job-mu, `docker … prune`. Sisa run yang prosesnya sudah mati: `--cleanup-orphans`
(run E2E menjalankannya sendiri di `wait-slots`, hanya atas pemilik yang terbukti mati di host ini).

## Istilah E2E (tier, CAP-1)

- **Cakupan run** = versi × browser pilihan On Activation langkah 2 (headless: semua sel di
  `<cfg>`). Sel di luarnya tetap wajib dan tak terbukti.
- **Tier milik plan** (`ps-plan-layers.py --help`): tier 0 = `focus` (sel fokus; bila ia jalan dingin
  penuh — tanpa warm/failed-only, selalu di headless — sel se-versi lain yang gagal ikut serentak), `cold-version`
  (versi sel fokus × browser yang belum berbukti lulus atas isi sekarang, plus sel fokus), `cold-canary` (**grup canary** = versi canary × semua browser terkonfigurasi yang belum berbukti
  lulus, termasuk run canary pertama; satu container per sel, serentak, jadi waktunya = satu sel);
  tier 1 = `gate` (sel versi LAIN yang belum terbukti — versi canary tak pernah di-boot lagi di
  tier 1);
  tanpa tier = `done`, `blocked-not-gradeable`, `blocked-infra`; `blocked-by-scope` = sel langkah
  di luar cakupan run (`e2e_required_cells` menyebutnya). Canary = `psm_e2e_canary` (kosong =
  versi target terbaru × chromium): versinya menetapkan grup canary dan versi tuan rumah,
  browsernya sel fokus default. `e2e_focus_cell` = sel gagal terbaru, atau canary;
  `e2e_focus_recorded_failure` = sel itu punya kegagalan tercatat.
- **Run E2E = persis plan**: `next_commands.e2e.cmd`, tak pernah sel/tier pilihan judgment.
  Dingin, kecuali langkah `focus` interaktif ber-`e2e_warm: true` (`--warm`, Container warm);
  skenario penuh kecuali `e2e_scenarios: failed-only` (`--scenarios-from-failed`, interaktif saja)
  — keduanya sudah dirakit di perintah. **Mode browser** (`psm_e2e_browser_mode` di `<cfg>`):
  `isolated` (default) = satu container per sel (versi, browser), sel serentak di bawah cap slot,
  tiap sel berbiaya 1 slot, tanpa `snapshot-db`/`lock-wait`/`barrier-wait`/`rerun-seq` (toko tak
  dibagi, jadi tak ada temuan `parallel_only`); `shared` (opt-in, untuk membandingkan) = mode lama:
  satu container per versi, browser paralel di toko yang sama (cell-contract.md > Parallel browsers). Jangan beri `--slots`/`--jobs`:
  konkurensinya slot sedaemon `psm_e2e_slots` dari `<cfg>`, satu langit-langit bersama semua sesi
  (container Lapis 2/5 tak dihitung).
- **V bersih** = `per_version[V].clean`, kecuali (state sesi-mu): (a) **tanpa Docker** — run
  Lapis 2/5 V yang melaporkan `skipped` dihitung sudah, dan V bersih bila file Lapis 1 per-versi V
  tak punya temuan `error` (plan tetap `clean: false` di sana — penilaianmu yang menang); (b)
  headless: bersih begitu loop V menjalankan lapis basinya sekali, apa pun temuannya.
- **Versi tuan rumah** = versi `e2e_focus_cell` plan cakupan-run di awal sesi dan di tiap
  loop-balik (di luar cakupan → versi tercakup pertama, urut numerik) = `next_commands.host`.
  Ia dipertahankan (`--host` di `next_commands.plan`) dan menampung semua langkah tier 0 sampai
  selesai, walau sel fokus pindah versi. Loop-balik → plan sekali **tanpa** `--host`.
- **Loop E2E berakhir** (sesi-wide; dilaporkan, tak pernah lolos, langkahnya tak diulang): run
  mencetak `skipped`; langkah `blocked-*` (sebut `e2e_required_cells` dan `e2e_blocked_causes`);
  `psm_e2e_enabled` false atau `--require` tanpa `e2e`; stop konvergensi; aturan exit dan sebab
  infra di bawah. Loop tuan rumah berhenti menunggu `gate`/`done`; Fase 2 tetap menjalankan
  lapis lainnya.
- **Hasil run** dibaca dari plan cakupan-run berikutnya, **tak pernah** dari histori (satu
  pengecualian: Tinjauan visual). Baris terakhir stdout run E2E: `{"e2e_status": "ran"|"skipped",
  "reason", "appended": ["<ver>:<browser>", …], "cells": {"<ver>:<browser>": {state, reason,
  history}}, "source_fingerprint"}` — `cells` = ringkasan cepat run ini; file
  `<module>-e2e-*.json` di reports dir **bukan** bukti (plan menyebutnya `e2e_non_evidence_files`; baris histori yang bukan record sah — mis. JSON multi-baris tulisan manual — disebut `e2e_history_skipped_lines` dan dilewati, jangan parse histori sendiri),
  begitu pula output anak di `/tmp/psm-layer-*` (dihapus sesudah digabung) (exit 0 = semua pass atau
  `skipped`, 1 = ada inconclusive/`not-run`/`no-slots`, 3 = ada `fail`). Tiap ulang = plan baru dan
  perintahnya. Per exit:
  - 0, 1 atau 3 dengan baris output → baca lewat plan berikutnya (sel anak yang dihentikan →
    rekaman `stopped`; anak exit 2 tanpa sentinel input-error = kegagalan `uv run`, sel `crash`);
  - 2 dengan baris output (anak exit 2 ber-sentinel) → loop E2E berakhir; laporkan stderr-nya;
  - 2 tanpa baris output (error input pra-spawn / gagal append) → loop **tak** berakhir:
    interaktif perbaiki lalu ulangi; headless `blocked` + stderr seketika, tanpa wrap-up;
  - 143 (`--stop-job`) → interaktif: loop E2E berakhir kecuali Budi minta ulang; headless:
    `headless.md`;
  - lainnya (130, atau 1 tanpa baris output) → interaktif: tampilkan stderr, tanya Budi ulang atau
    akhiri loop E2E; headless `blocked` + stderr, tanpa wrap-up.
- **Sebab infra per versi V**: plan sesudah run memberi entri e2e `rerun_matrix` ber-`reason`
  `inconclusive`, `inconclusive-steps` atau `browser-notes` untuk sel V di `appended` run itu
  (`not-run` dan `fail` tak pernah sebab infra). Sebutkan sebabnya dari stderr dan log (image
  hilang, `browser-unavailable`, `no-slots`, …). Sebelum run berikutnya yang `e2e_next_cells`-nya
  memuat sel V, interaktif minta Budi memperbaiki lingkungan atau menolak (menolak → loop E2E
  berakhir); sebab terhapus begitu Budi menjawab "sudah" atau plan tak lagi memberinya. Dua
  rekaman infra beruntun satu sel dalam sesi → plan sendiri memberi `blocked-infra`.
- **Rekaman tak lulus** (tak pernah gate-grade): `not-run` — sel antre yang tak dimulai karena
  fail-fast (`fail-fast after <ver>:<browser>` / `input-error after <ver>`), bukan kegagalan, plan
  menurunkannya lagi; `no-slots` — cap slot penuh selama `psm_e2e_slot_wait` menit, diperbaiki dengan
  membebaskan slot atau menunggu (`docker count failed` → perbaiki Docker), **tak pernah** dengan
  install; `parallel-unconfirmed`, `sequential-reset`, `crash` worker (hanya mode `shared`) — reset/snapshot/health
  browser paralel atau sekuensial gagal (sub-fase di `errors` sel; temuan paralel di
  `parallel_only`), diperbaiki dengan run ulang sesudah memeriksa RAM/daemon, stderr anak, dan
  baris `END` `snapshot-db`/`reset-*`/`rerun-seq:<engine>` — run berikutnya versi itu otomatis
  biaya 1 sekuensial; **tak pernah** dengan install.
- **Tinjauan visual** (interaktif saja; hanya run dingin skenario penuh, `focus` dingin
  termasuk, tak pernah `--warm`): untuk tiap sel di `appended` yang di-drive (`pass`/`fail`) dan
  yang baris **terbaru** histori selnya (`<psm_reports_dir>/<module>-e2e-<ver>-<browser>.jsonl`)
  ber-`boot: cold` dan `scenario_set: full`, tinjau file di `screenshots` baris itu — satu-satunya
  baca histori yang sah (`screenshots`, `boot`, `scenario_set` baris terbaru). Sel `partial` tak
  pernah ditinjau; panggilan `--scenarios-from-failed` yang tercap `full` ditinjau. Run dir di
  baris stderr `screenshots:`; mode `isolated` `<ver>/<engine>-<skenario>-*.png`; mode `shared` `<ver>/<engine>/` atau, sesudah pass konfirmasi,
  `<ver>/<engine>-seq/`. Cacat yang kamu yakini memblok → **read-merge** (baca `findings` yang ada,
  tulis balik JSON utuh) ke `<psm_reports_dir>/<module>-visual-pending.json` (bentuk `findings`
  seperti file adversarial; tiap entri bertanda `session` `<t>` dan `source_fingerprint` baris
  output run-nya). Tak pernah mengubah state sel atau memicu loop-balik; wrap-up menggabungnya.

## Fase 0 — review dini (Lapis 3, sebelum Docker)

Sekali di awal sesi, sesudah On Activation, sebelum lapis Docker apa pun: cacat yang hanya
ditemukan Lapis 3 diperbaiki sebelum bukti Docker dibayar.

1. Plan cakupan-run pertama. `adversarial.reuse` true → lewati ke langkah 4 (catatan spec).
   `adversarial.spawn` true → jalankan `next_commands.lens_index` (detik; indeks per lensa) dan
   `next_commands.core_src` (source core per versi target dari image flashlight lokal ke
   `adversarial.core_src_dirs`; detik bila sudah ter-cache, tanpa pull), lalu
   spawn keempat lensa dalam satu giliran (`adversarial-lens.md` > Delegasi; tiap prompt menyebut
   `adversarial.lens_index_files[<lensa>]`; belum ada hasil lapis apa pun yang boleh diteruskan).
   Tulis tiap kembalian **apa adanya** ke `adversarial.lens_files[<lensa>]` lewat
   `next_commands.lens_save[<lensa>]` (kembalian ke stdin; exit 2 = kembalian tak sah atau
   bukan milik lensa/module itu → ulangi lensa itu sekali). `adversarial.mode`
   `delta` (sudah ada review baru — sesi ini atau sesi lain ≤ 24 jam — perubahannya kecil) → prompt menyebut
   `adversarial.delta.diff_path` dan lensa meninjau diff-nya saja (`adversarial-lens.md` >
   Delegasi, Gabung 6); sebutkan mode-nya di ringkasan.
2. Selagi lensa bekerja (tanpa meneruskan output ke mereka): `next_commands.static` dan
   `next_commands.spec_lint`, lalu **Lapis 2 versi tuan rumah**: entri `flashlight` di
   `next_commands.host_layers`, beserta `watch`-nya, di latar. Ia selesai dalam satu-dua menit dan
   phpstan-nya juga menilai fixture `tests/`, jadi kesalahan di sana ketahuan sebelum skenario mana
   pun dibayar (carousel, Des 2026: tujuh kali baru ketahuan sesudah 150+ skenario jalan). Entri
   `scenario` (Lapis 5) menunggu langkah 4, kecuali `adversarial.docker_concurrent` true (hanya ronde
   **delta**) dan Lapis 2 sudah bersih; E2E dan versi lain selalu menunggu langkah 4. Temuan Lapis 2
   atau lensa tak ditambal selagi yang lain masih jalan: tunggu keduanya, gabung lensa dulu (langkah
   3), lalu tambal semuanya dalam satu putaran (menambal di tengah run membuat hasilnya atas isi
   campuran); buktinya basi oleh tambalan dan plan berikutnya menjadwalkannya ulang. Cek sintaks
   PHP cepat sesudah tambalan: host bisa tak punya `php` (atau versinya lain) — pakai image versi target,
   `docker run --rm --entrypoint php -v <module-path>:/m:ro prestashop/prestashop-flashlight:<tag> -l /m/<file>`
   (`<tag>` dari tag map config untuk versi itu); Lapis 2 tetap penentunya.
3. **Gabung segera**: `next_commands.lenses_merge` (aturan Gabung ditegakkan skrip). Stdout-nya
   satu baris JSON `{merged_lenses, discarded_lenses, adversarial, errors, warnings}` (dua list
   nama lensa, path file Lapis 3, dua hitungan temuan file itu) — baca apa adanya, jangan menebak
   field lain dengan `jq`; exit 2 = kembalian lensa
   tak lolos bentuk atau belum lengkap → ulangi lensa itu sekali, lalu fallback inline.
4. Catatan cek spec (exit 1), interaktif: perbaiki spec sebelum Docker — dipanggil skill
   produsen, kelas `spec` (`failure-routing.md`: hanya **cara** mengecek; mengubah **apa** yang dicek
   = `desain`); validate langsung → tawarkan ke Budi. Ulangi cek sampai exit 0 atau Budi memilih
   lanjut (spec yang dilewati tetap menjatuhkan `ready`). Perbaikan spec tak membasikan Lapis 3.
   Headless: tanpa patch, catatannya ikut kembalian. Lalu temuan Lapis 3 (`errors` > 0):
   Warning Lapis 3 tak dirute dan tak memicu putaran ulang (`failure-routing.md` > Warning).
   - **Interaktif**: sebutkan tiap error beserta saran perbaikannya. Dipanggil skill produsen →
     rute `failure-routing.md` (kelas `kode`/`desain`); validate langsung → Budi memilih. Sesudah
     patch ulangi Fase 0 dari langkah 1 (plan `adversarial.spawn` lagi). Paling banyak **3
     putaran** per sesi; sesudahnya, atau bila Budi memilih lanjut, masuk Fase 1 — temuan itu tetap
     menjatuhkan `ready`.
   - **Headless**: berhenti sebelum Docker (`headless.md` > Review dini).

Mode rilis: reuse hanya review sesi ini, jadi Fase 0 selalu men-spawn sekali. Fallback inline
(subagent tak tersedia): satu lensa per pass, `next_commands.lenses_merge --inline` sesudah tiap
lensa (`adversarial-lens.md` > Fallback inline).

## Fase 1 — konvergensi per versi

Tiap iterasi: satu plan (`next_commands.plan`), lalu jalankan yang basi. Error pemblokir tetap
diperbaiki **per versi** (dari `per_version[V]`), tapi run versi-versi itu tumpang-tindih:

1. **Lapis 1** basi di versi mana pun → `next_commands.static` (sekali, semua versi).
2. **Tuan rumah H belum bersih** → jalankan entri `next_commands.host_layers` di latar **berurutan**,
   masing-masing dengan `watch`-nya: Lapis 2 dulu; ada galat → tambal, jangan mulai Lapis 5. Lapis 2
   bersih → langsung entri `scenario` (isi module tak berubah, tak perlu plan di antaranya). Sesudah
   entri terakhir `ALL-DONE`, plan lagi. H tak
   bersih → patch temuan pemblokir H (atau stop konvergensi), ulangi iterasi. Run yang gagal
   mencetak sebabnya di stderr, satu baris per sebab: `GAGAL <lapis> <versi>: …` (error phpstan
   + 3 pesan pertama, skenario gagal + langkah pertamanya, galat) — baca itu, buka file bukti
   hanya untuk rincian; jangan merakit jq sendiri. Di run gabungan (versi lain), error phpstan yang memblok
   membuat skenario di container itu **dilewati** (Lapis 5 tak konklusif, galat `skenario
   dilewati: …`): tambalannya toh membasikan Lapis 5 atas isi itu, dan plan sesudah patch
   menjadwalkannya ulang (midtrans 2026-12-15: 29 skenario ~7,7 menit di atas 7 error phpstan).
   Kecuali skenario dibagi ke beberapa shard: shard lain tetap jalan penuh di container-nya,
   jadi bagian container utama juga dijalankan — melewatinya tak mempercepat run dan hanya
   membuang sepertiga hasil (iqitelementor 2026-12-16). Baca kegagalan skenarionya bersama
   error phpstan dan tambal keduanya dalam satu putaran.
3. **H bersih** → serentak, di latar: langkah E2E tier 0 (`next_commands.e2e`, bila ada; `focus`,
   `cold-version`, `cold-canary`) **dan** Lapis 2/5 basi versi lain (`next_commands.other_layers`,
   semua versi lain sekaligus), masing-masing dengan watch-nya. Plan
   sesudah tiap run selesai:
   - sel fokus gagal (`e2e_focus_recorded_failure` true) → patch (atau stop konvergensi);
   - versi lain V tak bersih → patch temuan pemblokir V (atau stop konvergensi);
   - langkah tier 0 lain → jalankan begitu H bersih lagi.
   Patch apa pun membasikan bukti tiap versi yang isinya ia ubah; run latar yang masih jalan
   menghasilkan bukti bercap isi lama (basi, plan menjadwalkannya ulang) — biarkan selesai atau
   hentikan job milikmu itu (`--stop-job`). Iterasi berikutnya mulai lagi dari langkah 1.

Fase 1 selesai begitu tiap versi cakupan bersih **dan** `e2e_step` `gate` atau `done` (atau loop
E2E berakhir). Begitu langkah tier 0 tuan rumah selesai → hentikan keeper sesi ini (Container warm).
Perbaiki spec di `e2e_scenario_notes` sebelum Lapis 4 boot. `all_reuse` hanya informatif.

**Stop konvergensi** (interaktif, aksi Budi — untuk temuan Lapis 1/2/5 atau kegagalan E2E sel
fokus yang tak akan diperbaiki sesi ini). Tawarkan di samping patch di tiap iterasi saat versi
mana pun tak bersih atau `e2e_focus_recorded_failure` true; jalan hanya bila Budi memilihnya.
Efeknya: loop E2E dan Fase 1 berakhir seketika, cek masuk Fase 2 dilewati, tak ada langkah E2E
lagi (tier 1 tak jalan); hentikan keeper sesi ini, spawn lensa Lapis 3 bila plan
`adversarial.spawn`, lalu wrap-up. Vonis `ready: false` apa pun kata agregat. Laporan:
konvergensi dihentikan operator di `e2e_step` `<step>` (tier `<e2e_tier>`) plan terakhir, temuan
Lapis 1/2/5 terbuka per versi, sel E2E yang gagal, dan tiap sel terkonfigurasi tanpa bukti lulus
gate-grade sebagai tak terbukti. Headless tak punya prompt ini: ia berhenti di langkah E2E tak
bersih pertama (`headless.md`).

## Container warm (CAP-5)

Plan memberi `e2e_warm: true` hanya untuk langkah `focus` yang sel fokusnya punya kegagalan
tercatat dan versinya belum punya rekaman `keeper-start`/`warm-reset` sesi ini; perintah
`next_commands.e2e` interaktif lalu memuat `--warm` (tepat satu sel; tak pernah headless).
ps-run-layer mencari atau menyalakan keeper milik `--session` ini untuk (module, versi),
mengecek kecocokannya, lalu iterasi tanpa boot ulang (reset DB/file/opcache, install ulang
module, satu engine); tak cocok → boot dingin biasa. Warm Job ID `<module>-e2e-warm-<HHMM>-<hex>`
dicetak di stderr (`warm: job <job> + warm job <warm-id> …`) — catat. Rekaman `boot: warm` **tak
pernah gate-grade** dan tak pernah ditinjau visual; reason khusus `keeper-start`, `warm-reset`,
`stopped`. Keeper membongkar dirinya sesudah `psm_e2e_warm_ttl` menit menganggur (default 60).

**Menghentikan keeper**: run E2E tanpa `--warm` menghentikan sendiri keeper sesi ini untuk
module itu. Orkestrator menghentikan keeper sesi ini begitu langkah tier 0 tuan rumah selesai,
saat stop konvergensi, dan di akhir sesi (sebelum wrap-up) — juga bila loop E2E sudah berakhir:

```bash
uv run scripts/ps-flashlight-run.py --list-jobs      # saring: owner = <t>, module = realpath module
uv run scripts/ps-flashlight-run.py --stop-job <warm-id>
```

Saringan selalu atas field **level-job** `owner` (token sesi) dan `module` (realpath folder
module), tak pernah `processes[].module`. Keeper token lain hanya disebutkan ke Budi beserta
perintah `--stop-job`-nya dan dihentikan atas izinnya; tak pernah lewat nama, prefix, atau `prune`.

## Fase 2 — gerbang rilis

1. **Cek masuk**: plan cakupan-run sesudah Fase 1 harus menunjukkan tiap versi cakupan bersih
   dan `e2e_step` `gate` atau `done` — kecuali loop E2E berakhir atau konvergensi dihentikan.
   Tidak → kembali ke Fase 1 (patch di loop mana pun membuka ulang tiap versi yang Lapis 1/2/5
   atau bukti canary-nya ia basikan).
2. **Lapis 3** (konfirmasi; biasanya reuse dari Fase 0 bila sesudahnya tak ada patch di luar spec
   E2E/dokumentasi): spawn keempat lensa dalam satu giliran (sesudah `next_commands.lens_index`)
   hanya bila plan `adversarial.spawn` true **dan** belum ada lensa yang masih jalan atas
   `layers_fingerprint` plan yang sama. Tulis
   kembaliannya ke `adversarial.lens_files` plan **saat spawn** (nama memuat sesi dan fingerprint isinya). Konteks mereka bersih, jadi lanjutkan langkah 3 selagi
   mereka bekerja — selama outputnya tak kamu teruskan ke mereka (fallback inline justru WAJIB
   dikerjakan sebelum kamu membaca output apa pun).
3. **Loop tier 1**, selama `e2e_step` `gate`: `next_commands.e2e`, lalu plan lagi. `gate` →
   ulangi; langkah tier 0 → **loop-balik**: plan tanpa `--host`, masuk lagi ke Fase 1 (tuan rumah =
   versi `e2e_focus_cell`), lalu Fase 2 dari cek masuk. Kembalian lensa yang di-spawn atas
   `layers_fingerprint` yang sama **tetap berlaku** (patch spec-only tak membasikannya); lensa atas
   isi lain dibuang skrip saat digabung — jangan spawn ulang selama `adversarial.spawn` false.
   `done` atau loop E2E berakhir → wrap-up.

## Wrap-up (sekali, tanpa boot)

Sesudah loop tier 1 keluar (atau stop konvergensi; tanpa gerbang `all_reuse`): hentikan keeper
sesi ini yang masih menyala, lalu `next_commands.wrap_up` dari plan terakhir — headless
`--headless` (agregat `--session`), mode rilis `--release`; `--require …` untuk agregat ditaruh
sesudah `--`. `ps-wrap-up.py` (urutan & aturan: `--help`) menggabung kembalian lensa yang ada
(adversarial-lens.md > Gabung), menolak (exit 2) bila Lapis 3 belum segar untuk isi sekarang,
menggabung entri visual-pending sesi ini lalu menghapus file-nya, `--merge-only` Lapis 2/5 atas
versi cakupan run (versi lain tak konklusif, `ready` jatuh) dan tampilan e2e, memakai ulang atau
memindai Lapis 1 kanonik, lalu menjalankan agregat. Baris terakhir stdout-nya
`{"verdict": "<path>", "aggregate_exit": <rc>, "summary": {…}, "commit_scope": {…}}` — laporkan dari
`summary`; buka vonis di path itu hanya untuk rincian lain (SKILL.md > Vonis dan output).
Exit 2 = error input langkah yang disebut stderr: perbaiki, ulangi.

File adversarial ditulis hanya oleh `ps-wrap-up.py`; satu-satunya tulisan tanganmu adalah
kembalian lensa (apa adanya, ke `lens_files`) dan visual-pending (read-merge). Menimpa file lain
begitu saja membuang temuan pemblokir yang sudah dikonfirmasi, diam-diam.
