# Theme integration: overrides, markup, Smarty, JS events

How to make module output look right and keep working when the theme changes, on PrestaShop 1.7.8,
8.1 and 9.1: theme overrides, `theme.yml` and theme switches, Classic vs Hummingbird, template
inheritance, Smarty variables and helpers, escaping, the `prestashop` JS object and its events.
Controllers, routes, asset registration, AJAX endpoints and presenters are in [[front-office]]; the hook
catalogue is in [[hooks-reference]]; Validator rules in [[validator-rules]]; payment step in
[[payment-modules]].

Themes read for this file: Classic 1.0.0 (1.7.8.11), Classic 2.1.3 (8.1.6), Classic 3.1.2 and
Hummingbird 2.0.0 (9.1.4). Evidence tags: `[core]`, `[theme]` (file in a theme tree), `[native]`,
`[docs]`.

---

## 1. How a theme overrides module output

| What | Override location (identical on all three) | Mechanism |
|---|---|---|
| Module template | `themes/<theme>/modules/<module>/<same path as in the module>` | `module:` resource and `Module::display()`: theme, then parent theme, then module `[core] classes/Smarty/SmartyResourceModule.php`, `Module::_isTemplateOverloadedStatic()` |
| Legacy short form | `themes/<theme>/modules/<module>/<file>.tpl` for a template in `views/templates/hook/` or `front/` | `Module::display()` only |
| Module CSS/JS | `themes/<theme>/modules/<module>/views/css/x.css` when the module registered `modules/<module>/views/css/x.css` | asset paths are looked up under the theme directory first — see [[front-office]] |
| Neutralise a module asset | an empty file at the override path `[docs]`; or `unregisterStylesheet('<id>')` in the theme | — |
| Module translations | theme-level wording through the *Translations* page | — |

What this means for a module author:

- **Native modules look right on every theme only because each theme ships overrides for them**:
  `themes/classic/modules/` holds templates for 31 native modules, Hummingbird for more (adds
  `blockwishlist`, `productcomments`, `psgdpr`, `ps_searchbar`, payment modules…). Example: the
  `displayCustomerAccount` template of `ps_emailalerts` is a bare `<li><a>` in the module, an
  `<a class="col-lg-4 col-md-6 col-sm-6 col-xs-12"><span class="link-item">` in Classic's override and
  an `<a class="account-menu__link">` in Hummingbird's. A third-party module gets no such help and must
  carry the differences itself (§3).
- Template paths and registered asset ids are a **public contract**. Renaming
  `views/templates/hook/block.tpl` in an update silently detaches every shop's theme override.
- Keep logic out of templates: an overridden template is frozen at the version the integrator copied.
  New variables must have defaults (`{if isset($x)}`), removed variables break old overrides.
- Give every root element a stable, namespaced class/id (`mymod-…`) and a stable asset id
  (`modules-mymod-front`) so a theme can restyle or unregister without overriding the template.

---

## 2. `theme.yml` and what a theme switch does to modules

Keys that touch modules (same paths on all three) `[core] src/Core/Addon/Theme/ThemeManager.php`:

| Key | Effect when the theme is enabled |
|---|---|
| `global_settings.hooks.custom_hooks` | creates hook rows (name/title/description) |
| `global_settings.configuration` | writes `Configuration` values |
| `global_settings.modules.to_disable` / `to_enable` / `to_reset` | disables / installs+enables / resets the named modules; every module named under `modules_to_hook` is enabled too |
| `global_settings.image_types` | **all image types are deleted and only the theme's list is recreated** (`ImageTypeRepository::setTypes()` → `removeAllTypes()`) |
| `global_settings.hooks.modules_to_unhook` | 9.1 only; unhooks the named modules from the named hooks |
| `global_settings.hooks.modules_to_hook` | rewrites the module list of display hooks (below) |
| `theme_settings.default_layout`, `theme_settings.layouts` | page → layout map; the merchant's own layout choices (`config/themes/<theme>/shop<id>.json`) are deleted on enable |
| `meta.compatibility.framework` | `bootstrap-v5.3.3` in Hummingbird, `bootstrap-v4.0.0-alpha.5` in Classic 3.1.2; **absent** in Classic of 1.7.8 and 8.1 |
| `theme_settings.core_scripts` | 8.1+: `false` stops `themes/core.js` (and with it jQuery) from being registered; neither shipped theme sets it |

Order on enable: custom hooks → configuration → disable → enable → reset → image types →
(9.1) unhook → hook.

### The re-hook algorithm `[core] src/Core/Module/HookConfigurator.php` (same logic on all three)

1. Read every display hook with its current modules.
2. Remove every module that is **named anywhere** in `modules_to_hook` from **all** its display hooks.
3. For each hook listed in `theme.yml`: rebuild the list in the theme's order. An entry `~` (YAML
   null) means "insert the modules that were already there, here". **Without `~`, modules that were
   already on that hook and are not named by the theme are dropped from it.**
4. Rewrite `hook_module` for all display hooks: positions renumbered, per-page hook exceptions removed.

| Theme file | Hooks listed | Hooks with `~` | Effect on a third-party module |
|---|---|---|---|
| Classic 1.0.0 (1.7.8) | 19 | 0 | enabling Classic **unhooks** it from every listed hook: `displayHome`, `displayTop`, `displayNav1/2`, `displayNavFullWidth`, `displayFooterBefore`, `displayFooter`, `displayFooterAfter`, `displayLeftColumn`, `displayProductAdditionalInfo`, `displayReassurance`, `displayCustomerAccount`, `displayMyAccountBlock`, `displayOrderConfirmation2`, `displayProductActions`, `displaySearch`, `displayAfterBodyOpeningTag`, `displayCrossSellingShoppingCart`, `displayAdminCustomers` |
| Classic 2.1.3 (8.1) | 23 | 0 | same; the list also has `displayFooterProduct`, `displayProductListReviews`, `displayContact*` |
| Classic 3.1.2 (9.1) | 23 | 23 | kept, re-inserted at the `~` position; custom ordering and exceptions lost |
| Hummingbird 2.0.0 (9.1) | 21 | 21 | same as above |

Hooks not listed by the theme keep their modules. Action hooks are never touched. Third-party themes
write their own lists, usually without `~`.

Consequences:

- On 1.7.8/8.1 a merchant who switches theme (or re-enables the same one) can lose a module from the
  page with no error. A module that depends on a listed display hook should **self-heal**: in the
  configuration page (or a BO-only check) compare `$this->isRegisteredInHook('displayHome')` with what
  the module needs and offer a one-click `registerHook()`. Do not re-register on every front request.
