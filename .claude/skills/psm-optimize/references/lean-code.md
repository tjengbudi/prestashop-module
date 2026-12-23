# Ramping kode — code mati dan API usang

Kelas terpisah dari optimasi performa. Menghapus code mati hampir tak mempercepat PHP (opcache), dan mengganti API deprecated tak mengubah kecepatan. Manfaatnya: module lebih kecil untuk dirawat dan diaudit, permukaan serangan lebih sempit, dan tak ada kejutan saat versi PrestaShop berikutnya menghapus API yang masih dipakai. Laporkan begitu, jangan dijual sebagai "lebih cepat".

## Dua alat

**Code mati** — `uv run scripts/ps-dead-code.py <module-path> -o <out>/<module>-dead-code.json` (statis, detik). Kandidat per jenis (`unused_private_method`, `unused_method`, `unused_function`, `unregistered_hook_method`, `hook_without_method`, `unused_template`, `unused_asset`, `config_write_only`, `unused_class`, `unused_table`) dengan `confidence`:

- **tinggi** — method private atau key Configuration yang tak pernah dibaca. Hampir selalu benar-benar mati. Contoh nyata: `buttonPreview` whatsappchat, yang satu-satunya pemanggilnya ada di blok `/* … */`.
- **sedang** — fungsi, class, tabel, template, atau aset tanpa rujukan, dan hook yang tak pernah didaftarkan.
- **rendah** — public method yang mungkin dipanggil core, atau nama yang mungkin dirakit dinamis. Script menandai alasannya di `reason` dan `notes`.

Library pihak ketiga yang dibundel (subfolder ber-`composer.json`/`LICENSE`) dilewati otomatis dan dicatat di `skipped_libraries`. Library tanpa penanda dikecualikan dengan `--exclude <folder>`.

**API usang** — `uv run <skills-dir>/psm-validate/scripts/ps-deprecated-scan.py <module-path> --config <cfg> -o <psm_reports_dir>/<module>-deprecated.json` (flashlight, ±1 menit per versi; `<cfg>` = field `config` keluaran `uv run <skills-dir>/psm-validate/scripts/ps-run-config.py --project-root "{project-root}"`, dijalankan tiap kali — versi yang dipindai = `psm_target_versions`-nya). Hasilnya pemanggilan yang ditandai `@deprecated` oleh core versi target itu sendiri, lengkap dengan catatan pengganti dari core (mis. "8.0.0 Use resetStaticCache method instead") dan daftar versi tempat ia deprecated. `conclusive` false (canary tak terlapor) = tak ada klaim "bersih" untuk versi itu.

## Memeriksa kandidat sebelum diusulkan

Tiap kandidat dibuka di kode, karena PrestaShop banyak memanggil secara dinamis:

- **Hook** — cek `registerHook` dengan variabel atau konstanta, hook yang didaftarkan dari konfigurasi atau DB, dan alias `ps_hook_alias`. Hook tak terdaftar bisa jadi fitur yang mati, tapi bisa juga bug registrasi. Kalau ragu, tanyakan ke Budi.
- **Template, aset, dan class dengan `notes` dinamis** — cari perakitan nama (`'Control_' . $type`, `$hookName . '.tpl'`) sebelum menyimpulkan mati.
- **Controller front/admin** tak pernah jadi kandidat, karena dirutekan lewat URL atau Tab. Script juga tak memeriksa `upgrade/`, `override/`, `mails/`, dan `translations/`.
- **Tabel dan key Configuration** — menghapus code yang menulisnya tidak menghapus datanya di toko yang sudah terpasang. Pembersihan data butuh skrip upgrade (`upgrade/upgrade-<versi>.php`) dan termasuk perubahan berisiko (menyentuh data existing) menurut `<skills-dir>/psm-review-loop/references/callers.md`.
- **API usang** — ganti dengan pengganti yang disebut core hanya bila pengganti itu ada di **semua** versi target. Kalau tidak ada, pakai cabang versi (`version-safe-patterns.md`), atau biarkan dan catat di rencana sebagai "deprecated di X, tak ada pengganti lintas versi".

## Rencana, bukti, dan batas

Masukkan kandidat yang sudah diperiksa ke `.psm-optimize-plan.md` sebagai seksi **Ramping kode**: per item — jenis, lokasi, bukti tak terpakai (rujukan yang dicari dan tak ditemukan), usulan (hapus atau ganti API), dan dampak data bila ada. Item berikutnya melewati review loop (uji risiko yang sama), gerbang persetujuan, Terapkan, dan Verifikasi seperti optimasi lain.

Bukti kelas ini (Verifikasi): jalankan ulang alat yang sama. Kandidat yang dihapus atau temuan deprecated yang diganti harus hilang tanpa kandidat atau temuan baru, dan psm-validate tak mundur di tiap versi target. Tak ada klaim performa.
