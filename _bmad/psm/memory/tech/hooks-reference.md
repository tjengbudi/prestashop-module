# Hooks reference (mechanics, dynamic families, per-version catalogue)

Deep reference for the hook system on PrestaShop 1.7.8, 8.1 and 9.1: how `Hook::exec` really selects and calls
modules, what the Symfony dispatcher adds, the exact name-building rules of dynamic hooks, and a catalogue of the hooks
module developers use most with their parameters and availability. The short overview is [[hooks]]; hooks removed in 9
are listed in [[breaking-changes-9]]; BO pages are in [[back-office]], FO templates in [[theme-integration]], order flow
in [[orders-cart-pricing]], payment/carrier specifics in [[payment-modules]] and [[carrier-modules]].

Evidence tags: `[core]` = read in the three source trees (file named, path relative to the shop root);
`[fixtures]` = `install-dev/data/xml/hook.xml` / `hook_alias.xml` of the PrestaShop repository at tags 1.7.8.11, 8.1.6,
9.1.4; `[native]` = native module; `[docs]` = documentation only.

---

## 1. How `Hook::exec` works

### 1.1 Signature (identical on 1.7.8 / 8.1 / 9.1) `[core] classes/Hook.php`

```php
Hook::exec(
    $hook_name,              // string, must match /^[a-zA-Z0-9_-]+$/ (Validate::isHookName) else PrestaShopException
    $hook_args = [],         // array passed to the module method
    $id_module = null,       // numeric id: run this module only (it must still be registered on the hook)
    $array_return = false,   // true: return [module_name => return value] instead of a concatenated string
    $check_exceptions = true,// false: ignore per-controller exceptions AND the employee permission check
    $use_push = false,       // 1.7.8: dashboard push logic. 8.1/9.1: deprecated, ignored (displayParameterAsDeprecated)
    $id_shop = null,         // run with Context::shop temporarily switched to this shop
    $chain = false           // true: each module receives the previous module's return value as its params
);
```

### 1.2 What happens, in order

1. Returns immediately when `PS_INSTALLATION_IN_PROGRESS` is defined (shop installer) or when the hook has no
   **active row in `ps_hook`** (`Hook::getHookStatusByName`). A hook nobody ever registered does not exist in the table,
   so executing it is a cheap no-op.
2. `Hook::getHookModuleExecList($hook_name)` returns the modules to call (see 1.5). Empty → return.
3. Auto-injected parameters are added (see 1.3).
4. For each module, ordered by `hook_module.position`: optional `$id_module` filter → native-only filter
   (`PS_DISABLE_NON_NATIVE_MODULE`) → exception / permission checks (if `$check_exceptions`) →
   `Module::getInstanceByName()` → call the method, or `renderWidget()` for a display hook on a widget module (section 5).
5. Results are concatenated (`.=`), stored per module name (`$array_return`), or replaced (`$chain`).

### 1.3 Parameters every hook method receives automatically

| Key | Value | Added by | Notes |
|---|---|---|---|
| `cookie` | `Context::getContext()->cookie` | `Hook::exec` | only when the caller did not pass a truthy `cookie`; can be `null` in CLI |
| `cart` | `Context::getContext()->cart` | `Hook::exec` | only when the caller did not pass a truthy `cart`; may be `null` or an unsaved `Cart` (no id) |
| `altern` | 1, 2, 3… counter of modules called in this `exec` | `Hook::exec` | always `1` for hooks dispatched through the Symfony dispatcher (one `exec` per module) |
| `smarty` | the Smarty template object | `{hook h=...}` in a `.tpl` | plus every attribute written in the tag (`product=$product` → `$params['product']`) |
| `_ps_version` | PrestaShop version string | Symfony `HookDispatcher` | only for hooks dispatched from Symfony code / Twig |
| `request`, `route` | Symfony `Request`, route name | Symfony `HookDispatcher` | only when a current request exists |

There is no `context`, `shop`, `customer` or `language` key: read those from `$this->context`.
With `$chain = true` only the **first** module gets these keys; later modules get exactly what the previous one returned.

### 1.4 Return values

| Situation | `$array_return = false` | `$array_return = true` |
|---|---|---|
| Shop installer running, or hook row missing / inactive | `null` | `[]` |
| Hook exists, no module to call | `''` | `[]` |
| Hook id not found by its literal name (edge case) | `false` on 1.7.8 / 8.1, `null` on 9.1 | `[]` |
| Modules called | all returns concatenated as a string | `['modulename' => mixed, …]` |
| `$chain = true` | return value of the last module | (forced to `false`) |

Callers must treat `null`, `''` and `false` as "nothing". Consequences for module methods:

- Display hooks: return a string (or nothing). Returning an **array** from a non-`array_return` hook produces
  `Array` in the page plus an "Array to string conversion" notice on 1.7.8 / 8.1; on 9.1 the value is dropped and an
  `E_USER_NOTICE` is raised in dev mode `[core] classes/Hook.php`.
- Action hooks are concatenated too: `return true;` contributes `"1"`. Return nothing unless the caller documents a
  return value (examples in the catalogue: `actionSubmitAccountBefore`, `actionEmailSendBefore`, `paymentOptions`).

### 1.5 Which modules are called (`Hook::getHookModuleExecList`)

All conditions are SQL filters in `getAllHookRegistrations()` `[core]`:

| Filter | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Row in `hook_module` for the hook and the context shop | ✔ | ✔ | ✔ |
| Module enabled for the shop (`module_shop`) | ✔ | ✔ | ✔ |
| Device restriction `module_shop.enable_device & <current device>` | ✔ applies to every hook, action hooks included | ✔ same | — removed |
| Customer-group restriction (`module_group`) when no `Employee` is in the context | ✔ | ✔ | ✔ |
| Country / currency / carrier restrictions | only `paymentOptions`, `displayPayment`, `displayPaymentEU` | same | same |
| `Hook::disableHooksForModule(int $idModule)` | — | ✔ | ✔ |
| Services tagged `core.hook_module_exec_filter` (`HookModuleFilterInterface`) | — | — | ✔ |

- "No `Employee` in the context" includes CLI commands and webservice calls: the unidentified-visitor group restriction
  applies there. A module that the merchant restricted to some customer groups silently receives no hooks in cron/CLI.
- The list is cached per request in the in-memory `Cache` under `hook_module_exec_list__<idShop>_<idCustomer>` and is
  **not refreshed by `registerHook()`** — a hook registered during a request is normally not executed for that module
  until the next request. Not cached: `paymentOptions`, `displayPayment`, `displayPaymentEU`,
  `displayBackOfficeHeader`, `displayAdminLogin`.
- Hook-name matching is case-insensitive (`strtolower` everywhere), and PHP method names are case-insensitive too.

Checks done per module at call time when `$check_exceptions` is true:

| Check | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Per-controller exception list (`hook_module_exceptions`, section 2.4) | ✔ | ✔ | ✔ |
| Logged employee lacks `view` permission on the module → module skipped | every hook | every hook | **display hooks only** |

On 1.7.8 and 8.1 an employee profile without "view" access to your module makes your **action** hooks silent in the
back office for that employee (e.g. `actionOrderStatusPostUpdate` when that employee changes an order status).

### 1.6 Method name resolution

- Method name = `'hook' . ucfirst($hookName)` `[core] Hook::getMethodName`. `displayHeader` → `hookDisplayHeader`,
  `paymentOptions` → `hookPaymentOptions`, `actionObjectProductAddAfter` → `hookActionObjectProductAddAfter`.
- There is **no generic rule** that strips `display` / `action`. `hookHeader` works for `displayHeader` only because
  `Header` is an alias of `displayHeader` in the alias table (section 3). `Hook::callHookOn` tries the exact name of the
  hook the module is registered on first, then the canonical name and every alias.
- `is_callable()` is used, so a module with `__call()` is considered to implement every hook
  (`[native] ps_facetedsearch` routes all hooks through `__call` to a dispatcher class).
- Method signature: one argument, the params array. Do not type-hint keys you do not control; several core hooks pass
  different key sets from different call sites (see `actionProductUpdate`, `actionUpdateQuantity`).

### 1.7 Exceptions thrown inside a hook method

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `\Exception` in the hook method or `renderWidget()` | propagates to the caller (page / request fails) | debug mode: rethrown wrapped in `CoreException`; production: **swallowed silently, hook returns `''`, nothing logged** | same as 8.1 |
| Exception implementing `Core\Module\Exception\ModuleErrorInterface` | propagates | treated like any exception (swallowed in production) | always rethrown as is |
| `\Error` / `\TypeError` | propagates | propagates (only `Exception` is caught) | propagates |

`[core] Hook::callHookOn`, `Hook::coreRenderWidget`. "Debug mode" = `_PS_MODE_DEV_`. Practical meaning: on 8.1 / 9.1 in
production an exception inside an action hook aborts your logic half-way with no trace — catch and log inside the hook
yourself. Throwing to block a core operation is unreliable across versions (works on 1.7.8, ignored on 8.1 production,
works on 9.1 only with `ModuleErrorException`).

### 1.8 Chained hooks (`$chain = true`)

Used by the `filter*` hooks (`filterProductContent`, `filterCmsContent`, `filterCategoryContent`, `filterHtmlContent`, …)
and, on 9.1, by "override" hooks such as `actionOrderHasBeenShipped`. The module **must return the full params array**:

```php
public function hookFilterCmsContent($params)
{
    $params['object']['content'] = $this->transform($params['object']['content']);

    return $params; // mandatory: the next module receives this, and core reads $result['object']
}
```

If a module returns nothing, the next module is called with `null`; `Hook::callHookOn(Module, string, array)` is typed,
so this is a `TypeError` that breaks the page (all three versions). Core ignores the result when `['object']` is empty.

---

## 2. Registering and unregistering

### 2.1 `registerHook` `[core] Hook::registerHook`, `Module::registerHook($hook_name, $shop_list = null)`

- Accepts a string or an array of names. Returns `false` if the module has no id yet (call it after
  `parent::install()`).
- **The hook does not need to exist.** If no row named exactly `$hook_name` exists in `ps_hook` (aliases are not
  considered), one is created with `name = title = $hook_name`, `position = 1`. This is how custom hooks appear — and
  also how a typo or a hook that does not exist on this version leaves a dead row plus a dead registration.
- The module is appended at the last position of the hook (`MAX(position) + 1`) for every shop.
- Already registered → skipped (idempotent, safe to call again in upgrade scripts).
- Fires `actionModuleRegisterHookBefore` / `actionModuleRegisterHookAfter` (`object` = module, `hook_name`).

| Missing `hookXxx` method at registration | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Module does not implement `WidgetInterface` | no check, registered | dev mode: `PrestaShopModuleException` (install fails); production: warning logged, registered | same as 8.1 |
| Module implements `WidgetInterface` | registered | registered, no check (any hook name) | same as 8.1 |

So every hook registered on 8.1 / 9.1 needs its method even when the hook is version-specific: implement all methods,
register per version (section 10.6).

### 2.2 `unregisterHook($hook_id_or_name, $shop_list = null)`

Deletes the `hook_module` rows and re-packs positions; fires `actionModuleUnRegisterHookBefore/After`. Returns `false`
when the hook name is unknown. The `ps_hook` row itself is never deleted.

### 2.3 Uninstall

`Module::uninstall()` already unregisters the module from **all** hooks and deletes its hook exceptions on the three
versions `[core] classes/module/Module.php`. A module's `uninstall()` only has to call `parent::uninstall()`; manual
`unregisterHook` calls are needed only when dropping a hook in an upgrade script. Hook rows created by `registerHook`
stay in `ps_hook` after uninstall (harmless).

### 2.4 Positions and per-controller exceptions

- Execution order = `hook_module.position` ascending per shop. `Module::updatePosition($id_hook, $way, $position = null)`
  (`$way` 0 = up, 1 = down) moves a module; merchants do it in Design > Positions.
- Exceptions: `Module::registerExceptions($id_hook, array $excepts, $shop_list = null)` stores controller names in
  `hook_module_exceptions`; `Hook::exec` skips the module when the current controller matches. The compared name is
  `controller_name` for admin controllers (`AdminOrders`), `php_self` for front controllers (`product`, `category`,
  `order`), and `module-<module>-<controller>` for module front controllers. No controller in the context (CLI) →
  nothing matches.
- The Positions page only offers a hook for transplanting when `Module::isHookableOn($hook)` is true: the method exists,
  or the module is a widget and the hook is a display hook.
- Enabling or resetting a theme rewrites display-hook positions from `theme.yml` (`global_settings.hooks.modules_to_hook`)
  `[core] src/Core/Module/HookConfigurator.php`: for each hook listed there, the module list is **replaced** by the YAML
  list; modules already hooked are kept only where the YAML contains a `~` entry. Classic 1.7.8 and 8.1 have no `~`
  entries, Classic 9.1 and Hummingbird do — on 1.7.8 / 8.1 a theme reset removes third-party modules from
  `displayHome`, `displayTop`, `displayNav1`, `displayNav2`, `displayFooter`, `displayFooterBefore`, `displayLeftColumn`,
  `displayProductAdditionalInfo`, `displayReassurance`, … Offer a "re-register hooks" action in the module.

