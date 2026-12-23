# Module lifecycle: main class, install, enable, reset, upgrade, uninstall

Answers "what exactly does core do when a module is installed / enabled / reset / upgraded /
uninstalled on 1.7.8, 8.1 and 9.1, and how do I write the main class, `install()`, `uninstall()`
and `upgrade/` scripts so they survive all three". Packaging, `vendor/`, tooling and marketplace
review live in [[distribution-quality]]; hook catalogue in [[hooks-reference]]; table design in
[[objectmodel-db]]; menu structure and admin controllers in [[back-office]]; services in [[services-di]].

Evidence base: `classes/module/Module.php`, `classes/Hook.php`, `classes/Tab.php`,
`src/Core/Addon/Module/ModuleManager.php` (1.7.8), `src/Core/Module/ModuleManager.php` (8.1, 9.1),
`src/Adapter/Module/*`, `src/PrestaShopBundle/Command/ModuleCommand.php`,
`src/PrestaShopBundle/Controller/Admin/Improve/ModuleController.php` — read in all three trees.

---

## 1. Who calls what

Every supported entry point goes through the **module manager**, which wraps the legacy class and
adds the parts the legacy class does not do (tabs, cache clearing, upgrade dispatch).

| Entry point | Call chain |
|---|---|
| BO Module Manager button (install / uninstall / enable / disable / reset / upgrade) | `ModuleController::moduleAction` → `$moduleManager->{$action}($name)` |
| BO "Upload a module" (zip) | `ModuleController::importModuleAction` → `$moduleManager->install($zipPath)` (1.7.8) / `install($name, $zipPath)` (8.1, 9.1) |
| CLI `bin/console prestashop:module <action> <name>` | `ModuleCommand` → `$moduleManager->{$action}($name)` |
| Code: `ModuleManagerBuilder::getInstance()->build()->install('x')` | same manager (class `PrestaShop\PrestaShop\Core\Addon\Module\ModuleManagerBuilder` exists on all three) |
| Code: `Module::getInstanceByName('x')->install()` | **legacy class only** — no `$tabs` registration, no cache clear, no `actionBefore…Module` hooks |

Manager → `PrestaShop\PrestaShop\Adapter\Module\Module::onInstall()` → `(bool) $legacy->install()`
→ on success dispatch `ModuleManagementEvent::INSTALL` → subscribers register tabs and clear caches.
`[core]` `src/Adapter/Module/Module.php`, `src/Adapter/Module/Tab/ModuleTabManagementSubscriber.php`.

**`install` on an already-installed module is an upgrade.** `ModuleManager::install()` starts with
"if `isInstalled($name)` → `return $this->upgrade(...)`" on all three versions. "Installed" means
*a row exists in `ps_module`*, nothing more (see trap T1).

---

## 2. How to write the main class

```php
<?php
if (!defined('_PS_VERSION_')) {
    exit;
}
if (file_exists(__DIR__ . '/vendor/autoload.php')) {
    require_once __DIR__ . '/vendor/autoload.php';   // core only auto-includes it for active/installed modules
}

class Mymodule extends Module
{
    public function __construct()
    {
        $this->name = 'mymodule';                  // = folder name = main file name = class name
        $this->tab = 'front_office_features';
        $this->version = '1.2.0';                  // literal string, max 8 characters
        $this->author = 'Acme';
        $this->need_instance = 0;
        $this->bootstrap = true;
        $this->ps_versions_compliancy = array('min' => '1.7.8.0', 'max' => _PS_VERSION_);
        $this->dependencies = array();             // technical names that must be installed first
        $this->controllers = array('status');      // front controllers (SEO & URLs rows)

        parent::__construct();

        $this->displayName = $this->l('My module');
        $this->description = $this->l('What it does.');
        $this->confirmUninstall = $this->l('Remove the module and its settings?');
    }
}
```

### What each property is for (and where core reads it)

| Property | Read by core | Notes |
|---|---|---|
| `name` | `Module::__construct()`, `Validate::isModuleName()` (`/^[a-zA-Z0-9_-]+$/`), `Module::coreLoadModule()` | Must be set **before** `parent::__construct()`: the parent uses it to load `id`, `active`, `_path`, `local_path`. Loader does `include_once modules/<name>/<name>.php` then `class_exists($name, false)`, so the **class name must equal the folder name** (PHP class names are case-insensitive; `Mymodule` matches `mymodule`). `ps_module.name` is `varchar(64)` with a unique key. |
| `version` | `Module::install()` (written to `ps_module.version`), upgrade selection | `ps_module.version` is **`VARCHAR(8)`** in `install-dev/data/db_structure.sql` at tags 1.7.8.11, 8.1.6 and 9.1.4 → keep it ≤ 8 characters (`10.12.15` fits, `1.0.0-rc.1` does not). Use a **literal string** (see T9). |
| `tab` | Module list category | Free string; the category keys known to the legacy list (`controllers/admin/AdminModulesController.php`, 1.7.8 and 8.1) include `administration`, `front_office_features`, `payments_gateways`, `shipping_logistics`, `checkout`, `seo`, `emailing`, `pricing_promotion`, `others`. That controller no longer exists in 9.1.4. |
| `author` | Lists, `config.xml` | Display only. |
| `need_instance` | `Module::getModulesOnDisk($use_config = true)` | Base default is **1**. With `0` and a fresh `config.xml`, the legacy listings build the entry from XML and do **not** instantiate the class. Set `1` only if the constructor computes `$this->warning`. |
| `bootstrap` | `AdminModulesController` (1.7.8, 8.1): `$this->bootstrap = (bool) $module->bootstrap` before rendering `getContent()` | Not referenced by the 9.1.4 `ModuleController::configureModuleAction`. Keep `true`. |
| `ps_versions_compliancy` | `Module::__construct()` (normalisation), `Module::checkCompliancy()` in `install()` | See next subsection. Not consulted at enable, upgrade or hook execution. |
| `dependencies` | `Module::install()` | Each name must have a row in `ps_module` (case-insensitive, any state) or install fails with the full list in the message. Core does not stop the dependency from being uninstalled later. |
| `controllers` | `installControllers()` / `uninstall()` | Creates/deletes `ps_meta` rows `module-<name>-<controller>` (configurable = 1). |
| `displayName`, `description`, `confirmUninstall` | Lists, `config.xml`, uninstall modal | Set **after** `parent::__construct()`: translation needs `$this->name` and the context the parent sets. `[docs]` tutorial: "must be placed after the definition of `$this->name` and before any use of translation". |
| `tabs` (protected, `getTabs()`) | `ModuleTabRegister::registerTabs()` | Present on all three. See §5. |
| `module_key`, `author_uri` | — | Marketplace identifiers; no core logic. |
| `warning` | "modules to configure" notification | Any non-empty value flags the module as needing configuration. |

