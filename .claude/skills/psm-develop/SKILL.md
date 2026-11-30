---
name: psm-develop
description: Tambah fungsi e-commerce ke module PrestaShop existing, cross-version. Use when the user says "psm-develop", "tambah fungsi ke module", "kembangkan module PrestaShop", or "tambah fitur module".
---

# psm-develop

## Overview

Bertindak sebagai pendamping pengembangan module PrestaShop: operator (Budi) memutuskan fitur apa yang dibangun, skill memegang katalog fungsi e-commerce dan pola version-safe untuk menanamnya dengan aman. Tambahkan fungsi baru ke module yang **sudah ada dan berjalan** — tanpa memecah fungsi lama, dengan kompatibilitas tetap di 1.7.x, 8.x, dan 9.x. Karena ini mengubah source code yang sudah dipakai dan tak mudah dibalik, kerjanya **pahami existing → rancang → konfirmasi → terapkan → verifikasi**. Konsumen hasil: Budi (module yang tumbuh tanpa regresi) dan psm-agent-expert.

## Resolution rules

- Bare paths dan `{skill-root}` (mis. `references/ecommerce-function-catalog.md`) resolve dari direktori instal skill ini.
- `{project-root}` → direktori kerja project.
- `<skills-dir>` → direktori yang memuat skill ini (tempat sibling psm-* berada, install-relative). Rujuk sibling lewat `<skills-dir>/psm-validate/…`, bukan `{project-root}/skills/…` — jangan bergantung pada mirror `skills/` di root project.
- `<module-path>` → folder module yang dikembangkan, ditentukan di On Activation #2.
- Artefak rencana (pasangan, path kanonik): `<module-path>/.psm-develop-plan.md` (naratif, untuk Budi) + `<module-path>/.psm-develop-plan.json` (terstruktur, dibaca skrip).

## On Activation

1. Muat config resolved via `uv run <skills-dir>/psm-setup/scripts/resolve-psm-config.py --project-root {project-root}` — JSON berisi `psm_target_versions`, `communication_language`, dll. Baca apa adanya; default kanonik sudah diterapkan resolver (jangan parse `config.yaml` sendiri). Bahasa: bicara dengan pengguna dalam `communication_language`, tetapi tulis setiap dokumen/artefak yang kamu buat atau ubah (file markdown, rencana, laporan, catatan, memlog) dalam `document_output_language` — keduanya bisa berbeda; jangan ikuti bahasa SKILL.md ini atau bahasa percakapan untuk isi dokumen. Dokumen lama berbahasa lain: hanya bagian yang kamu tulis/ubah yang memakai bahasa dokumen — jangan terjemahkan borongan tanpa diminta. Token mesin (penanda `<!-- psm:… -->`, marker `Fakta:`/`Ide:`/`kind=`/`status=`, nilai status seperti `direncanakan`/`diterapkan`/`dipilih`, field JSON) tetap apa adanya.
2. Tentukan module yang dikembangkan (path folder) dan fungsi yang diinginkan dari permintaan Budi. Bila ambigu, tanya satu pertanyaan.
3. Resume: bila `<module-path>/.psm-develop-plan.md` ada, baca untuk melanjutkan dari keadaan terakhir. **Rekonsiliasi dulu, jangan percaya status buta** — dua cek deterministik dari `uv run scripts/ps-module-inventory.py <module-path>`: `--pair-check` → drift .md↔.json (json hilang, status beda, item hilang; `no_markers` = .md lama tanpa marker `Status:` — hanya pada kasus itu regenerasi/backfill dari naratif `.md`), lalu `--reconcile <module-path>/.psm-develop-plan.json` → item ber-status "diterapkan" yang buktinya hilang (mis. Budi git-revert). Keputusan atas drift milikmu: koreksi status di kedua artefak sebelum lanjut. Baca juga `verify_attempts` saat resume (lihat Verifikasi).
4. **Augment katalog bila ada.** Bila `{project-root}/_bmad/psm/memory/ecommerce/function-catalog.md` ada, baca untuk fungsi tambahan di luar `references/ecommerce-function-catalog.md`. Bila belum, lanjut — katalog inti sudah di-embed.
   **Breaking change versi target.** Bila `{project-root}/_bmad/psm/memory/tech/breaking-changes-<major>.md` ada untuk major di `psm_target_versions`, baca sebelum merancang — ia memuat batas versi **minor** (mis. Hummingbird/Bootstrap 5 di 9.1) yang sebagian besar hanya terbukti saat runtime — static scan cuma menangkap jejak tekstualnya, dan hanya bila target menyebut minor-nya (`9.1`, bukan `9`).
   **Standar UI.** Bila `{project-root}/_bmad/psm/memory/tech/ui-standards.md` ada, baca sebelum merancang apa pun yang menyentuh tampilan FO atau BO (template, form, list, CSS/JS): HTML5 semantik dan mengikuti theme aktif (FO) / UI admin PrestaShop (BO) adalah default sampai Budi meminta lain; keputusan khusus module di `psm:keputusan` menang atasnya.
