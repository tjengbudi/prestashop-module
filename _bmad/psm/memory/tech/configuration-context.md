# Configuration and Context

What every module touches: the `Configuration` key/value store and the `Context` singleton (plus the
`Cookie`, `Link`, `Tools` and lookup helpers that hang off them). Answers "which call is safe on 1.7.8, 8.1 and
9.1", "what does it return", and "what is null where". Neighbours: [[objectmodel-db]] and [[persistence]] for
own tables, [[module-lifecycle]] for install/upgrade flow, [[symfony-modern]] and [[services-di]] for the
container, [[cron-cli-integrations]] for background entry points, [[mail]] for `Mail::send`,
[[security]] for tokens and secrets policy.

Evidence: everything tagged `[core]` was read in `classes/`, `config/`, `src/` of 1.7.8.11, 8.1.6 and 9.1.4.

---

## Configuration

### Reading — method reference `[core: classes/Configuration.php]`

| Method (static) | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `get($key, $idLang = null, $idShopGroup = null, $idShop = null, $default = false)` | yes | yes | yes | 5th argument `$default` exists on all three |
| `getGlobalValue($key, $idLang = null)` | yes | yes | yes | = `get($key, $idLang, 0, 0)`; there is no `getGlobal()` (see the core-API-traps catalog, "method that never existed") |
| `getMultiple($keys, $idLang = null, $idShopGroup = null, $idShop = null)` | yes | yes | yes | returns `[key => value]`; throws `PrestaShopException` when `$keys` is not an array; missing keys come back as `false` |
| `getConfigInMultipleLangs($key, $idShopGroup = null, $idShop = null)` | yes | yes | yes | `[id_lang => value]` for every active language (`Language::getIDs()`) |
| `getInt($key, …)` | deprecated alias of `getConfigInMultipleLangs` | **removed** | **removed** | despite the name it never returned an int |
| `getMultiShopValues($key, $idLang = null)` | yes | yes | yes | `[id_shop => value]` |
| `hasKey($key, $idLang = null, $idShopGroup = null, $idShop = null)` | yes | yes | yes | cache lookup only, no fallback shop → group → global, and it does **not** load the cache if nothing was read yet |
| `getIdByName($key, $idShopGroup = null, $idShop = null)` | yes | yes | yes | one SQL query, returns `id_configuration` as int (0 when absent) |
| `isLangKey($key)` | yes | yes | yes | true when the key was *loaded from the database* with a language row |
| `configurationIsLoaded()` | yes | yes | yes | |

Return-value rules, identical on all three:

- **Everything loaded from the database is a string.** `Configuration::get('PS_SHOP_ENABLE')` is `'1'`, not
  `1` or `true`. Cast at the read site: `(int)`, `(bool)`, `(float)`.
- **In the request that wrote it, the value keeps the PHP type it was written with.** `updateValue()` ends
  with `Configuration::set()`, which puts the value into the request cache as passed, so after
  `updateValue('X', 0)` the same request reads `int 0`, and the next request reads `'0'`. A strict
  comparison with a string (`=== '0'`) is therefore wrong in the writing request; the cast above covers
  both. Read in `classes/Configuration.php` of 1.7.8.11, 8.1.6 and 9.1.4, and measured on 9.1.4
  (2026-12-25).
- **Missing key → the `$default` argument, which is `false`** — not `null`, not `''`. A stored SQL `NULL` is
  loaded as `''` (`loadConfiguration()` converts it), so `false` means "no row", `''` means "row with empty
  value". Test existence with `=== false`.
- A key stored per language returns `false` when asked without (or with a wrong) `$idLang`; a plain key
  ignores `$idLang`.
- The Symfony adapter (below) returns **`null`** for a missing key and an **array** for a language key —
  different contract, same data.

### Writing

| Method (static) | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `updateValue($key, $values, $html = false, $idShopGroup = null, $idShop = null)` | yes | yes | yes | insert-or-update; returns bool |
| `updateGlobalValue($key, $values, $html = false)` | yes | yes | yes | = `updateValue(…, 0, 0)` |
| `set($key, $values, $idShopGroup = null, $idShop = null)` | yes | yes | yes | **in-request cache only**, nothing is written to the database |
| `deleteByName($key)` | yes | yes | yes | deletes every shop/group/lang row of the key, resets the whole cache |
| `deleteFromContext($key, $idShopGroup = null, $idShop = null)` | yes | yes | yes | no-op when the shop context is "all shops" |
| `deleteById(int $id)`, `deleteFromGivenContext()`, `getIdByNameFromGivenContext()`, `resetStaticCache()` | no | yes | yes | 8.0+ additions — do not call from shared code without a `method_exists` guard |
| invalid key name | `die()` with an error string | `die()` | throws `PrestaShopException` | key must match `/^[a-zA-Z_0-9-]+$/` (`Validate::isConfigName`) |
| hook `actionConfigurationUpdateValueBefore` | no | no | yes | fired at the top of `updateValue()`; params `key`, `values`, `html`, `idShopGroup`, `idShop` (by value) → [[hooks]] |

What `updateValue()` really does `[core]`:

1. `$values` that is not an array becomes `[0 => $value]`; an array is read as `[id_lang => value]`.
2. With `$html = true` each value goes through `Tools::purifyHTML()` (HTMLPurifier, active when
   `PS_USE_HTMLPURIFIER` is on — the installer default is `1`) and is then SQL-escaped with HTML allowed.
3. With `$html = false` the value goes through `pSQL($value)` → `Db::escape()` → **`strip_tags()`**.
   Anything that looks like a tag is removed silently: `<b>`, `<script>`, but also `a<b` in a formula or
   `<` inside a JSON string.
4. If the new value "equals" the stored one the row is skipped (see the numeric trap below).
5. Otherwise update, or insert when the key does not exist.
6. The **raw** (unstripped) value is put into the in-request cache with `Configuration::set()`.

Consequences worth memorising:

- `null` and `false` are stored as `''`; `true` as `'1'`. In the *same* request `get()` then answers `false`
  for a key written with `null` (the cache holds `null`, `isset()` fails); from the next request it answers `''`.
- Step 3 vs 6: after `updateValue('K', '<p>x</p>')` without `$html`, the same request reads `<p>x</p>`,
  every later request reads `x`. A test that writes and reads in one request cannot see the stripping.
- Values are stored for the *current shop context* when the multistore feature is active; with the feature
  off (the default project setting) every row is global whatever `$idShopGroup`/`$idShop` you pass —
  `updateValue()` and `get()` both ignore those arguments when `Shop::isFeatureActive()` is false.

