# Breaking Changes PrestaShop 8.x

Hal yang pecah saat module 1.7 dibawa ke PS8. Diseed 2026-06-29 dari riset devdocs (core-updates 8.0) + ruleset psm-validate.

## Kelas / Method dihapus
- `Tools::jsonEncode` / `Tools::jsonDecode` → `json_encode` / `json_decode` native.
- `Tools::addonsRequest` → dihapus, integrasi addons lama tak didukung.
- Class `Attribute` exists only on 1.7.8, `ProductAttribute` only on 8.1/9.1 (no autoloader alias in either direction) — pick at runtime: `$attrClass = class_exists('ProductAttribute') ? 'ProductAttribute' : 'Attribute'; $attr = new $attrClass($id);` (static calls: `$attrClass::method()`); never type-hint either class.
- `HookDispatcher` → dihapus (deprecated sejak 1.7.5). Pakai `Hook::exec` / dispatchHook Symfony.
- `Validate::isPasswd` (gone in 8) and `Validate::isPlaintextPassword` / `isPasswdAdmin` (gone in 9) → `method_exists('Validate', 'isAcceptablePasswordLength') ? Validate::isAcceptablePasswordLength($p) : Validate::isPlaintextPassword($p)` (the first branch runs on 8.1 and 9.1, the second on 1.7.8). `Validate::isHashedPassword` exists on all three. `PasswordPolicyConfiguration` (8.1+) only holds the policy settings.
- Hook alias API (`Hook::getHookAliasList`, `Hook::getRetroHookName`) → removed in 8 (present 1.7.8, absent 8.1 and 9.1): a fatal error, not a notice. Use canonical hook names.

## Konstanta dihapus
- `_PS_SMARTY_DIR_`, `_PS_TCPDF_PATH_`, `_PS_SWIFT_DIR_`, `_PS_PEAR_XML_PARSER_PATH_`, `_PS_TAASC_PATH_`, `_PS_HOST_MODE_` (all defined under `config/` at 1.7.8, none at 8.1 / 9.1) → drop them, use the modern service/path. `_PS_TCPDF_DIR_` was never defined on any version.

## Perilaku
- Dev mode: daftar hook tanpa implementasi method-nya → exception (bukan diam).
- A module *registered* on a hook alias name keeps working on 8.1 and 9.1; `Hook::exec()` raises `E_USER_DEPRECATED` for it at every execution (1.7.8: no notice). The notice is masked unless `_PS_DISPLAY_COMPATIBILITY_WARNING_` is true.

Lihat juga [[breaking-changes-9]], [[cross-version-patterns]], [[validator-rules]].

Sumber: devdocs.prestashop-project.org/8/modules (core-updates 8.0 / 8.1), validator.prestashop.com/changelog. Corrected 2026-12-23 against the 1.7.8.11 / 8.1.6 / 9.1.4 core source trees and the tag `composer.lock` files.

## Verified additions 2026-11-18 `[core]`

