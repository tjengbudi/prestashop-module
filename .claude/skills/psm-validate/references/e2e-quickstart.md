# QUICKSTART — Lapis 4 (browser E2E) di mesin lain

Panduan menyiapkan & menjalankan **loop TDD Lapis 4 (E2E red→green)** psm-validate di
instalasi baru. Loop E2E ini **murni skrip + Docker + Playwright — TIDAK butuh API key**.
Yang butuh sesi Claude hanya Lapis 3 (adversarial); yang butuh `ANTHROPIC_API_KEY` hanya
harness eval kualitas (`bmad-eval`), **bukan** loop ini.

Semua path di bawah relatif ke folder skill (`.claude/skills/psm-validate/`).

## 1. Prasyarat mesin

```bash
# uv — menjalankan skrip PEP723 (semua ps-*.py)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Docker + compose aktif (flashlight = web-tier saja, butuh DB terpisah;
# skrip membangun DB+flashlight berpasangan otomatis)
docker info && docker compose version

# Browser — image resmi Playwright, sekali per mesin (±1 GB unduhan; Chromium, Firefox, WebKit)
docker pull mcr.microsoft.com/playwright:v1.66.0-noble

# (opsional, hemat waktu first-run) pra-tarik image
docker pull mariadb:lts
# 9.2.1-nginx cukup ditarik bila 9.2 ada di psm_target_versions
for t in 1.7.8.11 8.1.6-nginx 9.1.5-nginx 9.2.1-nginx; do
  docker pull prestashop/prestashop-flashlight:$t
done
```

**Browser jalan di Docker, bukan di host.** Tiap pass engine menyalakan container browsernya
sendiri (`psm-fl-…browser-<engine>-…`: nama unik, port acak khusus loopback, batas memori
`psm_e2e_browser_memory`, default 4g, dan 2 CPU) dan menghapusnya sesudah selesai — sel, versi, dan
sesi yang berbeda jalan serentak tanpa berebut browser. Image belum ada → `browser-unavailable`
beserta perintah `docker pull`-nya; browser host tak pernah dipakai diam-diam. Hanya `--headed` memakai browser host, dan hanya untuk itu
`uv run scripts/ps-e2e-run.py --install-browsers chromium,firefox` diperlukan.

Catatan versi: tag image mengikuti `playwright` yang dikunci di header PEP723 `ps-e2e-run.py`
(`PLAYWRIGHT_VERSION`). Menaikkan versi = ubah header + konstanta bersamaan, lalu tarik image-nya.

## 2. Verifikasi toolchain sebelum menyentuh module

Buktikan skrip + browser + Docker siap tanpa perlu module nyata:

```bash
# unit test (tanpa Docker/browser) — semua assert harus lolos
uv run scripts/tests/test-ps-e2e-run.py

# probe cepat: jalankan atas folder module apa pun, baca JSON-nya
uv run scripts/ps-e2e-run.py <module> --versions 9.1 --browsers chromium,firefox -o e2e-probe.json
```

Baca `e2e-probe.json`:

- `browsers_available: ["chromium","firefox"]` → image browser siap. Kosong → `browser_notes`
  menyebut perintah `docker pull` image browser yang perlu dijalankan.
- top-level `status: "skipped"` + reason Docker → Docker belum aktif.
- per-versi `skipped_image` → image belum ada lokal; tambah `--allow-image-pull` **sekali**
  (interaktif) untuk menariknya, atau pra-tarik seperti langkah 1.

## 3. Loop TDD Lapis 4

**Prinsip:** tulis skenario use-case dulu (merah) → drive → implement module sampai hijau
di Chromium **dan** Firefox.

```bash
# (a) MERAH: tulis spec use-case yang belum diimplement
mkdir -p <module>/tests/e2e
cat > <module>/tests/e2e/configure.json <<'JSON'
{"name":"configure-save","steps":[
  {"action":"goto","area":"bo","path":"/index.php/improve/modules/manage"},
  {"action":"expect_no_fatal"},
  {"action":"goto","area":"fo","path":"/"},
  {"action":"expect_visible","selector":"#mymodule-block"}
]}
JSON

# (b) drive → RED: assertion gagal → temuan → versi FAIL
#     Run LANGSUNG dua engine = satu boot berbagi toko (mode `shared`: satu worker per engine,
#     temuan dikonfirmasi ulang sekuensial; label psm.slots=2; --sequential-browsers =
#     berurutan, 1 slot). Bukti lewat ps-run-layer default mode `isolated`: satu container
#     per (versi, browser), serentak (psm_e2e_browser_mode).
uv run scripts/ps-e2e-run.py <module> --versions 9.1 --browsers chromium,firefox \
  --allow-image-pull -o e2e.json

# (c) implement fitur module, lalu ULANG (b) sampai HIJAU:
#     findings:[] , pass:true , browsers:["chromium","firefox"] di tiap versi target
```

