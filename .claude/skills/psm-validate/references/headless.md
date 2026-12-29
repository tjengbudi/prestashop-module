# Mode headless psm-validate

Berlaku saat skill dipanggil workflow lain (psm-develop, psm-cross-version, psm-optimize,
psm-scaffold) atau dengan `--headless`. Interaktif tak pernah memuat file ini.

## Input dan asumsi

Lewati pertanyaan klarifikasi: ambil module-path dari argumen/konteks, jalankan lapis yang
tersedia, tulis JSON. Tak ada operator untuk ditanya, jadi tawaran cakupan uji tak berlaku.
Versi dan browser = `psm_target_versions` dan `psm_e2e_browsers` project. Versi atau browser
yang disebut pemanggil hanya boleh **mempersempit** keduanya; pemanggil yang menyebut versi di
luar config project (mis. "ketiga versi" di project ber-target `9.1`) tak dituruti.

**Sesi dan config (tiap panggilan).** Cetak token baru `<t>` lewat
`uv run scripts/ps-plan-layers.py --new-session`. Sebelum plan pertama, tulis salinan config
run ini: `uv run scripts/ps-run-config.py --project-root "{project-root}" --out
<psm_reports_dir>/<module>-psm-config.headless.<t>.json`, ditambah `--versions <versi pemanggil>`
dan/atau `--browsers <browser pemanggil>` (dipisah koma) hanya bila pemanggil menyebutnya. Jangan
menyalin atau menyunting file config dengan tangan. Skrip menolak versi atau browser di luar
config project (exit 2) dan config project yang tak terbaca (exit 1): kembalikan `blocked` dengan
`reason` = stderr-nya, tanpa menjalankan lapis apa pun — jangan diulang tanpa `--versions`
supaya lolos. Satu pengecualian: pemanggil **psm-cross-version** yang menyertakan
`confirmed_by: psm-cross-version` (Budi menyetujui versi di luar config untuk run itu) →
tambahkan `--confirmed-by psm-cross-version`; pemanggil lain tak pernah. Salinan itu = `<cfg>`: teruskan sebagai `--config` ke
tiap plan, `ps-run-layer.py`, dan agregat, dan `--session <t>` ke tiap plan, run E2E dan run
Lapis 1/2/5 — jadi `ready` dan `versions` mencakup persis sel salinan itu. Cakupan run = semua sel
di salinan itu. Tiap plan ber-`--headless` (juga `--multistore <nilai efektif>`), jadi
`next_commands` sudah tanpa flag interaktif-saja dan wrap-up-nya `--headless` (agregat
`--session <t>`).

**Mode rilis.** Input `release: true` dari pemanggil (gerbang sebelum module dikapalkan) →
`--release` di tiap plan dan `--release --session <t>` di agregat (`references/run-phases.md` >
Kesegaran bukti & mode rilis). Tanpa input itu: mode harian — bukti yang isinya sama dipakai
ulang, dan kembalian tak pernah membawa `release_grade: true`.

**Canary di salinan.** `ps-run-config.py` mengosongkan `psm_e2e_canary` yang selnya jatuh di
luar versi × browser salinan (canary default) dan melaporkan nilai yang dibuang di
`canary_cleared`. Field itu terisi → catat `assumption` yang menyebut nilainya, mis.
"psm_e2e_canary `8.1:chromium` di luar sel run — dikosongkan ke default". Canary yang salah
bentuk dibiarkan (exit 2 plan mengembalikan `blocked`).

Catat asumsi yang diambil (module-path di-infer, cakupan dipersempit pemanggil) ke
`<psm_reports_dir>/<module>-validate.memlog.md` via
`uv run "{project-root}/_bmad/psm/scripts/memlog.py"` — `init --path <file> --field skill=psm-validate`
dulu bila file itu belum ada (`append` ke file absen gagal), lalu
`append --path <file> --type assumption --text <asumsi>`.

Lapis 3 tetap empat subagent lensa seperti interaktif (kontrak `references/adversarial-lens.md`).
Bila jatuh ke fallback inline — seluruhnya atau satu lensa — tak ada ringkasan prosa untuk
mengakuinya: catat satu `assumption` ke memlog yang menyebut lensa mana yang ditinjau inline
tanpa konteks bersih.

## Langkah E2E: berhenti di langkah tak bersih pertama