- Hook exceptions and positions are merchant data that a theme switch erases; never rely on a position.
- A module that creates its own image type loses it on every theme switch. Use the standard names
  (table in §13) or recreate the type from the module's configuration page.
- Hummingbird's `theme.yml` disables `blockwishlist`, `ps_brandlist`, `ps_supplierlist` and unhooks
  `ps_socialfollow` from `displayFooter` and `ps_searchbar` from `displaySearch` — a module that
  decorates those modules' output finds nothing there.

### Knowing which theme family is active (portable)

```php
protected function isBootstrap5Theme()
{
    $theme = $this->context->shop->theme;                    // Theme object, all three versions
    $framework = (string) $theme->get('meta.compatibility.framework', '');

    return strpos($framework, 'bootstrap-v5') === 0;         // '' on 1.7.8/8.1 Classic => false
}
```

- `Theme::get($key, $default)` and `Theme::getName()` exist on all three `[core] src/Core/Addon/Theme/Theme.php`.
- Do not compare `getName()` with `'classic'`/`'hummingbird'`: child themes and renamed copies have
  other names (this is also what the hard-coded-theme rule in [[validator-rules]] is about).
- A child or third-party theme may omit the key. Give the merchant an override setting
  (Auto / Bootstrap 4 / Bootstrap 5) in the module configuration and let "Auto" use the code above.
- `Theme::getDefaultTheme()` exists **only in 9.1** and returns the theme chosen for new installs
  (`hummingbird` unless the environment says otherwise) — not the active theme.
- `[docs]` 9.1.5 adds `isCompatibleWithFramework()`; it is not in the 9.1.4 source, do not call it.

---

## 3. Classic vs Hummingbird: what a module must handle

### Stack

| | Classic 1.7.8 | Classic 8.1 | Classic 9.1 | Hummingbird 9.1 |
|---|---|---|---|---|
| CSS framework | Bootstrap 4.0.0-alpha.5 | same | same | Bootstrap 5.3.3 |
| Grid breakpoints | `xs sm md lg xl` (float-based columns) | same | same | `xs`=360, `sm`=576, `md`=768, `lg`=992, `xl`=1200, `xxl`=1400 (flex) |
| jQuery (from `themes/core.js`) | 3.5.1 + Migrate 3.1.0 | 3.5.1 + Migrate 3.1.0 | 3.7.1 + Migrate 3.5.2 | **still loaded**: 3.7.1 + Migrate 3.5.2 |
| Globals from `core.js` | `$`, `jQuery`, `jQBrowser`, `prestashop` | same | `$`, `jQuery`, `prestashop` | same as Classic 9.1 |
| Bootstrap JS | bundled in `theme.js` (+ Tether), jQuery plugins `$(el).modal()` | same | same | bundled in `theme.js`, **no `window.bootstrap` global** |
| Theme JS API | — | — | — | `window.Theme` (`Theme.events`, `Theme.selectors`, `Theme.components.useToast/useAlert/useProgressRing/useQuantityInput`) |
| Icons | Material Icons font (`<i class="material-icons">`) | same | same | same |
| Default for new installs | Classic | Classic | Hummingbird `[docs]` | — |

jQuery on Hummingbird: the theme's own JS does not use it and `[docs]` announces removal in a future
major, but in 9.1.4 `core.js` is registered for Hummingbird and exposes `window.$`/`window.jQuery`.
Code that must outlive it should be written in plain DOM JS, which runs everywhere.

### Markup differences that break module templates

Class usage counted in the 9.1.4 theme templates:

| Purpose | Classic (BS4 alpha) | Hummingbird (BS5) | Works in both |
|---|---|---|---|
| JS behaviours | `data-toggle`, `data-target`, `data-dismiss` | `data-bs-toggle`, `data-bs-target`, `data-bs-dismiss` | neither — see strategy |
| Hide / show by breakpoint | `hidden-sm-down`, `hidden-md-up` | `d-none d-md-block` | own CSS media query |
| Full-width column | `col-xs-12` | `col-12` (`col-xs-12` also compiles, from 360 px) | `col-xs-12 col-12` together |
| Float / text align | `float-xs-right`, `text-xs-center`, `text-sm-center` | `float-end`, `text-center` | own CSS |
| Card body | `card-block` | `card-body` | `card card-block card-body` together |
| Screen-reader text | `sr-only` | `visually-hidden` | both classes together |
| Close button | `<button class="close">&times;</button>` | `<button class="btn-close">` | own button |
| Open state of collapse/modal | `.in` | `.show` | never style on these |
| Select / checkbox | `form-control form-control-select`, `custom-checkbox`, `custom-radio` | `form-select`, `form-check` + `form-check-input` | `{form_field}` helper or own CSS |
| Form row | `form-group row` + `form-control-label` | `mb-3` + `form-label` | own wrapper |
| Input group button | `input-group-btn` | plain `btn` inside `input-group` | — |
| Label/badge | `label`, `tag` | `badge` | own class |
| Product flag item | `<li class="product-flag {type}">` | `<li class="badge {type}">` | add via `actionProductFlagsModifier`, not markup |
| JS hooks of the theme | `js-*` classes | `js-*` classes **and** `data-ps-ref/-action/-target/-data` attributes | `js-*` classes that exist in both |
| Page title | `page_title` block is hidden when empty | always prints `<h1 class="page-title-section">` | fill the block |
| Account link (`displayCustomerAccount`) | `<a class="col-lg-4 col-md-6 col-sm-6 col-xs-12"><span class="link-item"><i class="material-icons">…` | `<a class="account-menu__link"><i class="account-menu__icon material-icons">…` | two branches |

Present with the same meaning in both: `container`, `row`, `col-md-*`/`col-lg-*`, `btn btn-primary`,
`btn-secondary`, `btn-outline-primary`, `alert alert-info|success|warning|danger`, `card`, `table`,
`form-control`, `img-fluid`, `d-block`, `w-100`, `mb-0`…`mb-1`, `text-muted`, `text-uppercase`,
`dropdown-menu`, `nav-tabs`, `modal-dialog`, `material-icons`. Spacing utilities beyond the few above
and all flex utilities (`d-flex`, `justify-content-*`, `align-items-*`) are **missing in Classic**.

### Strategy: one template or two

1. **Framework-neutral block (preferred for content blocks).** Own BEM-style classes under one
   `mymod-` prefix, own small stylesheet, only the "works in both" classes above for buttons, alerts,
   grid. No Bootstrap JS: toggles, tabs and modals are done with a few lines of plain JS. One
   template, no version test, survives third-party themes.
