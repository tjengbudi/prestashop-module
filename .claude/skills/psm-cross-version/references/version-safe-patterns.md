# Pola Version-Safe Module PrestaShop (1.7.x / 8.x / 9.x)

Katalog pola konkret untuk membuat satu codebase module jalan di ketiga versi
mayor sekaligus. Sumber: devdocs.prestashop-project.org (core-updates 8.0/9.0,
concepts hooks/services/doctrine/composer), validator.prestashop.com.

Prinsip: **deteksi versi saat runtime, pilih jalur aman.** Jangan pakai API yang
hilang di versi target tanpa cabang. Aturan pelanggaran konkret (kelas/hook/dep
yang dihapus) ada di ruleset skill psm-validate (`<skills-dir>/psm-validate/assets/ps-rules.json`)
— pakai itu untuk deteksi, file ini untuk *perbaikannya*.

Core traps that are **identical on every version** (methods that never existed, upserts without a
unique index on `ps_configuration`, `getRow()`/`getValue()` with `LIMIT`, `FOR UPDATE` on a row that
does not exist yet) live in `core-api-traps.md` in this folder — read it before writing a core API
call or any claim/lock logic.

## Deteksi versi (fondasi semua pola)

Cabangkan runtime dengan `version_compare(_PS_VERSION_, '8.0.0', '>=')` —
`_PS_VERSION_` tersedia sejak module di-load; pakai `'9.0.0'` untuk jalur PS9
spesifik. Bungkus dalam helper privat (mis. `isPs8Plus()`) agar cabang konsisten
dan terbaca, bukan pengecekan versi tersebar tak beraturan.

## composer.json & autoload

- WAJIB `"config": {"prepend-autoloader": false}` — kalau true, dependency module
  override core dan merusak PrestaShop.
- `require.php`: set serendah versi target terendah yang didukung (mis. `>=7.2`
  bila masih dukung 1.7.x lawas; PS9 butuh PHP 8.1 — pisahkan lewat compliancy).
- PSR-4 map ke `src/`. Build rilis: `composer dump-autoload -o --no-dev`,
  sertakan `vendor/`, jangan sertakan dev-deps.
- Sertakan `index.php` stub di tiap folder module (persyaratan keamanan,
  diperiksa Validator & ps-static-scan).
- `ps_versions_compliancy` di constructor main file (WAJIB, divalidasi Validator):
  ```php
  $this->ps_versions_compliancy = ['min' => '1.7.0.0', 'max' => _PS_VERSION_];
  ```

## Dependency yang dihapus core di PS9 (bundle atau ganti)

- `guzzlehttp/guzzle` → Symfony HTTP Client, atau bundle guzzle di vendor module.
- `swiftmailer/swiftmailer` → Symfony Mailer (`Mail::send` core tetap aman lintas versi untuk email module sederhana — prefer ini bila cukup).
- `league/tactician-bundle` → Symfony Messenger.
- Anotasi `PrestaShopBundle\Security` & `sensio/framework-extra-bundle` → atribut Symfony 6.4 native.
- Pola aman: jika butuh HTTP client lintas versi, deteksi & pilih, atau bundle satu lib di module dan pakai itu konsisten.

## Hooks

- Registrasi tetap sama lintas versi: `$this->registerHook('displayHeader')` di `install()`; method `hookDisplayHeader(array $params)`.
- Hook legacy yang DIHAPUS di PS9 (login admin, produk legacy: `actionAdminLoginControllerBefore`, `actionAdminProductsController*`, dll) → daftarkan hook pengganti modern **dengan cabang versi**:
  ```php
  public function install() {
      $hooks = ['displayHeader', 'actionFrontControllerSetMedia'];
      if (version_compare(_PS_VERSION_, '9.0.0', '>=')) {
          $hooks[] = 'actionBackOfficeLoginForm'; // pengganti PS9
      } else {
          $hooks[] = 'actionAdminLoginControllerBefore'; // legacy
      }
      foreach ($hooks as $h) { $this->registerHook($h); }
  }
  ```
- Implementasikan KEDUA method hook (legacy & modern) bila perlu; yang tak terdaftar di suatu versi cukup tak dipanggil.
- Jangan daftarkan hook tanpa mengimplementasi method-nya (PS8+ dev mode lempar exception).
- Jangan daftarkan kode **baru** di nama hook alias (deprecated PS8). Registrasi lama di nama alias tetap HIDUP — core memanggil module yang terdaftar di alias hook yang dieksekusi — jadi jangan menghapusnya sebelum handler-nya pindah ke hook kanonik; lihat `core-api-traps.md` §4.

## Controllers

- **Front controller** (`ModuleFrontController`) aman lintas versi — prefer untuk logika front.
- **Admin**: legacy `ModuleAdminController` (`controllers/admin/`) masih jalan di 1.7/8/9 untuk module — paling portable. Symfony controller butuh service + routing yml dan berubah signifikan di PS9 (`FrameworkBundleAdminController` deprecated → `PrestaShopAdminController`).
- Pola aman cross-version: tetap di `ModuleAdminController` / `getContent()` legacy config kecuali butuh fitur modern. Jangan override method legacy controller core (`initContent`/`run`) — putus di PS9 untuk halaman termigrasi.