Vonis TDD (via skill `psm-validate` interaktif, atau langsung). Output `-o e2e.json` dari run
langsung di atas **bukan** bukti — agregat hanya membaca histori sel yang ditulis
`ps-run-layer.py` (`<cfg>` = `<psm_reports_dir>/psm-config.json`):

```bash
uv run scripts/ps-plan-layers.py --new-session            # -> <t>
uv run scripts/ps-run-layer.py --layer e2e --module <module-path> --reports-dir <psm_reports_dir> \
  --cells 9.1:chromium --tier 0 --session <t> --config <cfg>
uv run scripts/ps-aggregate.py --reports-dir <psm_reports_dir> --module <module-path> \
  --config <cfg> -o verdict.json
```

`--tier 0` wajib (run TDD = loop perbaikan tier 0; di psm-validate tier selalu `e2e_tier`
plan). Static dibaca dari `<module>-static.json` (atau `--static`); agregat tanpa
`--versions`/`--e2e`/`--tier` (`--e2e` = exit 2). Vonisnya `e2e_cells['9.1']['chromium']` (`state`, `gate_grade`, `reason`,
`findings`); `ready=false` memang diharapkan selama sel lain belum terbukti.

Iterasi **warm** (tanpa boot ulang tiap putaran merah→hijau, CAP-5) hanya lewat `ps-run-layer.py
… --warm` dengan satu sel (psm-validate interaktif memberinya bila plan `e2e_warm: true`), tak
pernah `ps-e2e-run.py --use-warm`/`--keep-warm` langsung — flag itu milik ps-run-layer (lookup,
lease, cek kecocokan). Warm Job ID ada di stderr (`warm: job … + warm job <warm-id>`); keeper
menyala sampai `psm_e2e_warm_ttl` menit menganggur, jadi hentikan begitu selesai:
`uv run scripts/ps-flashlight-run.py --stop-job <warm-id>`. Rekaman warm tak pernah gate-grade —
akhiri dengan run dingin (tanpa `--warm`, yang juga menghentikan keeper sesi itu).

### Format spec skenario (`<module>/tests/e2e/*.json`)

Satu file = satu skenario `{ "name", "description", "requires", "given", "note", "requires_modules", "absent_modules", "steps":[...] }`
(selain `steps` semuanya opsional; `note` — atau `notes` — = komentar bebas; kunci tingkat atas
lain = spec dilewati dgn catatan). Aksi yang didukung:

| action | field | arti |
|---|---|---|
| `goto` | `area` (`fo`\|`bo`), `path` atau `url`, `retries` 0..5 opsional, `status` 100..599 opsional | navigasi; area `bo` konklusif hanya bila login admin sukses; `retries` mengulang HANYA balasan 5xx; `status` = status yang **harus** dibalas (halaman tutup sementara 503, halaman terhapus 404): balasan lain gagal, dan 5xx yang diminta tak lagi temuan — body-nya tetap dinilai `expect_no_fatal` |
| `expect_no_fatal` | — | halaman tanpa PHP fatal / white-screen / HTTP ≥ 500 |
| `expect_visible` | `selector`, `timeout_ms` opsional | elemen tampak; skrip menunggu `load` settle lalu mem-poll sampai batas (engine yang lambat menyelesaikan navigasi tak lagi gagal palsu) |
| `expect_text` | `text` | teks TERLIHAT di halaman — locator teks ter-render, bukan substring HTML (teks yang cuma ada di `<script>`/atribut tak dihitung); skrip menunggu `load` settle dulu |
| `expect_no_text` | `text`, `timeout_ms` opsional | kebalikan `expect_text`: teks TIDAK terlihat, diamati sepanjang batas (default 15 dtk) — teks yang menyusul lewat AJAX tetap tertangkap; perpendek dengan `timeout_ms` bila halaman sudah stabil |
| `expect_attached` | `selector`, `timeout_ms` opsional | elemen ADA di DOM, tak harus terlihat — untuk `<input type="hidden">`, radio/checkbox `:checked` di balik switch HelperForm, penanda login (`a[href*="mylogout"]`); di-poll sampai batas |
| `expect_value` | `selector`, `value` (`""` = harus kosong), `timeout_ms` opsional | properti `.value` input/select/textarea sama dengan `value` (sesudah strip) — satu-satunya cara menegakkan hasil autofill JS atau nilai tersimpan di form BO; `[value="…"]` di selector hanya membaca atribut awal; di-poll sampai batas |
| `expect_html` / `expect_no_html` | `text` | markup MENTAH ada / tak ada di body respons (bukan DOM) — untuk `<link>`/`<script>` aset yang tak punya box layout; konklusif tanpa login BO |
| `expect_absent` | `selector`, `timeout_ms` opsional | kebalikan `expect_visible`: elemen tak terlihat, diamati sepanjang batas (`display:none` dihitung absen) |
| `wait_for_text` | `text`, `timeout_ms` opsional | tunggu teks terlihat (default 15 dtk); dihitung assertion |
| `click` | `selector`, `no_retry` opsional | klik; timeout transien diulang (maks. `INTERACTION_MAX_ATTEMPTS`, tercatat `(coba=N)`) — `no_retry: true` untuk submit yang tak boleh terkirim dua kali |
| `click_optional` | `selector` | klik bila elemen ada, lewati tanpa gagal bila tidak (interstitial yang muncul hanya di sebagian versi, mis. "Invalid security token" BO 1.7/8) |
| `dispatch_click` | `selector` | event `click` di-dispatch langsung ke elemen tanpa hit-testing — untuk kontrol yang dekorasinya menelan pointer (switch Yes/No HelperForm) |
| `click_force` | `selector`, `no_retry` opsional | klik dengan `force=True` (lewati cek actionability) — untuk kontrol yang tertutup overlay/dekorasi |
| `hover` | `selector`, `timeout_ms`/`no_retry` opsional | arahkan pointer (menu/tooltip yang muncul saat hover) |
| `press` | `value` (nama tombol, mis. `Escape`), `selector`/`timeout_ms`/`no_retry` opsional | tekan tombol keyboard — ke elemen bila `selector` diisi, ke halaman bila tidak |
| `fill` | `selector`, `value`, `no_retry` opsional | isi field |
| `select` | `selector`, `value`, `by` (`label`\|`value`\|`index`, default `label`), `no_retry` opsional | pilih opsi `<select>` |
| `php` | `code` | pasang premis di container PS (PHP mentah tanpa `<?php`; exit ≠ 0 = gagal); bukan assertion |
| `expect_no_console_error` | `ignore` opsional (regex) | tak ada error JS/console milik halaman (konklusif → memblok bila ditegakkan). Hanya error dari origin toko yang dinilai — termasuk override module di `/themes/<theme>/modules/` dan error tanpa URL sumber; error dari origin lain (CDN, halaman pembayaran), aset theme/core di `/themes/`, atau aset module **lain** (`/modules/<lain>/`, juga override-nya di theme) disebut jumlahnya tapi tak memblok; `pageerror` dinilai dari URL di stack-nya (diturunkan hanya bila tak satu frame pun milik halaman/module yang diuji); pesan menyebut sumber tiap error yang dinilai, dan nama sumber yang tak dinilai (`module ps_accounts`, `theme`, host pihak ketiga) |
| `reset_console_baseline` (alias `console_error_mark`) | — | mulai hitung error console dari langkah ini |
| `screenshot` | — | ambil screenshot manual (butuh `--screenshot-dir`) |
| `viewport` | `width`, `height` (bilangan bulat, 200..4000) | ubah ukuran halaman untuk uji responsif (mis. 375×812, 820×1000, 1440×900); bukan assertion; berlaku sampai akhir skenario, lalu direset ke ukuran awal untuk skenario berikutnya |
| `expect_no_overflow` | `selector`, `timeout_ms` opsional | tak ada overflow horizontal: `scrollWidth <= clientWidth + 1` pada elemen pertama yang cocok, atau seluruh dokumen bila tanpa selector; di-poll sampai batas waktu; selector yang tak pernah cocok = merah |
| `pointer` | `selector`, `points` (list `[x, y]` persen kotak elemen, -50..150), `press` opsional | kursor sungguhan di titik elemen: satu titik = klik di sana, lebih dari satu = seret dengan tombol ditekan, `press: false` = hanya bergerak (hover di titik itu) — untuk area di atas gambar, gambar bebas, geser carousel. Jaga semua titik di dalam layar: Firefox tak mengirim `pointerup` bila kursor dilepas di luar jendela |
| `upload` | `selector`, `file` (path di dalam folder module; `""` = kosongkan) | isi field file; berkas yang tak ada membuat spec dilewati sebelum boot |
| `expect_no_request` | `text` | sejak `goto` terakhir halaman tak meminta alamat yang memuat teks ini (permintaan worker ikut dihitung) — untuk aset berat yang baru boleh dimuat saat dibutuhkan |