### Storing things that are not plain strings

| You have | Store | Read |
|---|---|---|
| boolean | `(int) $flag` | `(bool) Configuration::get('K')` |
| integer / id | the int | `(int) Configuration::get('K')` |
| list / struct | `json_encode($data, JSON_HEX_TAG)` | `json_decode((string) Configuration::get('K'), true)`, then check `is_array()` |
| HTML written by the merchant | `updateValue($k, $html, true)` | print with `nofilter` only for this purified value |
| text per language | `updateValue($k, [$idLang => $text, …])` for **all** languages | `get($k, $idLang)` |
| secret (API key, webhook secret) | encrypted string, see below | decrypt on read |
| timestamp | `date('Y-m-d H:i:s')` or `time()` | compare in PHP, not in SQL |

- **JSON**: `JSON_HEX_TAG` turns `<`/`>` into `\u003C`/`\u003E`, so `strip_tags()` has nothing to eat and
  `$html` stays `false`. Do not pass JSON with `$html = true`: it is then run through HTMLPurifier as if it were markup. `[native]`
  ps_googleanalytics stores `json_encode([...])` of integer ids this way (safe only because ids contain no `<`).
- **Do not use `serialize()`** for values a merchant or another module can influence;
  `Tools::unSerialize()` exists on all three but JSON needs no such care.
- **Large values**: the column is `TEXT` (65 535 bytes) on 1.7.8 and 8.1 and `MEDIUMTEXT` on a fresh 9.1
  install `[source: install-dev/data/db_structure.sql at tags 1.7.8.11 / 8.1.6 / 9.1.4]`. Every row of the
  table is loaded into PHP memory on **every request** (`loadConfiguration()` selects the whole table with
  its language join). Keep values small (a few KB); caches, logs, queues and per-entity data belong in the
  module's own table → [[objectmodel-db]].
- **Secrets**: `Configuration` is plain text, appears in SQL dumps and in the webservice `configurations`
  resource. Core encrypts its cookie with `new PhpEncryption(_NEW_COOKIE_KEY_)` (`classes/Cookie.php`), the
  same class works for module secrets on all three versions:

```php
$cipher = new PhpEncryption(_NEW_COOKIE_KEY_);          // key lives in app/config/parameters.php
Configuration::updateValue('MYMOD_API_SECRET', $cipher->encrypt($plain));
$plain = $cipher->decrypt((string) Configuration::get('MYMOD_API_SECRET')); // false when it cannot decrypt
```

  Never show the stored secret back in the configuration form (render an empty password field, keep the old
  value when the field is submitted empty). A database copied to another shop without its `parameters.php`
  cannot decrypt — handle `false`.

### Key names

- Allowed characters `[a-zA-Z0-9_-]`, column `name varchar(254)` (ObjectModel `size => 254`) `[core]`.
- Convention: upper-case, prefixed with the module name: `MYMODULE_API_KEY`. `PS_` is core's prefix — never
  create `PS_*` keys. There is no namespace, no owner column and no unique index, so the prefix is the only
  thing that keeps two modules apart.
- Keep one constant list of the module's keys (used by install defaults, uninstall cleanup and the form).

### The in-request cache and stale reads

`Configuration` loads the whole table once per request into static arrays and answers every `get()` from
them. `updateValue()` and `deleteByName()` keep that cache coherent; **direct SQL does not**:

- After `Db::getInstance()->execute('UPDATE … configuration …')` the same request still reads the old value.
- A long-running process (console command, queue worker, import loop) never sees changes made by other
  requests. Re-read with SQL (`getIdByName()` + your own `SELECT … value`), or force a reload:
  `Configuration::loadConfiguration()` works on all three (it overwrites what it finds; it does not remove
  deleted keys — on 8.1+ call `Configuration::resetStaticCache()` first).
