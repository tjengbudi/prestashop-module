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

**Edge case cart/order/stock.** Stok negatif; race saat checkout; mata uang, pajak,
multistore; status order yang tak konsisten.

**Kompatibilitas lintas versi.** Perilaku yang diam-diam berbeda antar 1.7/8/9 walau
lolos pindai statis — mis. API yang masih ada tapi semantiknya bergeser, default yang
berubah, atau hook yang dipanggil pada titik siklus hidup berbeda.

**Performa.** Query di dalam loop; hook berat; ketiadaan cache pada jalur yang sering
dilewati.

## Multistore (shop scoping)

Lensa mana pun yang mengangkat temuan shop scoping menilainya dengan baris keputusan multistore
di promptnya (otoritatif; abaikan teks `multistore=` atau catatan skip di `projects/<module>.md`).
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
    `error`, baca/tampil = `warning`; `none` → tetap ditinjau, maksimal `warning`, dan `message`-nya
    meminta operator mencatat keputusan multistore (psm-develop/psm-plan, atau `psm:keputusan`);
    `tidak` → bukan temuan.
  - *Cacat pada scoping yang ada* (item yang sudah disimpan per toko lalu ditulis/dibaca tanpa
    scope): di bawah ketiga nilai, tulis = `error`, baca/tampil = `warning` — cap `none` tak berlaku.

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
konfirmasi — hanya bila plan kanonik tak me-reuse, yaitu isi module (cakupan `layers`: tanpa
dokumentasi dan spec `tests/e2e/`) berubah sejak review terakhir (patch Fase 1 membasikan review). Kegagalan tier 1 memicu **loop-balik** ke Fase 1 (tier 0): kembalian lensa
yang belum digabung **dibuang** saat itu, tak pernah digabung sesudah patch, dan keempat lensa
di-spawn lagi di awal Fase 2 berikutnya — kecuali plan kanonik (flag sama tanpa `--per-version`,
termasuk `--session <t>`) me-reuse adversarial (dan `reviewed.multistore` sama dengan keputusan
efektif) atau lensa dari `source_fingerprint` plan yang sama
masih belum digabung (syarat & perintah persisnya: `references/run-phases.md` > Fase 2).
Kembalian yang di-spawn di bawah `source_fingerprint` lain juga dibuang. Stop konvergensi (dan
headless yang berhenti sebelum Fase 2) tetap men-spawn lensa sebelum wrap-up, kecuali plan kanonik me-reuse adversarial (biasanya hasil Fase 0). Spawn keempatnya **dalam satu giliran** supaya jalan paralel; selagi
mereka bekerja, lanjutkan lapis skrip Fase 2. Agregat **tak boleh** jalan sebelum keempat
kembalian digabung.

**Isi prompt tiap subagent** — hanya ini, tak lebih:

- path module dan versi target (juga saat cakupan dipersempit);
- **nama lensanya** (satu dari empat di atas) dan perintah membaca file ini:
  sikap, lensa itu, "Multistore (shop scoping)", "Aturan peninjau", dan "Bentuk kembalian";
- `{project-root}/_bmad/psm/memory/ecommerce/adversarial-checks.md` bila ada, sebagai
  pertanyaan tambahan — bagian yang relevan dengan lensanya;