What `parent::__construct()` does `[core]`: normalises `ps_versions_compliancy`; binds
`$this->context` and a Smarty data object; if `name` is set, loads from a per-request static cache of
`ps_module` ⨝ `ps_module_shop` the keys `id_module` → `$this->id`, and `active` (1 when a
`module_shop` row exists for the **current context shop**); sets `_path` and `local_path`.
`$this->id` stays `null` when the module is not installed. `$this->database_version` is **not**
filled by the constructor (only on the `stdClass` items of `getModulesOnDisk()`).

On 8.1 and 9.1 passing a `$name` argument to `Module::__construct($name)` triggers
`Tools::displayParameterAsDeprecated('name')` — always call `parent::__construct()` without arguments.

### `ps_versions_compliancy`: how core normalises it

`checkCompliancy()` is plain `version_compare(_PS_VERSION_, min, '<') || version_compare(_PS_VERSION_, max, '>')`.
The constructor pads the bounds first, **differently per major**:

| Input | 1.7.8 result | 8.1 / 9.1 result |
|---|---|---|
| `min` `'1.7'` | `'1.7.0.0'` (length 3 → `.0.0`) | `'1.7.0.0'` (`str_pad(…, 7, '.0')` when first part < 8) |
| `min` `'1.7.8'` | `'1.7.8.0'` | `'1.7.8.0'` |
| `max` `'1.7'` | `'1.7.999.999'` | `'1.7.999.999'` |
| `max` `'1.7.8'` | `'1.7.8.999'` | `'1.7.8.999'` |
| `max` `'8.1'`, `'9.0'`, `'9.1'` | padded (irrelevant) | **not padded** ("Since v8, we don't pad versions") |
| key missing (set before parent) | `min` → `'1.4.0.0'`, `max` → `_PS_VERSION_` | same |

Consequence on 8+: `version_compare('8.1.6', '8.1', '>')` and even `version_compare('9.0.0', '9.0', '>')`
are **true** (PHP treats the longer version as greater), so `'max' => '8.1'` refuses every 8.1.x and
`'max' => '9.0'` refuses 9.0.0. Use `'max' => _PS_VERSION_` (convention of nearly every native module
`[native]`) or a deliberately high literal such as `'9.99.99'` (`[docs]` tutorial).

Set the array **before** `parent::__construct()`. Setting it after still works for the check, but
nothing fills a missing key then: an array with only `min` makes `checkCompliancy()` read an
undefined `max` and install is refused as "not compliant".

---

## 3. What `Module::install()` does, in order

Identical skeleton on the three versions; differences are marked.

1. `Hook::exec('actionModuleInstallBefore', ['object' => $this])`.
2. **9.1 only:** writes a "Starting module install" log entry, then `if ($this->_errors) return false;`.
3. `Validate::isModuleName($this->name)` → else error.
4. `checkCompliancy()` → else "The version of your module is not compliant with your PrestaShop version."
5. `dependencies` check.
6. Already installed? → "This module has already been installed."
7. **9.1 only:** unless `PS_DISABLE_MODULE_OVERRIDES` is set, `ModuleOverrideChecker::hasOverrideConflict(<module>/override)` → refuse *before writing anything*.
8. `installControllers()` (meta rows for `$this->controllers`).
9. `INSERT ps_module (name, active = 1, version)`; `$this->id = Insert_ID()`; clears the `Module::isInstalled…` / `getModuleIdByName_…` static cache entries.
10. `$this->enable()` — inserts `ps_module_shop` rows for the context shops and **installs overrides**. 1.7.8 ignores the return value; **8.1 / 9.1 `return false`** if it fails (the `ps_module` row stays).
11. Creates four `authorization_role` slugs `ROLE_MOD_MODULE_<NAME>_{CREATE,READ,UPDATE,DELETE}` and copies `module_access` from profiles that hold `ROLE_MOD_TAB_ADMINMODULESSF_<action>`.
12. `Group::addRestrictionsForModule()` for all shops.
13. `Hook::exec('actionModuleInstallAfter', …)`; module translations update unless disabled (the adapter disables it: `Module::updateTranslationsAfterInstall(false)`).

Then, **outside** the legacy class, the manager dispatches `ModuleManagementEvent::INSTALL`
(1.7.8: always, even when `install()` returned false; 8.1 / 9.1: only on success) → tabs are
registered (§5) and caches cleared (§12).

Your own steps (tables, hooks, configuration) run in *your* `install()` after `parent::install()`
returned true — `registerHook()` returns false while `$this->id` is not numeric `[core]`
`Hook::registerHook()`.

### When a step fails

| Failure | What is left behind | What the merchant sees |
|---|---|---|
| Steps 2–8 | Nothing (step 8 failure calls `uninstallOverrides()`) | Message from `$this->_errors` |
| Step 10 on 8.1 / 9.1 (override cannot be applied) | `ps_module` row, no `module_shop` row | Install error; module listed as installed-but-disabled |
| Step 10 on 1.7.8 | Module installed **without** its override and without `module_shop` rows, `install()` continues and can return true | Nothing — silent |
| Your code after `parent::install()` returns false | Everything core wrote in steps 8–12 | Error; **the next "Install" click runs the upgrade path and reports success** (T1) |
| Exception thrown from `install()` | Same partial state | BO: "Cannot install module X. <message>" (`catch (Exception)`); a PHP `Error` is not caught there |

Error text shown in BO/CLI comes from `ModuleManager::getError()`: **1.7.8 and 8.1 show only the
last element** of `$module->getErrors()` (`array_pop`), 9.1 joins all with `', '`. With no error:
"Unfortunately, the module did not return additional details."

---

## 4. How to write `install()` and `uninstall()`

