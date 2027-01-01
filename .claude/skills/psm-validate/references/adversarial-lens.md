# Kontrak review adversarial e-commerce (Lapis 3)

Kontrak WAJIB untuk Lapis 3 psm-validate — berlaku di **setiap** run. Default: **empat
subagent reviewer paralel, satu per lensa**, masing-masing berkonteks bersih; orkestrator
hanya men-spawn, lalu menggabungkan kembalian mereka ("Delegasi" di bawah). Subagent tak
tersedia → orkestrator meninjau sendiri ("Fallback inline") dan **menyebutnya di ringkasan**.
File ini memegang sikap, lensa, prosedur, dan bentuk kembalian yang ditegakkan skrip agregat.

Yang dibeli delegasi adalah **konteks bersih**, bukan kecepatan: peninjau yang sudah melihat
hasil Lapis 1/2/4 membaca pindai hijau sebagai bukti sehat. Satu lensa per subagent membuat
tiap peninjau membuka source dengan SATU pertanyaan, tak tercampur temuan lensa lain.

`{project-root}/_bmad/psm/memory/ecommerce/adversarial-checks.md` (bila ada) MENAMBAH
pertanyaan domain di atas ini; ia tak pernah menggantikan kontrak di bawah.

Sikap: **skeptis, berasumsi ada yang salah**. Yang dicari adalah cacat yang LOLOS pindai
statis dan LOLOS install di core asli — yaitu yang hanya kelihatan lewat penalaran atas
alur bisnis, bukan pencocokan pola.

## Empat lensa inti

**Keamanan transaksi.** Validasi input order/pembayaran; SQL injection; CSRF; harga atau
diskon yang bisa dimanipulasi dari sisi klien. Claims, locks and idempotency that rely on the
database: upserts into `ps_configuration` (no unique index — a plain INSERT), `SELECT … FOR UPDATE`
on a row that does not exist yet (gap locks block nobody), `getRow()`/`getValue()` on SQL or a
`DbQuery` carrying `LIMIT` (double `LIMIT` → silent `false`), and cached reads (`$use_cache`
defaults to true) used as the basis of a decision —
`<skills-dir>/psm-cross-version/references/core-api-traps.md`.

**Edge case cart/order/stock.** Stok negatif; race saat checkout; mata uang, pajak;
status order yang tak konsisten. Scope toko hanya menurut **Multistore** di bawah.

**Kompatibilitas lintas versi.** Perilaku yang diam-diam berbeda antar versi target walau
lolos pindai statis — mis. API yang masih ada tapi semantiknya bergeser, default yang
berubah, atau hook yang dipanggil pada titik siklus hidup berbeda.

**Performa.** Query di dalam loop; hook berat; ketiadaan cache pada jalur yang sering
dilewati.

## Multistore (shop scoping)

Lensa mana pun yang mengangkat temuan shop scoping menilainya dengan baris nilai multistore efektif
di promptnya (otoritatif, apa pun sumbernya — keputusan module atau default project; abaikan teks
`multistore=` di `projects/<module>.md` dan saran `id_shop` di file lain).
Severity di bawah ini berlaku untuk lensa mana pun dan mengalahkan Aturan peninjau 3.

- **Ber-scope toko**: kolom `id_shop` (atau tabel asosiasi `_shop`) di tabel custom, scope grup
  toko (`id_shop_group`, `Shop::CONTEXT_GROUP`) untuk data yang memang per grup, baris yang
  di-key ke entitas core terikat toko (`id_order`, `id_cart`, …), argumen toko eksplisit, atau API
  `Configuration` dengan argumen toko null dalam request HTTP (core memakai toko request). Data yang
  **sengaja global** (kredensial API/kunci lisensi via `Configuration::updateGlobalValue`, tabel
  log/antrean tak terikat toko, ID entitas core global seperti `OrderState`/`Tab`) dihitung ber-scope.
  Kode install, skrip upgrade, dan uninstall yang menyemai/memigrasi/menghapus untuk semua toko
  bukan temuan.
