# Pola Version-Safe Module PrestaShop (1.7.x / 8.x / 9.x)

Katalog pola konkret untuk membuat satu codebase module jalan di ketiga versi
mayor sekaligus. Sumber: devdocs.prestashop-project.org (core-updates 8.0/9.0,
concepts hooks/services/doctrine/composer), validator.prestashop.com. Corrected
2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees.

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
- `require.php`: as low as the lowest supported target — 1.7.8 runs on PHP 7.1.3–7.4,
  PS9 needs PHP 8.1 (split through compliancy). A Composer platform requirement of `>=7.2`
  makes `platform_check.php` fatal on a PHP 7.1 shop as soon as the module autoloader is
  included: set `config.platform.php` to the lowest supported PHP (detail: KB
  `tech/distribution-quality.md`).
- PSR-4 map ke `src/`. Build rilis: `composer dump-autoload -o --no-dev`,
  sertakan `vendor/`, jangan sertakan dev-deps.
- Sertakan `index.php` stub di tiap folder module (persyaratan keamanan,
  diperiksa Validator & ps-static-scan).
- `ps_versions_compliancy` di constructor main file (WAJIB, divalidasi Validator):
  ```php
  $this->ps_versions_compliancy = ['min' => '1.7.0.0', 'max' => _PS_VERSION_];
  ```

## Dependency yang dihapus core di PS9 (bundle atau ganti)

- `guzzlehttp/guzzle` → never rely on the core's copy on any target: v5.3 on 1.7.8, v7 on 8.1 (incompatible APIs), absent on 9. Use cURL / `Tools::file_get_contents()`, or bundle a scoped client in the module's vendor (KB `tech/webservice-api.md`).
- `swiftmailer/swiftmailer` → Symfony Mailer (`Mail::send` core tetap aman lintas versi untuk email module sederhana — prefer ini bila cukup).
- `league/tactician-bundle` → Symfony Messenger. A CQRS handler tagged only `tactician.handler` is silently unregistered on 9; to run on all three put both tags on the service: `{ name: tactician.handler, command: Vendor\Cmd }` and `{ name: messenger.message_handler, handles: Vendor\Cmd, method: handle }`.
- `PrestaShopBundle\Security\Annotation`: the method-level `@AdminSecurity` docblock is still honoured at 9.1 (a deprecation) — keep it in a cross-version Symfony controller; `@DemoRestricted` / `@ModuleActivated` no longer exist at 9.1 — drop them. `sensio/framework-extra-bundle` (`@Route`, `@Template`, `@ParamConverter`) is gone in 9 and PHP 8 attributes are unusable on the PHP 7 targets → YAML routing (`config/routes.yml`) plus an explicit `$this->render()`.
- Pola aman: jika butuh HTTP client lintas versi, deteksi & pilih, atau bundle satu lib di module dan pakai itu konsisten.

## Hooks

- Registrasi tetap sama lintas versi: `$this->registerHook('displayHeader')` di `install()`; method `hookDisplayHeader(array $params)`.
- Hooks REMOVED in 9 — admin login (`actionAdminLoginControllerBefore`, `…LoginBefore`, `…LoginAfter`, `…ForgotBefore`, `…ForgotAfter`, `…ResetBefore`, `…ResetAfter`) and `actionAdminProductsController*` — are registered only where they still fire, **behind a version branch**:
  ```php
  public function install() {
      $hooks = ['displayHeader', 'actionFrontControllerSetMedia'];
      if (version_compare(_PS_VERSION_, '9.0.0', '<')) {
          $hooks[] = 'actionAdminLoginControllerLoginAfter'; // fired on 1.7.8 / 8.1 only
      }
      foreach ($hooks as $h) { $this->registerHook($h); }
  }
  ```
