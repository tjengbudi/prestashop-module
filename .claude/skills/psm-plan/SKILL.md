---
name: psm-plan
description: Rencanakan fungsi e-commerce module PrestaShop tanpa menerapkan. Use when the user says "psm-plan", "rencanakan fungsi module", "planning module PrestaShop", or "buat rencana pengembangan module".
---

# psm-plan

## Overview

Bertindak sebagai pendamping perencanaan module PrestaShop: operator (Budi) memutuskan fitur apa yang dibangun, skill memegang katalog fungsi e-commerce dan pola version-safe untuk merancang penanamannya. Skill ini mengerjakan tiga fase awal psm-develop — **pahami existing → rancang → konfirmasi** — lalu **berhenti** setelah rencana disetujui. Gunanya: perencanaan bisa jadi sesi terpisah dari eksekusi. Konsumen hasil: Budi (rencana yang bisa direview tenang) dan **psm-develop**, yang melanjutkan dari artefak rencana lewat mekanisme resume-nya tanpa modifikasi apa pun.

## Resolution rules

- Bare paths dan `{skill-root}` resolve dari direktori instal skill ini.
- `{project-root}` → direktori kerja project.
- `<skills-dir>` → direktori yang memuat skill ini (tempat sibling psm-* berada, install-relative). Rujuk sibling lewat `<skills-dir>/psm-develop/…`, bukan `{project-root}/skills/…` — jangan bergantung pada mirror `skills/` di root project.
- `<module-path>` → folder module yang direncanakan, ditentukan di On Activation #2.
- Artefak rencana (pasangan, path kanonik): `<module-path>/.psm-develop-plan.md` (naratif, untuk Budi) + `<module-path>/.psm-develop-plan.json` (terstruktur, dibaca skrip). Nama file sengaja memakai prefix psm-develop (kontrak bersama).

## On Activation

1. Muat config resolved via `uv run <skills-dir>/psm-setup/scripts/resolve-psm-config.py --project-root {project-root}` — JSON berisi `psm_target_versions`, `communication_language`, dll. Baca apa adanya; jangan parse `config.yaml` sendiri dan jangan embed default versi target. Bahasa: bicara dengan pengguna dalam `communication_language`, tetapi tulis setiap dokumen/artefak yang kamu buat atau ubah (file markdown, rencana, laporan, catatan, memlog) dalam `document_output_language` — keduanya bisa berbeda; jangan ikuti bahasa SKILL.md ini atau bahasa percakapan untuk isi dokumen. Dokumen lama berbahasa lain: hanya bagian yang kamu tulis/ubah yang memakai bahasa dokumen — jangan terjemahkan borongan tanpa diminta. Token mesin (penanda `<!-- psm:… -->`, marker `Fakta:`/`Ide:`/`kind=`/`status=`, nilai status seperti `direncanakan`/`diterapkan`/`dipilih`, token keputusan `multistore=ya`/`multistore=tidak`, baris rencana `Multistore: <ya|tidak> (source: …)`, field JSON) tetap apa adanya.
2. Tentukan module yang direncanakan (path folder) dan fungsi yang diinginkan dari permintaan Budi. Bila ambigu, tanya satu pertanyaan.
3. Resume: bila `<module-path>/.psm-develop-plan.md` ada, baca untuk melanjutkan atau merevisi dari keadaan terakhir. **Rekonsiliasi dulu, jangan percaya status buta** — dua cek deterministik dari `uv run <skills-dir>/psm-develop/scripts/ps-module-inventory.py <module-path>`: `--pair-check` → drift .md↔.json (json hilang, status beda, item hilang; `no_markers` = .md lama tanpa marker `Status:` — hanya pada kasus itu regenerasi/backfill dari naratif `.md`), lalu `--reconcile <module-path>/.psm-develop-plan.json` → item ber-status "diterapkan" yang buktinya hilang (mis. Budi git-revert). Koreksi status di kedua artefak sebelum merancang di atasnya.
4. **Augment katalog bila ada.** Bila `{project-root}/_bmad/psm/memory/ecommerce/function-catalog.md` ada, baca untuk fungsi tambahan di luar katalog inti. Bila belum, lanjut.
   **Breaking change versi target.** Bila `{project-root}/_bmad/psm/memory/tech/breaking-changes-<major>.md` ada untuk major di `psm_target_versions`, baca sebelum merancang — ia memuat batas versi **minor** (mis. Hummingbird/Bootstrap 5 di 9.1) yang sebagian besar hanya terbukti saat runtime — static scan cuma menangkap jejak tekstualnya, dan hanya bila target menyebut minor-nya (`9.1`, bukan `9`).
   **Standar UI.** Bila `{project-root}/_bmad/psm/memory/tech/ui-standards.md` ada, baca sebelum merancang apa pun yang menyentuh tampilan FO atau BO (template, form, list, CSS/JS): HTML5 semantik dan mengikuti theme aktif (FO) / UI admin PrestaShop (BO) adalah default sampai Budi meminta lain; keputusan khusus module di `psm:keputusan` menang atasnya.
   **Backlog ide.** Bila `<module-path>/.psm-ideas.md` ada, baca ide berstatus `dipilih` — itu maksud yang sudah ditimbang Budi di sesi penggalian, lengkap dengan catatan dampak & titik sisipnya (`uv run <skills-dir>/psm-ideate/scripts/ps-idea-backlog.py list --module-path <module-path> --status dipilih`). Ide `ditolak` jangan ditawarkan ulang tanpa alasan baru. Backlog diproduksi **psm-ideate**; skill ini membacanya, tak menulisinya.