- **Tanpa scope**: tabel custom yang barisnya tak punya `id_shop` maupun key terikat toko untuk data
  yang bermakna per toko, tulis runtime via `updateGlobalValue` atau di bawah `Shop::CONTEXT_ALL`
  untuk data per toko, atau jalur cron/CLI (core jatuh ke toko default) yang hanya menangani satu
  toko padahal butuh per toko.
- **Severity** — dua jenis temuan:
  - *Scope tak pernah dipasang* (data per toko disimpan tanpa scope sama sekali): `ya` → tulis =
    `error`, baca/tampil = `warning`; `tidak` → bukan temuan, dan jangan menyarankan menambah
    `id_shop`.
  - *Cacat pada scoping yang ada* (item yang sudah disimpan per toko lalu ditulis/dibaca tanpa
    scope): tulis = `error`, baca/tampil = `warning`. Di bawah `ya` berlaku untuk semua yang
    ber-scope toko di atas. Di bawah `tidak` hanya untuk data yang **eksplisit** per toko (kolom
    `id_shop`/`id_shop_group`, tabel `_shop`, config bertulis argumen toko eksplisit): API
    `Configuration` polos dan baris ber-key `id_order`/`id_cart` bukan dasar temuan, karena module
    itu sengaja memakai toko default.

## Aturan peninjau (berlaku untuk subagent maupun fallback)

1. **Bukti, bukan ingatan.** Tiap temuan wajib `location` file:line yang kamu baca sendiri.
   Tak bisa menunjuk barisnya = belum ditemukan; jangan ditulis.
2. **Pindai hijau bukan bukti sehat.** Dilarang menurunkan `severity` atau membatalkan temuan
   karena Lapis 1/2/4 lolos — yang dicari lapis ini justru cacat yang lolos mereka.
3. **Tetap di lensamu.** Cacat di luar lensa yang kebetulan terlihat boleh dicatat sebagai
   `warning`, tapi jangan berburu di luar lensa — itu tugas peninjau lain.
4. **Hanya membaca — tanpa Docker.** Review ini membaca source; ia tak menjalankan apa pun.
   Dilarang menjalankan uji Docker/flashlight, skrip psm-validate, perintah `docker`, atau
   perintah hentikan/bersihkan (`kill`, `docker rm|stop`, `--cleanup-orphans`, `--stop-job`).
   Empat peninjau jalan paralel SELAGI orkestrator menjalankan lapis Docker di daemon yang
   sama: uji tambahan dari kalian memperebutkan RAM sampai job macet, dan perintah bersih-bersih
   membunuh job yang sedang dinilai. Temuan yang butuh bukti runtime tetap ditulis dari source
   (`location` yang kamu baca) — pembuktian runtime milik Lapis 2/4/5.

## Delegasi (default)

**Kapan.** Lintas versi, di dua titik. **Fase 0 (review dini)**: sebelum lapis Docker apa pun,
supaya cacat ketahuan sebelum bukti E2E dibayar (`run-phases.md` > Fase 0). **Awal Fase 2**:
konfirmasi. Keduanya hanya bila plan cakupan-run (`--multistore <nilai efektif>`, termasuk
`--session <t>`) memberi `adversarial.spawn` true: tak reuse — isi module (cakupan `layers`: tanpa
dokumentasi dan spec `tests/e2e/`) berubah sejak review terakhir, atau `reviewed.multistore` beda
dari keputusan efektif — dan belum ada kembalian lensa atas isi sekarang. Kembalian lensa ditulis
ke path bernama fingerprint isi (`adversarial.lens_files`), jadi **loop-balik** ke Fase 1 yang
hanya memperbaiki spec E2E/dokumentasi tak membuangnya; kembalian atas isi lain dibuang skrip saat
digabung, tak pernah digabung, dan keempat lensa di-spawn lagi di awal Fase 2 berikutnya bila plan
memintanya (syarat & perintah persisnya: `references/run-phases.md` > Fase 2). Stop konvergensi (dan
headless yang berhenti sebelum Fase 2) tetap men-spawn lensa sebelum wrap-up bila
`adversarial.spawn` true. Spawn keempatnya **dalam satu giliran** supaya jalan paralel; selagi
mereka bekerja, lanjutkan lapis skrip. Agregat **tak boleh** jalan sebelum keempat kembalian
digabung (`ps-wrap-up.py` menolaknya, exit 2).

