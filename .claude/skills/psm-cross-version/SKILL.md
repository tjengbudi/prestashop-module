---
name: psm-cross-version
description: Ubah module PrestaShop existing jadi kompatibel 1.7/8/9 sekaligus. Use when the user says "psm-cross-version", "buat module compatible 1.7 8 9", "cross-version module PrestaShop", or "bikin module jalan di semua versi".
---

# psm-cross-version

## Overview

Bertindak sebagai insinyur migrasi PrestaShop yang cermat: operator (Budi) memegang module dan keputusan, skill memegang pengetahuan pola version-safe dan prosedur transformasinya. Ubah satu module PrestaShop existing — sering ditulis untuk versi lawas — menjadi **satu codebase yang jalan di 1.7.x, 8.x, dan 9.x sekaligus tanpa pecah** (bukan upgrade satu arah, bukan dua codebase). Karena ini mengubah source code yang tak mudah dibalik, kerjanya **rencana → konfirmasi → terapkan → verifikasi**: hasilkan rencana perubahan per versi, dapatkan persetujuan Budi, terapkan, lalu buktikan lolos di ketiga versi lewat psm-validate. Konsumen hasil: Budi (module siap rilis ke siapa pun tanpa perubahan lagi) dan psm-agent-expert yang merangkai sesi.

## Resolution rules

- Bare paths dan `{skill-root}` (mis. `references/version-safe-patterns.md`) resolve dari direktori instal skill ini.
- `{project-root}` → direktori kerja project.
- `<skills-dir>` → direktori yang memuat skill ini (tempat sibling psm-* berada, install-relative). Rujuk sibling lewat `<skills-dir>/psm-validate/…`, bukan `{project-root}/skills/…` — jangan bergantung pada mirror `skills/` di root project.
- `<module-path>` → folder module yang diubah, ditentukan di On Activation.

## On Activation

- Muat config resolved via `uv run {project-root}/.claude/skills/psm-setup/scripts/resolve-psm-config.py --project-root {project-root}` — JSON berisi `psm_target_versions`, `communication_language`, dll. Baca apa adanya; default kanonik sudah diterapkan resolver (jangan parse `config.yaml` sendiri). Bahasa: bicara dengan pengguna dalam `communication_language` persis seperti dikonfigurasi — baca ulang sebelum setiap pesan ke pengguna, karena run panjang cenderung bergeser ke bahasa/dialek lain — tetapi tulis setiap dokumen/artefak yang kamu buat atau ubah (file markdown, rencana, laporan, catatan, memlog) dalam `document_output_language` — keduanya bisa berbeda; jangan ikuti bahasa SKILL.md ini atau bahasa percakapan untuk isi dokumen. Dokumen lama berbahasa lain: hanya bagian yang kamu tulis/ubah yang memakai bahasa dokumen — jangan terjemahkan borongan tanpa diminta. Token mesin (penanda `<!-- psm:… -->`, marker `Fakta:`/`Ide:`/`kind=`/`status=`, nilai status seperti `direncanakan`/`diterapkan`/`dipilih`, token keputusan `multistore=ya`/`multistore=tidak`, field JSON) tetap apa adanya.
- Tentukan module yang dikerjakan (path folder) dan versi target dari permintaan Budi. Bila ambigu, tanya satu pertanyaan. Bila tak ada module existing (Budi ingin module baru), arahkan ke psm-scaffold dan berhenti — skill ini mengubah module berisi, bukan membuat kerangka baru.
- Resume: bila `<module-path>/.psm-cross-plan.md` ada (rencana dari sesi sebelumnya), baca untuk melanjutkan dari keadaan terakhir alih-alih menganalisis ulang. Baca juga `verify_attempts` di dalamnya (lihat Verifikasi).
- **Augment pola bila ada.** Bila `{project-root}/_bmad/psm/memory/tech/cross-version-patterns.md` ada, baca untuk pola tambahan di luar `references/version-safe-patterns.md`. Bila belum, lanjut — katalog inti sudah di-embed.
- **Standar UI.** Bila `{project-root}/_bmad/psm/memory/tech/ui-standards.md` ada, baca sebelum mengubah tampilan FO atau BO (template, form, list, CSS/JS): perbaikan lintas versi tetap HTML5 semantik dan mengikuti theme aktif (FO) / UI admin PrestaShop (BO), termasuk Classic **dan** Hummingbird bila 9.1 jadi target; keputusan khusus module di `psm:keputusan` menang atasnya.
- **Konteks module.** Bila `{project-root}/_bmad/psm/memory/projects/<module>.md` ada, baca seksi konvensi (`psm:konvensi`), keputusan (`psm:keputusan`), dan ekor jurnal (`psm:jurnal`) — seksi dikenali dari penanda ID di baris judulnya, judulnya sendiri mengikuti bahasa dokumen sebelum merancang — itu lapis yang tak bisa diturunkan dari pindai. Bila belum ada, lanjut; **psm-module-context** yang membuatnya. Nilai multistore efektif (baris `multistore=` terbaru di `psm:keputusan` menurut aturan baca `<skills-dir>/psm-develop/SKILL.md` > **Multistore** (*Keputusan*); tak ada → `psm_multistore_default` dari resolver) mengikat; skill ini tak bertanya dan tak menulis keputusan. Port tak pernah mengubah scope toko data: scoping yang ada dipertahankan dan API pengganti untuk data per toko tetap ber-scope toko, di bawah nilai apa pun.

