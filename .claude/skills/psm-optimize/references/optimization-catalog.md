# Katalog Peluang Optimasi Performa Module PrestaShop

Peluang optimasi konkret yang memanfaatkan mekanisme PrestaShop, dengan titik
deteksi dan pertimbangan lintas versi. Dipakai untuk **mengidentifikasi** apa yang
bisa dipercepat dan **merancang** perbaikannya. Tiap optimasi harus tetap
version-safe — lihat bagian Services/Cache di
`<skills-dir>/psm-cross-version/references/version-safe-patterns.md`
(`<skills-dir>` = direktori yang memuat skill psm-*, bukan mirror `skills/` di
root project).

Prinsip: ukur dulu (profil), baru optimasi titik yang terbukti lambat. Jangan
optimasi spekulatif yang menambah kompleksitas tanpa bukti.

## Caching

- **Configuration** — banyak `Configuration::get()` berturut → `Configuration::get()` sudah cache internal. `Configuration` has no batch write on any version (`getMultiple()` is read-only): every `updateValue()` is its own write, so update only the keys whose value changed. Deteksi: banyak get/update Configuration di satu alur.
- **Cache::store / Cache::retrieve** untuk hasil query mahal yang dipanggil berulang dalam satu request. Invalidasi via `Cache::clean('key_pattern')` saat data berubah. Pola key: namespacing per module (mis. `mymodule_<id>`).
- **ObjectModel loads eagerly** — the constructor calls `EntityMapper::load()` as soon as an `$id` is given; the only cache is the per-request `Cache::store`, which is wiped once it holds more than 1000 entries. `clearCache()` granular per objek/kelas saat add/update/delete. Jangan instansiasi ObjectModel dalam loop bila bisa batch query.
- **Smarty template cache** — hindari logika berat di template; precompute di hook/controller. Cache fragmen via `$this->display()` bila statis.
- **Hindari cache global yang invalidasi berlebihan** — `Cache::clean('*')` itself is cheap (a regex scan over a static array of at most ~1000 keys); the real cost is that it drops the core's own per-request caches. Targetkan key spesifik.

## Query / database

- **Query dalam loop** (N+1) — paling sering bikin lambat. Deteksi: `Db::getInstance()->...` atau `new ObjectModel(...)` di dalam `foreach` (di-surface oleh `scripts/ps-hotspot-scan.py`). Perbaikan: satu query dengan `IN(...)` / join, atau `PrestaShopCollection` dengan filter.
- **Index** — pastikan kolom yang difilter ada index (cek SQL install module).
- **DbQuery builder** untuk query yang dapat dibaca & aman lintas versi.

## Service container & arsitektur

- **Decorate > override** — untuk menyisipkan caching/logika ke service core, decorate (simpan `.inner`) lebih aman lintas versi daripada override. Lihat version-safe-patterns bagian Services.
- **Hook berat** — hook yang dipanggil di setiap halaman (mis. `displayHeader`) harus ringan; pindahkan kerja berat ke event yang lebih jarang atau cache hasilnya.

## Aset front (JS/CSS)

- Daftarkan aset via `registerJavascript`/`registerStylesheet` (1.7+) dengan prioritas tepat; hindari inline besar.

## Bukti performa per kelas (dipakai gerbang Verifikasi)

Bukti harus semetode dengan baseline — angka runtime dari `ps-perf-probe.py` (file probe dan versi yang sama) atau `scripts/ps-profile-summary.py`, patokan statis dari `scripts/ps-hotspot-scan.py` — dan dibandingkan dengan blok baseline di `<module-path>/.psm-optimize-plan.md`, bukan dari ingatan.

- **Baseline punya angka perf-probe** — jalankan ulang `ps-perf-probe.py` dengan `.psm-perf-probes.json` yang sama di versi yang sama, bandingkan per op dan per alur. Syarat lolos: guard tetap lolos (target masih bekerja), median cold ms atau query op yang dioptimasi turun melewati sebaran min–max baseline-nya, dan tak ada op/alur lain yang naik melewati sebarannya. Selisih di dalam sebaran = tak terbukti membaik, bukan membaik.

- **Baseline punya angka profiler** — ukur ulang dengan profiler yang sama, ringkas via `ps-profile-summary.py` yang sama, bandingkan JSON-nya dengan baseline. Syarat lolos: metrik membaik.
- **Statis, kelas N+1 / hook berat** — jalankan ulang `ps-hotspot-scan.py`. Syarat lolos: jumlah kandidat (query-in-loop / hook berat) turun terhadap baseline.
- **Statis, kelas cache/service/aset** — tak tampak di scan (scan hanya melihat query-in-loop & hook berat). Buktinya: mekanisme terpasang & jalur-pakainya terkonfirmasi dari diff (cache benar di-hit, service ter-decorate, aset ter-defer). Laporkan jujur: "kompatibilitas terverifikasi, mekanisme optimasi terpasang, performa runtime tak terukur (bukan kelas N+1) — perlu profiler untuk angka".
- **Ramping kode (code mati / API usang)** — bukan kelas performa; aturannya di `references/lean-code.md`. Syarat lolos: `ps-dead-code.py` / `ps-deprecated-scan.py` diulang dan item yang diterapkan hilang tanpa kandidat/temuan baru, psm-validate tak mundur. Tak ada klaim performa.