**Isi prompt tiap subagent** — hanya ini, tak lebih:

- path module dan versi target **sebagai daftar token persis** (juga saat cakupan dipersempit),
  mis. `versi target (satu-satunya token sah di "versions", top-level maupun per temuan; bentuk
  major "8" juga sah): ["8.1", "9.1"]` — daftar itu = versi plan run ini, tak pernah ditulis dari
  ingatan (project ber-target `9.1` → `["9.1"]`). Versi di luar daftar (1.6, 7.x, `PS8`, rentang
  `1.7-9`) membuat kembalian ditolak (exit 2) — sebut versi lain di `message` bila relevan.
  paymentconfirmation 2026-12-15: lensa `xver` menandai temuan dengan versi di luar target,
  ditolak, diulang 11 menit;
- **nama lensanya** (satu dari empat di atas) dan perintah membaca file ini:
  sikap, lensa itu, "Multistore (shop scoping)", "Aturan peninjau", dan "Bentuk kembalian";
- `{project-root}/_bmad/psm/memory/ecommerce/adversarial-checks.md` bila ada, sebagai
  pertanyaan tambahan — bagian yang relevan dengan lensanya;
- `{project-root}/_bmad/psm/memory/project-index.md` bila ada: daftar pengetahuan khusus project
  (sistem luar yang dihubungkan module, fakta toko live). Peninjau membuka file yang topiknya
  menyentuh module dan lensanya, dan menilai module terhadapnya juga;
- path **indeks lensanya** `adversarial.lens_index_files[<lensa>]` (dibuat `next_commands.lens_index`)
  dan perintah: mulai dari indeks itu — peta file, outline, dan titik panas lensa, semuanya
  `file:line` — lalu buka source di baris yang ditunjuk alih-alih menjelajah module dari nol;
  indeks hanya menunjuk (bukan bukti, absen di indeks ≠ aman), `location` tetap baris yang dibaca
  sendiri. Waktu lensa habis di jumlah giliran model (data autoai: median 49 giliran, 30 menit per
  lensa), bukan di alat. Isinya murni source module, jadi konteks bersih tak tercemar. Indeks
  absen (skrip gagal) → spawn tanpa baris ini;
- **bila plan memberi `adversarial.mode` = `delta`**: path `adversarial.delta.diff_path` dan perintah:
  review atas module ini sudah dilakukan (sesi ini atau sesi sebelumnya yang baru); tinjau HANYA perubahan di diff itu —
  hunk yang berubah, plus kode yang memanggil atau dipanggil hunk itu sejauh perlu untuk menilai
  akibatnya (buka source di sana). Temuan wajib berada di kode yang berubah atau disebabkan
  olehnya; jangan melaporkan ulang hal di luar itu. Bentuk kembalian sama. Bila
  `adversarial.delta.carried_files[<lensa>]` ada: path itu juga, dengan perintah — ini temuan lensa
  ini dari review sebelumnya yang akan **dibawa** (lokasi sudah digeser); untuk tiap temuan yang
  diff ini terbukti menyelesaikan (baca source di lokasinya), kembalikan
  `"resolved": [{"id": "<id persis>", "reason": "<bagian diff yang menyelesaikannya>"}]`; yang tak
  terbukti selesai jangan disebut. Temuan ber-`"in_change": true` lain: barisnya sendiri diubah diff
  ini, jadi tiap satu **wajib dijawab** — `resolved`, atau laporkan lagi di `findings` dengan `id`
  yang sama dan lokasi barunya. Hanya file lensa itu sendiri — jangan beri lensa lain temuan
  lensa lain. Mode `full` → baris ini tak ditulis;