### 2.5 Useful static helpers (all three versions)

`Hook::getIdByName($name, bool $withAliases = true, bool $refreshCache = false)`, `Hook::getNameById($id)`,
`Hook::isModuleRegisteredOnHook($module, $hookName, $idShop)`, `$module->isRegisteredInHook($hookName)`,
`Hook::getHookModuleExecList($hookName = null)` (array of `id_hook`, `module`, `id_module`, or `false`),
`Hook::isDisplayHookName($name)`, `Hook::isHookCallableOn($module, $hookName)`, `Hook::$executed_hooks`.
Removed in 8: `Hook::getHookAliasList()`, `Hook::getRetroHookName()`. Added in 8: `Hook::disableHooksForModule()`.

`Hook::isDisplayHookName`: name starts with `display` (after alias normalisation), except `displayHeader` / `header`
which count as non-display; on 9.1 `dashboardData`, `dashboardZoneOne`, `dashboardZoneTwo` also count as display.

---

## 3. Hook aliases

The alias **mechanism** (table `ps_hook_alias`, columns `alias`, `name`) works on all three versions; only two helper
methods were removed in 8 (see 2.5). The table content is almost identical `[fixtures]`: 88 aliases in 1.7.8.11, 87 in
8.1.6 (`actionAfterDeleteProductInCart` dropped), 86 in 9.1.4 (`actionBeforeAjaxDie` dropped).

Behaviour `[core]`:

| Case | 1.7.8 | 8.1 / 9.1 |
|---|---|---|
| Module registered on the canonical hook, method named after an alias (`hookHeader`) | called | called, no notice |
| Module registered on the alias name (`registerHook('header')`) | a separate `ps_hook` row `header` is created; module is called when `displayHeader` executes | same, plus `E_USER_DEPRECATED` "The hook "header" is deprecated, please use "displayHeader"" on every execution |
| Core executes a name listed in `Hook::$deprecated_hooks` | `Tools::displayAsDeprecated` | list still present, no longer used |

Aliases still worth knowing because old modules use them (alias → canonical):
`Header`→`displayHeader`, `top`→`displayTop`, `footer`→`displayFooter`, `home`→`displayHome`,
`leftColumn`→`displayLeftColumn`, `rightColumn`→`displayRightColumn`, `extraLeft`→`displayLeftColumnProduct`,
`extraRight`→`displayRightColumnProduct`, `productfooter`→`displayFooterProduct`,
`productActions` and `displayProductButtons`→`displayProductAdditionalInfo`, `shoppingCart`→`displayShoppingCartFooter`,
`shoppingCartExtra`→`displayShoppingCart`, `orderConfirmation`→`displayOrderConfirmation`,
`paymentReturn`→`displayPaymentReturn`, `paymentTop`→`displayPaymentTop`, `customerAccount`→`displayCustomerAccount`,
`createAccountForm`→`displayCustomerAccountForm`, `backOfficeHeader`→`displayBackOfficeHeader`,
`backOfficeTop`→`displayBackOfficeTop`, `backOfficeFooter`→`displayBackOfficeFooter`, `adminOrder`→`displayAdminOrder`,
`adminCustomers`→`displayAdminCustomers`, `displayInvoice`→`displayAdminOrderTop`,
`displayBackOfficeOrderActions`→`displayAdminOrderSide`, `displayAdminListBefore`→`displayAdminGridTableBefore`,
`displayAdminListAfter`→`displayAdminGridTableAfter`, `newOrder`→`actionValidateOrder`,
`updateOrderStatus`→`actionOrderStatusUpdate`, `postUpdateOrderStatus`→`actionOrderStatusPostUpdate`,
`paymentConfirm`→`actionPaymentConfirmation`, `cart`→`actionCartSave`, `createAccount`→`actionCustomerAccountAdd`,
`authentication`→`actionAuthentication`, `addproduct`→`actionProductAdd`, `updateproduct`→`actionProductUpdate`,
`deleteproduct`→`actionProductDelete`, `afterSaveProduct`→`actionProductSave`, `updateQuantity`→`actionUpdateQuantity`,
`updateCarrier`→`actionCarrierUpdate`, `processCarrier`→`actionCarrierProcess`, `beforeCarrier`→`displayBeforeCarrier`,
`orderSlip`→`actionOrderSlipAdd`, `cancelProduct`→`actionProductCancel`, `watermark`→`actionWatermark`,
`actionBeforeCartUpdateQty`→`actionCartUpdateQuantityBefore`, `actionBeforeAuthentication`→`actionAuthenticationBefore`,
`actionBeforeSubmitAccount`→`actionSubmitAccountBefore`.

Rule for new code: register and name methods with canonical names only. The legacy order-page names
`displayAdminOrderLeft/Right/TabOrder/TabShip/ContentOrder/ContentShip` are **not** aliases — they are simply never
executed on these versions (use the `displayAdminOrder*` family in 7.13).

---

## 4. The Symfony side

### 4.1 Services and safe calls

| Item | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Service `prestashop.core.hook.dispatcher` (`Core\Hook\HookDispatcher`, public) | ✔ | ✔ | ✔ |
| Autowire by `PrestaShop\PrestaShop\Core\Hook\HookDispatcherInterface` | — | ✔ | ✔ |
| `->dispatchWithParameters($hookName, array $params = [])` (no return value) | ✔ | ✔ | ✔ |
| `->dispatchRenderingWithParameters($hookName, array $params = [])` → `RenderedHook` (`getContent()` = `[module => html]`, `outputContent()` = string) | ✔ | ✔ | ✔ |
| `FrameworkBundleAdminController::dispatchHook($name, array $params)` / `renderHook($name, array $params)` | ✔ | ✔ | ✔ (class deprecated) |
| `PrestaShopAdminController::dispatchHookWithParameters(string $name, array $params = [])` | — | — | ✔ |
| `Core\Hook\HookDispatcherAwareTrait` | ✔ | ✔ | — removed |
| Adapter service `prestashop.hook.dispatcher`: `dispatch()` argument order | `($eventName, $event)` | `($eventName, $event)` | `($event, $eventName)` |

Use `dispatchWithParameters` / `dispatchRenderingWithParameters` on `prestashop.core.hook.dispatcher` (or plain
`Hook::exec`) — both are identical on the three versions. Do not call `dispatch()` directly, and do not call
`dispatchWithParameters` on the adapter service `prestashop.hook.dispatcher` on 1.7.8 (it passes a `Hook` object as the
event name there `[core] src/Adapter/Hook/HookDispatcher.php`).

### 4.2 How a Symfony dispatch reaches a module `[core] src/Adapter/LegacyHookSubscriber.php`

- When the dispatcher service is built, `LegacyHookSubscriber::getSubscribedEvents()` reads **every row of `ps_hook`**
  and, per hook, the module exec list; it registers one listener per (hook, module). Each listener calls
  `Hook::exec($hookName, $params, $idModule, $isRendering)` — one `exec` per module.
- Consequences: `altern` is always 1; `$chain` is impossible; a hook row created later in the same request is not
  dispatched; anything a module `echo`es is discarded (`ob_start()` / `ob_get_clean()` around each listener) — return
  the HTML.
- The subscriber returns no listeners when the legacy context has no shop or no employee (cache warm-up, some CLI
  commands): hooks dispatched through Symfony are then silently not delivered.
- Parameters passed by reference in the core call (`'data' => &$data`) stay references in `$params`; assign to
  `$params['data']` to modify them.

### 4.3 Twig `[core] src/PrestaShopBundle/Twig/HookExtension.php`

- `{{ renderhook('displayAdminOrderMain', {'id_order': orderId}) }}` — function and filter, lower-case, output is
  marked safe HTML. Present on the three versions. (Docs write `renderHook`; core templates use `renderhook`.)
- `renderhooksarray('hook', {...})` → list of `{id, name, content, attributes}` per module; `hooksarraycontent(list)`.
  `hookcount()` exists on 1.7.8 only.

### 4.4 Smarty `[core] config/smarty.config.inc.php`

- `{hook h='displayFoo' key=$value}` → `Hook::exec('displayFoo', ['key' => $value, 'smarty' => $smarty])`.
- `{hook h='displayFoo' mod='mymodule'}` → only that module (empty string when it is not installed).
- `{hook h='displayFoo' excl='moda,modb'}` → every registered module except the listed ones.

### 4.5 `actionDispatcher*` on Symfony pages

`actionDispatcherBefore` (`controller_type`) and `actionDispatcherAfter` (`controller_type`, `controller_class`,
`is_module`) are also dispatched for Symfony BO routes by `ActionDispatcherLegacyHooksSubscriber` on the three versions
(`controller_type` 2 for admin controllers, 0 otherwise). `actionDispatcher` is fired by `classes/Dispatcher.php` for
legacy controllers only; on 9.1 legacy admin controllers run inside the Symfony kernel
(`src/PrestaShopBundle/Controller/Admin/LegacyController.php`) and still get the three hooks. `controller_type` values:
`Dispatcher::FC_FRONT = 1`, `FC_ADMIN = 2`; module front controllers are reported as `1` with `is_module = 1`.
`actionDispatcherAfter` only runs when the controller returns normally — a redirect or `exit` skips it.

---

## 5. Widgets

`PrestaShop\PrestaShop\Core\Module\WidgetInterface` (same on the three versions):

```php
public function renderWidget($hookName, array $configuration);        // returns HTML
public function getWidgetVariables($hookName, array $configuration);  // returns the template variables
```

- **Any display hook without a dedicated method.** When a widget module is registered on a display hook
  (`Hook::isDisplayHookName`) and has no `hookDisplayXxx` method, `Hook::exec` calls
  `renderWidget('displayXxx', $params)` (via `Hook::coreRenderWidget`). A real `hookDisplayXxx` method takes precedence.
  Action hooks never fall back to `renderWidget`. This is what lets a merchant transplant a widget module to any display
  hook from Design > Positions.
- `$configuration` is the hook params array (`cookie`, `cart`, `altern`, `smarty`, plus the template attributes).
- `{widget name='mymodule'}` in a front template calls `renderWidget(null, $params)` directly — no hook registration
  needed. `{widget name='mymodule' hook='displayFooter' foo='bar'}` passes `'displayFooter'` as `$hookName` and the
  remaining attributes (including `hook`) as `$configuration`.
- `{widget_block name='mymodule'}…{/widget_block}` assigns `getWidgetVariables()` to Smarty for the enclosed markup, so
  a theme can re-skin the widget without the module template.
- `{widget}` is registered in `config/smartyfront.config.inc.php`: front office templates only.
- `coreRenderWidget` returns `null` when the module is disabled (and, on 1.7.8 / 8.1, when it is disabled for mobile
  devices on a mobile request).

| `{widget name='x'}` when module `x` is missing or not a widget | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Result | `Exception` → page breaks | `Exception` → page breaks | nothing rendered, `E_USER_NOTICE` in dev mode |

In the bundled 9.1 themes only `ps_sharebuttons` is called with `{widget}`; everything else goes through hooks.

---

## 6. Dynamic hook families (exact name-building rules)

### 6.1 ObjectModel `[core] classes/ObjectModel.php`

Every `add()`, `update()`, `delete()` of any `ObjectModel` (core or module) fires a generic and a class-specific pair:

```
actionObjectAddBefore      actionObject<Class>AddBefore
actionObjectAddAfter       actionObject<Class>AddAfter
actionObjectUpdateBefore   actionObject<Class>UpdateBefore
actionObjectUpdateAfter    actionObject<Class>UpdateAfter
actionObjectDeleteBefore   actionObject<Class>DeleteBefore
actionObjectDeleteAfter    actionObject<Class>DeleteAfter
```

- `<Class>` = `str_replace('\\', '', get_class($object))`: `Product`, `Order`, `Customer`, `Cart`, `Address`,
  `OrderHistory`, `SpecificPrice`, `StockAvailable`, `CartRule`… (never `ProductCore`). A namespaced module entity
  `MyVendor\MyModule\Entity\Thing` gives `actionObjectMyVendorMyModuleEntityThingAddAfter`.
- Params: `['object' => $object]` (the live instance; on `AddAfter` it has its id).
- `save()` goes through `add()` / `update()`. Raw `Db` writes, `ObjectModel::updateMultishopTable` style SQL and
  Doctrine entities fire nothing.
- 9.1 only: `actionObjectDuplicateAfter` and `actionObject<Class>DuplicateAfter` (`oldObject`, `newObject`) from
  `duplicateObject()`.
- Class rename: the attribute-value class is `Attribute` on 1.7.8 and `ProductAttribute` on 8.1 / 9.1, so the hooks are
  `actionObjectAttribute*` on 1.7.8 and `actionObjectProductAttribute*` on 8.1 / 9.1.
- Related but different: `actionObjectProductInCartDeleteBefore/After` are fixed names fired by
  `controllers/front/CartController.php` (`id_cart`, `id_product`, `id_product_attribute`, `customization_id`,
  `id_address_delivery`), not by ObjectModel.

### 6.2 Legacy admin controllers `[core] classes/controller/AdminController.php`

