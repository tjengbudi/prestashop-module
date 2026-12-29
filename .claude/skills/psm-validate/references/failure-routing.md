# Rute per kelas kegagalan

Dipakai skill produsen yang memanggil psm-validate sebagai gerbang verifikasi (psm-develop, psm-cross-version, psm-optimize) untuk memutuskan jalur perbaikan tiap kegagalan **baru** — yang bukan pra-eksisting menurut aturan baseline skill pemanggil. Tujuannya: kegagalan yang tak menyentuh desain tak lagi memutar rencana → review loop → persetujuan.

`<plan>` = artefak rencana skill pemanggil (`.psm-develop-plan.md`, `.psm-cross-plan.md`, `.psm-optimize-plan.md`); `<by>` = nama skill pemanggil.

## Review dini

psm-validate menjalankan Lapis 3 (review adversarial empat lensa) di **Fase 0**, sebelum lapis
Docker mana pun (`run-phases.md` > Fase 0) — itu pengganti review kode terpisah sebelum
validate; jangan tambahkan review lain di antaranya. Temuan `error`-nya dirute dengan kelas di
bawah (biasanya `kode` atau `desain`). Validate headless yang berhenti di sana mengembalikan
`stopped_at: "fase-0"` dan path file adversarial: baca temuannya dari file itu, rute, patch, lalu
panggil validate lagi.

## Patokan

"Perilaku dan alur program" = yang dinyatakan `<plan>` yang sudah disetujui — fungsi, data, hook, tabel, config, urutan langkah pengguna di FO/BO, pesan, kondisi — bukan kode saat ini. Budi mengizinkan jalur cepat (`infra`, `spec`, `kode`) tanpa review loop dan tanpa gerbang persetujuan **selama perilaku dan alur program tak berubah**: tanpa persetujuan dulu, bukan tanpa laporan.

## Kelas

Tiap kegagalan baru masuk tepat satu kelas. **Kegagalan** = yang menjatuhkan `pass` atau `ready` di vonis: temuan `severity: error` lapis mana pun (termasuk Lapis 3), sel/langkah E2E atau skenario yang gagal, dan lapis/sel tak konklusif. **`warning` bukan kegagalan** — lihat *Warning* di bawah. Ragu antara dua kelas → pilih yang lebih bawah di daftar (lebih berat).

- **`infra`** — sebabnya di harness/lingkungan, bukan di module: lapis/sel `inconclusive` atau ber-alasan infra (timeout, `no-slots`, Docker/daemon tersendat, login BO gagal, `bring-up` gagal) tanpa temuan atas perilaku module. Validasi ulang sekali tanpa menyentuh source, spec, maupun `<plan>`. Masih `infra` di sel yang sama → berhenti, laporkan ke Budi sebagai masalah lingkungan (headless: `butuh intervensi`); jangan tafsirkan sebagai bug module.
- **`spec`** — spec uji yang keliru, module benar: selector/route/teks/aksi/waktu tunggu tak cocok dengan halaman versi itu, dan screenshot/DOM menunjukkan perilaku yang direncanakan memang terjadi. Perbaiki spec di `tests/e2e/` atau `tests/scenarios/` langsung. Patokan "apa yang dicek" = *Then* skenario di sub-seksi Penerimaan `<plan>` (`<skills-dir>/psm-develop/references/acceptance.md`), bila ada. Hanya **cara** mengecek yang boleh berubah (selector, route, `click_optional` untuk interstitial versi tertentu, waktu tunggu) — **apa** yang dicek tidak: menghapus atau melonggarkan assertion, menghapus langkah atau skenario, atau mengganti teks/nilai yang diharapkan dengan yang tak dinyatakan `<plan>` = kelas `desain`. Cari selector/route pengganti dulu di `<skills-dir>/psm-validate/references/e2e-selectors.md` (+ KB `tech/e2e-selectors.md` project). Selector/route **core** yang terbukti lewat perbaikan ini (sel lalu lulus dingin skenario penuh) dicatat ke KB itu (`e2e-selectors.md` > Fakta baru dari project).
- **`kode`** — bug module yang membuat perilaku menyimpang dari `<plan>`, dan perbaikannya mengembalikan perilaku itu tanpa mengubahnya: tak ada hook/tabel/kolom/config/class/file yang ditambah atau dihapus; urutan langkah, pesan, dan kondisi yang dirancang tetap; aturan teknis skill pemanggil tetap berlaku (mis. cabang versi eksplisit di psm-cross-version). Patch source langsung; tambahkan satu baris `Perbaikan: <apa> (kode)` di seksi item yang bersangkutan di `<plan>` tanpa mengubah baris/field status (companion JSON, bila ada, tak berubah).
- **`desain`** — selain itu: perbaikan yang butuh mengubah perilaku atau alur yang dirancang, cakupan, data existing, atau multistore → jalur rancang-ulang skill pemanggil (`<plan>`, review loop, persetujuan Budi), dihitung `verify_attempts`.

## Warning

Temuan `severity: warning` (Lapis 1, 2, 3) tidak dirute, tidak ditambal di jalur cepat, dan tidak memicu validasi ulang. Agregat tak memblok `pass` maupun `ready` karenanya; menambalnya otomatis hanya menambah permukaan baru. Bukti bankwire 1.0.37 (2026-12-14): 1 error + 9 warning ditambal sekaligus, tiap tambalan mengubah fingerprint, keempat lensa meninjau ulang seluruh module dan menemukan 8–16 hal baru (sebagian di tambalan ronde sebelumnya) — 4 ronde penuh, ±3 jam 40 menit, tanpa konvergen.