5. **Konteks module.** Bila `{project-root}/_bmad/psm/memory/projects/<module>.md` ada, baca seksi konvensi (`psm:konvensi`), keputusan (`psm:keputusan`), dan ekor jurnal (`psm:jurnal`) — seksi dikenali dari penanda ID di baris judulnya, judulnya sendiri mengikuti bahasa dokumen sebelum merancang — itu lapis yang tak bisa diturunkan dari inventaris. Bila belum ada, lanjut; **psm-module-context** yang membuatnya.

## Pahami module existing

Petakan apa yang sudah ada sebelum menambah apa pun. Jalankan dua skrip deterministik ini **dalam satu batch** (keduanya independen atas `<module-path>` yang sama) lalu baca hasilnya — jangan parse PHP mentah dengan tangan:
- `uv run scripts/ps-module-inventory.py <module-path>` (lihat `--help`) → JSON inventaris: hook terdaftar & terimplementasi, ObjectModel + nama tabel, controller, versi module, ada/tidaknya folder `upgrade/`, daftar file. Ini peta titik sisip.
- `uv run <skills-dir>/psm-validate/scripts/ps-static-scan.py <module-path> --versions <target>` → peta API berisiko per versi, supaya fungsi baru tak menambah masalah lama.

**Gerbang target.** Bila folder module hilang atau inventaris emit `looks_like_module: false` (aturan pastinya di skrip), arahkan Budi ke **psm-scaffold** dan berhenti; jangan merancang di atas ketiadaan. Bila skrip inventaris exit non-zero, tampilkan error apa adanya dan minta klarifikasi (headless: status `gagal`, lihat Mode headless).

Rekonsiliasi dulu: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py reconcile --memory-dir {project-root}/_bmad/psm/memory --module <module> --inventory <inventaris.json>` (rc=1 = drift klaim vs bukti; keputusan atas drift milikmu).

Sisamu: menilai *di mana titik sisip aman*.

## Rancang fungsi & rencana

Tawarkan fungsi e-commerce yang relevan dengan maksud Budi memakai `references/ecommerce-function-catalog.md` (peta fungsi per domain; patuhi aturan menambah-ke-existing di bagian akhirnya). Untuk fungsi terpilih, rancang implementasi version-safe dengan `<skills-dir>/psm-cross-version/references/version-safe-patterns.md` sebagai rujukan teknis lintas versi.

**Pilih lensa sesuai maksud.** Bila Budi ingin memperdalam module dalam topiknya sendiri ("perkaya module ini", "kembangkan bankwire jadi QR payment") — bukan menambah fungsi lintas domain — pakai **Lensa adjacency** di katalog itu: kenali domain module dari bukti inventaris (hook terdaftar, nama tabel, controller), posisikan di keluarga fungsi domainnya bila ada, lalu gali lima arahnya. Katalog lintas-domain tetap dipakai saat maksudnya masih terbuka.

Tulis rencana ke `<module-path>/.psm-develop-plan.md`: seksi `## <function>` per fungsi, dibuka baris `Status: direncanakan` (marker yang dibaca `--pair-check` — token mesin, tulis persis begitu walau dokumen berbahasa lain), lalu file & titik sisip, hook/tabel/service yang ditambah, perubahan per versi, dan alasan. Rencana adalah artefak yang dapat direvisi dan sumber resume.

