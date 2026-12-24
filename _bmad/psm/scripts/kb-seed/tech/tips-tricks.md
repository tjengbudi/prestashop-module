# Tips and tricks for cross-version module development

Curated, source-checked tips for a module that must run unchanged on PrestaShop 1.7.8, 8.1 and 9.1. Every tip
stands alone: what to do, why, a hint of code, the versions it holds for, where it was verified, and the deep file
to open next. The last section lists popular advice that the three source trees contradict.

How to read a tip: `[core] path` = read in the core source of the versions named; `[native] module` = pattern taken
from a module shipped with the core; `[docs]` = official documentation or an upstream changelog listed under
Sources, not reproducible from the source trees. "all three" = 1.7.8.11, 8.1.6 and 9.1.4 behave the same.
Default assumption: single shop. The few shop-dimension points are in one marked subsection.

## Tips and tricks

### 1. Project setup and structure

**S1 — One name in four places.** Folder, main file, class and `$this->name` must be identical: the core loads
`modules/<name>/<name>.php` and instantiates the class called `<name>`. Lower-case letters and digits only;
underscores are discouraged because they do not map to translation domains `[docs]`. *all three*
`[core] classes/module/Module.php (getInstanceByName, coreLoadModule)` → [[module-lifecycle]]

**S2 — Assign `$this->version` as a literal, at the top level of `__construct()`.** 9.1 reads module properties by
statically parsing the constructor: only direct `$this->x = <literal | constant | array | $this->trans('…')>;`
statements are seen. A version that is concatenated, read from a file or set inside an `if` is invisible; 9.1
then falls back to `config.xml`, possibly stale, and the upgrade is never offered. *9.1 only; harmless elsewhere*
`[core] src/Core/Module/Parser/ModuleParser.php, classes/module/Module.php (getModuleVersion)` → [[module-lifecycle]]

**S3 — Set `$this->need_instance = 0` explicitly.** The property defaults to `1`; with `1` the back-office module
list instantiates the module instead of reading its cached `config.xml`. Keep `1` only when the list must show a
live `$this->warning`. *all three* `[core] classes/module/Module.php (getModulesOnDisk)` → [[performance]]

**S4 — `ps_versions_compliancy` is enforced at install.** Outside the range, `install()` fails with "The version of
your module is not compliant with your PrestaShop version." Use a literal tested upper bound
(`['min' => '1.7.8.0', 'max' => '9.99.99']`), never `_PS_VERSION_` `[docs]`. *all three*
`[core] classes/module/Module.php (install, checkCompliancy)` → [[distribution-quality]]

**S5 — No directly requested files inside the module folder.** The `modules/.htaccess` shipped with the core
denies by extension: `.tpl` (1.7.8); `.tpl .twig config.xml config_<iso>.xml` (8.1); `.php .log .txt .lock .json
.yml .yaml .tpl .twig config*.xml` (9.1). A `modules/<m>/ajax.php`, `cron.php`, `webhook.php` or a JSON file fetched
by JavaScript answers 403 on a 9.1 Apache shop. Route everything through a `ModuleFrontController`.
`[core] modules/.htaccess` → [[front-office]], [[cron-cli-integrations]]

**S6 — Still guard every PHP file.** `if (!defined('_PS_VERSION_')) { exit; }` at the top of each file and an
`index.php` in each directory: the 1.7.8/8.1 `.htaccess` does not block `.php`, and nginx shops ignore `.htaccess`
altogether `[docs]`. *all three* `[core] modules/.htaccess` → [[security]], [[validator-rules]]

**S7 — Require your own Composer autoloader.** Put
`if (file_exists(__DIR__ . '/vendor/autoload.php')) { require_once __DIR__ . '/vendor/autoload.php'; }` at the top
of the main file. The Symfony kernel includes module autoloaders only for active modules (1.7.8, 8.1) or installed
ones (9.1), which does not cover `install()` of a module that is not active yet. *all three*
`[core] app/AppKernel.php` → [[composer-structure]]

**S8 — Module classes are not in the core class index.** `class_index.php` covers only core `classes/`,
`controllers/` and `override/`. An ObjectModel or helper class of the module needs a Composer `classmap`/PSR-4
entry (or a `require_once`). *all three* `[core] config/autoload.php, classes/PrestaShopAutoload.php (1.7.8)`
→ [[composer-structure]]

**S9 — Composer settings worth copying from a native module.** `"prepend-autoloader": false` (the module
autoloader must not shadow core dependencies `[docs]`), `"optimize-autoloader": true`,
`"classmap-authoritative": true`, and `"platform": {"php": "<lowest PHP you support>"}`. Consequence of the
authoritative classmap: a newly added class is "not found" until `composer dump-autoload`. *all three*
`[native] ps_linklist (composer.json)` → [[composer-structure]]

**S10 — Declare every property.** PHP 8.2 deprecates dynamic properties `[docs]`, and neither `Module` nor
`ObjectModel` carries `#[AllowDynamicProperties]` in any of the three trees. An undeclared `$this->foo` in the
module class shows up as a deprecation as soon as compatibility warnings are displayed. *8.1 and 9.1 on PHP ≥ 8.2*
`[core] classes/module/Module.php, classes/ObjectModel.php` → [[cross-version-patterns]]

**S11 — List front controllers in `$this->controllers`.** `install()` then creates a page entry
`module-<name>-<controller>` (theme layout assignment, SEO & URLs page) and `uninstall()` removes it. *all three*
`[core] classes/module/Module.php (installControllers, uninstall)` → [[front-office]]

**S12 — Use valid configuration key names.** Keys must match `/^[a-zA-Z_0-9-]+$/`; an invalid key makes
`Configuration::updateValue()` `die()` on 1.7.8/8.1 and throw `PrestaShopException` on 9.1. Prefix keys with the
module name `[docs]`. `[core] classes/Configuration.php, classes/Validate.php (isConfigName)`
→ [[configuration-context]]

**S13 — `$this->dependencies` blocks install with a clear message.** A missing module listed there stops
`install()` with "Before installing this module, you have to install this/these module(s) first:". Cheaper than
failing later inside a hook. *all three* `[core] classes/module/Module.php (install)` → [[module-lifecycle]]

**S14 — Know the template lookup order.** `themes/<theme>/modules/<name>/views/templates/...` wins over the file
in the module; the order is identical on the three versions, so a theme override written for one works on all.
Keep template paths stable between releases. *all three* `[core] classes/module/Module.php
(_isTemplateOverloadedStatic)` → [[theme-integration]]

### 2. Install, uninstall, upgrade

**I1 — Chain `install()` and register hooks as an array.**
`return parent::install() && $this->registerHook(['displayHeader', 'actionValidateOrder']) && $this->installDb();`
`registerHook()` accepts an array on all three. *all three* `[core] classes/Hook.php (registerHook)`,
`[native] contactform, ps_contactinfo` → [[module-lifecycle]]

**I2 — `install()` never runs again on an installed shop.** Every hook, configuration key, table, column or tab
added in a later release must also be created in an upgrade script, as native modules do (`registerHook()` inside
`upgrade/upgrade-x.y.z.php`). *all three* `[native] blockreassurance (upgrade/)` → [[module-lifecycle]]

**I3 — Upgrade file names: exactly one dash.** The loader splits the file name on `-` and requires two parts:
`upgrade-1.2.0.php` is found (any prefix works, natives also use `install-1.2.0.php`), `upgrade-1.2.0-beta.php` is
silently ignored. The function is `upgrade_module_1_2_0($module)`. *all three*
`[core] classes/module/Module.php (loadUpgradeVersionList)` → [[module-lifecycle]]

**I4 — An upgrade function must return `true`.** A falsy return stops the chain, records the failing version and
calls `$this->disable()`. The database version is moved only to the last successful script, so the failed one runs
again next time: make every script re-runnable (`IF NOT EXISTS`, check a column before adding it). *all three*
`[core] classes/module/Module.php (runUpgradeModule)` → [[module-lifecycle]]

**I5 — Upgrade scripts run only through the module manager.** Triggers: the Upgrade button, uploading a zip over an
installed module, `bin/console prestashop:module upgrade <name>`. Copying files by FTP or `git pull` changes the
code but leaves `ps_module.version` behind with scripts pending. *all three*
`[core] src/Core/Module/ModuleManager.php (8.1, 9.1), src/Core/Addon/Module/ModuleManager.php (1.7.8)`
→ [[debugging-tooling]]

**I6 — In an upgrade script use `$module`, not `$this`.** The file is `include`d and the function is called with
the module instance as its only argument: `function upgrade_module_1_2_0($module) { return
$module->registerHook('actionCarrierUpdate'); }`. *all three* `[core] classes/module/Module.php (runUpgradeModule)`
→ [[module-lifecycle]]

**I7 — Know what `parent::uninstall()` already removes.** Hook registrations, the `$this->controllers` page
entries, the module's permission roles, its overrides and the `ps_module` row. It does not touch your
`Configuration` keys or tables: delete those yourself (`Configuration::deleteByName()`, `DROP TABLE IF EXISTS`).
*all three* `[core] classes/module/Module.php (uninstall)` → [[module-lifecycle]]

