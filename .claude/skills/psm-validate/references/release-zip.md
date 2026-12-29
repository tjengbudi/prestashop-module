# ZIP rilis: rakit, periksa, pasang dari ZIP

psm-validate menilai **folder** module; toko menerima **ZIP**. File yang lupa di-commit lolos semua lapis
tetapi hilang dari rilis, catatan kerja ikut terkirim, atau nomor versinya tak sama. Satu skrip menutup
celah itu; isi ZIP, daftar pemeriksaan, dan arti tiap field ada di `--help`-nya.

## Kapan

- Budi memintanya ("buat ZIP rilis", "rilis module"), atau
- vonis mode rilis baru saja `release_grade: true` → tawarkan sekali, sesudah pertanyaan commit terjawab.

Tak pernah di akhir fase biasa atau sesudah validate harian, kecuali Budi meminta ZIP coba-coba. Headless:
hanya bila pemanggil memintanya.

## Urutan

1. Vonis rilis (`--release`, `references/run-phases.md` > Kesegaran bukti & mode rilis) `ready` dan segar.
2. Semua isi module ter-commit: ZIP dirakit dari commit terakhir, bukan dari folder.
3. ```
   uv run scripts/ps-release-zip.py <module-path> --out-dir "{project-root}/_bmad-output/psm-release" \
     --reports-dir <psm_reports_dir> --config <cfg>
   ```
   Pemasangan dari ZIP di tiap versi target memakan beberapa menit dan memakai Docker: jalankan di latar.
4. Laporkan menurut `status`:

| `status` | Artinya | Lakukan |
|---|---|---|
| `ready` | `<module>-<versi>.zip` + `.sha256` terbukti | sebut path, versi, ukuran, `sha256`, dan versi PrestaShop yang diuji |
| `draft` | ZIP ada, belum terbukti sebagai rilis (`not_ready`) | sebut alasannya apa adanya; jangan menyebutnya rilis dan jangan mengganti namanya |
| `blocked` | `errors`; tak ada ZIP | betulkan sebabnya (tabel di bawah), ulangi |
| `test_failed` | ZIP itu tak terpasang atau merusak halaman; tak ada ZIP baru | cari file yang dibutuhkan module tetapi sengaja tak dikirim (`tests/`, `_dev/`, `export-ignore`, `.zipignore`); log di `test.reports_dir` |

| `errors[].code` | Perbaikan |
|---|---|
| `not_committed` | File milik module → commit. File pengembangan → `export-ignore` di `.gitattributes` (dipakai juga oleh CI) atau `.zipignore`. `vendor/` → commit hasil `composer install --no-dev -o`; tanpa itu module mati di toko. Commit menunggu izin Budi seperti biasa |
| `version_mismatch` | Samakan `config.xml` dan skrip `upgrade/` dengan `$this->version` |
| `version_reused` | Versi itu sudah pernah keluar dengan isi lain: naikkan versi. Hanya bila Budi memastikan tak seorang pun menerimanya, tag atau ZIP lamanya boleh dihapus, oleh Budi atau atas perintahnya |
| `secret` | Keluarkan dari git, dan beri tahu Budi bahwa kunci itu harus diganti: ia sudah ada di riwayat |
| `dev_dependency` | `composer install --no-dev`, commit |

Sesudah perbaikan yang mengubah isi module, vonisnya basi: validate mode rilis lagi, baru ZIP lagi. Menambah
baris `.gitattributes` di luar folder module tak mengubahnya.

Warning `git_archive` = CI yang merakit ZIP sendiri dengan `git archive` masih mengirim file-file itu.
Tawarkan menambahkannya ke `.gitattributes`, satu kali untuk semuanya.

## Sesudah ZIP jadi

Tag, push, mengunggah ke server atau NAS, dan membuat halaman rilis **selalu menunggu perintah Budi**, satu per
satu. Project yang CI-nya merilis dari tag: ZIP milik CI-lah yang sampai ke toko; ZIP ini membuktikan bahwa
commit itu layak ditag. Folder `_bmad-output/psm-release/` tak di-commit.

Yang tak dibuktikan: upgrade dari rilis sebelumnya di toko yang berisi data. Itu tugas skenario Lapis 5/E2E
module (skrip `upgrade/`); bila module belum punya, sebutkan saat melaporkan rilis yang membawa skrip upgrade.