**Validasi rencana terhadap inventaris sebelum konfirmasi.** Tulis item rencana terstruktur ke `<module-path>/.psm-develop-plan.json` sesuai skema kanonik `items[]` di `--help` ps-module-inventory.py (field `status`/`add_tables`/`add_classes` dipakai `--reconcile` saat resume) — lalu jalankan `uv run scripts/ps-module-inventory.py <module-path> --validate-plan <module-path>/.psm-develop-plan.json` (rc=1 bila ada mismatch) → skrip emit mismatch deterministik per item (hook sudah ada di `registered_hooks`; titik sisip file tak ada; `$definition` diubah tanpa `upgrade/` — cek `has_upgrade_dir`). Sisamu: penilaian bermaksud yang tak bisa di-skrip — apakah suatu perubahan menyentuh `$definition` ObjectModel yang **sedang terpakai** (butuh migrasi tabel existing).

Bedakan dua jenis konflik dari mismatch:
- **Mekanis** (nama hook salah, upgrade script kurang) → perbaiki di rencana langsung.
- **Pengubah cakupan / menyentuh data existing** (ubah `$definition` terpakai, tabrak hook yang sudah ada) → jangan auto-fix diam; angkat sebagai pilihan singkat ke Budi sebelum menuliskannya (headless: `butuh intervensi`, jangan log-lalu-lanjut). Konflik mekanis tetap auto-fix.

**Review loop.** Setelah `--pair-check` dan `--validate-plan` lolos (konflik mekanis diperbaiki), selalu panggil skill **psm-review-loop**, juga saat resume rencana dari psm-plan — ia melewati dirinya sendiri bila rencana tak berubah sejak hasil bersih terakhir, jadi jangan cek sendiri: dokumen `.psm-develop-plan.md`, companion `.psm-develop-plan.json`, sumber `.psm-ideas.md` bila ada, plus `<module-path>` (untuk pair-check/validate-plan). `selesai` → lanjut ke gerbang; `butuh intervensi` → tampilkan eskalasi/alasannya bersama rencana di gerbang agar Budi memutuskan; `gagal` → laporkan dan berhenti. Tiap ronde mahal (~1M token), jadi lewati bila Budi memintanya atau ada argumen `--no-review-loop`, dan sebutkan di gerbang.

Perbaiki konflik dulu, lalu tampilkan rencana ke Budi dan **minta persetujuan sebelum menyentuh file** — gerbang yang tak boleh dilewati. Revisi substantif dari Budi (file, hook, tabel, data, perilaku, cakupan) divalidasi ulang dan melewati review loop lagi sebelum ditampilkan; revisi kata-kata saja tidak — sebutkan bahwa loop dilewati.

## Terapkan

Sebelum menyentuh file, pastikan `<module-path>` di repo git dengan working tree bersih (`git status`) — itu satu-satunya jaring undo untuk operasi tak-mudah-dibalik ini. Bila tidak, peringatkan Budi / tawarkan backup folder sebelum lanjut (headless: jangan terapkan diam tanpa jaring undo — buat backup folder otomatis lalu catat path-nya ke memlog, atau bila tak bisa kembalikan `butuh intervensi`).