Verified inside the pinned flashlight images (1.7.8.11 / 8.1.6-nginx); adds to and corrects the list above.
- Line 9 is over-broad: the class deleted in 8.0 is `PrestaShopBundle\Service\Hook\HookDispatcher`. `PrestaShop\PrestaShop\Core\Hook\HookDispatcher` and its interface still exist at 9.1.4, so the bare name is not a break. `cls-hookdispatcher` was narrowed accordingly. → [[validator-rules]]
- Password helpers in `Validate`: 1.7.8 = `isPasswd`, `isPlaintextPassword`, `isHashedPassword`, `isPasswdAdmin`; 8.1 = `isPlaintextPassword`, `isHashedPassword`, `isPasswdAdmin` + new `isAcceptablePasswordLength`, `isAcceptablePasswordScore`; 9.1 = `isHashedPassword`, `isAcceptablePasswordLength`, `isAcceptablePasswordScore`. Only `isHashedPassword` is on all three; the portable check is on line 10. → [[security]]
- Lines 11 and 18 are two different things: the alias *API* (`getHookAliasList`, `getRetroHookName`) is removed in 8 (zero matches at 8.1.6 and 9.1.4) — an error class. A *registration* on an alias name keeps working on 8.1 and 9.1 and triggers `E_USER_DEPRECATED` at every execution. → [[hooks-reference]]
- `Validate::isAnything` also disappears — but only in 9 (present at 8.1.6).
- `vendor/` at 8.1.6 still ships `pear/archive_tar` and `soundasleep/html2text`. `swiftmailer/swiftmailer`, `league/tactician-bundle` and `sensio/framework-extra-bundle` are present at 1.7.8.11 and 8.1.6-nginx and absent at 9.1.4 — 8→9 breaks, which is why their rules affect only `9`. `guzzlehttp/guzzle` is also absent at 9.1.4, but it is not the same library on the two older targets (5.3.4 at 1.7.8.11, 7.5.0 at 8.1.6), so code written against the core's Guzzle is not portable even between 1.7.8 and 8.1.
- 1.7→8 is also a dependency break: Guzzle 5.3 → 7.x (incompatible API: `GuzzleHttp\Message\*`, `Stream\*`, subscribers and `->json()` are gone), Symfony 3.4 → 4.4, Twig 1 → 3, Smarty 3.1 → 4.3, Doctrine ORM 2.7 → 2.12 and DBAL 2.9 → 2.13; `csa/guzzle-bundle` and the Guzzle 5 satellites disappear. A module must never rely on the core's Guzzle on any target: v5 on 1.7.8, v7 on 8.1, absent on 9.
- `_PS_TCPDF_PATH_` is defined at 1.7.8 only (`config/defines.inc.php`) and documented as removed in 8.0; `_PS_TCPDF_DIR_` is defined under `config/` on none of the three, so it is not a 1.7→8 break.
- The `8.1.6-nginx` image runs PHP 8.1.

## Corrections and additions 2026-12-23 `[core]`

Breaking changes 1.7.8 → 8.0 / 8.1 missing from the lists above, each verified in the 1.7.8.11 / 8.1.6 / 9.1.4 source trees (dependencies: tag `composer.lock`). Format: what changed → the pattern that is safe on all three.

### Dependencies and framework
- **Core HTTP client** — Guzzle 5.3 (1.7.8) → 7.x (8.1) → absent (9). Never call the core's Guzzle: use cURL or `Tools::file_get_contents()`, or bundle a scoped client. → [[webservice-api]]
- **Symfony 3.4 → 4.4** — services that are neither public nor injected are removed from the container; the `Bundle:Controller:action` and `bundle:path:file.html.twig` notations are rejected → inject what you need (or declare it `public: true`), write routes as `Class::method` and Twig paths as `@Modules/<name>/…`. → [[symfony-modern]]
- **Smarty 3.1 → 4.3, modifier whitelist** (`config/smarty.config.inc.php`) — the only PHP functions registered as modifiers at 1.7.8 are `json_encode`, `json_decode`, `boolval`; 8.1 registers 27 more (`intval`, `floatval`, `strval`, `trim`, `implode`, `explode`, `in_array`, `str_replace`, `substr`, `strtolower`, `ucfirst`, `lcfirst`, `nl2br`, `htmlspecialchars`, `htmlentities`, `urlencode`, `addslashes`, `addcslashes`, `stripslashes`, `date`, `end`, `md5`, `rand`, `mt_rand`, `sizeof`, `print_r`, `var_dump`); 9.1 adds nine (`array_key_first`, `array_merge`, `array_slice`, `dump`, `file_exists`, `sprintf`, `strpos`, `strstr`, `version_compare`) → in `.tpl` use Smarty built-ins and the 8.1 list only; compute everything else in PHP. → [[theme-integration]]

### Removed methods and classes (present 1.7.8, absent 8.1 and 9.1)