```php
public function install()
{
    if (!parent::install()) {
        return false;
    }
    if (!$this->installDb()
        || !$this->registerHook(array('displayHeader', 'actionValidateOrder'))
        || !Configuration::updateValue('MYMODULE_ENABLED', 1)
    ) {
        $this->_errors[] = $this->l('Installation step failed, see the PrestaShop log.');
        parent::uninstall();      // roll back the ps_module row, hooks, roles (T1)
        return false;
    }

    return true;
}

public function uninstall()
{
    // order states, carriers and business data stay (see §11)
    return parent::uninstall()
        && Configuration::deleteByName('MYMODULE_ENABLED');
}
```

- Roll back only **after** `parent::install()` succeeded. If the parent failed because the module is
  already installed, `$this->id` is the live module's id — calling `uninstall()` there would remove it.
- `registerHook()` accepts a string or an array on all three, is idempotent (already registered →
  skipped), appends at the last position, and auto-creates an unknown hook name in `ps_hook`.
- `Module::uninstall()` `[core]` removes: overrides, every `hook_module` row and hook exception,
  `meta` rows of `$this->controllers`, all `module_shop` rows, the module's authorization roles and
  `module_access`, group restrictions, the `ps_module` row. It fires `actionModuleUninstallBefore` /
  `…After`. It does **not** touch configuration keys, your tables, `ps_hook` rows you created, order
  states, carriers, files outside the module folder.
- The manager then dispatches `UNINSTALL` unconditionally → every `ps_tab` row whose `module`
  column equals the module name is deleted (`ModuleTabUnregister`), whether declared in `$tabs` or
  created by hand with `$tab->module = $this->name`.
- Both methods **must return a boolean**; the adapter casts `(bool) $instance->install()`, so a
  forgotten `return` is a failed install.
- `Configuration::deleteByName()` returns false for an invalid key name but true when the key does
  not exist — safe to chain.

`postInstall()` exists on 8.1 and 9.1 only and is called **only by the shop installer**
(`src/PrestaShopBundle/Install/Install.php`), never by the BO or CLI install. Do not put logic there.

---

## 5. Admin tabs / menu entries

Two mechanisms, both valid on all three versions; details of the menu tree in [[back-office]].

**Declarative `$tabs`** — read by `ModuleTabRegister::registerTabs()` on the `INSTALL` event
(code identical on the three trees apart from type hints):

```php
$this->tabs = array(
    array(
        'class_name' => 'AdminMymoduleOrders',       // required; controllers/admin/AdminMymoduleOrdersController.php
        'name' => array('en' => 'My orders', 'id' => 'Pesanan saya'), // or a plain string
        'parent_class_name' => 'AdminParentThemes',  // optional
        'visible' => true,                           // false = hidden tab (active = 0)
        'icon' => 'shopping_cart',                   // optional
        // 'route_name' => 'mymodule_orders', 'wording' => '…', 'wording_domain' => '…'
    ),
);
```

Verified behaviour `[core]` `src/Adapter/Module/Tab/ModuleTabRegister.php`:
- Keys read: `class_name` (mandatory), `name`, `visible` (default true), `route_name`, `icon`,
  `parent_class_name` (`ParentClassName` still accepted, logged as deprecated), `wording`,
  `wording_domain`. `name` array keys are matched against each language's `locale`, then
  `language_code`, then `iso_code`; no match → first element; no `name` → the class name.
- **Undeclared controllers are registered too**: every `controllers/admin/*Controller.php` whose
  content matches `/Controller\s+extends\s+/i`, and every `_legacy_controller` found in
  `config/routes.yml`, gets an invisible tab if no tab with that class name exists.
- No `parent_class_name` + visible → parent is the tab `DEFAULT`; invisible → `id_parent = 0`.
- If the chosen parent has no children yet, core clones it as `<Parent>_MTR`, and re-parents the
  original under the clone (`ModuleTabRegister::SUFFIX`). Rows ending in `_MTR` are expected.
- A tab whose class name already exists throws "Cannot register tab … because it already exists";
  every exception is **only logged** — install still succeeds without the tab.
- A declared tab with neither a `route_name` nor a matching controller file throws (logged):
  `Class "XController" not found in controllers/admin nor routing file`.
- Enable/disable flips `ps_tab.enabled` for all rows of the module; uninstall deletes them.

**Tabs are never (re)registered on upgrade.** A controller or menu entry added in version N+1 needs
its tab created in the upgrade script (legacy `Tab`, same fields core uses):

```php
if (!Tab::getIdFromClassName('AdminMymoduleNew')) {
    $tab = new Tab();
    $tab->class_name = 'AdminMymoduleNew';
    $tab->module = $module->name;          // makes core delete/enable/disable it with the module
    $tab->id_parent = 0;
    $tab->active = 0;                      // hidden; 1 + a parent id for a menu entry
    $tab->enabled = 1;
    $tab->name = array();
    foreach (Language::getLanguages(false) as $lang) {
        $tab->name[(int) $lang['id_lang']] = 'My new page';
    }
    $ok = (bool) $tab->add();
}
```

`Tab::getIdFromClassName()` returns `false` when absent; `Tab::add()` resets the lookup cache and
grants access through `Tab::initAccess()`. The `Tab` fields `module`, `route_name`, `enabled`,
`icon`, `wording`, `wording_domain` exist on all three; `hide_host_mode` only on 1.7.8.

---

## 6. `enable()`, `disable()`, reset

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `enable()` inserts `module_shop` rows for `Shop::getContextListShopID()` | yes | yes | yes |
| `enable()` installs overrides, `disable()` removes them | yes | yes | yes (skipped when `PS_DISABLE_MODULE_OVERRIDES`; conflict pre-check) |
| Updates `ps_module.active` | no (stays 1) | yes (`disable` → 0 when no shop association is left) | yes |
| Hook fired | — | — | `actionModuleEnable` / `actionModuleDisable` (`['module' => $this]`, fired at the **start**, before any check) |
| Manager hook before action | — | `actionBeforeEnableModule` / `actionBeforeDisableModule` (`['moduleName' => …]`) | same |
| Tabs | `ps_tab.enabled` toggled | same | same |

A disabled module keeps its `ps_module` row, hooks registrations, tables and configuration; only
`module_shop` rows (and overrides) go. `Module::isEnabled($name)` = a `module_shop` row exists for
the current context shop. The adapter calls `$instance->enable()` / `disable()`, so overriding them
works on all three — but core also calls `enable()` from inside `install()` and `disable(true)`
from inside `uninstall()`, so an override must tolerate both situations, keep the signature
`($force_all = false)` and return the parent's result.