## Templates

- **Smarty (.tpl)** lewat `$this->display(__FILE__, 'views/templates/hook/x.tpl')` aman lintas versi untuk output hook module — prefer ini.
- Twig hanya untuk controller Symfony modern. Hindari mencampur kecuali perlu.
- Escape variabel Smarty: `{$var|escape:'html':'UTF-8'}` (Validator error bila tak di-escape sejak v5.14.1); `{$var nofilter}` bila memang sengaja mentah.
- Jangan pakai `_PS_SMARTY_DIR_` (dihapus PS8). Jangan hardcode nama theme (Validator error PS9.1+ — lihat bagian minor di bawah).

## Persistence (data)

- **ObjectModel** aman SEMUA versi (1.7/8/9) — pilihan default untuk maksimal kompatibilitas. Definisikan `$definition`, buat tabel via SQL di `install()`.
- **Doctrine** hanya untuk target ≥1.7.6 dan konteks modern. Entity di `src/Entity/`, tabel TETAP dibuat via SQL (jangan pakai doctrine schema tool — bikin FK tak kompatibel). Akses: `$this->container->get('doctrine.orm.entity_manager')`.
- Pola aman: bila module sederhana, pakai ObjectModel. Bila butuh ORM & target tak menyertakan 1.7 lawas, Doctrine boleh — tapi tetap satu jalur, jangan campur untuk entity yang sama.
- `Db::getInstance()` + `DbQuery` aman lintas versi untuk query langsung.

## Services / Dependency Injection

- Akses service core berbeda antar versi & konteks. Untuk portabilitas, pakai
  `prestashop/module-lib-service-container` (library resmi) — akses service seragam lintas versi.
- Definisi service module: `config/services.yml` (Symfony), `config/admin/services.yml` & `config/front/services.yml` (legacy container per konteks + Doctrine). Wildcard resource WAJIB exclude `index.php` — stub keamanan itu bukan kelas service; Symfony error saat import resource ("Expected to find class … in file … index.php").
- Override service core berisiko lintas versi (nama service berubah). Prefer **decorate** daripada override; pakai sehemat mungkin.
- `Context` singleton dipecah jadi service di PS9 (`EmployeeContext`, `ShopContext`, dll). Untuk baca masih aman via `Context::getContext()` lintas versi; untuk tulis auth gunakan jalur modern di PS9 (cabang versi).

## Konstanta / API yang dihapus (ganti lintas versi)

- `Tools::jsonEncode/jsonDecode` (dihapus PS8) → `json_encode/json_decode` native.
- `Attribute` (PS8) → `ProductAttribute`.
- `Validate::isPasswd` (PS8) → `isPlaintextPassword`/`isHashedPassword`.
- `PrestaShopAutoload` (PS9) → composer autoload + `prestashop/autoload`.
- `PS_LEGACY_IMAGES`, `PS_HIGHT_DPI` (PS9) → hapus.
- Untuk API yang berbeda total antar versi, sediakan shim privat di module yang mencabangkan implementasi.
- File yang **dibuang atau diganti nama** saat porting tetap tinggal di toko yang memasang rilis lama → skrip upgrade pembersih (`references/upgrade-cleanup.md`).

## Batas versi MINOR: 9.0 vs 9.1

Prinsip "cabangkan per major" tak cukup di sini: **theme, bukan nomor versi, yang menentukan** apa yang tersedia. Hummingbird jadi default instalasi baru 9.1, sementara toko yang di-upgrade dari 9.0 tetap Classic — jadi dua toko 9.1 bisa berperilaku beda. Jangan pakai `version_compare(_PS_VERSION_, '9.1', '>=')` untuk memutuskan hal-hal theme; tanyakan theme-nya.

- **Nama theme jangan di-hardcode** (`/themes/classic/…`): resolve lewat `Context::getContext()->shop->theme_name` atau `_THEME_DIR_`. `Theme::getDefaultTheme()` tak lagi mengembalikan `"classic"` di 9.1.
- **`displaySearch` dihapus di Hummingbird** (deprecated 9.1). Jangan andalkan; sediakan jalur tanpa hook itu.
- **`$HOOK_DISPLAYORDERDETAIL` → `displayOrderDetail`** untuk 9.1+.
- **Bootstrap 4.0.0-alpha.5 → 5.3.3** di Hummingbird: `.no-gutters`→`.g-0`, `.ml-*/.mr-*`→`.ms-*/.me-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.badge-*`→`.bg-*`, `.sr-only`→`.visually-hidden`, `data-toggle`→`data-bs-toggle`. Template yang menargetkan Hummingbird wajib direview, bukan diterjemahkan buta.
- **jQuery deprecated** di Hummingbird (hilang di PS10) → Vanilla JS + Bootstrap 5 native.

Deteksi Lapis 1 untuk poin-poin ini ada sebagai aturan `affects: ["9.1"]` di ruleset psm-validate — tapi hanya menyala bila `--versions` menyebut minor-nya (`9.1`, bukan `9`). Sisanya (layout Bootstrap 5, perilaku runtime Hummingbird) hanya terbukti di Lapis 2/4 dengan image 9.1.