`<Name>` = `controller_name` = class name without the `Controller` suffix (`AdminCartRules`, `AdminCarriers`,
`AdminMymoduleThings` for a module admin controller). `<Class>` = full class name (`AdminCartRulesController`).

| Hook | Params (all by reference unless noted) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `action<Name>ListingFieldsModifier` | in `getList()`: `select`, `join`, `where`, `group_by`, `order_by`, `order_way`, `fields`; in `processFilter()`: `fields` only | ✔ | ✔ | ✔ |
| `action<Name>ListingResultsModifier` | `list`, `list_total` | ✔ | ✔ | ✔ |
| `action<Name>FormModifier` | `object`, `fields`, `fields_value`, `form_vars` | ✔ | ✔ | ✔ |
| `action<Name>OptionsModifier` | `options`, `option_vars` | ✔ | ✔ | ✔ |
| `actionAdmin<Action>Before` / `action<Class><Action>Before` | `controller` (by value) | ✔ | ✔ | ✔ |
| `actionAdmin<Action>After` / `action<Class><Action>After` | `controller`, `return` | ✔ | ✔ | ✔ |
| `actionAdminControllerInitBefore` / `InitAfter` | `controller` | ✔ | ✔ | ✔ |
| `actionAdminControllerSetMedia` | none | ✔ | ✔ | ✔ (also on Symfony pages, see 7.12) |

- `<Action>` = `ucfirst($this->action)` (`Save`, `Delete`, `New`, `Update_options`, …) or the AJAX `action` request
  value for `ajaxProcess<Action>` methods.
- `ListingFieldsModifier` fires twice per list request with two different param sets — test `isset($params['select'])`.
- These hooks exist only for pages still served by a legacy `AdminController`. The number of legacy admin controllers
  shrinks: 46 files in `controllers/admin` on 1.7.8, 42 on 8.1, 29 on 9.1 (gone in 9.1 among others: `AdminProducts`,
  `AdminModules`, `AdminLogin`, `AdminFeatures`, `AdminAttributesGroups`, `AdminCarts`, `AdminStatuses`, `AdminStates`,
  `AdminSuppliers`, `AdminImages`). A page migrated to Symfony needs the grid / form hooks below instead; see
  [[back-office]] for the page-by-page status.

### 6.3 Front controllers `[core] classes/controller/Controller.php`, `FrontController.php`

| Hook | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `actionControllerInitBefore` / `actionControllerInitAfter` (front and legacy admin) | `controller` | ✔ | ✔ | ✔ |
| `actionFrontControllerInitBefore` / `actionFrontControllerInitAfter` | `controller` | ✔ | ✔ | ✔ |
| `actionFrontControllerSetMedia` | none | ✔ | ✔ | ✔ |
| `actionFrontControllerSetVariables` | `templateVars` (by ref) | ✔ | ✔ | ✔ |
| `actionBuildFrontEndObject` | `obj` (by ref) — the JS `prestashop` object | ✔ | ✔ | ✔ |
| `actionOutputHTMLBefore` | `html` (by ref) | ✔ | ✔ | ✔ |
| `actionAjaxDie<Class><Method>Before` | `value` (by value on 1.7.8, by reference on 8.1 / 9.1) | ✔ | ✔ | ✔ |
| `actionAjaxDieBefore`, `actionBeforeAjaxDie<Class><Method>` | `controller`, `method`, `value` | ✔ | ✔ | — |
| `action<Class>InitBefore` / `action<Class>InitAfter` | `controller` | — | — | ✔ |
| `action<Class>SetMedia` | none | — | — | ✔ |
| `action<Class>SetVariablesBefore` / `action<Class>SetVariables` | `templateVars` (by ref), `cart` (Before only) | — | — | ✔ |
| `actionBuild<Class>FrontEndObject` | `obj` | — | — | ✔ |
| `actionOutput<Class>HTMLBefore` | `html` | — | — | ✔ |
| `display<Class>Header` | none; appended to `displayHeader` output | — | — | ✔ |
| `actionFrontControllerSetVariablesBefore`, `actionFrontControllerDetectContextCountryAfter`, `actionFrontControllerInitContextCurrencyAfter` | `templateVars`+`cart` / `controller` / `controller` | — | — | ✔ |

`<Class>` = `get_class($controller)`: `ProductController`, `CategoryController`, `CartController`, `OrderController`,
`IndexController`; a module front controller gives `<Module><Controller>ModuleFrontController`
(`actionMymoduleDisplayModuleFrontControllerSetMedia`). `<Method>` in `actionAjaxDie…` is the calling method name
(`displayAjaxRefresh`…). On 1.7.8 / 8.1 filter by page inside the generic hook instead:
`$this->context->controller->php_self === 'product'`.

The return value of `actionFrontControllerSetVariables` is assigned to Smarty as `$modules.<modulename>` (and, on 9.1,
merged with the result of `action<Class>SetVariables`).

### 6.4 Symfony grids `[core] src/Core/Grid/*`

Name = `'action' . Container::camelize($gridId) . <Suffix>`; `camelize('order_states')` = `OrderStates`.

| Hook | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `action<GridId>GridDefinitionModifier` | `definition` (`GridDefinitionInterface`) | ✔ | ✔ | ✔ |
| `action<GridId>GridQueryBuilderModifier` | `search_query_builder`, `count_query_builder` (Doctrine DBAL `QueryBuilder`), `search_criteria` | ✔ | ✔ | ✔ |
| `action<GridId>GridDataModifier` | `data` (`GridData`, by ref) | ✔ | ✔ | ✔ |
| `action<GridId>GridFilterFormModifier` | `filter_form_builder` (`FormBuilderInterface`) | ✔ | ✔ | ✔ |
| `action<GridId>GridPresenterModifier` | `presented_grid` (array, by ref) | ✔ | ✔ | ✔ |
| `displayAdminGridTableBefore` / `displayAdminGridTableAfter` | `grid`, `legacy_controller`, `controller` | ✔ | ✔ | ✔ |

Grid ids that have a definition factory under `src/Core/Grid/Definition/Factory`:

| Available | Grid ids |
|---|---|
| 1.7.8, 8.1, 9.1 | `customer`, `order`, `category`, `cms_page`, `cms_page_category`, `address`, `manufacturer`, `manufacturer_address`, `supplier`, `currency`, `language`, `employee`, `profile`, `contact`, `tax`, `tax_rules_group`, `zone`, `carrier`, `attribute`, `attribute_group`, `attachment`, `catalog_price_rule`, `customer_discount`, `customer_address`, `credit_slip`, `merchandise_return`, `order_message`, `order_states`, `order_return_states`, `outstanding`, `meta`, `email_logs`, `logs`, `sql_request`, `webservice_key`, `backup`, `empty_category` |
| 8.1, 9.1 | `product`, `country`, `state`, `title`, `customer_thread`, `search_engine`, `security_session_customer`, `security_session_employee` |
| 9.1 only | `cart`, `customer_cart`, `customer_order`, `customer_bought_product`, `customer_viewed_product`, `customer_groups`, `discount`, `feature`, `feature_value`, `store`, `tag`, `tax_rules`, `image_type`, `alias`, `api_client`, `shipment` |

A factory existing does not prove the BO page uses it on that version (e.g. the product list is the legacy catalog page
on 1.7.8 and optional on 8.1) — check [[back-office]] before relying on a grid hook for a given page.

### 6.5 Symfony forms `[core] src/Core/Form/IdentifiableObject/*`, `src/Core/Form/Handler.php`, `FormHandler.php`

Identifiable-object forms (create / edit pages). `<FormName>` = camelized form name = the form type's block prefix
(`customer` → `Customer`, `cms_page` → `CmsPage`, `root_category` → `RootCategory`, `product` → `Product`).

| Hook | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `action<FormName>FormBuilderModifier` | `form_builder`, `data` (ref), `options` (ref), `id` (null on create) | ✔ | ✔ | ✔ |
| `action<FormName>FormDataProviderData` | `data` (ref), `id`, `options` (ref) | — | ✔ | ✔ |
| `action<FormName>FormDataProviderDefaultData` | `data` (ref), `options` (ref) | — | ✔ | ✔ |
| `actionBeforeCreate<FormName>FormHandler` | `form_data` (ref) | ✔ | ✔ | ✔ |
| `actionAfterCreate<FormName>FormHandler` | `id`, `form_data` (ref) | ✔ | ✔ | ✔ |
| `actionBeforeUpdate<FormName>FormHandler` | `form_data` (ref), `id` | ✔ | ✔ | ✔ |
| `actionAfterUpdate<FormName>FormHandler` | `id`, `form_data` (ref) | ✔ | ✔ | ✔ |

Because `FormDataProviderData` does not exist on 1.7.8, the portable way to pre-fill an added field is inside
`FormBuilderModifier`: `$params['data']['my_field'] = $value; $params['form_builder']->setData($params['data']);`.

Form names pre-registered in the fresh-install hook table `[fixtures]` (examples, not exhaustive):
1.7.8: `Customer`, `Category`, `RootCategory`, `CmsPage`, `CmsPageCategory`, `Manufacturer`, `ManufacturerAddress`,
`Contact`, `Currency`, `Employee`, `Language`, `Meta`, `OrderMessage`, `OrderState`, `OrderReturnState`, `Profile`,
`Tax`, `Zone`, `WebserviceKey`, `SqlRequest`, `Attachment`, `CatalogPriceRule`, `Feature`, `Product`;
added in 8.1: `Country`, `State`, `TaxRulesGroup`, `SearchEngine`, `OrderReturn`, `CreateProduct`, `ProductImage`,
`ProductShops`, `CombinationList`, `CategoryTreeSelector`; added in 9.1: `Carrier`, `CartRule`, `FeatureValue`,
`ImageType`, `Tag`, `Title`, `ApiClient`, `SearchTerm`.

Options / settings forms (`Core\Form\Handler` and `FormHandler`): `action<HookName>Form` (`form_builder`) when the form
is built and `action<HookName>Save` (`errors` by ref, `form_data` by ref) when saved; `<HookName>` is a constructor
argument of the handler service (for instance `BackOfficeLogin`, `EmployeeRequestPasswordReset` on 9.1 →
`actionBackOfficeLoginForm`, `actionEmployeeRequestPasswordResetSave`).

### 6.6 Other generated names

- `displayPDF<Template>` from `classes/pdf/HTMLTemplate.php`: `<Template>` = PDF template class without the
  `HTMLTemplate` prefix (`displayPDFInvoice`, `displayPDFDeliverySlip`, `displayPDFOrderSlip`, `displayPDFOrderReturn`,
  `displayPDFSupplyOrderForm`); params `object`, `smarty` (a non-escaping clone); output is printed in the PDF.
  All three versions.
- `actionAdmin<Area>ControllerPostProcess<Section>Before` on Symfony settings pages (performance, administration,
  geolocation, localization, SEO & URLs, order / product preferences): present on the three versions, exact section
  names vary — grep the controller before using one.

---
## 7. Catalogue of the hooks module developers use most

Columns `1.7.8 | 8.1 | 9.1`: ✔ = fired by core / bundled theme, — = not fired. "Theme" = called by `{hook h=…}` in the
Classic theme templates (and Hummingbird on 9.1 unless noted) — a third-party theme may omit any of them.
Params list only the keys core passes; `cookie`, `cart`, `altern` (and `smarty` for theme hooks) are always added.

