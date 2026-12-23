# Titik aman — kapan dan cara pindah ke sesi baru

Kenapa: model lokal yang berjalan berjam-jam, dengan beberapa kali compaction, bergeser bahasa dan
makin lambat. Ini teramati 2026-12-09 dan 2026-12-10, di sesi 11 jam dan 27 jam. Semua keadaan psm
tersimpan di file: rencana `.md` + `.json`, `verify_attempts`, laporan lapis berfingerprint, dan
memlog. Karena itu sesi baru bisa melanjutkan tanpa kehilangan apa pun, asal pergantiannya terjadi
di **titik aman**.

## Syarat titik aman

Semua syarat harus benar:
- Tak ada edit file yang setengah jadi. Status item di artefak rencana (`.md` dan `.json`) sama dengan isi source.
- Tak ada job Docker milik run ini yang masih jalan. Keeper warm sesi ini sudah dihentikan. Flag job di file ini, `--list-jobs` dan `--stop-job <id>`, milik `ps-flashlight-run.py` di skill `psm-validate`.
- Hasil yang sudah didapat tersimpan di file-nya: rencana ditulis, temuan Lapis 3 digabung, dan tak ada entri `<module>-visual-pending.json` bertanda sesi ini. Entri itu hanya digabung oleh wrap-up sesi yang sama.
- Tidak sedang di tengah run psm-review-loop. Ronde-ronde satu run tak dilanjutkan lintas sesi, jadi titik amannya sesudah loop berhenti.

## Di titik aman (interaktif)

Sampaikan satu baris ke user dalam `{communication_language}`. Isinya:
- bahwa ini titik aman;
- apa yang sudah tersimpan;
- perintah persis untuk melanjutkan di sesi baru.

Perintah lanjut selalu memakai **skill terluar yang dipanggil user**, bukan skill anak. Contoh: `/psm-develop <module>` saat psm-develop sedang memvalidasi, bukan `/psm-validate`. Alasannya, langkah penutup skill terluar (tawaran commit, catatan konteks) tetap jalan.

Sarankan sesi baru dengan tegas bila sesi sudah panjang atau konteks pernah dipadatkan. Tandanya: ada ringkasan percakapan sebelumnya. Lalu **lanjutkan** seperti biasa, kecuali user memilih berhenti.

Mode headless: lewati baris ini, karena pemanggil yang mengatur sesi.

## Bila user minta berhenti

Contoh permintaan: "simpan dan berhenti", "stop di titik aman".

1. Jangan mulai langkah baru. Selesaikan langkah yang sedang jalan sampai syarat titik aman terpenuhi.
2. Job Docker yang sedang jalan ditunggu sampai selesai. Bila user minta berhenti segera, hentikan hanya job milik run ini dengan `--stop-job <id>`. Hasil lapis yang terpotong tidak dihitung, dan sesi baru mengulangnya.
3. Tulis status terkini ke artefak rencana, lalu satu baris memlog: `uv run "{project-root}/_bmad/psm/scripts/memlog.py" append --path <module-path>/.memlog.md --type event --by <skill> --text "paused at <langkah>; resume: <perintah>"`.
4. Laporkan ke user tiga hal: yang tersimpan, yang belum selesai, dan perintah lanjut. Sarankan menutup sesi lalu membuka sesi baru (omp: `omp`, bukan `omp -c`). Lalu berhenti.

Resume di sesi baru memakai jalur Resume yang sudah ada di tiap skill. Jalur itu merekonsiliasi rencana dengan kode dulu, jadi status tak dipercaya buta.