| Removed in 8 | Use instead (all three) |
|---|---|
| `ImageType::getFormatedName()` | `ImageType::getFormattedName()` |
| `Configuration::getInt()` | `Configuration::getConfigInMultipleLangs()` (what `getInt()` called; on all three) |
| `Cookie::isLogged()` / `isLoggedBack()` | `$context->customer->isLogged()` / `$context->employee->isLoggedBack()` |
| `Helper::l()`, `Translate::getGenericAdminTranslation()` | `$this->module->l()` / `trans()` |
| `Media::getJqueryPath()` | none — core loads jQuery |
| `Tools::getCldr()`, `display404Error()`, `array_replace()`, `getSafeModeStatus()` | context locale / redirect to the 404 controller / native PHP |
| `Cart::getOrderShippingCost()`, `getTaxesAverageUsed()`, `checkDiscountValidity()` | `getPackageShippingCost()` / `getOrderTotal()` / `CartRule::checkValidity()` |
| `OrderPayment::getByOrderId()`, `OrderHistory::getLastOrderState()`, `OrderSlip::createOrderSlip()` | `Order::getOrderPayments()`, `Order::getCurrentOrderState()`, `OrderSlip::create()` |
| `Product::addAttributeCombinaison()`, `getAttributeCombinaisons()`, `updateQuantity()`, `reinjectQuantities()`, `getIdProductAttributesByIdAttributes()` | `getAttributeCombinations()`, `StockAvailable::*`, `getIdProductAttributeByIdAttributes()` |
| `FrontController::addMedia()` / `removeMedia()` | `registerStylesheet()` / `registerJavascript()` |
| `Shop::getTheme()` | `$shop->theme_name` |
| `Module::isModuleTrusted()` (PrestaTrust helpers), `PaymentModule::formatProductAndVoucherForEmail()` | no replacement |

Removed classes: `Referrer`, `OrderDiscount`, `PhpEncryptionLegacyEngine`, `Windows`, `AdminAttributeGeneratorController`, `AdminPatternsController`, `AdminReferrersController`, `AdminSearchEnginesController`. Tables dropped from the install schema: `attribute_impact`, `referrer`, `referrer_cache`, `referrer_shop`. → [[orders-cart-pricing]], [[front-office]]

### Changed signatures and defaults
- **`Tools::displayDate()`** — 1.7.8 `($date, $id_lang = null, $full = false, $separator = null)`; 8.1 `($date, $full = false)`; 9.1 `($date, bool $full = false)`. A 1.7-style `Tools::displayDate($d, null, true)` silently prints the short format on 8.1 and throws `TypeError` on 9.1 → `version_compare(_PS_VERSION_, '8.0.0', '>=') ? Tools::displayDate($d, true) : Tools::displayDate($d, null, true)`.
- **`Shop::getBaseURL()`** — the first argument `$auto_secure_mode` defaults to `false` at 1.7.8 and to `true` at 8.1 / 9.1 → always pass it explicitly.
- **Module manager class** — `PrestaShop\PrestaShop\Core\Addon\Module\ModuleManager` exists only at 1.7.8; 8.1 / 9.1 have `PrestaShop\PrestaShop\Core\Module\ModuleManager` → `ModuleManagerBuilder::getInstance()->build()` (`src/Core/Addon/Module/ModuleManagerBuilder.php`, same path on all three) and no type hint on the manager. → [[module-lifecycle]]
- **Customer password field** — `Customer::$definition` validates `passwd` with `isPasswd` at 1.7.8 and with `isHashedPassword` at 8.1 / 9.1 → a module creating customers stores a hash (`Tools::hash()` or the `hashing` service; 32 or 60 chars) on every version. Registration also moved to its own controller, `controllers/front/RegistrationController.php` (8.1+ only).

### Behaviour
- **SQL errors (measured 2026-12-23 on 1.7.8.11 / 8.1.6 / 9.1.4, debug mode off)** — a failing statement returns `false` on 1.7.8, **throws `PrestaShopException` on 8.1** (`DbPDO::_query()` rethrows the `PDOException` that PHP 8 raises by default), and returns `false` again on 9.1 — there only because 9.1.0+ merges the connection options with `array_merge()`, which leaves PDO in silent error mode by accident; a later 9.x may throw like 8.1. The classic `if (!Db::getInstance()->execute($sql)) { return false; }` in `install()` therefore cannot be trusted to reach its `return false` on 8.1 → wrap schema/DDL statements in `try { … } catch (Exception $e) { return false; }` **and** still test the boolean (1.7.8). → [[objectmodel-db]]
- **`modules/.htaccess`** (Apache) — 1.7.8 denies `.tpl`; 8.1 denies `.tpl`, `.twig`, `config.xml`, `config_<iso>.xml`; 9 goes much further → [[breaking-changes-9]].