Alur dua fase sama dengan interaktif (`references/run-phases.md`), tanpa operator: tak ada patch,
tak ada tanya sebab infra, tak ada warm container — plan `--headless` memberi `e2e_warm: false` dan
`e2e_scenarios: full` (langkah `focus` dingin penuh ikut men-drive sel se-versi lain yang gagal, serentak)
(tak pernah `--warm` atau `--scenarios-from-failed`, tak pernah `--keep-warm`/`--use-warm` di
passthrough), tiap run dingin dan skenario penuh, jadi tiap langkah meninggalkan bukti gate-grade.
Penghentian keeper otomatis tiap run E2E tanpa `--warm` hanya menyasar keeper milik `--session`
run itu — token headless dicetak per panggilan, jadi keeper sesi interaktif tak pernah tersentuh. Tiap run tetap
persis `--cells <e2e_cells_arg> --tier <e2e_tier>` plan cakupan-run.

- Sesudah tiap run E2E, satu plan dengan flag yang sama. Langkah itu **bersih** bila tak satu pun
  sel di `e2e_next_cells` plan yang memilih run itu punya entri e2e `rerun_matrix` selain ber-`reason`
  `not-gradeable`. `blocked-by-scope`, `blocked-not-gradeable` dan `blocked-infra` tak bersih.
- Anak exit 2 (baris output tercetak) atau exit 143 = langkah tak bersih. Run headless tak pernah
  menghasilkan rekaman `stopped` (dua kasusnya hanya ada di run `--warm`), jadi sel job yang
  dihentikan mempertahankan rekaman lamanya.
- Langkah tak bersih pertama mengakhiri **hanya** langkah E2E: loop Fase 1 tiap versi tetap
  menjalankan Lapis 1, 2 dan 5. Di mana pun berhenti, lalu wrap-up (lensa Lapis 3 di-spawn dulu bila
  berhenti sebelum Fase 2), jadi tiap kembalian menjalankan agregat — dengan `--session <t>`.

## Review dini: berhenti sebelum Docker

Fase 0 (`run-phases.md` > Fase 0) jalan seperti interaktif, tanpa patch. Gabungan lensa memuat
temuan `severity: error` → **jangan jalankan lapis Docker berikutnya** (Lapis 4, 5): vonisnya pasti
`ready: false`, dan pemanggil harus mematch source dulu, yang membasikan bukti Docker itu. Lapis 2
versi tuan rumah yang sudah jalan bersama lensa ditunggu selesai; ia gagal → sertakan path file
buktinya di `flashlight_report`, supaya pemanggil menambal keduanya sekaligus.
Langsung wrap-up tanpa boot: `next_commands.wrap_up --no-docker-layers` (Lapis 1 kanonik lalu
agregat `--session <t>`; langkah wrap-up yang butuh file lapis Docker dilewati). Kembalian: `status: blocked`, plus
`stopped_at: "fase-0"`, `adversarial_errors` (jumlah temuan `error`), dan path file adversarial —
pemanggil membaca temuannya dari sana dan merutekannya (`failure-routing.md`). Versi tanpa bukti
E2E mendapat `reason` `not reached: stopped at fase-0`. Tanpa `error` → Fase 1 seperti biasa.

## Kembalian

Objek JSON kecil, bukan prosa: `status` (`complete`|`blocked`), path laporan, path memlog
(`null` bila run ini tak mencatat asumsi: file itu baru dibuat saat asumsi pertama),
`ready`, `pass`, dan konklusivitas (`flashlight_conclusive`, `e2e_conclusive`, `layers_run`,
plus `e2e_smoke_only` bila E2E jalan), plus:

- `release` (flag mode, bukan hasil; `release_mode` = `rilis`|`harian`) dan `release_grade`
  (disalin dari agregat; null di mode harian).
- `spec_notes`: catatan `ps-spec-lint.py` Fase 0 (`e2e.notes` + `scenario.notes`), daftar kosong bila bersih — pemanggil memperbaikinya sebagai kelas `spec` sebelum memanggil validate lagi.
- Berhenti di review dini: `stopped_at: "fase-0"`, `adversarial_errors`, dan path file adversarial (Review dini, di atas), plus `flashlight_report` bila Lapis 2 di sana gagal. Tanpa itu semua field ini absen.
- `versions: {<ver>: {e2e_state, reason}}` dan `not_run_cells`, disalin dari agregat ber-`--session
  <t>`; versi ber-`reached: false` mempertahankan `e2e_state`-nya dan, kecuali `fail`, mendapat
  `reason` `not reached: stopped at <step>`.