**Reset.** `ModuleManager::reset($name, $keepData = false)`:

| Caller | keep-data flag | Result |
|---|---|---|
| BO "Reset" button, `prestashop:module reset` (all three) | `false` (only the name is passed) | `uninstall($name) && install($name)` — your `uninstall()` then your `install()` |
| 1.7.8 with `$keep_data = true` | — | if the module defines `reset()`: `UNINSTALL` event, `$module->reset()`, `INSTALL` event |
| 8.1.6 with `$keepData = true` | — | branch tests `method_exists($adapterModule, 'reset')` on the adapter object, which has no such method → **always** uninstall + install |
| 9.1.4 with `$keepData = true` (e.g. the CQRS `ResetModuleCommand`, whose default is `keepData = true`, used by the Admin API) | — | if the module defines `reset()`: `$module->reset()` then `RESET` event; else uninstall + install |

So on the pinned versions a merchant clicking **Reset destroys whatever `uninstall()` destroys**.
Native modules still ship a `reset()` (`ps_mainmenu`, `productcomments`, `ps_emailalerts` `[native]`),
which only matters for callers that pass keep-data. Design `uninstall()` with that in mind (§11).

---

## 7. Install SQL patterns

```php
protected function installDb()
{
    $sql = array();
    $sql[] = 'CREATE TABLE IF NOT EXISTS `' . _DB_PREFIX_ . 'mymodule_item` (
        `id_mymodule_item` INT(10) UNSIGNED NOT NULL AUTO_INCREMENT,
        `id_order` INT(10) UNSIGNED NOT NULL,
        `reference` VARCHAR(64) NOT NULL,
        `date_add` DATETIME NOT NULL,
        PRIMARY KEY (`id_mymodule_item`),
        UNIQUE KEY `uniq_order` (`id_order`)
    ) ENGINE=' . _MYSQL_ENGINE_ . ' DEFAULT CHARSET=utf8mb4';

    foreach ($sql as $query) {
        if (!Db::getInstance()->execute($query)) {
            return false;
        }
    }

    return true;
}
```

- `_DB_PREFIX_` always; `_MYSQL_ENGINE_` is defined in `config/bootstrap.php` on all three from the
  `database_engine` parameter `[core]`.
- Connection charset is `utf8mb4` on all three (`classes/db/DbPDO.php`, `DbMySQLi.php`). Core tables
  are created with `DEFAULT CHARSET=utf8mb4` plus `COLLATE <database collation>` **only when** the
  database collation is `utf8mb4_general_ci` or `utf8mb4_unicode_ci`
  (`src/PrestaShopBundle/Install/Install.php`), so the collation of core string columns differs from
  shop to shop. Join module tables to core tables on integer ids, not on strings; if a string join
  is unavoidable, add an explicit `COLLATE` in the query.
- One statement per `execute()` call, checked one by one (`psgdpr/sql/install.php` `[native]`).
  `productcomments` `[native]` keeps an `install.sql` with `PREFIX_` / `ENGINE_TYPE` placeholders and
  replaces them before splitting — the same convention core's own installer uses.
- `CREATE TABLE IF NOT EXISTS` / `DROP TABLE IF EXISTS` so a retry after a partial install does not
  fail (`[docs]` good practices).
- Never alter core tables (`[docs]` validation checklist) — add a side table keyed by the core id.
- The install SQL must describe the **latest** schema: upgrade scripts do not run on a fresh install.

---

## 8. Upgrades

### How core picks and runs the scripts `[core]` `Module::loadUpgradeVersionList()`, `runUpgradeModule()`

Same code on the three versions:

1. Precondition: file version > `ps_module.version` (`Tools::version_compare`, which first aligns the
   number of dot-parts). 1.7.8 / 8.1 read the file version from the **instantiated class**; 9.1 reads
   it by **static parsing** of the main file (`Module::getModuleVersion()` → `ModuleParser`, fallback
   `config.xml`, fallback the instance).
2. Scans `modules/<name>/upgrade/` for `*.php` except `index.php`. The name is split on `-`: exactly
   **two parts** are required and the second, minus `.php`, is the script version. The part before
   the dash is not checked — native modules ship `install-2.4.0.php`, `upgrade-2.3.1.php` and
   `Upgrade-4.0.0.php` side by side `[native]` `ps_emailalerts`, `productcomments`, `ps_eventbus`.
3. A script is selected when `registered_version < script_version <= file_version`.
4. Selected scripts are sorted with `version_compare` and `include`d one by one.
5. For each, core calls `upgrade_module_<version with dots → underscores>($module)` or
   `upgradeModule<version with dots removed>($module)`. The name derives from the **file name's**
   version string: `upgrade-1.2.php` → `upgrade_module_1_2`, not `upgrade_module_1_2_0`.
6. Truthy return → next script, and `ps_module.version` is set to that script's version at the end.
7. Falsy return (including a missing function or a forgotten `return true`) →
   **`$this->disable()`**, stop, message "To prevent any problem, this module has been turned off".
8. No script selected → `ps_module.version` is simply set to the file version.
9. If one of the two candidate function names already exists before the `include` → no script runs,
   message "Module %s cannot be upgraded this time: please refresh this page to update it."

Then the manager (`ModuleDataUpdater::upgrade()` on 1.7.8, `ModuleManager::upgradeMigration()` on
8.1 / 9.1) calls `Module::upgradeModuleVersion($name, $fileVersion)` **unconditionally** and returns
`!count($module->getErrors())`. So after a failed script the database version is already the new
one: **the failed script is never offered again**, and the module is disabled.

9.1 additionally fires `actionModuleUpgradeAfter` (`module_name`, `old_version`, `new_version`) from
`upgradeModuleVersion()` when the run succeeded, and logs start/success. 8.1 and 9.1 first call
`Hook::disableHooksForModule($idModule)` — **the module's hooks are not executed for the rest of
that request** — and then exec `actionBeforeUpgradeModule` (`moduleName`, `source`).

### When upgrades run — and when they silently do not