- Keep the handler method of every registered hook in the class, and check equivalence before pairing a removed hook with a 9 one: `actionBackOfficeLoginForm` / `actionEmployeeRequestPasswordResetForm` (9) are form-builder hooks (param `form_builder`), not login events — no core hook on 9.1 equals `actionAdminLoginControllerLoginAfter`; hooking the authentication itself needs Symfony security events (9 only). The generic `actionAdmin<Action>Before/After` and `action<ControllerClass><Action>Before/After` hooks still fire at 9.1 for every remaining legacy controller. The static scan recognises the guard: a registration inside `if (version_compare(_PS_VERSION_, '9.0.0', '<'))` is reported for a 9 target as a `guarded` warning, not an error, and so is the handler method when every registration of that hook is guarded. An unguarded registration stays an error.
- Do not register a hook without implementing its method: on 8.1 / 9.1 in dev mode registration throws (modules implementing `WidgetInterface` are exempt), in production it is a logged warning; 1.7.8 is silent.
- Jangan daftarkan kode **baru** di nama hook alias (deprecated PS8). Registrasi lama di nama alias tetap HIDUP — core memanggil module yang terdaftar di alias hook yang dieksekusi — jadi jangan menghapusnya sebelum handler-nya pindah ke hook kanonik; lihat `core-api-traps.md` §4.

## Controllers

- **Front controller** (`ModuleFrontController`) aman lintas versi — prefer untuk logika front.
- **Admin**: legacy `ModuleAdminController` (`controllers/admin/`) masih jalan di 1.7/8/9 untuk module — paling portable. Symfony controller butuh service + routing yml dan berubah signifikan di PS9 — `FrameworkBundleAdminController` is deprecated in 9 but is the only base class present on all three (`PrestaShopAdminController` exists only at 9.1; at 9.1 the old base class has no constructor, so never call `parent::__construct()`).
- Pola aman cross-version: tetap di `ModuleAdminController` / `getContent()` legacy config kecuali butuh fitur modern. In 9 every legacy BO controller — core or a module's `ModuleAdminController` — is run by Symfony (`LegacyController`): `init()` → `setMedia()` → `postProcess()` → `initContent()` → template fetch (or `displayAjax*()`). `run()`, `checkAccess()`, `initHeader()`, `initFooter()` and `display()` are not called, output echoed in `postProcess()` is captured and prepended, and many layout Smarty variables are gone. Put logic in `init()`, `postProcess()`, `initContent()`, `ajaxProcess*()`/`displayAjax*()` and `renderForm()/renderList()` only. Access is decided by Symfony: `isGranted(<create|read|update|delete>, <controller name>)` for a controller bound to a tab; a custom `viewAccess()` is consulted only for read actions of controllers that also override `getTabSlug()`, and a controller without a tab is treated as public (detail: KB `tech/back-office.md`).
- `$this->l()` inside an admin controller is fatal on 9 (`AdminController::l()` / `ModuleAdminController::l()` removed) → `$this->module->l('Text', 'AdminMyController')` or `$this->trans('Text', [], 'Modules.Mymodule.Admin')`.

## Templates

- **Smarty (.tpl)** lewat `$this->display(__FILE__, 'views/templates/hook/x.tpl')` aman lintas versi untuk output hook module — prefer ini.
- Twig hanya untuk controller Symfony modern. Hindari mencampur kecuali perlu.
- Escape variabel Smarty: `{$var|escape:'html':'UTF-8'}` (Validator error bila tak di-escape sejak v5.14.1); `{$var nofilter}` bila memang sengaja mentah.
- Jangan pakai `_PS_SMARTY_DIR_` (dihapus PS8). Jangan hardcode nama theme (Validator error PS9.1+ — lihat bagian minor di bawah).

## Persistence (data)

