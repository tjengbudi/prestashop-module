# Front office: controllers, URLs, assets, AJAX, rendering

How module code runs on the shop front on PrestaShop 1.7.8, 8.1 and 9.1 with one code base:
`ModuleFrontController`, routes, CSS/JS registration, front AJAX, template rendering, presenters,
session state, notifications. Markup, themes, Smarty helpers and the `prestashop` JS event bus are in
[[theme-integration]]; hook catalogue in [[hooks-reference]]; CSRF/XSS depth in [[security]];
cache strategy in [[performance]]; checkout/payment flows in [[payment-modules]].

Evidence tags: `[core]` = read in the three source trees (file named), `[native]` = native module,
`[docs]` = documentation only.

---

## 1. How to add a page: `ModuleFrontController`

### File, class and URL rule (identical on all three) `[core] classes/Dispatcher.php`

| Item | Rule |
|---|---|
| File | `modules/<module>/controllers/front/<controller>.php` — directly in that directory (sub-directories are listed by the dispatcher but the include path has no sub-directory, so such files cannot be loaded) |
| Class | `<module><controller>ModuleFrontController` — concatenated, compared case-insensitively by PHP, so `MyModDisplayModuleFrontController` is fine |
| URL without rewriting | `index.php?fc=module&module=<module>&controller=<controller>` |
| URL with rewriting | `/<iso>/module/<module>/<controller>` (default route `module/{module}{/:controller}`) |
| Default controller | `default` when `controller` is omitted |
| Override by shop owner | `override/modules/<module>/controllers/front/<controller>.php`, class suffix `ModuleFrontControllerOverride` |

The dispatcher looks the controller up in a **lower-cased** file list but then runs
`include_once .../controllers/front/{$this->controller}.php` with the name **as typed in the URL**, after
removing every `-`. Consequences are in Traps T1–T3.

### Properties that matter

| Property | 1.7.8 | 8.1 | 9.1 | Notes |
|---|---|---|---|---|
| `public $auth = true` | yes | yes | yes | Redirects to the login page in `init()` when the visitor is not logged in |
| `public $guestAllowed` | honoured (`isLogged($this->guestAllowed)`) | declared, `@deprecated`, **ignored** by `init()` | **property removed** | With `$auth = true`, a guest account passes on 1.7.8 and is sent to login on 8.1/9.1 |
| `public $authRedirection` | appended raw: `&back=` + value | appended raw | passed through `getPageLink(..., ['back' => …])` (URL-encoded) | See T6 |
| `public $ssl` | forced to `true` in the constructor when `PS_SSL_ENABLED` | same | same | Setting it yourself is only meaningful on shops without global SSL |
| `public $php_self` | — | — | — | Leave **empty** in a module controller (T4) |
| `public $page_name` | set by the parent constructor to `module-<module>-<controller>` | same | same | Becomes `<body id="…">`, `$page.page_name`, and the layout key |
| `$display_column_left/right` | not read by core | not read | not read | 1.6 leftover; zero references in `classes/`, `controllers/`, `src/` (still set by `[native] psgdpr`, with no effect). Columns come from the theme layout — see "Layout" below |
| `protected $content_only` | yes | yes | yes | `true` skips `setMedia()`, `initHeader()`, `initFooter()`; `[native] ps_accounts` REST controllers set it (9.1 tree) |
| `protected $maintenance` | yes | yes | yes | `true` forces the maintenance page for this controller |
| `public $errors, $warning, $success, $info` | yes | yes | yes | Notification arrays, see §7 |

`[core] classes/controller/FrontController.php`, `classes/controller/ModuleFrontController.php`.
The devdocs front-controller page still lists `guestAllowed` and a `setMobileMedia()` step; neither
exists in the 9.1 source.

### Lifecycle — `Controller::run()`, same sequence on all three `[core] classes/controller/Controller.php`

```
__construct()                      module loaded from ?module=, redirect to index if inactive
init()                             SSL redirect, ob_start(), Link, cart recovery, auth redirect, geolocation,
                                   currency, cart creation, canonical redirect (only if php_self), maintenance
checkAccess()
setMedia()                         SKIPPED when $ajax (init() sets display_header=false) or content_only
postProcess()                      handle POST here
redirect() if $redirect_after
initHeader()                       skipped like setMedia()
viewAccess() -> initContent()      assigns $cart/$customer/$urls/…, then Hook displayHeader
initFooter()
$ajax ? displayAjax<Action>() or displayAjax() : display()
```

Points that are easy to get wrong:

- `setMedia()` runs **before** `postProcess()`, and `display()` reads the asset lists last. Assets
  registered in `postProcess()`/`initContent()` are still emitted; `Media::addJsDef()` too (see §3).
- `$this->context->cart` and `$this->context->currency` are created inside `FrontController::init()`.
  They do not exist in the constructor nor in the hook `actionFrontControllerInitBefore`.
  `cookie`, `customer`, `language`, `shop` and `link` already exist (`config/config.inc.php`).
- `initContent()` always executes the hook `displayHeader`, **also on AJAX requests**; `setMedia()` and
  therefore `actionFrontControllerSetMedia` do not run on AJAX. Heavy work in `hookDisplayHeader` slows
  every add-to-cart and product refresh call.
- `$this->ajax` is true when `ajax` is in GET/POST **or** the `Accept` header contains
  `application/json`. A `fetch()` that sends that header flips the controller to the AJAX branch even
  without `ajax=1`.

Hooks fired by `FrontController` itself:

| Hook | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `actionFrontControllerInitBefore`, `actionFrontControllerInitAfter` | yes | yes | yes |
| `actionFrontControllerSetMedia`, `actionFrontControllerSetVariables`, `actionBuildFrontEndObject`, `displayHeader`, `actionOutputHTMLBefore`, `overrideLayoutTemplate`, `displayMaintenance` | yes | yes | yes |
| `displayOverrideTemplate` | registered as `DisplayOverrideTemplate` | `displayOverrideTemplate` | `displayOverrideTemplate` |
| `actionFrontControllerSetVariablesBefore`, `actionFrontControllerDetectContextCountryAfter`, `actionFrontControllerInitContextCurrencyAfter` | no | no | yes (9.1.4) |
| Per-controller twins `action<Class>InitBefore/InitAfter/SetMedia/SetVariables(Before)`, `display<Class>Header`, `actionOutput<Class>HTMLBefore`, `actionBuild<Class>FrontEndObject` (`<Class>` = `get_class()` of the controller, e.g. `ProductController`) | no | no | yes (9.1.4) |