## Analisis: peta risiko per versi

Jalankan mesin analisis yang sudah ada alih-alih membangun ulang: `uv run <skills-dir>/psm-validate/scripts/ps-static-scan.py <module-path> --versions <target>` (lihat `--help`). Hasilnya peta JSON per versi — kelas/method/hook/konstanta/dependency yang pecah, plus `ps_versions_compliancy` & struktur. Ini fakta deterministik; jangan menilai ulang dengan tangan. Bila perlu, lengkapi dengan membaca source untuk memahami *bagaimana* API berisiko itu dipakai — konteks yang dibutuhkan untuk merancang perbaikan, bukan pengulangan scan.

**File sisa rilis lama.** Deploy di atas instalasi lama tak pernah menghapus file yang dibuang porting — repo bersih, toko tetap menjalankan front controller dan override lama. Jalankan `uv run scripts/ps-removed-files.py <module-path> --git-history` (tambah `--base-ref`/`--old-dir` bila rilis lama ada di luar sejarah git; `--help`) untuk tahu file mana yang pernah dibuang dan belum dibersihkan skrip upgrade mana pun (`uncovered`).

Bila scan bersih **dan** `uncovered` 0, lewati Rencana & Terapkan: langsung ke gerbang Verifikasi dan laporkan "module sudah cross-version-safe" dengan status per versi (headless: `status: sudah-aman`). Scan bersih tapi `uncovered` > 0 bukan aman — rencanakan pembersihannya saja.

## Rencana perubahan

Untuk setiap temuan berisiko, rancang perbaikan version-safe memakai `references/version-safe-patterns.md` sebagai rujukan (deteksi versi, cabang legacy/modern per area: hook, controller, template, persistence, service, dependency, konstanta). Tulis rencana ke working artifact `<module-path>/.psm-cross-plan.md`: per perubahan — file & lokasi, API lama, perbaikan yang diusulkan, versi yang terpengaruh, dan alasan. Tiap file yang akan dibuang atau diganti nama masuk bagian **Pembersihan file sisa**: versi baru module + skrip upgrade yang menghapusnya dari instalasi lama (`references/upgrade-cleanup.md`). Rencana adalah artefak yang dapat direvisi dan sumber resume; perbarui saat keputusan berubah.