**I8 — Declare back-office tabs in `$this->tabs`.** Keys read by the core: `class_name`, `route_name`, `name`,
`icon`, `parent_class_name`, `visible`, `wording`, `wording_domain`. Admin controllers found in
`controllers/admin/` but not declared are registered automatically as hidden tabs. Registration errors are logged
and swallowed, and it happens only on module-manager events (install, uninstall, enable, disable). *all three*
`[core] src/Adapter/Module/Tab/ModuleTabRegister.php` → [[back-office]]

**I9 — "Reset" is `uninstall()` + `install()`.** Unless the caller asks to keep data *and* the module defines a
public `reset()` method, a reset runs your full uninstall. If uninstall drops tables, Reset destroys merchant data;
decide that deliberately. *all three* `[core] src/Core/Module/ModuleManager.php (reset)` → [[merchant-expectations]]

**I10 — Explain a failed install.** Push a translated message to `$this->_errors[]` before `return false`; the
module manager reads `getErrors()` and shows it instead of a generic failure. *all three*
`[core] src/Core/Module/ModuleManager.php (getError), src/Adapter/Module/ModuleDataUpdater.php`
→ [[merchant-expectations]]

**I11 — Do not call your own services, routes or Doctrine entities from `install()`.** The module is not active
yet, so its `config/services.yml` is not in the container ("the limitation is only during the install phase"
`[docs]`). Use `Db`, `Configuration` and plain classes there. *all three* `[core] app/AppKernel.php`
→ [[services-di]]

**I12 — One SQL statement per `execute()` call.** `_PS_ALLOW_MULTI_STATEMENTS_QUERIES_` is `false` by default and
is passed to PDO as the multi-statement switch. Keep install SQL as an array and loop, like the native modules.
*all three* `[core] config/defines.inc.php, classes/db/DbPDO.php`, `[native] blockreassurance` → [[objectmodel-db]]

**I13 — Table DDL constants.** Use `_DB_PREFIX_` and `_MYSQL_ENGINE_` (both defined on the three versions) and
`CREATE TABLE IF NOT EXISTS`. *all three* `[core] config/`, `[native] ps_linklist` → [[objectmodel-db]]

**I14 — A typo in a hook name is silent.** `registerHook()` creates any unknown hook name and attaches the module
to it; nothing ever executes it. Compare the names against [[hooks-reference]] instead of trusting a `true` return.
*all three* `[core] classes/Hook.php (registerHook)` → [[hooks-reference]]

**I15 — Registering a hook that only exists on a newer version is harmless.** For the same reason: the row is
created and never executed on the older shop. No version switch is needed around `registerHook()`, but the
`hook<Name>()` method must exist (see H2). *all three* `[core] classes/Hook.php` → [[cross-version-patterns]]

**I16 — Disabling keeps hook registrations.** A disabled module stays in `ps_hook_module`; hook execution lists
only join modules enabled for the current shop. Re-enabling needs no re-registration. *all three*
`[core] classes/Hook.php` → [[hooks-reference]]

### 3. Hooks

**H1 — Register and implement canonical hook names only.** Executing through an alias raises `E_USER_DEPRECATED`
on 8.1 and 9.1. Frequent aliases: `header`→`displayHeader`, `top`→`displayTop`, `footer`→`displayFooter`,
`home`→`displayHome`, `productfooter`→`displayFooterProduct`, `displayProductButtons`→
`displayProductAdditionalInfo`, `newOrder`→`actionValidateOrder`, `updateOrderStatus`→`actionOrderStatusUpdate`,
`backOfficeHeader`→`displayBackOfficeHeader`. `[core] classes/Hook.php (exec)` → [[hooks-reference]]

**H2 — Every registered hook needs its method.** On 8.1/9.1 `registerHook()` throws `PrestaShopModuleException`
in dev mode (logs a warning in production) when `hook<Name>` is not callable and the module is not a widget; 1.7.8
accepts silently. `[core] classes/Hook.php (registerHook)` → [[breaking-changes-8]]

**H3 — Catch exceptions inside hooks yourself.** 1.7.8 has no try/catch around a module hook: an exception breaks
the page. 8.1/9.1 catch it: rethrown in debug mode, but in production the hook simply returns `''`, so the block
vanishes with no visible error. Wrap risky code (remote calls, parsing) and log. `[core] classes/Hook.php
(callHookOn)` → [[debugging-tooling]]

**H4 — A display hook returns a string.** Returning an array: 9.1 discards it (notice in dev mode), 1.7.8/8.1
concatenate it and print "Array". Return `''` when there is nothing to show. `[core] classes/Hook.php (exec)`
→ [[hooks-reference]]

**H5 — Parameters the core always adds.** `$params['cookie']` and `$params['cart']` are filled from the context
when the caller did not pass them, plus `altern`; hooks dispatched from Symfony code also carry `_ps_version`.
Never assume a key beyond those without checking the caller. *all three* `[core] classes/Hook.php (exec),
src/Adapter/Hook/HookDispatcher.php` → [[hooks-reference]]

**H6 — Employee permissions switch hooks off.** With an employee in context and no *view* permission on the module:
on 1.7.8/8.1 none of its hooks run (action hooks included); on 9.1 only display hooks are skipped. Back-office
business logic in an action hook can therefore silently not run for restricted profiles. `[core] classes/Hook.php`
→ [[back-office]]

**H7 — Front-office visibility is filtered before your code runs.** When customer groups are active, hook lists
are joined with `ps_module_group`; payment hooks are additionally filtered by the module's country, currency and
carrier restrictions. "My hook is not called" is often a restriction row. *all three* `[core] classes/Hook.php`
→ [[debugging-tooling]]

**H8 — ObjectModel fires hooks for every entity.** `actionObject<Class>{Add,Update,Delete}{Before,After}` with
`$params['object']`, plus generic `actionObjectAddAfter` etc.; namespaced classes lose their backslashes. They
fire only when the write goes through `ObjectModel::add/update/delete`, not for raw SQL or other persistence
layers. 9.1 adds `…DuplicateAfter`. `[core] classes/ObjectModel.php` → [[objectmodel-db]]

**H9 — `actionValidateOrder` means "order created", not "paid".** It fires for every new order whatever the state,
with `cart`, `order`, `customer`, `currency`, `orderStatus`. For paid logic use `actionOrderStatusPostUpdate`
(`newOrderStatus`, `id_order`) or `actionPaymentConfirmation` (`id_order`). *all three*
`[core] classes/PaymentModule.php, classes/order/OrderHistory.php` → [[orders-cart-pricing]]

**H10 — `actionOrderStatusUpdate` vs `…PostUpdate`.** Both receive `newOrderStatus` and `id_order`; the first runs
at the start of `changeIdOrderState()`, the second at its end. Read the order's final state only in the second.
*all three* `[core] classes/order/OrderHistory.php` → [[orders-cart-pricing]]

**H11 — `displayPaymentReturn` is private to the paying module.** The confirmation page executes it with the
order's module id only; `displayOrderConfirmation` runs for every module. Both receive `$params['order']`.
*all three* `[core] controllers/front/OrderConfirmationController.php` → [[payment-modules]]

**H12 — Implement `WidgetInterface` with the exact signature.** `renderWidget($hookName, array $configuration)` and
`getWidgetVariables($hookName, array $configuration)`: no extra parameter types (see X4). A widget module can be
attached to any display hook without a `hook<Name>` method, and themes can call `{widget name='<module>'}`, in
which case `$hookName` is `null`. *all three* `[core] src/Core/Module/WidgetInterface.php, classes/Hook.php
(coreRenderWidget), config/smartyfront.config.inc.php (smartyWidget)` → [[theme-integration]]

**H13 — Call one module on a hook from a template.** `{hook h='displayFooterProduct' mod='mymodule'}` executes the
hook for that module only; `excl='a,b'` excludes modules. *all three* `[core] config/smarty.config.inc.php
(smartyHook)` → [[theme-integration]]

**H14 — Enabling a theme rewrites display-hook lists.** For every hook named under `global_settings.hooks.
modules_to_hook` in `theme.yml`, existing modules are unhooked and the listed ones inserted; only a `~` entry keeps
what was there. Self-heal: on the configuration page compare the expected hooks with `isRegisteredInHook()` and
re-register the missing ones. *all three* `[core] src/Core/Module/HookConfigurator.php` → [[theme-integration]]

**H15 — Name your own hooks with the standard prefixes.** The core decides "display hook" by
`strpos($name, 'display') === 0` (permission filter, array guard). Use `display…` for output and `action…` for
events, and pass values by reference in the array when listeners may change them, as the core does
(`'templateVars' => &$templateVars`). *all three* `[core] classes/Hook.php (isDisplayHookName), classes/Mail.php`
→ [[hooks-reference]]

**H16 — Hooks called from a template run too late for assets.** Stylesheets, scripts and `Media::addJsDef()`
values are collected at the start of `FrontController::display()`. `displayHeader` (executed in `initContent()`) is
the last hook that can still add them; a `{hook h='displayFooterProduct'}` runs during rendering, after the lists
were read. *all three* `[core] classes/controller/FrontController.php (initContent, display)` → [[front-office]]

**H17 — Do not test `instanceof AdminController` in back-office hooks.** On 9.1 Symfony pages
`$this->context->controller` is a `LegacyControllerContext` object, not an `AdminController`. It exposes
`controller_name`, `php_self`, `addJS()`, `addCSS()`: duck-type (`isset($c->controller_name)`) or read
`Tools::getValue('controller')`. `[core] src/Core/Context/LegacyControllerContext.php (9.1)` → [[back-office]]

