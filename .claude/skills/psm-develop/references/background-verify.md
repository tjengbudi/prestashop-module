# Validate di latar atas snapshot

Berlaku hanya bila Budi memintanya — "lanjut fungsi berikutnya selagi validate jalan", "validate di latar" — atau pemanggil headless memberi `--verify-background`. Tanpa itu langkah Verifikasi psm-develop berjalan seperti tertulis di SKILL.md dan file ini tak dipakai.

**Kenapa snapshot.** Lapis Docker psm-validate memakan puluhan menit dan hampir seluruhnya waktu tunggu. Bukti validate dicap isi module saat run mulai, jadi folder kerja tak boleh disunting selagi ia jalan. Snapshot — worktree git beku pada satu commit — memisahkan keduanya: lapis Docker membuktikan fungsi yang baru diterapkan di sana, folder kerja meneruskan fungsi berikutnya. Yang dihemat adalah satu putaran tunggu; yang dibayar: vonis snapshot hanya berlaku untuk isi snapshot, sehingga status lolos module tetap datang dari satu validate penuh di akhir.

Skripnya: `scripts/ps-snapshot.py` (`start`, `status`, `drop`; rincian di `--help`) dan `<skills-dir>/psm-validate/scripts/ps-validate-docker.py`, yang menjalankan Lapis 1, 2, 5 dan 4 tanpa agen dan tanpa Lapis 3, lalu menulis satu vonis bertanda `skipped_by_design`. Path `scripts/…` resolve dari folder psm-develop.

## Memulai

Titik mulainya: semua item fungsi ini `diterapkan` dan cek rencana bersih — tempat Verifikasi biasanya dipanggil.

1. **Commit titik-cek.** Snapshot lahir dari isi ter-commit, dan fungsi berikutnya butuh jaring undo yang bersih. Minta izin Budi sekali untuk seluruh sesi mode ini (headless: `--verify-background` adalah izinnya). Tulis dulu satu baris memlog `latar: titik-cek untuk <fungsi>, validate di latar` — sesudah commit ia akan mengotori tree lagi — lalu commit module, konteks module, rencana dan memlog dengan pesan berawalan `wip(unverified): <fungsi>`. Awalan itu yang memberi tahu pembaca riwayat bahwa commit ini belum divonis. Baris konteks module per run (SKILL.md, Verifikasi) tak ditulis di sini: ia milik validate penutup.
2. `uv run scripts/ps-snapshot.py start <module-path> --function "<nama fungsi>"`. Exit 1 membawa `status`:
   - `exists` — snapshot sebelumnya belum dilipat: kerjakan **Saat vonis datang** dulu.
   - `dirty` — ada yang belum ikut commit titik-cek: commit, ulangi.
   - `shared_reports_dir`, `install_not_in_snapshot` — project ini tak bisa memakai mode ini; sebut `why`-nya ke Budi dan jalankan Verifikasi biasa (headless: `butuh intervensi`, alasan `latar: <status>`).
3. Jalankan `uv run <skills-dir>/psm-validate/scripts/ps-validate-docker.py <module_path dari keluaran start>` sebagai perintah latar harness-mu, supaya sesi ini dibangunkan sekali saat ia keluar. Harness tanpa perintah latar: berikan perintah itu ke Budi untuk terminal lain. Headless: jangan jalankan sendiri — perintah latar mati bersama panggilan ini; kembalikan perintahnya ke pemanggil di baris `penggerak: <perintah>`. Jangan memantau log-nya dan jangan polling — tiap bangun memakan token, dan itu yang mode ini hindari.

Baris memlog berawalan `latar:` di file ini adalah token: ditulis persis begitu, bukan diterjemahkan ke bahasa dokumen.

## Selagi validate jalan

Fungsi berikutnya melewati alur psm-develop yang sama di folder kerja (Pahami → Rancang → gerbang persetujuan → Terapkan), dengan tambahan ini:

- **Folder snapshot tak disentuh**: tak disunting, tak dipakai menjalankan apa pun selain driver di atas.
- **Paling banyak dua fungsi belum tervalidasi**: satu di snapshot, satu sedang dikerjakan. Fungsi ketiga menunggu sampai vonis snapshot dilipat — tiap lapis kerja di atas dasar yang belum terbukti memperbesar apa yang ikut gugur bila dasarnya salah desain.
- **Tulis ketergantungannya.** Rencana fungsi yang dirancang selagi fungsi lain belum tervalidasi memuat satu baris `Bergantung pada yang belum tervalidasi: <helper, id template, unit terjemahan, spec yang dipakai ulang dari fungsi sebelumnya>` (atau `tak ada`). Baris itulah yang dibaca saat melipat temuan.
- **Satu validasi Docker sekali waktu**: tak ada snapshot kedua. Probe fakta fungsi baru boleh jalan; ia pendek.
- Fungsi baru selesai diterapkan sebelum vonis datang → berhenti di titik aman "semua item `diterapkan`" dan tunggu; Verifikasi folder kerja baru dimulai sesudah snapshot dilipat.

