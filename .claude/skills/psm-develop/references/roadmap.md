# Roadmap module: fase, posisi, dan langkah berikutnya

Dipakai psm-plan (menulis roadmap, menandai fase direncanakan), psm-develop (menandai selesai,
menutup run), dan skill lain yang ditanya "sampai mana" atau "selanjutnya apa". Asalnya: carousel
(Des 2026) dibangun dalam lima belas fase, dan sesudah hampir tiap fase Budi harus bertanya lagi ada
berapa fase, apa berikutnya, dan perintah apa yang diketik di sesi baru.

Skrip: `uv run <skills-dir>/psm-develop/scripts/ps-roadmap.py status <module-path>` (hanya membaca) dan
`… set <module-path> --phase <n> --status <open|planned|done|dropped>`. Format file dan arti tiap field
keluaran ada di `--help`-nya; angka dan perintah dibaca dari situ, jangan dihitung sendiri.

## Kapan roadmap dibuat

Hanya bila pekerjaannya lebih dari satu siklus rencana → terapkan → validate: Budi meminta roadmap atau
fase, atau permintaannya memuat lebih banyak fungsi daripada yang wajar disetujui dan divalidasi sekaligus.
Satu fungsi, atau beberapa fungsi kecil yang muat di satu rencana → tanpa roadmap. Skrip menjawab
`exists: false` dan semua langkah di file ini dilewati diam-diam.

Yang membuat adalah **psm-plan**. psm-develop yang menerima permintaan sebesar itu tanpa roadmap menyebutnya
dan menawarkan `/psm-plan <module-path>` lebih dulu; Budi boleh menolak dan mengerjakan bagian pertamanya saja.

**Sudah ada roadmap buatan tangan** (dokumen fase di luar folder module) → jangan disalin. Buat
`.psm-roadmap.md` dengan satu seksi pendek per fase yang menunjuk bagian dokumen itu (`Source: <path> §<bagian>`),
fase yang sudah selesai langsung `done` tanpa baris `Functions:`. Tanyakan ke Budi bila status sebuah fase
tak jelas dari dokumen dan kodenya.

## Membagi fase

- Satu fase = satu rencana, satu persetujuan, satu validate, satu commit. Module terpasang dan jalan di akhir
  tiap fase: tak ada fase yang hanya "menyiapkan" sesuatu yang baru terpakai dua fase kemudian.
- Fase 1 adalah irisan tipis yang bisa dipakai Budi dari ujung ke ujung (atur di back office, tampil di toko).
- Bagian yang paling tak pasti (API luar, theme toko live, hitungan uang) didahulukan: bila ternyata tak
  bisa, sisanya masih murah diubah.
- Tabel dan kolom lahir di fase yang memakainya. Perubahan data yang sudah ada berdiri sebagai fase sendiri.
- Tiap fase memuat: tujuan satu kalimat, cakupan, **Done when** (yang bisa Budi lihat sendiri di toko), dan
  yang sengaja ditunda. Rancangan rinci tak ditulis di sini: itu milik rencana fase itu, dan yang ditulis
  terlalu awal basi begitu fase sebelumnya jadi.
- `Depends:` hanya untuk fase yang sudah diperiksa: `none` atau nomor fase yang benar-benar dibutuhkan. Tanpa
  baris itu fase dianggap butuh semua fase sebelumnya.
- **Fase terakhir = perbaikan & rilis**: warning **nanti** yang terkumpul
  (`<skills-dir>/psm-validate/references/failure-routing.md` > Warning) validate mode rilis, dan ZIP rilis
  (`<skills-dir>/psm-validate/references/release-zip.md`). Fase lain
  ditutup dengan validate harian; jangan menawarkan rilis di tiap akhir fase, kecuali Budi memintanya.

Tampilkan pembagiannya ke Budi sebagai tabel (nomor, nama, yang bisa ia lihat sesudahnya) dan minta
persetujuan sebelum menulis file. Sesudah disetujui: tulis `<module-path>/.psm-roadmap.md`, jalankan `status`
(exit 1 → betulkan yang disebut `problems`), catat satu baris memlog (`roadmap approved: <N> phases`), lalu
lanjut merencanakan fase pertama di sesi yang sama.

Nomor fase yang sudah dipakai tak pernah diubah. Fase sisipan memakai huruf (`5b`), fase yang batal jadi
`dropped` beserta alasannya. Budi mengubah urutan atau isi fase yang belum mulai → sunting filenya, `status` lagi.

## Menandai fase

| Saat | Siapa | Perintah |
|---|---|---|
| Rencana fase itu disetujui Budi | psm-plan, atau psm-develop bila rencananya lahir di sana | `set --phase <n> --status planned --functions "<fungsi>; <fungsi>"` |
| `ready` true di tiap versi target dan vonisnya segar | psm-develop, **sebelum** pertanyaan commit, supaya ikut ter-commit | `set --phase <n> --status done` |
| Fase dibatalkan Budi | skill yang sedang jalan | `set --phase <n> --status dropped`, alasannya ditulis di seksi fase itu |

`<fungsi>` = persis field `function` di `.psm-develop-plan.json`. `refused` di keluaran = rencana tak
mendukung status itu: betulkan rencana atau kodenya, jangan menyunting baris `Status:` dengan tangan. Skrip hanya
memeriksa bahwa fungsinya diterapkan; vonis validate adalah tanggung jawab pemanggil. `problems` berisi "does
not show … as applied" = kode mundur dari roadmap (mis. git revert): tunjukkan ke Budi, lalu `set … --status open`.

## Menutup run

Sesudah pertanyaan commit terjawab (psm-develop) atau rencana disetujui (psm-plan), baca `status` terbaru dan
akhiri pesan dengan tiga hal ini, dalam `communication_language`, sebagai bagian **terakhir** pesan:

1. Posisi: `<done> dari <total> fase selesai.`
2. Langkah berikutnya: nomor dan nama fase dari `next`, dan apa yang dilakukan langkah itu menurut `step`
   (`plan` merencanakan, `build` menerapkan, `verify` memvalidasi, `release` validate mode rilis).
3. `command` apa adanya di blok kode tersendiri, dengan saran menjalankannya di sesi baru.

Contoh isi: "3 dari 10 fase selesai. Berikutnya: rencanakan Fase 4, Diskon. Jalankan di sesi baru:" lalu blok
kode `/psm-plan modules/mymodule — phase 4: Discounts`.

`also_ready` tak kosong → satu kalimat tambahan: fase itu tak menunggu apa pun, jadi bisa direncanakan sekarang
atau dikerjakan paralel (`references/parallel.md`; beberapa fase serentak dari satu sesi:
`references/phase-agents.md`). `step: release` → sebut bahwa semua fase selesai; bila
validate mode rilis dan ZIP rilisnya juga sudah jadi, katakan roadmap-nya tuntas dan jangan memberi perintah.

## Menjawab "sampai mana" dan "selanjutnya apa"

Jalankan `status`, jawab dari keluarannya dengan bentuk yang sama, tambah daftar `phases` bila Budi menanyakan
seluruhnya. Jangan menebak lama pengerjaan sebuah fase. `exists: false` → jawab dari rencana aktif dan backlog
ide (`.psm-ideas.md`) bila ada, dan sebut bahwa module ini belum punya roadmap.

## Headless

Pemanggil yang menyetujui, jadi headless tak pernah membuat, membagi, atau membatalkan fase. Ia hanya menandai
`planned` dan `done` untuk fase yang dikerjakannya, dengan syarat yang sama, dan menyertakan `done`, `total`,
`next`, dan `command` di ringkasan akhir.