**H18 — One hook for back-office assets on legacy and Symfony pages.** `actionAdminControllerSetMedia` runs from
`AdminController::setMedia()` on all three; Symfony pages reach it through the legacy layout controller
(1.7.8, 8.1) or the head-tag component (9.1). Guard it with
`if (Tools::getValue('configure') !== $this->name) { return; }` `[docs]`. `[core] classes/controller/
AdminController.php, src/Adapter/LegacyContext.php, src/PrestaShopBundle/Twig/Component/HeadTag.php` → [[back-office]]

**H19 — Filter `displayProductPriceBlock` by `type`.** Themes call it several times per product with
`type` = `before_price`, `old_price`, `after_price`, `custom_price` (9.1 Classic adds `unit_price`). Without
`if ($params['type'] !== 'after_price') { return ''; }` the output is repeated. *all three*
`[core] themes/classic/templates/` → [[theme-integration]]

### 4. Front office

**F1 — Front controller naming.** File `controllers/front/<controller>.php`, class
`<Module><Controller>ModuleFrontController`; build URLs with
`$this->context->link->getModuleLink($this->name, 'controller', ['id' => 1], true)`, whose signature is the same on
the three versions. *all three* `[core] classes/Dispatcher.php, classes/Link.php` → [[front-office]]

**F2 — `setTemplate()` needs the `module:` prefix.**
`$this->setTemplate('module:mymodule/views/templates/front/page.tpl');` Without the prefix the name is resolved as a
theme template. *all three* `[core] classes/controller/ModuleFrontController.php` → [[front-office]]

**F3 — Never set `$php_self` in a module front controller.** A non-empty `$php_self` triggers a canonical redirect
to `getPageLink($php_self)`. The page name is already `module-<name>-<controller>` (body class, `$page.page_name`).
*all three* `[core] classes/controller/FrontController.php (init), ModuleFrontController.php` → [[front-office]]

**F4 — AJAX mode has two triggers.** `ajax=1` in the request *or* an `Accept: application/json` header; then
`displayAjax<Action>()` is called for `action=<Action>`. A `fetch()` that sends that header to a normal page gets
the AJAX branch. *all three* `[core] classes/controller/Controller.php (isAjax, run)` → [[front-office]]

**F5 — `ajaxRender()` only echoes.** It does not end the request; `return` or `exit` right after it.
`$this->ajaxRender(json_encode(['ok' => true])); return;` It exists on the three versions, unlike `ajaxDie()`.
`[core] classes/controller/Controller.php` → [[front-office]]

**F6 — `isTokenValid()` can be a no-op.** It returns `true` whenever `PS_TOKEN_ENABLE` is off. For state-changing
endpoints also check the customer (`$this->context->customer->isLogged()`) and that the object belongs to them.
*all three* `[core] classes/controller/FrontController.php` → [[security]]

**F7 — Register assets with ids, relative paths and priorities.** In `hookActionFrontControllerSetMedia`:
`$this->context->controller->registerJavascript('mymodule-front', 'modules/' . $this->name . '/views/js/front.js',
['position' => 'bottom', 'priority' => 200]);` and `registerStylesheet()` likewise. *all three*
`[core] classes/controller/FrontController.php` → [[front-office]]

**F8 — Cache-bust with the `version` asset parameter.** `['version' => $this->version]` is read on 8.1 and 9.1 and
ignored (not an error) on 1.7.8. `[core] classes/controller/FrontController.php (registerStylesheet,
registerJavascript)` → [[front-office]]

**F9 — Pass PHP values to JavaScript with `Media::addJsDef()`.**
`Media::addJsDef(['mymoduleAjaxUrl' => $url]);` They are output with the page's `js_custom_vars`. Call it no later
than `displayHeader` (H16) and never put secrets in it. *all three* `[core] classes/Media.php,
classes/controller/FrontController.php` → [[front-office]]

**F10 — Front-office Smarty auto-escapes; back-office Smarty does not.** `escape_html = true` is set only in the
front configuration. In front templates use `nofilter` solely for HTML you produced or purified; an explicit
`|escape:'html':'UTF-8'` there is returned unchanged by the core's escape modifier, so it does not double-escape.
In admin templates escape every variable yourself. *all three* `[core] config/smartyfront.config.inc.php,
config/smarty.config.inc.php (smartyEscape)` → [[security]]

**F11 — `{displayPrice}`, `{convertPrice}`, `{getAdminToken}`, `{addJsDef}` are back-office-only Smarty plugins.**
They are registered in the admin configuration only. In front templates assign formatted values from PHP.
*all three* `[core] config/smartyadmin.config.inc.php` → [[theme-integration]]

**F12 — Format prices through the locale.**
`$this->context->getCurrentLocale()->formatPrice((float) $amount, $this->context->currency->iso_code)`. Cast the
amount: on 9.1 the method is typed `int|float|string` and `null` throws a `TypeError`. `Tools::displayPrice()` is
gone in 9.1. *all three* `[core] src/Core/Localization/Locale.php, classes/Context.php` → [[orders-cart-pricing]]

**F13 — Do PHP-function work in PHP, not as Smarty modifiers.** Smarty 3 (1.7.8) accepts any PHP function as a
modifier; Smarty 4.3+ (8.1, 9.1) raises a deprecation for unregistered ones `[docs]`, so the core registers an
explicit list, and the list differs: `sprintf`, `array_slice`, `strpos`, `strstr`, `version_compare`,
`array_merge` are registered on 9.1 but not on 8.1. Compute in the hook and assign the result.
`[core] config/smarty.config.inc.php` → [[theme-integration]]

**F14 — Product parameters from themes are presented arrays.** Classic (all three) and Hummingbird (9.1) call
`{hook h='displayProductAdditionalInfo' product=$product}`, `displayFooterProduct` (plus `category`) and
`displayAfterProductThumbs` with the template's `$product`: read `$params['product']['id_product']`, not
`->id`. *all three* `[core] themes/classic/templates/, src/Adapter/Presenter/Product/ProductLazyArray.php`
→ [[theme-integration]]

**F15 — Build links in templates with `{url}`.**
`{url entity='module' name='mymodule' controller='list' params=['page' => 2]}` is handled by the core link builder
on the three versions. `[core] classes/Link.php (getUrlSmarty), config/smarty.config.inc.php` → [[front-office]]

**F16 — Page layout for a module page.** `{extends file='page.tpl'}` with `{block name='page_content'}` exists in
Classic on the three versions and in Hummingbird on 9.1. `[core] themes/classic/templates/page.tpl,
themes/hummingbird/templates/page.tpl (9.1)` → [[theme-integration]]

**F17 — Two themes ship with 9.1.** The package contains `classic` and `hummingbird`; a fresh shop may run either.
Keep module markup minimal and overridable, and test front templates on both. `[core] themes/ (9.1)`
→ [[theme-integration]]

**F18 — Messages after a redirect.** In a front controller: `$this->success[] = $msg;` (or `errors`, `warning`,
`info`) then `$this->redirectWithNotifications($url);` keeps the messages across the redirect. *all three*
`[core] classes/controller/FrontController.php` → [[front-office]]

**F19 — Reuse the product the controller already loaded.** On the product page (`php_self === 'product'`),
`$this->context->controller->getProduct()` returns the loaded `Product`. *all three*
`[core] controllers/front/ProductController.php` → [[performance]]

**F20 — Module variables have their own Smarty scope.** `$this->smarty` is a data object created from the page
Smarty, and `fetch()`/`display()` render with it as parent. Assign with `$this->smarty->assign()` to avoid
overwriting page-wide variables; page variables stay readable. *all three* `[core] classes/module/Module.php
(__construct, fetch)` → [[front-office]]

### 5. Back office: forms, lists, controllers

**B1 — A `getContent()` method is what makes a module "configurable".** Its presence alone adds the Configure
action. *all three* `[core] classes/module/Module.php, src/Core/Module/ModuleRepository.php (8.1, 9.1)`
→ [[back-office]]

**B2 — Post/redirect/get with a built-in confirmation.** After saving:
`Tools::redirectAdmin($this->context->link->getAdminLink('AdminModules', true, [], ['configure' => $this->name,
'conf' => 6]));` `conf=6` prints "The settings have been successfully updated." (3 = creation, 4 = update).
*all three* `[core] classes/controller/AdminController.php ($_conf), classes/Link.php` → [[back-office]]

**B3 — Pass query parameters to `getAdminLink()`, do not append them.** Signature on the three versions:
`getAdminLink($controller, $withToken = true, $sfRouteParams = [], $params = [])`; appended strings break on
controllers that became Symfony routes `[docs]`. `[core] classes/Link.php` → [[back-office]]