### 7.1 Front office page skeleton and assets

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionFrontControllerSetMedia` | `FrontController::setMedia()` — before `postProcess()` | none | ✔ | ✔ | ✔ |
| `displayHeader` | `FrontController::initContent()` → `$HOOK_HEADER`, printed inside `<head>` | none | ✔ | ✔ | ✔ |
| `displayAfterTitleTag` | theme `_partials/head.tpl` | none | ✔ | ✔ | ✔ |
| `displayAfterBodyOpeningTag` / `displayBeforeBodyClosingTag` | theme `layouts/layout-both-columns.tpl` | none | ✔ | ✔ | ✔ |
| `displayBanner`, `displayNav1`, `displayNav2`, `displayTop`, `displayNavFullWidth` | theme `_partials/header.tpl` | none | ✔ | ✔ | ✔ |
| `displayWrapperTop` / `displayWrapperBottom`, `displayContentWrapperTop` / `displayContentWrapperBottom` | theme layouts | none | ✔ | ✔ | ✔ |
| `displayLeftColumn` / `displayRightColumn` | theme layouts (only on layouts that have the column) | none | ✔ | ✔ | ✔ |
| `displayFooterBefore`, `displayFooter`, `displayFooterAfter` | theme `_partials/footer.tpl` | none | ✔ | ✔ | ✔ |
| `displayHome` | `controllers/front/IndexController.php` → `$HOOK_HOME` | none | ✔ | ✔ | ✔ |
| `displayModalContent` | Hummingbird `layouts/layout-both-columns.tpl` only | none | — | — | Hummingbird only |
| `displayMaintenance` | `FrontController` maintenance page | none | ✔ | ✔ | ✔ |
| `overrideLayoutTemplate` | `FrontController::getLayout()` — return a layout path | `default_layout`, `entity`, `locale`, `controller`, `content_only` | ✔ | ✔ | ✔ |
| `displayOverrideTemplate` | `FrontController::getTemplateFile()` — return a template path | `controller`, `template_file`, `entity`, `id`, `locale` | ✔ | ✔ | ✔ |
| `actionOutputHTMLBefore` | `FrontController::smartyOutputContent()` | `html` (ref) | ✔ | ✔ | ✔ |

`displayHeader` vs `actionFrontControllerSetMedia`: register CSS/JS in `actionFrontControllerSetMedia`
(`$this->context->controller->registerStylesheet()` / `registerJavascript()`); use `displayHeader` only to *print*
something in `<head>` (meta tags, inline JSON). Assets registered inside `displayHeader` still work — the asset lists
are assigned to Smarty later, in `FrontController::display()` — but the split keeps `displayHeader` cheap.
On AJAX front requests (`$this->ajax` true) `FrontController::init()` sets `display_header = false`, so `setMedia()` and
`actionFrontControllerSetMedia` are skipped, while `displayHeader` still runs whenever the controller's `initContent()`
calls `parent::initContent()` (product refresh, cart actions) — its output is simply not used.

### 7.2 Product page (front)

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `displayProductAdditionalInfo` | theme `catalog/_partials/product-additional-info.tpl` (Classic also in `quickview.tpl`; Hummingbird quickview does not) | `product` (lazy array) | ✔ | ✔ | ✔ |
| `displayProductActions` | theme `product-add-to-cart.tpl` | `product` | ✔ | ✔ | ✔ |
| `displayAfterProductThumbs` | theme `product-cover-thumbnails.tpl` | `product` | ✔ | ✔ | ✔ |
| `displayReassurance` | theme `catalog/product.tpl`, `checkout/cart.tpl`, `checkout/checkout.tpl` | none | ✔ | ✔ | ✔ |
| `displayFooterProduct` | theme `catalog/product.tpl` | `product`, `category` | ✔ | ✔ | ✔ |
| `displayLeftColumnProduct` / `displayRightColumnProduct` | theme layouts | 1.7.8: none; 8.1 / 9.1 left column: `product`, `category` | ✔ | ✔ | ✔ |
| `displayProductPriceBlock` | theme price / miniature / cart-line / order-confirmation templates and `mails/_partials/order_conf_product_list.tpl` | `product`, `type` (`old_price`, `price`, `after_price`, `before_price`, `unit_price`, `weight`, `custom_price`), sometimes `hook_origin` | ✔ | ✔ | ✔ |
| `displayProductExtraContent` | `controllers/front/ProductController.php` via `ProductExtraContentFinder` | `product` = **`Product` object**; must return an array of `PrestaShop\PrestaShop\Core\Product\ProductExtraContent` | ✔ | ✔ | ✔ |
| `actionProductOutOfStock` | theme (despite the `action` prefix it is a template hook) | `product` | ✔ | ✔ | ✔ |
| `displayCustomization` | `classes/Product.php` — only the module owning the customization (`id_module`) | `customization` | ✔ | ✔ | ✔ |
| `filterProductContent` (chained) | `ProductController::initContent()` | `object` (product lazy array) | ✔ | ✔ | ✔ |
| `actionGetProductPropertiesBefore` / `After` / `AfterUnitPrice` | `Product::getProductProperties()` — once per product row | `id_lang`, `product` (array, ref), `context` | ✔ | ✔ | ✔ |
| `actionProductPriceCalculation` | `Product::priceCalculation()` | `id_shop`, `id_product`, `id_product_attribute`, `id_customization`, `id_country`, `id_state`, `zip_code`, `id_currency`, `id_group`, `id_cart`, `id_customer`, `quantity`, `price` (ref), … | — | ✔ | ✔ |

`displayProductExtraContent` throws when a module returns anything other than `ProductExtraContent` objects — the product
page breaks. `displayProductAdditionalInfo` is also the canonical target of the old `displayProductButtons`.

### 7.3 Listings and search

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `displayProductListReviews` | theme `miniatures/product.tpl` — once per product card | `product` | ✔ | ✔ | ✔ |
| `displayHeaderCategory` / `displayFooterCategory` | theme `catalog/listing/product-list.tpl` | none | ✔ | ✔ | ✔ |
| `productSearchProvider` | `ProductListingFrontController` — return a `ProductSearchProviderInterface` to take over a listing | `query` | ✔ | ✔ | ✔ |
| `actionProductSearchProviderRunQueryBefore` / `After` | same | `query` (+ `result` for After) | ✔ | ✔ | ✔ |
| `filterProductSearch` | same | `searchVariables` (ref) | ✔ | ✔ | ✔ |
| `actionProductSearchAfter` | same | the search variables array itself is the params | ✔ | ✔ | ✔ |
| `actionSearch` | `src/Adapter/Search/SearchProductSearchProvider.php` | `searched_query`, `total`, `expr` | ✔ | ✔ | ✔ |
| `filterCategoryContent`, `filterManufacturerContent`, `filterSupplierContent` (chained) | listing controllers | `object` | ✔ | ✔ | ✔ |
| `displaySearch` | Classic `errors/not-found.tpl` only | none | ✔ | ✔ | Classic only (not in Hummingbird) |
| `displayNotFound` | theme `errors/not-found.tpl` | none | ✔ | ✔ | ✔ |

### 7.4 Cart

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionCartSave` | `Cart::add()` and `Cart::update()` (after the DB write) | `cart` (`Cart`) | ✔ | ✔ | ✔ |
| `actionCartUpdateQuantityBefore` | `Cart::updateQty()` | `cart`, `product` (`Product`), `id_product_attribute`, `id_customization`, `quantity`, `operator` (`up`/`down`), `id_address_delivery`, `shop`, `auto_add_cart_rule` | ✔ | ✔ | ✔ |
| `actionObjectProductInCartDeleteBefore` / `After` | `controllers/front/CartController.php` | `id_cart`, `id_product`, `id_product_attribute`, `customization_id`, `id_address_delivery` | ✔ | ✔ | ✔ |
| `actionCartSummary` | `Cart::getSummaryDetails()` | the summary array itself | ✔ | ✔ | ✔ |
| `displayShoppingCart`, `displayShoppingCartFooter` | theme `checkout/cart.tpl` | none | ✔ | ✔ | ✔ |
| `displayCartExtraProductActions` | theme `cart-detailed-product-line.tpl` | `product` | ✔ | ✔ | ✔ |
| `displayCartExtraProductInfo` | same template | `product` | — | — | ✔ |
| `displayExpressCheckout` | theme `cart-detailed-actions.tpl` | none | ✔ | ✔ | ✔ |
| `displayCheckoutSubtotalDetails` | theme `cart-detailed-totals.tpl`, `ps_shoppingcart/modal.tpl` | `subtotal` | ✔ | ✔ | ✔ |
| `displayCartModalContent` / `displayCartModalFooter` | theme override of `ps_shoppingcart/modal.tpl` | `product` | ✔ | ✔ | ✔ |
| `displayCrossSellingShoppingCart` | theme: `cart-empty.tpl` on 1.7.8, `cart.tpl` on 8.1 / 9.1 | none | ✔ (empty cart) | ✔ | ✔ |
| `actionFilterDeliveryOptionList` | `Cart::getDeliveryOptionList()` | `delivery_option_list` (ref); `cart` on 9.1 only | — | ✔ | ✔ |
| `actionDuplicateCartData`, `actionUpdateCartAddress`, `actionCartGetPackageShippingCost`, `actionOverrideShippingFreePrice` / `…FreeWeight` | `classes/Cart.php` | see source | — | — | ✔ |
| `actionApplyCartRule`, `actionValidateCartRule`, `actionGetCartRuleContextualValue` | `src/Core/Cart/CartRuleCalculator.php`, `classes/CartRule.php` | see source | — | — | ✔ |

`actionBeforeCartUpdateQty` is commented out in 1.7.8 core and absent later; only the alias mapping to
`actionCartUpdateQuantityBefore` remains.

### 7.5 Checkout

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionCheckoutRender` | `controllers/front/OrderController.php` | `checkoutProcess` (ref) | ✔ | ✔ | ✔ |
| `displayPersonalInformationTop` | theme `steps/personal-information.tpl` | `customer` | ✔ | ✔ | ✔ |
| `displayAddressSelectorBottom` | theme `steps/addresses.tpl` | none | — | ✔ | ✔ |
| `displayBeforeCarrier` / `displayAfterCarrier` | `classes/checkout/CheckoutDeliveryStep.php` | `cart` | ✔ | ✔ | ✔ |
| `displayCarrierExtraContent` | `classes/checkout/DeliveryOptionsFinder.php` — only the module owning the carrier | `carrier` (array of carrier data; a `Carrier` object when the 9.1 `improved_shipment` feature flag is on) | ✔ | ✔ | ✔ |
| `actionCarrierProcess` | `CheckoutDeliveryStep` on delivery form submit | `cart` | ✔ | ✔ | ✔ |
| `actionValidateStepComplete` | `CheckoutDeliveryStep` — only the module owning the selected carrier | `step_name` (`delivery`), `request_params`, `completed` (ref) | ✔ | ✔ | ✔ |
| `displayPaymentTop`, `displayPaymentByBinaries` | theme `steps/payment.tpl` | none | ✔ | ✔ | ✔ |
| `displayCheckoutBeforeConfirmation` | theme `steps/payment.tpl` | none | — | ✔ | ✔ |
| `displayCheckoutSummaryTop` | theme `cart-summary-top.tpl` | none | ✔ | ✔ | ✔ |
| `termsAndConditions` | `classes/checkout/ConditionsToApproveFinder.php` (array return) | none | ✔ | ✔ | ✔ |
| `actionCheckoutStepRenderTemplate` | `classes/checkout/AbstractCheckoutStep.php` | `template`, `params`, `extraParams`, `defaultParams` (all ref) | — | — | ✔ |
| `displayOrderConfirmation` | `controllers/front/OrderConfirmationController.php` → `$HOOK_ORDER_CONFIRMATION` | `order` (`Order`) | ✔ | ✔ | ✔ |
| `displayOrderConfirmation1` / `2` | theme `checkout/order-confirmation.tpl` | none | ✔ | ✔ | ✔ |
| `overrideMinimalPurchasePrice` | `ModuleFrontController` (payment controllers), cart presenter | `minimalPurchase` (ref) | ✔ | ✔ | ✔ |

### 7.6 Order lifecycle

Sequence when a payment module calls `validateOrder()` `[core] classes/PaymentModule.php`, `classes/order/OrderHistory.php`:

1. `actionValidateOrderBefore` — 9.1 only (`cart`, `customer`, `currency`, `id_order_state` by ref, `payment_method`).
2. Per order created from the cart (a cart can be split into several orders): `actionObjectOrderAddBefore/After`,
   order details, then **`actionValidateOrder`** (`cart`, `order`, `customer`, `currency`, `orderStatus` = `OrderState`).
   At this point the order has no state yet and no history row.
3. `OrderHistory::changeIdOrderState()`: `actionPaymentConfirmation` (only when the new state is `PS_OS_PAYMENT` or
   `PS_OS_WS_PAYMENT`; `id_order`) → **`actionOrderStatusUpdate`** → invoice / stock / payment logic (`actionSetInvoice`)
   → **`actionOrderStatusPostUpdate`**. During both status hooks `Order::current_state` in the database is still the
   **old** state.
4. `OrderHistory::addWithemail()`: history row inserted, `orders.current_state` updated, then
   `actionOrderHistoryAddAfter` (`order_history`), then the status e-mail.
5. If the order is switched to a back-order state, steps 3–4 run a second time in the same request.
6. Order confirmation e-mail (mail hooks, 7.8).
7. `actionValidateOrderAfter` — 8.1 / 9.1, once (`cart`, `order`, `orders` list, `customer`, `currency`, `orderStatus`).

| Hook | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `actionValidateOrder` | `cart`, `order`, `customer`, `currency`, `orderStatus` | ✔ | ✔ | ✔ |
| `actionValidateOrderAfter` | + `orders` | — | ✔ | ✔ |
| `actionValidateOrderBefore` | see above | — | — | ✔ |
| `actionOrderStatusUpdate` | `newOrderStatus` (`OrderState`), `id_order`; `oldOrderStatus` **8.1 / 9.1 only** | ✔ | ✔ | ✔ |
| `actionOrderStatusPostUpdate` | same keys | ✔ | ✔ | ✔ |
| `actionOrderHistoryAddAfter` | `order_history` (`OrderHistory`) | ✔ | ✔ | ✔ |
| `actionPaymentConfirmation` | `id_order` | ✔ | ✔ | ✔ |
| `actionPaymentCCAdd` | `paymentCC` (`OrderPayment`) | ✔ | ✔ | ✔ |
| `actionSetInvoice` | keys are class names: `Order`, `OrderInvoice`, plus `use_existing_payment` | ✔ | ✔ | ✔ |
| `actionOrderEdited` | `order` — BO add / edit / delete product line | ✔ | ✔ | ✔ |
| `actionProductCancel` | `order`, `id_order_detail`, `cancel_quantity`, `action` (`CancellationActionType` constant), `cancel_amount` (partial refund only) | ✔ | ✔ | ✔ |
| `actionOrderSlipAdd` | `order`, `productList`, `qtyList`; `orderSlipCreated` 9.1 only | ✔ | ✔ | ✔ |
| `actionOrderReturn` | `orderReturn` (front merchandise return) | ✔ | ✔ | ✔ |
| `actionAdminOrdersTrackingNumberUpdate` | `order`, `customer`, `carrier` | ✔ | ✔ | ✔ |
| `actionUpdateQuantity` | `id_product`, `id_product_attribute`, `quantity`; `delta_quantity` and `id_shop` depend on the call site and version | ✔ | ✔ | ✔ |
| `actionGenerateDocumentReference` | `type` (`order`) — return a reference string | — | ✔ | ✔ |
| `actionOrderHasBeenShipped` / `actionOrderHasBeenDelivered` | `order` — chained *query* hooks behind `Order::hasBeenShipped()` / `hasBeenDelivered()`; return a bool to override | — | — | ✔ |

For 1.7.8 compatibility read the previous state yourself in `actionOrderStatusUpdate`:
`$old = (int) (new Order((int) $params['id_order']))->current_state;` (valid because the state is not yet saved).

### 7.7 Customer account and authentication

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionAuthenticationBefore` / `actionAuthentication` | `classes/form/CustomerLoginForm.php` | none / `customer` | ✔ | ✔ | ✔ |
| `actionCustomerLogoutBefore` / `After` | `Customer::logout()` and `mylogout()` | `customer` | ✔ | ✔ | ✔ |
| `actionSubmitAccountBefore` | registration controller (`AuthController` on 1.7.8, `RegistrationController` on 8.1 / 9.1; also the checkout personal step on 9.1) — array return, **every module must return true** | none | ✔ | ✔ | ✔ |
| `actionCustomerAccountAdd` | `classes/form/CustomerPersister.php` | `newCustomer` (`Customer`) | ✔ | ✔ | ✔ |
| `actionCustomerAccountUpdate` | same | `customer` | ✔ | ✔ | ✔ |
| `actionPasswordRenew` | `controllers/front/PasswordController.php` | `customer`, `password` | ✔ | ✔ | ✔ |
| `additionalCustomerFormFields` | `classes/form/CustomerFormatter.php` — return an array of `FormField` | `fields` (ref) | ✔ | ✔ | ✔ |
| `validateCustomerFormFields` | `classes/form/CustomerForm.php` — only your module, only your fields | `fields` | ✔ | ✔ | ✔ |
| `displayCustomerAccountForm` / `displayCustomerAccountFormTop` | `CustomerForm` / registration controller | none | ✔ | ✔ | ✔ |
| `displayCustomerLoginFormAfter` | theme `customer/authentication.tpl` | none | ✔ | ✔ | ✔ |
| `displayCustomerAccount` | theme `customer/my-account.tpl` (links block) | none | ✔ | ✔ | ✔ |
| `displayCustomerAccountTop` | theme `customer/my-account.tpl` | none | — | — | ✔ |
| `displayMyAccountBlock` | theme override of `ps_customeraccountlinks` (footer block) | none | ✔ | ✔ | ✔ |
| `displayOrderDetail` | `OrderDetailController`, `GuestTrackingController` → `$HOOK_DISPLAYORDERDETAIL` | `order` (`Order`) — see trap 9.9 for Hummingbird | ✔ | ✔ | ✔ |
| `additionalCustomerAddressFields`, `actionValidateCustomerAddressForm`, `actionSubmitCustomerAddressForm` | `classes/form/CustomerAddressFormatter.php`, `CustomerAddressForm.php` | `fields` (ref) / `form` / `address` (ref) | ✔ | ✔ | ✔ |
| `displayAdditionalCustomerAddressFields` | theme `customer/_partials/block-address.tpl` | `address` | ✔ | ✔ | ✔ |
| `actionCustomerAddGroups` / `actionCustomerBeforeUpdateGroup` | `classes/Customer.php` | `id_customer`, `groups` | ✔ | ✔ | ✔ |

