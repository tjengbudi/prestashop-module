# Seksi Penerimaan — "apa yang harus lolos", ditulis sebelum implementasi

Dipakai psm-plan dan psm-develop saat menulis `.psm-develop-plan.md`, dan psm-develop saat
menerapkan. Tujuannya: perilaku yang nanti diuji browser **ikut di-review bersama rencana**, dan
spec uji ditulis dari keputusan itu, bukan ditebak sesudah kode jadi. Kegagalan E2E yang
sumbernya spec keliru atau perilaku yang tak pernah disepakati adalah kelompok rework terbesar.

## Bentuk

Di tiap seksi `## <function>`, sesudah baris `Status:`, satu sub-seksi **H3** (bukan H2 — H2 =
fungsi baru bagi `--pair-check`) dengan judul dalam `document_output_language` dan penanda mesin
di baris judulnya, mis. `### Acceptance <!-- psm:penerimaan -->`. Sub-seksi ini tak pernah memuat
baris `Status:`. Companion `.psm-develop-plan.json` tak berubah.

Isinya, empat bagian:

1. **Skenario** — tiap skenario ber-ID stabil `acc-<function-slug>-<n>`, satu baris *Given*
   (keadaan awal), *When* (aksi pengguna/admin di halaman FO/BO tertentu), *Then* (hasil yang
   **terlihat**: teks, elemen, nilai di form/list, atau efek data yang tampak di UI), plus file
   tujuannya:
   - `tests/e2e/<nama>.json` (Lapis 4) — perilaku dari toko bersih;
   - `tests/scenarios/<nama>.json` (Lapis 5) — perilaku dari keadaan rusak/khusus (config
     membayangi, data duplikat, upgrade dari versi lama).
   Fungsi yang mengubah perilaku FO atau BO punya minimal satu skenario Lapis 4.
2. **Halaman & penanda per versi** — halaman yang disentuh tiap skenario, per versi target bila
   berbeda (route legacy 1.7/8 vs Symfony 9, interstitial yang hanya ada di sebagian versi).
   Pegangan selector, berurutan:
   1. **elemen milik module sendiri** — id/class/`data-*` yang dirender template module dan
      dirancang di fungsi ini (mis. `#<module>-bank-list`, `data-psm-<module>="…"`): stabil lintas
      versi karena module yang memegangnya; rancang penanda ini sebagai bagian fungsi;
   2. fakta core yang **sudah terverifikasi** (katalog
      `<skills-dir>/psm-validate/references/e2e-selectors.md` dan tambahan project-nya
      `{project-root}/_bmad/psm/memory/tech/e2e-selectors.md`, catatan per-versi module, KB
      `{project-root}/_bmad/psm/memory/tech/`), disebut sumbernya;
   3. selector core lain = **asumsi**: tandai `(belum terverifikasi)`; itu yang pertama dicek
      bila skenario gagal.
3. **Sentuhan di luar module** — apa yang fungsi ini baca/ubah di luar tabelnya sendiri (config
   core, order state, template mail/theme, hook yang juga dipakai module lain) dan perilakunya di
   bawah baris `Multistore:`. Bahan untuk lensa Lapis 3 dan skenario Lapis 5.
4. **Tak teruji browser** — perilaku yang sengaja tak diuji Lapis 4 (mis. cron, webhook, batas
   konkurensi), masing-masing dengan cara membuktikannya (Lapis 5, static, review, cek server)
   atau alasan tak diuji. Tanpa daftar ini E2E smoke-only lolos diam-diam.
   **Cek server** = perilaku tanpa hasil terlihat dan bukan keadaan DB (mis. nilai kembalian
   sebuah method): langkah `php` di spec `tests/e2e/` yang keluar ≠ 0 bila hasilnya salah.
   Kegagalannya vonis, tetapi runner tak menghitungnya assertion: spec itu tetap memuat satu
   assertion terlihat, dan perilakunya didaftar di sini dengan nama spec-nya.

**Hitungan uang dan pembagian wajib diuji dengan data acak.** Berlaku bila fungsi menghitung atau
membagi harga, diskon, pajak, ongkir, stok, atau memilih kombinasi terbaik (mis. barang mana masuk set
mana). Contoh tetap tak cukup: pembagian diskon carousel (Des 2026) lolos semua contohnya, lalu
diperbaiki delapan kali berturut-turut, dan baru stabil sesudah dibandingkan atas 20.000 keranjang
acak. Tulis satu skenario Lapis 5 (`acc-<function-slug>-<n>`, fixture PHP di
`tests/scenarios/fixtures/`) yang:
- membuat kasus acak dengan **benih tetap** (`mt_srand(<angka>)`) supaya kegagalan bisa diulang:
  beberapa ribu kasus kecil, mencakup nol, satu, jumlah besar, harga berpecahan, dan mata uang tanpa
  desimal;
- membandingkan tiap hasil dengan **acuan sederhana**: hitungan paling lugas atau coba semua
  kemungkinan, ditulis terpisah di fixture dan tak memanggil kode yang diuji. Acuan tak mungkin
  ditulis → nyatakan sifat yang harus selalu benar, mis. jumlah bagian = total, keranjang dan
  pesanannya memberi angka sama, tak pernah lebih rendah dari nol, urutan barang tak mengubah hasil;