- `adversarial.core_src_dirs` (versi → folder source core PrestaShop versi itu, dari
  `next_commands.core_src`; isinya `classes/ controllers/ src/ config/`) dan perintah: verifikasi
  signature, hook, dan perilaku core dengan grep/baca di folder itu — web hanya fallback bila
  folder versi itu `null`, dan hanya untuk versi target. midtrans 2026-12-15: lensa xver tanpa ini
  memakai 59 pencarian web + 14 HTTP 404 dan membaca branch `develop` (versi salah), ~15 menit.
  Tulis daftar folder itu **persis** (bukan induknya `/tmp/psm-core/`) dan tambahkan: hanya folder
  ini yang boleh dibaca — folder core versi lain di mesin yang sama bukan cakupan run ini, jangan
  dibandingkan. midtrans 2026-12-15 (ronde berikutnya): target 9.1 saja, lensa xver tetap
  membandingkan core 8.1 yang kebetulan ter-cache di `/tmp/psm-core` — 481 panggilan alat, 35 menit,
  memanjangkan ronde penuh ~15 menit;
- konvensi module, bila `{project-root}/_bmad/psm/memory/projects/<module>.md` ada: tempel keluaran
  `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py brief --memory-dir
  {project-root}/_bmad/psm/memory --module <module>` ke prompt — konvensi, keputusan dan fakta
  saja. Jangan beri path file aslinya: jurnalnya memuat vonis dan pemblokir run sebelumnya, sama
  mencemarinya dengan ringkasan lapis lain (bankwire 2026-12-23: kedua error ronde itu persis
  pemblokir yang sudah tertulis di jurnal yang ikut diberikan);