### 7.8 E-mails and PDF

All from `Mail::send()` `[core] classes/Mail.php`, in this order:

| Hook | Params | Notes | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionEmailSendBefore` | `idLang`, `template`, `subject`, `templateVars`, `to`, `toName`, `from`, `fromName`, `fileAttachment`, `mode_smtp`, `templatePath`, `die`, `idShop`, `bcc`, `replyTo` — all by reference; `replyToName` 9.1 only | array return; a module returning exactly `false` cancels the mail | ✔ | ✔ | ✔ |
| `sendMailAlterTemplateVars` | `template`, `template_vars` (ref) | | ✔ | ✔ | ✔ |
| `actionEmailAddBeforeContent` / `actionEmailAddAfterContent` | `template`, `template_html` (ref), `template_txt` (ref), `id_lang` | | ✔ | ✔ | ✔ |
| `actionGetExtraMailTemplateVars` | `template`, `template_vars`, `extra_template_vars` (ref), `id_lang` | add `{my_var}` placeholders here | ✔ | ✔ | ✔ |
| `actionMailAlterMessageBeforeSend` | `message` (ref) | `Swift_Message` on 1.7.8 / 8.1, `Symfony\Component\Mime\Email` on 9.1 | ✔ | ✔ | ✔ |

PDF: `displayPDFInvoice` and the other `displayPDF<Template>` hooks (6.6); `displayInvoiceLegalFreeText` (`order`);
`actionPDFInvoiceRender` (`order_invoice_list`); `actionInvoiceNumberFormatted` (`OrderInvoice`, `id_lang`, `id_shop`,
`number`) — all three versions. `actionGetPdfRenderer`, `actionGetPdfTemplateObject` — 9.1 only. Details in [[mail]].

### 7.9 Payments

| Hook | Fired from | Params / return | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `paymentOptions` | `classes/checkout/PaymentOptionsFinder.php` | auto params only; return an array of `PrestaShop\PrestaShop\Core\Payment\PaymentOption` (any other type throws) | ✔ | ✔ | ✔ |
| `displayPaymentReturn` | `OrderConfirmationController` — only the module that took the payment → `$HOOK_PAYMENT_RETURN` | `order` | ✔ | ✔ | ✔ |
| `actionPresentPaymentOptions` | `PaymentOptionsFinder::present()` | `paymentOptions` (ref) | — | ✔ | ✔ |
| `displayAdminOrder*`, `actionPaymentConfirmation`, `actionOrderStatus*` | see 7.6 / 7.13 | | | | |

`paymentOptions` is the only hook filtered by the module's country / currency / carrier / group restrictions (1.5).
Legacy `displayPaymentEU` and `advancedPaymentOptions` are still collected by the finder on the three versions but are
not for new code. See [[payment-modules]].

### 7.10 Carriers and shipping

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionCarrierUpdate` | BO carrier save (`AdminCarriersController`, `AdminCarrierWizardController`; on 9.1 also `EditCarrierHandler`) — the carrier gets a **new id** | `id_carrier` (old id), `carrier` (new `Carrier`) | ✔ | ✔ | ✔ |
| `displayCarrierExtraContent`, `actionCarrierProcess`, `actionValidateStepComplete`, `displayBeforeCarrier`, `displayAfterCarrier` | see 7.5 | | ✔ | ✔ | ✔ |
| `actionDeliveryPriceByWeight` / `actionDeliveryPriceByPrice` | `classes/Carrier.php` — return a price to override | `id_carrier`, `total_weight` or `order_total`, `id_zone` | ✔ | ✔ | ✔ |
| `actionGetIDZoneByAddressID` | `Address::getZoneById()` — return a zone id | `id_address` | ✔ | ✔ | ✔ |
| `actionFilterDeliveryOptionList` | see 7.4 | | — | ✔ | ✔ |
| `actionCartGetPackageShippingCost` | `Cart::getPackageShippingCost()` | `cart`, `id_carrier`, `use_tax`, `product_list`, `id_zone`, `shippingCost` (ref), … | — | — | ✔ |

See [[carrier-modules]].

### 7.11 Catalog data changes

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionProductSave` | `Product::add()` and `Product::update()` | `id_product`, `product` | ✔ | ✔ | ✔ |
| `actionProductUpdate` | `Product::update()`, `updatePosition()`, `setWsCategories()`, `updateWs()`, image webservice; legacy BO product page on 1.7.8 / 8.1 | `id_product` always; `product` **missing** from `setWsCategories()`, `updateWs()` and the image webservice | ✔ | ✔ | ✔ |
| `actionProductAdd` | 1.7.8 / 8.1: legacy BO product page (creation and duplication); 9.1 (and the 8.1 new product page): **duplication only** | `id_product_old`, `id_product`, `product` | ✔ | ✔ | duplication only |
| `actionProductDelete` | `Product::delete()` | `id_product`, `product` | ✔ | ✔ | ✔ |
| `actionProductActivation` | legacy BO catalog list toggle | `id_product`, `product`, `activated` | ✔ | ✔ | — |
| `actionProductAttributeUpdate` | `Product::updateAttribute()` | `id_product_attribute` | ✔ | ✔ | ✔ |
| `actionProductAttributeDelete` | `Product::deleteProductAttributes()` | `id_product_attribute` (0), `id_product`, `deleteAllAttributes` (true) | ✔ | ✔ | ✔ |
| `actionAttributeCombinationSave` / `Delete` | `classes/Combination.php` | `id_product_attribute`, `id_attributes` (Save) | ✔ | ✔ | ✔ |
| `actionUpdateDefaultCombinationAfter` | `DefaultCombinationUpdater` | `id_product`, `id_product_attribute`, `id_shop` | — | — | ✔ |
| `actionCategoryAdd` / `Update` / `Delete` | `classes/Category.php` | `category` (+ `deleted_children` on delete) | ✔ | ✔ | ✔ |
| `actionUpdateQuantity` | `StockAvailable`, stock updaters | see 7.6 | ✔ | ✔ | ✔ |
| `actionFeatureSave` / `Delete`, `actionFeatureValueSave` / `Delete`, `actionAttributeGroupSave` / `Delete`, `actionAttributeSave` / `Delete` | respective classes | ids | ✔ | ✔ | ✔ |
| `actionWatermark` | product image upload paths | `id_image`, `id_product` | ✔ | ✔ | ✔ |
| `actionOnImageResizeAfter` / `actionOnImageCutAfter` | `classes/ImageManager.php` | `dst_file`, `file_type` | ✔ | ✔ | ✔ |

Portable "product was created / changed" detection: `actionObjectProductAddAfter` + `actionObjectProductUpdateAfter`
(or `actionProductSave`, which covers both). Do not rely on `actionProductAdd` for creation.

### 7.12 Back office: layout, header, menus

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionAdminControllerSetMedia` | `AdminController::setMedia()`; on 9.1 also the Twig `HeadTag` component for Symfony pages | none | ✔ | ✔ | ✔ |
| `displayBackOfficeHeader` | `AdminController::initHeader()`; 9.1 Twig `head_tag.html.twig` | none | ✔ | ✔ | ✔ |
| `displayBackOfficeTop` | `AdminController::initHeader()`; 9.1 Twig layouts (`Admin/Layout/default_layout.html.twig`, `legacy_layout.html.twig`) | none | ✔ | ✔ | ✔ |
| `displayBackOfficeFooter` | admin `footer.tpl`; 9.1 Twig layout footer | none | ✔ | ✔ | ✔ |
| `displayAdminAfterHeader`, `displayAdminEndContent` | admin layout templates (Smarty; Twig layouts on 9.1) | none | ✔ | ✔ | ✔ |
| `displayAdminNavBarBeforeEnd` | admin nav bar (end of the left menu) | none | ✔ | ✔ | ✔ |
| `displayDashboardToolbarTopMenu`, `displayDashboardTop` | page header toolbar | none | ✔ | ✔ | ✔ |
| `displayDashboardToolbarIcons` | legacy product catalog page only | none | ✔ | ✔ | — |
| `displayBackOfficeEmployeeMenu` | employee dropdown — add links to the collection, output ignored | `links` (`ActionsBarButtonsCollection`) | — | ✔ | ✔ |
| `actionAdminMenuTabsModifier` | `AdminController::initHeader()` | `tabs` (ref) | — | ✔ | ✔ |
| `actionAdminBreadcrumbModifier` | `AdminController::initBreadcrumbs()`; 9.1 Twig `Toolbar` component | `tabs`, `breadcrumb` (ref) | — | ✔ | ✔ |
| `actionGetAdminToolbarButtons` | `AdminController` toolbar (legacy pages) | `controller`, `toolbar_extra_buttons_collection` (ref) | — | ✔ | ✔ |
| `displayAdminLogin` | login page (Smarty on 1.7.8 / 8.1, Twig on 9.1) | none | ✔ | ✔ | ✔ |
| `actionAdminLoginControllerSetMedia` | login page head (legacy `AdminLoginController` on 1.7.8 / 8.1, Twig `LoginHeadTag` component on 9.1) | `controller` | ✔ | ✔ | ✔ |
| `actionAdminLoginControllerBefore`, `…LoginBefore`, `…LoginAfter`, `…ForgotBefore/After`, `…ResetBefore/After` | legacy `AdminLoginController` | `controller` (+ `email`, `password` / `employee`, `redirect`) | ✔ | ✔ | — |
| `actionBackOfficeLoginForm`, `actionEmployeeRequestPasswordResetForm` / `Save`, `actionEmployeeResetPasswordForm` | 9.1 Symfony login forms (6.5) | `form_builder` / `errors`, `form_data` | — | — | ✔ |
| `dashboardZoneOne`, `dashboardZoneTwo`, `dashboardData` | `AdminDashboardController` | `date_from`, `date_to`; `dashboardData` (AJAX refresh, array return) also gets `compare_from`, `compare_to`, `extra` | ✔ | ✔ | ✔ |
| `dashboardZoneThree` | same | same | — | ✔ | ✔ |
| `displayAdminForm` / `displayAdminOptions` / `displayAdminView` | legacy helper templates (`helpers/form`, `options`, `view`) | `fieldset` for the form hook | ✔ | ✔ | ✔ |
| `displayAdminListBefore` / `displayAdminListAfter` | legacy helper list templates | none | ✔ | ✔ | ✔ |