Daftar kanonik = `SUPPORTED_ACTIONS` + `STEP_KEYS` di `scripts/ps-e2e-run.py`; aksi di luar itu
membuat spec **dilewati** (bukan gagal), jadi jalankan `ps-spec-lint.py` sesudah menulis spec.

**Aksi penggerak yang gagal memotong skenario.** Bila `click`/`click_optional`/`dispatch_click`/
`click_force`/`hover`/`press`/`fill`/`select`/`php` gagal, sisa langkah skenario itu tidak
dieksekusi: masing-masing tercatat tak konklusif `dilewati: prasyarat langkah N (<aksi>) gagal`.
Jadi satu langkah yang meleset = satu temuan (akarnya), bukan puluhan temuan turunan yang
masing-masing menunggu timeout. Assertion (`expect_*`, `wait_for_text`) dan `goto` yang gagal
tidak memotong. Konsekuensi untuk penulis spec: skenario yang membuat beberapa data berurutan
(blok A, lalu blok B) harus mengulang penanganan interstitial token sesudah **setiap** `goto` BO
— yang terlewat di data kedua memotong sisa skenario di sana.

**Antar-skenario: halaman ditinggalkan, sesi tidak.** Semua skenario satu engine berbagi satu
halaman. Sebelum `given` skenario yang dibuka dengan `goto` ditanam, runner meninggalkan halaman
skenario sebelumnya (`about:blank`), jadi permintaan telat, layar penuh, atau dialognya tak
terhitung ke skenario ini. Skenario yang langkah pertamanya bukan `goto` memakai halaman yang ia
warisi. Cookie sengaja dibiarkan (rantai `requires` bisa butuh login atau keranjangnya): skenario
yang menyentuh keranjang atau login **dimulai dan diakhiri** sebagai pengunjung baru, `goto`
`/index.php?mylogout=` (`e2e-selectors.md`).

Placeholder yang disubstitusi di `path`/`url`/`text`/`value`: `{mod}` `{fo}` `{bo}` `{browser}`
(`{browser}` = nama engine aktif — pakai untuk nama data unik per-browser; hanya di pass
konfirmasi sesudah run paralel — `rerun-seq` dan fallback login BO — nilainya `<engine>-seq`).

**Yang dihitung sebagai cakupan uji perilaku: aksi `expect_*` saja.** `goto`/`click`/`fill`/
`screenshot` menggerakkan browser tapi tak menyatakan benar/salah — `click` cuma membuktikan
tombolnya ada, bukan hasilnya benar. Spec tanpa satu pun `expect_*` tetap dijalankan (sebuah
`goto` yang kena HTTP ≥ 500 tetap temuan yang memblok) tapi **tak** menaikkan `ready`: vonisnya
sama dengan module yang tak punya spec sama sekali (`e2e_smoke_only`), dan pra-pass
`ps-plan-layers.py` menandainya sebelum container boot. Assertion yang hasilnya tak konklusif
(mis. area `bo` saat login admin gagal) juga tak dihitung.
Spec tak valid (JSON rusak / tanpa `steps` / aksi tak dikenal; nama efektif ganda atau =
`psm-universal-smoke` yang dicadangkan; `requires` tak sah; anggota siklus `requires`; prasyaratnya
dilewati) dilewati dengan catatan, bukan crash.

**Prasyarat `requires`.** List nama skenario (nama efektif: `name`, atau stem file bila `name`
absen) yang menyiapkan state yang dibutuhkan spec ini. Contoh bankwire `checkout-with-bank.json`
(name `bankwire-checkout-with-bank`):

```json
"requires": ["bankwire-bo-activate-indonesia", "bankwire-bo-allow-indonesia-payment",
             "bankwire-checkout-empty-banks-safe"]
```

- **Urutan jalan**: smoke universal dulu, lalu urut topologis atas `requires` yang selalu mengambil
  spec siap dgn nama file terkecil — prasyarat jalan sebelum dependennya walau nama filenya
  sesudahnya; nama file hanya pemutus seri. `requires` hanya mengubah seleksi & urutan: dependen
  yang prasyaratnya gagal tetap jalan dan dinilai seperti biasa.
