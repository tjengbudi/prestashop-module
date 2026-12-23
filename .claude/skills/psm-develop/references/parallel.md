# Kerja paralel atas satu module

Berlaku saat satu module dikerjakan beberapa sesi psm-develop sekaligus: tiap sesi satu fungsi, di worktree git dan branch sendiri. Skripnya `scripts/ps-parallel.py` (`start`, `check`, `merge`; rinciannya di `--help`). Path `scripts/…` dan `references/…` di bawah resolve dari folder psm-develop.

**Kenapa worktree.** Semua yang ditulis psm untuk satu module tunggal dan tanpa kunci: source, `.psm-develop-plan.md`/`.json`, `.memlog.md`, konteks module, dan bukti validate. Dua sesi di satu checkout saling menimpa, dan validate yang jalan selagi sesi lain mengedit source menghasilkan bukti yang langsung basi. Jangan pernah menjalankan dua sesi penulis atas module yang sama di satu folder; sesi kedua dimulai lewat `start` di bawah.

## Memulai sesi paralel

Budi meminta satu fungsi dikerjakan paralel (atau meminta worktree untuk module ini):

1. `uv run scripts/ps-parallel.py start <module-path> --name <slug-fungsi>`. Skrip membuat worktree di sebelah repo dan branch `psm/<module>/<slug>`, lalu menyalin setelan pribadi yang tak ikut git. Status `dirty` (exit 1) → module punya perubahan belum di-commit yang tak akan ikut ke worktree baru: sebut ke Budi; `--allow-dirty` hanya atas jawabannya.
2. Sampaikan ke Budi folder `worktree` keluarannya dan minta ia membuka sesi baru di folder itu, lalu memanggil psm-develop atas module di sana (`module_path`). Sesi ini tak pindah folder dan tak mengerjakan fungsi itu.

Paling banyak tiga sesi atas satu module: lebih dari itu, urutan merge dan review Budi tak lagi mengejar. Worktree dan branch hanya dibuat atas permintaan Budi.

## Di tiap sesi

Alur psm-develop tak berubah. Dua tambahan:

- **Cek tumpang-tindih sebelum gerbang persetujuan**, sesudah `.psm-develop-plan.json` ditulis: `uv run scripts/ps-parallel.py check <module-path>`. `others` kosong → module ini tak dikerjakan di worktree lain, lanjut diam. `overlap: true` (exit 1) → fungsi ini dan fungsi di worktree lain menyentuh file, tabel, class, atau hook yang sama (`overlaps`): tampilkan daftarnya bersama rencana dan biarkan Budi memutuskan lanjut, mengubah rencana, atau menunggu branch itu masuk dulu. Ini peringatan, bukan penolakan; headless: catat `assumption` ke memlog dan lanjut.
- **Nomor versi dan skrip upgrade** ditulis seperti biasa (versi berikutnya dari isi branch ini). Dua branch yang memakai nomor sama diselesaikan saat merge, bukan dengan menebak nomor branch lain.

Validate di branch berjalan penuh seperti biasa. Vonis `ready` branch berlaku untuk isi branch itu saja.

## Menggabung

Budi yang memulai `git merge` atau `git rebase`; skill ini tak memulainya sendiri. Urutannya satu per satu: gabungkan satu branch ke garis utama (atau rebase branch itu ke atasnya), bereskan, validate, baru branch berikutnya.

Git berhenti dengan konflik →

1. `uv run scripts/ps-parallel.py merge <module-path>`. Skrip menyelesaikan dan men-`git add` yang jawabannya pasti: kedua file rencana, `.memlog.md`, konteks module, bentrok nomor skrip `upgrade/` (sisi yang bukan garis utama dinomori ke versi patch berikutnya, termasuk nama fungsi, `$this->version` dan `config.xml`), dan file utama yang bentrok hanya di baris versi. Jangan menyelesaikan file-file itu dengan tangan lebih dulu.
2. Baca keluarannya apa adanya:
   - `unresolved` — bagian yang tak punya satu jawaban benar. Seksi rencana yang diubah kedua sisi: file `.md` diberi penanda konflik hanya di seksi itu; putuskan isinya bersama Budi. Dua nilai multistore berlawanan: tanyakan ke Budi nilai mana yang berlaku, tulis lewat `ps-module-context.py multistore-set` (`references/multistore.md`), lalu `git add` filenya.
   - `remaining` — konflik kode. Selesaikan seperti konflik biasa; yang mengubah perilaku fungsi diputuskan Budi.
   - `renumbered` dan `notes` — nomor versi baru dan apa yang masih menyebut nomor lama (rencana, spec, konteks) milik sisi yang dinomori ulang: sesuaikan sebelum melanjutkan.
3. Semua selesai → lanjutkan merge atau rebase-nya (`git commit` / `git rebase --continue`) atas persetujuan Budi.

## Sesudah merge

Hasil gabungan adalah isi baru yang belum pernah divonis. Sebelum menyebut module lolos:

1. `uv run scripts/ps-module-inventory.py <module-path> --pair-check` — pasangan rencana harus cocok.
2. Rekonsiliasi konteks module dengan inventaris (alur resume psm-develop: `ps-module-inventory.py` lalu `ps-module-context.py reconcile`); fakta yang menunjuk nama skrip upgrade lama diperbarui lewat `claim`/`drop`.
3. psm-validate atas hasil gabungan, lewat kontrak pemanggil yang sama (`<skills-dir>/psm-validate/references/caller-contract.md`). Bukti branch tak ikut pindah antar worktree, jadi ini run penuh.

Hanya vonis sesudah merge yang boleh ditulis sebagai status lolos module. Worktree yang branch-nya sudah masuk dihapus Budi (`git worktree remove <folder>`), bukan oleh skill.