In `actionAdminControllerSetMedia` add assets with `$this->context->controller->addJS()` / `addCSS()` and filter by
page: `Tools::getValue('controller')` works for legacy pages on the three versions. For Symfony pages test the route:
on 9.1 this hook is dispatched through the Symfony dispatcher and carries `$params['route']`; on 1.7.8 / 8.1 it comes
from the legacy `AdminController::setMedia()` without it, so read the current request instead — see [[back-office]].

### 7.13 Back office: order page (Symfony on the three versions)

| Hook | Template (`src/PrestaShopBundle/Resources/views/Admin/Sell/Order/Order/`) | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `displayAdminOrderTop` | `view.html.twig` | `id_order` | ✔ | ✔ | ✔ |
| `displayAdminOrderSide` / `displayAdminOrderSideBottom` | `view.html.twig` (left column) | `id_order` | ✔ | ✔ | ✔ |
| `displayAdminOrderMain` / `displayAdminOrderMainBottom` | `view.html.twig` (main column) | `id_order` | ✔ | ✔ | ✔ |
| `displayAdminOrder` | `view.html.twig` (bottom) | `id_order` | ✔ | ✔ | ✔ |
| `displayAdminOrderTabLink` / `displayAdminOrderTabContent` | `Blocks/View/details.html.twig` | `id_order` | ✔ | ✔ | ✔ |
| `actionGetAdminOrderButtons` | `OrderController::viewAction()` | `controller`, `id_order`, `actions_bar_buttons_collection` | ✔ | ✔ | ✔ |
| `displayOrderPreview` | `preview.html.twig` (order list row preview) | `order_id` (note the different key) | ✔ | ✔ | ✔ |
| `displayAdminOrderCreateExtraButtons` | `Blocks/Create/summary.html.twig` | none | ✔ | ✔ | ✔ |
| `actionOrderGridDefinitionModifier` & co. | order list grid (6.4) | | ✔ | ✔ | ✔ |

Only the integer `id_order` is passed — load the `Order` yourself. These hooks come through the Symfony dispatcher, so
`$params['request']` and `$params['route']` are available.

### 7.14 Back office: product page

| Hook | Where | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `displayAdminProductsExtra` | "Modules" tab of the product page (one tab entry per module) | `id_product` | ✔ | ✔ | ✔ |
| `displayAdminProductsMainStepLeftColumnMiddle` / `…LeftColumnBottom` / `…RightColumnBottom` | legacy page, Basic settings | `id_product` | ✔ | ✔ legacy page only | — |
| `displayAdminProductsQuantitiesStepBottom`, `…PriceStepBottom`, `…SeoStepBottom`, `…ShippingStepBottom`, `…OptionsStepTop`, `…OptionsStepBottom` | legacy page tabs | `id_product` | ✔ | ✔ legacy page only | — |
| `displayAdminProductsCombinationBottom` | legacy page, combination form | `id_product`, `id_product_attribute` | ✔ | ✔ legacy page only | — |
| `actionAdminProductsListingFieldsModifier` / `…ListingResultsModifier` | legacy catalog list (`AdminProductDataProvider`) | SQL parts / `products`, `total` | ✔ | ✔ legacy list only | — |
| `actionProductFormBuilderModifier`, `actionProductFormDataProviderData`, `actionAfterUpdateProductFormHandler`, `actionAfterCreateProductFormHandler` | new product page (form name `product`, 6.5) | see 6.5 | experimental page only | ✔ new page only | ✔ |
| `actionProductGridDefinitionModifier` & co. | new product list grid | 6.4 | — | ✔ new page only | ✔ |

Which page is active: 1.7.8 = legacy page (the new one is an experimental feature flag); 8.1 = both exist behind the
feature flag `product_page_v2` — per the 8.1.0 release note the new page is "automatically available" on new installs
and must be enabled in Advanced Parameters > New & Experimental Features on upgraded shops `[docs]`; 9.1 = new page
only. A module that adds product fields must therefore implement **both** integrations to cover 8.1, and at least the
legacy one for 1.7.8 and the form one for 9.1. `displayAdminProductsExtra` is the only product-page display hook that
works everywhere.

### 7.15 Back office: customer page, grids, legacy lists

| Hook | Where | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `displayAdminCustomers` | `Admin/Sell/Customer/view.html.twig` | `id_customer` | ✔ | ✔ | ✔ |
| `actionCustomerGridDefinitionModifier`, `…QueryBuilderModifier`, `…DataModifier` | customer list | 6.4 | ✔ | ✔ | ✔ |
| `actionCustomerFormBuilderModifier`, `actionAfterCreateCustomerFormHandler`, `actionAfterUpdateCustomerFormHandler` | customer form | 6.5 | ✔ | ✔ | ✔ |
| `displayAdminGridTableBefore` / `After` | every Symfony grid | `grid`, `legacy_controller`, `controller` | ✔ | ✔ | ✔ |
| `action<Name>ListingFieldsModifier` etc. | legacy lists (6.2) | | ✔ | ✔ | ✔ |
| `displayBackOfficeCategory`, `displayFeatureForm`, `displayFeatureValueForm`, `displayAttributeForm`, `displayAttributeGroupForm`, `displayFeaturePostProcess` | category / feature / attribute forms | ids | ✔ | ✔ | — |
| `displayAdminThemesListAfter` | Design > Theme & Logo | `current_theme_name` | — | ✔ | ✔ |
| `displayAdminStoreInformation` | Advanced Parameters > Information | none | — | — | ✔ |
| `actionGetAlternativeSearchPanels` | BO search results | `previous_search_panels`, `bo_query` | — | ✔ | ✔ |

### 7.16 Presenter and filter hooks

| Hook | Params | Type of the presented value | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionPresentProduct` | `presentedProduct` (ref) | `ProductLazyArray` | ✔ | ✔ | ✔ |
| `actionPresentProductListing` | `presentedProduct` (ref) | `ProductListingLazyArray` (9.1: also fired for cart products) | ✔ | ✔ | ✔ |
| `actionProductFlagsModifier` | `flags` (ref), `product` (array) | array | ✔ | ✔ | ✔ |
| `actionPresentCart` | `presentedCart` (ref) | **plain array on 1.7.8 / 8.1, `CartLazyArray` on 9.1** | ✔ | ✔ | ✔ |
| `actionPresentOrder` | `presentedOrder` (ref) | `OrderLazyArray` | ✔ | ✔ | ✔ |
| `actionPresentOrderReturn` | `presentedOrderReturn` (ref) | lazy array | ✔ | ✔ | ✔ |
| `actionPresentModule` | `presentedModule` (ref) | array (BO module list) | ✔ | ✔ | ✔ |
| `actionPresentPaymentOptions` | `paymentOptions` (ref) | array | — | ✔ | ✔ |
| `actionPresentCartProduct`, `actionPresentCategory`, `actionPresentManufacturer`, `actionPresentSupplier`, `actionPresentStore` | `presented<Thing>` (ref) | lazy arrays | — | — | ✔ |
| `actionPresentObject` | `presentedObject` (ref), `table` | array | — | — | ✔ |
| `filterProductContent`, `filterCategoryContent`, `filterCmsContent`, `filterCmsCategoryContent`, `filterManufacturerContent`, `filterSupplierContent` | `object` — chained (1.8) | presented value | ✔ | ✔ | ✔ |
| `filterHtmlContent` | `type` (table name), `htmlFields`, `object` — chained | array | ✔ | ✔ | ✔ |
| `filterProductSearch` | `searchVariables` (ref) — not chained | array | ✔ | ✔ | ✔ |

### 7.17 CMS, contact, misc front

| Hook | Where | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|
| `displayCMSDisputeInformation`, `displayCMSPrintButton` | theme `cms/page.tpl` | ✔ | ✔ | ✔ |
| `displayContactContent`, `displayContactLeftColumn`, `displayContactRightColumn` | theme `contact.tpl` | — | ✔ | ✔ |
| `displayNewsletterRegistration`, `displayGDPRConsent` | theme overrides of `ps_emailsubscription`, `contactform` | ✔ | ✔ | ✔ |
| `actionDownloadAttachment` (`attachment` by ref) | `controllers/front/AttachmentController.php` | ✔ | ✔ | ✔ |
| `actionModifyFrontendSitemap` (`urls` by ref) | `controllers/front/SitemapController.php` | — | ✔ | ✔ |
| `actionLanguageLinkParameters` (`linkParams` by ref, `linkIdLang`) | `Link::getLanguageLink()` | — | ✔ | ✔ |
| `overrideImageLink`, `adaptImageLink` | `classes/Link.php` | — | — | ✔ |

### 7.18 GDPR (provided by the `psgdpr` module 1.4.3, bundled with the three versions `[native]`)

| Hook | How `psgdpr` uses it | What the module must do |
|---|---|---|
| `registerGDPRConsent` | never executed; `psgdpr` lists modules **registered** on it to offer consent-text configuration | register it; the method may be empty (required on 8.1 / 9.1, see 2.1) |
| `displayGDPRConsent` | rendered by `psgdpr`; your form template calls `{hook h='displayGDPRConsent' id_module=$id_module}` | pass your module id; nothing is rendered when `psgdpr` is not installed |
| `actionExportGDPRData` | `Hook::exec('actionExportGDPRData', (array) $customer, $idModule)` | params **are** the customer fields (`$params['id']`, `$params['email']`); return `json_encode($rows)` |
| `actionDeleteGDPRCustomer` | same call shape | delete the data; return `json_encode(true)` |

### 7.19 Cache, routes, system, webservice, scheduled work

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionClearCache` / `actionClearCompileCache` | `Tools::clearCache()` / `clearCompile()` (Smarty) | none | ✔ | ✔ | ✔ |
| `actionClearSf2Cache` | `Tools::clearSf2Cache()`, `SymfonyCacheClearer` | none | ✔ | ✔ | ✔ |
| `actionHtaccessCreate` | `Tools::generateHtaccess()` | none (`path` on 9.1) | ✔ | ✔ | ✔ |
| `moduleRoutes` | `Dispatcher::loadRoutes()` — array return, `$check_exceptions = false` | `id_shop` | ✔ | ✔ | ✔ |
| `actionAfterLoadRoutes` | `Dispatcher::loadRoutes()` | `dispatcher`, `id_shop` | — | ✔ | ✔ |
| `actionDispatcherBefore` / `actionDispatcher` / `actionDispatcherAfter` | 4.5 | `controller_type`, `controller_class`, `is_module` | ✔ | ✔ | ✔ |
| `addWebserviceResources` | `WebserviceRequest::getResources()` — array return | `resources` | ✔ | ✔ | ✔ |
| `actionShopDataDuplication` | `Shop::copyShopData()` — per module | `old_id_shop`, `new_id_shop` | ✔ | ✔ | ✔ |
| `actionUpdateLangAfter` | `Language` update | `lang` | ✔ | ✔ | ✔ |
| `actionLoggerLogMessage` | `AbstractLogger::log()` | `message`, `level`, `isLogged` | — | ✔ | ✔ |
| `actionConfigurationUpdateValueBefore` | `Configuration::updateValue()` | `key`, `values`, `html`, `idShopGroup`, `idShop` | — | — | ✔ |
| `actionModifyHtmlPurifierConfig` | `Tools::purifyHTML()` | `config` (ref) | — | — | ✔ |

There is no core "cron" hook on any of the three versions. Scheduled work is a front controller or CLI command called
by the system scheduler — see [[cron-cli-integrations]].

### 7.20 Module lifecycle

