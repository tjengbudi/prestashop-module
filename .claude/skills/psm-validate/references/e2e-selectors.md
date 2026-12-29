# Katalog selector & route core lintas versi (Lapis 4)

Fakta halaman PrestaShop **core** yang sudah terbukti untuk spec E2E — dipakai saat menulis
sub-seksi Penerimaan (`<skills-dir>/psm-develop/references/acceptance.md`, pegangan selector
nomor 2) dan saat memperbaiki kegagalan kelas `spec` (`failure-routing.md`). Selector milik
module sendiri tak dicatat di sini: module yang memegangnya.

**Sumber bukti** kecuali disebut lain: spec E2E bankwire (`modules/bankwire/tests/e2e/`), lulus
dingin skenario penuh di keenam sel `1.7.8.11` / `8.1.6-nginx` / `9.1.4-nginx` × chromium /
firefox, 2026-11-30 (34 assertion authored, tanpa `scenario_notes`). Fixture flashlight: admin
`admin@prestashop.com` / `prestashop`, folder BO `admin-dev`. **Theme fixture berbeda per versi**
(terukur 2026-12-24): `1.7.8.11` dan `8.1.6-nginx` hanya membawa Classic; toko `9.1.4-nginx`
berjalan di **Hummingbird** (Classic ikut terpasang tapi tak aktif). Baris **pasti** di bawah
lulus di ketiganya, jadi berlaku untuk kedua theme; selector FO lain yang disalin dari bukti
Classic saja dicek dulu terhadap `themes/hummingbird/templates/` image 9.1.

Tingkat bukti tiap baris:
- **pasti** — langkah wajib (`goto`, `click`, `fill`, `select`, `expect_*`) yang lulus di ketiga
  versi;
- **salah satu** — pasangan `click_optional` yang tiap versinya cocok minimal satu (dibuktikan
  langkah wajib sesudahnya), tapi pemetaan per versinya belum dicatat;
- **(belum terverifikasi)** — perlakukan sebagai asumsi (`acceptance.md`).

## BO — interstitial token

Tanpa token sah, BO menampilkan halaman konfirmasi sebelum controller jalan. Lewati selalu
dengan `click_optional` sesudah `goto` BO, lalu `expect_no_fatal`:

| Halaman | 1.7.8 | 8.1 | 9.1 | Bukti |
|---|---|---|---|---|
| Controller legacy (`index.php?controller=Admin…`) | `a.btn-continue` | `a.btn-continue` | tak muncul di configure module | pasti |
| Module manager Symfony (`/index.php/improve/modules/manage`) | `a.btn-continue` | `a.btn-continue` | tombol "I understand the risk" | pasti |
| Halaman "security compromised" | `#security-compromised-page a.btn-outline-danger` | | | salah satu (versi belum dicatat) |

Selector gabungan yang aman di ketiga versi:
`a.btn-continue, :is(a,button):has-text("I understand the risk")`.

## BO — route & elemen

| Kebutuhan | Route / selector | Bukti |
|---|---|---|
| Module manager (daftar) | `/index.php/improve/modules/manage` — **bukan** `?controller=AdminModules` (tak ada di 9.1: halaman 200 tanpa fatal, skenario lolos palsu) | pasti |
| Halaman configure module | `/index.php?controller=AdminModules&configure={mod}` + interstitial di atas | pasti |
| Link/tombol CRUD buatan module di configure | bekerja di ketiga versi bila module memakai `getAdminLink('AdminModules', true, [], ['configure' => $name])` sebagai base link | pasti |
| Edit negara | `/index.php?controller=AdminCountries&id_country=<id>&updatecountry` (Indonesia = 110 di fixture) | pasti |
| Aktifkan negara | `#active_on:not(:checked)` atau `#country_is_enabled_1:not(:checked)` | salah satu |
| Simpan negara | `button[name=submitAddcountry]` atau `#save-button` | salah satu |
| Payment > Preferences | `/index.php?controller=AdminPaymentPreferences` | pasti |
| Simpan pembatasan negara payment | `#form-country-restrictions-save-button` | pasti |
| Centang kolom satu module di tabel negara | `.card:has(#form-country-restrictions-save-button) a.js-multiple-choice-table-select-column:has-text('<nama tampilan module>')` | pasti |
| Login BO | ditangani harness (`#submit_login`, field `email`/`passwd`) — spec tak perlu login | pasti |

## FO — keranjang & checkout tamu (Classic di 1.7.8/8.1, Hummingbird di 9.1)