- `e2e_tier_reached` = `{tier, step}` dari plan cakupan-run terakhir — atau, bila berhenti sesudah
  run yang tak bersih, dari plan yang memilih run itu (langkah tempat berhenti). `<step>` di
  `not reached` sama.

Tiap kembalian awal — langkah tak bersih (termasuk job E2E yang dihentikan aturan log diam),
`blocked-*`, E2E `skipped` — adalah `status: complete` dengan `ready: false`.

`blocked` + `reason` satu baris hanya bila skill tak bisa menilai sama sekali: module-path tak
resolve, `main_file_reason: no_php_at_root` (bukan module PrestaShop), Lapis 1 tak menghasilkan
JSON, exit 2 error input — termasuk exit 2 run E2E tanpa baris output (pra-spawn atau gagal
append) dan exit run E2E lain tanpa baris output (130, 1 mis. traceback), seketika, tanpa wrap-up,
`reason` = stderr-nya — atau job lapis lain yang dihentikan (di bawah). Exit 2 run E2E dari anak
(baris output `e2e_status: ran`) **bukan** `blocked`: langkah tak bersih.

Gerbang CI membaca **`ready`**: lolos + lapis yang di-`--require` tuntas (default keempatnya).
Runner tanpa Docker/browser menghasilkan `ready: false` — jujur, bukan cacat module; `pass`
tetap menampung temuan nyata. Menggating lebih sempit: nyatakan di `--require`.

## Pemantauan & menghentikan job (tanpa operator)

Log kemajuan dan Job ID tetap berlaku (`references/run-phases.md`), tapi tak ada Budi untuk
diberi laporan atau dimintai izin — jadi aturannya lebih sempit, bukan lebih longgar:

- **`SLOW` → tunggu.** Tiap fase dibatasi batas waktunya sendiri, lalu skrip degrade jujur
  (tak konklusif, bukan lolos). Menghentikan job yang cuma lambat karena daemon sedang ramai
  membuang bukti yang hampir jadi.
- **`STALL` dari `ps-watch.py` — log diam ±3 menit tanpa `DONE`** (proses menggantung di luar
  fase berlog) → hentikan
  **hanya job yang dimulai run ini**: `uv run scripts/ps-flashlight-run.py --stop-job <id>`
  (`<id>` dari baris `JOB` / `job=`). Catat satu `assumption` ke memlog (job, versi, fase
  terakhir). Job lapis lain → kembalikan `blocked` + `reason` yang menyebut job & fasenya,
  seketika. Job E2E (exit 143) → langkah tak bersih: wrap-up, lalu `complete`.
- Job yang **bukan** dimulai run ini tak pernah disentuh — tak ada operator yang bisa
  mengizinkannya. Larangan perintah luas di SKILL.md (pkill, `docker rm|kill|stop` berdasarkan
  nama/prefix, `compose down` tanpa project, prune) berlaku penuh.
- **Satu pengecualian, otomatis:** tiap run `ps-run-layer.py --layer e2e` menjalankan rutin
  `--cleanup-orphans` sekali di dalam `wait-slots`, sebelum hitungan slot pertama — juga
  headless. Ia hanya menghapus container/network yang pemiliknya **terbukti mati** di host ini
  (`references/run-phases.md` > Job ID); job hidup milik siapa pun tetap tak tersentuh.
  Jangan menambah pembersihan lain.
- **`no-slots` / `not-run` bukan `blocked`.** Cap slot penuh (`no-slots`, alasan infra) atau
  sel yang dilewati fail-fast (`not-run`) hanya membuat sel itu tak terbukti: langkahnya tak
  bersih, jadi langkah E2E berhenti di situ (di atas).

## Yang tak boleh di headless

- **Jangan pernah** teruskan `--allow-image-pull` ke Lapis 2/4 — jangan tarik image tanpa
  manusia. Pemanggil yang memang mau menarik meneruskannya eksplisit.
- Lewati verifikasi visual Lapis 4: tak ada peninjau, jadi `--screenshot-dir` tak berguna
  dan tak ada yang boleh menulis cacat visual (`visual-pending.json` maupun file adversarial).
