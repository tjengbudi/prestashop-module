# Kerja paralel atas satu module

Berlaku saat satu module dikerjakan beberapa sesi psm-develop sekaligus: tiap sesi satu fungsi, di worktree git dan branch sendiri. Skripnya `scripts/ps-parallel.py` (`start`, `check`, `merge`; rinciannya di `--help`). Path `scripts/…` dan `references/…` di bawah resolve dari folder psm-develop.

**Kenapa worktree.** Semua yang ditulis psm untuk satu module tunggal dan tanpa kunci: source, `.psm-develop-plan.md`/`.json`, `.memlog.md`, konteks module, dan bukti validate. Dua sesi di satu checkout saling menimpa, dan validate yang jalan selagi sesi lain mengedit source menghasilkan bukti yang langsung basi. Jangan pernah menjalankan dua sesi penulis atas module yang sama di satu folder; sesi kedua dimulai lewat `start` di bawah.

## Membaca `check`

`uv run scripts/ps-parallel.py check <module-path>` dijalankan di On Activation dan sekali lagi sebelum gerbang persetujuan. Baca keluarannya apa adanya:

- `git: false` → bukan repo git: tak ada kerja paralel, lanjut alur biasa. Budi meminta paralel di sini → katakan kerja paralel butuh git; jangan mengakalinya dengan menyalin folder.
- `merging: true` → merge/rebase yang menyentuh module ini belum selesai — masih ada konflik, atau konfliknya sudah habis tetapi belum di-commit: ke **Menggabung**, sebelum cek resume apa pun (file rencana yang berisi penanda konflik akan terbaca rusak oleh `--pair-check`; jangan dikoreksi dengan tangan).
- `merged_unvalidated` tak kosong → ada branch paralel yang sudah masuk tetapi hasil gabungannya belum divonis: ke **Sesudah merge**.
- `own` ada → sesi ini sesi paralel; fungsinya `own.function`: **Di tiap sesi**.
- `own` null tetapi `active` tak kosong → ini checkout garis utama (atau branch lain) selagi worktree paralel module ini berjalan. (`sessions` memuat semua worktree buatan `start`, juga yang branch-nya sudah masuk dan tinggal dihapus; yang menentukan di sini `active`. `active` kosong → butir ini tak berlaku.) Jangan mengerjakan fungsi module ini di sini: sebut ke Budi sesi mana memegang apa (`others[].function`) dan tawarkan `start` untuk fungsi barunya. Budi tetap memilih mengerjakan di sini → keputusannya; aturan **Di tiap sesi** berlaku juga (headless: `butuh intervensi`, alasan `paralel: worktree lain sedang berjalan`).
- `others[].merged: true` → branch worktree itu sudah masuk ke sini (atau sedang digabungkan) dan worktree-nya tak punya kerja baru: isinya bukan lagi kerja sesi lain, jadi tak dihitung tumpang-tindih. Worktree itu tinggal dihapus Budi.
- `in_flight` (di sini dan di `others[]`) = fungsi yang sedang dikerjakan di worktree itu: fungsi miliknya, ditambah item rencana yang baru atau berubah sejak bercabang — tetap terdaftar sesudah `diterapkan`, sampai branch-nya masuk. `others[].planned` = fungsi milik worktree itu sudah punya item rencana; `plan_found` = file rencananya ada.
- `plan_unreadable` (di sini atau di `others[]`) → rencana worktree itu rusak atau sedang di tengah merge: sebut worktree-nya ke Budi; cek tumpang-tindih terhadapnya tak berlaku.
- `unplanned` tak kosong → worktree itu memegang fungsi yang rencananya belum ditulis: tumpang-tindih terhadapnya belum bisa dinilai. Sebut ke Budi di gerbang bahwa ceknya belum lengkap; cek ulang sebelum commit branch (lihat **Di tiap sesi**) yang menutupnya.
- `version_check.ok` false → `$this->version` di bawah skrip upgrade tertinggi (skrip itu tak akan pernah dijalankan): betulkan versinya sebelum hal lain; `problems` menyebut nilainya. `warnings` (mis. `config.xml` beda) cukup disebut.
- Exit 2 → input salah (path module); baca stderr dan betulkan. Bukan alasan melewati cek.

## Memulai sesi paralel

Budi meminta satu fungsi dikerjakan paralel (atau meminta worktree untuk module ini):