5. **Konteks module.** Bila `{project-root}/_bmad/psm/memory/projects/<module>.md` ada, baca seksi konvensi (`psm:konvensi`), keputusan (`psm:keputusan`), dan ekor jurnal (`psm:jurnal`) — seksi dikenali dari penanda ID di baris judulnya, judulnya sendiri mengikuti bahasa dokumen sebelum merancang — itu lapis yang tak bisa diturunkan dari inventaris; keputusan multistore dibaca dari sini (aturannya di **Multistore**). Bila belum ada, lanjut tanpa membuat apa pun; **psm-module-context** yang membuatnya (di langkah ini; langkah Multistore dan catatan penutup boleh membuatnya).

## Pahami module existing

Petakan apa yang sudah ada sebelum merancang apa pun. Jalankan dua skrip deterministik ini **dalam satu batch** lalu baca hasilnya — jangan parse PHP mentah dengan tangan:
- `uv run <skills-dir>/psm-develop/scripts/ps-module-inventory.py <module-path>` (lihat `--help`) → JSON inventaris: hook terdaftar & terimplementasi, ObjectModel + nama tabel, controller, versi module, ada/tidaknya folder `upgrade/`, daftar file. Ini peta titik sisip.
- `uv run <skills-dir>/psm-validate/scripts/ps-static-scan.py <module-path> --versions <target>` → baseline API berisiko per versi, supaya rencana tak dibangun di atas masalah lama tanpa menyebutnya.

**Gerbang target.** Bila folder module hilang atau inventaris emit `looks_like_module: false` (aturan pastinya di skrip), arahkan Budi ke **psm-scaffold** dan berhenti; jangan merancang di atas ketiadaan. Bila skrip exit non-zero, tampilkan error apa adanya dan minta klarifikasi (headless: status `gagal`).

Rekonsiliasi dulu (lewati bila `projects/<module>.md` belum ada): `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py reconcile --memory-dir {project-root}/_bmad/psm/memory --module <module> --inventory <inventaris.json>` (rc=1 = drift klaim vs bukti; keputusan atas drift milikmu).

## Rancang fungsi & rencana

