# Breaking Changes PrestaShop 9.x

Hal yang pecah saat module 1.7/8 dibawa ke PS9. Symfony 6.4, PHP 8.1 minimum. Diseed 2026-06-29 dari riset devdocs (core-updates 9.0) + ruleset psm-validate. **Audited 2026-07-08, corrected 2026-12-23:** the pinned target is **9.1.4**; a newer 9.1.5 build exists (flashlight tag `9.1.5-nginx`), and an API documented "since 9.1.5" (`Theme::isCompatibleWithFramework`) is absent from 9.1.4. The 9.1.x section is below.

## Dependency dihapus dari core (bundle sendiri atau ganti)
- `guzzlehttp/guzzle` → Symfony HTTP Client, atau bundle guzzle di vendor module.
- `swiftmailer/swiftmailer` → Symfony Mailer (atau `Mail::send` core bila cukup).
- `league/tactician-bundle` → Symfony Messenger.
- `sensio/framework-extra-bundle` (`@Route`, `@Template`, `@ParamConverter`) → gone in 9. PHP 8 attributes are unusable on the PHP 7 targets, so the cross-version form is YAML routing (`config/routes.yml`) plus an explicit `$this->render()`. → [[symfony-modern]]
- `PrestaShopBundle\Security\Annotation`: the method-level `@AdminSecurity` docblock is still honoured at 9.1 (a deprecation); `Annotation\DemoRestricted` and `Annotation\ModuleActivated` no longer exist at 9.1. Attributes are unusable on the PHP 7 targets, so a cross-version Symfony controller keeps the method-level `@AdminSecurity` docblock and drops `@DemoRestricted` / `@ModuleActivated`.

## Kelas / Method
- `PrestaShopAutoload` (global class) → removed in 9; at 8.1 it is already a deprecated wrapper and core itself uses `prestashop/autoload` (`config/autoload.php`). `Tools::generateIndex()` exists on 1.7.8 / 8.1 and is gone at 9.1. Rely on the module's own composer autoload.
- `FrameworkBundleAdminController` → deprecated in 9, removed in 10. `PrestaShopAdminController` exists only at 9.1, so a controller shared by all three keeps extending `FrameworkBundleAdminController` (present on all three); at 9.1 it has no constructor — never call `parent::__construct()`. → [[symfony-modern]]
- Legacy back-office controllers — core ones **and** a module's own `ModuleAdminController` — are run by Symfony in 9 (`PrestaShopBundle\Controller\Admin\LegacyController`): `init()` → `setMedia()` → `postProcess()` → `initContent()` → template fetch (or `displayAjax*()`). `run()`, `checkAccess()`, `initHeader()`, `initFooter()` and `display()` are never called, output echoed in `postProcess()` is captured and prepended, and many layout Smarty variables are gone → put logic only in `init()`, `postProcess()`, `initContent()`, `ajaxProcess*()` / `displayAjax*()` and `renderForm()` / `renderList()`. Access rules: section 2026-12-23 below. → [[back-office]]
- `Context` singleton dipecah jadi service (`EmployeeContext`, `ShopContext`, dll). Baca masih aman via `Context::getContext()`; tulis auth pakai jalur modern.

## Konstanta / Variabel
- `PS_LEGACY_IMAGES`, `PS_HIGHT_DPI` → dihapus, fitur tidak ada lagi.