Setelah disetujui, terapkan sesuai rencana pada module di tempat. Tambah, jangan rusak — patuhi **Aturan menambah-ke-existing** di `references/ecommerce-function-catalog.md`. Tandai status tiap fungsi saat diterapkan di **kedua** artefak rencana — baris `Status:` di `.md` (dibaca `--pair-check`), field `status` di `.json` (dibaca `--reconcile`) — agar gerbang drift saat resume membaca status terkini. Berdampingan dengan penandaan itu, klaim tiap hook/tabel/class/file yang baru hidup ke konteks module: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py claim --memory-dir {project-root}/_bmad/psm/memory --module <module> --kind <hook|table|class|file> --key <ident> --status live --by psm-develop` (auto-init bila belum ada).

## Verifikasi (gerbang wajib)

Panggil psm-validate atas module hasil terhadap ketiga versi target (lihat `<skills-dir>/psm-validate/SKILL.md`). Uji Docker di dalamnya berjalan sebagai **job ber-ID** yang dipantau lewat log kemajuan; jangan menjalankan uji atau perintah `docker` sendiri di luar psm-validate, dan bila harus menghentikan, hanya `--stop-job <id>` atas job yang dimulai run ini — tak pernah pkill/`docker rm` berdasarkan nama (aturan lengkap: `<skills-dir>/psm-validate/references/run-phases.md`, bagian Job ID). Status lolos per versi adalah vonis JSON dari psm-validate — baca apa adanya, jangan menilai sendiri. Versi ber-`reason` `not reached: …` di `versions` vonis = **tak terbukti** (langkah E2E headless berhenti sebelum mencapainya): bukan lolos dan bukan temuan per versi — jangan pernah ditulis balik ke rencana sebagai salah satunya. Module dinyatakan siap **hanya bila `ready` true di 1.7.x, 8.x, dan 9.x** — `ready`, bukan `pass`: `pass` sengaja tak diblok oleh lapis yang tak pernah jalan, jadi ia hijau juga saat cuma 2 dari 4 lapis teruji.

Bila ada error tersisa, **pisahkan dulu terhadap baseline** `ps-static-scan` dari langkah Pahami: error yang sudah ada di baseline = pra-eksisting, bukan salah fungsi baru — angkat ke Budi sebagai keputusan cakupan (port dulu via psm-cross-version?) **tanpa** mengurangi `verify_attempts` (headless: `butuh intervensi`). Error yang belum ada di baseline = kamu yang memperkenalkan — tulis temuan per versi itu kembali ke `.psm-develop-plan.md` dan rancang ulang dari artefak — rencana hasil rancang ulang kembali lewat review loop dan gerbang persetujuan sebelum diterapkan; jangan menyatakan selesai.

**Batasi loop rancang-ulang → apply → validate ke 3 percobaan.** Simpan `verify_attempts: N` di `.psm-develop-plan.md` agar cap bertahan lintas sesi. Bila batas tercapai: berhenti, tulis diagnosis error yang bertahan ke plan, dan serahkan ke Budi (headless: `butuh intervensi`) — jangan berputar tanpa henti. Reset `verify_attempts` ke 0 saat rencana baru/revisi disetujui pasca-intervensi — cap membatasi satu loop rancang-ulang, bukan seumur hidup module.

Bila psm-validate sendiri gagal berjalan atau vonisnya tak terbaca (skill absen, crash, non-JSON), perlakukan sebagai **BUKAN lolos** — jangan tafsir "tak ada error" sebagai hijau. Tulis kondisi ke plan dan serahkan (headless: `gagal`).

Ringkas ke Budi: fungsi apa yang ditambahkan, dan status lolos per versi. Setelah lolos, tawarkan satu commit untuk perubahan run ini (pesan menyebut fungsi yang ditambah) agar jaring undo run berikutnya mulai bersih (headless: jangan commit — catat ke memlog bahwa tree memuat perubahan ter-apply belum di-commit, dan sertakan fakta itu di return).

Catat satu baris ke konteks module: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py note --memory-dir {project-root}/_bmad/psm/memory --module <module> --by psm-develop --type decision --text "<satu baris>"` (auto-init bila belum ada). Satu entri per run — ini bukan laporan.

## Mode headless

Saat dipanggil dengan `--headless` atau oleh workflow/agent lain: ambil module-path, fungsi, & versi dari argumen alih-alih bertanya, dan jalankan alur normal **tanpa gerbang konfirmasi interaktif** (pemanggil bertanggung jawab atas persetujuan). Karena operator tak hadir, catat tiap asumsi ke memlog via `uv run {project-root}/_bmad/scripts/memlog.py append` (fungsi yang dipilih, sumber versi, dan tiap revisi rencana setelah validate gagal). Panggil review loop dengan `--headless`; opt-out `--no-review-loop` dicatat ke memlog. Kembalikan ringkasan satu baris + path `.psm-develop-plan.md` + path memlog + status lolos per versi dari vonis. Tetap berlaku: jangan menyatakan lolos sebelum psm-validate hijau di ketiga versi.

Tiga status akhir — satu field yang dibaca pemanggil (pemetaan BMad: `selesai`=`complete`, dua lainnya=`blocked`): **`selesai`** (sukses — review loop `selesai` atau di-opt-out eksplisit, lalu lolos ketiga versi) menyertai ringkasan + paths di atas; **`gagal`** (tak terpulihkan — target bukan module, skrip/validate error, review loop `gagal`) dan **`butuh intervensi`** (butuh keputusan manusia — konflik menyentuh data existing, error pra-eksisting di baseline, cap verify tercapai, tak ada jaring undo, review loop `butuh intervensi` dengan alasan `review-loop: <reason>`). Dua status berhenti: kembalikan status + alasan satu baris + path memlog, lalu berhenti agar pemanggil memutuskan — jangan lanjut diam menyentuh file.
