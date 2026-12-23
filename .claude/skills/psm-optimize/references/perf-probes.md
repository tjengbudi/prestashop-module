# Probe performa — biaya module diukur, bukan ditebak

Dipakai di tahap Profil (triase porsi dan baseline) serta di gerbang Verifikasi. Skemanya lengkap di docstring `<skills-dir>/psm-validate/scripts/ps-perf-probe.py`.

**Kenapa.** Satu-satunya run psm-optimize nyata (paymentconfirmation) menghabiskan kerjanya di harness ukur buatan tangan: container Xdebug, seed 51 order, timing 10× dan 30×. Harness v1 sempat mengukur no-op tanpa ketahuan, karena `getRow()` di PS 9 menggandakan LIMIT sehingga targetnya diam-diam `false`. Hasil akhirnya: module cuma 0,17–0,65 % waktu halaman, dan satu-satunya kandidat hemat 2,3 ms. Pertanyaan "apakah module ini berarti?" seharusnya dijawab pertama dan murah. Skrip ini menjawabnya dalam beberapa menit.

## Apa yang diukur

- **page** — satu halaman alur (path relatif, GET/POST), diminta ke webserver container tanpa profiler: satu pemanasan lalu `page_runs` kali. Hasilnya median ms dan query halaman. `expect_status` (default 200) dan `expect_re` atas body membuktikan halaman yang benar yang terukur. Contoh: 302 ke login bukan halaman checkout.
- **op** — satu potong kerja module, dijalankan sebagai PHP sesudah `config.inc.php` di proses baru per run. `cold` = panggilan pertama, mewakili satu request (static cache kosong). `warm` = panggilan berikutnya di proses yang sama. Selisih besar cold vs warm = biaya ada di inisialisasi atau memo per request.
- **porsi** — Σ median cold op satu alur / median ms halamannya. Di bawah `--share-threshold` (default 5 %) alur itu kecil.

## Menulis probe

```json
{"runs": 7, "warm": 10, "page_runs": 10,
 "setup": {"php": "/* seed sekali per versi, mis. 50 order untuk customer 1 */"},
 "flows": [
  {"id": "home",
   "page": {"path": "/", "expect_re": "</html>"},
   "ops": [{"id": "footer-hook",
            "setup": "$m = Module::getInstanceByName('mymodule');",
            "php": "echo var_export($m->hookDisplayFooter(array()), true);",
            "expect_re": "^''$"}]},
  {"id": "gdpr-export",
   "ops": [{"id": "gdpr-export-50",
            "setup": "$m = Module::getInstanceByName('mymodule'); $c = new Customer(1);",
            "php": "echo count($m->hookActionExportGDPRData((array) $c));",
            "expect_re": "^[1-9]"}]}]}
```

- **Alur** = tempat module bekerja menurut inventaris: halaman yang memicu hook front-nya (home/kategori/produk untuk `displayHeader`/`displayFooter`, checkout untuk hook pembayaran), controller module, dan jalur BO/cron yang berat. Satu `page` per alur. Alur tanpa halaman yang bisa diminta (hook GDPR, cron, BO yang butuh login) cukup berisi op saja: biayanya terukur, porsinya tidak.
- **Op** = kerja module di alur itu: method hook yang dipicu halaman tersebut, ditambah satu op per kandidat scan/lensa yang ingin kamu tahu biayanya. Panggil method langsung lewat instance module. Untuk method private atau controller, pakai `ReflectionClass(...)->newInstanceWithoutConstructor()` dan `setAccessible(true)` di `setup`. Hook yang butuh konteks controller (`$this->context->controller`) disiapkan di `setup`. Bila tak bisa, ukur method di bawahnya.
- **Class module belum dimuat** di proses CLI sampai ada yang memuatnya: panggil `Module::getInstanceByName('<module>')` di `setup` sebelum memakai class atau method statisnya. Tanpa itu hasilnya `Class "…" not found`.
- **Guard wajib.** Tiap op `echo` sesuatu yang membuktikan target benar-benar bekerja, dan `expect_re` mencocokkannya: jumlah baris, id, hasil `var_export`. Op yang tak bisa membuktikan dirinya bekerja tak boleh dipakai angkanya.
- **Data.** Biaya N+1 baru tampak dengan N realistis. Seed lewat `setup` top-level (sekali per versi, sesudah install). Probe tak memulihkan DB, jadi op yang menulis memengaruhi op sesudahnya.
- Halaman login (akun customer, BO) belum bisa diminta: ukur kerjanya sebagai op.

## Menjalankan

Buat config run dulu, tiap kali, juga bila filenya sudah ada: `uv run <skills-dir>/psm-validate/scripts/ps-run-config.py --project-root "{project-root}"` → field `config` keluarannya = `<cfg>` (selalu dari config project sekarang). Lalu, dengan `<target terbaru>` = versi terbaru di `psm_target_versions` `<cfg>`:

```
uv run <skills-dir>/psm-validate/scripts/ps-perf-probe.py <module-path> --versions <target terbaru> \
  --config <cfg> -o <psm_reports_dir>/<module>-perf.json
```

`--check` dulu (tanpa Docker, exit 2 bila cacat). Biaya: ±1 menit boot dan install per versi, ditambah beberapa detik per op dan per halaman. Image yang belum ada lokal = error. Tarik image hanya dengan izin (`--allow-image-pull`), aturannya sama dengan Lapis 2. Container dibongkar sendiri. Hentikan terarah dengan `ps-flashlight-run.py --stop-job <job-id>`, tak pernah dengan perintah luas.

## Membaca hasil

- `guard_failed` → target tak bekerja seperti diasumsikan (output, status, atau body tak cocok). Perbaiki probe dan jalankan ulang. Jangan pernah menyimpulkan dari angkanya.
- `error` → PHP fatal, exception, atau timeout. `detail` atau `tail` memuat sebabnya.
- `summary.lean` true → semua alur ber-page kecil. Bila kandidat-kandidat juga murah, itu exit "sudah ramping".
- `summary.lean` false → `flows_over_threshold` menunjuk alur tempat module berarti. Op-op alur itu adalah titik awal rencana.
- `summary.lean` null → tak ada alur yang bisa dinilai (tak ada page, atau op/page gagal). Biaya op tetap informatif, tapi porsi tak terukur. Sebutkan begitu.
- Angka absolut flashlight lebih kecil dari toko nyata, tapi porsi dan selisih before/after-nya sah karena semetode.

Di gerbang dan di blok baseline, tampilkan per alur: median ms halaman, ms dan query module, porsi; per op: median cold ms (min–max), query, warm ms.
