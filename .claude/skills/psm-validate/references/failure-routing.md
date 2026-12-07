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

Tiap kegagalan baru (temuan lapis mana pun, termasuk Lapis 3 dan langkah E2E) masuk tepat satu kelas. Ragu antara dua kelas → pilih yang lebih bawah di daftar (lebih berat).

- **`infra`** — sebabnya di harness/lingkungan, bukan di module: lapis/sel `inconclusive` atau ber-alasan infra (timeout, `no-slots`, Docker/daemon tersendat, login BO gagal, `bring-up` gagal) tanpa temuan atas perilaku module. Validasi ulang sekali tanpa menyentuh source, spec, maupun `<plan>`. Masih `infra` di sel yang sama → berhenti, laporkan ke Budi sebagai masalah lingkungan (headless: `butuh intervensi`); jangan tafsirkan sebagai bug module.
- **`spec`** — spec uji yang keliru, module benar: selector/route/teks/aksi/waktu tunggu tak cocok dengan halaman versi itu, dan screenshot/DOM menunjukkan perilaku yang direncanakan memang terjadi. Perbaiki spec di `tests/e2e/` atau `tests/scenarios/` langsung. Patokan "apa yang dicek" = *Then* skenario di sub-seksi Penerimaan `<plan>` (`<skills-dir>/psm-develop/references/acceptance.md`), bila ada. Hanya **cara** mengecek yang boleh berubah (selector, route, `click_optional` untuk interstitial versi tertentu, waktu tunggu) — **apa** yang dicek tidak: menghapus atau melonggarkan assertion, menghapus langkah atau skenario, atau mengganti teks/nilai yang diharapkan dengan yang tak dinyatakan `<plan>` = kelas `desain`. Cari selector/route pengganti dulu di `<skills-dir>/psm-validate/references/e2e-selectors.md` (+ KB `tech/e2e-selectors.md` project). Selector/route **core** yang terbukti lewat perbaikan ini (sel lalu lulus dingin skenario penuh) dicatat ke KB itu (`e2e-selectors.md` > Fakta baru dari project).
- **`kode`** — bug module yang membuat perilaku menyimpang dari `<plan>`, dan perbaikannya mengembalikan perilaku itu tanpa mengubahnya: tak ada hook/tabel/kolom/config/class/file yang ditambah atau dihapus; urutan langkah, pesan, dan kondisi yang dirancang tetap; aturan teknis skill pemanggil tetap berlaku (mis. cabang versi eksplisit di psm-cross-version). Patch source langsung; tambahkan satu baris `Perbaikan: <apa> (kode)` di seksi item yang bersangkutan di `<plan>` tanpa mengubah baris/field status (companion JSON, bila ada, tak berubah).
- **`desain`** — selain itu: perbaikan yang butuh mengubah perilaku atau alur yang dirancang, cakupan, data existing, atau multistore → jalur rancang-ulang skill pemanggil (`<plan>`, review loop, persetujuan Budi), dihitung `verify_attempts`.

## Batas dan bukti

- Jalur cepat tak menambah `verify_attempts`. Kegagalan yang sama (lapis, sel, dan langkah/temuan yang sama) yang masih bertahan sesudah dua perbaikan jalur cepat naik ke `desain`.
- Sesudah tiap perbaikan jalur cepat, validasi ulang lewat psm-validate mode harian (hanya lapis yang basi yang jalan).
- Catat tiap klasifikasi satu baris ke `<module-path>/.memlog.md` (`memlog.py init --path …` dulu bila belum ada): `uv run {project-root}/_bmad/scripts/memlog.py append --path <module-path>/.memlog.md --type failure --by <by> --text "class=<kelas> layer=<lapis> cell=<ver:browser|-> <apa yang gagal → apa yang diubah>"` — data untuk mengukur kelas mana yang paling sering.
- Ringkasan ke Budi menyebut tiap perbaikan jalur cepat beserta kelasnya; catatan satu baris skill pemanggil ke konteks module menyertakan jumlahnya per kelas (mis. `spec=2 kode=1`).
- Headless: aturan sama — jalur cepat jalan tanpa operator, tiap perbaikannya tercatat lewat baris `failure` di memlog.