- **Rerun failed-only** (`ps-run-layer.py --scenarios-from-failed`): di-drive skenario gagal +
  `requires` transitifnya + smoke. Skenario gagal **tanpa** kunci `requires` juga menarik setiap
  spec sah yang nama filenya lebih kecil (beserta prasyaratnya) — aman tapi lebar; `"requires": []`
  = tak butuh apa pun. Aturan kunci-absen itu hanya untuk skenario gagal itu sendiri (prasyarat yang
  tertarik hanya menyumbang `requires` deklarasinya) dan tak mengubah urutan jalan.
- **Selalu tulis kunci ini**, `[]` bila spec-nya mandiri. Dari sini runner tahu spec mana yang boleh
  jalan di container lain (sel yang lama dibagi) dan mana yang perlu diulang sesudah satu spec
  diubah; satu spec tanpa kunci ini menahan semua spec sebelumnya di container yang sama
  (`run-phases.md` > Bagi dan pakai ulang spec E2E). `ps-spec-lint.py` mendaftarnya di
  `e2e.no_requires`.
- **Tak sah** (spec dilewati dgn catatan): bukan list string, menyebut spec yang tak ada atau
  dirinya sendiri, siklus (semua anggotanya), atau prasyaratnya dilewati. `psm-universal-smoke` di
  `requires` sah dan no-op (smoke selalu jalan pertama).

**Module pendamping (`requires_modules` / `absent_modules`).** Module yang bergantung pada
module lain saat runtime (mis. konfirmasi pembayaran yang membaca data `bankwire`) butuh module
itu ADA di container. Daftarkan foldernya di `psm_e2e_extra_modules` (config, dipisah koma,
relatif terhadap root project; root checkout ber-`modules/<nama>` juga diterima) — atau sekali
jalan lewat `--extra-module-path <folder>`. Tiap folder di-mount read-only dan di-install
**sebelum** module yang diuji (juga di keeper warm, sebelum baseline), lalu diverifikasi ke
`ps_module`: console yang bilang sukses padahal module tak terdaftar dihitung gagal.

Satu container hanya bisa mewakili satu dunia, jadi spec menyatakan dunianya:

```json
{"name": "bo-transactions-list", "requires_modules": ["bankwire"], "steps": [...]}
{"name": "bo-transactions-bankwire-gate", "absent_modules": ["bankwire"], "steps": [...]}
```

- `requires_modules`: semua harus benar-benar terpasang, kalau tidak skenario **dilewati**;
  `absent_modules`: satu pun terpasang = dilewati. Spec yang `requires`-nya menunjuk skenario yang
  dilewati ikut dilewati. Yang dilewati tercatat di `skipped_scenarios` (versi & rekaman histori)
  beserta alasannya — tak diuji ≠ lolos, dan tidak masuk `scenario_notes`.
- Dunia kedua (tanpa pendamping, untuk spec `absent_modules`) dijalankan terpisah:
  `--no-extra-modules` ke `--reports-dir` lain. Bukti utama mengikuti config.
- Pendamping ikut kesegaran bukti: source-nya berubah = bukti E2E basi (lihat run-phases.md).
  Install pendamping yang gagal tak menggagalkan versi; skenario yang membutuhkannya dilewati.

**Kondisi awal `given`.** Kadang yang diuji bukan toko bersih, tapi toko SETELAH sesuatu terjadi:
upgrade dari build lama, override yang tertinggal, baris config yang membayangi. `given` menanam
kondisi itu di container PS sebelum langkah browser skenario itu, dengan bentuk yang sama persis
dengan Lapis 5 (satu pemilik aturan, `ps-scenario-run.given_problem`): string = SQL dengan
`{prefix}` (bukan `ps_` yang diketik), `{"sh": "..."}` = perintah shell. Module ada di
`/ps-module-src` (read-only) di dalam container.

```json
{"name": "upgrade-in-place-address-form",
 "given": ["UPDATE `{prefix}module` SET `version` = '2.0.5' WHERE `name` = 'mymod'",
           {"sh": "cp -f /ps-module-src/assets/legacy/X.php.legacy /var/www/html/override/classes/form/X.php"},
           {"sh": "cd /var/www/html && php -d memory_limit=-1 bin/console prestashop:module --no-interaction upgrade mymod 2>&1"},
           {"sh": "if [ -e /var/www/html/override/classes/form/X.php ]; then exit 1; fi"}],
 "steps": [{"action": "goto", "area": "fo", "path": "/index.php?controller=address"},
           {"action": "expect_no_fatal"}]}
```