**Multistore.** Di awal bagian ini (setelah gerbang target; juga di tiap resume, sebelum persetujuan apa pun) ikuti bagian **Multistore** di `<skills-dir>/psm-develop/SKILL.md` persis — keputusan & nilai efektif, tanya sekali dan parsing jawaban, skip, headless, aturan rancang, konflik data existing, baris rencana `Multistore:` dan perbandingannya saat resume, item `diterapkan` — dengan `psm-plan` menggantikan `psm-develop` di `--source "psm-plan"`, `--by psm-plan`, dan alasan literal `confirmed by Budi at psm-plan, no reason given` / `given by the caller as a headless argument to psm-plan`. Rujukan `references/ecommerce-function-catalog.md` di sana berarti `<skills-dir>/psm-develop/references/ecommerce-function-catalog.md`.

Tawarkan fungsi e-commerce yang relevan dengan maksud Budi memakai `<skills-dir>/psm-develop/references/ecommerce-function-catalog.md` (peta fungsi per domain; patuhi aturan menambah-ke-existing di bagian akhirnya). Untuk fungsi terpilih, rancang implementasi version-safe dengan `<skills-dir>/psm-cross-version/references/version-safe-patterns.md` sebagai rujukan teknis lintas versi.

**Pilih lensa sesuai maksud.** Bila Budi ingin memperdalam module dalam topiknya sendiri ("perkaya module ini", "kembangkan bankwire jadi QR payment") — bukan menambah fungsi lintas domain — pakai **Lensa adjacency** di katalog itu: kenali domain module dari bukti inventaris (hook terdaftar, nama tabel, controller), posisikan di keluarga fungsi domainnya bila ada, lalu gali lima arahnya. Katalog lintas-domain tetap dipakai saat maksudnya masih terbuka. Bila penggaliannya melahirkan lebih banyak ide daripada yang muat di satu siklus, tawarkan **psm-ideate** untuk memarkirnya sebagai backlog — jangan menumpuknya di rencana, yang sekali pakai per siklus.

Tulis rencana ke kedua artefak (skema kanonik `items[]` + kontrak marker: lihat `--help` ps-module-inventory.py):
- `.psm-develop-plan.md`: seksi `## <function>` per fungsi, dibuka baris `Status: direncanakan` (marker yang dibaca `--pair-check` — token mesin, tulis persis begitu walau dokumen berbahasa lain), lalu file & titik sisip, hook/tabel/service yang ditambah, perubahan per versi, dan alasan. Naratif untuk Budi, dapat direvisi, sumber resume.
- `.psm-develop-plan.json`: item terstruktur per fungsi sesuai skema kanonik. Status awal tiap item `direncanakan` — psm-develop yang menandainya `diterapkan` saat apply; `--reconcile` hanya memeriksa status itu.

**Validasi rencana terhadap inventaris sebelum konfirmasi:** `uv run <skills-dir>/psm-develop/scripts/ps-module-inventory.py <module-path> --validate-plan <module-path>/.psm-develop-plan.json` (rc=1 bila ada mismatch) → mismatch deterministik per item (hook sudah ada di `registered_hooks`; titik sisip file tak ada; `$definition` diubah tanpa `upgrade/` — cek `has_upgrade_dir`). Sisamu: penilaian yang tak bisa di-skrip — apakah perubahan menyentuh `$definition` ObjectModel yang **sedang terpakai** (butuh migrasi tabel existing). Bedakan dua jenis konflik:
- **Mekanis** (nama hook salah, upgrade script kurang) → perbaiki di rencana langsung.
- **Pengubah cakupan / menyentuh data existing** (ubah `$definition` terpakai, tabrak hook yang sudah ada, fungsi yang butuh nilai multistore lain atau perubahan ke `tidak` atas item per-toko `diterapkan` — lihat **Multistore**) → jangan auto-fix diam; angkat sebagai pilihan singkat ke Budi sebelum menuliskannya (headless: `butuh intervensi`).

Keputusan cakupan serupa: bila temuan baseline `ps-static-scan` bersinggungan dengan file/hook yang akan disentuh rencana, angkat opsi port-dulu via **psm-cross-version** sebagai pilihan singkat ke Budi dan catat pilihannya di naratif rencana (headless: catat asumsi ke memlog, atau `butuh intervensi` bila tumpang-tindihnya parah).