### Minimal controller, safe on all three

```php
class MyModDisplayModuleFrontController extends ModuleFrontController
{
    public $auth = false;

    public function initContent()
    {
        parent::initContent();
        $id = (int) Tools::getValue('id_thing');
        if ($id <= 0) {
            header('HTTP/1.1 404 Not Found');
            header('Status: 404 Not Found');
            $this->setTemplate('errors/404');   // theme template, see below
            return;
        }
        $this->context->smarty->assign(array('thing_id' => $id));
        $this->setTemplate('module:mymod/views/templates/front/display.tpl');
    }

    protected function getBreadcrumbLinks()
    {
        $breadcrumb = parent::getBreadcrumbLinks();
        $breadcrumb['links'][] = array(
            'title' => $this->trans('Things', array(), 'Modules.Mymod.Shop'),
            'url' => $this->context->link->getModuleLink('mymod', 'display'),
        );
        return $breadcrumb;
    }

    public function getTemplateVarPage()
    {
        $page = parent::getTemplateVarPage();
        $page['meta']['title'] = $this->trans('Things', array(), 'Modules.Mymod.Shop');
        $page['meta']['robots'] = 'noindex';
        return $page;
    }

    public function getCanonicalURL()
    {
        return $this->context->link->getModuleLink('mymod', 'display');
    }
}
```

Keep overridden methods **untyped** (no parameter types, no return types). Core 9.1 added types to some
signatures (`canonicalRedirection(string $canonical_url = '')`, `updateQueryString(?array …)`), core
1.7.8/8.1 has none; an untyped child is valid against both, a typed child is not.

### `setTemplate()` `[core] classes/controller/ModuleFrontController.php`, `classes/Smarty/SmartyResourceModule.php`

- Identical on the three versions: a string starting with `module:` is used as is; anything else goes to
  the theme template finder (`errors/404`, `customer/page`, …) and throws
  `PrestaShopException('No template found for …')` when the theme has no such file.
- The 1.6 form `setTemplate('display.tpl')` therefore fails on all three.
- `module:<module>/<path>` is resolved in this order: `themes/<theme>/modules/<module>/<path>`, parent
  theme `modules/<module>/<path>`, then `modules/<module>/<path>`. The path after the module name is
  free; `views/templates/front/` is a convention, not a requirement.
- The template must start with `{extends file='page.tpl'}` (or `customer/page.tpl`) to get the theme
  chrome; available blocks are in [[theme-integration]].

### Layout (columns) selection `[core] FrontController::getLayout()`, `src/Core/Addon/Theme/Theme.php`

- Key used: `$this->php_self`, else `getPageName()` = `module-<module>-<controller>`.
- Value: `theme_settings.layouts[<key>]` from the theme configuration, else
  `theme_settings.default_layout` (`layout-full-width` in Classic and Hummingbird).
- The merchant sets it in *Design › Theme & Logo › Choose layouts*; the page is listed there only when it
  has a row in `ps_meta`, which `Module::install()` creates for every name in
  `public $controllers = array('display');` (`Module::installControllers()`, page
  `module-<module>-<controller>`). The same row gives the page a translatable title, meta description
  and friendly URL in *SEO & URLs*.
- A module can force a layout with the hook `overrideLayoutTemplate`: return a template path such as
  `layouts/layout-full-width.tpl`. The `default_layout` parameter is a relative path
  (`layouts/layout-x.tpl`) on 1.7.8 and a bare name (`layout-x`) on 8.1/9.1; `entity` is the key above.
- `?content_only=1` switches any front page to `layouts/layout-content-only.tpl` (no header/footer).

### Meta, canonical, breadcrumb

- `$page.meta.title/description` come from `Meta::getMetaTags($idLang, $page_name)` (the `ps_meta`
  row). Override `getTemplateVarPage()` to set them per record. `$page.meta.keywords` exists on 1.7.8
  and 8.1 and is gone in 9.1.
- `<link rel="canonical">` is printed by both themes only when `$page.canonical` is non-empty, and the
  base `getCanonicalURL()` returns nothing — a module page has no canonical tag unless you override it.
- `addMyAccountToBreadcrumb()` exists on all three (`[native] ps_emailalerts`, `psgdpr` use it).

### 404, redirects

- 404 inside your controller: send the two headers and `setTemplate('errors/404')` as above (core's own
  pattern in `ProductController`). `$this->redirect_after = '404'; $this->redirect();` also exists
  (`CmsController`) but issues a redirect instead of answering 404 on the requested URL.
- `Tools::redirect($url)`: only strings matching `^https?://` are used verbatim (on 1.7.8 the test is
  "contains `http://` or `https://` anywhere"). Everything else is treated as a **page name** and
  rewritten through `Link::getPageLink()`. Always pass an absolute URL from `getModuleLink()` /
  `getPageLink()`; never a path, never a protocol-relative `//host/…` URL (that is what
  `{url entity=…}` produces by default).
- `Tools::redirectLink()` is gone in 9.1; `Tools::getCurrentUrl()` does not exist on 1.7.8.

---

## 2. How to build and read URLs

### `Link::getModuleLink()` — same signature on all three `[core] classes/Link.php`

```php
$url = $this->context->link->getModuleLink(
    'mymod',            // module
    'display',          // controller, default 'default'
    array('id_thing' => 3),   // params
    true,               // ssl (null = shop default)
    null,               // id_lang (null = current)
    null,               // id_shop
    false               // relativeProtocol
);
```

If a route named `module-<module>-<controller>` exists (from `ps_meta` friendly URL or from
`moduleRoutes`), the link is built from that route; otherwise from the generic `module` route with the
extra params as query string. In Smarty: `{url entity='module' name='mymod' controller='display'
params=['id_thing' => 3]}` (works on all three; default is protocol-relative).

### Friendly URLs, level 1: `ps_meta`