**B4 — AJAX from the configuration page without an extra controller.** A request to
`index.php?controller=AdminModules&configure=<module>&ajax=1&action=Foo` (with the admin token) is dispatched to
the module's own `ajaxProcessFoo()` method. *all three* `[core] classes/controller/AdminController.php
(postProcess)` → [[back-office]]

**B5 — The legacy `ModuleAdminController` is the most portable admin page.** It is resolved the same way on the
three versions: a tab whose `module` is yours, file `controllers/admin/<ClassName>.php`. Without a tab row the
answer is "The controller … is missing or invalid."; use a hidden tab (`'visible' => false`) for pages without a
menu entry. *all three* `[core] classes/Dispatcher.php` → [[back-office]]

**B6 — No `$this->l()` in admin controllers.** `AdminController::l()` exists on 1.7.8/8.1 and is removed in 9.1.
Use `$this->trans('Text', [], 'Modules.Mymodule.Admin')` (on `Controller` on all three) or
`$this->module->l('Text', 'filename')`. `[core] classes/controller/AdminController.php` → [[translations]]

**B7 — Admin templates of a module controller.** `$this->createTemplate('x.tpl')` looks in
`themes/<theme>/modules/<m>/views/templates/admin/` and then `modules/<m>/views/templates/admin/`. *all three*
`[core] classes/controller/ModuleAdminController.php` → [[back-office]]

**B8 — Messages from `getContent()`.** `displayConfirmation()`, `displayError()`, `displayWarning()` and
`displayInformation()` exist on the three versions and return ready HTML. `[core] classes/module/Module.php`
→ [[back-office]]

**B9 — Saving HTML in a configuration value.** `Configuration::updateValue($key, $html, true)`: with the third
argument the value is purified and kept; without it tags are stripped. *all three* `[core] classes/Configuration.php`
→ [[configuration-context]]

**B10 — Twig templates of a module.** Reference them as `@Modules/<name>/views/templates/admin/x.html.twig`; the
`modules` directory is mapped to that namespace on the three versions. `[core] app/config/config.yml`
→ [[symfony-modern]]

**B11 — Stick to Twig syntax both generations accept.** 1.7.8 runs Twig 1.43, 8.1/9.1 run Twig 3. Removed in
Twig 3: `{% spaceless %}`, the `{% filter %}` tag, `{% for … if … %}`. Available since 1.40/1.41 and still valid:
`{% apply spaceless %}`, `|filter(v => …)` `[docs]`. → [[symfony-modern]]

**B12 — Read the current request portably.** `getMasterRequest()` appears nowhere in `src/` or `classes/` of the
three trees; `getMainRequest()` is used only on 9.1. `$requestStack->getCurrentRequest()` is used by the core on
all three. `[core] src/` → [[symfony-modern]]

**B13 — Form and grid extension hooks have the same names on the three versions.**
`action<FormName>FormBuilderModifier`, `action<GridId>GridDefinitionModifier`,
`action<GridId>GridQueryBuilderModifier` (identifier camelized). `[core] src/Core/Form/, src/Core/Grid/`
→ [[back-office]]

**B14 — Order page blocks.** `displayAdminOrderMain` and `displayAdminOrderSide` exist on the three versions;
`displayInvoice` and `displayBackOfficeOrderActions` are only aliases of `displayAdminOrderTop` and
`displayAdminOrderSide`. `[core] src/PrestaShopBundle/, install-dev/data/xml/hook_alias.xml` → [[back-office]]

**B15 — Product page tab.** `displayAdminProductsExtra` is present on the three versions and receives
`id_product`; on 8.1/9.1 it is rendered through a dedicated form type. `[core] src/PrestaShopBundle/Form/Admin/
Sell/Product/ExtraModulesType.php (8.1, 9.1), src/PrestaShopBundle/Resources/views/Admin/ (1.7.8)` → [[back-office]]

**B16 — Check an employee permission explicitly.** `$this->context->employee->can('edit', 'AdminMymoduleThing')`
(`can($action, $tab)`) is available on the three versions. `[core] classes/Employee.php` → [[security]]

**B17 — Notifications from a hook on legacy admin pages.** Push to `$this->context->controller->confirmations[]`,
`errors[]`, `warnings[]` or `informations[]`. On 9.1 Symfony pages the context controller is a different object
(H17): test `property_exists()` first. `[core] classes/controller/AdminController.php` → [[back-office]]

### 6. Database

**D1 — `Db::insert()` and `update()` do not escape.** Table name without prefix (it is added), values as given:
`Db::getInstance()->insert('mymodule_item', ['name' => pSQL($name), 'qty' => (int) $qty]);` Signatures are
identical on the three versions. `[core] classes/db/Db.php` → [[objectmodel-db]]

**D2 — `pSQL()` strips tags and line breaks.** Without its second argument, newlines are turned into `<br />` and
then removed by `strip_tags()`. Multi-line text must be stored with `pSQL($text, true)` and escaped at output.
*all three* `[core] classes/db/Db.php (escape), classes/Tools.php (nl2br)` → [[security]]

**D3 — `pSQL()` adds no quotes and leaves numbers alone.** Numeric strings are returned untouched. Always put the
result inside quotes in the SQL, cast integers with `(int)`, and use `bqSQL()` for identifiers. *all three*
`[core] classes/db/Db.php (escape), config/alias.php` → [[security]]

**D4 — Pick the right read method.** `executeS()` accepts only `SELECT`, `SHOW`, `EXPLAIN`, `DESCRIBE`,
`CHECKSUM` and throws `PrestaShopDatabaseException` for anything else (and for SQL containing `outfile` or
`dumpfile`), in every mode. `getRow()` / `getValue()` for one row / one value; `execute()` for writes and DDL.
*all three* `[core] classes/db/Db.php` → [[objectmodel-db]]

**D5 — Insert modes.** Fifth argument of `insert()`: `Db::INSERT_IGNORE`, `Db::REPLACE`, `Db::ON_DUPLICATE_KEY`.
`$db->insert('mymodule_item', $row, false, true, Db::INSERT_IGNORE);` *all three* `[core] classes/db/Db.php`
→ [[objectmodel-db]]

**D6 — There is no transaction API in `Db`.** No `beginTransaction` anywhere in `classes/db/` on the three
versions. If atomicity matters, send `START TRANSACTION` / `COMMIT` / `ROLLBACK` through `execute()` on the same
`Db::getInstance()` and keep the tables on a transactional engine. `[core] classes/db/` → [[objectmodel-db]]

**D7 — Check write results in production.** With dev mode on, a failed query throws `PrestaShopDatabaseException`
including the SQL; in production `execute()` just returns `false`. Test the return and log
`Db::getInstance()->getMsgError()`. *all three* `[core] classes/db/Db.php` → [[debugging-tooling]]

**D8 — Validate `ORDER BY` input.** Identifiers cannot be protected by `pSQL()`: use `Validate::isOrderBy()` and
`Validate::isOrderWay()` (both on the three versions), and `implode(',', array_map('intval', $ids))` for `IN`
lists, never an empty list. `[core] classes/Validate.php` → [[security]]

**D9 — Dates are filled for you.** `ObjectModel::add()` sets `date_add` and `date_upd`, `update()` sets
`date_upd`, when the properties exist. *all three* `[core] classes/ObjectModel.php` → [[objectmodel-db]]

**D10 — Get a validation message instead of an exception.** `$obj->validateFields(false, true)` returns `true` or
the error text ("Property … is not valid"); the default call throws. *all three* `[core] classes/ObjectModel.php`
→ [[objectmodel-db]]

**D11 — Clean up dependent rows with entity hooks.** Keep your data in your own tables keyed by the core id and
delete it on `actionObject<Class>DeleteAfter` (H8); do not add columns to core tables `[docs]`. *all three*
`[core] classes/ObjectModel.php` → [[objectmodel-db]]

**D12 — Read replicas.** `Db::getInstance(_PS_USE_SQL_SLAVE_)` is the documented handle for read-only queries; the
constant is defined on the three versions. `[core] config/defines.inc.php` → [[performance]]

### 7. Cross-version tricks

**X1 — Compare versions with `version_compare()`.** `version_compare(_PS_VERSION_, '8.0.0', '>=')`.
`_PS_VERSION_` is a string with three or four parts (`1.7.8.11`, `8.1.6`); `<`/`>` on strings is wrong as soon as a
segment has two digits. *all three* `[native] ps_facetedsearch, psgdpr` → [[cross-version-patterns]]

**X2 — Prefer feature detection.** Native modules test the API, not the version:
`method_exists($assembler, 'assembleProducts')`, `method_exists($this->context, 'getCurrentLocale')`,
`class_exists('\PrestaShopBundle\Form\FormBuilderModifier')`. It survives backports.
`[native] ps_facetedsearch (8.1, 9.1), ps_crossselling (9.1), statsstock` → [[cross-version-patterns]]

**X3 — A version branch does not hide newer syntax.** PHP compiles the whole file. Minimum PHP per core:
`^7.1.3` (1.7.8), `>=7.2.5` (8.1), `>=8.1` (9.1). Code that needs newer syntax must live in a separate file loaded
only on the newer version. `[core] composer.json` → [[cross-version-patterns]]

**X4 — Copy core signatures exactly when you override or implement.** PHP rejects a child method that adds a
parameter type the parent does not have `[docs]`. The methods modules usually redefine are still untyped on 9.1
(`install()`, `uninstall()`, `getContent()`, `initContent()`, `postProcess()`, `renderWidget()`,
`getOrderShippingCost()`), so write them untyped too. `[core] classes/module/Module.php,
classes/controller/ModuleFrontController.php, classes/module/CarrierModule.php` → [[cross-version-patterns]]

**X5 — Write nullable parameters as `?Type $x = null`.** Valid from PHP 7.1, and it avoids the PHP 8.4 deprecation
of implicitly nullable parameters `[docs]`; 9.1 made the same change in the core (`?Link $link = null`,
`?Context $context = null`). `[core] classes/Tools.php (9.1)` → [[cross-version-patterns]]

**X6 — Do not type-hint Symfony interfaces that moved.** The core's translator interface is
`Symfony\Component\Translation\TranslatorInterface` on 1.7.8 and `Symfony\Contracts\Translation\TranslatorInterface`
on 8.1/9.1. A constructor type-hint on either fails on the other side; leave such parameters untyped in shared
classes. `[core] src/` → [[services-di]]

**X7 — `$this->get()` fails differently.** `Module::get()` returns `false` (1.7.8, 8.1) or `null` (9.1) when the
container or service is unavailable, and on 9.1 it is typed `get(string $serviceName): ?object`. Test with
`if (!$service)`. `[core] classes/module/Module.php` → [[services-di]]

**X8 — Twig from a module class.** `Module::getTwig()` exists only on 9.1; older versions use
`$this->get('twig')`. Switch with `method_exists($this, 'getTwig')`. `[core] classes/module/Module.php`,
`[native] psshipping` → [[symfony-modern]]

**X9 — Console commands.** Extend `Symfony\Component\Console\Command\Command`, set the name in `configure()` with
`setName()`, and `return 0;` from `execute()`. `ContainerAwareCommand` is used by the core only on 1.7.8 and no
longer afterwards; attribute-based naming appears only in 9.1. `[core] src/PrestaShopBundle/Command/`
→ [[cron-cli-integrations]]

**X10 — `Tools::displayDate()` with one argument is the portable call.** The signature is
`($date, $id_lang = null, $full = false, $separator = null)` on 1.7.8, `($date, $full = false)` on 8.1 and
`($date, bool $full = false)` on 9.1: an old three-argument call passes its second argument as `$full`. With
`null` there (`displayDate($d, null, true)`, the 1.7 idiom for "with time") 8.1 silently prints the short format
and 9.1 throws a `TypeError` `[derived]` (non-nullable `bool`). The one-argument call shows the date **without
the time**; for date and time on all three use
`version_compare(_PS_VERSION_, '8.0.0', '>=') ? Tools::displayDate($d, true) : Tools::displayDate($d, null, true)`,
and in a template `{dateFormat date=$d full=1}`, which core adapts itself on all three
`[core] classes/Tools.php (dateFormat), config/smarty.config.inc.php`. `[core] classes/Tools.php`,
`[native] ps_facetedsearch` → [[breaking-changes-8]], [[configuration-context]]

**X11 — `Mail::Send()` is the stable mail API.** Same parameter list on the three versions (9.1 only changes the
default of `$replyToName`). Swift classes exist up to 8.1 only, so never touch the transport directly.
`[core] classes/Mail.php` → [[mail]]

**X12 — jQuery helpers.** `Controller::addJquery()` is removed in 9.1; `addJqueryUI()` and `addJqueryPlugin()`
remain on the three versions. `[core] classes/controller/Controller.php` → [[breaking-changes-9]]

**X13 — HTTP calls without a bundled client.** The Guzzle version shipped by the core changed between majors and
it is no longer a core dependency in 9 `[docs]`. `Tools::file_get_contents($url, false, $context, $timeout)` has
the same signature on the three versions (cURL timeout default 5 s). `[core] classes/Tools.php`
→ [[cron-cli-integrations]]

**X14 — `Order::getIdByCartId()` instead of `getOrderByCartId()`; `Cart::getProductQuantity()` instead of
`containsProduct()`.** The first of each pair exists on the three versions, the second is removed in 9.1.
`[core] classes/order/Order.php, classes/Cart.php` → [[breaking-changes-9]]

**X15 — Keep the legacy admin surface for shared code.** `FrameworkBundleAdminController` exists on the three
versions, `PrestaShopAdminController` only on 9.1, and security is an annotation before 9 and an attribute class in
9.1. A legacy `ModuleAdminController` avoids all three differences (B5). `[core] src/PrestaShopBundle/Controller/
Admin/, src/PrestaShopBundle/Security/` → [[symfony-modern]]

**X16 — Run static analysis once per core version.** A call guarded by a version check is still an unknown method
for the other core. One PHPStan configuration per target, each with its own ignore list → [[debugging-tooling]].

### 8. Performance

**P1 — Keep the constructor free of queries and remote calls.** The instance is created once per request
(`getInstanceByName()` caches it) on every page where one of the module's hooks executes. Only assign properties
there. *all three* `[core] classes/module/Module.php` → [[performance]]

**P2 — `Configuration::get()` is already a memory lookup.** All configuration rows are loaded once per request;
calling `get()` repeatedly costs no query. *all three* `[core] classes/Configuration.php (loadConfiguration)`
→ [[configuration-context]]

**P3 — Leave a hook on the first line when the page is not yours.**
`if ($this->context->controller->php_self !== 'product') { return; }` Core pages set `php_self` to `index`,
`product`, `category`, `cart`, `order`, `order-confirmation`. *all three* `[core] controllers/front/`
→ [[performance]]

**P4 — Cache rendered templates.** `if (!$this->isCached($tpl, $this->getCacheId('key'))) { /* assign */ }
return $this->fetch($tpl, $this->getCacheId('key'));` and call `$this->_clearCache('*')` from the hooks that
change the data, as `ps_featuredproducts` does on product and category updates. *all three*
`[core] classes/module/Module.php`, `[native] ps_featuredproducts (as bundled with 1.7.8 and 8.1)`
→ [[performance]]

**P5 — Per-request memo with `Cache`.** `Cache::isStored($k)`, `Cache::retrieve($k)`, `Cache::store($k, $v)` is
what the core uses for repeated lookups such as `Module::isInstalled()`. *all three* `[core] classes/cache/Cache.php`
→ [[performance]]

**P6 — No remote call in a display hook.** `Tools::file_get_contents()` waits up to its cURL timeout (default
5 s) per call and per page view. Fetch in a scheduled task, store the result, render from storage. *all three*
`[core] classes/Tools.php` → [[cron-cli-integrations]]

**P7 — Measure with the built-in profiler.** `_PS_DEBUG_PROFILING_` adds per-hook and per-module time, memory and
the query list to each page; 8.1/9.1 expose it as a back-office switch → [[debugging-tooling]].

**P8 — Ship an optimized autoloader.** Build with `composer install --no-dev -o`; with
`classmap-authoritative` no filesystem probing happens for unknown classes. `[native] ps_linklist (composer.json)`
→ [[composer-structure]]

**P9 — Load assets only where they are used and at the bottom.** Combine P3 with
`['position' => 'bottom', 'attributes' => 'defer']`; both keys are read on the three versions.
`[core] classes/controller/FrontController.php (registerJavascript)` → [[front-office]]

### 9. Security quick wins

**Q1 — `Tools::getValue()` returns raw input.** It only removes null bytes; POST wins over GET; arrays come back
as arrays. Cast (`(int)`), validate (`Validate::is…`) and escape at the point of use. *all three*
`[core] classes/Tools.php` → [[security]]

**Q2 — Secret tokens for cron and webhook URLs.** `Tools::hash($this->name . '/cron')` exists on the three
versions (`Tools::encrypt()` is removed in 9.1); compare with `hash_equals($expected, (string)
Tools::getValue('token'))`. `[core] classes/Tools.php` → [[cron-cli-integrations]]

**Q3 — Check ownership, not just existence.** `Validate::isLoadedObject($order) && (int) $order->id_customer ===
(int) $this->context->customer->id`; the core's own confirmation page compares the order `secure_key` on the three
versions. `[core] controllers/front/OrderConfirmationController.php` → [[security]]

**Q4 — Escape module data shown in the back office.** Admin Smarty has no auto-escape (F10); text a customer typed
in the shop and displayed in an admin list is the classic stored-XSS path `[docs]`. `[core]
config/smartyadmin.config.inc.php` → [[security]]

**Q5 — No `unserialize()` on anything a visitor can influence.** Use `json_encode`/`json_decode`; object injection
through bundled libraries is a documented attack class and `serialize`/`unserialize` are refused by marketplace
validation `[docs]`. → [[security]]

**Q6 — Never ship development dependencies.** A `vendor/phpunit` inside a module was the entry point of
CVE-2017-9841 `[docs]`; only 9.1 blocks direct `.php` access under `modules/` (S5). → [[distribution-quality]]

**Q7 — Disabled is not removed.** A disabled module's files stay on disk and, on 1.7.8/8.1, reachable; a vulnerable
module must be deleted or updated, not switched off `[docs]`. `[core] modules/.htaccess` → [[security]]

**Q8 — Nothing sensitive in `PrestaShopLogger`.** Entries are visible in the back-office Logs page and are mailed
when `PS_LOGS_BY_EMAIL` is set. Log ids and states, not tokens or card data. *all three*
`[core] classes/PrestaShopLogger.php` → [[security]]

**Q9 — Third-party callbacks do not belong under the admin directory.** Merchants protect it by IP or basic
authentication `[docs]`; put webhook and cron endpoints in front controllers with a token (Q2). → [[payment-modules]]

**Q10 — Zero notices in dev mode is a functional requirement.** A PHP notice printed before a JSON body breaks the
response; validation also requires a clean run with dev mode on `[docs]`. → [[validator-rules]]

### 10. Translations

**L1 — Domain names.** `Modules.<Name>.<Part>` with the module name capitalised and a `ps_` prefix dropped:
`ps_emailsubscription` uses `Modules.Emailsubscription.Admin` and `Modules.Emailsubscription.Shop`. *all three*
`[native] ps_emailsubscription, ps_linklist` → [[translations]]

**L2 — Opt in to the domain system.** `public function isUsingNewTranslationSystem() { return true; }`; the method
exists on `Module` on the three versions and native modules overwhelmingly use `$this->trans()`.
`[core] classes/module/Module.php` → [[translations]]

**L3 — Strings and domains are literals.** The extractor reads source code; a variable or concatenation as first
argument is never found `[docs]`. Use placeholders:
`$this->trans('Order %ref% is paid', ['%ref%' => $ref], 'Modules.Mymodule.Admin')`. → [[translations]]

**L4 — Ship XLF catalogues inside the module.** `modules/<name>/translations/<locale>/*.xlf` is loaded on the
three versions. `[core] src/PrestaShopBundle/Translation/TranslatorLanguageLoader.php, classes/module/Module.php
(loadBuiltInTranslations)` → [[translations]]

**L5 — Legacy keys contain the file name.** The classic key is `<{module}prestashop>` + lower-cased source file +
`_` + md5 of the string. Renaming a file or changing one character orphans the translation, and outside the main
file you must pass the file name as `$specific`. *all three* `[core] classes/Translate.php (getModuleTranslation)`
→ [[translations]]

**L6 — Front templates.** `{l s='Hello %name%' sprintf=['%name%' => $n] d='Modules.Mymodule.Shop'}`; `sprintf` and
`d` are read by the front translation plugin on the three versions. `[core] config/smartyfront.config.inc.php`
→ [[translations]]

**L7 — Translate for the recipient, not the current user.** `trans()` takes a locale as fourth argument:
`$this->trans('Your order shipped', [], 'Modules.Mymodule.Shop', $language->locale)`. *all three*
`[core] classes/module/Module.php (trans)` → [[mail]]

**L8 — Stale translations are a cache.** The legacy translator cache lives in `var/cache/<env>/translations`; clear
it after editing XLF files by hand → [[debugging-tooling]].

**L9 — Tab labels.** Give `name` (a string, or an array keyed by locale) and, on 1.7.8+, `wording` +
`wording_domain` so the menu entry follows the employee language. *all three*
`[core] src/Adapter/Module/Tab/ModuleTabRegister.php` → [[back-office]]

### 11. Emails

**M1 — Point `Mail::Send()` at the module's `mails/` folder.**
`Mail::Send((int) $idLang, 'mymodule_notice', $subject, $vars, $email, $name, null, null, null, null,
_PS_MODULE_DIR_ . $this->name . '/mails/');` The core extracts the module name from the path and looks first in
`themes/<theme>/modules/<name>/mails/<iso>/`, then in the module. *all three* `[core] classes/Mail.php
(getTemplateBasePath)` → [[mail]]

**M2 — Ship both `.html` and `.txt`.** Which files are required depends on the shop's `PS_MAIL_TYPE`; a missing
one stops the send with "Error - The following e-mail template is missing". *all three* `[core] classes/Mail.php`
→ [[mail]]

**M3 — Always ship `mails/en/`.** Lookup order is the requested language, the shop default language, then `en`.
*all three* `[core] classes/Mail.php` → [[mail]]

**M4 — Variables you get for free.** `{shop_name}`, `{shop_url}`, `{shop_logo}`, `{my_account_url}` are added by
the core. *all three* `[core] classes/Mail.php` → [[mail]]

**M5 — `true` does not mean "delivered".** When mails are disabled (`PS_MAIL_METHOD` = 3) `Mail::Send()` returns
`true` immediately; a module listening to `actionEmailSendBefore` can also cancel a mail by returning `false`.
*all three* `[core] classes/Mail.php` → [[mail]]

**M6 — Attachments.** Each attachment is an array with `content`, `name` and `mime`; entries missing one of the
three keys are skipped. *all three* `[core] classes/Mail.php` → [[mail]]

**M7 — Use the order's language.** A mail triggered from the back office runs in the employee's context; pass
`$order->id_lang` (and translate the subject for that locale, L7). → [[mail]]

### 12. Payments and carriers

**C1 — Call `parent::install()` in a payment module.** `PaymentModule::install()` fills the currency, country and
carrier restriction tables; skip it and the option is filtered out of checkout (H7). *all three*
`[core] classes/PaymentModule.php` → [[payment-modules]]

**C2 — Pass the amount the provider reported to `validateOrder()`.** If it differs from the cart total and the
target state is a "logable" one, the core switches the order to `PS_OS_ERROR`; passing the cart total instead hides
real mismatches. *all three* `[core] classes/PaymentModule.php` → [[payment-modules]]

**C3 — Make the validation step idempotent.** Return and webhook can both arrive: test `$cart->orderExists()` or
`Order::getIdByCartId((int) $cart->id)` first. A second `validateOrder()` on the same cart ends with `die()` on
1.7.8/8.1 and a `PrestaShopException` on 9.1. `[core] classes/PaymentModule.php, classes/Cart.php`
→ [[payment-modules]]

**C4 — Pass the customer's `secure_key`.** `validateOrder(..., $customer->secure_key)` is compared with the cart's
key and rejected on mismatch. *all three* `[core] classes/PaymentModule.php` → [[payment-modules]]

**C5 — The 11th parameter of `validateOrder()` exists only from 8.1.** `$order_reference` is not in the 1.7.8
signature; do not rely on it in shared code. `[core] classes/PaymentModule.php` → [[payment-modules]]

**C6 — Redirect to the confirmation page with all four parameters.** `id_cart`, `id_module`, `id_order`, `key`.
1.7.8 and 8.1 refuse the page without `id_module`; 9.1 derives it from the order; 1.7.8 also requires the order's
customer to be the logged-in one. `[core] controllers/front/OrderConfirmationController.php` → [[payment-modules]]

**C7 — Read order-state ids from configuration.** The core itself uses `Configuration::get('PS_OS_ERROR')`,
`PS_OS_CANCELED`, etc.; store the id of a state you create at install in your own key. *all three*
`[core] classes/PaymentModule.php` → [[orders-cart-pricing]]

**C8 — In `getOrderShippingCost($params, $shipping_cost)` the first argument is the `Cart`.** The cart calls
`$module->getOrderShippingCost($this, $shipping_cost)`; when the carrier has `need_range` off it calls
`getOrderShippingCostExternal($this)` instead. Returning `false` makes the carrier unavailable. *all three*
`[core] classes/Cart.php (getPackageShippingCostFromModule)` → [[carrier-modules]]

**C9 — Follow the carrier id.** Editing a carrier produces a new `id_carrier` `[docs]`; `actionCarrierUpdate` is
fired from both legacy carrier controllers on the three versions and from the new edit handler on 9.1. Store
`id_reference` or update your stored id in that hook. `[core] controllers/admin/AdminCarriersController.php,
src/Adapter/Carrier/CommandHandler/EditCarrierHandler.php (9.1)` → [[carrier-modules]]

**C10 — Tracking URLs use `@`.** The core replaces `@` in the carrier's `url` with the tracking number in mails
and on the order page. *all three* `[core] classes/order/OrderCarrier.php` → [[carrier-modules]]

### 13. Debugging

**G1 — Turn dev mode on in `config/defines_custom.inc.php`.** It is included before the core defines and is the
file the back-office switch rewrites when it exists → [[debugging-tooling]].

**G2 — `bin/console` defaults to the `dev` environment.** On a production-mode shop add `-e prod --no-debug`, or
8.1/9.1 clear a cache the site does not use → [[debugging-tooling]].

**G3 — A block that disappears in production on 8.1/9.1 is usually an exception.** Hooks swallow it (H3); look in
`var/logs/` → [[debugging-tooling]].

**G4 — Make log lines repeatable and filterable.**
`PrestaShopLogger::addLog($msg, 3, null, 'Cart', (int) $idCart, true);` Without the sixth argument an identical
message is de-duplicated; the error code must be an integer; keep the object type to plain letters (1.7.8
validates it with `isName`, which rejects digits and underscores). `[core] classes/PrestaShopLogger.php`
→ [[debugging-tooling]]

**G5 — Find the template that rendered.** In dev mode front-office output is wrapped in `<!-- begin … -->`
comments naming the template file, theme overrides included. *all three* `[core] classes/Smarty/` →
[[debugging-tooling]]

**G6 — Do not trust the exit code of `prestashop:module`.** It returns 0 even when the action failed; parse the
output in scripts and CI. *all three* `[core] src/PrestaShopBundle/Command/ModuleCommand.php`
→ [[debugging-tooling]]

**G7 — "Upgrade did not run".** Compare `ps_module.version` with the version in the main file, then check I3, I5
and S2 → [[debugging-tooling]].

**G8 — Show deprecations before a release.** `_PS_DISPLAY_COMPATIBILITY_WARNING_` re-enables deprecation
reporting in dev mode; this is where alias hooks (H1) and dynamic properties (S10) surface → [[debugging-tooling]].

### 14. Release and maintenance

**R1 — Zip layout.** One top-level folder named exactly like the module, containing the files `[docs]`.
→ [[distribution-quality]]

**R2 — Build `vendor/` for the lowest PHP you support.** Shops do not run Composer `[docs]`; a `vendor/` resolved
for a newer PHP carries a platform check that throws on older PHP at include time. Set `config.platform.php`
(S9) and build with `--no-dev`. `[native] ps_linklist (composer.json)` → [[composer-structure]]

**R3 — Lint with both ends of the PHP range.**
`find . -name '*.php' -not -path './vendor/*' -print0 | xargs -0 -n1 php -l` under the lowest and the highest PHP
you claim (X3). → [[distribution-quality]]

**R4 — A release is version + upgrade script + clean metadata.** Bump the literal `$this->version` (S2), add
`upgrade/upgrade-x.y.z.php` (I3) and do not ship a `config.xml` generated for an older version. →
[[module-lifecycle]]

**R5 — Test the paths merchants take.** On each of the three versions: fresh install, upgrade from the previous
public release, disable/enable, reset, uninstall, then install again. → [[flashlight]]

**R6 — Grep for removed APIs before tagging.**
`grep -rnE "Tools::(jsonEncode|jsonDecode|displayPrice|encrypt|link_rewrite)|Swift_|ajaxDie\(|getOrderByCartId"
--include=*.php --include=*.tpl .` catches the usual leftovers; the full lists are in [[breaking-changes-8]] and
[[breaking-changes-9]].

**R7 — Automate headers and index files.** `prestashop/header-stamp` and `prestashop/autoindex` are what official
modules run in CI `[docs]`. → [[validator-rules]]

**R8 — Raising the minimum PrestaShop version is a major release of the module** `[docs]`. →
[[distribution-quality]]

**R9 — Keep the technical name forever.** It is the folder, the class, the configuration prefix and the row in
`ps_module` (S1); renaming is a new module with a data migration. → [[module-lifecycle]]

### 15. Merchant-experience details

**E1 — Every save ends with a visible result.** Redirect with `conf=6` on success (B2) or show
`displayError()` with the field that failed (B8) `[docs]`. → [[merchant-expectations]]

**E2 — Tell the merchant when the module is not configured.** Set `$this->warning` in the constructor: 8.1/9.1
select configurable active modules with a non-empty warning as needing attention. On 1.7.8 the legacy module list
only collects the value when the module is instantiated (`need_instance = 1`, S3), so also show the message at
the top of the configuration page. `[core] src/Core/Module/ModuleRepository.php (8.1, 9.1),
classes/module/Module.php` → [[merchant-expectations]]

**E3 — Ask before destroying data.** `$this->confirmUninstall` is read on the three versions; combine it with a
deliberate decision about what Reset does (I9). `[core] classes/module/Module.php` → [[merchant-expectations]]

**E4 — Fail soft in the shop.** A remote outage must not blank a page: on 1.7.8 an uncaught exception in a hook
breaks it, on 8.1/9.1 the block silently disappears (H3). Catch, log (G4), render a fallback. →
[[merchant-expectations]]

**E5 — Explain invisible checkout options on the configuration page.** If no currency, country or carrier is
enabled for a payment module (C1), or a customer group excludes it (H7), say so there instead of leaving the
merchant to discover an empty checkout. → [[payment-modules]]

**E6 — Survive a theme change.** Detect missing hook registrations when the configuration page opens and offer
(or perform) the repair (H14). → [[theme-integration]]

**E7 — Make confirmation-page output refresh-safe.** The order confirmation page is a plain GET that customers
reload; one-shot actions tied to `displayOrderConfirmation` must be idempotent. `[core]
controllers/front/OrderConfirmationController.php` → [[payment-modules]]

**E8 — Respect catalogue mode.** `PS_CATALOG_MODE` is read across the core on the three versions; hide purchase
related output when it is on. `[core] classes/` → [[merchant-expectations]]

### Only for multistore-aware modules

- `Configuration::get()` / `updateValue()` take optional `$idShopGroup`, `$idShop` and otherwise use the current
  shop context; `updateGlobalValue()` writes the all-shops value. *all three* `[core] classes/Configuration.php`
  → [[configuration-context]]
- Hook registrations and enablement are stored per shop (`ps_hook_module.id_shop`, `ps_module_shop`);
  `Shop::setContext(Shop::CONTEXT_ALL)` before `parent::install()` is the documented way to install for every
  shop `[docs]`. *all three* `[core] classes/Hook.php, classes/shop/Shop.php` → [[module-lifecycle]]
- `Module::isEnabled()` answers for the current shop only. *all three* `[core] classes/module/Module.php`

## Traps

- **T1 — Version invisible to 9.1.** A computed `$this->version` is not parsed; `config.xml` wins (S2).
- **T2 — Silent upgrade skips.** A second dash in the file name (I3), a deploy without the module manager (I5) or
  a falsy return that disables the module (I4).
- **T3 — Reset equals uninstall.** Data dropped in `uninstall()` is dropped by Reset (I9).
- **T4 — Production hides hook failures on 8.1/9.1,** while 1.7.8 crashes on the same exception (H3). Test error
  paths in production mode on all three.
- **T5 — Restricted employees skip action hooks on 1.7.8/8.1** (H6).
- **T6 — `pSQL()` eats line breaks and adds no quotes** (D2, D3).
- **T7 — Direct file endpoints die on 9.1 Apache** (S5); nginx shops depend on the server configuration, so do
  not rely on either outcome.
- **T8 — `Accept: application/json` switches a page to AJAX mode** on the three versions (F4).
- **T9 — `php_self` in a module controller redirects away** (F3).
- **T10 — `validateOrder()` on an already-ordered cart terminates the request** on 1.7.8/8.1 and throws on 9.1
  (C3); a webhook must answer the provider before or instead of that.
- **T11 — The context controller is not an `AdminController` on 9.1 Symfony pages** (H17).
- **T12 — Smarty modifier lists differ between 8.1 and 9.1** (F13); a template that is clean on 9.1 can raise
  deprecations on 8.1.
- **T13 — Translator and command base classes moved between Symfony generations** (X6, X9).
- **T14 — `Mail::Send()` returning `true` is not delivery** (M5).

## Common advice that is wrong or outdated

Each item is advice still found in tutorials, forum answers or older documentation, with what the source trees
show. "Removed in 8.1 / 9.1" means absent from that tree and later ones.

| # | Advice | What the source says | Use instead |
|---|---|---|---|
| W1 | `Tools::jsonEncode()` / `Tools::jsonDecode()` | removed in 8.1 `[core] classes/Tools.php`; no native module calls them `[native]` | `json_encode()` / `json_decode()` |
| W2 | `Tools::displayPrice($price)`, or `{displayPrice price=…}` in a front template | method removed in 9.1 `[core] classes/Tools.php`; the Smarty function is registered for the back office only on all three `[core] config/smartyadmin.config.inc.php` | locale `formatPrice()` (F12) |
| W3 | `Tools::encrypt($string)` for tokens | removed in 9.1; `Tools::hash()` exists on all three `[core] classes/Tools.php` | `Tools::hash()` + `hash_equals()` (Q2) |
| W4 | `Tools::link_rewrite()`, `Tools::redirectLink()`, `Tools::stripslashes()`, `Tools::getBytes()` | all removed in 9.1; `Tools::str2url()` exists on all three `[core] classes/Tools.php` | `Tools::str2url()`, `Tools::redirect()`, native PHP |
| W5 | Debug with `d()`, `p()`, `ppp()`, `Tools::d()`, `fd()` | none of them exist in any of the three trees: `config/alias.php` defines only `pSQL`, `bqSQL`, `displayFatalError` `[core]` | `dump()` / `Tools::dieObject()` in dev only → [[debugging-tooling]] |
| W6 | `$this->ajaxDie(json_encode($data))`, or "`ajaxRender()` ends the request" | `ajaxDie()` is a protected `Controller` method on 1.7.8/8.1, removed in 9.1; `ajaxRender()` exists on all three and only echoes `[core] classes/controller/Controller.php` | `ajaxRender()` then `return`/`exit` (F5) |
| W7 | `$this->l('…')` inside admin controllers | `AdminController::l()` on 1.7.8/8.1, `ModuleAdminController::l()` on 8.1 only, both gone in 9.1 `[core] classes/controller/` | `$this->trans()` or `$this->module->l()` (B6) |
| W8 | Hook methods `hookHeader`, `hookTop`, `hookFooter`, `hookHome`, `hookLeftColumn`, `hookProductFooter`, `hookNewOrder`, `hookUpdateOrderStatus`, `hookBackOfficeHeader` | alias names: executing through one raises `E_USER_DEPRECATED` on 8.1/9.1 `[core] classes/Hook.php` | canonical names (H1) |
| W9 | `if (_PS_VERSION_ >= '1.7')` or `{if $smarty.const._PS_VERSION_ < '8'}` | string comparison; the constant has 3 or 4 dot-separated parts; native modules use `version_compare` `[native] psgdpr, ps_facetedsearch` | `version_compare()` / feature detection (X1, X2) |
| W10 | A standalone `ajax.php` / `cron.php` in the module that includes `config/config.inc.php` | direct `.php` access under `modules/` is denied by the core `.htaccess` on 9.1 `[core] modules/.htaccess` | `ModuleFrontController` + token (S5, Q2) |
| W11 | "Assets must go through `displayHeader` + `addJS()`; `actionFrontControllerSetMedia` does not work" (and the reverse claim) | both work on all three: the hook is executed in `setMedia()`, `displayHeader` in `initContent()`, and assets are collected later in `display()`; `addJS()`/`addCSS()` and `registerJavascript()`/`registerStylesheet()` exist on all three `[core] classes/controller/FrontController.php` | `actionFrontControllerSetMedia` + `register…()` (F7) |
| W12 | `$this->context->smarty->fetch(_PS_MODULE_DIR_ . 'mymodule/views/templates/hook/x.tpl')` | an absolute path bypasses the theme-override lookup and the module's Smarty scope `[core] classes/module/Module.php (fetch, _isTemplateOverloadedStatic)` | `$this->fetch('module:mymodule/views/templates/hook/x.tpl')` or `$this->display(__FILE__, 'views/templates/hook/x.tpl')` |
| W13 | `global $cookie, $smarty, $cart, $link;` | `$cookie` is only a script variable of `config/config.inc.php`, immediately stored in `$context->cookie`; the context object is the supported access on all three `[core] config/config.inc.php` | `$this->context` / `Context::getContext()` |
| W14 | `Module::isInstalled('x')` to know whether another module can be used | it only checks the row in `ps_module`, true for a disabled module; `isEnabled()` checks `ps_module_shop` `[core] classes/module/Module.php` | `Module::isEnabled('x')` |
| W15 | Building messages with `Swift_Message` / `Swift_Attachment` | Swift classes are referenced by the core only up to 8.1 `[core] classes/Mail.php` | `Mail::Send()` (X11) |
| W16 | "Cache `Configuration::get()` results, it queries the database each time" | all configuration is loaded once per request `[core] classes/Configuration.php` | call it directly (P2) |
| W17 | "Delete `cache/class_index.php` after adding a class to your module" | the index lives in `var/cache/<env>/class_index.php` and never covers module classes `[core] config/autoload.php` | Composer autoload + `dump-autoload` (S8, S9) |
| W18 | `Tools::displayDate($date, $id_lang, true)` | second parameter is `$full` on 8.1/9.1: `null` there loses the time on 8.1 and is a `TypeError` on 9.1; a language id other than 0 or 1 throws `Invalid date` on 8.1 (`Validate::isBool`) and is coerced to `true` on 9.1 `[core] classes/Tools.php, classes/Validate.php` | one-argument call (date only), or the version switch for date and time (X10) |
| W19 | `$cookie->isLogged()` / `$this->context->cookie->isLogged()` | `Cookie::isLogged()` and `isLoggedBack()` removed in 8.1 `[core] classes/Cookie.php` | `$this->context->customer->isLogged()` |
| W20 | `Order::getOrderByCartId()`, `Cart::containsProduct()` | removed in 9.1 `[core] classes/order/Order.php, classes/Cart.php` | `Order::getIdByCartId()`, `Cart::getProductQuantity()` (X14) |
| W21 | "`pSQL()` makes any value safe" | no quotes added, numeric strings untouched, tags and line breaks removed `[core] classes/db/Db.php` | quotes + `pSQL`, `(int)`, `bqSQL` (D2, D3) |
| W22 | "Front templates are not escaped, add `\|escape:'htmlall'` everywhere" / "admin templates are escaped for you" | front Smarty auto-escapes and its `escape` modifier returns HTML types unchanged; admin Smarty has no auto-escape `[core] config/smartyfront.config.inc.php, config/smarty.config.inc.php` | F10 |
| W23 | `'max' => _PS_VERSION_` in `ps_versions_compliancy` | makes the declared range meaningless and is rejected by marketplace rules `[docs]`; on 9.1 the property is read by the static parser (S2) | a literal tested bound (S4) |
| W24 | `Validate::isPasswd()`, `Configuration::getInt()`, `Media::getJqueryPath()`, `FrontController::addMedia()`, `Hook::getRetroHookName()` | all removed in 8.1 `[core] classes/` | → [[breaking-changes-8]] |
| W25 | `$this->context->controller->addJquery()` | removed in 9.1 `[core] classes/controller/Controller.php` | nothing in front office (the theme decides); `addJqueryPlugin()` / `addJqueryUI()` still exist (X12) |
| W26 | `->get('request_stack')->getMasterRequest()` | not used in any of the three trees; `getMainRequest()` only on 9.1 `[core] src/` | `getCurrentRequest()` (B12) |
| W27 | Console commands extending `ContainerAwareCommand` | used by the core on 1.7.8 only, absent from 8.1/9.1 `[core] src/PrestaShopBundle/Command/` | plain `Command` (X9) |
| W28 | "Upgrade files must be called `install-x.y.z.php`" / "only `upgrade-` works" | the prefix is ignored; what matters is one dash and a version between the installed and the current one `[core] classes/module/Module.php (loadUpgradeVersionList)` | `upgrade/upgrade-x.y.z.php` (I3) |
| W29 | "Bundle your own Guzzle so the module keeps working on 9" | version conflicts between modules; not recommended by the core team `[docs]` | `Tools::file_get_contents()` or an isolated client (X13) |
| W30 | `Currency::getConversationRate()` | misspelled method removed in 9.1; `getConversionRate()` exists on all three `[core] classes/Currency.php` | `getConversionRate()` |

## Sources

- https://devdocs.prestashop-project.org/9/modules/creation/module-file-structure/ — module naming rules, zip layout (S1, R1) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/composer/ — `prepend-autoloader`, shipping `vendor/` without dev dependencies (S9, R2) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/good-practices/ — prefixing, own tables, load back-office assets on own page, confirmation messages (S12, D11, H18, E1) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/enabling-auto-update/ — upgrade file and function naming (I3) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/admin-controllers/tabs/ — `$tabs` keys and since-versions (I8, L9) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/module-translation/new-system/ — literal strings, domain naming (L1, L3) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/carrier/ — new `id_carrier` on edit (C9) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/creation/tutorial/ — `Shop::setContext(Shop::CONTEXT_ALL)` before install (multistore subsection) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.0/ — removed legacy helpers, cross-check of the method diffs (W2–W4, W20, W25) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/testing/basic-checks/ — header-stamp and autoindex in CI (R7) — accessed 2026-12-23
- https://prestashop.com/docs/prestashop-marketplace-guidelines/technical-development-standards.md — `_PS_VERSION_` guard, literal `max`, forbidden `serialize`, clean dev-mode run (S4, S6, Q5, Q10, W23) — accessed 2026-12-23
- https://build.prestashop-project.org/news/2022/migrate-your-solutions-from-17-to-80/ — 8.0 hook and helper changes, cross-check (H1, H2, W1) — accessed 2026-12-23
- https://build.prestashop-project.org/news/2025/breaking-change-guzzle-removal-v9/ — Guzzle removed from core in 9, bundling not recommended (X13, W29) — accessed 2026-12-23
- https://build.prestashop-project.org/news/2020/critical-security-vulnerability-in-prestashop-modules/ — `vendor/phpunit` in modules (Q6) — accessed 2026-12-23
- https://build.prestashop-project.org/news/2026/security-hygiene-for-prestashop-stores/ — disabled modules stay reachable, protected admin directory (Q7, Q9) — accessed 2026-12-23
- https://security.friendsofpresta.org/modules/2023/02/07/stored-xss.html — stored XSS from shop input into back office (Q4) — accessed 2026-12-23
- https://security.friendsofpresta.org/research/2023/08/28/deserialization-untrusted-data-CWE-502-part1.html — object injection through `unserialize` (Q5) — accessed 2026-12-23
- https://security.friendsofpresta.org/dependancies/2020/01/07/phpunit-CVE-2017-9841.html — CVE-2017-9841 in module vendors (Q6) — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop/issues/19627 — module services unavailable during install (I11) — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop/issues/38957 — stale `config.xml` hides a new module version on 9 (S2, R4) — accessed 2026-12-23
- https://github.com/PrestaShop/ADR/blob/master/0020-module-version-bump-after-changing-min-core-version.md — major bump when raising the minimum core version (R8) — accessed 2026-12-23
- https://github.com/PrestaShop/ps_linklist/blob/dev/composer.json — Composer `config` block of a native module (S9, P8, R2) — accessed 2026-12-23
- https://raw.githubusercontent.com/twigphp/Twig/1.x/CHANGELOG — `apply` tag (1.40), `filter` filter (1.41) (B11) — accessed 2026-12-23
- https://github.com/smarty-php/smarty/blob/v4.3.4/CHANGELOG.md — PHP functions as modifiers deprecated in 4.3.0 (F13) — accessed 2026-12-23
- https://www.php.net/manual/en/migration82.deprecated.php — dynamic properties deprecated (S10) — accessed 2026-12-23
- https://www.php.net/manual/en/migration84.deprecated.php — implicitly nullable parameters deprecated (X5) — accessed 2026-12-23
- https://www.php.net/manual/en/language.oop5.basic.php — signature compatibility rules for overriding methods (X4) — accessed 2026-12-23

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