- Duplicate rows and "upsert" on this table: see the core-API-traps catalog (topic "`ps_configuration` has no
  unique index on `name`"). Not repeated here — the rule is: write only through `updateValue()`, and never
  use this table as a lock.

### Configuration in install / uninstall / upgrade

```php
public function install()
{
    return parent::install()
        && Configuration::updateValue('MYMOD_ENABLED', 1)
        && Configuration::updateValue('MYMOD_TITLE', $this->defaultTitles()); // [id_lang => text] for ALL languages
}

public function uninstall()
{
    foreach (array('MYMOD_ENABLED', 'MYMOD_TITLE', 'MYMOD_API_SECRET') as $key) {
        Configuration::deleteByName($key);
    }
    return parent::uninstall();
}
```

- `install()`: write defaults with `updateValue()` (not `updateGlobalValue()` unless the value must be
  shop-independent). Do not treat a `false` return as fatal for optional defaults, but do return it for
  required ones.
- `uninstall()`: `deleteByName()` every key. It returns `false` only for an invalid key name; deleting a key
  that never existed returns `true`, so chaining the calls with `&&` is safe.
- `upgrade/upgrade-x.y.z.php`: add new keys with a default **only if absent**
  (`Configuration::get('K') === false`), rename by read-old → write-new → `deleteByName(old)`. When upgrade
  scripts run → [[module-lifecycle]].
- A reset from the module manager is `uninstall()` + `install()` — the merchant's settings are wiped — unless
  the merchant chose "keep data" **and** the module class has a `reset()` method (`[core]`
  `ModuleManager::reset()`: 1.7.8 `src/Core/Addon/Module/`, 9.1 `src/Core/Module/`).

### Configuration from Symfony services `[core: src/Adapter/Configuration.php, …/config/services/adapter/common.yml]`

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| service id `prestashop.adapter.legacy.configuration` | service (public) | public alias of the FQCN | public alias of the FQCN |
| FQCN service `PrestaShop\PrestaShop\Adapter\Configuration` | no | yes | yes |
| autowiring alias `PrestaShop\PrestaShop\Core\ConfigurationInterface` | no | yes | yes |
| autowiring alias `PrestaShop\PrestaShop\Core\Domain\Configuration\ShopConfigurationInterface` | interface exists, no alias | yes | yes |
| `setTemporary(string $key, $value)` | no | no | yes |

- Cross-version module services: inject **`@prestashop.adapter.legacy.configuration`** by id and type-hint
  `PrestaShop\PrestaShop\Core\ConfigurationInterface` (the interface file exists on all three).
- API: `get($key, $default = null, ?ShopConstraint $c = null)`, `set($key, $value, ?ShopConstraint $c = null,
  array $options = [])` (`$options['html']` = the legacy `$html` flag, marked deprecated), `has()`,
  `remove($key)`, plus the Symfony `ParameterBag` typed readers `getInt()`, `getBoolean()`.
- `get()` first returns the PHP **constant** of that name when one is defined
  (`get('_PS_MODULE_DIR_')` works — core service definitions rely on it).
- `set()` throws a plain `\Exception('Could not update configuration')` when the legacy call returns false.

### Only for multistore-aware modules

- Read order in `get()`: shop row → shop-group row → global row. `hasKey()` does **not** fall back.
- `updateValue()` writes to the *current* `Shop::getContext()`; in "all shops" context it writes the global
  row and leaves per-shop overrides in place (they keep winning). `Configuration::deleteFromContext($key)`
  removes the override of the current shop/group context.
- `isOverridenByCurrentContext($key)` (spelling as in core) and `hasContext($key, $idLang, $context)` tell
  whether the current shop/group has its own row — use them to render the "override" checkboxes of a
  multistore form.
- Explicit targets: `updateValue($k, $v, false, $idShopGroup, $idShop)` /
  `get($k, null, $idShopGroup, $idShop)`; in Symfony code pass a `ShopConstraint`.

### Configuration traps

- **Numeric-looking values are compared loosely.** `updateValue()` skips the write when
  `is_numeric($new) && $new == $stored` `[core]`. Stored `'123'`, new `'0123'` / `'123.0'` / `'1.23e2'`
  → no update, old value stays. Postal codes, phone prefixes, bank account numbers and version strings
  (`'1.10'` vs `'1.1'`) are all hit. Store them with a non-numeric wrapper (JSON-encode the string, or prefix it).
- **1.7.8 only: `updateValue('K', false)` for a key that does not exist creates no row** — the stored
  "value" (`false` default) is identical to the new one and the existence check is missing in that branch.
  8.1+ adds `&& Configuration::hasKey(...)`. Write `0`, not `false`.
- **A brand-new language key is unreadable in the request that created it.** `isLangKey()` is filled only
  by `loadConfiguration()`; `Configuration::set()` does not update it. So after the first
  `updateValue('K', [1 => 'a', 2 => 'b'])`, `Configuration::get('K', 1)` answers `false` until the next
  request — the configuration form shows empty fields right after the first save. Create language keys in
  `install()` (a different request from the first form display), or re-populate the form from the submitted
  values.
- **Do not flip a key between scalar and per-language.** The type is whatever the last loaded row says; old
  rows of the other kind stay in the table and are served unpredictably. Use a new key name and migrate.
- **`strip_tags()` is not an output filter.** It protects nothing at display time; escape in the template
  anyway (`{$v|escape:'html':'UTF-8'}`) → [[security]].
- **`Configuration::get()` before the table exists** (very early bootstrap, installer) returns `false` for
  everything; 1.7.8 and 8.1 also short-circuit on `_PS_DO_NOT_LOAD_CONFIGURATION_`, 9.1 dropped that constant.
- **`getInt()`** fatals on 8/9 ("undefined method"). Old modules use it to read multilang values.

---

## Context

`Context::getContext()` returns one mutable singleton per request. `Module::__construct()` stores the same
object in `$this->context`, controllers in `$this->context`. It is a property bag: nothing guarantees a
property is filled — it depends on which entry point ran and how far it got.

### Properties `[core: classes/Context.php]`

| Property | Type | 1.7.8 | 8.1 | 9.1 | Filled by |
|---|---|---|---|---|---|
| `shop` | `Shop` | yes | yes | yes | `config/config.inc.php` (`Shop::initialize()`) |
| `language` | `Language` (installer: `InstallLanguage`) | yes | yes | yes | `config.inc.php` (cookie language, else default) |
| `country` | `Country` | yes | yes | yes | `config.inc.php` (default country); front controller may replace it (geolocation, cart address) |
| `cookie` | `Cookie` | yes | yes | yes | `config.inc.php` |
| `link` | `Link` | yes | yes | yes | `config.inc.php`, replaced by the controller |
| `smarty` | `Smarty` | yes | yes | yes | `config.inc.php` |
| `customer` | `Customer` | yes | yes | yes | `config.inc.php`, **front only** (empty `Customer` when anonymous) |
| `employee` | `Employee` | yes | yes | yes | `config.inc.php` when `_PS_ADMIN_DIR_` is defined; Symfony admin listeners |
| `cart` | `Cart` | yes | yes | yes | `FrontController::init()`; `PaymentModule::validateOrder()`; some BO handlers |
| `currency` | `Currency` | yes | yes | yes | `FrontController::init()`; `AdminController::initShopContext()`; `validateOrder()` |
| `controller` | see below | yes | yes | yes | `Controller::__construct()` |
| `currentLocale` | CLDR `Locale` (9.1 doc type: `LocaleInterface`) | yes | yes | yes | `Controller::init()`; read with `getCurrentLocale()` |
| `session` | Symfony `SessionInterface` | yes | yes | yes | `config.inc.php`, **not in CLI** |
| `container` | Symfony container | yes | yes | yes | only by the webservice dispatcher and lazily by `Tools::getContextLocale()` — use `$module->getContainer()` / `$controller->get()` instead |
| `mobile_detect` | 1.7.8/8.1 `Mobile_Detect`, 9.1 `Detection\MobileDetect` | yes | yes | yes | lazily by `getMobileDetect()`; call `isMobile()` / `isTablet()` / `getDevice()` instead |
| `mode` | int, `Context::MODE_STD` … | yes | yes | yes | `AdminController` only |
| `tab` | `Tab` | yes | yes | yes | legacy admin |
| `override_controller_name_for_translations` | string | yes | yes | yes | legacy translation lookups |
| `tmpOldShop`, `virtualTotalTaxExcluded`, `virtualTotalTaxIncluded` | | no | yes | yes | core internals |
| `translator` (protected) | | `getTranslator()` | `getTranslator()` | `getTranslator()` | lazy |

Methods worth knowing (all three): `getTranslator()`, `getCurrentLocale()`, `getComputingPrecision()`,
`getDevice()`, `isMobile()`, `isTablet()`, `updateCustomer(Customer $c)` (logs a customer in properly: cookie
fields, cart recovery, `CustomerSession`), `cloneContext()`. `getMobileDevice()` is deprecated in 9 and
always returns `false`.

`controller` is the property that changed most:

| Where | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| front office | `FrontController` subclass | same | same |
| legacy admin page (incl. `ModuleAdminController`, `getContent()`) | `AdminController` subclass | same | same |
| Symfony admin page | legacy layout stub created when the layout is rendered (`AdminLegacyLayoutControllerCore`, built by `LegacyContext::getLegacyLayout()`) | same; bridge pages get a `LegacyControllerBridgeInterface` | **`PrestaShop\PrestaShop\Core\Context\LegacyControllerContext`** — not an `AdminController` |
| `LegacyContextLoader` (console) | `DummyAdminController` | same | same |

`LegacyControllerContext` (9.1) offers `controller_name`, `controller_type`, `php_self`, `table`, `token`,
`ajax`, `errors` / `warnings` / `informations` / `confirmations`, `addCSS()`, `addJS()`,
`addJqueryUI()`, `addJqueryPlugin()`, `getLanguages()`, `getContainer()` — and nothing else of
`AdminController`. Code that does `$this->context->controller instanceof AdminController` or calls
`->addJquery()`, `->setTemplate()`, `->module` fails there.

### What is set where — matrix

`obj` = object present, `obj*` = object present but may be an unloaded shell (`->id` empty), `—` = `null`.

| Entry point | shop | language | cookie | link | customer | employee | cart | currency | controller | currentLocale |
|---|---|---|---|---|---|---|---|---|---|---|
| Front page / module front controller, after `init()` | obj | obj | obj | obj | obj* (empty when anonymous) | — | obj* (`id` empty until the first product) | obj | obj | obj |
| Front AJAX (`ajax=1` on a front controller) | same as front page | | | | | | | | | |
| Module `__construct()` / hooks that run before the controller (`moduleRoutes`, `actionDispatcherBefore`) | obj | obj | obj | obj | obj* | — (front) | — | — | — | — |
| Legacy admin controller, `getContent()` | obj | obj (employee's) | obj (`psAdmin`) | obj | — | obj | — | obj (default currency) | obj | obj |
| Symfony admin page | obj | obj | obj | obj | — | obj | — | 9.1: obj (context listeners); 1.7.8/8.1: not guaranteed before the legacy layout is rendered | see table above | same caveat as currency |
| Order created in the back office (hooks from `validateOrder()`) | order's shop | cart's language | `psAdmin` (no `id_cart`, no `id_customer`) | obj | order's customer | obj | order's cart | order's currency | admin | as admin |
| `bin/console` command | default shop | default | obj (no browser cookie) | obj | obj* (empty) | — until the command sets one | — | — | — | — |
| Console after `prestashop.adapter.legacy_context_loader->loadGenericContext()` | default shop (or given) | default | obj | obj | obj* | obj* (`new Employee(null)`) | — | default currency | `DummyAdminController` | — |
| Standalone script that only requires `config/config.inc.php` | by host (CLI: default) | default | obj | obj | obj* | — | — | — | — | — |
| Webservice request (`webservice/dispatcher.php`) | by host | default | obj | obj | obj* | — | `new Cart()` (empty) | default currency | — | — |
| Cron / payment webhook hitting a module front controller | obj | default language (no cookie) — or from the URL prefix | fresh, empty | obj | obj* (empty: no session cookie) | — | new empty `Cart` | default currency | obj | obj |
| Module install from the back office | as the admin page that triggered it | | | | | | | | | |
| Module install from `bin/console prestashop:module install` | default | default | obj | obj | obj* | `new Employee(42)` shell | — | — | — | — |
| Shop installer (`PS_INSTALLATION_IN_PROGRESS` defined) | not verified here (the installer is not part of the runtime tree): `language` may be an `InstallLanguage` (`Context` docblock), hooks are not executed | | | | | | | | | |

Rules that follow from the matrix:

- **Never dereference `cart`, `currency`, `controller`, `employee`, `customer` in a module constructor** —
  the constructor runs for every hook dispatch, including the early ones, the console and the installer.
- A hook handler that needs the cart checks it: `Validate::isLoadedObject($this->context->cart)`.
- `$this->context->customer` is an *object* for anonymous visitors. "Logged in" is
  `$this->context->customer->isLogged()` (password + `logged` flag + live session, `[core]`), never
  `!empty($this->context->customer)`.
- `$this->context->employee` is the test for "am I in the back office" only together with
  `defined('_PS_ADMIN_DIR_')`; in console it can be a fake shell with no id.
- In hooks fired by `PaymentModule::validateOrder()` the context `cart`, `customer`, `language`, `shop`,
  `currency` have been **overwritten** with the order's — and stay overwritten for the rest of the request
  (`$this->context` of a module *is* the singleton).
- Shop installer: `Hook::exec()` returns immediately while `PS_INSTALLATION_IN_PROGRESS` is defined, so a
  module installed with the shop gets no hook calls during that run.

### `getContext()`, `cloneContext()`, and changing the context safely

- `Context::getContext()` creates the instance on first call. There is one per PHP process: in a long-lived
  worker it carries the previous job's customer/cart unless you reset them.
- `cloneContext()` is a **shallow** `clone $this` `[core]`. The clone has its own property slots but shares
  the objects: `$c = $ctx->cloneContext(); $c->cart->id_currency = 2;` changes the real cart. Assign new
  objects to the clone (`$c->cart = new Cart($id)`) instead of mutating shared ones.
- Passing a clone only helps with APIs that accept a `Context` argument (`Product::getPriceStatic(…,
  Context $context)`, `Tools::getToken($page, $context)`, `Link::getLanguageLink($id, $context)`). Code that
  calls `Context::getContext()` internally ignores your clone.
- To impersonate temporarily on the singleton, save and restore in `try/finally`:

```php
$ctx = Context::getContext();
$saved = array($ctx->language, $ctx->currency, $ctx->customer, $ctx->cart);
try {
    $ctx->language = new Language((int) $order->id_lang);
    $ctx->currency = new Currency((int) $order->id_currency);
    // … work …
} finally {
    list($ctx->language, $ctx->currency, $ctx->customer, $ctx->cart) = $saved;
}
```

  The translator is cached per locale: after switching `language`, `Context::getTranslator()` rebuilds
  itself on the next call (it compares the locale), core additionally calls
  `$context->getTranslator()->setLocale($lang->locale)` when it switches back (`OrderHistory::sendEmail`).
- Core's own helper for this is `PrestaShop\PrestaShop\Adapter\ContextStateManager` (service
  `prestashop.adapter.context_state_manager`): `saveCurrentContext()` / `setCart()` / `setCurrency()` /
  `setLanguage()` / `setCustomer()` / `setShop()` / `restorePreviousContext()` on all three;
  `setShopContext()` from 8.1; `setController()`, `setEmployee()`, `setCurrentLocale()` only in 9.1.

### Context in Symfony services

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `prestashop.adapter.legacy.context` → `PrestaShop\PrestaShop\Adapter\LegacyContext` | service | alias of FQCN | alias of FQCN |
| `LegacyContext::getContext()`, `getSmarty()`, `getLanguage()`, `getLanguages()`, `getAdminLink()`, `getLegacyAdminLink()`, `getEmployeeCurrency()`, `getRootUrl()` | yes | yes | yes |
| `LegacyContext::getCountryId()` | no | yes | yes |
| `LegacyContext::getLegacyLayout()` | yes | yes | **removed** |
| `prestashop.adapter.legacy_context_loader` → `LegacyContextLoader` | yes | yes | yes |
| `PrestaShop\PrestaShop\Core\Context\ShopContext`, `LanguageContext`, `CurrencyContext`, `CountryContext`, `EmployeeContext`, `ApiClientContext`, `LegacyControllerContext` | no (no `src/Core/Context/`) | no | yes |

9.1 context services `[core: src/Core/Context/*, …/config/services/core/context.yml]`:

- Immutable value objects built by `*ContextBuilder` factories: `ShopContext::getId()`, `getShopConstraint()`,
  `isMultiShopEnabled()`, `getBaseURL()`; `LanguageContext::getId()`, `getIsoCode()`, `getLocale()`,
  `formatPrice()`; `CurrencyContext::getId()`, `getIsoCode()`, `getPrecision()`;
  `CountryContext::getId()`, `getIsoCode()`; `EmployeeContext::getEmployee()` (nullable),
  `isSuperAdmin()`, `hasAuthorizationOnShop()`.
- `EmployeeContext::getEmployee()` returns `PrestaShop\PrestaShop\Core\Context\Employee` — a DTO with
  `getId()`, `getProfileId()`, `getLanguageId()`, `getEmail()` … **not** the legacy `Employee` ObjectModel.
- They are declared `public: false`: inject them (autowire or explicit argument); `$module->get(ShopContext::class)`
  does not work.
- The builders are fed by request listeners in `src/PrestaShopBundle/EventListener/Admin/Context/` and
  `…/API/Context/`. Nothing in source feeds them for front-office controllers or console commands (core's own
  `ModuleCommand` calls `ContextBuilderPreparer::prepareLanguageId()` by hand) — a service used there must
  not depend on them.

**How a cross-version module reads context safely**

- In the module class, hooks and legacy controllers: `$this->context` — works identically on all three.
- In a module service shared by all versions: inject `@prestashop.adapter.legacy.context` and call
  `->getContext()` *inside the method that needs it*, never in the constructor (services are built before
  the context is complete). Treat every property as nullable.
- Only in 9-only code paths (a service file loaded behind a version check, or a 9-only module): the
  `Core\Context\*` services.
- Do not *write* authentication state (`employee`, `customer`) on the legacy context from Symfony code in 9 —
  the listeners own it → [[breaking-changes-9]].

### Building a Context by hand (cron, console, queue workers)

Minimum for price calculation, link generation and `Mail::send` → details and the console bootstrap in
[[cron-cli-integrations]]:

```php
$ctx = Context::getContext();
$ctx->language = new Language((int) $idLang);
$ctx->currency = new Currency((int) $idCurrency);          // required by price formatting
$ctx->customer = new Customer((int) $idCustomer);          // drives group prices / tax rules
$ctx->cart     = new Cart((int) $idCart);                  // or new Cart() with id_currency/id_lang set
$ctx->country  = new Country((int) Configuration::get('PS_COUNTRY_DEFAULT'));
$ssl = Configuration::get('PS_SSL_ENABLED') ? 'https://' : 'http://';
$ctx->link = new Link($ssl, $ssl);                          // see "image links are http" below
```

In a console command prefer the core helper (same signature on all three, `[core:
src/Adapter/LegacyContextLoader.php]`):
`loadGenericContext(?string $controllerClassName = null, ?int $currencyId = null, ?int $employeeId = null,
?int $shopId = null, ?int $shopGroupId = null)` — sets a default currency, an `Employee`, a
`DummyAdminController` and optionally the shop context.

---

## Cookie and sessions

`[core: classes/Cookie.php]` — `$this->context->cookie` is an encrypted, signed key/value cookie
(`PrestaShop-<md5>`), separate for front (`ps-s<id_shop>`) and back office (`psAdmin`).

| Behaviour | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `$cookie->mymod_key = 'v'` / `isset($cookie->mymod_key)` / `unset($cookie->mymod_key)` | yes | yes | yes |
| read of a missing key | `false` | `false` | `false` |
| array value | `die()` | `PrestaShopException` | `PrestaShopException` |
| key or value containing `¤` or `\|` | `Exception` | `PrestaShopException` | `PrestaShopException` |
| size guard at write | only refuses ≥ 1 MB (browser silently drops > 4 KB) | **throws** when name + encrypted content > 4096 bytes | **throws** |
| `write()` | yes | yes | yes — no-op when nothing changed, when headers are already sent, or after `disallowWriting()` |
| `getFamily($prefix)` / `unsetFamily($prefix)` | yes | yes | yes |
| SameSite | `PS_COOKIE_SAMESITE` (installer default `Lax`) | same | same (`CookieOptions` constants) |

- Values come back as **strings**. Store ids and flags only; anything larger goes to a table keyed by
  `id_guest` / `id_customer` / `id_cart`.
- The cookie is written by `__destruct()` — i.e. after your code. If you changed it in an endpoint that
  prints and exits early, call `$this->context->cookie->write()` before the first output.
- The 4096-byte exception on 8/9 is raised from that destructor: one module stuffing the cookie breaks the
  cart for everybody. Budget: a few short keys.
- The cookie name contains `_PS_VERSION_` `[core]` — every core upgrade invalidates all cookies; custom keys
  are transient by design.
- `Lax` means the cookie is **not sent on a cross-site POST** (payment gateway posting the customer back):
  the return controller sees an anonymous context. Identify the order from signed request data →
  [[payment-modules]].
- From the front office, "is an employee logged in?" is `(int) (new Cookie('psAdmin'))->id_employee`
  (`[core]` uses it in `controllers/front/UploadController.php` on all three).

Sessions `[core: classes/CustomerSession.php, classes/EmployeeSession.php, src/Core/Session/]`:

- `CustomerSession` and `EmployeeSession` exist on **all three** (they arrived with 1.7.8). They are
  ObjectModels that record a login (`id`, user id, `token`), referenced from the cookie as `session_id` /
  `session_token`. They are a login-validity check, **not** a key/value session store.
- `Customer::isLogged()` requires `cookie->isSessionAlive()`. Logging a customer in from a module therefore
  means `$this->context->updateCustomer($customer)` (it registers the session and writes the cookie) —
  setting `cookie->id_customer` by hand yields "not logged in".
- `$this->context->session` is a Symfony `Session` over the native PHP session, created in
  `config.inc.php` for every non-CLI request on all three. Core barely uses it; it is `null` in CLI. For
  cross-version module state prefer the cookie (small) or a table (anything else).

---

## Link reference `[core: classes/Link.php]`

Signatures are identical on the three versions unless noted. `$idLang = null` → context language;
`$idShop = null` → context shop; `$ssl = null` → `PS_SSL_ENABLED`.

| Method | Signature | Notes |
|---|---|---|
| `getModuleLink` | `($module, $controller = 'default', array $params = [], $ssl = null, $idLang = null, $idShop = null, $relativeProtocol = false)` | front controller of a module; honours a custom `moduleRoutes` route |
| `getPageLink` | `($controller, $ssl = null, $idLang = null, $request = null, $requestUrlEncode = false, $idShop = null, $relativeProtocol = false)` | `$request` = array or query string; `'index'`, `'cart'`, `'order'`, `'my-account'`, `'history'` … |
| `getProductLink` | `($product, $alias = null, $category = null, $ean13 = null, $idLang = null, $idShop = null, $idProductAttribute = null, $force_routes = false, $relativeProtocol = false, $withIdInAnchor = false, $extraParams = [], bool $addAnchor = true)` | `$product` = id or `Product`; passing an id costs a query per call |
| `getCategoryLink` | `($category, $alias = null, $idLang = null, $selectedFilters = null, $idShop = null, $relativeProtocol = false)` | |
| `getCMSLink` | `($cms, $alias = null, $ssl = null, $idLang = null, $idShop = null, $relativeProtocol = false)` | |
| `getImageLink` | 1.7.8: `($name, $ids, $type = null)`; 8.1: `(…, string $extension = 'jpg')`; 9.1: `($name, $idImage, $type = null, string $extension = 'jpg')` | pass the **image id only**; the old `"<id_product>-<id_image>"` form still works but raises a deprecation in 9 dev mode |
| `getCatImageLink`, `getSupplierImageLink`, `getManufacturerImageLink`, `getStoreImageLink` | 8.1+ add `string $extension = 'jpg'` | |
| `getMediaLink` | `($filepath)` | prefixes protocol + (media server or shop domain) |
| `getBaseLink` | `($idShop = null, $ssl = null, $relativeProtocol = false)` | `http(s)://domain/base_uri/` |
| `getAdminLink` | `($controller, $withToken = true, $sfRouteParams = [], $params = [])` | returns **`''` when `_PS_ADMIN_DIR_` is not defined** (front office, cron, webhook) |
| `getLegacyAdminLink` | `($controller, $withToken = true, $params = [])` | relative `index.php?controller=…` |
| `getAdminBaseLink` | `($idShop = null, $ssl = null, $relativeProtocol = false)` | shop base URL *without* the admin folder |
| `getLanguageLink` | `($idLang, Context $context = null)` | current page in another language |

- Admin link to a module's own Symfony route: `getAdminLink('AdminMyController', true, ['route' =>
  'my_route_name', 'id' => 3])`; to its legacy config page:
  `getAdminLink('AdminModules', true, [], ['configure' => $this->name])`.
- `getModuleLink()` in 1.7.8/8.1 drops `$idShop` when the module declares its own route (9.1 passes it on) —
  multistore only.
- SSL: page/module/product links follow the **configuration** (`PS_SSL_ENABLED`), media and image links
  follow the **current request** (`Tools::usingSecureMode()` when the `Link` was built). See the trap below.

## Tools reference `[core: classes/Tools.php]`

Present = same behaviour on the three versions.

| Helper | 1.7.8 | 8.1 | 9.1 | Use / replacement |
|---|---|---|---|---|
| `getValue($key, $default = false)` | present | present | present | POST wins over GET; strings are returned with NUL bytes stripped, **not** trimmed, not cast, not escaped |
| `getIsset($key)`, `isSubmit($name)`, `getAllValues()` | present | present | present | `isSubmit` also matches image buttons (`name_x`) |
| `redirect($url, $base_uri, $link, $headers)` | present | present | present | non-absolute URLs are resolved as a *front page name* through `getPageLink()`; ends with `exit` |
| `redirectAdmin($url)` | present | present | present (URL passes through `sanitizeAdminUrl()`) | `exit` |
| `redirectLink($url)` | present | deprecated | **removed** | `Tools::redirect()` |
| `getHttpHost($http, $entities, $ignore_port)` | present | present | present | trusts `X-Forwarded-Host` |
| `getShopDomain($http, $entities)`, `getShopDomainSsl(…)` | present | present | present | configured main domain, falls back to the request host |
| `getRemoteAddr()` | present | present | present | honours `X-Forwarded-For` only when `REMOTE_ADDR` is private; `REMOTE_ADDR` is unset in a bare CLI script |
| `usingSecureMode()` | present | present | present | `HTTPS`, `X-Forwarded-Proto` … of the **current request** |
| `getCurrentUrl()` | no | present | present | build from `$_SERVER` on 1.7.8 |
| `strlen`, `substr`, `strtolower`, `strtoupper`, `ucfirst`, `ucwords`, `strpos`, `strrpos` | present | present | present | multibyte wrappers; `mb_*` is equally fine (`ext-mbstring` is required by core) |
| `str2url($str)` | present | present | present | the slug generator (honours `PS_ALLOW_ACCENTED_CHARS_URL`) |
| `link_rewrite($str)` | present | deprecated (8.1) | **removed** | `Tools::str2url()` |
| `truncate($str, $max, $suffix)`, `truncateString($text, $length, $options)` | present | present | present | |
| `displayDate($date, …)` | `($date, $id_lang = null, $full = false, $separator = null)` | `($date, $full = false)` | `($date, bool $full = false)` | **signature changed** — see trap |
| `displayPrice($price, $currency)` / `displayNumber()` | deprecated | deprecated | **removed** | `Tools::getContextLocale($context)->formatPrice($amount, $isoCode)` (all three) |
| `convertPrice`, `convertPriceFull` | present | present | present | |
| `ps_round($value, $precision = 0, $round_mode = null)` | present | present | present | uses `PS_PRICE_ROUND_MODE`; `math_round()` is deprecated in 9 |
| `formatBytes($size, $precision = 2)` | present | present | present | |
| `clearCache($smarty, $tpl, $cache_id, $compile_id)`, `clearSmartyCache()`, `clearCompile()` | present | present | present | Smarty only |
| `clearSf2Cache($env = null)`, `clearAllCache()` | present | present | present | 1.7.8: deletes `var/cache/<env>` **at shutdown**; 8.1/9.1: delegates to the Symfony cache clearer service when a container exists |
| `clearXMLCache()` | present | present | present | |
| `generateIndex()` | present | deprecated (8.1) | **removed** | class index is not a module concern any more |
| `generateHtaccess()` | present | present | present | |
| `file_get_contents($url, $use_include_path, $stream_context, $curl_timeout = 5, $fallback = false)` | present | present | present | cURL with a 5 s default timeout for URLs; returns `false` on failure |
| `copy($source, $destination, $stream_context)` | present | present | present | |
| `deleteDirectory($dirname, $delete_self = true)`, `deleteFile()` | present | present | present | recursive — validate the path yourself |
| `getToken($page = true, Context $context = null)` | present | present | present | front CSRF token: hash of customer id + password hash + page/script name |
| `getAdminTokenLite($tab)`, `getAdminToken($string)` | present | present | present | 9.1 returns the Symfony CSRF token whenever a container exists |
| `passwdGen($length = 8, $flag = 'ALPHANUMERIC')` | present | present | present | flags `NUMERIC`, `NO_NUMERIC`, `RANDOM`, `ALPHANUMERIC` |
| `hash($string)` | present | present | present | `md5(_COOKIE_KEY_ . $string)` — a keyed fingerprint, **not** a password hash |
| `encrypt($passwd)`, `encryptIV()` | deprecated | deprecated | **removed** | `Tools::hash()` |
| `getBytes($length)` | present | deprecated | **removed** | `random_bytes()` |
| `jsonEncode()`, `jsonDecode()` | deprecated | **removed** | **removed** | `json_encode()` / `json_decode()` |
| `stripslashes()`, `safePostVars()`, `getDescriptionClean()`, `arrayReplaceRecursive()`, `getBrightness()`, `isBright()`, `clearColorListCache()`, `cleanNonUnicodeSupport()`, `replaceByAbsoluteURL()` | present | deprecated (most) | **removed** | native PHP / drop the call |
| `addonsRequest()`, `getCldr()`, `display404Error()`, `getSafeModeStatus()`, `array_replace()` | present | **removed** | **removed** | — |
| `displayError($msg)` | present | present | deprecated (9.0) | throw an exception / add to `$controller->errors` |
| `dieObject($object, $kill = true)`, `dieOrLog($msg, $die = true)` | present | present | present | debugging; never ship |
| `getMemoryLimit()`, `convertBytes($value)`, `getMaxUploadSize()` | present | present | present | bytes as int |
| `isPHPCLI()` | present | present | present | |
| `safeOutput()`, `htmlentitiesUTF8()`, `purifyHTML()`, `toCamelCase()`, `strReplaceFirst()` | present | present | present | |
| `getContextLocale(Context $context)` | present | present | present | needs a container (controller or Symfony kernel) |

Never existed on any of the three: `Tools::d()`, `Tools::p()`, `Tools::fd()`, `Tools::isBot()`,
`Tools::addJsDef()` (that one is `Media::addJsDef()`).

## Lookup helpers `[core: classes/Language.php, Currency.php, Country.php, State.php, Zone.php, Group.php, shop/Shop.php]`

| Helper | Returns | Version notes |
|---|---|---|
| `Language::getLanguages($active = true, $id_shop = false, $ids_only = false)` | list of rows (`id_lang`, `iso_code`, `locale`, `name`, `active`, …) | same on all |
| `Language::getIDs($active = true, $id_shop = false)` | list of ids | same |
| `Language::getIdByIso($iso, $no_cache = false)` | int, **`null`** when unknown; throws `PrestaShopException` on a malformed iso | same |
| `Language::getIsoById($id)`, `getIdByLocale($locale)`, `getLocaleById(int $id)` | string / int | same |
| `Language::getLanguage($id)` | row array or `false` | same |
| `Language::isMultiLanguageActivated($id_shop = null)`, `countActiveLanguages()` | bool / int | same |
| `Currency::getDefaultCurrency()` | `Currency` or `false` | same |
| `Currency::getDefaultCurrencyId()` | int | **8.0+ only**; on 1.7.8 use `(int) Configuration::get('PS_CURRENCY_DEFAULT')` |
| `Currency::getIdByIsoCode($iso, $idShop = 0, …)` | int (`0` when unknown) | same |
| `Currency::getIsoCodeById(int $id)`, `getCurrencyInstance($id)`, `getCurrencies($object = false, $active = true)` | | same |
| `Currency::getPaymentCurrencies($idModule, $idShop = null)` | rows allowed for a payment module | same |
| `Country::getByIso($iso, $active = false)` | int or **`false`**; throws on a malformed iso | same |
| `Country::getIsoById($id)`, `getNameById($idLang, $id)`, `getIdZone($id)`, `getCountries($idLang, $active = false, …)`, `containsStates($id)`, `getNeedZipCode($id)`, `getZipCodeFormat($id)` | | same |
| `State::getIdByIso($iso, $idCountry = null)`, `getIdByName($name)`, `getNameById($id)`, `getStatesByIdCountry($idCountry, $active = false)` | | `State::hasCounties()` removed in 8 |
| `Zone::getZones($active = false)`, `Zone::getIdByName($name)` | | same |
| `Group::getGroups($id_lang, $id_shop = false)`, `Group::getCurrent()`, `Group::isFeatureActive()`, `Group::getPriceDisplayMethod($id_group)` | | `Group::getAllGroupIds()` is 8.0+ |
| `Shop::isFeatureActive()`, `Shop::getContext()`, `Shop::getContextShopID($null_without_multishop = false)`, `Shop::getShops($active = true, …)` | | `Shop::resetStaticCache()` 8.0+; `$shop->getTheme()` removed in 8 (use `$shop->theme`) |
| `$shop->getBaseURL($auto_secure_mode, $add_base_uri = true)` | URL or `false` | **default of `$auto_secure_mode` is `false` on 1.7.8 and `true` on 8.1/9.1** — always pass it |

Note the three different "not found" values in one family: `null` (`Language::getIdByIso`), `false`
(`Country::getByIso`), `0` (`Currency::getIdByIsoCode`). Cast to int and test `> 0`.

---

## Traps

- **`Tools::displayDate($date, null, true)`** (the 1.7 idiom for "with time"): on 8.1 the second argument is
  now `$full`, so `null` gives the short format — silently; on 9.1 the parameter is typed `bool` and `null`
  is a `TypeError`. `Tools::displayDate($date)` is the only call valid everywhere; for the full format use
  `date($this->context->language->date_format_full, strtotime($date))` or a version branch.
- **Image and media URLs built outside a controller are `http://`.** `config.inc.php` creates
  `$context->link` with `Tools::usingSecureMode() && PS_SSL_ENABLED` — the protocol of the *current request*.
  In a console command, a standalone script or any CLI run there is no HTTPS request, so
  `getImageLink()` / `getMediaLink()` return `http://` while `getProductLink()` / `getPageLink()`
  (driven by `PS_SSL_ENABLED` through `getBaseLink()`) return `https://`. A front controller replaces the
  link with one built from `PS_SSL_ENABLED || usingSecureMode()` (`FrontController::init()`), which is why
  the bug only shows in background jobs. For feeds and emails generated there, set
  `$context->link = new Link($p, $p)` with `$p` taken from `PS_SSL_ENABLED`.