- mencetak satu kasus gagal terkecil beserta masukannya, bukan hanya "gagal".

Batas yang disengaja (mis. selisih pembulatan satu satuan terkecil) ditulis di skenario sebagai
angka. Hitungan intinya dirancang sebagai fungsi yang bisa dipanggil dengan angka saja, tanpa
keranjang sungguhan, supaya ribuan kasus selesai dalam hitungan detik.

**Kemampuan browser yang belum terbukti di runner.** *Then* yang baru muncul bila sebuah kemampuan
browser berhasil di runner headless (clipboard, izin, unduhan, geolokasi, notifikasi) tak boleh
bersandar pada asumsi `(belum terverifikasi)`: langkah itu bisa merah pada kode yang benar, lalu
dirute sebagai cacat padahal bukan. Pilih satu dan tulis di skenarionya:
- *Then* dinyatakan atas hal yang terlihat tanpa kemampuan itu (mis. tombol ada dan membawa nilai
  yang akan disalin di penanda milik module);
- skenario menjalankan jalur cadangan yang tak butuh kemampuan itu, dan menyebut cara
  memaksanya dengan aksi yang ada di `ps-e2e-run.py --help`;
- perilakunya pindah ke **Tak teruji browser**, beserta cara membuktikannya.
Apa pun pilihannya, bila perilaku itu dijalankan skrip, sisakan satu *Then* yang merah bila
skripnya tak termuat atau handler-nya tak jalan: nyatakan atas penanda milik module yang dipasang
skrip pada hasil mana pun (mis. sesudah klik, atribut `data-<module>-copy-state` terpasang, apa
pun isinya). Tanpa itu skenario tetap hijau pada module yang skripnya tak pernah termuat.
Asumsi selector core (butir 2.3) tetap boleh: itu salah alamat yang ketahuan di percobaan pertama,
bukan kemampuan yang tak ada.

**Jangan mematok jumlah yang tumbuh bersama module** — jumlah hook, setelan, tabel, tab. Test
semacam `26 hook terdaftar` merah tiap kali fungsi baru menambah satu, padahal tak ada yang rusak
(carousel, Des 2026: tiga siklus). Bandingkan dengan sumbernya (daftar hook yang didaftarkan module
sendiri = yang ada di database sesudah install atau reset), atau cek nama yang dibutuhkan fungsi ini.

Skenario menyatakan **apa** yang dicek (*Then*); spec JSON memegang **cara** mengeceknya. Patokan
ini yang dipakai `<skills-dir>/psm-validate/references/failure-routing.md` untuk membedakan
perbaikan `spec` (cara) dari `desain` (apa).

## Saat menerapkan (psm-develop): spec dulu

Sebelum mengubah source, tulis spec tiap skenario `direncanakan` ke file tujuannya — skenario
yang sama, *Then* yang sama, tanpa menambah atau mengurangi assertion:
- aksi hanya dari kosakata `uv run <skills-dir>/psm-validate/scripts/ps-e2e-run.py --help` —
  aksi tak dikenal membuat **seluruh** skenario dilewati;
- selector/route core: `<skills-dir>/psm-validate/references/e2e-selectors.md` (+ KB
  `tech/e2e-selectors.md` project); pola BO lintas-versi dan `requires`:
  `<skills-dir>/psm-validate/references/e2e-quickstart.md`;
- tiap spec E2E menulis `requires`: nama spec yang menyiapkan keadaannya, atau `[]` bila mandiri
  (lebih disukai: keadaan disiapkan sendiri lewat `given`). Tanpa kunci itu runner tak bisa membagi
  run ke beberapa container;
- `given` menetapkan **semua** yang diandalkan spec, juga nilai yang "biasanya sudah begitu": saklar
  module, data yang harus tidak ada, isi keranjang. Pembagian container berubah tiap run, jadi spec
  lain yang berbeda bisa jalan lebih dulu (carousel 2027-01-01: tiga spec hijau sendirian, merah di run
  gabungan karena saklar statistik mati dan data uji spec lain masih ada);
- bentuk skenario Lapis 5: `uv run <skills-dir>/psm-validate/scripts/ps-scenario-run.py --help`.

Sesudah spec ditulis, sebelum source disentuh: `uv run <skills-dir>/psm-validate/scripts/ps-spec-lint.py
<module-path> --config <cfg>` sampai exit 0 (`<cfg>` = field `config` keluaran `uv run
<skills-dir>/psm-validate/scripts/ps-run-config.py --project-root "{project-root}"`; tanpa `--config`
potongan PHP spec dicek di versi bawaan skrip, bukan versi target project) — spec yang dilewati lapisnya (salah ketik, field kosong) tak pernah
merah karena alasan yang benar.

Spec itu merah sampai fungsinya diterapkan — itu yang diharapkan (loop TDD Lapis 4). Menulis
spec dari seksi Penerimaan bukan revisi rencana. Skenario yang ternyata tak bisa ditulis seperti
dinyatakan (aksi tak tersedia, halaman tak ada di satu versi) = revisi rencana: kembali ke
gerbang persetujuan sebelum menerapkan.

## Rencana lama

Rencana tanpa sub-seksi ini (pra-fitur) yang masih punya item `direncanakan`: tambahkan
sub-seksinya sebelum review loop — revisi substantif. Item `diterapkan` tak diberi seksi
Penerimaan surut.