1. Dari checkout garis utama: `uv run scripts/ps-parallel.py start <module-path> --name <slug-fungsi> --function "<nama fungsi>"`. `--function` = nama fungsi persis seperti di rencana bila sudah direncanakan (mis. oleh psm-plan), selain itu nama yang akan dipakai sebagai `function` item rencananya. Skrip membuat worktree di sebelah checkout utama dan branch `psm/<module>/<slug>`, mencatat fungsi miliknya, lalu menyalin setelan pribadi yang tak ikut git. Berhenti dengan exit 1 dan `status`:
   - `dirty` — module atau konteks module punya perubahan belum di-commit yang tak akan ikut ke worktree baru, termasuk rencana yang baru disetujui lewat psm-plan dan baris persetujuannya di memlog. Minta Budi meng-commit dulu; `--allow-dirty` hanya atas jawabannya.
   - `limit` — sudah tiga worktree paralel untuk module ini: lebih dari itu, urutan merge dan review Budi tak lagi mengejar. Sebut `active` ke Budi; `--over-limit` hanya atas jawabannya. Worktree yang branch-nya sudah masuk tak dihitung.
   - `on_parallel_branch` — dijalankan dari branch paralel: worktree baru akan mewarisi kerja setengah jadi. Jalankan dari checkout garis utama, atau beri `--base <garis utama>`.
2. Sampaikan ke Budi dari keluarannya: folder `worktree`; `open_items_at_base` (item rencana lain yang masih terbuka — milik sesi lain, bukan sesi baru); `ignored_not_copied` (isi ter-gitignore seperti `vendor/` yang harus dipasang ulang di worktree sebelum validate).
3. Minta Budi membuka sesi baru di folder itu dan memanggil psm-develop atas `module_path` untuk fungsi tersebut. Sesi ini berhenti di sini untuk fungsi itu: tak pindah folder dan tak mengerjakannya.

Worktree dan branch hanya dibuat atas permintaan Budi. Headless: `start` hanya bila pemanggil memintanya; status berhenti → `butuh intervensi` (alasan `paralel: <status>`).

## Di tiap sesi

Alur psm-develop tetap, dengan tambahan ini:

- **Satu fungsi.** Sesi ini memegang `own.function` saja, dan item rencananya memakai nama itu sebagai `function` (ejaan sama) supaya sesi lain melihatnya. File yang *dibuat* fungsi ini (skrip upgrade, class, template, spec) ditulis di `create_files` item itu — tanpa itu dua sesi yang membuat file bernama sama tak saling terlihat. Item lain yang masih terbuka di rencana adalah milik sesi lain: jangan diterapkan, direvisi, diubah statusnya, atau ditutup. Gerbang persetujuan dan Terapkan hanya atas item milik sesi ini; gerbang satu baris menyebut nama fungsinya.
- **Yang milik bersama.** Pembuka rencana bukan milik satu sesi: baris `Multistore:` boleh ditambahkan bila hilang (nilai efektif), tetapi nilainya tak diubah di sesi paralel tanpa keputusan Budi; `verify_attempts` (baris `verify_attempts: N` di `.psm-develop-plan.md`; salinan di `.json`, bila ada, disamakan) menghitung loop rancang-ulang fungsi sesi ini saja. Sesi paralel tak mengarsip, jadi nilai warisan siklus lama masih tertulis: set ke 0 saat rencana fungsi ini disetujui di gerbang, lalu naik hanya oleh verifikasi fungsi ini (saat merge yang terbesar yang dipakai). `.memlog.md` yang belum ada dibuat dulu (`memlog.py init --path <module-path>/.memlog.md`); dua sesi yang sama-sama membuatnya digabung saat merge.
- **Tak mengarsip.** Lewati langkah arsip siklus tertutup (`ps-plan-archive.py`) di worktree paralel; `open_items` dari item sesi lain bukan drift yang perlu dibetulkan. Arsip dijalankan di garis utama sesudah semua branch masuk.
- **Cek tumpang-tindih sebelum gerbang**, sesudah `.psm-develop-plan.json` ditulis: jalankan `check` lagi. `overlap: true` (exit 1) → fungsi ini dan fungsi di worktree lain menyentuh file, tabel, class, atau hook yang sama, atau bernama sama: tampilkan `overlaps` yang bukan `routine` bersama rencana dan biarkan Budi memutuskan lanjut, mengubah rencana, atau menunggu branch itu masuk dulu. Ini peringatan, bukan penolakan. `routine_overlap` (file utama module, `config.xml`, file terjemahan, skrip upgrade) hal biasa: cukup satu kalimat di gerbang, isinya diselesaikan saat merge. Keputusan Budi atas tumpang-tindih dicatat supaya yang menggabung melihatnya: `uv run "{project-root}/_bmad/psm/scripts/memlog.py" append --path <module-path>/.memlog.md --type decision --text "paralel: tumpang-tindih dengan <branch> pada <kunci> — <keputusan>"` (awalan `paralel: tumpang-tindih dengan` ditulis persis; hanya `<keputusan>` yang mengikuti bahasa dokumen). Headless: `overlap: true` → `butuh intervensi` (alasan `paralel: tumpang-tindih dengan <branch>`).
- **Cek ulang sebelum commit branch.** Cek di gerbang hanya melihat rencana yang sudah ditulis saat itu: sesi yang merencanakan lebih dulu tak melihat sesi yang menyusul. Sesudah Terapkan dan sebelum commit terakhir branch, jalankan `check` sekali lagi; `overlaps` bukan `routine` yang belum pernah ditampilkan ke Budi → tampilkan sekarang dan catat keputusannya seperti di atas (headless: `butuh intervensi`).
- **Nomor versi dan skrip upgrade** ditulis seperti biasa (versi berikutnya dari isi branch ini). Dua branch yang memakai nomor sama diselesaikan saat merge, bukan dengan menebak nomor branch lain.
- **Vonis branch.** Validate di branch berjalan penuh seperti biasa, dalam mode yang sama dengan sesi ini (interaktif atau headless). Vonis `ready` berlaku untuk isi branch itu saja: tulis sebagai "lolos di branch `<branch>`", bukan status lolos module. Vonis lain, atau tak ada vonis (lapis tak bisa jalan): branch tetap boleh di-commit atas persetujuan Budi supaya kerjanya tak hilang, dengan keadaan itu tertulis di seksi fungsi rencana dan di memlog — yang menggabung membacanya di sana.
- **Semua catatan ikut commit branch.** Yang tak ter-commit di worktree tak ikut merge: catatan penutup (konteks module, memlog) ditulis sebelum commit terakhir branch, bukan sesudahnya. Commit tetap atas tawaran ke Budi (headless: jangan commit; sebut di ringkasan bahwa branch belum siap digabung).