| Kebutuhan | Route / selector | Bukti |
|---|---|---|
| Masukkan produk ke keranjang | `/index.php?controller=cart&add=1&id_product=<id>&qty=1` (12 = produk virtual di fixture: tanpa langkah pengiriman) | pasti |
| Halaman checkout | `/index.php?controller=order` | pasti |
| Data tamu | `input[name=firstname]`, `input[name=lastname]`, `input[name=email]` (pakai `{browser}` di email) | pasti |
| Persetujuan privasi/GDPR | `input[name=customer_privacy]`, `input[name=psgdpr]` (`click_optional`) | salah satu |
| Lanjut dari data tamu | `button[data-link-action=register-new-customer]` | pasti |
| Negara & provinsi | `select[name=id_country]:visible`, `select[name=id_state]:visible` — `select` lewat label ("Indonesia", "Jakarta") | pasti |
| Alamat | `input[name=address1]`, `input[name=city]`, `input[name=postcode]`, `input[name=phone]` | pasti |
| Lanjut dari alamat | `button[name=confirm-addresses]` | pasti |
| Pilih opsi pembayaran | `label:has-text('<teks opsi>')` | pasti |
| Syarat & ketentuan | `input[name='conditions_to_approve[cgv]']:visible`, `input[name='conditions_to_approve[terms-and-conditions]']:visible` (`click_optional`) | salah satu |
| Pesan | `button:has-text('place order')` | pasti |
| Halaman konfirmasi | `wait_for_text` dgn `timeout_ms` 30000 atas teks milik module | pasti |
| Mulai sebagai pengunjung, apa pun yang jalan sebelumnya | `goto` `/index.php?mylogout=` sebagai langkah FO pertama (core `FrontController::init()` → `Customer::mylogout()`, ada di ketiga versi) | pasti (chromium saja, 2026-12-24) |
| Munculkan kolom password di form data diri checkout (buat akun saat checkout) | `click_optional` `input[name=password-form__check]` sebelum `fill` — Hummingbird menyembunyikan kolomnya sampai checkbox "Create an account" dicentang; Classic tak punya checkbox itu dan langsung menampilkan kolomnya | salah satu (chromium saja, 2026-12-24) |
| Buat akun saat checkout | `fill` `input[name=password]:visible` (nilai panjang campuran, untuk kebijakan password 8.1 dan 9.1); sesi akunnya bertahan melewati halaman konfirmasi, jadi `/index.php?controller=history` memuat order-nya | pasti (chromium saja, 2026-12-24) |

## Jebakan yang sudah terbukti

- **Negara alamat ditebak dari bahasa browser** (`PS_DETECT_COUNTRY=1` di ketiga fixture):
  firefox bisa mendarat di United States yang mewajibkan provinsi lain. Aktifkan negara yang
  dipakai lewat BO dan pilih eksplisit di form.
- **Daftar negara per module payment diisi saat install** dari negara yang aktif waktu itu
  (fixture: FR/GB/US). Negara yang diaktifkan sesudahnya harus dicentang di Payment >
  Preferences, else opsi pembayaran tak muncul.
- **Body respons POST tak tertangkap**: buktikan simpan BO dengan memuat ulang halamannya, bukan
  dari respons submit.
- **Satu DB untuk semua browser** dalam satu versi: data yang dibuat skenario memakai `{browser}`.
- **Satu sesi browser untuk semua spec satu sel.** Runner membuat satu konteks browser per engine
  dan memakainya untuk seluruh spec: login, keranjang dan alamat tersimpan dari spec sebelumnya
  masih ada. Checkout yang berhenti sebelum halaman konfirmasi meninggalkan tamunya di sesi, dan
  checkout berikutnya lalu menampilkan daftar alamat, bukan form alamat. Spec yang *Given*-nya
  "tamu" atau "pengunjung" logout dulu (baris `mylogout` di atas), bukan mengandalkan halaman
  terakhir spec sebelumnya.
- **Spec yang jalan tepat sebelum spec-mu ditentukan nama file, bukan `requires`.** `requires`
  hanya menjamin spec yang disebut sudah jalan lebih dulu; spec siap lain bernama file lebih kecil
  jalan di antaranya dan sesinya ikut terbawa — dan bila sel dibagi ke beberapa container, spec
  tetangganya berganti. Jangan mengandalkan tetangga.
- **`expect_text` sesudah submit/redirect**: dahului dengan `expect_visible` atas elemen penanda,
  atau pakai `wait_for_text`.

## Fakta baru dari project

Selector/route core yang baru terbukti di project lain dicatat di
`{project-root}/_bmad/psm/memory/tech/e2e-selectors.md` (bentuk tabel sama, plus versi × image tag,
tanggal, dan spec yang membuktikannya) — sesudah perbaikan kelas `spec` yang sel-nya lalu lulus
dingin skenario penuh. File itu dibaca bersama katalog ini; yang bertentangan dengan katalog ini
dilaporkan ke Budi, tak ditimpa diam-diam.