- Ditanam setiap kali skenario itu dijalankan (per engine, sesudah reset DB antar-engine), jadi
  tiap browser menilai kondisi yang sama. Efeknya TIDAK dibatalkan sesudah skenario: skenario
  berikutnya di engine yang sama melihat toko yang sudah diubah — taruh spec `given` yang merusak
  di akhir urutan, atau pulihkan sendiri di entri terakhirnya.
- Entri pertama yang gagal menghentikan sisanya, dan skenarionya **tak konklusif**, bukan gagal:
  langkah browser-nya tak dijalankan, karena memvonis module di atas kondisi yang tak terbentuk
  melaporkan keadaan yang bukan yang dimaksud. Tanpa eksekutor container (mode manual) juga tak
  konklusif. Beda dengan langkah `php` (gagal = konklusif): `php` adalah premis yang diuji,
  `given` adalah titik awal.
- Tutup `given` dengan entri yang GAGAL bila kondisinya tak terbentuk (`if [ -e ... ]; then exit 1;
  fi`), jangan berharap langkah browser yang menyadarinya.

- **Isi langkah**: tiap aksi hanya menerima kuncinya sendiri (plus `note` = komentar). Kunci
  salah ketik, kunci wajib absen/kosong (`selector`, `text`, `value` select), `area` selain
  `fo`/`bo`, `path` tanpa `/` di depan, `path`+`url` bersamaan, `timeout_ms` bukan bulat >= 1,
  placeholder tak dikenal, atau placeholder di `selector` (tak disubstitusi) = spec dilewati dgn
  catatan.

**Cek sebelum boot.** Sesudah menulis atau mengubah spec (`tests/e2e/` maupun `tests/scenarios/`):
`uv run scripts/ps-spec-lint.py <module-path>` — hitungan detik, tanpa Docker, pemeriksa yang sama
dengan lapisnya. Exit 1 = ada catatan: perbaiki dulu; spec yang dilewati tetap membuat sel E2E bukan
bukti gate-grade, jadi boot dengan catatan terbuka hanya membakar waktu.

Rujukan otoritatif: `uv run scripts/ps-e2e-run.py --help`.

### Pola BO lintas-versi (tanpa ini, skenario configure gagal di 1.7/8)

Katalog selector & route core yang sudah terbukti per versi (BO, checkout FO, jebakan):
`references/e2e-selectors.md`. Pola di bawah adalah contoh pemakaiannya.

Verified vs flashlight `1.7.8.11`/`8.1.6-nginx`/`9.1.4-nginx` (9.1.5 dan 9.2.1 belum diverifikasi ulang): `goto` ke configure legacy
(`index.php?controller=AdminModules&configure={mod}`) memunculkan interstitial
**"Invalid security token"** di 1.7/8 (dismiss: `a.btn-continue`) tapi tidak di 9
(route Symfony langsung render). Skenario menuju configure men-dismiss-nya secara opsional:

```json
{"action":"goto","area":"bo","path":"/index.php?controller=AdminModules&configure={mod}"},
{"action":"expect_no_fatal"},
{"action":"click_optional","selector":"a.btn-continue"},
{"action":"expect_no_fatal"}
```