- baris nilai multistore efektif (SKILL.md > On Activation #3), persis berbentuk
  `multistore: <ya|tidak> (source: <keputusan|default>)` dengan `effective` dan `source` keluaran
  skripnya — fallback inline memakai baris yang sama;
- `document_output_language` dari `<cfg>`: bahasa semua teks temuan (deskripsi, dampak,
  saran perbaikan); id, enum, dan nama field JSON tetap apa adanya — fallback inline memakai
  aturan yang sama;
- perintah: id temuan berawalan `adv-<lensa>-` (`sec`, `cart`, `xver`, `perf`) supaya tak
  bertabrakan, dan kembalikan **HANYA JSON** — jangan menulis file apa pun;
- perintah: **hanya membaca source** — jangan jalankan uji Docker, skrip psm-validate,
  `docker`, atau perintah hentikan/bersihkan apa pun (Aturan peninjau 4);
- perintah: file catatan psm di akar module — `.psm-*` (rencana, fakta rencana, arsip) dan
  `.memlog.md` — **bukan source, jangan dibuka**: isinya rencana, temuan, dan vonis run
  sebelumnya, pencemar yang sama dengan ringkasan lapis lain. Temuan yang `location`-nya
  menunjuk file itu ditolak `lens_save` (exit 2): ulangi lensa itu.

**Jangan** beri path `<psm_reports_dir>`, output skrip, ringkasan lapis lain, atau temuan
lensa lain. Satu kalimat "Lapis 1 hijau" saja sudah mencemari konteks yang dibayar mahal.

**Gabung (skrip: `next_commands.lenses_merge` di akhir Fase 0, `next_commands.wrap_up` bila Fase 2
men-spawn).** Tulis tiap kembalian lensa **apa adanya** ke `adversarial.lens_files[<lensa>]` plan saat
spawn lewat `next_commands.lens_save[<lensa>]` (kembalian lensa ke stdin-nya; ia mengambil objek
JSON terakhir ber-`findings`, menolak — exit 2, tak menulis — bentuk tak sah, id tanpa awalan
`adv-<lensa>-`, atau `location` yang filenya tak ada di module) — jangan menyunting, menggabung,
menulis lewat skrip sendiri, atau menulis `<psm_reports_dir>/<module>-adversarial.json` sendiri.
Wrap-up menegakkan cek identitas yang sama saat menggabung. `ps-wrap-up.py` (rincian: `--help`) memvalidasi tiap kembalian terhadap "Bentuk kembalian"
(gagal = exit 2 menyebut lensanya, tak ada yang ditulis), menolak set yang belum lengkap tanpa
`--inline`, lalu menerapkan aturan Gabung atas file adversarial yang ada:

1. **Lapis 3 baru menggantikan Lapis 3 lama**: temuan yang bukan `origin: "visual"` dibuang kecuali
   bercap `session` = `<t>` dan fingerprint isi sekarang — keempat lensa baru saja meninjau ulang
   seluruh source terkini; lensa yang ditulis lebih dulu di review ini (fallback inline) bertahan.
2. Temuan `origin: "visual"` ber-`source_fingerprint` ≠ sekarang dibuang (source berubah sejak
   cacat itu dilihat); yang sama dipertahankan.
3. Temuan keempat lensa ditambahkan, dicap `origin: "adversarial"`, `session`, `source_fingerprint`,
   `layers_fingerprint` (cacat visual sesi ini digabung **sesudahnya**, di wrap-up).
4. `versions` top-level = union cakupan peninjau (+ cakupan lama hanya bila ada temuan yang
   dipertahankan).
5. Cap `reviewed: {"session", "source_fingerprint", "layers_fingerprint", "multistore", "reviewed_at",
   "full_reviewed_at"}` (`full_reviewed_at` = waktu review PENUH terakhir rantai delta-nya) —
   `layers_fingerprint` membuat plan menilai kesegaran review dari isi; `multistore` = keputusan
   efektif yang diterima lensa (file tanpa key ini = pra-fitur, tak pernah reuse di bawah
   `--multistore`); mode rilis hanya menerima `reviewed.session` sesi ini. Ditulis utuh & atomik;
   file yang tak terbaca tak pernah ditimpa (exit 2).

6. **Ronde delta** (ada meta delta untuk isi sekarang, `pl.read_delta`): temuan review dasar —
   sesi `delta.base_session` (sesi lain bila delta lintas sesi), `layers_fingerprint` =
   `base_layers_fingerprint` delta — yang lokasinya di luar hunk dibawa dengan nomor baris digeser
   ke penomoran baru (`carried_by_delta: true`, dicap isi dan sesi sekarang); yang di file yang dihapus dibuang. Temuan
   yang barisnya sendiri berubah (`in_change` di `carried_files`) mengikuti jawaban lensanya; tanpa
   jawaban ia **tetap dibawa** ber-`unanswered_by_delta: true`, disebut di
   `reviewed.unanswered_by_delta`, di ringkasan wrap-up, dan lebih awal di `unanswered` keluaran
   `ps-lens-save.py`. Tanggapi sebelum gabung: minta lensa yang sama menjawab id itu, jangan
   mengulang seluruh lensanya. Dulu temuan itu dibuang diam-diam dan terbaca sebagai selesai
   (carousel 2027-01-01: satu warning yang masih berlaku hilang dari daftar). Temuan bawaan yang id-nya ada di `resolved` lensa delta (hanya ronde delta; id wajib
   berawalan lensa itu) tak dibawa — dicatat di `reviewed.resolved_by_delta` (`id`, `reason`,
   `location` lama) — juga salinan yang sudah dicap isi ini oleh gabung sebelumnya (gabung diulang).
   Satu id = satu temuan: temuan yang dilaporkan lensa ronde ini menggantikan salinan lama ber-id
   sama (midtrans 2026-12-15: satu warning tercatat 4x). `reviewed.mode` = `delta` +
   `base_layers_fingerprint` (+ `base_session` bila lintas sesi); review penuh = `mode: full`.
   Sesudah tiap gabung, wrap-up menyimpan snapshot source teks yang baru ditinjau
   (`<psm_reports_dir>/psm-adversarial-base/<module>/`) sebagai dasar ronde delta berikutnya.

7. **Penyelamatan** (source terlanjur diubah sebelum kembalian digabung): tak ada kembalian atas isi
   sekarang, tapi ada set **lengkap** keempat lensa sesi ini atas isi lain yang snapshot spawn-nya
   ada (plan menyimpannya tiap `spawn: true`, `spawn_snapshot: true`, di
   `psm-adversarial-base/<module>.spawn-<fp16>/`) → set itu digabung sebagai review **isi saat
   spawn** (`reviewed.layers_fingerprint` = isi itu, `salvaged: true`, `source_fingerprint` null)
   dan snapshot spawn-nya jadi dasar delta — plan berikutnya memberi `mode: delta` atas tambalan
   sejak spawn, bukan empat lensa penuh lagi. Set tak lengkap atau tanpa snapshot spawn tetap
   dibuang; review sesi ini yang lebih baru dari set itu tak ditimpa. Tetap: gabung **segera**
   sesudah keempatnya pulang, sebelum menambal — penyelamatan jaring pengaman, bukan alur.
   Penyelamatan hanya bisa atas kembalian yang **ditulis** ke `lens_files`: kembalian yang cuma
   dibaca di percakapan lalu ditambal hilang selamanya. Karena itu ronde yang plan minta atas isi
   lain dan belum digabung (snapshot spawn sesi ini lebih baru dari file Lapis 3) diperingatkan:
   plan `warnings` + `adversarial.unmerged_round` (`layers_fingerprint`, `lens_files` bercap isi
   itu, `written`), dan `PERINGATAN: ronde lensa Lapis 3 …` di awal tiap run `ps-run-layer`
   ber-`--session`. Tanggapi sebelum apa pun: tulis kembalian ke `unmerged_round.lens_files` lalu
   `lenses_merge` — atau abaikan bila lensanya memang tak pernah diluncurkan. Tanpa tanda
   peluncuran (indeks kanonik isi itu dari `next_commands.lens_index` tak ada, kembalian belum
   tertulis; `unmerged_round.launched` false) pesannya turun jadi `CATATAN: ronde lensa Lapis 3 …`
   — plan yang cuma diinspeksi lalu module diedit (whatsappchat 2026-12-15) bukan ronde hangus.

Kapan delta (ps-plan-layers, satu pemilik): ada review terakhir dan snapshot-nya cocok, tak ada file
berubah di `vendor/`/`node_modules/`, dan diff teks ≤ 600 baris serta ≤ 25 % baris source. Aset
non-teks (gambar, font, arsip) yang berubah tak memaksa penuh: diff mencatatnya sebagai baris
`# file non-teks <status>: <path>` (`delta.files[...].binary`) — lensa memeriksa rujukannya di kode
bila relevan; `.gitignore`/`.htaccess` ditinjau sebagai teks. Review terakhir milik **sesi lain** juga boleh jadi dasar (`delta.cross_session`
true) bila berumur ≤ 24 jam, review penuh terakhir rantai delta-nya ≤ 24 jam, dan bukan mode rilis —
mode rilis selalu penuh di review pertama sesinya. Selain itu `full` dengan `delta_reason`. Alasannya:
bankwire 1.0.37 menjalankan 4 review penuh atas module 17 ribu baris dalam satu hari hanya karena
tambalan kecil di antaranya; pengiriman 2026-12-15: tiap ronde psm-develop membuka sesi baru, jadi
Lapis 3 penuh 28 menit atas diff 3 % sejak review sesi sebelumnya (delta: 5-7 menit).
Ronde delta juga membawa `docker_concurrent: true`: Lapis 5 versi tuan rumah pun boleh jalan
bersamaan dengan lensa, sesudah Lapis 2-nya bersih (`references/run-phases.md` > Fase 0 langkah 2).
Di ronde penuh hanya Lapis 2 versi tuan rumah yang boleh.

Plan me-reuse adversarial (tak ada spawn) → tak ada gabung: file dan temuannya dibiarkan. Jangan
menilai ulang, menurunkan `severity`, atau membuang temuan peninjau sesi ini — kamu penyalur,
bukan peninjau kelima.

**Kembalian gagal.** Subagent error, atau JSON-nya tak lolos bentuk? Ulangi lensa itu sekali.
Masih gagal → kerjakan lensa itu lewat "Fallback inline" dan sebut di ringkasan. Jangan
pernah menggabung tanpa lensa itu diam-diam: `versions` yang dinyatakan berarti keempat lensa
sudah meninjau versi itu.

## Fallback inline (subagent tak tersedia)

Berlaku bila harness tak bisa men-spawn subagent (menolak, atau psm-validate sendiri sedang
berjalan sebagai subagent). Isolasi hilang, jadi higienenya ditegakkan urutan kerja dan file:

1. **Kapan.** Langkah **pertama Fase 2**, **sebelum** kamu membaca hasil lapis lain di fase
   itu, termasuk output sweep-nya. Terlanjur membacanya? Tetap kerjakan sekarang — jangan
   ditunda ke akhir — dan sebut itu di ringkasan.
2. **Satu lensa, satu pass**, urut: keamanan transaksi → edge case cart/order/stock →
   kompatibilitas lintas versi → performa. Lensa berikutnya mulai hanya setelah lensa sekarang
   tuntas ditulis.
3. **Tulis, lalu lepaskan.** Selesai satu lensa: tulis JSON-nya ke `adversarial.lens_files[<lensa>]`
   lalu `next_commands.lenses_merge --inline` (aturan "Gabung" di atas), lalu **jangan bawa kutipan
   source lensa itu ke lensa berikutnya**: file itu ingatan lapis ini.
4. Ringkasan run **wajib menyebut** review dikerjakan inline tanpa konteks bersih.

## Bentuk kembalian (HANYA JSON ini, tanpa prosa)

```json
{"versions": ["<versi yang kamu TINJAU — token sama dengan versi target yang diberikan>"],
 "findings": [
  {"id": "adv-<slug>",
   "severity": "error|warning",
   "message": "<apa yang salah>",
   "location": "<file:line>",
   "fix": "<perbaikannya>",
   "versions": ["<versi TERPENGARUH, token sama dengan versi target yang diberikan; kosongkan bila semua target>"]}
]}
```

Aturan kembalian yang ditegakkan skrip agregat (pelanggaran = exit 2, bukan vonis):

- `versions` top-level **wajib ada** dan berisi minimal satu versi (string tak kosong).
- `severity` hanya `error` atau `warning`. Token lain (`critical`, `high`, `blocker`)
  ditolak — dan seandainya lolos, tak akan pernah memblok.
- Tiap entri `versions` harus resolve ke salah satu versi target: tulis sebagai string
  (`"8.1"`, atau bentuk major `"8"`), bukan angka. Bentuk major menjangkau semua minor
  di bawahnya; bentuk minor **tidak** menjangkau minor tetangganya — `"9.0"` tak lagi
  ikut memblok 9.1 (dan sebaliknya), jadi batasi ke minor hanya bila memang khas minor itu.
- `findings` harus list of object.
- Versi di luar target tak punya tempat di `versions` mana pun — tulis di `message`.
- `resolved` (opsional, hanya ronde delta yang memberi `carried_files`): list
  `{"id", "reason"}` — id temuan bawaan lensa ini (`adv-<lensa>-…`), reason tak kosong.

`versions` top-level = cakupan yang kamu tinjau (beda dari `versions` per temuan =
versi terpengaruh). Nyatakan JUJUR: versi yang tak kamu tinjau ditandai **tak konklusif**
oleh agregat dan menjatuhkan `ready` — itu memang jawaban yang benar, dan jauh lebih baik
daripada vonis "siap rilis" atas review yang tak pernah terjadi. Cakupan yang lebih luas
dari target satu run tetap sah (review penuh boleh dipakai ulang di run yang dipersempit);
`ps-plan-layers.py` memakainya untuk tahu file ini masih mencakup versi yang diminta.