**Review loop.** Setelah `--pair-check` dan `--validate-plan` lolos (konflik mekanis diperbaiki), selalu panggil skill **psm-review-loop** (sebut baris `Multistore:` sebagai keputusan yang sudah diambil; bila sesudah loop baris itu berubah, pulihkan dan perlakukan sebagai konflik pengubah cakupan) — ia melewati dirinya sendiri bila rencana tak berubah sejak hasil bersih terakhir, jadi jangan cek sendiri: dokumen `.psm-develop-plan.md`, companion `.psm-develop-plan.json`, sumber `.psm-ideas.md` bila ada, plus `<module-path>` (untuk pair-check/validate-plan). Ia memperbaiki pasangan rencana di tempat dan mencatat ke `<module-path>/.memlog.md`. `selesai` → lanjut konfirmasi; `butuh intervensi` → tampilkan eskalasi/alasannya bersama rencana di gerbang konfirmasi agar Budi memutuskan; `gagal` → laporkan dan berhenti. Tiap ronde mahal (~1M token), jadi lewati bila Budi memintanya atau ada argumen `--no-review-loop`, dan sebutkan di gerbang konfirmasi.

## Konfirmasi & berhenti

Tampilkan rencana tervalidasi ke Budi dan minta persetujuan. Bila Budi minta revisi, revisi kedua artefak dan validasi ulang sebelum menampilkan lagi; revisi substantif (file, hook, tabel, data, perilaku, cakupan) juga melewati review loop lagi, revisi kata-kata saja tidak — sebutkan bahwa loop dilewati. Setelah disetujui, **berhenti** — jangan menyentuh file module, jangan memanggil psm-validate, jangan commit; satu-satunya file di folder module yang ditulis (oleh skill ini maupun psm-review-loop) adalah pasangan artefak rencana plus `<module-path>/.memlog.md`. Tutup dengan menyarankan **psm-develop** sebagai langkah lanjutan untuk menerapkan rencana: resume-nya membaca pasangan artefak ini apa adanya (psm-develop tetap punya gerbang persetujuannya sendiri sebelum menyentuh file).

Catat satu baris ke konteks module: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py note --memory-dir {project-root}/_bmad/psm/memory --module <module> --by psm-plan --type decision --text "<satu baris>"` (auto-init bila belum ada). Satu entri per run — ini bukan laporan; satu-satunya pengecualian: catatan skip di **Multistore**.

## Mode headless

Saat dipanggil dengan `--headless` atau oleh workflow/agent lain: ambil module-path, fungsi, & versi dari argumen alih-alih bertanya, dan jalankan alur normal tanpa gerbang konfirmasi interaktif. Bila argumen fungsi absen, inferensi dari maksud pemanggil + domain module + katalog diizinkan — tiap fungsi terpilih dicatat sebagai asumsi. Karena operator tak hadir, catat tiap asumsi ke memlog via `uv run {project-root}/_bmad/scripts/memlog.py append --path <module-path>/.memlog.md` (init dulu bila belum ada): fungsi yang dipilih, sumber versi, dan konflik mekanis yang di-auto-fix. Multistore headless: lihat **Multistore** (asumsi ke memlog yang sama; `psm:keputusan` hanya ditulis bila pemanggil memberi argumen `multistore=`). Panggil review loop dengan `--headless`; opt-out `--no-review-loop` dicatat ke memlog.

Tiga status akhir — satu field yang dibaca pemanggil (pemetaan BMad: `selesai`=`complete`, dua lainnya=`blocked`): **`selesai`** (rencana tervalidasi tertulis di kedua artefak dan review loop `selesai` atau di-opt-out eksplisit — persetujuan jadi tanggung jawab pemanggil) menyertai ringkasan satu baris + path kedua artefak + path memlog; **`gagal`** (tak terpulihkan — target bukan module, skrip error, review loop `gagal`); **`butuh intervensi`** (butuh keputusan manusia — konflik pengubah cakupan / menyentuh data existing, termasuk konflik multistore, atau review loop `butuh intervensi` dengan alasan `review-loop: <reason>`). Dua status berhenti: kembalikan status + alasan satu baris + path memlog, lalu berhenti agar pemanggil memutuskan.