Yang dilakukan dengan warning:

- Catat ke `<plan>`: `uv run <skills-dir>/psm-validate/scripts/ps-warning-notes.py <module-path> --reports-dir <psm_reports_dir> --plan <plan>` sesudah wrap-up. Skrip mengganti utuh seksi `Warning validate` (membuatnya bila belum ada) dengan daftar warning vonis terakhir — satu baris per temuan: id, lokasi, kalimat pertama pesannya, lapis. Jangan menulis atau menambal seksi itu dengan tangan, dan jangan mempertahankan baris lama: lensa Lapis 3 memberi id baru untuk cacat yang sama di tiap run, jadi daftar yang diakumulasi membengkak dan tanda "tak muncul lagi" menyesatkan (bankwire 2026-12-23). Riwayatnya ada di file vonis berstempel waktu dan di git. Seksi ini catatan hasil, bukan revisi rencana: ditulis juga pada rencana yang sudah disetujui dan diterapkan, dan sesudah merge kerja paralel (atas hasil gabungan). Hash persetujuan yang bergeser karenanya dicatat sebagai `carried over` menurut `<skills-dir>/psm-review-loop/references/callers.md` > Wording-only revisions — hanya bila `reviewed` sebelum penulisan ber-status `clean` atau `approved`; status lain tak mencatat apa pun — bukan diulang lewat review loop.
- **Pilah jadi dua kelompok**, dengan membaca temuannya, bukan dari nama lensanya:
  - **sekarang** — bisa terjadi di toko biasa dan akibatnya nyata: uang (harga, diskon, total, stok, pesanan), keamanan (akses, token, data yang bocor), atau data toko yang hilang atau rusak;
  - **nanti** — selebihnya: performa, tampilan, kasus tepi yang langka, saran phpstan. Ragu → nanti, dan sebutkan ragunya.
- Sebutkan keduanya di ringkasan ke Budi, terpisah dari kegagalan: tiap warning **sekarang** satu baris berisi akibatnya bagi toko; **nanti** cukup jumlahnya dan tempat daftarnya. Sebut trennya dari `previous` → `warnings` keluaran `ps-warning-notes.py`.
- Memperbaikinya adalah keputusan Budi: diambil sebagai item baru skill pemanggil (rencana, persetujuan), bukan tambalan jalur cepat. Headless: tak pernah ditambal; daftarnya ikut kembalian.
- **Tawarkan sekali, sebagai satu paket.** Semua warning **sekarang** ditawarkan sebagai satu item perbaikan: satu rencana, satu persetujuan, satu validate. Kelompok **nanti** tak ditawarkan di sini; saran bawaannya: lanjut ke pekerjaan berikutnya.
- **Tanpa ronde kedua.** Warning yang baru muncul dari validate sebuah paket perbaikan warning masuk **nanti**; hanya yang tergolong **sekarang** yang disebut lagi, satu per satu. Memperbaiki warning melahirkan warning baru: prestawp 2026-12-29, tujuh dari sepuluh validate penuh hari itu hanya untuk perbaikan, jumlahnya 7 → 5 → 7 → 4 tanpa satu pun error.
- **Nanti dibereskan di akhir fase**: ditawarkan sebagai satu paket sebelum validate mode rilis, atau saat Budi memintanya.
- Budi meminta semua warning diperbaiki di tengah fase → sebutkan sekali tren itu dan saran di atas, lalu ikuti jawabannya. Jangan mengulang saran yang sama di permintaan berikutnya dalam sesi itu.
- Catat pilahannya satu baris memlog (`--type event`): `warning triage: now=<id, …|-> later=<jumlah> previous=<jumlah|-> repair-package=<yes|no>` (`repair-package` = vonis ini milik paket perbaikan warning). Baris itulah yang dibaca sesi berikutnya untuk aturan tanpa ronde kedua.

Satu pengecualian: warning yang terbukti menyebabkan sebuah kegagalan (error/sel gagal) ikut dirute bersama kegagalan itu.

## Batas dan bukti

- Jalur cepat tak menambah `verify_attempts`. Kegagalan yang sama (lapis, sel, dan langkah/temuan yang sama) yang masih bertahan sesudah dua perbaikan jalur cepat naik ke `desain`.
- Sesudah tiap perbaikan jalur cepat, validasi ulang lewat psm-validate mode harian (hanya lapis yang basi yang jalan).
- Catat tiap klasifikasi satu baris ke `<module-path>/.memlog.md` (`memlog.py init --path …` dulu bila belum ada): `uv run "{project-root}/_bmad/psm/scripts/memlog.py" append --path <module-path>/.memlog.md --type failure --by <by> --text "class=<kelas> layer=<lapis> cell=<ver:browser|-> <apa yang gagal → apa yang diubah>"` — data untuk mengukur kelas mana yang paling sering.
- Ringkasan ke Budi menyebut tiap perbaikan jalur cepat beserta kelasnya; catatan satu baris skill pemanggil ke konteks module menyertakan jumlahnya per kelas (mis. `spec=2 kode=1`).
- Headless: aturan sama — jalur cepat jalan tanpa operator, tiap perbaikannya tercatat lewat baris `failure` di memlog.