Declare `public $controllers = array('display');` in the module class. The merchant can then set
`url_rewrite` per language in *SEO & URLs*; core registers it as a static route with no parameters.
Enough for list/landing pages.

### Friendly URLs, level 2: hook `moduleRoutes` `[core] Dispatcher::loadRoutes()`

```php
public function hookModuleRoutes($params)
{
    return array(
        'module-mymod-display' => array(          // name it module-<module>-<controller>
            'controller' => 'display',
            'rule' => 'things/{id_thing}-{rewrite}',
            'keywords' => array(
                'id_thing' => array('regexp' => '[0-9]+', 'param' => 'id_thing'),
                'rewrite' => array('regexp' => '[_a-zA-Z0-9-]*', 'param' => 'rewrite'),
            ),
            'params' => array('fc' => 'module', 'module' => 'mymod'),
        ),
    );
}
```

Rules verified in the dispatcher:

- All four keys `controller`, `rule`, `keywords`, `params` must be present, otherwise the route is
  **silently dropped**.
- The route name must be exactly `module-<module>-<controller>` for `getModuleLink()` to use it.
- A keyword with `'param'` is **required**: `getModuleLink('mymod', 'display')` without `id_thing`
  throws `PrestaShopException: Dispatcher::createUrl() miss required parameter`. Keep the keyword name
  equal to its `param` name, because link params are matched by keyword name.
- Matched values are written to `$_GET`, so read them with `Tools::getValue('id_thing')`.
- Routes are tried in insertion order and the first match wins: core defaults first (`upload/{file}`,
  category `{id}-{rewrite}`, `supplier/…`, `brand/…`, `content/…`, `module/…`, product
  `{id}{-:id_product_attribute}-{rewrite}….html`), then module routes, then `ps_meta` routes. A module
  rule such as `{id}-{slug}` is shadowed by the category rule; always start with a static, unique
  prefix. Reusing a core route id (e.g. `product_rule`) merges into and overrides the core route.
- The rule is the same for every language. Per-language routes need the hook `actionAfterLoadRoutes`
  (`['dispatcher' => $dispatcher, 'id_shop' => …]`, then `$dispatcher->addRoute(...)`), which exists on
  8.1 and 9.1 but **not on 1.7.8**.
- The hook runs from the dispatcher, before any controller exists: no cart, no front container, and
  `Module::get()` cannot resolve services there.
- With friendly URLs disabled the route still exists and links fall back to
  `index.php?fc=module&module=…&controller=…&id_thing=…`.

### Reading parameters `[core] classes/Tools.php`

- `Tools::getValue($key, $default = false)`: `$_POST` wins over `$_GET`; NUL bytes are stripped;
  the result is a **string or an array**, never cast. Cast yourself: `(int) Tools::getValue('id')`.
- `Tools::getIsset($key)`, `Tools::isSubmit($key)` (also matches `<key>_x`/`<key>_y` image buttons),
  `Tools::getAllValues()` (`$_POST + $_GET`).
- A JSON request body is not in `$_POST`: read `file_get_contents('php://input')` and `json_decode` it.
- Never trust `id_lang`, `id_shop`, `id_customer` from the request; take them from the context.

---

## 3. How to load CSS and JS

### API `[core] FrontController::registerStylesheet/registerJavascript`, `classes/assets/*`

```php
$this->context->controller->registerStylesheet(
    'modules-mymod-front',
    'modules/' . $this->name . '/views/css/front.css',
    array('media' => 'all', 'priority' => 150)
);
$this->context->controller->registerJavascript(
    'modules-mymod-front',
    'modules/' . $this->name . '/views/js/front.js',
    array('position' => 'bottom', 'priority' => 150)
);
```

| Option | Applies to | Values / default | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|---|---|
| `priority` | both | int, default 50, lower = earlier; ties keep registration order | yes | yes | yes |
| `media` | CSS | one of `all, braille, embossed, handheld, print, projection, screen, speech, tty, tv`; anything else (a media query) silently becomes `all` | yes | yes | yes |
| `position` | JS | `head` or `bottom` (default); other values become `bottom` | yes | yes | yes |
| `attributes` | JS | the single string `'async'` or `'defer'`; anything else is dropped | yes | yes | yes |
| `inline` | both | `true` inlines the file content | yes | yes | yes |
| `server` | both | `'local'` (default) or `'remote'` (the "path" is then a full URL, used verbatim) | yes | yes | yes |
| `version` | both | string appended as `?<version>` | **ignored** | yes | yes |
| `needRtl` | CSS | default `true`: with an RTL language, `x_rtl.css` next to `x.css` is loaded instead | always on | yes | yes |

Core priorities: `corejs` 0, `theme-main` 50, `theme-rtl` 900, `theme-custom` 1000. Native modules mostly
use 150.

Path resolution for local assets: the relative path is tried under the active theme directory, then
the parent theme, then the shop root. So `themes/<theme>/modules/mymod/views/css/front.css`
overrides the module file, and **a path that does not resolve registers nothing, without any error**.

### Where to call

| Situation | Place |
|---|---|
| Module without its own page | hook `actionFrontControllerSetMedia` (use `$this->context->controller`) |
| Module front controller | override `setMedia()`, call `parent::setMedia()` first, then `$this->registerStylesheet(...)` |
| Legacy code in `hookDisplayHeader` | still works (the lists are read in `display()`), but the hook also runs on AJAX requests |
| Inside a display hook that the **template** executes with `{hook h=…}` (`displayFooter`, `displayTop`, `displayNav1` …) | no effect: the asset lists were handed to Smarty before the template started rendering |

`addCSS()/addJS()` on a front controller still exist on all three and forward to the register methods
with a `sha1` id and priority 80, but only for paths they can map; prefer the register methods.

### Passing data to JS: `Media::addJsDef()` `[core] classes/Media.php`, theme `_partials/javascript.tpl`

`Media::addJsDef(array('mymod_ajax_url' => $url));` prints `var mymod_ajax_url = "…";` in the
`<head>` (JSON-encoded) in Classic and Hummingbird. The array is snapshotted in
`FrontController::display()`, so calls made from hooks that the **template** executes while rendering
(`displayFooter`, `displayTop`, `displayNav*`, `displayProductAdditionalInfo` …) are lost. Call it from
`actionFrontControllerSetMedia`, `displayHeader`, or the controller.