- **ObjectModel** aman SEMUA versi (1.7/8/9) — pilihan default untuk maksimal kompatibilitas. Definisikan `$definition`, buat tabel via SQL di `install()`.
- **Doctrine** hanya untuk target ≥1.7.6 dan konteks modern. Entity di `src/Entity/`, tabel TETAP dibuat via SQL (jangan pakai doctrine schema tool — bikin FK tak kompatibel). Akses: `$this->container->get('doctrine.orm.entity_manager')`. Entity mapping must stay docblock annotations on all three (core maps module entities with Doctrine's `AnnotationDriver` only, 9.1 included — no PHP 8 attributes). DBAL has no common fetch API (2.9 / 2.13 / 3.9): `method_exists($conn, 'fetchAllAssociative') ? $conn->fetchAllAssociative($sql, $p) : $conn->fetchAll($sql, $p)`, or simply `Db::getInstance()->executeS()`.
- Pola aman: bila module sederhana, pakai ObjectModel. Bila butuh ORM & target tak menyertakan 1.7 lawas, Doctrine boleh — tapi tetap satu jalur, jangan campur untuk entity yang sama.
- `Db::getInstance()` + `DbQuery` aman lintas versi untuk query langsung.

## Services / Dependency Injection

- Akses service core berbeda antar versi & konteks. Untuk portabilitas, pakai
  `prestashop/module-lib-service-container` (library resmi) — akses service seragam lintas versi.
- Module service files: the back office (Symfony kernel container) loads `config/services.yml` **and** `config/admin/services.yml` on all three; the front office (light legacy container) loads **only** `config/front/services.yml` — `config/services.yml` is not loaded there on any version, and `ContainerBuilder::getContainer('admin')` throws on all three. On 9 the experimental front kernel loads `config/services.yml` + `config/front/services.yml` (detail: KB `tech/symfony-modern.md`). Wildcard resource WAJIB exclude `index.php` — stub keamanan itu bukan kelas service; Symfony error saat import resource ("Expected to find class … in file … index.php"). Symfony 3.4 (1.7.8) accepts `exclude` only as a single glob string — the list form fails there; explicit service definitions are the safest.
- Override service core berisiko lintas versi (nama service berubah). Prefer **decorate** daripada override; pakai sehemat mungkin.
- `Context` singleton dipecah jadi service di PS9 (`EmployeeContext`, `ShopContext`, dll). Untuk baca masih aman via `Context::getContext()` lintas versi; untuk tulis auth gunakan jalur modern di PS9 (cabang versi).

## Konstanta / API yang dihapus (ganti lintas versi)

- `Tools::jsonEncode/jsonDecode` (dihapus PS8) → `json_encode/json_decode` native.
- `Attribute` exists only on 1.7.8, `ProductAttribute` only on 8.1/9.1 — pick at runtime: `$attrClass = class_exists('ProductAttribute') ? 'ProductAttribute' : 'Attribute'; $attr = new $attrClass($id);` (static calls: `$attrClass::method()`); never type-hint either class.
- `Validate::isPasswd` (gone in 8) and `Validate::isPlaintextPassword` / `isPasswdAdmin` (gone in 9) → `method_exists('Validate', 'isAcceptablePasswordLength') ? Validate::isAcceptablePasswordLength($p) : Validate::isPlaintextPassword($p)` (the first branch runs on 8.1 and 9.1, the second on 1.7.8). `Validate::isHashedPassword` exists on all three. `PasswordPolicyConfiguration` (8.1+) only holds the policy settings.
- `PrestaShopAutoload` (global class, removed in 9; already a deprecated wrapper around `prestashop/autoload` at 8.1) → the module's own composer autoload. `Tools::generateIndex()` exists on 1.7.8 / 8.1 and is gone at 9.1.
- `Controller::ajaxDie()` (protected method, 1.7.8 & 8.1; gone in 9) → `$this->ajaxRender(json_encode($data)); exit;` — `ajaxRender()` exists on all three. `JsonResponse` is only for Symfony controllers.
- `Translate::getAdminTranslation` (gone in 9) → `$this->trans('Text', [], 'Modules.Mymodule.Admin')` (2nd argument is the placeholder array, 3rd the domain). `trans()` output is HTML-escaped on 8.1, only partly on 1.7.8 (the translated text, not the placeholder values) and **raw on 9** — escape placeholder values yourself and escape in the template; never rely on `trans()` for escaping.
- `Tools::displayPrice()` / `displayNumber()` (gone in 9) → `Tools::getContextLocale($this->context)->formatPrice($amount, $currency->iso_code)` / `->formatNumber($n)`, assigned to the template as a ready string (the Smarty function `{displayPrice}` is registered for back-office templates only, on all three). `Order::getOrderByCartId()` (gone in 9) → `Order::getIdByCartId()`.
- Full removal lists for 8 and 9, each with the replacement that exists on all three: KB `tech/breaking-changes-8.md` and `tech/breaking-changes-9.md`.
- `PS_LEGACY_IMAGES`, `PS_HIGHT_DPI` (PS9) → hapus.
- Untuk API yang berbeda total antar versi, sediakan shim privat di module yang mencabangkan implementasi.
- File yang **dibuang atau diganti nama** saat porting tetap tinggal di toko yang memasang rilis lama → skrip upgrade pembersih (`references/upgrade-cleanup.md`).

## Batas versi MINOR: 9.0 vs 9.1

Prinsip "cabangkan per major" tak cukup di sini: **theme, bukan nomor versi, yang menentukan** apa yang tersedia. Hummingbird jadi default instalasi baru 9.1, sementara toko yang di-upgrade dari 9.0 tetap Classic — jadi dua toko 9.1 bisa berperilaku beda. Jangan pakai `version_compare(_PS_VERSION_, '9.1', '>=')` untuk memutuskan hal-hal theme; tanyakan theme-nya.

- **Never hard-code a theme name** (`/themes/classic/…`) and never use `Theme::getDefaultTheme()` / `_PS_DEFAULT_THEME_NAME_` to find the current theme: the method exists only in 9.1 (namespaced core class) and returns the installation default (`hummingbird`), not the active theme. Read the active theme with `Context::getContext()->shop->theme_name` (public property on 1.7.8 / 8.1 / 9.1), `$context->shop->theme->getName()`, or the constants `_THEME_NAME_` / `_PS_THEME_DIR_` / `_THEME_DIR_`.
- **`displaySearch` is never rendered by Hummingbird** — it is not deprecated in core (only Classic's 404 page calls it); the Validator flags it for 9.1+. Jangan andalkan; sediakan jalur tanpa hook itu.
- **`displayOrderDetail`** is the hook name on every version. Classic prints the controller-assigned `$HOOK_DISPLAYORDERDETAIL`; Hummingbird calls the hook from the template without `order`, so there the handler runs twice per page: `$order = isset($params['order']) ? $params['order'] : new Order((int) Tools::getValue('id_order'));`, check the customer owns it, no side effects. Only template overrides are affected by the variable.
- **Bootstrap 4.0.0-alpha.5 → 5.3.3** di Hummingbird: `.no-gutters`→`.g-0`, `.ml-*/.mr-*`→`.ms-*/.me-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.badge-*`→`.bg-*`, `.sr-only`→`.visually-hidden`, `data-toggle`→`data-bs-toggle`. Template yang menargetkan Hummingbird wajib direview, bukan diterjemahkan buta.
- **jQuery deprecated** di Hummingbird (hilang di PS10) → Vanilla JS + Bootstrap 5 native.

Deteksi Lapis 1 untuk poin-poin ini ada sebagai aturan `affects: ["9.1"]` di ruleset psm-validate — tapi hanya menyala bila `--versions` menyebut minor-nya (`9.1`, bukan `9`). Sisanya (layout Bootstrap 5, perilaku runtime Hummingbird) hanya terbukti di Lapis 2/4 dengan image 9.1.