- **`getAdminLink()` returns an empty string in the front office and in cron.** A merchant-notification
  email that needs a back-office URL cannot get one from `Link` there; link to a front URL or store the
  admin base URL when the merchant saves the configuration.
- **`new PhpEncryption($otherKey)` and `new Cookie($name, '', null, null, true)` (standalone) break the
  session.** `PhpEncryption::$engine` is `private static` on all three `[core]`: the last key constructed
  wins for every instance, including the context cookie, which is then written with the wrong key (customer
  logged out, cart lost on the next request). Only ever construct `PhpEncryption` with `_NEW_COOKIE_KEY_`.
- **`Module::get('service')` returns `false` on 1.7.8/8.1 and `null` on 9.1 when no container is available**
  (standalone script, early bootstrap) instead of throwing — the fatal comes one line later ("call to a
  member function on bool/null"). Guard it.
- **`$context->container` is not the way to the container** — it is `null` in front and back office. Use
  `$this->get()` / `$this->getContainer()` in a module, `$this->get()` in a controller.
- **`Shop::getBaseURL()` default flip** (table above): `http://` on 1.7.8, request-dependent on 8/9.
- **`Tools::getValue()` returns the default for an unchecked checkbox and the raw array for `name[]`
  fields**; `(int) Tools::getValue('x')` on an array is `1`. Check `is_array()` where an array is possible.
- **`Tools::redirect('my/relative/path')`** is not a relative redirect: the string is treated as a front
  controller name and rewritten through `getPageLink()`. Pass absolute URLs (from `Link`).
- **`Tools::getAdminTokenLite()` in 9.1 is no longer a per-controller hash** when a Symfony container
  exists; never compare admin tokens yourself, let the controller validate them → [[security]].
- **Language of a background job**: `$context->language` is the *shop default* (no cookie). Emails and
  translated strings for a customer need an explicit `id_lang` and locale → [[mail]], [[translations]].

## Tips and tricks

- Read several keys in one call when you need defaults:
  `$cfg = Configuration::getMultiple(array('A', 'B'));` then `(int) $cfg['A']`.
- A cheap schema/version marker for data migrations: a `MYMOD_DATA_VERSION` key written at the end of each
  upgrade script lets a later script know what already ran.
- For "has the merchant ever saved this form?" test `Configuration::get('K') === false` — the only state
  that distinguishes "never set" from "set to empty".
- `Configuration::getIdByName('K')` is the only reader that bypasses the in-request cache without custom SQL —
  useful in long loops to detect a deletion (`0` = gone).
- `Context::getContext()->getComputingPrecision()` gives the rounding precision of the context currency
  on all three — use it instead of a hard-coded `2`.
- `Tools::getContextLocale($this->context)->formatPrice($amount, $currency->iso_code)` is the one price
  formatter that exists unchanged on 1.7.8, 8.1 and 9.1 (and works where `currentLocale` is still null, as
  long as a container is reachable).
- When a hook needs the customer's group for prices in a background job, set `$context->customer` — group
  and tax lookups read it from the context, not from an argument.
- `LegacyContext::getContext()` and `Context::getContext()` are the same object; a Symfony service does not
  get an isolated copy.
- Want to know which entry point you are in? `defined('_PS_ADMIN_DIR_')` (back office),
  `Tools::isPHPCLI()` (CLI), `$context->controller->controller_type` (`'front'`, `'modulefront'`,
  `'admin'`, `'moduleadmin'`) once a controller exists.

## Sources

- https://devdocs.prestashop-project.org/9/development/components/console/context-helper/ — `LegacyContextLoader` / `prestashop.adapter.legacy_context_loader` as the documented console helper — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/commands/ — module commands (context limitation note) — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4): `install-dev/data/db_structure.sql` (configuration column types, no unique index), `install-dev/data/xml/configuration.xml` (installer defaults `PS_USE_HTMLPURIFIER`, `PS_COOKIE_SAMESITE`) — accessed 2026-12-23
- Core files read: `classes/Configuration.php`, `classes/Context.php`, `classes/Cookie.php`, `classes/PhpEncryption.php`, `classes/Link.php`, `classes/Tools.php`, `classes/Validate.php`, `classes/db/Db.php`, `classes/Language.php`, `classes/Currency.php`, `classes/Country.php`, `classes/State.php`, `classes/Group.php`, `classes/shop/Shop.php`, `classes/Customer.php`, `classes/PaymentModule.php`, `classes/module/Module.php`, `classes/controller/{Controller,FrontController,AdminController}.php`, `config/config.inc.php`, `src/Adapter/{Configuration,LegacyContext,LegacyContextLoader,ContextStateManager,ContainerFinder}.php`, `src/Core/Context/*`, `src/PrestaShopBundle/Resources/config/services/{adapter/common.yml,adapter/context.yml,core/context.yml,core/configuration.yml}`

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