Alternative that also gives a Smarty variable: return an array from
`hookActionFrontControllerSetVariables`; it becomes `$modules.<modulename>` in every template and
`prestashop.modules.<modulename>` in JS (all three versions). It is public page source — no secrets.

### CCC (Combine, Compress, Cache) effects `[core] classes/assets/CccReducer.php`

- Only **local** files are bundled: CSS with `media = all`, JS without `async`/`defer`. Remote and
  inline assets stay separate.
- The bundle is inserted **before** the remaining external files of the same position, so a
  `server => remote` script now loads after the bundle regardless of its priority.
- The bundle file name is a hash of the **list of paths** plus `PS_CCCCSS_VERSION`/`PS_CCCJS_VERSION`,
  not of the content. Shipping a changed `front.js` in a module upgrade does not change the bundle name:
  the old bundle keeps being served until the merchant clears the cache (which bumps those counters via
  `Media::clearCache()`). In an upgrade script, call `Media::clearCache()` when front assets changed.
- The `version` option is not part of the bundle name.
- The bundle is written to another directory than your file (the theme's `assets/cache/`); test
  relative `url(...)` references (fonts, images) with CCC on.

### Cache busting per version

| Technique | 1.7.8 | 8.1 | 9.1 | CCC-compatible |
|---|---|---|---|---|
| `'version' => $this->version` | ignored | yes | yes | lost inside the bundle |
| `'server' => 'remote'` + `$this->getPathUri() . 'views/js/x.js?v=' . $this->version` (`[native] ps_checkout`) | yes | yes | yes | file is excluded from CCC |
| File name carries the version (`front-1.2.0.js`) | yes | yes | yes | yes |

### Load only where needed

```php
public function hookActionFrontControllerSetMedia()
{
    $controller = $this->context->controller;
    if (!($controller instanceof ProductController)) {   // or: $controller->php_self !== 'product'
        return;
    }
    // register here
}
```

`php_self` values of core pages: `index`, `product`, `category`, `cart`, `order`,
`order-confirmation`, `my-account`, `search`, `cms`, … For module pages test
`$controller->page_name === 'module-mymod-display'` or `$controller instanceof ModuleFrontController
&& $controller->module->name === $this->name`. A hook-based widget that may appear on any page (footer,
header) needs its assets everywhere.

---

## 4. How to do front AJAX

### Pattern that works on all three

Request: `getModuleLink('mymod', 'ajax')` with `ajax=1&action=doThing` (GET or POST).

```php
class MyModAjaxModuleFrontController extends ModuleFrontController
{
    public function displayAjaxDoThing()
    {
        if (!$this->isTokenValid()) {                    // see "Token" below
            header('HTTP/1.1 403 Forbidden');
            $this->respond(array('success' => false));
            return;
        }
        $this->context->smarty->assign(array('items' => array()));
        $this->respond(array(
            'success' => true,
            'html' => $this->context->smarty->fetch('module:mymod/views/templates/front/_items.tpl'),
        ));
    }

    protected function respond(array $payload)
    {
        header('Content-Type: application/json; charset=utf-8');
        $this->ajaxRender(json_encode($payload));
    }
}
```

- Dispatch rule: `displayAjax` + camel-cased `action` (`do-thing`, `do_thing`, `doThing` all reach
  `displayAjaxDoThing`), else `displayAjax()` if it exists, else nothing is printed.
- `init()`, `postProcess()` and `initContent()` still run on AJAX; `initContent()` presents the cart and
  fires `displayHeader`. For a hot endpoint, answer in `postProcess()` and `exit;`, or override
  `initContent()` so it does not call the parent when `$this->ajax` is true.
- `FrontController::init()` opens an output buffer. Core's own JSON endpoints call `ob_end_clean()`
  before printing; do the same if a hook may have echoed something.

| Helper (`protected`, on `Controller`) | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `ajaxRender($value)` — echoes, sends `Cache-Control: no-store`, fires `actionAjaxDie<Class><Method>Before` | yes | yes | yes (also sends `X-Robots-Tag: noindex, nofollow`) |
| `ajaxDie($value)` — `ajaxRender()` + `exit` | yes (deprecated since 1.7.5) | yes | **removed** → fatal "Call to undefined method" |
| `Tools::jsonEncode()` | yes | removed | removed |

Portable replacement for `ajaxDie`: `$this->ajaxRender($json); exit;` or simply return.

### Token `[core] Tools::getToken()`, `FrontController::isTokenValid()`

- Template/JS side: `$static_token` (= `Tools::getToken(false)`) and `$token` (page-bound) are Smarty
  variables on every page; in JS `prestashop.static_token`, `prestashop.token`.
- Server side: `$this->isTokenValid()` compares the `token` request value with
  `Tools::getToken(false)` and returns `true` unconditionally when `PS_TOKEN_ENABLE` is off.
- The token is `hash(customer id . customer password hash . page)`. For a visitor who is **not logged
  in** both inputs are empty, so every anonymous visitor of the shop gets the **same** token. It stops
  cross-site requests against logged-in customers; it is not a per-session secret and gives no
  protection for guest actions. Core's own `CartController` only enforces it for logged-in customers.
  For guest-sensitive actions use your own nonce (stored in the cookie or a module table) and rate
  limiting — see [[security]].
- Ownership checks are separate from the token: always verify that the addressed record belongs to
  `$this->context->customer->id` / `$this->context->cart->id`.

### Returning rendered HTML

`$this->context->smarty->fetch('module:mymod/…tpl')` in a controller, `$this->fetch('module:…')` in the
module class. `FrontController::render($template, $params)` (protected) only finds **theme** templates.
In debug mode every `module:` and `parent:` template is wrapped in
`<!-- begin … -->`/`<!-- end … -->` comments (T10).

### Core cart endpoints a module can reuse `[core] controllers/front/CartController.php`

All on `$urls.pages.cart` (`prestashop.urls.pages.cart`), POST, with `ajax=1`:

| Purpose | Parameters | Response |
|---|---|---|
| Add | `add=1&action=update&id_product=&id_product_attribute=&id_customization=&qty=&token=` | JSON `success, id_product, id_product_attribute, id_customization, quantity, cart, errors` or `hasError, errors` |
| Change quantity | `update=1&action=update&op=up` or `op=down` `&qty=` + ids + token | same |
| Remove | `delete=1&action=update` + ids + token | same |
| Voucher | `addDiscount=1&discount_name=` / `deleteDiscount=<id_cart_rule>` + `action=update` | same |
| Re-render cart blocks | `action=refresh` | JSON of HTML fragments (`cart_detailed`, `cart_summary_totals`, `cart_voucher`, …) |

After a successful call emit `prestashop.emit('updateCart', {reason: {...}, resp: json})` so the theme
and `ps_shoppingcart` refresh — payload contract in [[theme-integration]]. Other core AJAX actions:
product `action=refresh` / `action=quickview` on the product URL, `order` `action=selectDeliveryOption`,
and `action=checkCartStillOrderable` (8.1+).

---

## 5. How to render output

### From the module class (hooks) — all three `[core] classes/module/Module.php`

- `$this->display(__FILE__, 'views/templates/hook/x.tpl')` — resolves theme overrides at
  `themes/<theme>/modules/<module>/views/templates/hook/x.tpl` (also `…/<module>/x.tpl` and the parent
  theme) and returns the text "No template found for module …" instead of throwing when missing.
- `$this->fetch('module:<module>/views/templates/hook/x.tpl')` — same override chain through the
  `module:` resource; what current native modules use.
- Assign with `$this->smarty->assign()` (module-scoped data object) or `$this->context->smarty->assign()`.

### Smarty cache in modules

```php
$tpl = 'module:mymod/views/templates/hook/block.tpl';
$cacheId = $this->getCacheId('mymod_block');           // protected; adds shop/group/lang/currency/country
if (!$this->isCached($tpl, $cacheId)) {
    $this->smarty->assign($this->getWidgetVariables($hookName, $configuration));
}
return $this->fetch($tpl, $cacheId);
```

- Works only when the merchant enabled *Performance › Cache* (`PS_SMARTY_CACHE`); otherwise
  `isCached()` is always false and the code still works.
- `getCacheId()` varies by SSL, shop (multistore), customer group, language (if several), currency (if
  several) and country. Anything else the output depends on (product id, page, logged-in state, hook
  name) must be appended by you: `$cacheId . '|' . (int) $idProduct`.
- Invalidate with `$this->_clearCache($tpl)` or `$this->_clearCache('*')` (all templates of the group
  whose first cache-id segment is the module name) after configuration saves and in the object hooks the
  content depends on (`actionProductUpdate`, `actionObjectCategoryUpdateAfter`, …). `[native]
  ps_customtext`, `ps_linklist`.
- Never cache output containing customer data, cart content, tokens or prices that depend on specific
  price rules by customer.
- Do not count on time-based expiry: a missing invalidation shows as a stale block until the merchant
  clears the cache.
- Smarty version: 3.1 on 1.7.8, 4.3 on 8.1 and 9.1 `[docs: composer.json at each tag]`.

### Products ready for the theme's miniature template

Class names and constructor are the same on all three; only bulk assembly differs.

```php
use PrestaShop\PrestaShop\Adapter\Image\ImageRetriever;
use PrestaShop\PrestaShop\Adapter\Presenter\Product\ProductListingPresenter;
use PrestaShop\PrestaShop\Adapter\Product\PriceFormatter;
use PrestaShop\PrestaShop\Adapter\Product\ProductColorsRetriever;

/** @param array $rows rows containing at least id_product */
protected function presentProducts(array $rows)
{
    $context = $this->context;
    $assembler = new ProductAssembler($context);
    $settings = (new ProductPresenterFactory($context))->getPresentationSettings();
    $presenter = new ProductListingPresenter(
        new ImageRetriever($context->link),
        $context->link,
        new PriceFormatter(),
        new ProductColorsRetriever(),
        $context->getTranslator()
    );
    $bulk = method_exists($assembler, 'assembleProducts');    // 8.1 and 9.1
    if ($bulk) {
        $rows = $assembler->assembleProducts($rows);          // one query for all rows
    }
    $out = array();
    foreach ($rows as $row) {
        $out[] = $presenter->present(
            $settings,
            $bulk ? $row : $assembler->assembleProduct($row), // 1.7.8: one query per product
            $context->language
        );
    }
    return $out;
}
```

Then in the template: `{include file='catalog/_partials/productlist.tpl' products=$products}` (exists
in Classic on all three and in Hummingbird) or loop over
`catalog/_partials/miniatures/product.tpl`. `[native] ps_featuredproducts` uses exactly this shape.

| Fact | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `ProductAssembler::assembleProduct(array)` | yes | yes | yes |
| `ProductAssembler::assembleProducts(array)` | **no** | yes | yes |
| `PrestaShop\PrestaShop\Adapter\Presenter\Product\ProductListingPresenter` / `ProductPresenter` | yes | yes | yes |
| `PrestaShop\PrestaShop\Core\Product\ProductListingPresenter` (old namespace) | yes | yes | **removed** |
| `ProductPresenterFactory::getPresenter()` | returns the listing presenter only when the current controller is a `ProductListingFrontController`; from a hook on other pages you get the heavier detail presenter — build the listing presenter yourself as above |
| Image entry `bySize.<type>.sources` (`jpg`/`webp`/`avif` URLs) | no | yes (extra formats behind the `multiple_image_format` feature flag) | yes (formats from `PS_IMAGE_FORMAT`) |

The assembler does not check that the product exists, is active or visible: an unknown `id_product` is
passed through unchanged and then fails in `Product::getProductProperties()`. Select ids with your own
`active`/visibility/shop conditions first.

### Lazy arrays: read and extend safely `[core] src/Adapter/Presenter/AbstractLazyArray.php`

`present()` returns a `ProductListingLazyArray`/`ProductLazyArray`: an `ArrayAccess` + `Iterator` +
`JsonSerializable` object, not an array.

- Read with `$p['price']`, `$p['url']`, `{$product.price}`; values are computed on first access.
- `is_array($p)` is false; `array_merge($p, …)` and `array_key_exists('x', $p)` raise a `TypeError` on
  PHP 8. Use `isset($p['x'])`.
- Adding a **new** key is fine: `$p['mymod_badge'] = 'x';`. Overwriting a key that is backed by a
  presenter method throws `RuntimeException` (“already defined by a method”); force it with
  `$p->offsetSet('key', $value, true)`.
- `json_encode($p)` and `foreach` evaluate **every** lazy field (prices, images, stock …) — expensive;
  pick the fields you need instead.
- To enrich products presented by core, use the hooks `actionPresentProduct` and
  `actionPresentProductListing` (`['presentedProduct' => &$lazyArray]`, all three versions) and
  `actionProductFlagsModifier` (`['flags' => &$flags, 'product' => $row]`). 9.1 adds
  `actionPresentCartProduct`, `actionPresentCategory`, `actionPresentManufacturer`,
  `actionPresentStore`, `actionPresentSupplier`, `actionPresentObject`; `actionPresentCart`,
  `actionPresentOrder`, `actionPresentOrderReturn`, `actionPresentModule` exist on all three.

### Prices

| API | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `Tools::displayPrice()`, `Tools::displayNumber()` | deprecated | deprecated | **removed** |
| `$this->context->getCurrentLocale()->formatPrice($amount, $currency->iso_code)` | yes | yes | yes (typed args) |
| `Tools::getContextLocale($context)->formatPrice(...)` (builds the locale when the context has none yet) | yes | yes | yes |
| `(new PriceFormatter())->format($amount)` / `->convertAndFormat($amount)` | yes | yes | yes |

`Context::getCurrentLocale()` is filled in `Controller::init()`; in code that can run earlier (cron,
CLI, `moduleRoutes`) use `Tools::getContextLocale()`. Format in PHP and pass the string to the
template; there is no front Smarty price function. Presented products already carry formatted
`price`, `regular_price`, `discount_amount_to_display` next to numeric `price_amount`.

---

## 6. Customer and session state

- `$this->context->customer->isLogged()` — true only for a registered, logged-in customer with a live
  session. `isLogged(true)` also accepts guest accounts. `$customer->is_guest`, `isGuest()`.
- Smarty/JS flag `$customer.is_logged` / `prestashop.customer.is_logged`: computed with
  `isLogged(true)` on **1.7.8** (guests count as logged) and `isLogged()` on 8.1/9.1. Combine with
  `$customer.is_guest` when the distinction matters.
- JS `prestashop.customer` is filtered to `addresses, ape, birthday, company, email, firstname, gender,
  is_logged, lastname, newsletter, optin, siret, website` — **no id**. Pass ids yourself if needed.
- `$this->context->cookie`: `id_customer`, `id_guest`, `id_cart`, `id_lang`, `id_currency`,
  `iso_code_country`. Own values: `$cookie->mymod_x = 'v';` — scalars only, no `|` or `¤` in key or
  value (exception), whole cookie limited to 4096 bytes (8.1/9.1 throw `PrestaShopException` beyond
  that). Written automatically at the end of the request unless headers were already sent.
- `$this->context->cart` always exists after `init()` but has **no id** until the first product is
  added; do not store `(int) $cart->id` for an empty cart.
- `FrontController::getCurrentCustomerGroups()`, `Group::getCurrent()` for group-dependent output.

---

## 7. Forms, CSRF and notifications

```php
public function postProcess()
{
    if (!Tools::isSubmit('submitMymod')) {
        return;
    }
    if (!$this->isTokenValid()) {
        $this->errors[] = $this->trans('Invalid token.', array(), 'Modules.Mymod.Shop');
        return;
    }
    $name = trim((string) Tools::getValue('name'));
    if ($name === '' || !Validate::isGenericName($name)) {
        $this->errors[] = $this->trans('Invalid name.', array(), 'Modules.Mymod.Shop');
        return;                       // falls through to display(): form is re-rendered with errors
    }
    // ... save ...
    $this->success[] = $this->trans('Saved.', array(), 'Modules.Mymod.Shop');
    $this->redirectWithNotifications($this->context->link->getModuleLink('mymod', 'display'));
}
```

Template: `<input type="hidden" name="token" value="{$static_token}">` and
`action="{url entity='module' name='mymod' controller='display'}"`.

- `$this->errors`, `$this->warning`, `$this->success`, `$this->info` are rendered by the theme's
  `_partials/notifications.tpl` (inside the layout block `notifications`) on all three versions.
- `redirectWithNotifications($url)` stores the four arrays in `$_SESSION['notifications']` and calls
  `Tools::redirect()` with the same arguments; the next front page merges and clears them. It starts a
  PHP session if none is active.
- Both themes print each notification with `nofilter`. Escape anything user-supplied before putting it
  into these arrays (`Tools::safeOutput($value)` / `htmlspecialchars`), otherwise it is stored XSS.
- For customer-area forms extend `customer/page.tpl` and set `public $auth = true;`.

---

## 8. Shop state a front module must respect

| State | How core handles it | What a module must do |
|---|---|---|
| Maintenance (`PS_SHOP_ENABLE` = 0) | `init()` answers **503** for every front controller, module ones included, unless the client IP is in `PS_MAINTENANCE_IP`; 8.1/9.1 also let a logged-in employee through when `PS_MAINTENANCE_ALLOW_ADMINS` is on (`Tools::isAllowedToBypassMaintenance()` is 9.1 only) | Webhooks/cron/IPN endpoints implemented as front controllers must override `protected function displayMaintenancePage() {}` |
| Restricted country (geolocation) | `init()` answers **403** via `displayRestrictedCountryPage()` | same endpoints: override it empty too |
| SSL / canonical redirects | `sslRedirection()` 301s GET requests to the right scheme | server-to-server endpoints: override `sslRedirection()` and `canonicalRedirection($canonical_url = '')` empty (`[native] ps_checkout` webhook controllers) |
| Catalog mode | `Configuration::isCatalogMode()` (all three) is true for `PS_CATALOG_MODE`, for groups without price display, and for geolocation "catalog only" | hide add-to-cart/checkout UI; in templates `$configuration.is_catalog` |
| Prices hidden for the group | `Configuration::showPrices()`; `$configuration.show_prices`; presented products carry `show_price` | never print a price when false |
| Module disabled | `ModuleFrontController::__construct()` redirects to the home page | nothing; but cron URLs then return a 302 |
| Bots | `CartController::updateCart()` skips cart changes when `Connection::isBot()` on 8.1/9.1 (the method exists on 1.7.8 too, the check does not) | do the same before creating carts/guests from your endpoints |

---

## 9. Service container on the front

| Access | 1.7.8 | 8.1 | 9.1 |
|---|---|---|---|
| `$controller->get('id')`, `$controller->getContainer()` (public, on `Controller`) | legacy **front** container | same | same by default; the Symfony `FrontKernel` container is used only when the environment variable `PS_FF_FRONT_CONTAINER_V2` is on `[docs: index.php at tag 9.1.4]` |
| Built by | `ContainerBuilder::getContainer('front', _PS_MODE_DEV_)` | same | same (`FRONT_LEGACY_CONTEXT`) |
| Available after | `Controller::init()` | same | same |
| `SymfonyContainer::getInstance()` on the front | `null` (no kernel) | `null` | `null` unless the flag above is on |
| `$module->get('id')` from a front hook | uses `ContainerFinder`: context container → controller container → Symfony container; returns **`false`** if none | same | returns **`null`** if none; signature is `get(string $serviceName): ?object` |
| Module services loaded | only `modules/<m>/config/front/services.yml` | same | same |
| Core services present | `config/services/front/services_*.yml` + `config/services/common.yml` (about fifteen ids: `hashing`, the `prestashop.core.filter.front_end_object.*` filters, module repository, translator loader) plus Doctrine (`doctrine.orm.default_entity_manager`, loaded by `DoctrineBuilderExtension`) | same | same + `request_stack`, hook module filter |

Consequences:

- A service declared only in the module's `config/services.yml` or `config/admin/services.yml` does not
  exist on the front. Put shared definitions in a `config/common.yml` and import it from both
  `config/admin/services.yml` and `config/front/services.yml` (`[native] productcomments`).
- Back-office services (`prestashop.core.*.command_bus`, `router`, `twig`, form builders, grid
  factories) are **not** in the front container on any version.
- Services are private by default from Symfony 4 (8.1) on: add `public: true` to anything fetched with
  `->get()`.
- Before `init()` (constructor, `moduleRoutes`, `actionDispatcherBefore`,
  `actionFrontControllerInitBefore`) there is no front container; `Module::get()` returns
  `false`/`null` there. Details and the portable accessor library in [[services-di]].

---

## 10. What is new in 9 for the front

- No new core front controller files between 8.1.6 and 9.1.4 (8.1 added `RegistrationController` over
  1.7.8). The default route list is unchanged except `layered_rule`, which exists only on 1.7.8.
- No Symfony routes for the front: `PrestaShopBundle/Controller` holds only `Admin` and `Api`.
  `ModuleFrontController` remains the way to add a front page on all three.
- New per-controller hook twins and three new `actionFrontController…` hooks (table in §1).
- `ajaxDie()`, `Tools::displayPrice()`, `Tools::displayNumber()`, `Tools::redirectLink()`,
  `Tools::link_rewrite()`, `$guestAllowed`, `$page.meta.keywords` and the old presenter namespace are
  gone. See [[breaking-changes-9]].

---

## Traps

| # | What breaks | Where | Why | Safe pattern |
|---|---|---|---|---|
| T1 | Controller file with upper-case letters (`MyPage.php`) fails for `?controller=mypage` (include of a missing file) | all, case-sensitive file systems | lookup is lower-cased, `include_once` uses the URL spelling | lower-case file names; if you keep mixed case (`[native] ps_checkout` `DispatchWebHook.php`) every link must use the exact file spelling |
| T2 | File name ending in `controller.php` (`apicontroller.php`) is unreachable | all | the list key strips `controller.php` (→ `api`) but the include then looks for `api.php` | never end a front controller file name with `controller` |
| T3 | Dash in the file name (`my-page.php`) is unreachable | all | every `-` is removed from the controller name | letters, digits, underscore only |
| T4 | Setting `$this->php_self` in a module controller causes a redirect loop / 404 | all, when canonical redirects are enabled (default) | `init()` redirects to `getPageLink($php_self)` | leave `php_self` empty; use `page_name` |
| T5 | A controller named `payment` redirects to checkout step 1 | all | `ModuleFrontController::initContent()` applies the minimum-purchase check when `controller=payment` | fine for payment modules, avoid the name elsewhere |
| T6 | `$authRedirection` with a query string loses everything after the first `&` on 1.7.8/8.1 | 1.7.8, 8.1 | value is concatenated unencoded | skip `$auth`; in `init()` do `Tools::redirect($link->getPageLink('authentication', true, null, array('back' => $url)))` when `!isLogged()` (array form is encoded on all three) |
| T7 | `$auth = true` lets guest accounts in on 1.7.8 but not on 8.1/9.1 | cross-version | `$guestAllowed` semantics removed | decide explicitly with `isLogged()` / `isLogged(true)` in your own check |
| T8 | `registerStylesheet('x', $this->_path . 'views/css/x.css')` loads nothing on a shop installed in a sub-directory | all | `_path` already contains the base URI; the path is resolved relative to the shop root and a miss is silent | `'modules/' . $this->name . '/views/css/x.css'` |
| T9 | `'inline' => true` CSS arrives with `&gt;` and `&quot;` | all, Classic and Hummingbird | `_partials/stylesheets.tpl` prints `{$stylesheet.content}` without `nofilter` (inline JS is printed with `nofilter`) | do not inline CSS that contains `>`, quotes or `&`; link the file |
| T10 | JSON/CSV/text produced from a `module:` template is corrupted in debug mode only | all | the resource wraps the source in `<!-- begin … -->` HTML comments when `_PS_MODE_DEV_` | build non-HTML payloads in PHP; render only HTML fragments from `module:` templates |
| T11 | `prestashop.on is not a function` | 8.1, 9.1 | since 8, `core.js` no longer ships the event emitter; the theme's `theme.js` (priority 50) installs it. 1.7.8 `core.js` had it | register module JS at `bottom` with priority > 50 and attach listeners inside `DOMContentLoaded` — see [[theme-integration]] |
| T12 | Module JS updated, browsers still run the old code | all with CCC on | bundle name does not depend on file content | `Media::clearCache()` in the upgrade script, or version in the file name |
| T13 | `Tools::redirect('/some/path')` or a `//host/…` URL lands on a wrong page | all | non-`http(s)://` input is treated as a page name | absolute URLs only |
| T14 | Webhook/cron front controller returns 503/403/301 | all | maintenance, geolocation and SSL logic run in `init()` | override the four protected methods (§8) |
| T15 | `$params['cart']`/`$this->context->cart` is null in `actionFrontControllerInitBefore` or the constructor | all | cart is created later in `init()` | use `actionFrontControllerInitAfter` or later |
| T16 | Notification text shows raw HTML injection | all | themes print notifications with `nofilter` | escape user input before `$this->errors[] = …` |
| T17 | `Media::addJsDef()` from a footer/product hook never reaches the page | all | definitions are snapshotted before the template renders | call it in `actionFrontControllerSetMedia`/`displayHeader`, or print a `data-` attribute in your template |
| T18 | Anonymous CSRF "protection" with `static_token` | all | token is identical for all non-logged visitors | own nonce + ownership checks |
| T19 | `getModuleLink()` throws after adding a `moduleRoutes` rule | all | a required keyword is missing from the params | every caller must pass all keywords; keep optional values out of the rule and in the query string |
| T20 | Fatal on 9 in an old AJAX controller | 9.1 | `$this->ajaxDie()` and `Tools::jsonEncode()` removed | `ajaxRender()` + `json_encode()` |
| T21 | Service not found on the front although it works in the back office | all | only `config/front/services.yml` is loaded | declare front services there, `public: true` |
| T22 | Product list from a hook is slow on 1.7.8 | 1.7.8 | no bulk assembler: one query set per product | cap the list size and cache the rendered block |

---

## Tips and tricks

- **One hook, two outputs:** `hookActionFrontControllerSetVariables` returning an array feeds both
  `{$modules.mymod.key}` and `prestashop.modules.mymod.key` on all three versions — no `addJsDef`, no
  timing problem.
- **Know which page you are on** without string parsing: `$this->context->controller instanceof
  ProductController` / `CategoryController` / `OrderController`; for listings
  `instanceof ProductListingFrontController` covers category, search, brands, new products, prices-drop.
- **Body class hook-up:** `$page.body_classes` is an array of `class => bool`; add your own in
  `getTemplateVarPage()` (`$page['body_classes']['mymod-page'] = true;`) instead of injecting JS.
  Core adds `page-customer-account` there for account pages on 8.1/9.1.
- **Account pages:** extend `customer/page.tpl`, add `addMyAccountToBreadcrumb()`, and add the link via
  `displayCustomerAccount` (markup differs per theme — [[theme-integration]]).
- **Render once, reuse in AJAX:** put the fragment in `views/templates/front/_partial.tpl`, include it
  from the page template with `{include file='module:mymod/views/templates/front/_partial.tpl'}` and
  fetch the same file in `displayAjax…`.
- **Detect AJAX without the deprecated flag:** `$this->ajax` (parameter or `Accept: application/json`)
  and `$this->isXmlHttpRequest()` (`X-Requested-With`) are both available on all three.
- **Leaner AJAX endpoint:** override `initContent()` with `if ($this->ajax) { return; }
  parent::initContent();` when the action does not need `$cart`/`$urls` template variables — it skips
  cart presentation and the `displayHeader` hook chain.
- **Cron/webhook endpoints:** set `$this->content_only = true;` after `parent::init()` (or override
  `display()`), protect with a secret from `Configuration` compared with `hash_equals()`, answer with
  plain text and `exit;`. See [[cron-cli-integrations]].
- **Per-language slugs on 1.7.8:** `actionAfterLoadRoutes` is missing; keep the language-neutral part in
  the route (`things/{id}-{rewrite}`) and let `{rewrite}` carry the translated slug.
- **Debugging a missing asset:** a registered id that never appears in the HTML means the path did not
  resolve on disk. Check from the shop root, not from the module directory.
- **Template lookup failures** throw in the controller (`No template found for …`) but
  `Module::display()` returns the error text as output — search the HTML for "No template found".
- **Do not echo** in hooks or controllers: `init()` buffers output and JSON endpoints discard the buffer.

---

## Sources

- https://devdocs.prestashop-project.org/9/modules/concepts/controllers/front-controllers/ — file/class naming, documented lifecycle; found stale for `guestAllowed` and `setMobileMedia()` — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/themes/concepts/asset-management/ — option tables for `registerStylesheet`/`registerJavascript`, recommended hooks — accessed 2026-12-23
- https://devdocs.prestashop-project.org/9/modules/core-updates/9.1/ — 9.1 front changes — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/9.1.4/index.php — `FRONT_LEGACY_CONTEXT`, `PS_FF_FRONT_CONTAINER_V2` — accessed 2026-12-23
- https://raw.githubusercontent.com/PrestaShop/PrestaShop/9.1.4/composer.json, `/8.1.6/composer.json`, `/1.7.8.11/composer.json` — Smarty and Symfony versions — accessed 2026-12-23
- Core files read on the three versions: `classes/controller/{Controller,FrontController,ModuleFrontController}.php`, `classes/Dispatcher.php`, `classes/Link.php`, `classes/Tools.php`, `classes/Media.php`, `classes/Cookie.php`, `classes/assets/*`, `classes/module/Module.php`, `classes/Smarty/*`, `classes/ProductAssembler.php`, `classes/ProductPresenterFactory.php`, `src/Adapter/Presenter/*`, `src/Adapter/Image/ImageRetriever.php`, `src/Adapter/{ContainerBuilder,ContainerFinder,SymfonyContainer}.php`, `config/services/front/*`, `config/config.inc.php`, `controllers/front/{Cart,Product,Auth,OrderDetail}Controller.php`
- Native modules read: `ps_shoppingcart`, `ps_emailalerts`, `ps_emailsubscription`, `ps_featuredproducts`, `ps_customtext`, `ps_linklist`, `productcomments`, `psgdpr`, `blockwishlist`, `ps_checkout`, `ps_accounts`

Verified in core: 1.7.8.11, 8.1.6, 9.1.4