## Menggabung

Budi yang memulai penggabungan; skill ini tak memulai dan tak membatalkannya. Yang didukung: `git merge`, satu branch per kali — gabungkan satu branch ke garis utama (atau tarik garis utama ke branch itu), bereskan, validate, baru branch berikutnya. `git rebase` hanya untuk branch satu commit: pada branch ber-commit lebih, sesudah penomoran ulang commit berikutnya menempel ke skrip upgrade milik fungsi lain, jadi `merge` menolaknya (`status: rebase_multi_commit`) — sampaikan ke Budi untuk `git rebase --abort` lalu memakai `git merge`.

Git berhenti dengan konflik →

1. Di checkout tempat git berhenti: `uv run scripts/ps-parallel.py merge <module-path>`. Skrip menyelesaikan dan men-`git add` yang jawabannya pasti: kedua file rencana, arsip rencana, `.psm-plan-facts.json`, `.memlog.md`, konteks module, bentrok nomor skrip `upgrade/` (skrip sisi yang masuk belakangan dinomori ulang berurutan di atas versi sisi lain, termasuk nama fungsi, `$this->version`, `config.xml`, item dan seksi rencana fungsi sisi itu, serta klaim skrip barunya di konteks module), dan file utama atau `config.xml` yang bentrok hanya di versi. Jangan menyelesaikan file-file itu dengan tangan lebih dulu. `nothing_to_resolve` dengan `operation: null` = bukan folder tempat git berhenti; dengan `operation` terisi = konflik sudah habis dan merge tinggal menunggu **Sesudah merge** (langkah 3).
2. Baca keluarannya apa adanya:
   - `sides` — siapa "ours" dan siapa "theirs" (pada rebase, "ours" adalah garis tujuan, bukan branch).
   - `unresolved` — tak punya satu jawaban pasti:
     - *Seksi rencana yang diubah kedua sisi.* `.md` diberi penanda konflik hanya di seksi itu; `.json` memuat versi "ours". Putuskan isinya bersama Budi, tulis seksinya di `.md`, samakan itemnya di `.json`, lalu `git add` keduanya.
     - *Multistore.* Pembuka rencana yang berbeda di baris `Multistore:` dan dua nilai multistore berlawanan di konteks module adalah satu keputusan: tanyakan ke Budi nilai mana yang berlaku, tulis lewat `ps-module-context.py multistore-set`, samakan baris `Multistore:` rencana, `git add`. Fungsi sisi yang kalah dirancang di bawah nilai lain: itu perubahan nilai atas item `diterapkan` — perlakukan menurut `references/multistore.md` (*Item `diterapkan`*, *Konflik data existing*) sebelum hasil gabungan disebut lolos.
     - *Versi yang tak bisa ditulis skrip* (`$this->version` bukan nilai literal): set ke `version` dari keluaran.
   - `awaiting_add` — file yang sudah kamu sunting sejak skrip atau git menulisnya; skrip tak menimpanya. `git add` bila isinya sudah benar.
   - `remaining` — konflik kode. Selesaikan seperti konflik biasa; yang mengubah perilaku fungsi diputuskan Budi. File utama atau `config.xml` yang masih konflik: versinya = `version`. File terjemahan: kedua sisi biasanya menambah unit di ujung dengan `id` yang sama — pertahankan unit keduanya dan lanjutkan nomor `id` sisi "theirs".
   - `version_check` — diperiksa di tiap jalan, juga sesudah konflik habis: `problems` (versi module di bawah skrip upgrade tertinggi, biasanya tertinggal saat file utama diselesaikan dengan tangan) membuat status tetap `partial` sampai versinya dibetulkan.
   - `renumbered` dan `notes` — nomor versi baru; "ikut dinomori ulang" = rencana dan konteks yang sudah disesuaikan skrip; "masih menyebut nomor lama" = file sisi yang dinomori ulang (biasanya spec) yang masih memuat nomor lama: baca tiap sebutannya dan sesuaikan yang memang menunjuk versi fungsi itu. Catatan "hanya satu sisi mencatat keputusan multistore" → fungsi sisi lain ditinjau lewat `references/multistore.md`, sama seperti di atas.
   - `merge` aman dijalankan ulang kapan saja.