| Situation | Scripts run? |
|---|---|
| BO "Upgrade" button (shown when `ps_module.version` < version on disk) | yes |
| Zip upload of a newer version over an installed module | yes — `install()` reroutes to `upgrade()`; see the stale-class caveat below |
| `bin/console prestashop:module upgrade <name>`; also `… install <name>` when already installed | yes |
| Files replaced by FTP / git / deploy tool | **no**, until one of the above happens. New code runs against the old schema meanwhile. |
| Fresh install, or BO "Reset" (uninstall + install) | **no** — `install()` must build the final schema itself |
| Version in the main file not raised | no |
| Script version > `$this->version`, or ≤ the stored version | no — a script added later for an old version never runs on shops already past it |
| File name with a second dash (`upgrade-1.2.0-beta.php`) or no dash | no — ignored |
| A previous run of that script returned false | no — stored version was bumped anyway |
| Module disabled | yes (the manager only requires "installed") |

**Stale class during a zip upload.** PHP cannot redeclare a class. If the old main class was already
loaded in the request that extracts the new files, then on 1.7.8 / 8.1 `$module->version` still
reports the **old** version, `needUpgrade()` finds nothing, and the merchant must click "Upgrade"
afterwards. 9.1 introduced `ModuleParser` for exactly this ("once the class has been included it
remains in the same state during the whole process" — class docblock,
`src/Core/Module/Parser/ModuleParser.php`). On every version the `$module` object handed to the
upgrade function can be an instance of the **old** class: do not call methods that only exist in
the new main file.

### Template

```php
<?php
// upgrade/upgrade-1.3.0.php
if (!defined('_PS_VERSION_')) {
    exit;
}

function upgrade_module_1_3_0($module)
{
    $db = Db::getInstance();
    $table = _DB_PREFIX_ . 'mymodule_item';

    // idempotent column add
    $exists = $db->executeS('SHOW COLUMNS FROM `' . bqSQL($table) . '` LIKE \'status\'');
    if (empty($exists)
        && !$db->execute('ALTER TABLE `' . bqSQL($table) . '` ADD `status` TINYINT(1) UNSIGNED NOT NULL DEFAULT 0')
    ) {
        return false;
    }

    // hooks added in this version: install() is not re-run on upgrade
    return (bool) $module->registerHook('actionOrderStatusPostUpdate');
}
```

Same shape as `ps_checkout/upgrade/upgrade-8.3.5.0.php` (`SHOW COLUMNS` then `ALTER`) and
`ps_emailalerts/upgrade/upgrade-2.4.0.php` (configuration migration + `registerHook`) `[native]`.

### Stored version vs file version

- Stored: `ps_module.version`. File: `$this->version`. A normal instance has no knowledge of the
  stored one; read it when you need it:

```php
$stored = Db::getInstance()->getValue(
    'SELECT `version` FROM `' . _DB_PREFIX_ . 'module` WHERE `name` = \'' . pSQL($this->name) . '\'',
    false
);
$pending = Tools::version_compare((string) $stored, $this->version, '<');
```

- `Module::upgradeModuleVersion($name, $version)` (public static, all three) writes it.
- When the stored version is empty for an installed module, core sets it to the file version without
  running any script (`Module::initUpgradeModule()`).

---

## 9. Hooks: install time vs upgrade time vs core upgrade time

- New hook in a new module version → `registerHook()` in the upgrade script (`[docs]` "Enabling the
  Auto-Update"); removed hook → `$module->unregisterHook('hookName')`. `Module::unregisterHook()`
  forwards to `Hook::unregisterHook()`, which accepts a hook **id or name** on all three and resolves
  a name with aliases off (`Hook::getIdByName($name, false)`).
- Registering a hook whose `hook<Name>()` method is missing: silent on 1.7.8; on 8.1 / 9.1 a
  `PrestaShopModuleException` in dev mode and a logged warning otherwise (`Hook::registerHook()`),
  unless the module implements `WidgetInterface`.
- **The shop's own upgrade does not re-run your `install()`.** A registration chosen by
  `version_compare(_PS_VERSION_, …)` at install time is frozen at the PrestaShop version the shop had
  that day. A shop installed on 8.1 and later moved to 9.1 never gets the 9-side hooks. Re-sync when
  the core version changes:

```php
protected function syncHooks()
{
    if (Configuration::getGlobalValue('MYMODULE_HOOKS_PS') === _PS_VERSION_) {
        return;
    }
    $this->registerHook($this->getHookList());   // version-branched list, idempotent
    Configuration::updateGlobalValue('MYMODULE_HOOKS_PS', _PS_VERSION_);
}
```

  Call it from `getContent()` and from a cheap back-office hook the module already has; call
  `getHookList()` from `install()` too so there is one source of truth. Version-branch rules for
  individual hooks: [[hooks]], [[cross-version-patterns]].

---

## 10. `getInstanceByName`, `isInstalled`, `isEnabled`

| Call | Returns | Caveats |
|---|---|---|
| `Module::getInstanceByName($name)` | Instance, or `false` | Only checks that `modules/<name>/<name>.php` exists and declares class `<name>` — returns an instance for a module that is **not installed** (`->id` null) or **disabled** (`->active` 0). Instances are cached per request in `Module::$_INSTANCE`. Invalid name in dev mode: `die()` on 1.7.8 / 8.1, `PrestaShopException` on 9.1. An override class `<name>Override` in `override/modules/<name>/<name>.php` wins. |
| `Module::getInstanceById($id)` | Instance or `false` | Name looked up in `ps_module`. |
| `Module::isInstalled($name)` | bool | Row in `ps_module`. `@deprecated since 1.7` in the docblock, present on all three. |
| `Module::isEnabled($name)` | bool | Row in `ps_module_shop` for `Context::getContext()->shop->id`. Result memoised per request under `Module::isEnabled<name>`. |
| `$module->active` | 0/1 | Same information for the current context shop, computed in the constructor. |
| `$manager->isInstalled($name)` / `isEnabled($name)` | bool | On the object from `ModuleManagerBuilder::getInstance()->build()`; all three. |

To talk to another module safely: `Module::isEnabled('x')` first, then `getInstanceByName('x')`, then
`method_exists()` / `is_callable()` — and wrap the call in `try { … } catch (\Throwable $e)`.

Removed helpers to avoid: `Module::isModuleTrusted()` (1.7.8 only), `isEnabledForMobileDevices()`
(gone in 9.1), `Tools::generateIndex()` (gone in 9.1), the three-argument
`getModulesOnDisk($use_config, $logged_on_addons, $id_employee)` (8+ is `($use_config, $id_employee)`).

---

## 11. Uninstall hygiene, and data that must survive

Because the BO "Reset" is uninstall + install (§6) and merchants uninstall to "fix" things, decide
per data class:

| Data | On uninstall | Why |
|---|---|---|
| Settings (`Configuration` keys) | Delete (`Configuration::deleteByName`) | Otherwise stale values resurface on reinstall. Prefix keys with the module name (`[docs]` checklist). |
| Tabs, hooks, meta, roles | Nothing to do | Core removes them (§4). |
| Cache/working tables, queues | `DROP TABLE IF EXISTS` | Reproducible. |
| Business records tied to orders/customers (payment transactions, shipment labels, consents) | **Keep**, or drop only behind an explicit "delete all data" setting | A reset or reinstall must not erase the merchant's history. |
| Order states created by the module | **Keep** and keep the configuration key holding the id | Orders still reference the id. On install, reuse instead of creating a duplicate: load the stored id, check `Validate::isLoadedObject($state) && $state->module_name === $this->name` — pattern of `ps_cashondelivery::installOrderState()` `[native]`, which has no `uninstall()` at all. `OrderState` has `module_name`, `deleted`, `unremovable` on all three. |
| Carriers | Soft-delete (`deleted = 1`), never hard-delete | Orders reference them → [[carrier-modules]]. |
| Files written outside the module folder | Delete what you created | Core removes nothing. |
| Overrides | Nothing to do | `uninstallOverrides()`. |

---

## 12. Overrides shipped in `override/`

Mechanics `[core]` `Module::installOverrides()`, `addOverride()`, `removeOverride()`:
- Every PHP file under `<module>/override/` whose class has a `<Class>Core` in the class index (or
  names an installed module) is merged into the shop's root `override/` **on enable** (thus on
  install) and removed **on disable** and uninstall.