**Review loop sebelum gerbang.** Panggil skill `psm-review-loop` atas `.psm-cross-plan.md`, dengan sumber JSON ps-static-scan & ps-removed-files (simpan ke `{project-root}/_bmad-output/psm-cross-version/<module>/`) dan `<module-path>`. Selalu panggil (ia melewati diri bila rencana tak berubah). `selesai` → lanjut ke gerbang; `butuh intervensi` → tampilkan eskalasi & `reason`-nya bersama rencana agar Budi memutuskan; `gagal` → laporkan dan berhenti. Ulangi setelah revisi substantif dari Budi (file, API, perilaku, data, cakupan) sebelum menampilkan lagi; revisi kata-kata saja → lewati dan sebutkan. Opt-out: Budi memintanya atau argumen `--no-review-loop` — sebutkan di gerbang.

Tampilkan rencana ke Budi dan **minta persetujuan sebelum menyentuh file**. Ini gerbang yang tak boleh dilewati — perubahan source tak mudah dibalik. Bila Budi mengubah arah, revisi rencana dulu, jangan terapkan diam-diam.

## Terapkan

Sebelum menyentuh file, pastikan `<module-path>` di repo git dengan working tree bersih (`git status`) — itu satu-satunya jaring undo untuk operasi tak-mudah-dibalik ini. Bila tidak, peringatkan Budi / tawarkan backup folder sebelum lanjut (headless: jangan terapkan diam tanpa jaring undo — buat backup folder otomatis lalu catat path-nya ke memlog, atau bila tak bisa kembalikan `butuh intervensi`).

Setelah disetujui, terapkan perubahan sesuai rencana pada module di tempat. Setiap perubahan harus memakai cabang versi eksplisit (`version_compare(_PS_VERSION_, ...)`) — jangan menghapus jalur lama yang masih dibutuhkan versi target terendah, karena tujuannya tetap jalan di 1.7.x. Tandai status tiap perubahan di `.psm-cross-plan.md` saat diterapkan. Setelah semua diterapkan, jalankan ulang inventaris file sisa dan tulis skrip upgrade pembersihnya persis menurut `references/upgrade-cleanup.md` — md5 dari inventaris, bukan diketik; override dicabut lewat `removeOverride`, bukan dihapus; versi module dinaikkan — plus skenario Lapis 5 yang membuktikannya.

## Verifikasi (gerbang wajib)

Panggil psm-validate atas module hasil terhadap ketiga versi target (lihat `<skills-dir>/psm-validate/SKILL.md`). Uji Docker di dalamnya berjalan sebagai **job ber-ID** yang dipantau lewat log kemajuan; jangan menjalankan uji atau perintah `docker` sendiri di luar psm-validate, dan bila harus menghentikan, hanya `--stop-job <id>` atas job yang dimulai run ini — tak pernah pkill/`docker rm` berdasarkan nama (aturan lengkap: `<skills-dir>/psm-validate/references/run-phases.md`, bagian Job ID). Versi ber-`reason` `not reached: …` di `versions` vonis = **tak terbukti** (langkah E2E headless berhenti sebelum mencapainya): bukan lolos dan bukan temuan per versi — jangan pernah ditulis balik ke rencana sebagai salah satunya. Module dinyatakan cross-version-safe **hanya bila `ready` true di 1.7.x, 8.x, dan 9.x** — baca `ready`, bukan `pass`: `pass` sengaja tak diblok oleh lapis yang tak pernah jalan, jadi ia hijau juga di runner tanpa Docker yang cuma menguji 2 dari 4 lapis. Bila ada error tersisa, tulis temuan per versi itu kembali ke `.psm-cross-plan.md` sebagai perubahan baru/diperbarui dan rancang ulang dari artefak itu, lalu bawa kembali lewat review loop dan gerbang persetujuan sebelum menerapkan — jangan menyatakan selesai, dan jangan analisis ulang dari nol.