| Hook | Fired from | Params | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `actionModuleInstallBefore` / `actionModuleInstallAfter` | `Module::install()` | `object` (module) | ✔ | ✔ | ✔ |
| `actionModuleUninstallBefore` / `actionModuleUninstallAfter` | `Module::uninstall()` | `object` | ✔ | ✔ | ✔ |
| `actionModuleRegisterHookBefore` / `After`, `actionModuleUnRegisterHookBefore` / `After` | `Hook::registerHook()` / `unregisterHook()` | `object`, `hook_name` | ✔ | ✔ | ✔ |
| `actionBeforeInstallModule`, `actionBeforePostInstallModule`, `actionBeforeUninstallModule`, `actionBeforeUpgradeModule`, `actionBeforeEnableModule`, `actionBeforeDisableModule`, `actionBeforeResetModule` | `src/Core/Module/ModuleManager.php` (BO module manager and `prestashop:module` command) | `moduleName` (+ `source` for install / upgrade) | — | ✔ | ✔ |
| `actionModuleEnable` / `actionModuleDisable` | `Module::enable()` / `disable()` | `module` | — | — | ✔ |
| `actionModuleUpgradeAfter` | `Module::upgradeModuleVersion()` | `module_name`, `old_version`, `new_version` | — | — | ✔ |
| `actionListModules` | `ModuleRepository` — array return, add modules to the BO list | none | — | ✔ | ✔ |

These hooks reach **other** modules. A module cannot observe its own install through `actionModuleInstallAfter` (its
registration is not in the per-request exec list yet, 1.5).

---

## 8. Hooks present on only some of the three versions

| Hook | 1.7.8 | 8.1 | 9.1 | Portable alternative |
|---|---|---|---|---|
| `actionValidateOrderBefore` | — | — | ✔ | none; validate in the payment module before `validateOrder()` |
| `actionValidateOrderAfter` | — | ✔ | ✔ | `actionValidateOrder` (per order) or `actionOrderHistoryAddAfter` |
| `oldOrderStatus` param of `actionOrderStatus*` | — | ✔ | ✔ | read `Order::current_state` in `actionOrderStatusUpdate` |
| `actionProductAdd` on product creation | ✔ | legacy page only | — | `actionObjectProductAddAfter` |
| `actionProductActivation` | ✔ | ✔ | — | compare `active` in `actionObjectProductUpdateBefore/After` |
| `displayAdminProductsMainStep*`, `…QuantitiesStepBottom`, `…PriceStepBottom`, `…SeoStepBottom`, `…ShippingStepBottom`, `…OptionsStep*`, `…CombinationBottom` | ✔ | legacy page only | — | `displayAdminProductsExtra` (all) or `actionProductFormBuilderModifier` (8.1 new page, 9.1) |
| `actionAdminProductsListingFieldsModifier` / `ResultsModifier` | ✔ | legacy list only | — | `actionProductGridDefinitionModifier` + `…QueryBuilderModifier` (8.1 new list, 9.1) |
| `action<FormName>FormDataProviderData` / `DefaultData` | — | ✔ | ✔ | set data inside `FormBuilderModifier` |
| `actionAdminLoginController*` (except `SetMedia`) | ✔ | ✔ | — | none in core hooks: `actionBackOfficeLoginForm` only builds the form; for login events on 9.1 use Symfony security events ([[symfony-modern]]) |
| `actionBackOfficeLoginForm`, `actionEmployee*PasswordReset*` | — | — | ✔ | `displayAdminLogin` to add markup to the login page on the three versions |
| `actionAjaxDieBefore`, `actionBeforeAjaxDie<Class><Method>` | ✔ | ✔ | — | `actionAjaxDie<Class><Method>Before` |
| `action<Class>InitBefore/After`, `action<Class>SetMedia`, `action<Class>SetVariables`, `display<Class>Header` (front) | — | — | ✔ | generic `actionFrontController*` / `displayHeader` + `php_self` test |
| `actionFrontControllerSetVariablesBefore`, `…DetectContextCountryAfter`, `…InitContextCurrencyAfter` | — | — | ✔ | `actionFrontControllerInitAfter` |
| `actionAdminMenuTabsModifier`, `actionAdminBreadcrumbModifier`, `actionGetAdminToolbarButtons`, `displayBackOfficeEmployeeMenu` | — | ✔ | ✔ | — |
| `displayDashboardToolbarIcons` | ✔ | ✔ | — | `displayDashboardToolbarTopMenu` |
| `dashboardZoneThree` | — | ✔ | ✔ | `dashboardZoneTwo` |
| `displayBackOfficeCategory`, `displayFeatureForm`, `displayFeatureValueForm`, `displayAttributeForm`, `displayAttributeGroupForm` | ✔ | ✔ | — | 9.1: `actionCategoryFormBuilderModifier`, `actionFeatureFormBuilderModifier`, … |
| `displayCheckoutBeforeConfirmation`, `displayAddressSelectorBottom` | — | ✔ | ✔ | `displayPaymentTop` / none |
| `displayContactContent`, `displayContactLeftColumn`, `displayContactRightColumn` | — | ✔ | ✔ | — |
| `displayCartExtraProductInfo`, `displayCustomerAccountTop` | — | — | ✔ | `displayCartExtraProductActions`, `displayCustomerAccount` |
| `displayModalContent` | — | — | Hummingbird | `displayBeforeBodyClosingTag` |
| `displaySearch` | ✔ | ✔ | Classic only | `displayNotFound` |
| `displayCrossSellingShoppingCart` on a non-empty cart | — | ✔ | ✔ | `displayShoppingCartFooter` |
| `actionFilterDeliveryOptionList` | — | ✔ | ✔ | — |
| `actionPresentPaymentOptions` | — | ✔ | ✔ | — |
| `actionPresentCartProduct`, `actionPresentCategory`, `actionPresentManufacturer`, `actionPresentSupplier`, `actionPresentStore`, `actionPresentObject` | — | — | ✔ | `filter*Content` hooks where they exist |
| `actionProductPriceCalculation` | — | ✔ | ✔ | specific prices; see [[orders-cart-pricing]] |
| `actionGenerateDocumentReference` | — | ✔ | ✔ | — |
| `actionOrderHasBeenShipped` / `Delivered`, `actionCartGetPackageShippingCost`, `actionApplyCartRule`, `actionValidateCartRule`, `actionGetCartRuleContextualValue`, `actionCheckAttributeQuantity`, `actionOverrideProductQuantity`, `actionOverrideQuantityAvailableByProduct`, `actionDuplicateCartData`, `actionUpdateCartAddress`, `actionCheckoutStepRenderTemplate`, `actionPaymentModuleProductVarTplAfter` | — | — | ✔ | — |
| `actionObjectDuplicateAfter`, `actionObject<Class>DuplicateAfter` | — | — | ✔ | — |
| `actionObjectAttribute*` vs `actionObjectProductAttribute*` | `Attribute` | `ProductAttribute` | `ProductAttribute` | register both, per version |
| `actionAfterLoadRoutes`, `actionLanguageLinkParameters`, `actionModifyFrontendSitemap`, `actionLoggerLogMessage`, `actionListModules`, `actionGetAlternativeSearchPanels`, `displayAdminThemesListAfter` | — | ✔ | ✔ | — |
| `actionBefore{Install,PostInstall,Uninstall,Upgrade,Enable,Disable,Reset}Module` | — | ✔ | ✔ | `actionModuleInstallBefore/After`, `actionModuleUninstallBefore/After` |
| `actionModuleEnable`, `actionModuleDisable`, `actionModuleUpgradeAfter`, `actionConfigurationUpdateValueBefore`, `actionModifyHtmlPurifierConfig`, `actionGetPdfRenderer`, `actionGetPdfTemplateObject`, `overrideImageLink`, `adaptImageLink`, `additionalHtmlAttributesFormFields`, `displayAdminStoreInformation` | — | — | ✔ | — |
| `actionBeforeEnableMobileModule` / `…DisableMobileModule`, `displayModuleConfigureExtraButtons` | — | ✔ | — | — |
| `displayCarrierList` (deprecated since 1.7.0) | ✔ | — | — | `displayCarrierExtraContent` |
| Twig `hookcount()` | ✔ | — | — | `renderhooksarray(...)|length` |
| `Hook::getHookAliasList()`, `Hook::getRetroHookName()` | ✔ | — | — | canonical names |
| `Core\Hook\HookDispatcherAwareTrait` | ✔ | ✔ | — | inject `prestashop.core.hook.dispatcher` |
| Service tag `core.hook_module_exec_filter` | — | — | ✔ | — |

---

## 9. Traps

1. **Registering a hook does not take effect in the same request.** The exec list is cached per request and
   `registerHook()` does not clear it (1.5); the Symfony listeners are built once per request (4.2). Never register a
   hook and expect it to fire a few lines later (install, upgrade script, configuration save).
2. **Registered on 8.1 / 9.1 without a method → install fails in dev mode** (`PrestaShopModuleException`), only a log
   line in production. Version-specific hooks need a method on every version where they are registered, and the safest
   layout is: all methods always present, registration list computed per version (10.6).
3. **Exceptions inside hooks are swallowed in production on 8.1 / 9.1** and rethrown in dev mode (1.7). Code that
   "works in dev" can silently skip half an action hook in production, and code that throws to stop a save stops
   nothing on 8.1. Wrap risky hook bodies in `try/catch` and log with `PrestaShopLogger::addLog()`.
4. **`actionCartSave` and the context cart.** It fires from every `Cart::add()` / `Cart::update()`, several times per
   request, including inside `FrontController::init()` *before* `$this->context->cart` is assigned (always on 1.7.8 /
   8.1; on the address auto-allocation path on 9.1) and before the cart id is written to the cookie on first add. Use
   `$params['cart']` (check `Validate::isLoadedObject`), never `$this->context->cart`, and make the handler idempotent.
   It also fires in the back office (order creation) and from the webservice, where there is no customer session.
5. **Hooks that run many times per request.** Per product: `displayProductPriceBlock` (several `type`s each),
   `displayProductListReviews`, `actionGetProductProperties*`, `actionPresentProduct*`, `actionProductFlagsModifier`,
   `actionProductPriceCalculation`. Per save: every `actionObject*`, `actionCartSave`, `actionProductSave` /
   `actionProductUpdate` (never assume exactly one update per click on "Save"), `actionUpdateQuantity`. Per order: `actionValidateOrder` (once per
   order of a split cart), `actionOrderStatusUpdate` / `PostUpdate` (twice on back-order). Per mail: all mail hooks.
   Keep these handlers O(1): static caches, no queries in loops, early `return` on the wrong `type` / class.
6. **Heavy work in `displayHeader` / `actionFrontControllerSetMedia`.** They run on every front page, and
   `displayHeader` also on AJAX refreshes (7.1). No remote calls, no uncached queries; filter by `php_self` first.
7. **CLI and webservice contexts.** `Hook::exec` copies whatever the context holds: `$params['cookie']`,
   `$params['cart']`, `$this->context->controller`, `->customer`, `->employee`, `->link` can be `null` in Symfony
   console commands, cron scripts and webservice requests. `actionObject*`, `actionProductSave`, `actionUpdateQuantity`,
   `actionOrderStatus*`, `actionEmailSendBefore` all fire there. Guard every context access; do not call
   `$this->context->controller->addJS()` or `Tools::redirect()` from an action hook. Group restrictions also apply
   (1.5).
8. **Object hooks during install and bulk operations.** The shop installer disables all hooks
   (`PS_INSTALLATION_IN_PROGRESS`), but module installs, imports and the webservice fire
   `actionObject*` for every row. An `actionObjectProductUpdateAfter` handler that calls `$product->save()` recurses;
   guard with a static flag.
9. **`displayOrderDetail` on Hummingbird.** The controller executes the hook with `order` and assigns the result to
   `$HOOK_DISPLAYORDERDETAIL`; Classic prints that variable. Hummingbird (2.0.0 as bundled with 9.1.4) ignores the
   variable and calls `{hook h='displayOrderDetail'}` **without parameters** — the hook runs twice and the displayed call
   has no `$params['order']`. Fallback: `$order = isset($params['order']) ? $params['order'] : new Order((int) Tools::getValue('id_order'));`
   then validate ownership.
10. **Array vs lazy array vs object params.** `presentedCart` is an array on 1.7.8 / 8.1 and a `CartLazyArray` on 9.1;
    product params in theme hooks are lazy arrays (`ArrayAccess`) or plain arrays depending on the template;
    `displayProductExtraContent` passes a `Product` object; `displayCarrierExtraContent` passes an array
    or a `Carrier`. Never type-hint or `is_array()`-test these; read with `$x['key']`, and only **add new keys**
    (`$params['presentedCart']['my_key'] = …`). Overwriting a key that a lazy array computes with a method throws
    `RuntimeException` unless you call `offsetSet($key, $value, true)`.
11. **Same hook, different keys per call site.** `actionProductUpdate` has `product` only from some callers;
    `actionUpdateQuantity` has `delta_quantity` / `id_shop` only from some callers and versions;
    `action<Name>ListingFieldsModifier` has two shapes. Always `isset()` before use and fall back to ids.
12. **Chained `filter*` hooks must return `$params`** (1.8) — returning nothing breaks the next module with a
    `TypeError`.
13. **Return values that block core flows.** `actionSubmitAccountBefore`: any module returning a falsy value (including
    no `return`) blocks customer registration. `actionEmailSendBefore`: returning exactly `false` cancels the e-mail.
    `displayProductExtraContent` / `paymentOptions`: returning the wrong type throws.