- If the target override file already exists, core `eval()`s both files, refuses when a method,
  property or constant is already defined there, and otherwise splices the module's members in,
  tagging each with a `module: / date: / version:` comment used later for removal.
- The class index is regenerated afterwards (`Tools::generateIndex()` on 1.7.8,
  `PrestashopAutoload::getInstance()->generateIndex()` on 8.1 / 9.1).

Why to avoid them: one method can be overridden by one module only; a conflict means install
failure (8.1 / 9.1) or a silently missing override (1.7.8, §3); disabling the module rewrites files
in the shop root; the merged code runs for every request even on pages the module never touches;
core signatures differ between 1.7.8, 8.1 and 9.1 so one override file cannot be right everywhere;
marketplace review discourages them (`[docs]` overrides page: "not recommended … in a module that you
intend to distribute"). 9.1 adds a pre-flight conflict check, the configuration key
`PS_DISABLE_MODULE_OVERRIDES`, and `prestashop:module … --skip-overrides` (`[docs]`: since 9.1.1).
Use hooks, service decoration ([[services-di]]) or your own classes instead.

---

## 13. `config.xml`

- Generated by core, not by you: `Module::_generateConfigXml()` writes `config.xml` (or
  `config_<iso>.xml` when the BO language is not English) into the module folder whenever
  `Module::getModulesOnDisk()` finds it missing or **older than the main file** (`filemtime`
  comparison). Content: `name`, `displayName`, `version`, `description`, `author`, `tab`,
  `confirmUninstall`, `is_configurable` (1 when `getContent()` exists), `need_instance`,
  `limited_countries`.
- Read by: `getModulesOnDisk($use_config = true)` (legacy lists, `Dispatcher::getModuleControllers()`)
  when the file is fresh and `need_instance` is 0; and on 9.1 as the fallback of
  `Module::getModuleVersion()`.
- Stale when its mtime is newer than the main file but its content is older — typical after a
  checkout, an rsync or a zip that carries an outdated `config.xml`. Effects: wrong name/version in
  legacy listings; on 9.1, a wrong version whenever the static parser cannot read the constructor.
- `config_*.xml` files are runtime artefacts: git-ignore them (`ps_wirepayment/.gitignore` `[native]`)
  and never ship them. Shipping `config.xml` is optional; if shipped it must match the main file
  (the marketplace validator compares the two — [[distribution-quality]]).

---

## 14. Cache and class-index effects after install

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Symfony cache cleared (by `ModuleManager::checkAndClearCache()` on 1.7.8, `Core\Module\EventSubscriber` on 8.1 / 9.1) after | any successful manager action | `INSTALL`, `UNINSTALL`, `UPGRADE` events only | every module event incl. enable / disable / upload / delete, and a `PRE_ACTION` event before each action |
| How | shutdown function runs `cache:clear --no-optional-warmers` | shutdown function: `cache:clear --no-warmup` for prod and dev, then `cache:warmup` prod | shutdown function clears the Admin, Admin API and Front kernels for prod and dev, with time and memory limits lifted |
| Hook at the end | `actionClearSf2Cache` | same | same |

- The clearing happens at **shutdown of the request that ran the action**. Until then the compiled
  container is the old one: a module's own `config/services.yml` services and `config/routes.yml`
  routes are not available inside its `install()` (services are loaded for active modules on
  1.7.8 / 8.1 and for installed modules on 9.1, at container build time — `LoadServicesFromModulesPass`
  / `kernel.active_modules`, `prestashop.installed_modules`). Do install work with `Db`,
  `Configuration`, ObjectModel or classes you instantiate yourself.
- Core's legacy container builder includes `modules/<name>/vendor/autoload.php` for active (1.7.8,
  8.1) or installed (9.1) modules (`src/Adapter/ContainerBuilder.php`). During install the module is
  neither — hence the `require_once` in the main file.
- The class index only matters for overrides (§12). Module classes are never in it.
- Smarty compile/cache directories are not cleared by a module install.

---

## 15. Console commands

One command, `prestashop:module`, registered by `src/PrestaShopBundle/Command/ModuleCommand.php`:

```
php bin/console prestashop:module <action> <module name> [<file path>]
```

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Actions | `install`, `uninstall`, `enable`, `disable`, `enable_mobile`, `disable_mobile`, `reset`, `upgrade`, `configure` | `install`, `uninstall`, `enable`, `disable`, `enableMobile`, `disableMobile`, `reset`, `upgrade`, `configure`, `delete` | `install`, `uninstall`, `enable`, `disable`, `reset`, `upgrade`, `configure`, `delete` |
| Options | — | — | `--skip-overrides` |
| `prestashop:translation:export-module <module> [<locale>] [-a\|--auto-install]` | — | — | yes (`ExportModuleTranslationsCommand.php`) |

- **Exit code is 0 even when the action fails** on all three: `execute()` returns 1 only for an
  unknown action and otherwise ends with `return 0` after printing either
  "`<Action> action on module <name> succeeded.`" or "`Cannot <action> module <name>. <details>`".
  Scripts and CI must match the output text (or check `ps_module`), not `$?`. Exceptions (e.g.
  "The module %module% must be installed first") do produce a non-zero exit.
- The command sets `Context::getContext()->employee = new Employee(42)` when no employee is present
  ("even a non existing employee is fine"). In CLI there is no controller, cookie or logged-in
  employee: `install()` must not depend on `$this->context->controller`, `->cookie` or
  `->employee->id`.
- `upgrade` takes no zip: it runs the scripts for files already on disk.
- `configure <module> [file.yml]` runs the Self Configurator (`[docs]` "Configure with CLI");
  module-defined commands belong to [[cron-cli-integrations]].

---

## 16. Only for multistore-aware modules

- `enable()` / `disable()` act on `Shop::getContextListShopID()`; `install()` enables for the context
  shops only. Native modules start `install()` with
  `if (Shop::isFeatureActive()) { Shop::setContext(Shop::CONTEXT_ALL); }` (`ps_linklist` `[native]`,
  `[docs]` tutorial).
- `registerHook($name, $shop_list = null)` registers for **all** shops when the list is null.
- `uninstall()` calls `disable(true)` (all shops). `Configuration::deleteByName()` deletes the key
  for every shop and group.

---

## Per-version matrix

| Behaviour | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Manager class | `Core\Addon\Module\ModuleManager` | `Core\Module\ModuleManager` | `Core\Module\ModuleManager` |
| `install()` signature on the manager | `install($source)` | `install(string $name, $source = null)` | same as 8.1 |
| `upgrade()` signature on the manager | `upgrade($name, $version = 'latest', $source = null)` | `upgrade(string $name, $source = null)` | same as 8.1 |
| `install()` aborts when `$this->_errors` is already non-empty | no | no | **yes** |
| Override conflict pre-check before writing | no | no | yes |
| `enable()` failure aborts `install()` | no (silent) | yes | yes |
| `INSTALL` event (tabs) dispatched when install failed | yes | no | no |
| `ps_module.active` maintained by enable/disable | no | yes | yes |
| `actionBeforeInstallModule` / `…Uninstall…` / `…Upgrade…` / `…Enable…` / `…Disable…` / `…Reset…Module` | — | yes | yes |
| `actionModuleEnable`, `actionModuleDisable`, `actionModuleUpgradeAfter` | — | — | yes |
| `postInstall()` method on `Module` | — | yes (installer only) | yes (installer only) |
| Module `reset()` reachable with keep-data | yes | no (dead branch) | yes |
| Error shown from `$this->_errors` | last one | last one | all, comma-joined |
| File version used for upgrade detection | instance property | instance property | static parse → `config.xml` → instance |
| Install/upgrade/uninstall written to the PrestaShop log | no | no | yes |
| Zip handling | extract to a sandbox, require **exactly one** top-level folder containing `<name>.php`, mirror into `modules/` | first entry matching `name/name.php` gives the name; whole archive extracted straight into `modules/` | same as 8.1 |
| Stale files from the previous version removed on zip upgrade | no | no | no |
| Global `PrestaShopAutoload` | yes | deprecated wrapper | removed (`PrestaShop\Autoload\PrestashopAutoload`) |
| `Tools::generateIndex()` | yes | yes | removed |
| Legacy `AdminModulesController` | yes | yes | removed |
| CLI mobile actions | `enable_mobile` | `enableMobile` | removed |

---

## Traps

- **T1 — Returning false after `parent::install()` leaves a half-installed module, and the retry
  "succeeds".** The `ps_module` row exists, so the next install click (or CLI `install`) takes the
  upgrade path, finds nothing to upgrade and returns true — tables and hooks were never created. All
  three versions. Safe pattern: roll back with `parent::uninstall()` (or `$this->uninstall()`, as
  `ps_linklist` `[native]` does) before returning false, and make every install step idempotent.
- **T2 — A failed upgrade script is never retried.** The stored version is bumped regardless and the
  module is disabled. All three. Make scripts idempotent, catch what can be caught, return false only
  for unrecoverable states, and plan a follow-up script in the next version to repair shops that
  failed.
- **T3 — Upgrade function name mismatch disables the module.** `upgrade-1.2.php` needs
  `upgrade_module_1_2`; a typo or a missing `return true` is a "failed upgrade". All three.
- **T4 — Schema changes placed only in an upgrade script.** Fresh installs and resets skip upgrade
  scripts. Put every change in both the install SQL and a script.
- **T5 — New tabs, hooks and configuration defaults added in a later version.** None of them is
  applied by an upgrade unless the script does it; `$tabs` is read at install only.
- **T6 — `max` of `ps_versions_compliancy` written as `'8.1'` / `'9.0'` / `'9.1'`.** Unpadded on 8+,
  so every patch release is "not compliant". Works on 1.7.8, fails on 8.1 / 9.1.
- **T7 — Adding to `$this->_errors` before `parent::install()`** (constructor checks, pre-flight
  warnings) blocks installation on 9.1 only. Collect such messages in `$this->warning` or your own
  property.
- **T8 — Version string longer than 8 characters.** `ps_module.version` is `VARCHAR(8)` and the
  legacy `Db` connection runs `SET SESSION sql_mode = ''` (`classes/db/DbPDO.php`, `DbMySQLi.php`), so
  the value is **silently truncated**: stored ≠ file version forever, and the BO keeps offering an
  upgrade. All three.
- **T9 — Non-literal `$this->version`.** On 9.1 the static parser only understands literals, class
  constants (`self::VERSION`), `define`d constants and arrays, assigned at the top level of
  `__construct` in the main file; anything else (a method call, an assignment inside an `if`, a
  constructor inherited from a base class → "Module constructor not found") falls back to
  `config.xml`, then to the instance. `ps_accounts` `[native]` keeps a literal next to its constant
  with the comment that the marketplace does not evaluate the constant either.