2. **Double classes where it is cheap**: `class="card-block card-body"`, `class="sr-only
   visually-hidden"`, `class="col-xs-12 col-12 col-md-6"`. Harmless unknown classes cost nothing.
3. **Two branches where the theme dictates the markup** (account links, anything using Bootstrap JS
   data attributes, form controls): assign a flag from §2 and branch once:
   `{if $mymod_bs5}{include file='module:mymod/views/templates/hook/_link_bs5.tpl'}{else}…{/if}`.
   Keep the branch at the smallest partial.
4. **Reuse theme partials instead of copying markup**: `catalog/_partials/productlist.tpl`,
   `catalog/_partials/miniatures/product.tpl`, `_partials/form-fields.tpl` (via `{form_field}`),
   `_partials/notifications.tpl`, `_partials/pagination.tpl` exist in all four theme trees.
   Hummingbird-only partials such as `components/module-products.tpl` and
   `components/section-title.tpl` must be guarded by the flag.
5. Never open a Bootstrap modal from module JS with `$('#x').modal('show')` or
   `new bootstrap.Modal()` as the only path: the first needs the jQuery plugin (Classic), the second a
   global that Hummingbird does not expose.

---

## 4. Hooks called by the theme templates: where a module disappears

`{hook h='…'}` calls grepped in every theme tree (60 names in Classic 9.1, 61 in Hummingbird).

| Hook | Classic 1.7.8 | Classic 8.1 | Classic 9.1 | Hummingbird 9.1 |
|---|---|---|---|---|
| `displaySearch` | yes | yes | yes (`errors/not-found.tpl`) | **no** (and `ps_searchbar` is unhooked from it by `theme.yml`) |
| `displayModalContent` | no | no | no | yes (`layouts/layout-both-columns.tpl`, inside the modal container) |
| `displayOrderDetail` as a `{hook}` call | no | no | no | yes (`customer/order-detail.tpl`) — see below |
| `displayAddressSelectorBottom` | no | yes | yes | yes |
| `displayCheckoutBeforeConfirmation` | no | yes | yes | yes |
| `displayContactContent`, `displayContactLeftColumn`, `displayContactRightColumn` | no | yes | yes | yes |
| `displayCartExtraProductInfo` | no | no | yes | yes |
| `displayCustomerAccountTop` | no | no | yes | yes |

Same hook name, different coverage:

| Hook | Classic | Hummingbird |
|---|---|---|
| `displayNav1`, `displayNav2`, `displayTop`, `displayNavFullWidth` | also called by the dedicated checkout header (`checkout/_partials/header.tpl`) | one header for all pages, checkout included |
| `displayBanner`, `displayFooterBefore`, `displayFooter`, `displayFooterAfter` | **not rendered on the checkout page** (checkout replaces the `header` and `footer` blocks with slim versions) | rendered on checkout too |
| `displayCustomerAccount` | once, on *My account* | twice: on *My account* and in the account side menu shown on **every** account page |
| `displayProductAdditionalInfo` | product page **and quick view** | product page only (quick view does not include it) |
| `displayLeftColumnProduct` | receives `product` and `category` | called without parameters |
| `displayGDPRConsent` | only in theme overrides of `contactform`, `ps_emailsubscription` | also `ps_emailalerts`, `productcomments` |
| `displayContentWrapperTop/Bottom`, `displayWrapperTop/Bottom`, `displayLeftColumn`, `displayRightColumn` | both; side columns only when the page layout has that column | same |

Output that is **not** a `{hook}` call but a Smarty variable filled by a controller (identical in all
themes): `$HOOK_HEADER` (`displayHeader`), `$HOOK_HOME` (`displayHome`), `$HOOK_MAINTENANCE`,
`$HOOK_ORDER_CONFIRMATION` (`displayOrderConfirmation`), `$HOOK_PAYMENT_RETURN`
(`displayPaymentReturn`), `$hook_create_account_form/top`, `$hookDisplayBeforeCarrier/AfterCarrier`,
`$carrier.extraContent` (`displayCarrierExtraContent`), `$product.extraContent`
(`displayProductExtraContent`).

### `displayOrderDetail` — the one that behaves differently

| | Classic (all three versions) | Hummingbird 9.1 |
|---|---|---|
| Who executes the hook | `OrderDetailController` / `GuestTrackingController`: `Hook::exec('displayOrderDetail', ['order' => $order])` | the controller **and** the template `{hook h='displayOrderDetail'}` |
| What is displayed | `{$HOOK_DISPLAYORDERDETAIL nofilter}` | the template call only (the controller result is unused) |
| `$params['order']` in the displayed call | set | **not set** |
| Executions per page | 1 | 2 |

Handler that works everywhere:

```php
public function hookDisplayOrderDetail($params)
{
    $order = isset($params['order']) ? $params['order'] : null;
    if (!Validate::isLoadedObject($order)) {
        $order = new Order((int) Tools::getValue('id_order'));      // Hummingbird template call
        if (!Validate::isLoadedObject($order) && Tools::getValue('order_reference')) {
            $order = Order::getByReference(Tools::getValue('order_reference'))->getFirst();
        }
    }
    if (!Validate::isLoadedObject($order)
        || (int) $order->id_customer !== (int) $this->context->customer->id) {
        return '';
    }
    // render; no side effects here, the hook can run twice
}
```

(For guest tracking the customer is not logged in; compare against the e-mail the controller validated
instead — see [[security]].)

---

## 5. Template inheritance for module pages

```smarty
{extends file='page.tpl'}

{block name='page_title'}{l s='My things' d='Modules.Mymod.Shop'}{/block}

{block name='page_content'}
  {include file='module:mymod/views/templates/front/_list.tpl' items=$items}
{/block}
```

Blocks available in `page.tpl` of Classic (all three) and Hummingbird: `page_header_container`,
`page_title`, `page_content_container`, `page_content_top`, `page_content`, `page_footer_container`,
`page_footer`. `customer/page.tpl` exists in all four and adds the account chrome (Hummingbird: the
side menu).