## Saat vonis datang

Driver keluar, atau sesi dibuka dan `ps-parallel.py check` memuat `snapshots`: `uv run scripts/ps-snapshot.py status <module-path>`, lalu baca `run` apa adanya.

- `run.status` `done` → `run.summary` memuat temuan pemblokir, keadaan per versi dan sel yang tak terbukti; `verdict.path` vonis lengkapnya. Sel di `e2e_unproven_cells` atau versi ber-`not_conclusive` belum terbukti, juga bila `pass` true: catat, validate penutup yang membuktikannya.
- `run` null, `error`, `stopped`, atau `running` dengan `alive` false → validasinya tak selesai (`run.error` menyebut sebabnya; Docker mati selalu berakhir di sini, tanpa vonis). Jalankan ulang driver sekali atas snapshot yang sama; gagal lagi → `drop`, lalu Verifikasi biasa atas folder kerja. Headless: kembalikan perintahnya lagi di baris `penggerak:` dan teruskan menurut **Selagi validate jalan**; panggilan sesudah itu yang masih menemukan keadaan ini → `drop`, Verifikasi biasa.
- `running` dengan `alive` true → belum ada vonis: kembali ke **Selagi validate jalan**.

Vonis snapshot adalah daftar kegagalan untuk isi snapshot itu (kontrak pemanggil psm-validate #8): ia tak pernah ditulis sebagai status module, juga bila `pass`-nya true — paling jauh "lapis Docker lolos di snapshot `<commit7>`".

Tiap temuan pemblokir diklasifikasikan lewat `<skills-dir>/psm-validate/references/failure-routing.md`, sama seperti vonis biasa, dan kemunculannya di snapshot dihitung sebagai kemunculan pertama:

- `infra` → catat; validate penutup yang membuktikannya.
- `spec`, `kode` → perbaiki di folder kerja lewat jalur cepat, lalu periksa fungsi yang lebih baru untuk sebab yang sama, mulai dari baris ketergantungannya. Sebab yang butuh keadaan halaman dibuktikan dengan langkah fokus psm-validate atas folder kerja, bukan ditebak dari pesan gagalnya.
- `desain` → kereta berhenti: tak ada item fungsi yang lebih baru yang diterapkan lagi, dan Budi memutuskan — baris ketergantungan menunjukkan apa yang ikut dirancang ulang (headless: `butuh intervensi`, alasan `latar: desain pada <fungsi>`). `verify_attempts` berjalan seperti biasa.

Sesudah temuannya dilipat: `uv run scripts/ps-snapshot.py drop <module-path> --keep-verdict` (salinan vonisnya tinggal di folder laporan sebagai catatan), dan satu baris memlog `latar: vonis snapshot <commit7> — <n> pemblokir (<kelas>), dilipat`.

## Penutup

Status lolos module hanya datang dari langkah Verifikasi biasa — psm-validate penuh, Lapis 3 dan semua browser terkonfigurasi — atas folder kerja, dijalankan saat tak ada fungsi yang sedang dikerjakan dan tak ada snapshot tersisa. Sampai vonis itu `ready`, tiap ringkasan ke Budi menyebut fungsi mana yang ter-commit sebagai `wip(unverified)` dan belum divalidasi penuh; commit penutup ditawarkan sesudah `ready` seperti biasa.

Budi berhenti sebelum validate penutup → baris titik aman menyebut fungsi-fungsi itu dan perintah lanjutnya (`/psm-develop <module>`): resume menemukan semua item `diterapkan` tanpa vonis segar dan masuk ke Verifikasi.

Headless dengan `--verify-background` berakhir `butuh intervensi`, alasan `latar: menunggu vonis snapshot <commit7>`, begitu snapshot dibuat, disertai baris `penggerak: <perintah>` — fungsi itu diterapkan tetapi belum terbukti; pemanggil menjalankan perintah itu, dan memutuskan memanggil lagi untuk fungsi berikutnya atau untuk melipat vonisnya.