3. `status: resolved` (atau `nothing_to_resolve` dengan `operation` terisi) → **jangan commit dulu.** Jalankan **Sesudah merge** atas pohon kerja hasil gabungan, baru `git commit` merge-nya atas persetujuan Budi: vonis segar sebelum commit tetap berlaku.

Headless: `rebase_multi_commit`, `unresolved`, `awaiting_add`, atau `remaining` → `butuh intervensi` (alasan `paralel: <status atau path>`); tak pernah meng-commit merge.

## Sesudah merge

Hasil gabungan adalah isi baru yang belum pernah divonis. Dijalankan dari langkah 3 **Menggabung**, atau saat `check` melaporkan `merged_unvalidated` (merge yang bersih langsung di-commit git, jadi baru terlihat di sesi berikutnya). Run ini tak merancang dan tak menerapkan apa pun: batch resume On Activation sudah mencakup langkah 1–3 di bawah (jangan diulang), dan bacaan untuk merancang tak diperlukan. Sebelum menyebut module lolos:

1. `uv run scripts/ps-module-inventory.py <module-path> --pair-check` — pasangan rencana harus cocok; `version_check.ok` dari `check` harus true.
2. Rekonsiliasi konteks module dengan inventaris (alur resume psm-develop: `ps-module-inventory.py` lalu `ps-module-context.py reconcile`). Skrip upgrade bernomor baru sudah di-`claim` oleh `merge` (catatan "ikut dinomori ulang"); bila belum, `claim` sekarang. Nama lama di-`drop` hanya bila tak ada lagi file bernama itu — biasanya masih ada, milik fungsi sisi lain.
3. Nilai multistore efektif (`ps-module-context.py multistore`) dibandingkan dengan baris `Multistore:` rencana dan dengan nilai tempat tiap fungsi yang baru masuk dirancang. Beda → `references/multistore.md`.
4. psm-validate atas hasil gabungan, lewat kontrak pemanggil yang sama (`<skills-dir>/psm-validate/references/caller-contract.md`). Bukti validate tak ikut pindah antar worktree; lapis mana yang diulang diputuskan psm-validate.
5. Vonis `ready` → untuk tiap branch yang baru masuk: `uv run "{project-root}/_bmad/psm/scripts/memlog.py" append --path <module-path>/.memlog.md --type event --text "pasca-merge <branch>: ready"`. Baris itulah yang menutup `merged_unvalidated`; jangan ditulis sebelum vonisnya keluar, dan jangan ditulis untuk vonis selain `ready`.
6. Vonis lain → rute kegagalan biasa di atas hasil gabungan (warning tetap dicatat ke seksi `Warning validate` rencana; error yang sudah ada sebelum branch-branch itu = pra-eksisting, keputusan cakupan Budi). Merge yang belum di-commit tetap belum di-commit; jangan menyebut module lolos.
7. Penutup, apa pun vonisnya: satu catatan konteks module oleh psm-develop (`ps-module-context.py note --type decision`) yang menyebut branch yang masuk, versi module, cakupan validate (versi, browser, mode) dan vonisnya — di sinilah status lolos module tertulis; seksi fungsi di rencana tak disunting. Lalu tawarkan Budi satu commit: merge yang belum di-commit (hanya bila vonisnya `ready`) bersama catatan run ini, atau — bila merge sudah di-commit git — catatan run ini saja (memlog, rencana, konteks module). Bukti validate tak ikut commit. Headless: jangan commit; sebut di ringkasan.

Hanya vonis sesudah merge yang boleh ditulis sebagai status lolos module. Worktree dan branch yang sudah masuk dihapus Budi (`git worktree remove <folder>`, `git branch -d <branch>`), bukan oleh skill.