Module manager (daftar module) is different: the legacy list URL `index.php?controller=AdminModules`
no longer exists on 9.1 ("The controller AdminModules is missing or invalid" — a 200 page without a
fatal, so a scenario stopping there passes without ever loading the module manager). Use the Symfony
route `index.php/improve/modules/manage` (present on 1.7.8, 8.1 and 9.1). Without a token it shows an
"Invalid token" interstitial on every version (legacy `a.btn-continue`; Symfony "I understand the
risk"), so continue past it and assert something the page must contain (verified 2026-11-30):

```json
{"action":"goto","area":"bo","path":"/index.php/improve/modules/manage"},
{"action":"expect_no_fatal"},
{"action":"click_optional","selector":"a.btn-continue, :is(a,button):has-text(\"I understand the risk\")"},
{"action":"expect_no_fatal"},
{"action":"expect_text","text":"<display name of your module>"}
```

Setelah di halaman configure (token sah dari interstitial atau route Symfony), link/tombol
CRUD buatan module bekerja di ketiga versi — asalkan module memakai
`getAdminLink('AdminModules', true, [], ['configure' => $name])` sebagai base link,
bukan pola manual era-1.6.

### Verifikasi visual ("cek web asli" — lihat render seperti user)

Assertion lolos ≠ tampilan benar ≠ tak ada error di browser. Tiga alat, semua **opt-in**:

```bash
# 1) Screenshot per halaman + pada kegagalan (artefak visual untuk dilihat mata)
uv run scripts/ps-e2e-run.py <module> --versions 9.1 --browsers chromium \
  --screenshot-dir ./e2e-shots -o e2e.json
#   -> ./e2e-shots/run-<YYYYMMDD-HHMMSS>/9.1/chromium-<scenario>-*.png ; path juga di JSON
#      (per-versi "screenshots"; top-level "screenshot_dir" = folder run ini). Mode paralel
#      (>= 2 engine) per engine: …/9.1/<engine>/<engine>-<scenario>-*.png, pass konfirmasi di
#      …/9.1/<engine>-seq/ ("screenshots" sel = milik pass yang dihitung). Subfolder
#      per-run: nama file deterministik, jadi tanpa pemisahan ini PNG run lama menumpuk di
#      folder yang sama & bisa terbaca sebagai bukti run sekarang.
#      Retensi: tiap run baru memangkas folder run-* lama, menyisakan 10 terbaru (folder yang
#      disentuh < 24 jam tak pernah dihapus); PSM_E2E_SHOT_RUNS_KEEP=<n> mengubahnya, 0 = semua.
#      Folder run yang di-track git (baseline yang sengaja dikapalkan) tak pernah dihapus.

# 2) Error JS/console: selalu ditangkap (advisory, non-blok) -> field "console_errors" +
#    browser_notes. Untuk menegakkan, taruh {"action":"expect_no_console_error"} di skenario.

# 3) --headed: browser tampil live untuk inspeksi manual langsung (butuh display/GUI)
uv run scripts/ps-e2e-run.py <module> --versions 9.1 --browsers chromium --headed
#   memakai browser HOST: sekali `uv run scripts/ps-e2e-run.py --install-browsers chromium`.
#   opt-in eksplisit; jangan di headless/CI. Tanpa display -> skipped_browser (degrade jujur).
```

### Kanal cacat visual → vonis

Screenshot yang kamu tinjau **tak punya jalan ke vonis** kecuali lewat file lapis
adversarial (`<psm_reports_dir>/<module>-adversarial.json`) — `ps-aggregate.py` tak pernah
melihat gambar. Di psm-validate cacat visual yang kamu yakini masuk dulu ke
`<psm_reports_dir>/<module>-visual-pending.json` (bentuk sama, tiap entri bertanda `session` dan
`source_fingerprint`; tulis lewat `next_commands.visual_save[<ver>:<browser>]` plan — ia mencap
keduanya dari rekaman sel itu dan menegakkan aturan di bawah), lalu wrap-up menggabungkannya ke file adversarial sesudah Lapis 3, SEBELUM
agregat (SKILL.md > Lapis 4). Aturan menulisnya (berlaku untuk kedua file):

- **Tambahkan** ke `findings` yang sudah ada — jangan timpa: di file itu ada temuan keempat
  lensa Lapis 3, dan menimpanya membuang temuan itu diam-diam. Saat digabung ke file
  adversarial, tiap entri dicap `origin: "visual"` (plus `session` & `source_fingerprint`-nya):
  gabungan Lapis 3 berikutnya mempertahankannya selama `source_fingerprint`-nya sama dengan plan
  terakhir, dan membuangnya begitu source berubah (sel ditinjau ulang).
- `severity: "error"` supaya memblok (`warning` tak pernah memblok).
- Pastikan `versions` top-level **memuat versi yang kamu lihat sendiri**. Agregat menandai
  versi di luar cakupan itu tak konklusif dan membuang temuannya — termasuk temuanmu.
- Bentuk esensial ada di poin di atas; `ps-aggregate.py` menegakkan skemanya (pelanggaran = exit 2 berpesan spesifik yang menyebut field yang salah).

## 4. Gotchas

- **Port host dinamis.** `ps-e2e-run.py` memakai **host** dari `psm_flashlight_ps_domain` tapi
  memilih **port bebas per versi, sebelum boot** (port di config + offset versi `major*10+minor` —
  mis. 8017 untuk 1.7.8, 8081 untuk 8.1, 8091 untuk 9.1 — hanya preferensi; jatuh ke
  port ephemeral OS bila terpakai), lalu memakai `host:port` itu untuk `PS_DOMAIN` **dan**
  publish — jadi dua run paralel (atau dua versi serentak lewat `ps-run-layer.py`) tak rebutan
  bind. Host dipertahankan karena PrestaShop membangun URL absolut dari `PS_DOMAIN`; hanya port
  yang mengambang. Port terpilih dicatat di hasil per-versi (`ps_domain`). Karena itu tabrakan
  port sudah jarang; tapi run yang di-kill paksa tetap bisa meninggalkan container/network
  yatim (`psm-fl`). Bersihkan dengan `uv run scripts/ps-flashlight-run.py --cleanup-orphans` — ia hanya
  menghapus yang proses pemiliknya sudah mati (label `psm.owner-pid`), jadi run sesi lain yang
  sedang jalan dilewati, bukan dibunuh; yang dilewati dilaporkan beserta alasannya.
- **URL di temuan bukan alamat yang bisa dikunjungi.** `location` temuan `goto` adalah URL
  penuh dengan port ephemeral run itu, dan containernya sudah dibongkar saat kamu membaca
  laporan — URL itu mengidentifikasi **halaman** yang gagal, bukan tempat untuk dibuka ulang.
  Untuk melihat halamannya lagi, jalankan ulang dengan `--headed` (memilih port baru), jangan
  klik link di laporan.
- **Headless / CI.** Jalankan **tanpa** `--allow-image-pull` (tak akan auto-tarik image) →
  pra-tarik dulu, termasuk image browser (langkah 1).
- **Login BO.** Default flashlight `admin@prestashop.com` / `prestashop`, folder `admin-dev`
  (override: `--admin-email` / `--admin-password` / `--admin-path`). Login gagal → assertion
  area BO ditandai tak konklusif (tak memblok), assertion FO tetap konklusif.
- **Login BO flaky di cold-container 1.7.8/8.1.** POST+redirect kadang tak selesai saat
  container dingin — skrip sudah warm-up BO sebelum men-drive dan me-retry login sekali;
  bila tetap gagal, langkah BO jatuh ke inconclusive (jujur) → ulangi run, container hangat stabil.
- **DB bersama antar-browser** (hanya mode `shared` dan run langsung `ps-e2e-run.py` >= 2
  engine; default ps-run-layer `isolated` memberi tiap browser container/DB sendiri).
  Browser-browser berbagi satu container/DB per versi. Mode paralel maju lockstep per skenario (step k+1 baru mulai setelah semua engine selesai step k)
  dan pass konfirmasi/fallback sekuensial mulai dari reset ke snapshot, jadi perubahan satu
  skenario tak bocor ke step sebelumnya engine lain — tapi **di dalam satu step** engine-engine
  menjalankan skenario yang sama atas DB yang sama (skenario FO-only bahkan serentak), jadi
  skenario yang membuat data tetap bisa menghasilkan duplikat. Beri nama data ber-placeholder
  `{browser}` supaya unik per-engine, atau assertion yang toleran duplikat.
- **Jangan percaya `overall pass` saja.** Cek: (1) run penuh: `scenario_sources` memuat semua
  skenario yang diharapkan — tanpa spec authored, `e2e_smoke_only` true & `ready` jatuh (hanya
  terbukti "shop tak rusak"); run `--scenarios` hanya mendaftar spec yang di-drive; (2)
  `scenario_notes` kosong (isi = spec dilewati: aksi tak dikenal/JSON rusak, nama ganda atau
  dicadangkan (`psm-universal-smoke`), `requires` tak sah, siklus `requires`, prasyarat dilewati —
  `ps-plan-layers.py` menandainya sebelum container boot); (3) pisahkan `findings`
  konklusif vs `inconclusive` (login BO gagal → langkah BO inconclusive, bukan lolos).
- **Config keys.** `psm_e2e_enabled` (false → lewati Lapis 4) & `psm_e2e_browsers` di
  `[modules.psm]` pada `{project-root}/_bmad/custom/config.toml`; default kanonik dari resolver. Base URL memakai
  **host** `psm_flashlight_ps_domain`; portnya cuma preferensi — port final dipilih dinamis
  per sesi (bebas-bind), dan `PS_DOMAIN` & publish memakai `host:port` yang sama.
- **Dependensi bmod-psm.** Resolver config dijalankan saat aktivasi dari
  `_bmad/psm/scripts/resolve-psm-config.py`, yang dipasang `/bmad setup psm` dari
  `bmod-psm`. Resolver absen → skill lanjut dengan
  default kanonik skrip dan mencatatnya di ringkasan.