Layout blocks reachable from a page template in all four trees: `head` (`head_seo`, `head_seo_title`,
`head_seo_description`, `head_seo_canonical`, `head_hreflang`, `head_viewport`, `head_icons`,
`stylesheets`, `javascript_head`, `hook_header`, `hook_extra`), `hook_after_body_opening_tag`,
`product_activation`, `header`, `notifications`, `breadcrumb`, `left_column`, `content_wrapper`,
`content`, `right_column`, `footer`, `javascript_bottom`, `hook_before_body_closing_tag`.
Hummingbird only: `top_content`, `skip_to_main_content`, `main_content`, `content_columns`,
`container_class`, `bottom_elements`, `modal_container`, `back_to_top`, `head_preload`.
`head_seo_keywords` exists only in Classic 1.7.8.

Resources:

| Syntax | Resolves to | Notes |
|---|---|---|
| `{extends file='page.tpl'}`, `{include file='_partials/x.tpl'}` | theme `templates/`, then parent theme `templates/` | the normal way to reach theme files from a module template |
| `{include file='module:<module>/<path>.tpl'}` | theme override → parent theme override → module | always use this for the module's own partials so overrides apply |
| `{extends file='parent:<path>.tpl'}` | parent theme `templates/` only | meaningful only when a child theme is active; of no use in a module |
| `{extends file=$layout}` | the layout chosen for the page ([[front-office]]) | use `page.tpl` instead unless you need a bare layout |

`{block name='x' append}`/`prepend` and `{$smarty.block.parent}` work as in plain Smarty. Overriding a
Hummingbird-only block in a template that also runs on Classic is harmless (unknown child blocks are
ignored).

---

## 6. Smarty variables available on every front page

Assigned by `FrontController::assignGeneralPurposeVariables()` `[core] classes/controller/FrontController.php`;
the same data (filtered) is the JS object `prestashop`.

| Variable | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `$cart`, `$currency`, `$customer`, `$language`, `$page`, `$shop`, `$urls`, `$configuration`, `$field_required`, `$breadcrumb`, `$link`, `$time`, `$static_token`, `$token`, `$debug`, `$modules` | yes | yes | yes | |
| `$country` | no | yes | yes | |
| `$core_js_public_path` | no | yes | yes | |
| `$urls.base_url`, `current_url`, `shop_domain_url`, `img_url`, `css_url`, `js_url`, `pic_url`, `img_ps_url`, `theme_assets`, `no_picture_image`, `alternative_langs`, `pages.*`, `actions.logout` | yes | yes | yes | |
| `$urls.theme_dir`, `$urls.child_theme_assets`, `child_css_url`, `child_js_url`, `child_img_url` | no | yes | yes | |
| `$urls.pages.brands` | no | yes | yes | plus `manufacturer`, `new_products`, `registration` on 8.1+ |
| `$page.page_name`, `$page.title`, `$page.canonical`, `$page.meta.title/description/robots`, `$page.body_classes`, `$page.admin_notifications` | yes | yes | yes | |
| `$page.meta.keywords` | yes | yes | **no** | |
| `$configuration.is_catalog`, `show_prices`, `display_taxes_label`, `display_prices_tax_incl`, `taxes_enabled`, `low_quantity_threshold`, `opt_in.partner`, `quantity_discount.type/label`, `voucher_enabled`, `return_enabled`, `number_of_days_for_return` | yes | yes | yes | |
| `$configuration.password_policy.*` | no | yes | yes | |
| `$customer.is_logged` | true for guests too | registered customers only | registered customers only | combine with `$customer.is_guest` |
| `$shop.group_id` | no | no | yes | |
| `$modules.<modulename>` | yes | yes | yes | array returned by that module's `actionFrontControllerSetVariables` |

- In a **hook template** rendered through `$this->fetch()` / `display()` the global variables above are
  reachable too (module templates are created with the front Smarty as parent), plus whatever the hook
  assigned. Page-specific variables (`$product`, `$category`, `$listing`) exist only if the current
  controller assigned them — test with `isset`.
- `$link` is the `Link` object: `{$link->getModuleLink('mymod', 'display')}` works, but prefer `{url}`.
- JS: `prestashop.customer` carries no id, `prestashop.cart` is the presented cart,
  `prestashop.urls`, `prestashop.currency`, `prestashop.language`, `prestashop.page`,
  `prestashop.static_token`, `prestashop.modules.<modulename>`.

---

## 7. Smarty helpers registered by core

`[core] config/smarty.config.inc.php`, `config/smartyfront.config.inc.php`