## Hooks dihapus
- Admin login (removed in 9): `actionAdminLoginControllerBefore`, `…LoginBefore`, `…LoginAfter`, `…ForgotBefore`, `…ForgotAfter`, `…ResetBefore`, `…ResetAfter`. Kept: `actionAdminLoginControllerSetMedia`, `displayAdminLogin`. New in 9: `actionBackOfficeLoginForm`, `actionEmployeeRequestPasswordResetForm` (param `form_builder`) — they modify the form only and no core hook on 9.1 equals `actionAdminLoginControllerLoginAfter`; to hook the authentication itself use Symfony security events.
- Product legacy: `actionAdminProductsController*` never fires in 9 (controller deleted). The generic `actionAdmin{Activate,Deactivate,Delete,Sort,…}{Before,After}` and `action<ControllerClass><Action>{Before,After}` hooks are still dispatched by `AdminController::postProcess()` at 9.1 for every remaining legacy controller — they are dead only for the product page.
- `displaySearch` → not deprecated in core (still called by Classic's 404 page at 9.1); it is simply never rendered by Hummingbird. The Validator flags it for 9.1+.

## Smarty / Template
- Hard-coded nama theme → error Validator PS9.1+.
- `displayOrderDetail` is rendered differently by Classic and Hummingbird at 9.1 → 9.1.x section below.

## Breaking changes 9.1.x (minor, tetap jaga BC dengan 9.0)
Diaudit 2026-07-08 dari devdocs core-updates/9.1. 9.1 janji backward-compatible dgn 9.0; breaking hanya bila perlu.

- **PHP 8.5 didukung** (rekomendasi baru); 8.1–8.4 tetap jalan. `require.php` module tak wajib naik.
- **Theme name:** never hard-code it, and never use `Theme::getDefaultTheme()` / `_PS_DEFAULT_THEME_NAME_` to find the current theme — the method exists only in 9.1 (namespaced core class `PrestaShop\PrestaShop\Core\Addon\Theme\Theme`; there is no global `Theme` class) and returns the installation default (`hummingbird`), not the active theme. Read the active theme with `Context::getContext()->shop->theme_name` (public property on 1.7.8 / 8.1 / 9.1), `$context->shop->theme->getName()`, or the constants `_THEME_NAME_` / `_PS_THEME_DIR_` / `_THEME_DIR_`. → [[theme-integration]]
- **D3 & NVD3 di-update** → bila module bikin widget/chart dashboard pakai lib ini, uji ulang.
- **Hummingbird jadi default theme instalasi baru 9.1** (upgrade dari 9.0 tetap pakai theme lama). Bikin compatibility break vs Classic:
  - `displaySearch` **dihapus** di Hummingbird (dulu inject ps_searchbar ke 404, konflik duplikat). → jangan andalkan.
  - `displayOrderDetail` is the hook name on every version (`OrderDetailController` runs `Hook::exec('displayOrderDetail', ['order' => $order])` on all three). Classic prints the controller-assigned `$HOOK_DISPLAYORDERDETAIL`; Hummingbird calls `{hook h='displayOrderDetail'}` from the template **without** `order`. On Hummingbird the handler therefore runs twice per page and only the parameter-less call is printed → `$order = isset($params['order']) ? $params['order'] : new Order((int) Tools::getValue('id_order'));`, check that the customer owns it, and keep the handler free of side effects. The variable itself matters only to theme-template overrides.
  - **Bootstrap 4.0.0-alpha.5 → 5.3.3** di Hummingbird: kelas .tpl/css berubah masif (`.no-gutters`→`.g-0`, `.ml-*/.mr-*`→`.ms-*/.me-*`, `.custom-control`→`.form-check`, `.btn-block`→`.d-grid`, `.badge-*`→`.bg-*`, `.sr-only`→`.visually-hidden`, `data-toggle`→`data-bs-toggle`, dst). Template yg target Hummingbird wajib direview.
  - **jQuery deprecated** di Hummingbird, dihapus di PS10. Dorong Vanilla JS + Bootstrap 5 native.
  - **JS selector** non-standar pindah ke data attribute `data-ps-ref/action/target` (progresif).
- **Sistem diskon baru** & **multi-shipment** (order dipecah multi-carrier) → di balik **feature flag, default OFF**, masih WIP. Pakai cart rules di bawahnya tapi arsitektur & UI berubah; module yg sentuh diskon/promo & shipment/carrier siap-siap adaptasi. Dokumentasi dev menyusul.
- **Skema DB berubah** (dukung multi-shipment & diskon baru) → lihat `9.1.0.sql`.
- Build asset: **Node.js 20.19.5** default.

## Hook baru 9.1.x
Detail per-fungsi → [[hooks]].
- `actionModuleEnable` / `actionModuleDisable` / `actionModuleUpgradeAfter` — lifecycle module.
- `actionConfigurationUpdateValueBefore` — sebelum `Configuration::updateValue()`.
- `displayModalContent` (Hummingbird) — inject konten ke container modal.

## CLI baru 9.1.x
- `bin/console prestashop:thumbnails:regenerate` — regen thumbnail produk (batch, cocok cron).
- `bin/console prestashop:search:index` — rebuild index pencarian (cron / setelah import massal).
- `bin/console prestashop:translation:export-module <module>` — export a module's translations to XLF (9.1+).

Lihat juga [[breaking-changes-8]], [[cross-version-patterns]], [[validator-rules]], [[services-di]], [[hooks]].

Sumber: devdocs.prestashop-project.org/9/modules/core-updates/9.0 & /9.1, validator.prestashop.com/changelog (v5.10–5.14.13). Audit 2026-07-08; corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees, the tag `composer.lock` files and the install schema of each tag.

## Verified additions 2026-11-18 `[core]`

Verified inside the pinned flashlight images (1.7.8.11 / 8.1.6-nginx / 9.1.4-nginx); this section only adds or corrects what is above.
- **`Validate` purge is wider than documented:** `isPlaintextPassword`, `isAnything`, `isPasswd` and `isPasswdAdmin` all exist at 1.7.8.11 (all but `isPasswd` also at 8.1.6) and all four are absent at 9.1.4. Still at 9.1.4: `isHashedPassword` (on all three) and `isAcceptablePasswordLength` / `isAcceptablePasswordScore` (8.1+). Portable check: `method_exists('Validate', 'isAcceptablePasswordLength') ? Validate::isAcceptablePasswordLength($p) : Validate::isPlaintextPassword($p)`. `PrestaShop\PrestaShop\Core\Security\PasswordPolicyConfiguration` (`src/Core/Security/PasswordPolicyConfiguration.php`) and the BO form type `PasswordPolicyType` already exist at 8.1; they only hold the policy settings and validate nothing. → [[breaking-changes-8]], [[security]]
- **`HookDispatcherAwareTrait` removed in 9** (present 1.7.8 & 8.1) — line 16 covers `Context`, not this; see [[hooks]] for the 9.1 `src/Core/Hook/` listing.
- **`Controller::ajaxDie()` and `Translate::getAdminTranslation` removed in 9** (both present 1.7.8 & 8.1) — not in any rule before 2026-11-18. `ajaxDie()` is a protected controller method, not a global function → `$this->ajaxRender(json_encode($data)); exit;` (`ajaxRender()` exists on all three); with it the hooks `actionAjaxDieBefore` and `actionBeforeAjaxDie<Controller><Method>` stop being executed in 9. `getAdminTranslation` → `$this->trans('Text', [], 'Modules.Mymodule.Admin')`. → [[validator-rules]], [[translations]]
- **Dependency list corrections (line 6-10) from `vendor/` on the images:** `pear/archive_tar` is present at 1.7.8 & 8.1 and **gone at 9.1.4** — a real 9 break, now a rule. `soundasleep/html2text` appears in the 9.0 upgrade notes but `vendor/soundasleep/html2text` is **present at 9.1.4** — do not treat it as removed. `Symfony\Component\Inflector\` and `Symfony\Component\Workflow\` ship inside the `symfony/symfony` monolith on 1.7.8 (3.4) and 8.1 (4.4) and are gone in 9 — a 9-only break. `notifier`, `rate-limiter`, `semaphore`, `uid` were never available on any target. Other monolith components that vanish in 9: `Symfony\Component\Debug\` (→ ErrorHandler), `Ldap`, `Security\Guard`.
- **Runtime floors, measured:** `1.7.8.11` image runs PHP 7.4, `8.1.6-nginx` runs PHP 8.1, `9.1.4-nginx` runs PHP 8.5 — line 33's "PHP 8.5 didukung" confirmed. 1.7.8 itself supports PHP 7.1.3–7.4 (core `composer.json` requires `^7.1.3`), so shared module code must parse on PHP 7.1.

## Corrections and additions 2026-12-23 `[core]`

Breaking changes missing from the lists above, each verified in the 1.7.8.11 / 8.1.6 / 9.1.4 source trees unless tagged `[docs]`. Format: what changed → the pattern that is safe on all three.

### 8.1 → 9.0: back office and container
- **Access to a legacy BO controller is decided by Symfony** — `isGranted(<create|read|update|delete>, <controller name>)` for a controller bound to a tab; a custom `viewAccess()` is consulted only for read actions of controllers that also override `getTabSlug()`; a controller without a tab is treated as public → give every module admin controller a tab (it carries the permission) and do not rely on `viewAccess()` / `checkAccess()`. → [[back-office]], [[security]]
- **`$this->l()` in an admin controller is fatal** — `AdminController::l()` / `ModuleAdminController::l()` exist at 1.7.8 / 8.1 and are gone at 9.1 (only `Module::l()` and `ModuleFrontController::l()` remain) → `$this->module->l('Text', 'AdminMyController')` or `$this->trans('Text', [], 'Modules.Mymodule.Admin')`. → [[translations]]
- **Admin tokens** — at 9.1 `Tools::getAdminToken()` / `getAdminTokenLite()` return the single Symfony session CSRF token for every controller (1.7.8 / 8.1: a hash per controller and employee) → build admin URLs with `getAdminLink()` and never compare a token with a hand-computed hash. → [[back-office]]
- **Module configuration page** — at 9.1 `getContent()` is gated only by any read/create/update/delete right on `ADMINMODULESSF_` (1.7.8 / 8.1: edit right plus the module's `configure` permission) → for a sensitive write check `$this->getPermission('configure')` yourself (method on all three). → [[security]]
- **Disabled modules are still wired** — 9.1 loads services, routes and Doctrine mappings of every *installed* module, disabled ones included (`LoadServicesFromModulesPass`, `YamlModuleLoader`); 1.7.8 / 8.1 load active modules only → a broken `services.yml` breaks the container even while the module is disabled, and a service must not assume its module is enabled. → [[symfony-modern]]
- **`Module::get()`** — returns `false` without a container at 1.7.8 / 8.1 and `null` at 9.1 (`get(string $serviceName): ?object`); `get('twig')` is deprecated in 9 for the 9-only `getTwig()` → test with `!$service`, never `=== false`. → [[services-di]]
- **CQRS handlers** — the `tactician.handler` tag is dead in 9 (339 / 390 such tags in core YAML at 1.7.8 / 8.1, none at 9.1); 9.1 registers handlers through the tag `messenger.message_handler` (`handles`, `method`). The bus ids `prestashop.core.command_bus` / `prestashop.core.query_bus` are unchanged. A handler tagged only for Tactician is silently unregistered on 9 → put both tags on the service: `{ name: tactician.handler, command: Vendor\Cmd }` and `{ name: messenger.message_handler, handles: Vendor\Cmd, method: handle }`. → [[symfony-modern]]
- devdocs 9.0 lists the service `prestashop.module.manager` as removed; it is still defined at 9.1.4 (`src/PrestaShopBundle/Resources/config/services/core/module.yml`).

### 8.1 → 9.0: translations, mail, direct file access
- **`trans()` no longer escapes** — `Module::trans()` output is HTML-escaped at 8.1, only partly at 1.7.8 (the translated text, not the placeholder values) and raw at 9.1 (XSS-relevant) → escape placeholder values yourself (`htmlspecialchars`) and escape in the template; never rely on `trans()` for escaping. → [[translations]], [[security]]
- **Mail** — `Mail::send()` and `actionEmailSendBefore` exist on all three, but `actionMailAlterMessageBeforeSend` passes a `Swift_Message` at 1.7.8 / 8.1 and a `Symfony\Component\Mime\Email` at 9.1, and SMTP "SSL" encryption no longer exists in 9 `[docs]` → branch on `$params['message'] instanceof \Symfony\Component\Mime\Email`. → [[mail]]
- **Direct access to files under `modules/` is denied (Apache)** — `modules/.htaccess` at 9.1 denies `.php`, `.log`, `.txt`, `.lock`, `.json`, `.yml`, `.yaml`, `.tpl`, `.twig`, `config.xml`, `config_<iso>.xml` (1.7.8: `.tpl` only; 8.1: `.tpl`, `.twig`, `config*.xml`). `modules/<m>/ajax.php`, `cron.php`, callback scripts and static `.json` / `.txt` files fetched by front JS stop working → every entry point is a `ModuleFrontController` (`index.php?fc=module&module=…&controller=…`), and data for JS goes through `Media::addJsDef()` or a controller. The file is Apache-only: an nginx test image does not reproduce the denial. → [[cron-cli-integrations]], [[security]]

### 8.1 → 9.0: removed methods (present 1.7.8 and 8.1, absent 9.1)
- `Tools`: `displayPrice`, `displayNumber` (→ `Tools::getContextLocale($context)->formatPrice($amount, $isoCode)` / `->formatNumber($n)`, assigned to the template as a ready string; the Smarty function `{displayPrice}` is registered for back-office templates only — `config/smartyadmin.config.inc.php`, all three), `encrypt`, `encryptIV` (→ `Tools::hash()` / `hashIV()`), `link_rewrite` (→ `Tools::str2url()`), `redirectLink` (→ `Tools::redirect()`), `generateIndex`, `stripslashes`, `safePostVars`, `getDescriptionClean`, `getBytes`, `arrayReplaceRecursive`, `isBright`, `getBrightness`, `cleanNonUnicodeSupport`, `replaceByAbsoluteURL`.
- `Order`: `getOrderByCartId()` (→ `Order::getIdByCartId()` — very common in payment modules), `getDiscounts()` (→ `getCartRules()`), `addDiscount()` (→ `addCartRule()`), `getInvoice()`, `getOrderIdsByStatus()`, `getOrdersIdInvoiceByDate()`.
- Cart / product / price: `Cart::containsProduct()`, `simulateCarriersOutput()`, `getDeliveryAddressesWithoutCarriers()`; `Product::addProductAttribute()`, `updateProductAttribute()`, `addStockMvt()`, `getStockMvts()`; `StockAvailable::dependsOnStock()`, `setProductDependsOnStock()`; `SpecificPrice::setPriorities()`; `Currency::getConversationRate()`.
- Controllers / assets: `Controller::addJquery()`, `FrontController::useMobileTheme()`, `addColorsToProductList()`, `Media::cccCss()` / `cccJS()` / `minifyCSS()` / `packJS()` / `deferScript()`; classes `FileUploader`, `QqUploadedFileForm`, `QqUploadedFileXhr`; file `js/validate.js`.
- Misc: `Translate::smartyPostProcessTranslation()`, `ppTags()`; `Tab::getClassName()`; `ObjectModel::getValidationRules()`, `getTranslationsFields()`; `Customer::validateController()`; `Module::isEnabledForMobileDevices()`, `displayFlags()`.

Every replacement named above exists on 1.7.8, 8.1 and 9.1. → [[orders-cart-pricing]], [[payment-modules]]

### 8.1 → 9.0: removed constants, configuration keys, columns
- Constants defined at 8.1 and not at 9.1: `_PS_PROD_IMG_DIR_` (→ `_PS_IMG_DIR_ . 'p/'`, the same value on all three; the new name `_PS_PRODUCT_IMG_DIR_` is missing at 1.7.8), `_PS_PRICE_COMPUTE_PRECISION_`, `_PS_PRICE_DISPLAY_PRECISION_` (→ `Context::getContext()->getComputingPrecision()`), `_CAN_LOAD_FILES_`, `_PS_JQUERY_VERSION_`, `_PS_MAGIC_QUOTES_GPC_`, `MIN_PASSWD_LENGTH`, `_PS_SMARTY_CACHING_TYPE_`, `_PS_SMARTY_CONSOLE_*`, `PS_PRODUCT_TAX`, `PS_STATE_TAX`, `PS_BOTH_TAX`, `ALL_CARRIERS`, `CARRIERS_MODULE`, `PS_CARRIERS_ONLY`.
- Configuration key `PS_SSL_ENABLED_EVERYWHERE`: read by core at 1.7.8 / 8.1, unused at 9.1 → `Configuration::get('PS_SSL_ENABLED')` / `Tools::usingSecureMode()`.
- `meta_keywords`: gone from the `Product`, `Category`, `Meta` definitions and from every `*_lang` table of the 9.1 install schema → reading or writing it fails on 9; branch on the version or on `property_exists($object, 'meta_keywords')`.

### 8.1 → 9.0: libraries
- **Doctrine DBAL 2 → 3** (2.9 / 2.13 / 3.9 on 1.7.8 / 8.1 / 9.1) — `$connection->fetchAll()` / `fetchAssoc()` / `fetchColumn()` and `QueryBuilder::execute()` are gone at 9.1; `fetchAllAssociative()` / `fetchOne()` do not exist in DBAL 2.9 → prefer `Db::getInstance()->executeS()`; if DBAL is required, `method_exists($conn, 'fetchAllAssociative') ? $conn->fetchAllAssociative($sql, $p) : $conn->fetchAll($sql, $p)`. → [[persistence]], [[objectmodel-db]]
- **Back-office jQuery** — `js/jquery/` holds jQuery 3.4.1 plus the `jquery.live-polyfill` and `jquery.browser` shims at 1.7.8 / 8.1, and jQuery 3.7.1 + jquery-migrate 3.4.0 without the shims at 9.1 → `$.fn.live`, `$.browser` and other pre-1.9 APIs die in the 9 back office; use `.on()` and feature detection. → [[back-office]]

### 8.1 → 9.0: product and cart model
- Customization quantity moved to `cart_product` (`Cart::_updateCustomizationQuantity()` is gone — verified); `[docs]`: multi-address delivery removed (`id_address_delivery` on `cart_product` / `customization` no longer meaningful), `Product::getProductsProperties()` no longer returns `features`, `attribute_price`, `cover_image_id`, advanced-stock remnants removed, `ean13` → `gtin` in CQRS objects. → [[orders-cart-pricing]]
- `actionProductAdd` is fired at 9.1.4 only by `src/Adapter/Product/Update/ProductDuplicator.php` (duplication), not on plain creation; at 1.7.8 / 8.1 the legacy product controller also fires it → do not use it as "product created"; `actionObjectProductAddAfter` fires on every version. → [[hooks-reference]]

### 9.0 → 9.1
- **Legacy DB connection options are shifted from 9.1.0** `[measured 2026-12-23 on 9.1.4]` — `DbPDO` merges its PDO options with `array_merge()`, which renumbers the attribute keys (`classes/db/DbPDO.php`; same code in every release from 9.1.0 to 9.2.2 as read on 2026-12-24, not in 9.0.x). Two effects: a failing statement returns `false` silently in production mode (8.1 throws `PrestaShopException`), and **stacked statements are accepted** (`Db::execute('DO 1; DO 2')` succeeds although `_PS_ALLOW_MULTI_STATEMENTS_QUERIES_` is `false`) → handle both `false` and an exception after every write, send one statement per call anyway, and treat any SQL injection on 9.1 as read-write. → [[objectmodel-db]], [[security]]
- **No framework-detection API on 9.1.4** — `Theme::isCompatibleWithFramework()` is documented "since 9.1.5" and is absent from 9.1.4 → decide Bootstrap 4 vs 5 markup from `$context->shop->theme_name`, a `theme.yml` read or `method_exists()`, never from `_PS_VERSION_`. → [[theme-integration]]
- **Hummingbird JS** — at 9.1.4 it still loads jQuery 3.7.1 through `themes/core.js` but exposes no `window.bootstrap` → module JS must not call the theme's Bootstrap object. → [[theme-integration]]
- **`ps_configuration.value`** is `text` at 1.7.8 / 8.1 and `MEDIUMTEXT` at 9.1 → a value above 65,535 bytes is truncated on the older targets; keep large payloads in the module's own table. → [[configuration-context]]
- **New 9.1 tables:** `shipment`, `shipment_product`, `cart_rule_type`, `cart_rule_type_lang`, `cart_rule_compatible_types`, `module_history`, `mutation`. Feature-flag names of the two WIP features: `improved_shipment`, `discount` (`src/Core/FeatureFlag/FeatureFlagSettings.php`).