14. **Echo inside a hook.** Legacy `Hook::exec` lets `echo` leak into the page at a random place; hooks dispatched
    through Symfony / Twig discard echoed output (4.2). Always `return` the HTML.
15. **`mail_alter` type change.** `actionMailAlterMessageBeforeSend` gives a `Swift_Message` on 1.7.8 / 8.1 and a
    Symfony `Email` on 9.1 — branch on `instanceof`.
16. **Theme does not call the hook.** Display hooks marked "theme" in section 7 exist only if the active theme's
    template contains the `{hook}` tag. Differences inside the bundled themes: `displaySearch` (Classic only),
    `displayModalContent` (Hummingbird only), `displayProductAdditionalInfo` (not in Hummingbird's quick view),
    `displayCrossSellingShoppingCart` (empty-cart page on 1.7.8, cart page later), `displayLeftColumnProduct` params.
    For anything critical (payment return, consent, tracking) prefer hooks executed by controllers (`displayHeader`,
    `displayOrderConfirmation`, `displayPaymentReturn`, `displayBeforeCarrier`, `displayHome`) or JS inserted from
    `actionFrontControllerSetMedia`, and document the `{hook}` / `{widget}` tag for custom themes.
17. **Theme reset unhooks modules on 1.7.8 / 8.1** for hooks listed in `theme.yml` (2.4).
18. **Employee without module permission** (1.5): action hooks skipped on 1.7.8 / 8.1 in the back office.
19. **Device restriction** (1.5): a module disabled for mobile on 1.7.8 / 8.1 loses every hook on mobile requests.
20. **Registering aliases or misspelled names** creates dead `ps_hook` rows (2.1, 3) and, for aliases, a deprecation
    notice per execution on 8.1 / 9.1.
21. **Misleading names.** `actionProductOutOfStock` is a theme display hook; `actionOrderHasBeenShipped` (9.1) is a
    query hook, not an event; `displayHeader` is not treated as a display hook by `Hook::isDisplayHookName`, so widget
    modules get no `renderWidget()` fallback for it and the 9.1 employee-permission rule treats it as an action hook.
22. **New hooks in a new module version.** `install()` does not run on upgrade. Without an upgrade script the new
    hook is never registered on existing shops — the most common "works on a fresh install only" bug.
23. **`$id_module` needs registration.** `Hook::exec('displayX', $params, $idModule)` and `{hook h='displayX' mod='m'}`
    only call the module if it is registered on `displayX`. `{widget name='m'}` does not need registration.

---

## 10. Tips and tricks

### 10.1 Find out which hooks fire on a page

- Back office, dev mode: the Symfony profiler has a "Hooks" panel (data collector `prestashop.hooks_registry`, all
  three versions) listing each hook, the caller file/line, the modules called and their output. On 8.1 / 9.1 it also
  lists hooks dispatched from Symfony code that nobody is registered on.
- Legacy profiling: set `_PS_DEBUG_PROFILING_` to `true` in `config/defines.inc.php`; `config/config.inc.php` then loads
  a profiling `Hook` class from `tools/profiling/` in place of the normal one (per-hook timing in the profiler output).
- `Hook::$executed_hooks` (`[id_hook => name]`) lists hooks executed so far **that had at least one module**; dump it at
  the end of the page.
- To see every `Hook::exec` including hooks nobody listens to, use a dev-only override (remove before shipping):

```php
// override/classes/Hook.php  — development shop only
class Hook extends HookCore
{
    public static function exec($hook_name, $hook_args = [], $id_module = null, $array_return = false,
        $check_exceptions = true, $use_push = false, $id_shop = null, $chain = false)
    {
        error_log('[hook] ' . $hook_name . ' keys=' . implode(',', array_keys((array) $hook_args)));

        return parent::exec($hook_name, $hook_args, $id_module, $array_return, $check_exceptions,
            $use_push, $id_shop, $chain);
    }
}
```

  Symfony-dispatched hooks with no registered module never reach `Hook::exec` (4.2) — grep the core for those.
- Static search patterns that cover every call style: `Hook::exec(`, `dispatchWithParameters(`, `dispatchHook(`,
  `dispatchRenderingWithParameters(`, `renderhook(` / `renderhooksarray(` in `.twig`, `{hook h=` in `.tpl`,
  `hookName =` (`HookFinder` subclasses: `paymentOptions`, `displayProductExtraContent`).

### 10.2 Offer a custom hook to other modules

```php
// install(): give the hook a readable title (optional — registerHook() by a consumer would create it anyway)
if (!Hook::getIdByName('actionMymoduleThingSaved', false)) {
    $hook = new Hook();
    $hook->name = 'actionMymoduleThingSaved';
    $hook->title = 'Mymodule: thing saved';
    $hook->description = 'Called after a thing is saved. Params: thing (array), id_thing (int).';
    $hook->add();
}

// PHP, any context
Hook::exec('actionMymoduleThingSaved', ['id_thing' => (int) $id, 'thing' => $row]);
// collect values from listeners
$extra = Hook::exec('actionMymoduleCollect', ['id_thing' => (int) $id], null, true); // [] when nobody listens
```

```smarty
{hook h='displayMymoduleThingFooter' id_thing=$thing.id}
```

```twig
{{ renderhook('displayMymoduleAdminThing', {'id_thing': thingId}) }}
```

Name custom hooks `action<Module><Event>` / `display<Module><Place>` (letters, digits, `_`, `-` only). Pass ids and
plain arrays, document the keys, and treat `null` / `''` / `[]` as "no listener". A hook row with zero modules costs one
cached lookup.

### 10.3 Call one specific module

- Hook route (module must be registered on the hook):
  `Hook::exec('displayFoo', $params, (int) Module::getModuleIdByName('othermodule'))` or
  `{hook h='displayFoo' mod='othermodule'}`.
- Widget route (no registration): `{widget name='othermodule' hook='displayFoo'}`.
- Direct call bypasses exceptions, permissions and the enabled check — do them yourself:
  `$m = Module::getInstanceByName('othermodule'); if ($m && Module::isEnabled('othermodule') && is_callable([$m, 'hookDisplayFoo'])) { $html = $m->hookDisplayFoo($params); }`.

### 10.4 One implementation for several hooks

```php
public function hookDisplayFooterProduct($params)        { return $this->renderBlock('displayFooterProduct', $params); }
public function hookDisplayProductAdditionalInfo($params) { return $this->renderBlock('displayProductAdditionalInfo', $params); }
```

or implement `WidgetInterface` and let `renderWidget($hookName, $configuration)` serve every display hook the merchant
transplants the module to (section 5). A `__call()` catch-all also satisfies the 8.1 / 9.1 registration check, but it
makes the module "hookable" on everything in Design > Positions; prefer explicit methods.

### 10.5 Read parameters defensively

```php
public function hookActionProductUpdate($params)
{
    $idProduct = isset($params['id_product']) ? (int) $params['id_product'] : 0;
    if ($idProduct <= 0) {
        return;
    }
    $product = (isset($params['product']) && $params['product'] instanceof Product)
        ? $params['product']
        : new Product($idProduct);
    // ...
}
```

Product id from theme hooks, whatever the container type:
`$id = isset($params['product']['id_product']) ? (int) $params['product']['id_product'] : (int) Tools::getValue('id_product');`
(array syntax works for arrays and lazy arrays; use `->id` only where the catalogue says `Product` object).

### 10.6 Version-conditional registration (one list for install and upgrades)

```php
/** @return string[] hooks valid for the running PrestaShop version */
public function getHookList()
{
    $hooks = [
        'actionFrontControllerSetMedia',
        'displayAdminProductsExtra',          // all versions
        'actionProductFormBuilderModifier',   // dispatched on 8.1 new page / 9.1; harmless on 1.7.8
        'actionAfterUpdateProductFormHandler',
        'actionValidateOrder',
    ];
    if (version_compare(_PS_VERSION_, '9.0.0', '<')) {
        $hooks[] = 'displayAdminProductsMainStepLeftColumnMiddle'; // legacy product page (1.7.8, 8.1)
    }
    if (version_compare(_PS_VERSION_, '8.0.0', '<')) {
        $hooks[] = 'actionObjectAttributeAddAfter';                // class Attribute (1.7.8)
    } else {
        $hooks[] = 'actionObjectProductAttributeAddAfter';         // class ProductAttribute
        $hooks[] = 'actionValidateOrderAfter';
    }

    return $hooks;
}

public function install()
{
    return parent::install() && $this->registerHook($this->getHookList());
}
```

Implement every `hookXxx` method unconditionally (unused ones are never called). Registering a hook on a version where
core never fires it is functionally harmless but leaves a `ps_hook` row and a line in Design > Positions; the version
branch keeps the shop clean.

### 10.7 Register new hooks in an upgrade script

```php
// upgrade/upgrade-1.2.0.php
if (!defined('_PS_VERSION_')) {
    exit;
}

function upgrade_module_1_2_0($module)
{
    $ok = true;
    foreach ($module->getHookList() as $hook) {
        if (!$module->isRegisteredInHook($hook)) {
            $ok = $module->registerHook($hook) && $ok;
        }
    }
    $module->unregisterHook('displayOldPlace'); // returns false when the hook row is unknown — keep it out of $ok

    return $ok;
}
```

`registerHook()` is idempotent, `isRegisteredInHook()` exists on the three versions, and the same `getHookList()` keeps
install and upgrade in sync. Also expose a "Repair hooks" button in the configuration page that runs the same loop — it
fixes shops after a theme reset (2.4) or a manual unhook.

### 10.8 Smaller tricks

- Check that somebody listens before computing expensive params:
  `if (Hook::getHookModuleExecList('actionMymoduleHeavy')) { … }` (returns `false` when no module qualifies).
- Skip a hook's exceptions/permissions for internal calls with `$check_exceptions = false` (5th argument).
- `Hook::exec(..., null, true)` (array return) preserves each module's native return type — use it for any hook that
  collects data.
- In a hook that must run only on your own BO page:
  `if (Tools::getValue('configure') !== $this->name && Tools::getValue('controller') !== 'AdminMymoduleThings') { return; }`.
- In front hooks, the page identifier is `$this->context->controller->php_self` (`product`, `category`, `cart`, `order`,
  `order-confirmation`, `index`, `my-account`); for module controllers test
  `$this->context->controller instanceof ModuleFrontController && $this->context->controller->module->name === $this->name`.
- Move your module to the first position of a hook after registering it:
  `$this->updatePosition((int) Hook::getIdByName('displayHeader'), 0, 1);` (`$way` 0 = up; returns `false` when the
  module is alone or already first, so do not chain it into the `install()` result).
- `displayBackOfficeHeader` is evaluated before the asset lists are printed on the three versions (on 9.1 the Twig head
  template renders the hook first on purpose), so legacy modules adding assets there keep working; new code should use
  `actionAdminControllerSetMedia`.

### 10.9 Only for multistore-aware modules

- `registerHook($name, $shop_list = null)` registers for every shop when `$shop_list` is null; positions and
  per-controller exceptions are stored per shop (`hook_module.id_shop`, `hook_module_exceptions.id_shop`).
- `Hook::exec(..., $id_shop)` (7th argument) switches `Context::shop` to that shop while the hook methods run and
  restores it afterwards; core uses it for order hooks (`$order->id_shop`). The module list itself is resolved
  **before** the switch, from the registrations of the shop that was in the context when `exec` was called.
- `actionShopDataDuplication` (`old_id_shop`, `new_id_shop`) is the place to copy a module's per-shop rows when the
  merchant duplicates a shop.

---

## Sources

- https://devdocs.prestashop-project.org/9/modules/concepts/hooks/ — display/action definition, `Hook::exec`,
  `{hook h=… mod=…}`, `dispatchHook`, hook auto-creation on `registerHook` — accessed 2026-12-23
- https://build.prestashop-project.org/news/2023/prestashop-8-1-0-available/ — status of the new product page on 8.1
  (new installs vs upgrades) — accessed 2026-12-23
- https://github.com/PrestaShop/PrestaShop (tags 1.7.8.11, 8.1.6, 9.1.4), `install-dev/data/xml/hook_alias.xml` and
  `install-dev/data/xml/hook.xml` — alias table and pre-registered hook names per version — accessed 2026-12-23
- Core source read for every table: `classes/Hook.php`, `classes/ObjectModel.php`, `classes/controller/*.php`,
  `classes/Dispatcher.php`, `classes/PaymentModule.php`, `classes/order/OrderHistory.php`, `classes/Cart.php`,
  `classes/Product.php`, `classes/Mail.php`, `classes/module/Module.php`, `config/smarty*.config.inc.php`,
  `src/Adapter/Hook/HookDispatcher.php`, `src/Adapter/LegacyHookSubscriber.php`, `src/Core/Hook/*`, `src/Core/Grid/*`,
  `src/Core/Form/*`, `src/Core/Module/HookConfigurator.php`, `src/PrestaShopBundle/Twig/HookExtension.php`,
  `src/PrestaShopBundle/Resources/views/Admin/**`, bundled themes `classic` (1.7.8, 8.1, 9.1) and `hummingbird` (9.1),
  native modules `psgdpr`, `ps_facetedsearch`, `ps_emailsubscription`.

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