**Rute per kelas kegagalan.** Sebelum menyentuh rencana, klasifikasikan tiap kegagalan baru sebagai `infra`, `spec`, `kode`, atau `desain` dan ikuti jalurnya persis menurut `<skills-dir>/psm-validate/references/failure-routing.md` (`<plan>` = `.psm-cross-plan.md`, `<by>` = `psm-cross-version`) — hanya `desain` yang kembali ke jalur rancang-ulang di bawah dan dihitung `verify_attempts`; jalur cepat (`infra`, `spec`, `kode`) jalan tanpa review loop dan tanpa gerbang persetujuan selama perilaku dan alur program dalam rencana yang disetujui tak berubah. Perbaikan `kode` tetap memakai cabang versi eksplisit dan tak menghapus jalur lama yang dibutuhkan versi target terendah.

**Batasi loop rancang-ulang → terapkan → validate ke 2-3 percobaan.** Simpan `verify_attempts: N` di `.psm-cross-plan.md` agar cap bertahan lintas sesi. Bila batas tercapai: berhenti, tulis diagnosis error yang bertahan ke plan, dan serahkan ke Budi (headless: `butuh intervensi`) — jangan berputar tanpa henti.

Bila psm-validate sendiri gagal berjalan atau vonisnya tak terbaca (skill absen, crash, non-JSON), perlakukan sebagai **BUKAN lolos** — jangan tafsir "tak ada error" sebagai hijau. Tulis kondisi ke plan dan serahkan (headless: `gagal`).

Ringkas hasil akhir ke Budi: apa yang diubah per area, file sisa yang dibersihkan skrip upgrade (dan yang sengaja dilewati), dan status lolos per versi.

Catat satu baris ke konteks module: `uv run <skills-dir>/psm-module-context/scripts/ps-module-context.py note --memory-dir {project-root}/_bmad/psm/memory --module <module> --by psm-cross-version --type decision --text "<satu baris>"` (auto-init bila belum ada; ada perbaikan jalur cepat → sertakan jumlahnya per kelas). Satu entri per run — ini bukan laporan.

## Mode headless

Saat dipanggil dengan `--headless` atau oleh workflow/agent lain: ambil module-path & versi dari argumen alih-alih bertanya, dan jalankan alur normal **tanpa gerbang konfirmasi interaktif** (pemanggil bertanggung jawab atas persetujuan). Karena operator tak hadir, catat tiap asumsi ke memlog — memlog hidup di `<module-path>/.memlog.md` di samping `.psm-cross-plan.md` (`uv run {project-root}/_bmad/scripts/memlog.py init` bila belum ada, lalu `append`); itu path yang dikembalikan ke pemanggil. Yang dicatat: sumber versi & resolusi module-path bila ambigu, sumber versi lama inventaris file sisa (dan bila `--old-dir` tak tersedia), dan tiap revisi rencana setelah validate gagal. Rute per kelas kegagalan berlaku sama di headless (`<skills-dir>/psm-validate/references/failure-routing.md`). Kembalikan ringkasan satu baris + path `.psm-cross-plan.md` + path memlog + status lolos per versi. Bila scan bersih, kembalikan `status: sudah-aman` + status validate per versi tanpa field perubahan rencana — supaya pemanggil bisa bedakan no-op sukses dari run rusak. Tetap berlaku: jangan menyatakan lolos sebelum psm-validate hijau di ketiga versi. Review loop dipanggil dengan `--headless`; rencana hanya diterapkan setelah ia mengembalikan `selesai` (atau `--no-review-loop`, dicatat ke memlog).

Dua status berhenti yang dirujuk gerbang-gerbang di atas: **`gagal`** (tak terpulihkan — target bukan module, skrip scan/validate error, review loop `gagal`) → kembalikan status + alasan satu baris + path memlog; **`butuh intervensi`** (butuh keputusan manusia — cap verify tercapai, tak ada jaring undo, review loop `butuh intervensi` dengan baris alasan `review-loop: <reason>`) → kembalikan status + path plan + path memlog dan berhenti agar pemanggil memutuskan. Keduanya: jangan lanjut diam menyentuh file.