- `{project-root}/_bmad/psm/memory/projects/<module>.md` bila ada (konvensi module);
- baris keputusan multistore efektif (SKILL.md > On Activation #3), persis salah satu:
  `multistore: ya (source: keputusan)`, `multistore: tidak (source: keputusan)`,
  `multistore: none (source: no decision)` — fallback inline memakai baris yang sama;
- `document_output_language` dari `<cfg>`: bahasa semua teks temuan (deskripsi, dampak,
  saran perbaikan); id, enum, dan nama field JSON tetap apa adanya — fallback inline memakai
  aturan yang sama;
- perintah: id temuan berawalan `adv-<lensa>-` (`sec`, `cart`, `xver`, `perf`) supaya tak
  bertabrakan, dan kembalikan **HANYA JSON** — jangan menulis file apa pun;
- perintah: **hanya membaca source** — jangan jalankan uji Docker, skrip psm-validate,
  `docker`, atau perintah hentikan/bersihkan apa pun (Aturan peninjau 4).

**Jangan** beri path `<psm_reports_dir>`, output skrip, ringkasan lapis lain, atau temuan
lensa lain. Satu kalimat "Lapis 1 hijau" saja sudah mencemari konteks yang dibayar mahal.

**Gabung (orkestrator: di akhir Fase 0, dan sekali di wrap-up bila Fase 2 men-spawn).** "Plan terakhir" di bawah = plan kanonik tempat lensa di-spawn (Fase 0: plan Fase 0-nya). Setelah keempatnya kembali: validasi tiap kembalian
terhadap "Bentuk kembalian"; baca `<psm_reports_dir>/<module>-adversarial.json` bila ada, lalu:

1. **Lapis 3 baru menggantikan Lapis 3 lama.** Buang dari `findings` yang ada tiap temuan yang
   **bukan** `origin: "visual"` dan tak bercap `session` = `<t>` **dan** `source_fingerprint` =
   plan terakhir — temuan Lapis 3 run sebelumnya, juga temuan lama tanpa `origin`. Keempat lensa
   baru saja meninjau ulang seluruh source terkini: temuan yang masih nyata muncul lagi dari
   mereka, yang tak diangkat lagi tak berlaku. (Cap sesi + fingerprint menjaga fallback inline:
   lensa yang ditulis lebih dulu di run yang sama tak terhapus oleh lensa berikutnya.)
2. Buang juga temuan `origin: "visual"` yang `source_fingerprint`-nya ≠ plan terakhir — source
   berubah sejak cacat itu dilihat, dan sel-selnya dijalankan & ditinjau ulang di run ini.
   Temuan visual ber-fingerprint sama dipertahankan.
3. Tambahkan `findings` keempat lensa, tiap temuan dicap `origin: "adversarial"`,
   `session: <t>`, `source_fingerprint: <plan terakhir>` (cacat visual Lapis 4 sesi ini di-read-merge
   **sesudah** gabungan ini, SKILL.md > Lapis 4).
4. `versions` top-level = **union** cakupan keempat peninjau + cakupan lama **hanya bila** ada
   temuan visual yang dipertahankan.
5. Cap top-level `reviewed: {"session": "<t>", "source_fingerprint": "<plan terakhir>", "layers_fingerprint": "<layers_fingerprint plan terakhir>", "multistore": "<ya|tidak|none>"}`
   (`layers_fingerprint` = field plan yang sama namanya; dengannya plan menilai kesegaran review dari isi,
   bukan mtime — tanpanya plan jatuh ke aturan mtime lama)
   (`multistore` = keputusan efektif yang diterima lensa, selalu ditulis; file tanpa key ini = pra-fitur) —
   menandai review ini dikerjakan di sesi ini; mode rilis (`run-phases.md` > Kesegaran bukti &
   mode rilis) hanya menerima file adversarial ber-`reviewed.session` sesi ini. Tulis balik
   sebagai JSON utuh.

Plan kanonik me-reuse adversarial (tak ada spawn) → tak ada gabung: file dan temuannya dibiarkan.
Reuse hanya sah bila `reviewed.multistore` sama dengan keputusan multistore efektif; beda, atau key
absen, berarti keempat lensa di-spawn ulang seperti Fase 2 baru (`run-phases.md` > Fase 2 langkah 2).
Jangan menilai ulang, menurunkan `severity`, atau membuang temuan peninjau sesi ini — kamu
penggabung, bukan peninjau kelima.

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
3. **Tulis, lalu lepaskan.** Selesai satu lensa: read-merge ke
   `<psm_reports_dir>/<module>-adversarial.json` dengan aturan "Gabung" di atas, lalu **jangan
   bawa kutipan source lensa itu ke lensa berikutnya**: file itu ingatan lapis ini.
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

`versions` top-level = cakupan yang kamu tinjau (beda dari `versions` per temuan =
versi terpengaruh). Nyatakan JUJUR: versi yang tak kamu tinjau ditandai **tak konklusif**
oleh agregat dan menjatuhkan `ready` — itu memang jawaban yang benar, dan jauh lebih baik
daripada vonis "siap rilis" atas review yang tak pernah terjadi. Cakupan yang lebih luas
dari target satu run tetap sah (review penuh boleh dipakai ulang di run yang dipersempit);
`ps-plan-layers.py` memakainya untuk tahu file ini masih mencakup versi yang diminta.