- **T10 — Calling new methods on `$module` inside an upgrade script.** The object can be an instance
  of the old class (§8). Keep scripts self-contained: `Db`, `Configuration`, `Tab`, `registerHook()`
  and code defined in the script file itself.
- **T11 — Trusting the CLI exit status.** Always 0 for a failed action (§15).
- **T12 — Relying on `reset()` to preserve data.** BO Reset calls uninstall + install (§6).
- **T13 — Version-branched hook registration frozen at install time** (§9).
- **T14 — Zip upgrades never delete files.** 1.7.8 mirrors with `override` but no delete; 8.1 / 9.1
  extract over the existing folder. A class or template removed in the new version stays on disk and
  can still be loaded (a front controller file deleted from the new release stays reachable by
  URL). Remove dead files explicitly in an upgrade script.
- **T15 — Using the module's Symfony services, routes or Doctrine entities inside `install()`.** Not
  in the container yet (§14).
- **T16 — Only the last error is shown on 1.7.8 / 8.1.** Push the most useful message last, or push
  exactly one.
- **T17 — `Module::getInstanceByName()` treated as "installed and enabled".** It is neither (§10).
- **T18 — Declaring a tab in `$tabs` and also creating it by hand in `install()`.** `install()` runs
  first, so core's registration throws "already exists" (logged). Harmless but noisy; pick one.
- **T19 — Overrides on 1.7.8 fail silently** and leave the module installed but not enabled (§3).
- **T20 — Dependency listed in `dependencies` but disabled.** Install passes (only presence in
  `ps_module` is tested). Check `Module::isEnabled()` at run time.

## Tips and tricks

- Test the upgrade path the way a merchant hits it: install version N from a zip, upload the zip of
  N+1 through the BO (or drop the files and run `prestashop:module upgrade`), then assert on
  `ps_module.version`, `ps_module_shop` (not disabled) and the schema. A green fresh install proves
  nothing about upgrades, and vice versa.
- To re-run an upgrade script while developing: set `ps_module.version` back to the previous value
  and click Upgrade again; the script selection is purely `stored < script <= file`.
- Keep one private method returning the full hook list and call it from `install()`, from upgrade
  scripts and from the re-sync of §9 — three callers, one list.
- An upgrade script may define helper functions, but give them unique, module-prefixed names: all
  scripts of one run are `include`d into the same process, and a helper redeclared in two scripts is a
  fatal error.
- Upgrade file prefix is free; using `upgrade-` everywhere keeps `ls` sorted and matches the docs.
- `need_instance = 0` plus a constructor free of queries keeps legacy listings cheap; the
  constructor of every hooked module also runs on each front request that executes one of its hooks.
- In BO configuration, show a warning when the stored version is behind `$this->version` (snippet in
  §8): it turns "the new feature does nothing" support tickets into "click Upgrade".
- For a keep-data story that works on all three: keep business tables on uninstall and expose an
  explicit "Delete all module data" button in the configuration page that drops them.
- When an install must seed rows per language, iterate `Language::getLanguages(false)` (all
  languages, not only active ones) so a language enabled later already has its row; listen to
  `actionObjectLanguageAddAfter` for languages created afterwards.
- Wrap risky install/upgrade steps in `try { … } catch (\Throwable $e)`, log with
  `PrestaShopLogger::addLog($e->getMessage(), 3, null, 'Module', (int) $this->id)` and return false:
  the BO only catches `Exception`, so an `Error` would otherwise become a blank 500.

## Checklist — install / uninstall / upgrade done right

- [ ] `name` = folder = file = class; `version` literal, ≤ 8 chars; `ps_versions_compliancy` set
      before `parent::__construct()` with `max` = `_PS_VERSION_` or a high literal.
- [ ] `displayName` / `description` / `confirmUninstall` after `parent::__construct()`; constructor
      has no side effects and never fills `$this->_errors`.
- [ ] `install()`: `parent::install()` first; every later step idempotent; rollback with
      `parent::uninstall()` before returning false; returns a boolean.
- [ ] Install SQL = latest schema, `IF NOT EXISTS`, `_DB_PREFIX_`, `_MYSQL_ENGINE_`, `utf8mb4`, one
      statement per `execute()`.
- [ ] No service container, routes or Doctrine entities of the module used inside `install()`.
- [ ] `uninstall()`: configuration keys deleted; throw-away tables dropped; business data, order
      states and carriers kept; returns a boolean.
- [ ] Every version that changes schema, hooks, tabs or configuration has an
      `upgrade/upgrade-X.Y.Z.php` with `upgrade_module_X_Y_Z($module)` returning true, idempotent,
      self-contained, and the same change in the install path.
- [ ] Files removed in this version are deleted by the upgrade script.
- [ ] Upgrade tested from the previous public version by zip upload on 1.7.8, 8.1 and 9.1; module
      still enabled afterwards; `ps_module.version` equals the file version.
- [ ] CLI checks parse the output text, not the exit code.
- [ ] No `override/` folder unless there is no hook or service alternative.
- [ ] `config_*.xml` git-ignored; shipped `config.xml` (if any) regenerated from the final main file.

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/tutorial/ — constructor order, property meanings, `'max' => '9.99.99'` example — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/enabling-auto-update/ — upgrade folder, function naming, hooks in upgrades — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/module-file-structure/ — `config.xml` fields — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/overrides/ — override placement, distribution advice — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/development/components/console/prestashop-module/ — command arguments, `--skip-overrides` since 9.1.1 — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/configure-with-cli/ — `configure` action — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ — `IF NOT EXISTS`, do not alter core tables — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4) `install-dev/data/db_structure.sql` — `ps_module.version VARCHAR(8)`, `name varchar(64)` unique, table charset/collation placeholder — accessed 2026-12-23
- Native modules read as shipped with the three releases: `ps_linklist`, `ps_checkout`, `ps_accounts`, `ps_emailalerts`, `productcomments`, `ps_eventbus`, `ps_cashondelivery`, `ps_mainmenu`, `psgdpr`; https://github.com/PrestaShop/ps_wirepayment (`.gitignore`) — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