| Helper | 1.7.8 | 8.1 | 9.1 | Use |
|---|---|---|---|---|
| `{l s='…' d='Modules.Mymod.Shop' sprintf=[…]}` | yes | yes | yes | translation — [[translations]] |
| `{hook h='name' mod='module' excl='a,b' …params}` | yes | yes | yes | run a hook; `mod` limits to one module, extra attributes become `$params` |
| `{widget name='module' hook='displayX' …}` | yes | yes | yes | render one `WidgetInterface` module anywhere |
| `{widget_block name='module'}…{/widget_block}` | yes | yes | yes | theme markup around a module's `getWidgetVariables()` |
| `{url entity='…' id=… params=[…]}` | yes | yes | yes | entities `product`, `category`, `cms`, `module`, `sf`, page names…; `supplier`, `manufacturer`, `*Image` only 8.1+ |
| `{render file='…' ui=$object}` | yes | yes | yes | renders an object exposing a template (checkout steps, forms) |
| `{form_field field=$field}` | yes | yes | yes | prints a form field with the theme's own markup (`_partials/form-fields.tpl`) |
| `{dateFormat date=$d full=false}` | yes | yes | yes | localised date |
| modifiers `classname`, `classnames`, `truncate`, `cleanHtml`, `boolval`, `escape` (PrestaShop's wrapper) | yes | yes | yes | |
| PHP functions as modifiers (`{$x|count}` is native Smarty) | any PHP function (Smarty 3.1) | an explicit list: `addslashes`, `explode`, `implode`, `in_array`, `intval`, `floatval`, `json_encode`, `json_decode`, `lcfirst`, `ucfirst`, `md5`, `nl2br`, `print_r`, `sizeof`, `str_replace`, `stripslashes`, `strtolower`, `strval`, `substr`, `trim`, `urlencode`, `htmlspecialchars`, `htmlentities`, `date`, `rand`, `mt_rand`, `end`, `var_dump`, `addcslashes` | the 8.1 list plus `array_key_first`, `array_merge`, `array_slice`, `sprintf`, `strstr`, `strpos`, `version_compare`, `file_exists`, `dump` | anything outside the list is deprecated in Smarty 4.3 `[docs]` — compute in PHP instead |
| Static calls `{Configuration::get(…)}`, `{Tools::…}`, `{Module::…}`, `{Context::getContext()}` | work (no registration needed in Smarty 3) | work | registered explicitly (`Configuration`, `Context`, `ImageManager`, `Module`, `Product`, `Profile`, `Shop`, `Tab`, `Tools`) | avoid in module templates: it is logic in the view and other classes are not registered |

`{widget}` details: the module must implement `PrestaShop\PrestaShop\Core\Module\WidgetInterface`
(`renderWidget($hookName, array $configuration)`, `getWidgetVariables($hookName, array $configuration)`).
If the named module is not installed or is not a `WidgetInterface`, `{widget}` **throws an
`Exception` on 1.7.8 and 8.1** and prints nothing on 9.1 (a notice in debug mode). A `WidgetInterface`
module is also rendered through `renderWidget()` for any display
hook it is registered on without a `hook<Name>()` method — one template, any position.

There is **no** front price-formatting helper; format in PHP ([[front-office]] §5).

---

## 8. Escaping rules

- Front templates run with `$smarty->escape_html = true`: every `{$var}` is HTML-escaped
  automatically. Back-office templates do **not** auto-escape — see [[back-office]].
- `{$html nofilter}` disables it for one output. Use only for HTML your PHP produced from trusted
  parts, or content cleaned with `|cleanHtml` (merchant-entered rich text).
- PrestaShop replaces Smarty's `escape` modifier: `|escape:'html'` and `|escape:'htmlall'` do
  **nothing** on the front (auto-escape already applies, so no double escaping). The other modes
  (`'javascript'`, `'url'`, `'quotes'`) still run — and the result is then HTML-escaped as well.
- The Validator still wants an explicit modifier on every variable in module templates
  (`{$x|escape:'htmlall':'UTF-8'}`) or `nofilter` with a justification comment; because of the previous
  point adding it is free on the front and required for the same template to be safe if it is ever
  rendered in the back office. Rules: [[validator-rules]].
- Data for JavaScript: `data-config="{$config|json_encode}"` (auto-escape makes it attribute-safe; read
  with `JSON.parse(el.dataset.config)`). Inside `<script>`: `var c = {$config|json_encode nofilter};`
  — or better, no inline script at all: `Media::addJsDef()` / `$modules.<name>`.
  `json_encode` is a registered modifier on all three (mapped to `Tools::jsonEncode` on 1.7.8).
- URLs from `{url …}` and `$link->…` contain `&`; inside an attribute the auto-escape turns it into
  `&amp;`, which is correct HTML. In JS take URLs from `addJsDef`, not from a template string.
- Notifications are printed with `nofilter` by both themes: escape in PHP ([[front-office]] §7).

---

## 9. The `prestashop` JS object and its event bus

- `prestashop` is defined in the `<head>` on every front page (all three versions, both themes).
- `prestashop.on(event, fn)` / `prestashop.emit(event, payload)`:

| | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| Who adds `on`/`emit` | `themes/core.js` | the **theme's** `theme.js` (Classic) | the theme's `theme.js` (Classic and Hummingbird) |
| Safe earliest moment | after `core.js` (bottom, priority 0) | after `theme.js` (bottom, priority 50) | after `theme.js` |

Portable module script (registered at `bottom`, priority above 50):

```js
document.addEventListener('DOMContentLoaded', function () {
  if (typeof prestashop === 'undefined' || typeof prestashop.on !== 'function') {
    return;
  }
  prestashop.on('updatedProduct', function (data) { /* product blocks were replaced */ });
  prestashop.on('updateCart', function (event) { /* event.reason, event.resp */ });
});
```

### Events emitted by `themes/core.js` (same list on 8.1 and 9.1; 1.7.8 lacks `orderConfirmationErrors`)

| Event | When | Payload |
|---|---|---|
| `updateCart` | after an add/update/delete/voucher AJAX call succeeded | `{reason: {idProduct, idProductAttribute, idCustomization, linkAction, cart}, resp}`; for cart-page links `reason` is the clicked element's `dataset` |
| `updatedCart` | after the cart page re-rendered its blocks (cart/checkout pages only) | `{eventType: 'updateCart', resp}` |
| `handleError` | an AJAX call failed | `{eventType, resp}`; `eventType` ∈ `addProductToCart`, `updateCart`, `updateAddressForm`, `updateDeliveryOptions` (9.1 also `updatedAddressForm`); themes add their own |
| `updateProduct` | combination or quantity changed on the product page / quick view | `{eventType, event, resp: {}, reason: {productUrl}}` |
| `updatedProduct` | product blocks replaced with the AJAX response | `(data, formData)` — `data` holds the rendered fragments, `id_product_attribute`, `product_url`… |
| `updateProductList` | listing XHR (facets, sort, pagination) returned | the JSON: `rendered_products`, `rendered_products_top`, `rendered_products_bottom`, `rendered_facets`, `rendered_active_filters`, `current_url`, `pagination`, `sort_orders`, `label` |
| `clickQuickView` | quick-view link clicked | `{dataset}` of the miniature (`idProduct`, `idProductAttribute`) |
| `changedCheckoutStep` | a checkout step header was clicked | `{event}` |
| `editAddress`, `editDelivery` | checkout edit links | — |
| `updatedAddressForm` | country changed, form re-rendered | `{target, resp}` |
| `updatedDeliveryForm` | delivery option changed and saved | `{dataForm, deliveryOption, resp}` |
| `termsUpdated` | terms checkbox toggled | `{isChecked}` |
| `orderConfirmationErrors` (8.1+) | final cart check before payment failed | `{resp, paymentObject}` |
| `selectorsInit` | `prestashop.selectors` populated | — |

Events `core.js` **listens** to (emit them to drive core): `updateCart` (core stores
`prestashop.cart = event.resp.cart` — the payload must contain `resp.cart`), `updateFacets` (argument:
the listing URL to load), `showErrorNextToAddtoCartButton` (`{errorMessage}`).

Theme-level events:

| Theme | Emits | Listens |
|---|---|---|
| Classic `theme.js` | `handleError`, `themeSelectorsInit`, `updateCart`, `updateFacets`, `updateProduct` | `clickQuickView`, `updateCart`, `updatedCart`, `updatedDeliveryForm`, `updatedProduct`, `updateProductList` |
| Hummingbird `theme.js` (`Theme.events`) | adds its own `quickviewOpened`, `clickQuickview` (lower-case v, distinct from core's `clickQuickView`), `responsiveUpdate`, `combinationFocusRestored` | `updateCart`, `updatedCart`, `updateProductList`, `updateProduct`, `updatedProduct`, `updateFacets`, `updatedDeliveryForm`, `handleError` |

The `[docs]` event reference lists the same core events; payloads above are from the bundled sources.

---

## 10. Surviving AJAX refreshes

| What is replaced | Trigger | Module content affected | What to do |
|---|---|---|---|
| Product page blocks: prices, variants, customization, discounts, details, flags, images, add-to-cart parts, and the **additional-info block** (= output of `displayProductAdditionalInfo`) | combination/quantity change → product `action=refresh` | anything rendered by `displayProductAdditionalInfo`, `displayProductPriceBlock`, `displayProductActions`, `displayAfterProductThumbs` | the server re-runs the hooks, so HTML is fresh; **re-bind JS** on `updatedProduct`, or use delegated listeners |
| Listing: product grid, top/bottom bars, facets, active filters | facet/sort/pagination → `?from-xhr` | `displayProductListReviews`, `displayProductPriceBlock` in miniatures | re-bind on `updateProductList`, or delegate |
| Cart page blocks | quantity/voucher change → cart `action=refresh` | `displayShoppingCart`, `displayShoppingCartFooter`, `displayCartExtraProductActions`, `displayCheckoutSubtotalDetails` | re-bind on `updatedCart` |
| Header cart block and cart modal | `updateCart` → `ps_shoppingcart` AJAX controller | `displayCartModalContent`, `displayCartModalFooter` | delegate; the modal node is created on each add |
| Delivery step extra content | delivery option change | `displayCarrierExtraContent`, `displayBeforeCarrier`, `displayAfterCarrier` | re-bind on `updatedDeliveryForm` |

Rules that make this painless:

- **Delegate** from `document`: `document.addEventListener('click', function (e) { var b =
  e.target.closest('.js-mymod-action'); if (!b) { return; } … })`. Nothing to re-bind, no dependency on
  event order between your listener and the theme's DOM replacement.
- State that must survive a product refresh belongs in the server response (the hook is re-executed
  with the new `id_product_attribute`) or in `data-` attributes outside the replaced nodes.
- In `displayProductAdditionalInfo` & co. read the combination from
  `$params['product']['id_product_attribute']` (presented product), not from the request: the product
  form posts `id_product`, `id_customization` and the attribute `group[…]` choices — there is no
  `id_product_attribute` field in either theme's product form.
- After your own add-to-cart call, emit `updateCart` with core's payload shape; that alone refreshes
  the header cart and opens the modal in both themes.

---

## 11. Product miniature, price block, flags

Miniature root in all four trees: `<article class="product-miniature js-product-miniature"
data-id-product="…" data-id-product-attribute="…">` (Classic wraps it in `<div class="js-product
product …">`; Hummingbird uses BEM children `product-miniature__*` and adds an add-to-cart form).
Select miniatures with `.js-product-miniature` and read ids from the `data-` attributes.

| Extension point | Parameters | Where it renders |
|---|---|---|
| `displayProductListReviews` | `product` (presented product) | inside every miniature — all four trees |
| `displayProductPriceBlock` | `product`, `type`, sometimes `hook_origin` | called many times per product; **filter on `type`** |
| `actionProductFlagsModifier` | `flags` (by reference), `product` | adds a flag (`$flags['mymod'] = ['type' => 'mymod', 'label' => '…']`) rendered by each theme in its own markup — all three versions |
| `actionPresentProductListing` / `actionPresentProduct` | `presentedProduct` | add fields for a theme override to print |

`type` values of `displayProductPriceBlock` used by the themes (same in Classic 9.1 and Hummingbird):

| `type` | Miniature | Product page | Cart / checkout / order confirmation |
|---|---|---|---|
| `before_price` | yes | — | — |
| `old_price` | yes | yes | — |
| `price` | — | yes | — |
| `unit_price` | yes | — | yes (cart lines, summary, modal, confirmation table) |
| `weight` | yes | yes (`hook_origin='product_sheet'`) | — |
| `after_price` | — | yes | — |
| `custom_price` | yes (`hook_origin='products_list'`) | yes (`hook_origin='product_sheet'`) | — |

A handler without `if ($params['type'] !== 'after_price') { return ''; }` prints its block up to six
times per product. In cart contexts `product` is a cart line, not a catalogue product.

---

## 12. Checkout and cart modal

Checkout is one page (`order` controller) with four steps, same classes on all three
`[core] classes/checkout/`: `CheckoutPersonalInformationStep`, `CheckoutAddressesStep`,
`CheckoutDeliveryStep`, `CheckoutPaymentStep`. Each step is a `<section>` whose id is the kebab-cased
class name — `checkout-personal-information-step`, `checkout-addresses-step`,
`checkout-delivery-step`, `checkout-payment-step` — in both themes. State classes differ: Classic
`checkout-step -current -reachable -complete`, Hummingbird `step step--current … tab-pane` with a
separate navigation partial; the class `js-current-step` marks the open step in both.

| Hook | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `displayPersonalInformationTop` (`customer`) | yes | yes | yes | step 1 |
| `displayAddressSelectorBottom` | theme: no | yes | yes | step 2 |
| `displayBeforeCarrier`, `displayAfterCarrier`, `displayCarrierExtraContent` | yes | yes | yes | step 3; `actionCarrierProcess`, `actionValidateStepComplete` on submit |
| `displayPaymentTop`, `displayPaymentByBinaries`, `paymentOptions` | yes | yes | yes | step 4 — [[payment-modules]] |
| `displayCheckoutBeforeConfirmation` | theme: no | yes | yes | above the order button |
| `displayCheckoutSummaryTop`, `displayCheckoutSubtotalDetails` (`subtotal`), `displayReassurance` | yes | yes | yes | summary column |
| `displayExpressCheckout` | yes | yes | yes | cart page, under the checkout button |
| `actionCheckoutRender` (`checkoutProcess` by reference) | yes | yes | yes | add/reorder steps |
| `actionPresentPaymentOptions` | no | yes | yes | |
| `actionCheckoutStepRenderTemplate`, `actionSubmitAccountBefore` | no | no | yes (9.1.4) | |
| `termsAndConditions` | yes | yes | yes | return `TermsAndConditions` objects |
| `displayOrderConfirmation`, `displayOrderConfirmation1`, `displayOrderConfirmation2`, `displayPaymentReturn` | yes | yes | yes | confirmation page |

Cart modal: `ps_shoppingcart` listens to `updateCart`, calls its `ajax` front controller, replaces the
header block and shows the modal built from `themes/<theme>/modules/ps_shoppingcart/modal.tpl`, which
calls `displayCartModalContent` and `displayCartModalFooter` with `product` (all four trees). If the
merchant turned the module's AJAX option off, adding a product redirects to the cart page and these
hooks never run.

On Classic the checkout page has its own slim header and footer (§4): a module that injects required
markup through `displayFooter` or `displayBanner` is absent there — use
`displayBeforeBodyClosingTag` / `displayAfterBodyOpeningTag`, which every layout calls.

---

## 13. Prices, images, RTL, accessibility

**Prices.** Print the pre-formatted strings of presented objects (`$product.price`,
`$product.regular_price`, `$cart.totals.total.value`, `$subtotal.value`); for your own amounts format
in PHP with the context locale ([[front-office]] §5). Respect `$configuration.show_prices`,
`$configuration.is_catalog`, `$product.show_price`, and the tax label `$product.labels.tax_long` /
`$configuration.display_taxes_label`. Never concatenate a currency sign or call `number_format`.

**Images.**

| Fact | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Link::getImageLink($rewrite, $ids, $type = null)` | yes | + 4th argument `$extension = 'jpg'` | same as 8.1 |
| Presented image: `bySize.<type>.url/width/height`, `small`, `medium`, `large`, `legend`, `id_image` | yes | yes | yes |
| `bySize.<type>.sources.jpg/webp/avif` | no | yes (extra formats only with the `multiple_image_format` feature flag) | yes (formats chosen in `PS_IMAGE_FORMAT`) |
| Image types of the default themes | `cart_default` 125, `small_default` 98, `medium_default` 452, `home_default` 250, `large_default` 800, `category_default`, `stores_default` | same | same in Classic; Hummingbird adds `default_xs` 160, `default_sm` 216, `default_md` 261, `default_lg` 336, `default_xl` 400, `product_main` 720, `product_main_2x` 1440, `category_cover`, `category_cover_2x` |

Portable miniature-style image (what Classic 8.1/9.1 do; degrades to a plain `<img>` on 1.7.8):

```smarty
{if $product.cover}
  <picture>
    {if !empty($product.cover.bySize.home_default.sources.avif)}<source srcset="{$product.cover.bySize.home_default.sources.avif}" type="image/avif">{/if}
    {if !empty($product.cover.bySize.home_default.sources.webp)}<source srcset="{$product.cover.bySize.home_default.sources.webp}" type="image/webp">{/if}
    <img src="{$product.cover.bySize.home_default.url}" alt="{$product.cover.legend}" loading="lazy"
         width="{$product.cover.bySize.home_default.width}" height="{$product.cover.bySize.home_default.height}">
  </picture>
{else}
  <img src="{$urls.no_picture_image.bySize.home_default.url}" alt="" loading="lazy">
{/if}
```

- Use only the seven type names common to all default themes; a third-party theme may still lack one —
  guard with `{if isset($product.cover.bySize.home_default)}` and fall back to `$product.cover.large`.
- In PHP: `ImageType::getFormattedName('home')` returns the theme's `home_…` type name (all three).
- Always print `width`/`height` (layout stability) and `loading="lazy"` below the fold.
- Module-owned images (banners, icons): ship them in `views/img/`, reference with
  `{$urls.base_url}modules/mymod/views/img/x.png` or a URL assigned from PHP (`$this->_path`); they
  get no automatic webp/avif.

**RTL.** A stylesheet `x.css` is swapped for `x_rtl.css` when the language is RTL and that file exists
next to it (8.1+: unless `needRtl => false`). Core's RTL generator (`Language::add()/update()` for an
RTL language) processes the back-office theme and a fixed list of default modules, and front themes
on merchant request; a third-party module's CSS is not generated for it. Classic's tree ships no
`*_rtl.css`, Hummingbird ships `theme_rtl.css`. Easiest module approach: write direction-neutral CSS (logical
properties `margin-inline-start`, `padding-inline-end`, `text-align: start`, flex `gap`) so no RTL file
is needed; `$language.is_rtl` and the body class `lang-rtl` are available on all three for the rest.

**Accessibility basics** (Hummingbird's own templates follow them — 33 `visually-hidden` uses, `aria-*`
on components): real `<button type="button">` for actions and `<a href>` only for navigation; a text
alternative for icon-only controls (`aria-label` or a hidden span with both `sr-only
visually-hidden`); `aria-hidden="true"` on decorative `<i class="material-icons">`; `<label for>` on
every input; `role="alert"`/`aria-live="polite"` on regions updated by AJAX; focus moved into an
opened dialog and returned on close; no information by colour alone.

---

## Traps

| # | What breaks | Where | Why | Safe pattern |
|---|---|---|---|---|
| T1 | Module vanishes from `displayHome`/`displayFooter`/… after the merchant changes or re-enables a theme | 1.7.8, 8.1 (Classic); any third-party theme | `theme.yml` lists the hook without `~`, existing modules are dropped | BO self-check + one-click re-register; document it |
| T2 | Positions and hook exceptions reset after a theme switch | all | `hook_module` rows of every display hook are rewritten | never depend on position |
| T3 | Custom image type created by the module disappears | all | theme enable deletes all image types | use standard types, or recreate from the config page |
| T4 | Block in `displaySearch` not shown | Hummingbird | hook not called by the theme | use `displayTop`/`displayNavFullWidth` |
| T5 | `displayOrderDetail` output missing or handler crashes on `$params['order']` | Hummingbird 9.1 | template call passes no `order`; hook also runs twice | fallback to request ids; idempotent handler |
| T6 | Account link rendered as a broken tile or appears on every account page | Classic ↔ Hummingbird | different expected markup; Hummingbird calls the hook in the side menu too | branch on the framework flag; keep the handler cheap |
| T7 | `displayProductAdditionalInfo` content missing in quick view | Hummingbird | quick view template does not include it | do not rely on quick view; use `displayProductActions` when it must be next to the button |
| T8 | Footer/banner-injected markup missing on checkout | Classic (all three) | checkout uses its own header/footer | `displayBeforeBodyClosingTag` |
| T9 | `prestashop.on is not a function` | 8.1, 9.1 | emitter is installed by `theme.js`, not `core.js` | bottom position, priority > 50, guard as in §9 |
| T10 | `prestashop.emit('updateCart', {reason: …})` throws in core | all | core handler reads `event.resp.cart` | always pass `resp` (the cart controller JSON) |
| T11 | Listening to `updatedCart` to refresh a header widget never fires on product pages | all | emitted only where a `.js-cart` with `data-refresh-url` exists | listen to `updateCart` |
| T12 | JS bound on page load stops working after variant change / filtering | all | DOM nodes replaced | delegate from `document` or re-bind on `updatedProduct` / `updateProductList` |
| T13 | `displayProductPriceBlock` output repeated | all | hook called once per `type` | filter `type` (and `hook_origin`) |
| T14 | `data-toggle="collapse"` / `$(…).modal()` dead | Hummingbird | BS5 uses `data-bs-*`; no jQuery plugins by contract, no `bootstrap` global | own JS, or two branches |
| T15 | `d-flex`, `justify-content-*`, `d-none` do nothing | Classic | Bootstrap 4 alpha.5 predates them | own CSS |
| T16 | `{$var|some_php_function}` raises a deprecation/compile error | 8.1, 9.1 | Smarty 4.3: only registered modifiers | compute in PHP; stick to the 8.1 list |
| T17 | `{$x|escape:'html'}` assumed to escape in a BO-rendered copy of the template, or double-escape feared on the front | all | PrestaShop's `escape` is a no-op for `html`/`htmlall` when auto-escape is on, a real escape when off | keep the modifier everywhere; never add `nofilter` to "fix" entities |
| T18 | `{$price|string_format:'%.2f'} {$currency.sign}` shows wrong format | all | locale formatting ignored | format in PHP |
| T19 | Hard-coded `home_default`/`large_default` missing in a custom theme → empty `src` | all | type names belong to the theme | `isset` guard + fallback |
| T20 | `$customer.is_logged` true for a guest | 1.7.8 | computed with `isLogged(true)` | also test `$customer.is_guest` |
| T21 | `{$page.meta.keywords}` notice | 9.1 | key removed | `isset` or drop it |
| T22 | Template renamed in a module update → shop shows old markup or loses styling | all | theme override path no longer matches | treat template paths and asset ids as API |
| T23 | `Theme::getDefaultTheme()` used to detect the active theme | 9.1 (fatal on 1.7.8/8.1) | method is 9.1-only and returns the install default | `$context->shop->theme->get(…)` |
| T24 | CSS written against Classic's page skeleton (`#content.page-content.card.card-block`, `section#wrapper`) | Hummingbird | same ids, different elements and classes (`main#wrapper.wrapper`, `section#content.page-content--general`) | scope everything under the module's own root class |
| T25 | `{widget name='mymod'}` left in a theme template after the module was uninstalled → page error | 1.7.8, 8.1 | `{widget}` throws when the module is missing or not a `WidgetInterface` | recommend hook positions to integrators; document that the theme line must go before uninstalling |

---

## Tips and tricks

- **Ship a Hummingbird-ready and a Classic-ready partial only for the three hot spots**: account link,
  form controls, anything with Bootstrap JS. Everything else can be one neutral template.
- **Let the theme draw the product**: assemble/present in PHP ([[front-office]] §5) and
  `{include file='catalog/_partials/productlist.tpl' products=$products}` — you inherit the theme's
  miniature, lazy images, flags, quick view and add-to-cart on every theme and version.
- **Implement `WidgetInterface`** for display blocks: integrators can place the block with
  `{widget name='mymod'}` in any template without a hook, and `{widget_block}` lets them replace the
  markup while keeping your data.
- **Expose data, not markup, for integrators**: add fields through `actionPresentProduct*` and
  `$modules.<name>`; a theme override can print them anywhere.
- **Read ids from the theme's `data-` attributes** (`data-id-product`, `data-id-product-attribute` on
  `.js-product-miniature`) and, on the product page, from the hidden input `#product_page_product_id`
  (same id in Classic and Hummingbird); the current combination id comes in the `updatedProduct`
  payload (`id_product_attribute`).
- **CSS custom properties**: Hummingbird exposes Bootstrap 5 variables (`--bs-primary`,
  `--bs-border-radius`, `--bs-body-font-family`); `color: var(--bs-primary, #24b9d7)` follows the
  theme there and falls back cleanly on Classic.
- **Test matrix that catches most theme bugs**: Classic on 1.7.8, Classic on 8.1, Hummingbird on 9.1,
  each with debug mode on (module template comments, Smarty notices), CCC on, an RTL language, a guest
  and a logged-in customer, and one variant change + one facet click + one add-to-cart.
- **Find where a hook renders** in an unknown theme: `grep -rn "hook h='displayX'" themes/<theme>/` —
  absence means the module is invisible there, whatever *Positions* says.
- **Debug mode shows the template path** of every `module:` template as HTML comments
  (`<!-- begin modules/… -->` or the theme override path): the fastest way to see whether a theme
  override is in effect.
- **Prefer `displayBeforeBodyClosingTag` + delegated JS** over injecting markup into theme-specific
  containers; it is called by every layout of every tree read here.

---

## Sources

- https://devdocs.prestashop-project.org/9/modules/core-updates/9.1/ — Hummingbird as default theme, Bootstrap 5.3.3, jQuery deprecation notice, `data-ps-*` attributes, `isCompatibleWithFramework` (9.1.5+) — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/themes/reference/javascript-events/ — event names, "available after theme.js" note — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/themes/reference/smarty-helpers/ — helper list cross-check — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/themes/concepts/asset-management/ — theme-side asset override and unregister — accessed 2026-12-23
- https://raw.githubusercontent.com/smarty-php/smarty/v4.3.1/CHANGELOG.md — PHP functions as modifiers deprecated in 4.3.0 — accessed 2026-12-23
- Core files read on the three versions: `src/Core/Addon/Theme/{Theme,ThemeManager}.php`, `src/Core/Module/{HookConfigurator,HookRepository}.php`, `src/Core/Image/ImageTypeRepository.php`, `config/smarty.config.inc.php`, `config/smartyfront.config.inc.php`, `classes/Smarty/*`, `classes/controller/FrontController.php`, `classes/assets/StylesheetManager.php`, `classes/checkout/*`, `controllers/front/{OrderDetail,GuestTracking,Cart,Product}Controller.php`, `src/Adapter/Image/ImageRetriever.php`
- Theme files read: `themes/classic/` (1.7.8.11, 8.1.6, 9.1.4) and `themes/hummingbird/` (9.1.4): `config/theme.yml`, `templates/**`, `modules/**`, `assets/css/theme.css`, `assets/js/theme.js`; `themes/core.js` of each version
- Native modules read: `ps_shoppingcart`, `ps_emailalerts`, `ps_featuredproducts`, `ps_searchbar`, `productcomments`, `blockwishlist`, `psgdpr`

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
